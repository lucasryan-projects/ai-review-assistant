"""Independent deterministic team/review and Q12 node; no endpoint or model use."""
from dataclasses import dataclass, field
from math import isfinite
from time import monotonic
from typing import Literal
from uuid import uuid4
import re

from ..database import DatabaseUnavailable
from ..repositories import team_analytics as repository
from ..services.access import Actor, manager_capable
from ..services.analytics import DataContractError
from ..services.team_analytics import (COMPETENCIES, ReviewComparison, Q12Record,
    SurveyChange, review_statistics, q12_record, survey_change, number)
from ..source_registry import ReviewRatingReference
from .diagnostics import Diagnostics


@dataclass(frozen=True)
class TeamBudgets:
    seconds: float = 30
    samples: int = 8  # separate subject/peer maxima
    members: int = 2000  # full intermediate population or visible failure
    results: int = 48
    text_characters: int = 600


@dataclass(frozen=True)
class TeamContext:
    actor: Actor
    subject_id: int
    categories: frozenset[str]
    request_id: str = field(default_factory=lambda:uuid4().hex)
    budgets: TeamBudgets = field(default_factory=TeamBudgets)


@dataclass(frozen=True)
class ReviewArgs:
    competency: Literal['communication','work_quality','time_management','adaptability','overall'] = 'communication'
    review_period: str | None = None  # None means all_time; otherwise exact source label


@dataclass(frozen=True)
class Q12Args:
    operation: Literal['discover','retrieve','compare'] = 'discover'
    survey_ids: tuple[int, ...] = ()
    group_id: int | None = None
    question_id: str | None = None


@dataclass(frozen=True)
class TeamResult:
    status: Literal['success','unsupported','invalid','denied','unavailable']
    definition_id: str | None = None
    source_mapping: tuple[tuple[str,str], ...] = ()
    cohort: str | None = None
    window: str | None = None
    weighting: str | None = None
    rounding: str = 'two_decimals_decimal_half_even_from_unrounded_values'
    review: ReviewComparison | None = None
    subject_samples: tuple[ReviewRatingReference, ...] = ()
    peer_samples: tuple[ReviewRatingReference, ...] = ()
    sample_limit: int = 0
    subject_sample_truncated: bool = False
    peer_sample_truncated: bool = False
    q12: tuple[Q12Record, ...] = ()
    change: SurveyChange | None = None
    result_limit: int = 0
    results_truncated: bool = False
    gap: str | None = None


def valid_id(value):
    return type(value) is int and 0 < value <= 2147483647


