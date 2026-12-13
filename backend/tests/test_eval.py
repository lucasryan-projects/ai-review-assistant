"""Offline operator workflow and route/record contract checks."""
import copy
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.ai import activity_log, alpha
from app.ai.eval import fixtures, review, runner, storage
from app.ai.eval.contracts import adapt, audit_usage
from app.ai.eval.summary import summarize
from app.config import Settings
from app.main import create_app
from test_demo import URL, fixture_app


def stub(case_id):
    case = storage.cases()[case_id]
    status, body, _, events = fixtures.response(case, 1, 1)
    return case, status, body, events, fixtures.references(case)


def test_full_plan_and_default_exclusions():
    plan = runner.plan()
    assert len(plan['selected']) == 48
    assert plan['logical_requests'] == 96
    assert set(plan['excluded']) == {'Q49', 'Q50'}
    with pytest.raises(ValueError, match='non-excluded'):
        runner.plan(['Q50'])


def test_typed_counts_dates_and_separate_citation_and_result_ids():
    case, status, body, events, reference = stub('Q01')
    parsed = adapt(status, body, case, events, reference)
    assert parsed['reason'] == 'ok'
    assert parsed['citation_total'] == parsed['citation_matched'] == 2
    assert parsed['usage']['status'] == 'attributed'
    assert all(check['matches'] for check in parsed['references']['checks'])
    body['sources'][0]['date'] = '2026-08-16'
    assert adapt(status, body, case, events, reference)['references']['checks'][0]['matches'] is False
    wrong = copy.deepcopy(reference)
    wrong['sources']['project_tasks:9001']['employee_id'] = 69
    assert adapt(status, body, case, events, wrong)['reason'] == 'invalid_evidence_scope_or_link'
    wrong = copy.deepcopy(reference)
    wrong['sources']['project_tasks:9001']['category'] = 'manager_notes'
    assert adapt(status, body, case, events, wrong)['reason'] == 'invalid_evidence_scope_or_link'
    body['sections'][0]['citations'] = [body['results'][0]['result_id']]
    assert adapt(status, body, case, events, reference)['answer'] is None
    body.pop('assistant_generation')
    assert adapt(status, body, case, events, reference)['reason'] == 'invalid_beta_contract'


def test_q12_group_and_percentage_reference():
    case, status, body, events, reference = stub('Q19')
    parsed = adapt(status, body, case, events, reference)
    assert parsed['answer']['partial']
    assert parsed['citation_status'] == 'required_missing'
    assert parsed['references']['checks'][0]['matches']
    q12 = body['results'][0]['payload']['result']['q12'][0]
    q12['top_box_pct'] = 57
    assert not adapt(status, body, case, events, reference)['references']['checks'][0]['matches']
    q12['reference']['group_id'] = 999
    assert adapt(status, body, case, events, reference)['answer'] is None
    case, status, body, events, reference = stub('Q45')
    assert adapt(status, body, case, events, reference)['citation_status'] == 'inapplicable'


def test_scope_route_rejects_without_provider_calls(monkeypatch, tmp_path):
    monkeypatch.setattr(activity_log, 'LOG_DIRECTORY', tmp_path)
    monkeypatch.setattr(runner, 'LOG_DIRECTORY', tmp_path)
    monkeypatch.setattr(alpha, 'authorize', Mock(return_value='denied'))
    factory = Mock(side_effect=AssertionError('The denial must precede provider configuration'))
    monkeypatch.setattr(alpha.TextSqlSettings, 'from_environment', factory)
    settings = Settings(database_url=URL, demo_identity_enabled=True, demo_diagnostics=True,
                        orchestration_alpha=True, save_agent_logs=True)
    configured = create_app(settings)
    configured.state.demo_service.repository = fixture_app()[1]
    case = storage.cases()['Q46']
    started = storage.utc_now()
    with TestClient(configured) as client:
        path = f'/manager/reports/{case.employee_id}/conversation'
        headers = {'X-Demo-Employee-Id': '60'}
        payload = {'question': case.question, 'q12_context': False}
        denial = client.post(path, headers=headers, json=payload)
        missing_route = client.post(path + '/missing', headers=headers, json=payload)
        invalid_identity = client.post(path, headers={'X-Demo-Employee-Id': '2'}, json=payload)
    events = runner.activity_events(denial.headers['X-Request-Id'], started)
    assert adapt(denial.status_code, denial.json(), case, events)['denial_verified']
    assert not adapt(denial.status_code, denial.json(), case)['denial_verified']
    assert not adapt(404, {**denial.json(), 'sources': [{}]}, case, events)['denial_verified']
    assert not any(adapt(response.status_code, response.json(), case)['denial_verified']
                   for response in (missing_route, invalid_identity))
    with TestClient(create_app(settings.model_copy(update={'demo_identity_enabled': False}))) as client:
        disabled = client.post(path, headers=headers, json=payload)
    assert not adapt(disabled.status_code, disabled.json(), case)['denial_verified']
    factory.assert_not_called()


