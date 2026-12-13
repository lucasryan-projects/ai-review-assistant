"""Gap-tolerant answer assembly without relaxing factual citation or scope checks."""
import json
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.ai import alpha, activity_log
from app.ai.alpha import AlphaAssistant
from app.ai.alpha_models import Final, ToolResult, RecordPayload, PassagePayload, EmployeePayload, ReviewPayload, Q12Payload
from app.ai.employee_analytics import AnalyticsResult
from app.ai.team_analytics import TeamResult
from app.ai.evidence_search import SearchResult, Passage
from app.ai.text_sql_node import TextSqlResult
from app.services.analytics import DEFINITIONS, calculate
from app.services.access import DemoError
from app.source_registry import NarrativeReference
from app.workspace_models import Record
from test_alpha import ready, plan, SCOPE
from test_demo import fixture_app

SOURCE = Record(record_id='performance_reviews:1:comments_comm:0:5', category='performance_reviews',
                title='Communication passage', fields={'snippet': 'clear'})


def artifact(identity='gap', tool='text_sql', outcome='success', payload=None):
    payload = payload or RecordPayload(records=[])
    sources = [r.record_id for r in payload.records] if payload.kind in ('records', 'passages') else []
    return ToolResult(result_id=identity, tool=tool, operation=tool, selection={}, outcome=outcome,
                      coverage='complete' if sources else 'empty', gaps=[], source_ids=sources, payload=payload)


def finish(artifacts, sections=(), outcome='supported', gaps=()):
    f = Final(kind='final', outcome=outcome, sections=list(sections), discussion_questions=[], data_gaps=list(gaps))
    evidence = {r.record_id: r for a in artifacts if a.payload.kind in ('records', 'passages') for r in a.payload.records}
    return AlphaAssistant._finish(f, evidence, [], [], 2, 2, artifacts)


def section(identity='gap', citations=(), text='There are definitely no tasks. UNSUPPORTED PROSE'):
    return dict(text=text, citations=list(citations), result_ids=[identity])


@pytest.mark.parametrize('outcome', ['success', 'unavailable', 'invalid', 'unsupported'])
@pytest.mark.parametrize('include_gap_section', [False, True])
@pytest.mark.parametrize('declared_outcome', ['supported', 'unsupported'])
def test_mixed_lookup_preserves_finding_and_generates_safe_limitation(outcome, include_gap_section, declared_outcome):
    gap = artifact(outcome=outcome)
    passages = artifact('passages', 'evidence_search', payload=PassagePayload(records=[SOURCE], categories=[]))
    sections = ([section()] if include_gap_section else []) + [section('passages', [SOURCE.record_id], 'Communication is discussed.')]
    result = finish([gap, passages], sections, outcome=declared_outcome)
    assert result.outcome == 'supported' and result.partial
    assert len(result.sections) == 1 and result.sections[0].text == 'Communication is discussed.'
    limitation = next(c for c in result.components if c.kind == 'limitation')
    assert limitation.result_ids == ['gap'] and not limitation.source_ids
    assert ('returned no matching records' in limitation.text) == (outcome == 'success')
    assert 'does not establish absence' in limitation.text
    assert limitation.text in result.content.answer and limitation.text in result.content.data_gaps
    assert 'UNSUPPORTED PROSE' not in result.model_dump_json()
    assert result.content.cited_record_ids == [SOURCE.record_id]


@pytest.mark.parametrize('outcome', ['success', 'unavailable', 'unsupported'])
def test_only_gap_has_honest_outcome_and_no_factual_sections(outcome):
    result = finish([artifact(outcome=outcome)], [section()])
    assert result.outcome == ('supported' if outcome == 'success' else 'unsupported')
    assert result.partial and not result.sections and not result.sources
    assert [c.kind for c in result.components] == ['limitation']
    assert not result.content.cited_record_ids


def test_several_gap_links_deduplicate_in_order_without_model_prose():
    result = finish([artifact('one'), artifact('two', outcome='unavailable')], [
        dict(text='invented', citations=[], result_ids=['two', 'one', 'two']), section('one')])
    assert [c.result_ids for c in result.components] == [['two'], ['one']]
    assert 'invented' not in result.content.answer


@pytest.mark.parametrize('tool,payload', [
    ('evidence_search', PassagePayload(records=[], categories=[])),
    ('employee_analytics', EmployeePayload(result=AnalyticsResult('unavailable', gap='database_unavailable'))),
    ('review_comparison', ReviewPayload(result=TeamResult('unavailable', gap='database_unavailable'))),
    ('q12_results', Q12Payload(result=TeamResult('success'))),
])
def test_no_data_shapes_get_explicit_limitations(tool, payload):
    result = finish([artifact(tool=tool, outcome=payload.result.status if hasattr(payload, 'result') else 'success', payload=payload)], [section()])
    assert result.components[0].kind == 'limitation'
    assert not result.sections and not result.content.cited_record_ids