class TeamAnalyticsNode:
    def __init__(self,database): self.database=database

    def execute(self,context: TeamContext,args: ReviewArgs | Q12Args,
                diagnostics: Diagnostics | None = None) -> TeamResult:
        started=monotonic()
        result=TeamResult('invalid',gap='invalid_input')
        try:
            result=self._execute(context,args,started)
            return result
        finally:
            try:
                sink=diagnostics or Diagnostics(False)
                sink.request_id=context.request_id
                sink.emit('team_analytics',result.status,started,count=len(result.q12)+len(result.subject_samples)+len(result.peer_samples))
            except Exception: pass

    def _execute(self,c,args,started):
        if type(c) is not TeamContext or type(c.actor) is not Actor: return TeamResult('invalid',gap='invalid_context')
        b=c.budgets
        if (not valid_id(c.subject_id) or not valid_id(c.actor.employee_id)
            or type(c.categories) is not frozenset or not c.categories <= {'performance_reviews','q12_results'}
            or type(c.request_id) is not str or re.fullmatch('[a-f0-9]{32}',c.request_id) is None
            or type(b) is not TeamBudgets): return TeamResult('invalid',gap='invalid_context')
        if (type(b.seconds) not in (int,float) or not isfinite(b.seconds) or not 0 < b.seconds <= 30
            or any(type(v) is not int or not 1 <= v <= maximum for v,maximum in
              ((b.samples,8),(b.members,2000),(b.results,48),(b.text_characters,600)))):
            return TeamResult('invalid',gap='invalid_budgets')
        if not manager_capable(c.actor): return TeamResult('denied',gap='role_denied')
        if type(args) is ReviewArgs:
            if type(args.competency) is not str or args.competency not in COMPETENCIES:
                return TeamResult('unsupported',gap='unsupported_competency')
            if args.review_period is not None and (type(args.review_period) is not str or not 1 <= len(args.review_period) <= 180 or '\x00' in args.review_period):
                return TeamResult('invalid',gap='invalid_period')
            category='performance_reviews'
        elif type(args) is Q12Args:
            if type(args.operation) is not str or args.operation not in ('discover','retrieve','compare'):
                return TeamResult('unsupported',gap='unsupported_operation')
            if (type(args.survey_ids) is not tuple or len(args.survey_ids)>2
                or any(not valid_id(v) for v in args.survey_ids) or len(set(args.survey_ids))!=len(args.survey_ids)
                or args.group_id is not None and not valid_id(args.group_id)
                or args.question_id is not None and (type(args.question_id) is not str or args.question_id not in tuple(f'Q{i:02}' for i in range(1,13)))):
                return TeamResult('invalid',gap='invalid_selectors')
            if args.operation=='compare' and (len(args.survey_ids)!=2 or args.group_id is None or args.question_id is None):
                return TeamResult('invalid',gap='comparison_requires_two_surveys_group_question')
            category='q12_results'
        else: return TeamResult('invalid',gap='invalid_arguments')
        if category not in c.categories: return TeamResult('denied',gap='category_denied')
        deadline=started+b.seconds
        try:
            rows=repository.retrieve(self.database,c,args,deadline,monotonic)
            if type(args) is ReviewArgs:
                if len(rows)!=1: raise DataContractError('invalid_population')
                row=rows[0]
                if type(row['member_count']) is not int or row['member_count']<1: raise DataContractError('invalid_population')
                if row['member_count']>b.members: return TeamResult('unavailable',gap='population_budget_exceeded')
                members=row['members']
                if len(members)!=row['member_count']: raise DataContractError('incomplete_population')
                metric=review_statistics(members,c.subject_id,row['team_id'],args.review_period)
                refs=[]
                member_map={m['employee_id']:m for m in members}
                for s in row['samples'] or []:
                    if (not valid_id(s['id']) or s['employee_id'] not in member_map
                        or s['owner'] not in ('subject','peer')
                        or (s['owner']=='subject')!=(s['employee_id']==c.subject_id)
                        or type(s['period']) is not str or len(s['period'])>b.text_characters
                        or type(s['period_truncated']) is not bool
                        or args.review_period is not None and s['period']!=args.review_period[:b.text_characters]
                        or s['owner']=='peer' and (s['rating'] is None or not member_map[s['employee_id']]['valid'])):
                        raise DataContractError('invalid_sample')
                    number(s['rating'],1,5)
                    refs.append(ReviewRatingReference(s['id'],s['employee_id'],s['owner'],s['rating'],s['period'],s['period_truncated']))
                subject=tuple(r for r in refs if r.owner=='subject')
                peers=tuple(r for r in refs if r.owner=='peer')
                if (len({r.key for r in refs})!=len(refs) or len(subject)!=min(metric.subject_total,b.samples)
                    or len(peers)!=min(metric.peer_valid,b.samples)): raise DataContractError('inconsistent_samples')
                result=TeamResult('success',definition_id='review_comparison:v1',
                    source_mapping=(('table','performance_reviews'),('key','review_id'),('owner','employee_id'),
                                    ('rating',COMPETENCIES[args.competency]),('period','review_period')),
                    cohort='authorized current teammates; current same-team Active/Leave direct reports excluding subject and actor',
                    window='all_time' if args.review_period is None else 'exact_label:'+args.review_period,
                    weighting='equal_employee_means_of_all_non_null_selected_review_rows',review=metric,
                    subject_samples=subject,peer_samples=peers,sample_limit=b.samples,
                    subject_sample_truncated=metric.subject_total>len(subject),peer_sample_truncated=metric.peer_valid>len(peers))
            else:
                actual=[r for r in rows if r['survey_id'] is not None]
                if len(actual)>b.results+1: raise DataContractError('invalid_output_bound')
                records=tuple(q12_record(r,b.text_characters) for r in actual[:b.results])
                if len({r.reference.record_id for r in records})!=len(records): raise DataContractError('duplicate_result')
                for r in records:
                    if (args.group_id is not None and r.reference.group_id!=args.group_id
                        or args.question_id is not None and r.reference.question_id!=args.question_id
                        or args.survey_ids and r.reference.survey_id not in args.survey_ids): raise DataContractError('mismatched_selector')
                if any(r['metadata_truncated'] for r in actual[:b.results]):
                    from dataclasses import replace
                    records=tuple(replace(r,gaps=r.gaps+('metadata_truncated',)) if row['metadata_truncated'] else r for r,row in zip(records,actual))
                change,gap=(survey_change(records,args.survey_ids) if args.operation=='compare' else (None,None))
                if args.operation=='compare' and len(actual)>b.results: return TeamResult('unavailable',gap='comparison_budget_exceeded')
                result=TeamResult('unsupported' if gap=='unsupported_survey_intervals' else 'unavailable' if gap else 'success',
                    definition_id='recorded_q12:v1',source_mapping=(('table','q12_results'),('key','survey_id,group_id,question_id')),
                    cohort='accessible recorded company/department/team/manager group context',q12=records,change=change,
                    result_limit=b.results,results_truncated=len(actual)>b.results,gap=gap or ('no_recorded_results' if not records else None))
            if monotonic()>=deadline: raise TimeoutError
            return result
        except repository.ScopeDenied: return TeamResult('denied',gap='scope_denied')
        except TimeoutError: return TeamResult('unavailable',gap='budget_exhausted')
        except DatabaseUnavailable: return TeamResult('unavailable',gap='database_unavailable')
        except (DataContractError,KeyError,TypeError,ValueError,ArithmeticError): return TeamResult('unavailable',gap='data_contract_failure')
