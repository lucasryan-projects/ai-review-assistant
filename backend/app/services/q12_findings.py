"""Descriptive team findings from item-level aggregate frequency distributions."""
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from .workspace import preceding_survey
from ..workspace_models import EngagementSurvey

VERSION = 'team-q12.1'
HIGH, LOW = 4, 3
MEAN_GAP, SUBSTANTIAL, CHANGE = .25, .50, .20
PERSISTENT_STEP, COUNT_SHIFT = .05, .25
RATE_GAP, DIVIDED = 10, 25
RELIABLE_N, SAFE_CELL = 20, 5
TOLERANCE = .005000001
PANELS = ('strengths', 'focus', 'watch')
PanelName = Literal['strengths', 'focus', 'watch']


def statistics(row):
    counts = [row[f'score_{i}_count'] for i in range(1, 6)]
    n, mean = row['response_count'], row['mean_score']
    valid = n is not None and n > 0 and all(c is not None and c >= 0 for c in counts) and sum(counts) == n
    rates = {}
    if valid:
        rates = {f'score_{i}': 100 * c / n for i, c in enumerate(counts, 1)}
        rates.update(favorable=100 * sum(counts[3:]) / n, unfavorable=100 * sum(counts[:2]) / n,
                     strongly_favorable=rates['score_5'])
        derived = sum(i * c for i, c in enumerate(counts, 1)) / n
        if mean is not None and abs(mean - derived) > TOLERANCE:
            mean = None
    if mean is None or not 1 <= mean <= 5 or n == 0:
        mean = None
    return dict(mean=mean, rates=rates, n=n, counts=counts, source=row)


def differences(current, reference):
    values = {}
    if current['mean'] is not None and reference['mean'] is not None:
        values['mean'] = float(Decimal(str(current['mean'])) - Decimal(str(reference['mean'])))
    for key in current['rates'].keys() & reference['rates'].keys():
        values[key] = float(Decimal(str(current['rates'][key])) - Decimal(str(reference['rates'][key])))
    return values


@dataclass(frozen=True)
class Candidate:
    panel: PanelName
    item: str
    hierarchy: str
    metric: str
    value: float
    label: str
    claims: tuple[str, ...]
    priority: tuple
    preliminary: bool
    sources: tuple
    periods: tuple
    reference: str
    publish_value: bool
    limitations: tuple[str, ...]

    @property
    def id(self):
        return f'{self.panel}.{self.item}.{self.metric}'


def historical_contrasts(records, waves, groups, team):
    """All accessible team snapshots, their unique recorded benchmarks and adjacent periods."""
    calendar = list(waves.values())
    previous = {sid: preceding_survey(wave, calendar) for sid, wave in waves.items()}
    benchmarks = [next(iter(ids)) for kind, ids in groups.items() if
                  kind in ('Company', 'Department') and len(ids) == 1]
    comparisons = {}
    for key, stat in records.items():
        sid, group_id, item = key
        if group_id != team:
            continue
        references = [(sid, gid, item) for gid in benchmarks]
        if previous[sid]:
            references.append((previous[sid].survey_id, team, item))
        for ref in references:
            if ref in records:
                comparisons[key, ref] = differences(stat, records[ref])
    return comparisons


