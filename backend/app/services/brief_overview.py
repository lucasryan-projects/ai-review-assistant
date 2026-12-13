"""Frozen annual metrics and fixed wording for the first open of a Review Brief."""
from calendar import monthrange
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from functools import partial

from ..brief_models import Comparator, Metric, Overview, Period, Source
from ..repositories.review_brief import BriefRepository, ORG_FACTS
from ..workspace_models import Record
from .employee_overview import REVIEW_RATINGS, annual_cohorts, quarter, recorded_date

TEMPLATE = 'annual-v2'
RATING_LABELS = ('overall', 'work quality', 'time management', 'communication', 'adaptability')


def reference(row: Record) -> Source:
    return Source(record_id=row.record_id, category=row.category, label=row.title or row.category,
                  period=row.title if row.category == 'reviews' else None, coverage_role='contributing')


def plural(count, singular):
    return singular if count == 1 else singular + 's'


def format_overview_date(value: date) -> str:
    return f'{value:%B} {value.day}, {value:%Y}'


def profile_summary(facts, observed, metric):
    employee = Source(record_id=f"employees:{facts['employee_id']}", category='profile',
                      label='Employee profile', coverage_role='contributing')
    current = partial(metric, coverage={'as_of': observed.isoformat()})
    name = facts['display_name']
    metrics = [current(key='display_name', value=name, definition='Observed employee name',
                       unit='name', sources=[employee])]
    labels = {}
    for table, (key, label) in ORG_FACTS.items():
        value = facts[label] if facts[key] is not None else None
        sources = [employee]
        if value:
            sources.append(Source(record_id=f'{table}:{facts[key]}', category='profile',
                                  label=value, coverage_role='contributing'))
            labels[label] = value
        metrics.append(current(key=label, definition=f'Observed {label.replace("_", " ")}',
                               value=value, unit='label', sources=sources,
                               missing_reason=None if value else 'No verified organization label.'))
    position = labels.get('position_title')
    department = labels.get('department_name')
    team = labels.get('team_name')
    if position:
        article = 'an' if position[0].lower() in 'aeiou' else 'a'
        profile = f'{name} is {article} {position}'
    elif department or team:
        profile = f'{name} works'
    else:
        profile = f'This overview covers {name}'
    if department:
        profile += f' in the {department} department'
    if team:
        profile += f' on the {team} team'
    sentences = [profile + '.']
    tenure = []
    for field, description in [('hire_date', 'with the company'), ('role_start_date', 'in the current role')]:
        start = facts[field]
        reason = None
        if start is None or start > observed:
            reason = 'Start date missing or after observation.'
        else:
            tenure.append(f'{description} since {format_overview_date(start)}')
        metrics.append(current(key=field, definition=f'Start date {description}', unit='date',
                               value=None if reason else start.isoformat(), sources=[employee], missing_reason=reason))
    if tenure:
        sentences.append(f'{name} has been ' + ' and '.join(tenure) + '.')
    return metrics, sentences


def annual_activity(records, period, metric):
    cohort = annual_cohorts(records, period.start, period.end)
    metrics, sentences = [], []
    undated_nonwithdrawn = sum(r.category == 'training' and r.status != 'Withdrawn'
                              and recorded_date(r, 'assigned_date') is None for r in records)
    for rows, key, noun, predicate, exclusions, unknown in (
        (cohort.goals, 'completed_goals', 'goal', 'planned dates overlapping',
         {'missing_or_reversed_period_all_years': cohort.unknown_goals}, cohort.unknown_goals),
        (cohort.training, 'completed_training', 'non-withdrawn training assignment', 'assignment dates in',
         {'missing_assignment_date_all_years': cohort.undated_training,
          'withdrawn_in_year': cohort.withdrawn_in_year}, undated_nonwithdrawn),
    ):
        completed = [r for r in rows if r.status == 'Completed']
        missing = not rows and unknown > 0
        metrics.append(metric(key=key, definition=f'Recorded Completed among {noun}s with {predicate} the year.',
                              unit='goals' if key == 'completed_goals' else 'assignments',
                              value=None if missing else len(completed),
                              numerator=None if missing else len(completed), denominator=None if missing else len(rows),
                              sources=[reference(r) for r in rows], exclusions=exclusions,
                              coverage=dict(start=str(period.start), end=str(period.end),
                                            completed_ids=[r.record_id for r in completed]),
                              missing_reason='No eligible rows with usable dates.' if missing else None))
        if rows:
            sentences.append(f'Of {len(rows)} {plural(len(rows), noun)} with {predicate} {period.year}, '
                             f'{len(completed)} {"was" if len(completed) == 1 else "were"} recorded as Completed.')
    delivery = cohort.delivery
    coverage = dict(start=str(period.start), end=str(period.end), on_time_ids=[r.record_id for r in cohort.on_time])
    common = dict(coverage=coverage, sources=[reference(r) for r in cohort.tasks],
                  exclusions=dict(incomplete_all_years=delivery.incomplete, missing_due_all_years=delivery.missing_due,
                                  missing_completion_in_due_year=delivery.missing_completion))
    count = delivery.eligible
    unknown = not count and delivery.missing_due > 0
    metrics.append(metric(key='complete_tasks_due', definition='Complete tasks with a due date in the year.',
                          value=None if unknown else count, unit='tasks', **common,
                          missing_reason='Completed tasks have unknown due years.' if unknown else None))
    reason = None
    if not count:
        reason = 'No known eligible due dates.'
    elif delivery.missing_completion:
        reason = 'Eligible task lacks a completion date.'
    metrics.append(metric(key='on_time_delivery', definition='Percent of Complete tasks due in the year delivered '
                          'on or before their due calendar date.', unit='percent', value=delivery.percent,
                          numerator=None if reason else delivery.on_time, denominator=None if unknown else count,
                          missing_reason=reason, **common))
    if count:
        sentence = f'{count} {plural(count, "task")} due in {period.year} {"was" if count == 1 else "were"} recorded as Complete'
        if delivery.percent is not None:
            sentence += f', with {delivery.on_time} on time ({delivery.percent:.1f}%)'
        sentences.append(sentence + '.')
    return metrics, sentences


