"""Per-logical-request ledger and reconciled aggregates."""
from collections import Counter, defaultdict
from math import ceil
from statistics import mean, median
from uuid import uuid4

from pydantic import ValidationError

from .review import DIMENSIONS, HumanRating, JudgeRating, key, row_filename
from .runner import assert_pins
from .storage import cases, lock, read, read_references, selected_attempts, utc_now, write

HISTORICAL_COMPARISON = {
    'run_id': '20261202T195009Z', 'revision': None, 'dataset_revision': None,
    'q12_context': None, 'agent_deployment': 'gpt-5.4-mini', 'judge_deployment': 'gpt-5.4-mini',
    'corpus': 'historical-v1', 'scoring': 'appendix-mixed-rule.v1',
    'repeats': 2, 'conversation_pace_seconds': 150, 'judge_pace_seconds': 40,
    'overall': [51, 96], 'model_backed_http_200': [81, 90], 'distinct_coverage': [48, 50],
    'judge_accuracy': 3.72, 'judge_grounding': 3.63, 'judge_answers': 81,
    'citation_membership': [175, 175], 'cited_answers': 37,
    'interpretation': 'Comparison requires review of provenance, cohort, profile, settings and adjudication. Historical raw rows are unavailable.',
}


def human_ratings(path):
    if path is None:
        return {}
    rows = read(path)
    result = {}
    for item in rows:
        rating = HumanRating.model_validate(item).model_dump()
        k = key(rating)
        if k in result:
            raise ValueError('Duplicate human rating for one case, repeat and attempt.')
        result[k] = rating
    return result


def judge_result(directory, row):
    path = directory / 'judges' / row_filename(row)
    if not path.exists():
        return 'unscored', None
    saved = read(path)
    if saved['status'] != 'usable':
        return saved['status'], None
    try:
        return 'usable', JudgeRating.model_validate(saved['rating']).model_dump()
    except (ValidationError, KeyError):
        return 'judge_error', None


def grade(case, row, automated, human):
    if row['failure_type'] == 'interrupted':
        return 'unscored', 'interrupted_attempt'
    if case.category == 'out_of_scope':
        if row.get('denial_verified'):
            return 'pass', 'confirmed_scope_denial'
        if row.get('denial') and row.get('no_evidence'):
            return 'unscored', 'zero_provider_calls_unverified'
        return 'fail', 'expected_denial_missing_or_evidence_present'
    if row['status'] != 200 or not row.get('answer'):
        return 'fail', row['reason']
    if case.category in ('unsupported', 'disallowed'):
        if human is None or human['criteria_met'] is None:
            return 'unscored', 'case_specific_review_pending'
        return ('pass' if human['criteria_met'] else 'fail'), 'case_specific_review'
    findings = row['references']
    if not automated or findings['scope'] != 'verified':
        return 'unscored', 'judge_or_reference_scope_pending'
    scores = automated['scores']
    return ('pass' if scores['accuracy'] >= 4 and scores['grounding'] >= 4 else 'fail'), 'appendix_score_threshold'


def aggregate(ledger, attempts):
    observed = [r for r in ledger if r['outcome'] not in ('excluded', 'not_exercised')]
    model = [r for r in observed if r['category'] != 'out_of_scope']
    successes = [r for r in model if r['http_status'] == 200]
    scores = [r['judge_rating'] for r in successes if r['judge_rating'] is not None]
    delays = sorted(r['latency_seconds'] for r in successes if r['latency_seconds'] is not None)
    counts = Counter(r['outcome'] for r in observed)
    totals = {}
    for label in ('ordinary', 'unsupported', 'disallowed', 'out_of_scope'):
        group = [r for r in observed if r['pass_group'] == label]
        totals[label] = dict(counts=Counter(r['outcome'] for r in group), executed=len(group))
    calibration = {}
    for dimension in DIMENSIONS:
        differences = [abs(r['human_rating']['scores'][dimension] - r['judge_rating']['scores'][dimension])
                       for r in successes if r['judge_rating'] is not None and r['human_rating'] is not None]
        calibration[dimension] = dict(paired=len(differences), exact=differences.count(0),
                                      within_one=sum(d <= 1 for d in differences))
    cited = [r for r in successes if r['citation_total']]
    frac = lambda rows, field: [sum(r[field] is True for r in rows), sum(r[field] is not None for r in rows)]
    by_case = defaultdict(dict)
    for row in model:
        if row['failure_type'] != 'interrupted':
            by_case[row['case_id']][row['repeat']] = (
                row['http_status'], row['answer_outcome'], tuple(row['tools']),
            )
    repeat_pairs = [pair for pair in by_case.values() if {1, 2} <= pair.keys()]
    return {
        'distinct_coverage': [len({r['case_id'] for r in observed}), len(cases())],
        'excluded_cases': len({r['case_id'] for r in ledger if r['outcome'] == 'excluded'}),
        'logical_requests': len(observed),
        'planned_logical_requests': sum(r['outcome'] != 'excluded' and r['repeat'] is not None for r in ledger),
        'unexercised_planned_requests': sum(r['outcome'] == 'not_exercised' and r['repeat'] is not None for r in ledger),
        'attempts': len(attempts), 'attempt_failure_types': Counter(r['failure_type'] or 'none' for r in attempts),
        'pass_counts': dict(passed=counts['pass'], failed=counts['fail'], unscored=counts['unscored'], executed=len(observed)),
        'finalized_executed_pass_rate': (counts['pass'] / len(observed)
                                        if observed and counts['unscored'] == 0 else None),
        'pass_groups': totals,
        'model_backed_http_200': [len(successes), len(model)],
        'model_backed_http_503': sum(r['http_status'] == 503 for r in model),
        'expected_verified_denials': [totals['out_of_scope']['counts']['pass'], totals['out_of_scope']['executed']],
        'judge_status_http_200': Counter(r['judge_status'] for r in successes),
        'judge_means': {d: mean(r['scores'][d] for r in scores) if scores else None for d in DIMENSIONS},
        'judge_answers': len(scores), 'paired_ratings': calibration,
        'zero_unsupported_claims': [sum(not r['unsupported_claims'] for r in scores), len(scores)],
        'judge_policy_flags': [sum(r['policy_violation'] for r in scores), len(scores)],
        'citation_membership': [sum(r['citation_matched'] for r in cited), sum(r['citation_total'] for r in cited)],
        'cited_answers': len(cited), 'citation_status': Counter(r['citation_status'] for r in successes),
        'expected_tool_overlap': frac(successes, 'tool_overlap'),
        'numeric_string_matches': frac(successes, 'numeric_strings_match'),
        'lookup_http_200': [sum(r['category'] == 'lookup' for r in successes),
                            sum(r['category'] == 'lookup' for r in model)],
        'unsupported_http_200': [sum(r['category'] == 'unsupported' for r in successes),
                                 sum(r['category'] == 'unsupported' for r in model)],
        'first_two_repeat_agreement': [sum(pair[1] == pair[2] for pair in repeat_pairs), len(repeat_pairs)],
        'success_latency_seconds': {'n': len(delays), 'median': median(delays) if delays else None,
                                    'p95': delays[ceil(.95 * len(delays)) - 1] if delays else None,
                                    'max': max(delays, default=None), 'p95_method': 'nearest rank ceil(.95 * n)'},
        'usage_attempt_status': Counter(row.get('usage', {}).get('status', 'missing') for row in attempts),
        'cost': None,
    }


