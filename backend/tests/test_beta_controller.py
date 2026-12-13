"""V2 controller contracts at the provider, dispatch and answer boundaries."""
import json
from types import SimpleNamespace

import pytest

from app.ai.alpha import CATEGORIES, REGISTRY, validate_references
from app.ai.alpha_models import InterpretationRequest, Q12Arguments
from app.ai.alpha_transport import prepare_request
from app.ai.prompt_stats import prompt_component_bytes
from app.ai.turn_capabilities import TurnPayload, capabilities
from test_orchestration_analytics import setup


@pytest.mark.parametrize('pending,final_only,grant,prior,slots', [
    (False, False, CATEGORIES, (), 6),
    (False, False, {'project_tasks'}, ('task_evidence',), 4),
    (False, False, {'employee_training'}, (), 2),
    (True, False, CATEGORIES, (), 3),
    (True, False, CATEGORIES, ('q12_results',), 1),
    (False, True, CATEGORIES, ('review_comparison',), 0),
])
def test_turn_matrix(pending, final_only, grant, prior, slots):
    artifacts = [SimpleNamespace(tool=t, payload=SimpleNamespace(kind=t)) for t in prior]
    refs = frozenset({(1, 2, 'Q04')}) if prior == ('q12_results',) else frozenset()
    args = dict(turns_left=2, dispatches_left=slots, calls_left=3, final_only=final_only,
                pending=pending, enabled=pending, correction='retry' if final_only else None,
                selection=InterpretationRequest(items=['Q04']) if pending else None)
    view = capabilities(grant, artifacts, refs, **args)
    assert view == capabilities(grant, artifacts, refs, **args)
    payload = TurnPayload(view, question='é—文', results=[{'tool':t} for t in prior])
    if view.tools:
        payload['registry'] = {t:REGISTRY[t].description for t in view.tools}
    if pending:
        payload['interpretation_pending'] = {'selection':{'items':['Q04'], 'topics':[]}}
    prepared = prepare_request(payload)
    schema = prepared.schema
    defs = schema['$defs']
    assert set(view.tools) == {d['properties']['tool']['const'] for d in defs.values()
                               if 'tool' in d.get('properties', {})}
    assert ('Final' in defs) == view.final_allowed
    if final_only:
        assert set(defs) == {'Section','Final'}
        assert 'equally weight' in prepared.messages[0]['content']
    else:
        assert defs['StructuredPlan']['properties']['calls']['maxItems'] == slots
    if 'task_evidence' in prior:
        assert not {'task_evidence','text_sql'}.intersection(view.tools)
    if pending:
        assert defs['Q12Arguments']['properties']['operation']['enum'] == list(view.q12_operations)
        interpretation = defs['InterpretationRequest']['properties']
        assert interpretation['items']['items']['enum'] == ['Q04']
        assert interpretation['items']['minItems'] == 1 and interpretation['topics']['maxItems'] == 0
    if grant == {'employee_training'}:
        assert defs['EmployeeArguments']['properties']['operation']['enum'] == ['training_completion']
        assert 'Use Q12 interpretation' not in prepared.messages[0]['content']
    assert 'é—文' in prepared.messages[1]['content']
    assert json.loads(prepared.messages[1]['content']) == payload
    assert sum(prompt_component_bytes(prepared.messages,payload,prepared.schema_bytes).values()) == prepared.total_bytes


@pytest.mark.parametrize('pending', [True, False])
def test_individually_seen_selectors_cannot_form_unobserved_comparison(pending):
    refs = {(1, 4, 'Q06'), (2, 5, 'Q06'), (2, 4, 'Q01')}
    args = Q12Arguments(operation='compare', survey_ids=[2,1], group_id=4, question_id='Q06')
    with pytest.raises(ValueError,match='invalid_guidance_selectors'):
        validate_references(args,refs,pending=pending)
    validate_references(args,refs | {(2,4,'Q06')},pending=pending)


