"""Calendar-year dashboard rules; independent of the bounded document sample."""
from dataclasses import dataclass
from datetime import date
import re
from ..workspace_models import Record, RecordBundle
from pydantic import BaseModel

REVIEW_RATINGS = ('rating_overall', 'rating_work_quality', 'rating_time_mgmt', 'rating_comm', 'rating_adapt')

class Completion(BaseModel):
    completed: int
    total: int

class Delivery(BaseModel):
    on_time: int
    eligible: int
    percent: float | None
    missing_due: int
    missing_completion: int
    incomplete: int

class ReviewProfile(BaseModel):
    record: Record
    changes: dict[str, float | None]
    previous_period: str | None

class ReviewHeatmapScale(BaseModel):
    minimum: float
    maximum: float

class EmployeeOverview(BaseModel):
    as_of: date
    year: int
    goals: Completion
    training: Completion
    delivery: Delivery
    reviews: list[Record]
    heatmap_scale: ReviewHeatmapScale | None
    latest: ReviewProfile | None
    goal_records: list[Record]
    latest_task: Record | None
    outstanding_training: list[Record]
    overdue_tasks: list[Record]
    gaps: list[str]


def recorded_date(record, field):
    value = record.fields.get(field)
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def planned_overlap(start, end, first, last):
    if (not start and not end) or (start and end and start > end):
        return None
    return (start or end) <= last and (end or start) >= first


def quarter(record):
    match = re.fullmatch(r'(\d{4})[- ]?Q([1-4])', record.title.strip(), re.I)
    return (int(match[1]), int(match[2])) if match else None


def review_heatmap_scale(reviews: list[Record]) -> ReviewHeatmapScale | None:
    """Share one display range across review ratings; never change source ratings.

    Stretch the observed range to the palette, with at least one rating point
    of width so near-identical ratings do not become opposite color extremes.
    Keep the range within the source 1–5 scale, including at its boundaries.
    """
    ratings = [value for review in reviews for key in REVIEW_RATINGS
               if type(value := review.fields.get(key)) in (int, float) and 1 <= value <= 5]
    if not ratings:
        return None
    low, high = min(ratings), max(ratings)
    span = max(1.0, high - low)
    minimum = max(1.0, min((low + high - span) / 2, 5.0 - span))
    return ReviewHeatmapScale(minimum=minimum, maximum=minimum + span)


@dataclass
class AnnualCohorts:
    goals: list[Record]
    training: list[Record]
    tasks: list[Record]
    on_time: list[Record]
    delivery: Delivery
    unknown_goals: int
    undated_training: int
    withdrawn_in_year: int


def annual_cohorts(records: list[Record], first: date, last: date) -> AnnualCohorts:
    goals, training, tasks = ([r for r in records if r.category == category]
                              for category in ('goals', 'training', 'tasks'))
    annual_goals = []
    unknown_goals = 0
    for r in goals:
        overlaps = planned_overlap(recorded_date(r, 'start_date'), recorded_date(r, 'end_date'), first, last)
        if overlaps is None:
            unknown_goals += 1
        elif overlaps:
            annual_goals.append(r)
    assigned = [r for r in training if (d := recorded_date(r, 'assigned_date')) and first <= d <= last]
    annual_training = [r for r in assigned if r.status != 'Withdrawn']
    completed = [r for r in tasks if r.status == 'Complete']
    due = [r for r in completed if (d := recorded_date(r, 'due_date')) and first <= d <= last]
    dated = [r for r in due if recorded_date(r, 'complete_date')]
    on_time = [r for r in dated if recorded_date(r, 'complete_date') <= recorded_date(r, 'due_date')]
    delivery = Delivery(on_time=len(on_time), eligible=len(due),
        percent=round(len(on_time) / len(due) * 100, 1) if due and len(dated) == len(due) else None,
        missing_due=sum(recorded_date(r, 'due_date') is None for r in completed),
        missing_completion=len(due)-len(dated), incomplete=len(tasks)-len(completed))
    return AnnualCohorts(annual_goals, annual_training, due, on_time, delivery, unknown_goals,
                         sum(recorded_date(r, 'assigned_date') is None for r in training),
                         len(assigned) - len(annual_training))


def summarize(bundle: RecordBundle, today: date) -> EmployeeOverview:
    records = bundle.records
    tasks = [r for r in records if r.category == 'tasks']
    training = [r for r in records if r.category == 'training']
    completed = [r for r in tasks if r.status == 'Complete']
    cohort = annual_cohorts(records, date(today.year, 1, 1), date(today.year, 12, 31))
    annual_goals, annual_training, delivery = cohort.goals, cohort.training, cohort.delivery
    gaps = [f'{cohort.unknown_goals} goals excluded: missing or reversed planned period.',
            f'{cohort.undated_training} training assignments have no usable assignment date.']
    all_reviews = [r for r in records if r.category == 'reviews']
    reviews = sorted([r for r in all_reviews if quarter(r)], key=lambda r: quarter(r), reverse=True)
    gaps.append(f'{len(all_reviews)-len(reviews)} reviews excluded: unrecognized quarterly period.')
    latest = None
    if reviews:
        current = reviews[0]
        group = [r for r in reviews if quarter(r) == quarter(current)]
        earlier = [r for r in reviews if quarter(r) < quarter(current)]
        previous = earlier[0] if earlier else None
        if previous and sum(quarter(r) == quarter(previous) for r in earlier) != 1:
            previous = None
            gaps.append('Previous quarter has multiple reviews; changes unavailable.')
        if len(group) == 1:
            changes = {}
            for key in REVIEW_RATINGS:
                a, b = current.fields.get(key), previous.fields.get(key) if previous else None
                changes[key] = round(a-b, 2) if a is not None and b is not None else None
            latest = ReviewProfile(record=current, changes=changes, previous_period=previous.title if previous else None)
        else:
            gaps.append('Latest quarter has multiple reviews; latest profile unavailable. See all recorded ratings in heatmap.')
    dated_completed = [r for r in completed if recorded_date(r, 'complete_date')]
    gaps.append(f'{len(completed)-len(dated_completed)} completed tasks have no completion date; excluded from latest-task selection.')
    return EmployeeOverview(as_of=today, year=today.year,
        goals=Completion(completed=sum(r.status == 'Completed' for r in annual_goals), total=len(annual_goals)),
        training=Completion(completed=sum(r.status == 'Completed' for r in annual_training), total=len(annual_training)),
        delivery=delivery, reviews=reviews, heatmap_scale=review_heatmap_scale(reviews),
        latest=latest, goal_records=annual_goals,
        latest_task=max(dated_completed, key=lambda r: (recorded_date(r, 'complete_date'), r.record_id), default=None),
        outstanding_training=sorted([r for r in training if r.status in ('Not started', 'In progress', 'Expired')], key=lambda r: (recorded_date(r, 'due_date') or date.max, r.record_id)),
        overdue_tasks=sorted([r for r in tasks if r.status not in ('Complete', 'Cancelled') and (d := recorded_date(r, 'due_date')) and d < today], key=lambda r: (recorded_date(r, 'due_date'), r.record_id)),
        gaps=gaps)
