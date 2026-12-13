"""Recognize fully supported items in finalized conversation output, without model input."""
import re
from functools import partial

from ..ai.alpha_models import AlphaAnswerResult
from ..brief_models import Candidate, ClaimScope, Locator, Source
from ..database import DatabaseUnavailable
from ..repositories.workspace import PROJECTIONS
from ..source_registry import NARRATIVE_REGISTRY
from .access import DemoError
from .analytics import DEFINITIONS
from .review_brief import uid


# Closed sentence forms cannot carry an unchecked factual premise or employment recommendation.
QUESTION = re.compile(
    r'(?:What (?:support|resources|feedback|training|help) (?:would|could) '
    r'(?:help(?: you)?|you (?:like|find helpful|need))(?: most| going forward| next quarter)?'
    r'|What (?:would you like to|should we) (?:discuss|focus on|prioritize)(?: next)?'
    r'|How can I (?:help|support you)(?: going forward)?'
    r'|What (?:went well|could we improve))\?', re.I)
ACTION = re.compile(r'(?:Schedule|Consider scheduling|Set up) a (?:follow-up|check-in|follow-up meeting)'
                    r'(?: to (?:discuss progress|review goals|agree on next steps))?\.', re.I)
CATEGORIES = {projection[0]: category for category, projection in PROJECTIONS.items()}


def matches(text, *forms):
    return any(text.strip().casefold() == form.casefold() for form in forms)


def suggestion(text, year, kind):
    return dict(type=kind, original_text=text, intended_section=(
        'discussion' if kind == 'discussion_question' else 'goals'),
        claim_scope=ClaimScope(level='suggestion', period=year), sources=[], result_ids=[])


def passage_item(row, employee):
    fields = row.fields
    mapping = NARRATIVE_REGISTRY.get(row.category)
    field = fields.get('field')
    passage = fields.get('snippet')
    if not mapping or field not in mapping.fields or not isinstance(passage, str) or not passage.strip():
        return
    loc = Locator(field=field, start=fields.get('start'), end=fields.get('end'))
    record_id = fields.get('row_id')
    if not isinstance(record_id, str) or row.record_id != f'{record_id}:{field}:{loc.start}:{loc.end}':
        return
    period = next((str(fields[k]) for k in ('review_period', 'feedback_period', 'submission_date',
                   'survey_date', 'recorded_date', 'observed_date') if fields.get(k)), row.date or 'date not recorded')
    source = Source(record_id=record_id, category=CATEGORIES.get(row.category, row.category),
                    label=row.title, locator=loc, period=period, coverage_role='contributing')
    kind, subtype, section = 'supporting_observation', None, None
    if field in ('development_areas', 'areas_for_improvement', 'major_accomplishments'):
        kind = 'performance_finding'
        subtype = 'positive' if field == 'major_accomplishments' else 'development'
        section = 'strengths' if subtype == 'positive' else 'development'
    coverage = 'Passage returned by bounded keyword search.'
    if fields.get('field_truncated') is True:
        coverage += ' Only a prefix of the original field was searched.'
    return dict(type=kind, subtype=subtype, intended_section=section, sources=[source],
                original_text=passage, claim_scope=ClaimScope(level='employee', employee_id=employee,
                                                             period=period, coverage_notes=coverage))


def row_item(component, artifact, employee, year, detail):
    if len(component.source_ids) != 1:
        return
    row = next((r for r in artifact.payload.records if r.record_id == component.source_ids[0]), None)
    if row is None or CATEGORIES.get(row.category) != 'tasks' or not row.status:
        return
    text = component.text
    # An action may follow one complete, separately verified status statement.
    premise, boundary, last = text.strip().rpartition('. ')
    action = ACTION.fullmatch(last)
    statement = premise + '.' if action and boundary else text
    status_forms = (f'Recorded task is {row.status}.', f'The recorded task is {row.status}.',
                    f'The task "{row.title}" is {row.status}.')
    if not (action and not boundary) and not matches(statement, *status_forms):
        return
    period = 'recorded task status'
    source = Source(record_id=row.record_id, category='tasks', label=row.title,
                    period=period, coverage_role='contributing')
    current = detail(source)
    if (current.get('title'), current.get('task_status')) != (row.title, row.status):
        return
    if action:
        item = suggestion(text, year, 'proposed_action')
        item['sources'] = [source]
        return item
    return dict(type='supporting_observation', sources=[source],
                claim_scope=ClaimScope(level='employee', employee_id=employee, period=period))


def metric_item(component, artifact, employee):
    result = artifact.payload.result
    metric = result.metric
    definition = DEFINITIONS.get(artifact.operation)
    if (definition is None or metric is None or not result.window or metric.completion_pct is None
            or result.definition_id != definition.definition_id or metric.definition != definition.text):
        return
    category = CATEGORIES[definition.table]
    noun = 'training assignments' if category == 'training' else category
    rate = f'{metric.completion_pct:g}%'
    if not matches(component.text, f'{metric.completed} of {metric.denominator} eligible {noun} '
                   f'were completed ({rate}).', f'The {definition.operation.replace("_", " ")} rate was {rate}.'):
        return
    refs = {ref.record_id: ref for ref in result.sources if ref.source_type == definition.table}
    if not component.source_ids or not set(component.source_ids) <= refs.keys():
        return
    sources = [Source(record_id=key, category=category, label=refs[key].label, period=result.window,
                      coverage_role='sample') for key in component.source_ids]
    notes = (f'{result.definition_id}. {metric.definition} Completed {metric.completed} of '
             f'{metric.denominator} eligible, {metric.total} total. Linked rows are illustrative.')
    return dict(type='performance_finding', sources=sources,
                claim_scope=ClaimScope(level='employee', employee_id=employee, period=result.window,
                                       coverage_notes=notes))