def test_task119_route_replay(setup, monkeypatch):
    """Matched representation-cost fixture. The actions are scripted on both versions."""
    from unittest.mock import Mock
    from fastapi.testclient import TestClient
    from app.ai import analytics_adapters
    from app.ai.alpha import BetaAssistant
    from app.ai.team_analytics import TeamResult
    from app.services.team_analytics import q12_record
    from app.workspace_models import Record
    from test_alpha import plan
    from test_q12_context_toggle import route_app
    from test_q12_interpretation import with_interpretation
    from test_team_analytics import qrow

    question = ('What development or support needs has this employee raised in their reviews or '
                'self-assessments, and what constructive questions should I bring to our next conversation?')
    broad = tuple(q12_record(qrow(question_id=f'Q{i:02}'),600) for i in range(1,13))
    targeted = tuple(q12_record(qrow(i,question_id='Q06'),600) for i in range(1,7))
    monkeypatch.setattr(analytics_adapters.TeamAnalyticsNode, 'execute', Mock(side_effect=[
        TeamResult('success',q12=broad,results_truncated=True), TeamResult('success',q12=targeted),
        TeamResult('success',q12=targeted[:1])]))

    def narrative(self,name,args,*rest):
        assert name == 'evidence_search'
        category = args.categories[0]
        record = Record(record_id=category+':1:comments:0:8',category=category,
                        title='Fixture',fields={'snippet':'learning'})
        return dict(outcome='success',coverage='complete',gaps=[],categories=[]), [record]

    def selected(*calls):
        return with_interpretation(plan(*calls),items=('Q06',))

    def answer(payload):
        first = payload['results'][0]
        return dict(kind='final',outcome='supported',discussion_questions=[],data_gaps=[],
                    sections=[dict(text='The written record mentions learning.',result_ids=[first['result_id']],
                                   citations=[first['evidence'][0]['citation_id']])])

    monkeypatch.setattr(BetaAssistant, '_dispatch', narrative)
    searches = [('evidence_search',dict(query='development support',categories=[category]))
                for category in ('performance_reviews','self_assessments')]
    assistant, controller = setup(
        selected(*searches),
        selected(('q12_results',dict(operation='discover')),
                 ('q12_results',dict(operation='discover',question_id='Q06'))),
        selected(('q12_results',dict(operation='retrieve',survey_ids=[1],group_id=3,question_id='Q06'))),
        dict(kind='final',outcome='supported',sections=[dict(text='Invalid',citations=['bad'])],
             discussion_questions=[],data_gaps=[]), answer)
    with TestClient(route_app(assistant)) as client:
        response = client.post('/manager/reports/62/conversation', headers={'X-Demo-Employee-Id':'60'},
                               json=dict(question=question,q12_context=True))
    assert response.status_code == 200
    bundle = response.json()
    assert len(bundle['sources']) == 19 and len(bundle['execution']) == 5
    assert bundle['controller_turns'] == bundle['model_calls'] == 5
    assert bundle['content']['cited_record_ids'] == ['performance_reviews:1:comments:0:8']
    assert bundle['interpretation']['status'] == 'partial'
    assert controller.payloads[-1]['final_only']
    assert prepare_request(controller.payloads[2]).total_bytes < 30128  # Matched Alpha request.