@pytest.mark.parametrize(('status', 'code', 'failure'), [
    (429, None, 'rate_limit'), (503, 'model_rate_limited', 'rate_limit'),
    (503, 'model_timeout', 'timeout'), (503, 'invalid_plan', 'validation'),
    (503, 'budget_exhausted', 'execution_limit'), (503, 'model_authentication', 'configuration'),
])
def test_http_failure_types(status, code, failure):
    case = storage.cases()['Q01']
    body = {'detail': {'code': 'alpha_unavailable', 'message': f'Private provider text ({code})'}}
    parsed = adapt(status, body, case)
    assert parsed['failure_type'] == failure
    assert 'Private provider text' not in json.dumps(parsed)


def test_usage_and_judge_validation():
    _, _, _, events, _ = stub('Q01')
    assert audit_usage(events + [events[0]])['status'] == 'ambiguous'
    assert audit_usage(events, expected_calls=2)['status'] == 'ambiguous'
    assert audit_usage([])['status'] == 'missing'
    rating = fixtures.judge('Q01')
    for bad in [{**rating, 'policy_violation': None}, {**rating, 'reason': ' '},
                {**rating, 'scores': {**rating['scores'], 'accuracy': 4.5}},
                {k: v for k, v in rating.items() if k != 'unsupported_claims'}]:
        with pytest.raises(ValueError):
            review.JudgeRating.model_validate(bad)


def test_judge_reads_checkout_prompt_from_another_directory(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    prompt = storage.ROOT / 'docs' / 'ai' / 'evaluation' / 'judge_prompt.md'
    client = Mock()
    client.responses.create.return_value = SimpleNamespace(
        status='completed', output_text=storage.encoded(fixtures.judge('Q01')), usage=None,
    )

    result = review.call_judge(client, 'fixture-deployment', {'case_id': 'Q01'})

    assert result['status'] == 'usable'
    request = client.responses.create.call_args.kwargs
    assert request['input'][0] == {
        'role': 'system',
        'content': prompt.read_text(encoding='utf-8') + '\n' + storage.encoded(storage.RUBRIC),
    }


def test_offline_manifest_retry_blinding_and_aggregate(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, 'RUNS', tmp_path / 'runs')
    monkeypatch.setattr(storage.subprocess, 'run', Mock(return_value=SimpleNamespace(returncode=0)))
    monkeypatch.setattr(storage, 'fingerprint', lambda: {'revision': 'fixture', 'dirty': False})
    monkeypatch.setattr(runner, 'fingerprint', storage.fingerprint)
    args = SimpleNamespace(cases=None, repeats=2, live=False, q12_context=None, references=None)
    first, second = runner.start(args), runner.start(args)
    assert first != second
    assert first.stat().st_mode & 0o777 == 0o700
    assert runner.run(first) == 0
    before = storage.selected_attempts(first)
    assert before['Q33', 1][0]['status'] == 429
    assert before['Q33', 2][0]['status'] == 503
    assert runner.run(first, retry=True) == 0
    assert runner.run(first, retry=True) == 0
    assert storage.selected_attempts(first)['Q33', 1][0] == before['Q33', 1][0]
    summarize(first)
    initial = storage.read(next(first.glob('summary-*.json')))
    assert initial['finalized_executed_pass_rate'] is None
    assert review.judge(first, SimpleNamespace(live=False)) == 0
    review.packet(first, fixture_ratings=True)
    packet = storage.read(next((first / 'reviews').glob('packet-*.json')))
    assert {row['case_id'] for row in packet['cases']} >= {'Q19', 'Q37', 'Q38'}
    assert all('scores' not in row and 'fallback_answer' in row['answer'] for row in packet['cases'])
    ratings = next((first / 'reviews').glob('ratings-*.json'))
    summarize(first, ratings)
    report = next(storage.read(path) for path in first.glob('summary-*.json')
                  if storage.read(path)['finalized_executed_pass_rate'] is not None)
    assert report['pass_counts'] == dict(passed=12, failed=6, unscored=0, executed=18)
    assert report['attempts'] == 20
    assert report['distinct_coverage'] == [9, 50]
    assert report['model_backed_http_200'] == [10, 12]
    assert report['expected_verified_denials'] == [6, 6]
    assert report['citation_membership'] == [4, 4]
    assert report['cited_answers'] == 2
    assert report['paired_ratings']['grounding'] == dict(paired=10, exact=8, within_one=10)
    assert report['success_latency_seconds']['median'] == 8.5
    assert report['success_latency_seconds']['p95'] == 11


def test_packet_bounds_preserve_fallback_text():
    case, status, body, events, reference = stub('Q01')
    row = adapt(status, body, case, events, reference)
    row.update(case_id=case.id, repeat=1, attempt=1)
    row['answer']['content']['answer'] = 'Z' * 10_000
    row['answer']['results'] *= 200
    packet = review.evidence(case, row, reference)
    assert len(storage.encoded(packet).encode()) <= review.EVIDENCE_BYTE_LIMIT
    assert packet['truncation']
    assert packet['answer']['fallback_answer'].endswith('[truncated]')