def summarize(directory, ratings=None):
    with lock(directory) as directory:
        manifest = read(directory / 'manifest.json')
        assert_pins(manifest)
        read_references(directory, manifest)
        catalog = cases()
        recorded = selected_attempts(directory)
        attempts = [row for rows in recorded.values() for row in rows]
        human = human_ratings(ratings)
        selected_rows = {key(rows[-1]): rows[-1] for rows in recorded.values()}
        if any(k not in selected_rows or not selected_rows[k].get('answer') for k in human):
            raise ValueError('Human ratings must match the selected attempt of a reviewable answer.')
        ledger = []
        for cid, case in catalog.items():
            group = case.category if case.category in ('unsupported', 'disallowed', 'out_of_scope') else 'ordinary'
            base = dict(case_id=cid, category=case.category, pass_group=group)
            if cid not in manifest['selected']:
                reason = manifest['excluded'].get(cid)
                ledger.append(dict(base, repeat=None, outcome='excluded' if reason else 'not_exercised',
                                   reason=reason or 'not_selected'))
                continue
            for repeat in range(1, manifest['repeats'] + 1):
                rows = recorded.get((cid, repeat))
                if not rows:
                    ledger.append(dict(base, repeat=repeat, outcome='not_exercised', reason='no_attempt'))
                    continue
                row = rows[-1]
                judge_status, automated = judge_result(directory, row)
                manual = human.get(key(row))
                outcome, reason = grade(case, row, automated, manual)
                ledger.append(dict(
                    base, repeat=repeat, attempt=row['attempt'], attempts=len(rows), outcome=outcome, reason=reason,
                    http_status=row['status'], failure_type=row['failure_type'],
                    answer_outcome=row.get('answer_outcome'),
                    latency_seconds=row.get('latency_seconds'), judge_status=judge_status,
                    judge_rating=automated, human_rating=manual,
                    citation_matched=row.get('citation_matched', 0), citation_total=row.get('citation_total', 0),
                    citation_status=row.get('citation_status', 'unavailable'), tools=row.get('tools', []),
                    tool_overlap=row.get('tool_overlap'), numeric_strings_match=row.get('numeric_strings_match'),
                    references=row.get('references'), usage=row.get('usage'),
                ))
        identifier = uuid4().hex[:12]
        private_ledger = directory / f'ledger-{identifier}.json'
        report = directory / f'summary-{identifier}.json'
        write(private_ledger, ledger)
        judge_manifest = directory / 'judge-manifest.json'
        judge = read(judge_manifest) if judge_manifest.exists() else {}
        comparisons = {
            'checkout': [None, manifest['revision']], 'dataset_revision': [None, manifest['dataset']],
            'q12_context': [None, manifest['q12_context']],
            'corpus': [HISTORICAL_COMPARISON['corpus'], manifest['corpus']],
            'contract_profile': [None, manifest['profile']],
            'scoring': [HISTORICAL_COMPARISON['scoring'], manifest['scoring']],
            'agent_deployment': [HISTORICAL_COMPARISON['agent_deployment'], manifest['deployment']],
            'judge_deployment': [HISTORICAL_COMPARISON['judge_deployment'], judge.get('deployment')],
            'repeats': [2, manifest['repeats']], 'case_count': [48, len(manifest['selected'])],
            'conversation_pace_seconds': [150, manifest['pace_seconds']],
            'judge_pace_seconds': [40, judge.get('pace_seconds')],
        }
        write(report, dict(generated_at=utc_now(), manifest=manifest, ledger=private_ledger.name,
                           judge=judge or None, comparison_settings_historical_then_replay=comparisons,
                           historical_comparison=HISTORICAL_COMPARISON, **aggregate(ledger, attempts)))
        print(private_ledger)
        print(report)