@pytest.mark.parametrize('counts', [[], [dict(status='Complete', count=1)], [dict(status='Not Started', count=1)]])
def test_valid_zero_null_and_nonzero_metrics_are_findings_without_samples(counts):
    metric = calculate(DEFINITIONS['task_completion'], counts)
    a = artifact(tool='employee_analytics', payload=EmployeePayload(result=AnalyticsResult('success', metric)))
    result = finish([a], [section(text='Recorded completion context.')])
    assert result.components[0].kind == 'employee_metric' and not result.partial
    assert result.results[0].payload.result.metric.completion_pct == metric.completion_pct
    assert len(result.sections) == 1 and not result.sources


@pytest.mark.parametrize('bad_section', [
    section('not-this-request'), section(citations=['invented:1']),
    dict(text='Unlinked absence claim', citations=[], result_ids=[]),
    section('populated'), section('populated', ['wrong:1']),
    section('gap', [SOURCE.record_id]),  # A valid source tied to the wrong result.
])
def test_gaps_do_not_allow_invalid_citations_or_unlinked_claims(bad_section):
    populated = artifact('populated', 'evidence_search', payload=PassagePayload(records=[SOURCE], categories=[]))
    with pytest.raises(ValueError, match='invalid_citations_or_outcome'):
        finish([artifact(), populated], [bad_section])


def test_populated_evidence_cannot_be_silently_replaced_by_only_gap():
    populated = artifact('populated', 'evidence_search', payload=PassagePayload(records=[SOURCE], categories=[]))
    with pytest.raises(ValueError, match='invalid_citations_or_outcome'):
        finish([artifact(), populated], [section()])


@pytest.mark.parametrize('task_status', ['success', 'unavailable'])
def test_route_and_activity_log_preserve_findings_and_limitations(ready, monkeypatch, tmp_path, task_status):
    ref = NarrativeReference('performance_reviews', 1, 'comments_comm', 0, 5, 'Review passage', ())
    monkeypatch.setattr(alpha.TextSqlNode, 'execute', Mock(return_value=TextSqlResult(task_status)))
    monkeypatch.setattr(alpha.EvidenceSearchNode, 'execute', Mock(return_value=SearchResult(
        'success', (Passage(ref, 'clear', 1, False),), completeness='complete')))
    monkeypatch.setattr(activity_log, 'LOG_DIRECTORY', tmp_path)

    class Controller:
        def __init__(self): self.calls = 0
        def turn(self, payload, *, timeout):
            self.calls += 1
            if not payload['results']:
                reply = plan(('text_sql', {'question': 'Show suspended tasks'}),
                             ('evidence_search', {'query': 'communication', 'categories': ['performance_reviews']}))
            else:
                task, passages = payload['results']
                reply = dict(kind='final', outcome='supported', sections=[
                    section(task['result_id']), section(passages['result_id'], [ref.passage_id], 'Communication is discussed.')],
                    discussion_questions=[], data_gaps=[])
            return json.dumps(reply).encode()

    controller = Controller()
    assistant = ready(controller)
    assistant.settings = assistant.settings.model_copy(update={'save_agent_logs': True})
    app, _ = fixture_app()
    app.state.settings = app.state.settings.model_copy(update={'orchestration_alpha': True})
    app.state.alpha_assistant = assistant
    with TestClient(app) as client:
        response = client.post('/manager/reports/7/conversation', headers={'X-Demo-Employee-Id': '60'},
                               json={'question': 'Summarize suspended tasks and communication passages separately.'})
    assert response.status_code == 200 and response.headers['cache-control'] == 'no-store'
    body = response.json()
    assert body['outcome'] == 'supported' and body['partial']
    assert [c['kind'] for c in body['components']] == ['limitation', 'passages']
    assert len(body['sections']) == 1 and controller.calls == 2  # No corrective model call.
    events = [json.loads(line) for p in tmp_path.glob('*.jsonl') for line in p.read_text().splitlines()]
    assert events[-1]['components'] == body['components']
    assert events[-1]['answer'] == body['content']['answer']
    assert 'UNSUPPORTED PROSE' not in str(events)


def test_scope_loss_still_discards_gap_answer(ready, monkeypatch):
    from test_alpha import controller
    from app.ai.sql_node import SqlResult
    monkeypatch.setattr(alpha, 'execute_task_evidence', Mock(return_value=SqlResult('success')))
    c = controller(plan(('task_evidence', {})), dict(kind='final', outcome='supported', sections=[section()], discussion_questions=[], data_gaps=[]))
    assistant = ready(c)
    alpha.authorize.side_effect = ['success', 'success', 'success', 'denied']
    with pytest.raises(DemoError) as error:
        assistant.answer(SCOPE.actor, 7, 'Show tasks')
    assert error.value.status == 404
