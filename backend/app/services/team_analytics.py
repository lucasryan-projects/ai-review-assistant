"""Version-1 descriptive review and recorded Q12 calculations; no rankings."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_EVEN
from math import isfinite
from statistics import mean, median, pstdev
from types import MappingProxyType

from .analytics import DataContractError
from ..source_registry import Q12Reference

COMPETENCIES = MappingProxyType(dict(communication='rating_comm', work_quality='rating_work_quality',
    time_management='rating_time_mgmt', adaptability='rating_adapt', overall='rating_overall'))


def rounded(value):
    """Two decimals, decimal half-even from the unrounded calculation's string."""
    return None if value is None else float(Decimal(str(value)).quantize(Decimal('.01'), rounding=ROUND_HALF_EVEN))


def number(value, low, high):
    if value is not None and (type(value) not in (int, float) or not isfinite(value) or not low <= value <= high):
        raise DataContractError('invalid_number')
    return value


def count(value):
    if type(value) is not int or value < 0:
        raise DataContractError('invalid_count')
    return value


@dataclass(frozen=True)
class ReviewComparison:
    subject_total: int
    subject_valid: int
    subject_null: int
    subject_mean: float | None
    eligible_peers: int
    contributing_peers: int
    peer_total: int
    peer_valid: int
    peer_null: int
    peer_mean: float | None
    peer_median: float | None
    peer_min: float | None
    peer_max: float | None
    peer_population_stddev: float | None
    delta_rating_points: float | None
    gaps: tuple[str, ...]


def review_statistics(members, subject_id, team_id, exact_period):
    seen = set()
    for m in members:
        if type(m['employee_id']) is not int or m['employee_id'] <= 0 or m['employee_id'] in seen:
            raise DataContractError('invalid_member')
        seen.add(m['employee_id'])
        total, valid, null = (count(m[k]) for k in ('total', 'valid', 'null'))
        if total != valid + null or count(m['invalid']) or (m['mean'] is None) != (valid == 0):
            raise DataContractError('invalid_population')
        number(m['mean'], 1, 5)
    subject = next((m for m in members if m['employee_id'] == subject_id), None)
    if subject is None: raise DataContractError('missing_subject')
    peers = [m for m in members if m['employee_id'] != subject_id]
    if team_id is None and peers: raise DataContractError('invalid_cohort')
    values = [m['mean'] for m in peers if m['mean'] is not None]
    baseline = mean(values) if values else None
    gaps = ['current_membership_selects_historical_records', 'samples_are_illustrative']
    gaps.append('different_review_coverage_possible' if exact_period is None else 'exact_source_label_not_calendar_interval')
    if team_id is None: gaps.append('unavailable_team_mapping')
    elif not peers: gaps.append('no_authorized_peers')
    if not values: gaps.append('no_contributing_peers')
    elif len(values) == 1: gaps.append('single_peer_coverage')
    if not subject['total']: gaps.append('subject_has_no_review_rows')
    elif not subject['valid']: gaps.append('subject_ratings_all_null')
    return ReviewComparison(subject['total'], subject['valid'], subject['null'], rounded(subject['mean']),
        len(peers), len(values), sum(m['total'] for m in peers), sum(m['valid'] for m in peers),
        sum(m['null'] for m in peers), rounded(baseline), rounded(median(values)) if values else None,
        rounded(min(values)) if values else None, rounded(max(values)) if values else None,
        rounded(pstdev(values)) if values else None,
        rounded(subject['mean'] - baseline) if subject['mean'] is not None and baseline is not None else None,
        tuple(gaps))


@dataclass(frozen=True)
class Q12Record:
    reference: Q12Reference
    group_name: str
    group_type: str
    reporting_period: str
    start_date: date
    end_date: date
    eligible_employees: int
    respondent_count: int
    question_text: str
    element: str | None
    engagement_need: str | None
    engagement_desc: str | None
    mean_score: float | None
    top_box_pct: float | None
    benchmark_pct: float | None
    response_count: int | None
    score_counts: tuple[int | None, ...]
    is_suppressed: bool
    synthetic_benchmark_gap_pp: float | None
    gaps: tuple[str, ...]


def q12_record(row, text_limit):
    for key in ('survey_id', 'group_id'):
        if type(row[key]) is not int or not 0 < row[key] <= 2147483647: raise DataContractError('invalid_key')
    if row['question_id'] not in tuple(f'Q{i:02}' for i in range(1,13)): raise DataContractError('invalid_question')
    for k in ('group_name','reporting_period','text','element','engagement_need','engagement_desc'):
        if row[k] is None and k in ('element','engagement_need','engagement_desc'): continue
        if type(row[k]) is not str or len(row[k]) > text_limit: raise DataContractError('invalid_metadata')
    if row['group_type'] not in ('Company','Department','Team','Manager'): raise DataContractError('invalid_group')
    if any(type(row[k]) is not date for k in ('start_date','end_date')): raise DataContractError('invalid_dates')
    for k in ('eligible_employees','respondent_count'): count(row[k])
    counts = tuple(row[f'score_{i}_count'] for i in range(1,6))
    for n in (row['response_count'], *counts):
        if n is not None: count(n)
    for k,lo,hi in (('mean_score',1,5),('top_box_pct',0,100),('benchmark_pct',0,100)):
        number(row[k],lo,hi)
    if type(row['is_suppressed']) is not bool or type(row['metadata_truncated']) is not bool:
        raise DataContractError('invalid_flag')
    gaps = ['group_context_not_individual_response', 'synthetic_benchmark']
    if any(n is None for n in (row['response_count'], *counts)): gaps.append('incomplete_distribution')
    elif sum(counts) != row['response_count']: gaps.append('inconsistent_distribution')
    if row['respondent_count'] > row['eligible_employees']: gaps.append('inconsistent_survey_counts')
    if row['start_date'] > row['end_date']: gaps.append('invalid_survey_interval')
    return Q12Record(Q12Reference(row['survey_id'],row['group_id'],row['question_id']),
        *(row[k] for k in ('group_name','group_type','reporting_period','start_date','end_date',
          'eligible_employees','respondent_count','text','element','engagement_need','engagement_desc',
          'mean_score','top_box_pct','benchmark_pct','response_count')), counts,row['is_suppressed'],
        rounded(row['top_box_pct']-row['benchmark_pct']) if row['top_box_pct'] is not None and row['benchmark_pct'] is not None else None,tuple(gaps))


@dataclass(frozen=True)
class SurveyChange:
    earlier: Q12Record
    later: Q12Record
    selectors_reversed: bool
    mean_delta_rating_points: float | None
    top_box_delta_percentage_points: float | None
    gaps: tuple[str, ...]


def survey_change(records, survey_ids):
    if len(records) != 2 or {r.reference.survey_id for r in records} != set(survey_ids):
        return None, 'missing_comparison_record'
    if len({(r.reference.group_id,r.reference.question_id) for r in records}) != 1:
        raise DataContractError('mismatched_comparison')
    a,b = sorted(records,key=lambda r:r.start_date)
    if a.start_date > a.end_date or b.start_date > b.end_date or a.end_date >= b.start_date:
        return None, 'unsupported_survey_intervals'
    gaps = ['two_recorded_snapshots_not_continuous_trend_or_stable_panel']
    def delta(field):
        x,y = getattr(a,field),getattr(b,field)
        if x is None or y is None:
            gaps.append('missing_'+field+'_endpoint')
            return None
        return rounded(y-x)
    return SurveyChange(a,b,survey_ids[0] != a.reference.survey_id,delta('mean_score'),delta('top_box_pct'),tuple(gaps)),None