def valid_rating(row, field):
    value = row.fields.get(field)
    return value if type(value) in (int, float) and 1 <= value <= 5 else None


def review_summary(records, period, observed, metric):
    groups = defaultdict(list)
    exclusions = Counter()
    for row in records:
        if row.category != 'reviews':
            continue
        q = quarter(row)
        if not q or not q[0]:
            exclusions['unrecognized_period_all_years'] += 1
            continue
        year, month = q[0], q[1] * 3
        end = date(year, month, monthrange(year, month)[1])
        if end > min(period.end, observed):
            exclusions['after_cutoff_all_years'] += 1
            continue
        groups[end].append(row)
    ends = sorted(groups, reverse=True)
    latest = groups[ends[0]] if ends and ends[0] >= period.start else []
    prior = groups[ends[1]] if latest and len(ends) > 1 else []
    metrics, sentences = [], []
    for field, label in zip(REVIEW_RATINGS, RATING_LABELS, strict=True):
        value = valid_rating(latest[0], field) if len(latest) == 1 else None
        previous = valid_rating(prior[0], field) if len(prior) == 1 else None
        comparator = None
        if value is not None and previous is not None:
            comparator = Comparator(value=previous, period=prior[0].title, sources=[reference(prior[0])])
        reason = None
        if not latest:
            reason = 'No eligible quarter in the year.'
        elif len(latest) > 1:
            reason = 'Multiple reviews in the latest eligible quarter.'
        elif value is None:
            reason = 'No recorded rating on the 1–5 scale.'
        coverage = dict(start=str(period.start), end=str(period.end), cutoff=str(min(period.end, observed)))
        if value is not None and comparator is None:
            coverage['comparison_gap'] = ('No earlier quarter.' if not prior else 'Multiple earlier reviews.'
                                          if len(prior) > 1 else 'Earlier rating missing or outside 1–5.')
        metrics.append(metric(key=field, definition=f'{label.capitalize()} rating in the latest eligible quarter.',
                              unit='rating points', value=value, coverage=coverage, exclusions=dict(exclusions),
                              sources=[reference(r) for r in latest], missing_reason=reason, comparator=comparator))
        if value is not None and not sentences:
            formatted = format(Decimal(str(value)).normalize(), 'f')
            sentence = f'The {latest[0].title} {label} rating was {formatted} out of 5'
            if comparator:
                delta = Decimal(str(value)) - Decimal(str(previous))
                if delta:
                    points = format(abs(delta).normalize(), 'f')
                    sentence += (f', {points} rating {plural(abs(delta), "point")} '
                                 f'{"higher" if delta > 0 else "lower"} than {comparator.period}')
                else:
                    sentence += f', unchanged from {comparator.period} (0 rating points)'
            sentences.append(sentence + '.')
    return metrics, sentences


def annual_snapshot(repository: BriefRepository, scope, profile: str, period: Period, observed: date) -> Overview:
    bundle = repository.workspace.overview_records(scope.actor, scope.employee_id)
    facts = repository.profile_facts(scope.actor, scope.employee_id)
    if (bundle.employee.employee_id != scope.employee_id or facts['employee_id'] != scope.employee_id
            or facts['display_name'] != profile):
        raise ValueError('Inconsistent employee snapshot')
    records = sorted(bundle.records, key=lambda r: r.record_id)
    counts = Counter(r.category for r in records)
    if any(counts[k] != bundle.counts.get(k) for k in ('tasks', 'goals', 'training', 'reviews')):
        raise ValueError('Incomplete overview population')
    metric = partial(Metric, scope=scope.employee_id, as_of=observed)
    metrics, sentences = profile_summary(facts, observed, metric)
    activity, activity_text = annual_activity(records, period, metric)
    reviews, review_text = review_summary(records, period, observed, metric)
    if activity_text:
        # The status clauses describe the read date even for a historical review year.
        sentences.append(f'Counts reflect statuses observed on {format_overview_date(observed)}.')
    wording = ' '.join(sentences + activity_text + review_text)
    return Overview(original_text=wording, display_text=wording, template_version=TEMPLATE,
                    as_of=observed, metrics=metrics + activity + reviews)