def group_item(component, artifact, detail):
    if len(component.source_ids) != 1 or artifact.operation != 'retrieve':
        return
    for row in artifact.payload.result.q12:
        ref = row.reference
        if ref.record_id != component.source_ids[0] or row.mean_score is None:
            continue
        if not matches(component.text, f'{row.group_name} recorded a mean score of {row.mean_score:g} '
                       f'on {ref.question_id} in {row.reporting_period}.'):
            return
        source = Source(record_id=ref.record_id, category='q12_results', label=row.question_text,
                        period=row.reporting_period, coverage_role='contributing')
        current = detail(source)
        if current.get('mean_score') != row.mean_score or current.get('question') != row.question_text:
            return
        count = row.response_count if row.response_count is not None else 'unavailable'
        notes = f'Recorded responses: {count}. Suppression flag: {row.is_suppressed}.'
        return dict(type='engagement_insight', intended_section='engagement', sources=[source],
                    claim_scope=ClaimScope(level='group', period=row.reporting_period, wave=row.reporting_period,
                                           group_name=row.group_name, group_type=row.group_type,
                                           group_id=ref.group_id, survey_id=ref.survey_id, coverage_notes=notes))


def component_item(component, artifacts, employee, year, detail):
    if len(component.result_ids) != 1:
        return
    artifact = artifacts.get(component.result_ids[0])
    if (artifact is None or artifact.outcome != 'success' or component.kind != artifact.payload.kind
            or not component.source_ids or not set(component.source_ids) <= set(artifact.source_ids)):
        return
    if component.kind == 'records':
        return row_item(component, artifact, employee, year, detail)
    if component.kind == 'employee_metric':
        return metric_item(component, artifact, employee)
    if component.kind == 'q12_records':
        return group_item(component, artifact, detail)


def package(answer, store, handle):
    if isinstance(answer, AlphaAnswerResult) and answer.outcome != 'supported':
        return answer
    year = store.candidate_period(handle)
    turn = uid()
    items = [suggestion(q, year, 'discussion_question') for q in answer.content.discussion_questions
             if QUESTION.fullmatch(q.strip())]
    registered = []

    def register(item):
        candidate = Candidate(turn_id=turn, candidate_id=uid(), **item)
        store.register(handle, candidate)
        registered.append(candidate)
        return candidate.candidate_id

    for item in items:
        try:
            register(item)
        except (ValueError, DemoError, DatabaseUnavailable):
            continue

    opening = None
    passage_anchors = []
    if isinstance(answer, AlphaAnswerResult):
        artifacts = {r.result_id: r for r in answer.results}
        detail = partial(store.candidate_detail, handle)
        employee = handle.scope.employee_id
        first = next((i for i, c in enumerate(answer.components) if c.kind != 'limitation' and c.text.strip()), None)
        for index, component in enumerate(answer.components):
            try:
                item = component_item(component, artifacts, employee, year, detail)
                if item:
                    candidate_id = register(dict(item, original_text=component.text,
                                                 result_ids=[f'{turn}:{r}' for r in component.result_ids]))
                    if index == first and item['claim_scope'].level != 'suggestion':
                        opening = dict(component_index=index, candidate_id=candidate_id)
            except (ValueError, DemoError, DatabaseUnavailable):
                continue

        passages = {}
        for artifact in artifacts.values():
            if artifact.payload.kind != 'passages' or artifact.outcome != 'success':
                continue
            for row in artifact.payload.records:
                if row.record_id not in artifact.source_ids:
                    continue
                try:
                    item = passage_item(row, employee)
                except ValueError:
                    continue
                if item:
                    _, locations = passages.setdefault((row.record_id, item['original_text']), (item, {}))
                    locations[artifact.result_id] = None

        for (record_id, passage), (item, locations) in passages.items():
            try:
                candidate_id = register(dict(item, result_ids=[f'{turn}:{r}' for r in locations]))
            except (ValueError, DemoError, DatabaseUnavailable):
                continue
            passage_anchors.extend(dict(result_id=r, record_id=record_id, candidate_id=candidate_id) for r in locations)
            if first is not None and opening is None:
                component = answer.components[first]
                if (component.kind == 'passages' and component.text == passage
                        and component.source_ids == [record_id] and len(component.result_ids) == 1
                        and component.result_ids[0] in locations):
                    opening = dict(component_index=first, candidate_id=candidate_id)

    if registered:
        anchors = dict(opening=opening, passages=passage_anchors) if opening or passage_anchors else None
        # Keep nested references typed until FastAPI validates and serializes the response.
        return dict(dict(answer), turn_id=turn, candidates=registered, evidence_anchors=anchors)
    return answer