def analyze(rows, survey_id, guidance):
    waves, groups, records = {}, {}, {}
    for row in rows:
        sid, gid, item = row['survey_id'], row['group_id'], row['question_id']
        waves[sid] = EngagementSurvey(
            **{k: row[k] for k in ('survey_id', 'start_date', 'end_date', 'reporting_period')}, respondent_count=None)
        groups.setdefault(row['group_type'], set()).add(gid)
        if item:
            records[sid, gid, item] = statistics(row)
    team, = groups['Team']
    current = waves[survey_id]
    previous = preceding_survey(current, list(waves.values()))
    older = preceding_survey(previous, list(waves.values())) if previous else None
    candidates = []
    contrasts = historical_contrasts(records, waves, groups, team)
    coverage = dict.fromkeys(PANELS, 0)
    for item, guide in guidance.items():
        key = (survey_id, team, item)
        stat = records.get(key)
        if not stat:
            continue
        mean, rates = stat['mean'], stat['rates']
        title = guide.meaning.rstrip('.')

        def add(panel, metric, value, label, observation, rank, refs=(), reference='selected team'):
            keys = (key, *refs)
            preliminary = any((records[k]['n'] or 0) < RELIABLE_N for k in keys)
            wave_counts = [records[k]['n'] for k in keys if k[0] != survey_id]
            shifted = any(n and stat['n'] and abs(stat['n'] - n) / n >= COUNT_SHIFT for n in wave_counts)
            limitations = []
            if preliminary:
                limitations.append('limited_item_denominator')
            if shifted:
                limitations.append('response_count_changed_by_at_least_one_quarter')
            if wave_counts:
                limitations.append('respondent_composition_unknown')
            if reference.startswith('inclusive'):
                limitations.append('overlapping_population')
            if any(not records[k]['rates'] for k in keys):
                limitations.append('unverified_response_mix')
            preliminary = preliminary or shifted or 'unverified_response_mix' in limitations
            prefix = 'The available responses suggest ' if preliminary else ''
            sentence = prefix + (observation[0].lower() + observation[1:] if preliminary else observation)
            if panel == 'focus':
                action = ('Try thanking someone for a specific contribution while the work is fresh.'
                          if item == 'Q04' else guide.actions[0])
                sentence += ' ' + action
            alternative = sentence
            if panel == 'focus' and guide.questions:
                alternative = sentence.removesuffix(action) + 'Try asking the team “' + guide.questions[0] + '”'
            elif panel == 'strengths':
                alternative = sentence.replace('scored highly and above', 'was rated highly, exceeding').replace(
                    'received a high average rating', 'stood out for high ratings')
            elif wave_counts:
                alternative = sentence.replace('The responding groups may differ.', 'Who responded may have changed.')
            claims = tuple(dict.fromkeys((sentence, alternative)))
            periods = tuple(dict.fromkeys(waves[k[0]].reporting_period for k in keys))
            can_display = all((records[k]['n'] or 0) >= SAFE_CELL for k in keys)
            candidates.append(Candidate(panel, item, guide.hierarchy, metric, value, label, claims, (not preliminary, *rank),
                                        preliminary, keys, periods, reference, can_display, tuple(limitations)))

        adequate = mean is not None and bool(rates) and (stat['n'] or 0) >= RELIABLE_N
        if adequate:
            coverage['strengths'] += 1
            coverage['focus'] += 1
        comparators = []
        for kind in ('Department', 'Company'):
            ids = groups.get(kind, set())
            if len(ids) != 1:
                continue
            ref = (survey_id, next(iter(ids)), item)
            if ref in records:
                delta = contrasts[key, ref]
                for measure in ('favorable', 'unfavorable'):
                    if not all(safe_rate(s, measure) for s in (stat, records[ref])):
                        continue
                    d = delta[measure]
                    advantage = d if measure == 'favorable' else -d
                    if abs(d) < RATE_GAP or mean is None:
                        continue
                    panel = 'strengths' if advantage > 0 else 'focus'
                    if (panel == 'strengths') != (mean >= HIGH):
                        continue
                    kind_label = kind.lower()
                    word = 'higher' if d > 0 else 'lower'
                    add(panel, f'{kind_label}-{measure}', d, f'percentage points {measure} vs inclusive {kind_label}',
                        f'The share of {measure} ratings for {title.lower()} was {word} than the {kind_label} average.',
                        (1.5, abs(d) >= 2 * RATE_GAP, abs(d), 0), (ref,), f'inclusive {kind_label}')
                if 'mean' in delta:
                    comparators.append((delta['mean'], kind.lower(), ref))
        if mean is not None:
            for panel, direction in [('strengths', 1), ('focus', -1)]:
                signed = [(d * direction, kind, ref) for d, kind, ref in comparators]
                gap, kind, ref = max(signed, default=(0, '', None))
                strong = mean >= HIGH
                if panel == 'strengths' and not strong or panel == 'focus' and (
                        strong or mean > LOW and gap < MEAN_GAP):
                    continue
                if gap >= MEAN_GAP:
                    reference = f'inclusive {kind}'
                    label = f'points vs {reference}'
                    word = 'above' if direction == 1 else 'below'
                    observation = f'{title} scored {word} the {kind} average this wave.'
                    if direction == 1:
                        observation = f'{title} scored highly and above the {kind} average this wave.'
                    add(panel, kind, gap * direction, label, observation,
                        (2, gap >= SUBSTANTIAL, direction * mean, gap), (ref,), reference)
                else:
                    level = 'high' if strong else 'low'
                    add(panel, 'mean', mean, 'out of 5 this wave', f'{title} received a {level} average rating.',
                        (1, False, direction * mean, 0))
        hist = (previous.survey_id, team, item) if previous else None
        if hist in records:
            prev = records[hist]
            delta = contrasts[key, hist]
            if 'mean' in delta:
                if adequate and prev['rates'] and (prev['n'] or 0) >= RELIABLE_N:
                    coverage['watch'] += 1
                d = delta['mean']
                prior = (older.survey_id, team, item) if older else None
                earlier = differences(prev, records[prior]).get('mean') if prior in records else None
                sustained = (earlier is not None and earlier * d > 0 and min(abs(earlier), abs(d)) >= PERSISTENT_STEP
                             and abs(earlier + d) >= CHANGE)
                if sustained or abs(d) >= CHANGE:
                    baseline = older if sustained else previous
                    change = differences(stat, records[prior])['mean'] if sustained else d
                    word = 'rose' if d > 0 else 'fell'
                    span = 'in each of the last two comparisons' if sustained else 'since the preceding wave'
                    add('watch', 'change', change, f'points since {baseline.reporting_period}',
                        f'The average for {title.lower()} {word} {span}. The responding groups may differ.',
                        (3 if sustained else 2, abs(change)), (hist, prior) if sustained else (hist,),
                        'team two waves earlier' if sustained else 'preceding team wave')
            for measure in ('favorable', 'unfavorable', 'strongly_favorable'):
                d = delta.get(measure, 0)
                if abs(d) >= RATE_GAP and all(safe_rate(s, measure) for s in (stat, prev)):
                    word = 'rose' if d > 0 else 'fell'
                    description = measure.replace('_', ' ')
                    add('watch', measure, d, f'percentage points {description} since {previous.reporting_period}',
                        f'The share of {description} ratings for {title.lower()} {word}. Respondents may differ between waves.',
                        (1, abs(d)), (hist,), 'preceding team wave')
        if rates:
            if rates['favorable'] >= DIVIDED and rates['unfavorable'] >= DIVIDED and all(
                    safe_rate(stat, m) for m in ('favorable', 'unfavorable')):
                add('watch', 'divided', rates['unfavorable'], '% unfavorable this wave',
                    f'Ratings for {title.lower()} were divided this wave, with both favorable and unfavorable responses.',
                    (0, min(rates['favorable'], rates['unfavorable'])))
    # Bound model alternatives while retaining the complete private analysis.
    options = {p: sorted((c for c in candidates if c.panel == p), key=lambda c: c.id) for p in PANELS}
    for panel in PANELS:
        by_item = {}
        for candidate in sorted(options[panel], key=lambda c: c.priority, reverse=True):
            by_item.setdefault(candidate.item, candidate)
        options[panel] = list(by_item.values())[:3]
    audit = {
        'items': [dict(key=k, mean=v['mean'], rates=v['rates'], n=v['n']) for k, v in records.items()],
        'contrasts': [dict(current=k[0], reference=k[1], differences=v) for k, v in contrasts.items()],
        'candidates': [dict(id=c.id, source_keys=c.sources, periods=c.periods, preliminary=c.preliminary,
                            reference=c.reference, value=c.value, label=c.label, limitations=c.limitations) for c in
                       candidates],
        'coverage': coverage,
        'limits': ['Aggregate ordinal responses; survey-time membership and respondent linkage unavailable.',
                   'Benchmarks include the team. Coverage and counts can change between waves.'],
    }
    return options, coverage, audit


def safe_rate(stat, measure):
    if not stat['rates']:
        return False
    counts = stat['counts']
    count = {'favorable': sum(counts[3:]), 'unfavorable': sum(counts[:2]), 'strongly_favorable': counts[4]}[measure]
    return min(count, stat['n'] - count) >= SAFE_CELL
