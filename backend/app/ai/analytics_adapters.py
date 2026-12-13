"""Deterministic adapters and explicit external projections for analytics tools."""
from dataclasses import asdict
from time import monotonic
from ..workspace_models import Record
from ..services.analytics import DEFINITIONS
from ..source_registry import NARRATIVE_REGISTRY
from .employee_analytics import EmployeeAnalyticsNode, AnalyticsContext, AnalyticsArgs, AnalyticsBudgets
from .team_analytics import TeamAnalyticsNode, TeamContext, TeamBudgets, ReviewArgs, Q12Args
from .alpha_models import (ToolResult, EmployeePayload, ReviewPayload, Q12Payload, ChangePayload)

EMPLOYEE_CATEGORIES = frozenset(d.table for d in DEFINITIONS.values())
TEAM_CATEGORIES = frozenset({'performance_reviews', 'q12_results'})


def required_categories(name, args):
    if name in ('task_evidence','text_sql'): return frozenset({'project_tasks'})
    if name == 'evidence_search': return frozenset(args.categories)
    if name == 'employee_analytics': return frozenset({DEFINITIONS[args.operation].table})
    return frozenset({'performance_reviews' if name == 'review_comparison' else 'q12_results'})


def dispatch(database, name, args, scope, deadline, diagnostics, result_id):
    seconds = min(30, deadline - monotonic())
    # No node receives a fresh allowance after request exhaustion.
    if seconds <= 0: raise TimeoutError
    sources = []
    if name == 'employee_analytics':
        context = AnalyticsContext(scope.actor, scope.subject_id, scope.categories & EMPLOYEE_CATEGORIES,
            diagnostics.request_id, AnalyticsBudgets(seconds=seconds, samples=4))
        result = EmployeeAnalyticsNode(database).execute(context, AnalyticsArgs(args.operation,args.window),diagnostics)
        payload = EmployeePayload(result=result)
        gaps = list(result.metric.gaps if result.metric else ())
        coverage = 'complete_population' if result.metric else 'no_evidence'
        for ref in result.sources:
            sources.append(Record(record_id=ref.record_id,category=ref.source_type,title=ref.label,
                status=ref.status,fields={k:v.isoformat() if hasattr(v,'isoformat') else v for k,v in ref.metadata}))
    else:
        context = TeamContext(scope.actor,scope.subject_id,scope.categories & TEAM_CATEGORIES,
            diagnostics.request_id,TeamBudgets(seconds=seconds,samples=4,results=12))
        operation = (ReviewArgs(args.competency,args.review_period) if name == 'review_comparison'
                     else Q12Args(args.operation,tuple(args.survey_ids),args.group_id,args.question_id))
        result = TeamAnalyticsNode(database).execute(context,operation,diagnostics)
        if name == 'review_comparison':
            payload = ReviewPayload(result=result)
            coverage = 'complete_population' if result.review else 'no_evidence'
            gaps = list(result.review.gaps if result.review else ())
            for ref in (*result.subject_samples,*result.peer_samples):
                sources.append(Record(record_id=ref.record_id,category='performance_reviews',title='Recorded review rating',
                    fields=dict(employee_id=ref.employee_id,owner=ref.owner,rating=ref.rating,
                                review_period=ref.review_period,period_truncated=ref.period_truncated)))
        else:
            payload = ChangePayload(result=result) if result.change else Q12Payload(result=result)
            coverage = 'partial' if result.results_truncated else 'complete_selection' if result.q12 else 'empty'
            gaps = list(dict.fromkeys(g for r in result.q12 for g in r.gaps))
            if result.change: gaps.extend(result.change.gaps)
            for r in result.q12:
                sources.append(Record(record_id=r.reference.record_id,category='q12_results',
                    title=f'{r.group_type} group · {r.reference.question_id}',date=r.end_date.isoformat(),
                    fields=dict(survey_id=r.reference.survey_id,group_id=r.reference.group_id,
                        question_id=r.reference.question_id,group_type=r.group_type,group_name=r.group_name,
                        reporting_period=r.reporting_period,mean_score=r.mean_score,top_box_pct=r.top_box_pct)))
    if result.gap: gaps.append(result.gap)
    if result.status != 'success': gaps.append('Operation did not succeed; this does not mean zero records or a zero metric.')
    return ToolResult(result_id=result_id,tool=name,operation=getattr(args,'operation',getattr(args,'competency',name)),
        selection=args.model_dump(mode='json'),outcome=result.status,coverage=coverage,gaps=gaps,
        source_ids=[s.record_id for s in sources],payload=payload),sources


def projection(result, records):
    """Only returned authorized fields; never serialize trusted context/bindings."""
    if result.tool == 'q12_results' and result.operation == 'discover':
        rows = [
            dict(reference=asdict(row.reference), group_name=row.group_name,
                 group_type=row.group_type, question_text=row.question_text,
                 reporting_period=row.reporting_period, start_date=row.start_date.isoformat(),
                 end_date=row.end_date.isoformat())
            for row in result.payload.result.q12
        ]
        return dict(result_id=result.result_id, tool=result.tool, operation=result.operation,
                    selection=result.selection, outcome=result.outcome, coverage=result.coverage,
                    gaps=result.gaps, rows=rows)
    evidence = []
    aliases = {}
    for record in records:
        item = record.model_dump(mode='json')
        fields = dict(item['fields'])
        owner = fields.pop('employee_id',None)
        if owner is not None:
            aliases.setdefault(owner, 'subject' if fields.get('owner') == 'subject' else f'peer_{len(aliases)+1}')
            fields['owner_alias'] = aliases[owner]
        item['fields'] = fields
        evidence.append(dict(citation_id=record.record_id,**item))
    output = dict(result_id=result.result_id,tool=result.tool,operation=result.operation,
        selection=result.selection,outcome=result.outcome,coverage=result.coverage,gaps=result.gaps,evidence=evidence)
    p = result.payload
    if p.kind in ('records','passages'):
        if p.kind == 'passages': output['categories']=p.categories
    elif p.kind == 'employee_metric':
        r=p.result
        output['analytics'] = dict(kind=p.kind,metric=asdict(r.metric) if r.metric else None,
            definition_id=r.definition_id,source_mapping=r.source_mapping,window=r.window,
            unit=p.unit,sample_limit=r.sample_limit,sample_truncated=r.sample_truncated)
    else:
        r=p.result
        serialized = p.model_dump(mode='json')['result']
        output['analytics'] = dict(kind=p.kind,definition_id=r.definition_id,source_mapping=r.source_mapping,
            cohort=r.cohort,window=r.window,weighting=r.weighting,rounding=r.rounding,
            review=asdict(r.review) if r.review else None,
            q12=serialized['q12'],change=serialized['change'],
            sample_limit=r.sample_limit,subject_sample_truncated=r.subject_sample_truncated,
            peer_sample_truncated=r.peer_sample_truncated,result_limit=r.result_limit,results_truncated=r.results_truncated)
    return output