def test_goal_and_training_route_keeps_attribution_out_of_prose(setup, monkeypatch):
    from unittest.mock import Mock
    from fastapi.testclient import TestClient
    from app.ai.analytics_adapters import EmployeeAnalyticsNode
    from app.ai.employee_analytics import AnalyticsResult
    from app.services.analytics import DEFINITIONS, calculate
    from app.source_registry import AnalyticsReference
    from test_alpha import plan
    from test_q12_context_toggle import route_app

    operations = ('goal_status_completion', 'training_completion')
    findings = ['All 6 of 6 goals were completed (100.0%).',
                'All 4 of 4 training assignments were completed (100.0%).']
    metrics = []
    for op, count in zip(operations, (6, 4)):
        definition = DEFINITIONS[op]
        refs = tuple(AnalyticsReference(definition.table, key, 'Example', 'Completed', ())
                     for key in range(1, 5))
        metrics.append(AnalyticsResult('success', calculate(definition, [dict(status='Completed', count=count)]),
                                       sources=refs))
    monkeypatch.setattr(EmployeeAnalyticsNode, 'execute', Mock(side_effect=metrics))

    def final(payload):
        sections = []
        for finding, result in zip(findings, payload['results']):
            ids = [s['citation_id'] for s in result['evidence']]
            rid = result['result_id']
            sections.append(dict(text=f"{finding} [{', '.join(ids)}] Result ID: {rid}",
                                 result_ids=[rid], citations=ids))
        schema = prepare_request(payload).schema['$defs']['Section']['properties']
        assert schema['result_ids']['items']['enum'] == [r['result_id'] for r in payload['results']]
        assert schema['citations']['items']['enum'] == [i for s in sections for i in s['citations']]
        return dict(kind='final', outcome='supported', sections=sections, discussion_questions=[], data_gaps=[])

    assistant, _ = setup(plan(*(('employee_analytics', dict(operation=op)) for op in operations)), final)
    with TestClient(route_app(assistant)) as client:
        response = client.post('/manager/reports/62/conversation', headers={'X-Demo-Employee-Id':'60'},
                               json={'question':'Summarize all-time goal status and training completion using the recorded counts and denominators.'})
    assert response.status_code == 200
    result = response.json()
    assert result['model_calls'] == 2
    assert result['content']['answer'] == '\n\n'.join(findings)
    assert result['content']['cited_record_ids'] == [s['record_id'] for s in result['sources']]
    for i, (section, component, artifact) in enumerate(zip(result['sections'], result['components'], result['results'])):
        assert section['text'] == component['text'] == findings[i]
        assert section['result_ids'] == component['result_ids'] == [artifact['result_id']]
        assert section['citations'] == component['source_ids'] == artifact['source_ids']
        assert len(section['citations']) == 4


@pytest.mark.parametrize('text', [
    'One record [employee_goals:999] Result ID: result:current:1',
    'Consult result:other:2 for the details.',
    'From request a123456789abcdef0123456789abcdef.',
    'The completion_status column contains Completed.',
    '[employee_goals:1] Result ID: result:current:1',
])
def test_unverified_or_embedded_metadata_requires_a_rewrite(text):
    from app.ai.answer_prose import finding_prose
    with pytest.raises(ValueError, match='technical_answer_text'):
        finding_prose(text, ['employee_goals:1'], ['result:current:1'])


@pytest.mark.parametrize('field', ['discussion_questions', 'data_gaps', 'sections'])
def test_technical_prose_uses_one_final_rewrite(setup, monkeypatch, field):
    from unittest.mock import Mock
    from app.ai.analytics_adapters import EmployeeAnalyticsNode
    from app.ai.employee_analytics import AnalyticsResult
    from app.services.access import Actor
    from app.services.analytics import DEFINITIONS, calculate
    from test_alpha import plan
    from test_orchestration_analytics import answer_for

    metric = calculate(DEFINITIONS['goal_status_completion'], [dict(status='Completed', count=2)])
    node = Mock(return_value=AnalyticsResult('success', metric))
    monkeypatch.setattr(EmployeeAnalyticsNode, 'execute', node)

    def faulty(payload):
        action = answer_for(payload)
        if field == 'sections':
            action[field][0]['text'] = 'Both employee_goals rows show completion.'
        else:
            action[field] = ['Check employee_goals for details.']
        return action

    def rewrite(payload):
        assert payload['final_only'] and 'plain language' in payload['protocol_error']
        action = answer_for(payload)
        action['sections'][0]['text'] = 'Both goals were completed.'
        return action

    assistant, _ = setup(plan(('employee_analytics', dict(operation='goal_status_completion'))), faulty, rewrite)
    result = assistant.answer(Actor(60, 'manager'), 62, 'How many goals were completed?')
    assert result.content.answer == 'Both goals were completed.'
    assert result.model_calls == 3
    node.assert_called_once()
