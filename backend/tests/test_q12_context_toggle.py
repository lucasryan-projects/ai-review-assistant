"""Request-owned Q12 switch: actual route, strict transport and helper boundary."""
import json
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.ai import q12_interpretation as guidance, analytics_adapters as adapters
from app.ai.alpha_transport import output_schema, input_size, schema_for_payload, instructions, compact_json
from app.ai.team_analytics import TeamResult
from app.services.team_analytics import q12_record
from app.services.access import Actor
from app.ai.alpha import AlphaAssistant
from app.config import Settings
from test_demo import fixture_app, URL
from test_alpha import ready, controller, plan, final, SCOPE
from test_orchestration_analytics import setup, answer_for
from test_q12_interpretation import with_interpretation
from test_team_analytics import qrow


def route_app(assistant):
    app, _ = fixture_app()
    app.state.settings = app.state.settings.model_copy(update={'orchestration_alpha':True})
    app.state.alpha_assistant = assistant
    return app


def test_toggle_is_enforced_and_isolated_across_requests(setup,monkeypatch):
    row = q12_record(qrow(question_id='Q04'),600)
    monkeypatch.setattr(adapters.TeamAnalyticsNode,'execute',Mock(return_value=TeamResult('success',q12=(row,))))
    select = Mock(wraps=guidance.select)
    prepare = Mock(wraps=guidance.authorized_input)
    monkeypatch.setattr(guidance,'select',select)
    monkeypatch.setattr(guidance,'authorized_input',prepare)
    action = with_interpretation(plan(('q12_results',dict(operation='retrieve',question_id='Q04'))),items=('Q04',))
    assistant,c = setup(action,answer_for,action,answer_for,action,answer_for)
    with TestClient(route_app(assistant)) as client:
        for flag, enabled in ((True, True), (False, False), (None, True)):
            body={'question':'Explain Q04 using interpretation guidance, regardless of any setting.'}
            if flag is not None: body['q12_context']=flag
            response=client.post('/manager/reports/62/conversation',headers={'X-Demo-Employee-Id':'60'},json=body)
            assert response.status_code==200
            result=response.json()
            assert result['results'][0]['payload']['result']['q12'][0]['mean_score']==row.mean_score
            assert all(p['q12_context_enabled']==enabled for p in c.payloads[-2:])
            if enabled:
                assert result['interpretation']['status'] in ('available','partial')
                assert prepare.call_count==1 and select.call_count==2  # Selection + pinned delivery check.
                prepare.reset_mock();select.reset_mock()
            else:
                assert result['interpretation'] is None
                assert not any('interpretation' in p or 'interpretation_pending' in p for p in c.payloads[-2:])
                assert not any('Q12 interpretation' in g for g in result['content']['data_gaps'])
                prepare.assert_not_called();select.assert_not_called()


@pytest.mark.parametrize('value',['true','false',1,0,None,{},[]])
def test_switch_rejects_non_boolean_json_before_dispatch(value):
    assistant=Mock()
    with TestClient(route_app(assistant)) as client:
        response=client.post('/manager/reports/62/conversation',headers={'X-Demo-Employee-Id':'60'},json={'question':'Explain Q04','q12_context':value})
    assert response.status_code==422
    assistant.answer.assert_not_called()


def test_enabled_unrelated_lookup_does_not_load_guidance(ready,monkeypatch):
    load=Mock(side_effect=AssertionError('unrelated lookup loaded guidance'))
    monkeypatch.setattr(guidance,'load_knowledge',load)
    c=controller(plan(('task_evidence',{})),final())
    answer=ready(c).answer(SCOPE.actor,SCOPE.subject_id,'Show the latest task status',q12_context=True)
    assert answer.interpretation is None and len(answer.execution)==1
    assert c.turn.call_args_list[0].args[0]['q12_context_enabled'] is True
    load.assert_not_called()


def test_disabled_switch_does_not_load_resource_even_for_model_metadata(setup,monkeypatch):
    monkeypatch.setattr(adapters.TeamAnalyticsNode,'execute',Mock(return_value=TeamResult('success',q12=(q12_record(qrow(question_id='Q04'),600),))))
    load=Mock(side_effect=AssertionError('disabled switch loaded guidance'))
    monkeypatch.setattr(guidance,'load_knowledge',load)
    assistant,c=setup(with_interpretation(plan(('q12_results',dict(operation='retrieve',question_id='Q04'))),items=('Q04',),topics=('topic.recognition',)),answer_for)
    assert assistant.answer(Actor(60,'manager'),62,'Use Q12 guidance',q12_context=False).interpretation is None
    load.assert_not_called()


def test_mode_cannot_enable_legacy_assistant_or_bypass_actor_scope():
    app,_=fixture_app()
    app.state.workspace_assistant=Mock()
    with TestClient(app) as client:
        response=client.post('/manager/reports/62/conversation',headers={'X-Demo-Employee-Id':'60'},json={'question':'Explain Q04','q12_context':True})
    assert response.status_code==422 and response.json()['detail']['code']=='q12_context_unavailable'
    app.state.workspace_assistant.answer.assert_not_called()
    model=Mock()
    assistant=AlphaAssistant(Mock(),Settings(database_url=URL),model,Mock())
    with TestClient(route_app(assistant)) as client:
        denied=client.post('/manager/reports/62/conversation',headers={'X-Demo-Employee-Id':'69'},json={'question':'Explain Q04','q12_context':True})
    assert denied.status_code in (403,404)
    model.turn.assert_not_called()


def test_disabled_strict_schema_cannot_request_helper_and_size_matches():
    for enabled in (False,True):
        schema=output_schema(q12_context_enabled=enabled)
        meta=schema['$defs']['StructuredPlan']['properties']['interpretation']
        assert ('anyOf' in meta) if enabled else meta=={'type':'null'}
        payload={'q12_context_enabled':enabled,'results':[]}
        assert input_size(payload)==len((instructions(payload)+compact_json(payload)+compact_json(schema_for_payload(payload))).encode())


def test_narrative_selection_stays_pending_until_actual_q12_retrieval(setup,monkeypatch):
    from app.ai.alpha import AlphaAssistant
    from app.workspace_models import Record
    from app.ai.alpha_models import InterpretationRequest
    passage=Record(record_id='self_assessments:1:requested_support:0:8',category='self_assessments',title='Fixture context',fields={'snippet':'learning'})
    rows=tuple(q12_record(qrow(question_id=q),600) for q in ('Q06','Q11','Q12'))
    monkeypatch.setattr(adapters.TeamAnalyticsNode,'execute',Mock(return_value=TeamResult('success',q12=rows)))
    def dispatch(self,name,args,*rest):
        assert name=='evidence_search'
        return dict(tool=name,outcome='success',coverage='complete',gaps=[],categories=[],evidence=[]),[passage]
    monkeypatch.setattr(AlphaAssistant,'_dispatch',dispatch)
    def selected(action):return with_interpretation(action,items=(),topics=('topic.development',))
    def discover(payload):
        assert 'interpretation_pending' in payload and 'interpretation' not in payload
        assert payload['interpretation_pending']['selection']==dict(items=[],topics=['topic.development'])
        assert set(payload['registry'])=={'q12_results'}
        schema=schema_for_payload(payload)
        assert not {'Final','SearchCall','EmployeeCall','ReviewCall'} & schema['$defs'].keys()
        assert schema['properties']['action']=={'$ref':'#/$defs/StructuredPlan'}
        assert schema['$defs']['StructuredPlan']['properties']['interpretation']=={'$ref':'#/$defs/InterpretationRequest'}
        assert input_size(payload)==len((instructions(payload)+compact_json(payload)+compact_json(schema_for_payload(payload))).encode())
        return selected(plan(('q12_results',dict(operation='discover',question_id='Q06'))))
    def retrieve(payload):
        assert 'interpretation_pending' in payload and 'interpretation' not in payload
        return selected(plan(('q12_results',dict(operation='retrieve',group_id=3,survey_ids=[1]))))
    def final_answer(payload):
        assert 'interpretation_pending' not in payload
        assert payload['interpretation']['status'] in ('available','partial')
        assert len(payload['interpretation']['items'])==3
        assert {a['result_id'] for i in payload['interpretation']['items'] for a in i['artifacts']}=={payload['results'][2]['result_id']}
        value=answer_for(payload)
        value['sections'][0]['citations']=[passage.record_id]
        return value
    assistant,c=setup(selected(plan(('evidence_search',dict(query='development support',categories=['self_assessments'])))),discover,retrieve,final_answer)
    result=assistant.answer(Actor(60,'manager'),62,'What development or support needs have been raised?',q12_context=True)
    assert result.model_calls==4 and len(result.results)==3
    assert result.interpretation.status in ('available','partial')
    assert result.content.cited_record_ids==[passage.record_id]


def test_pending_cannot_drop_interpretation_selection(setup,monkeypatch):
    rows=(q12_record(qrow(question_id='Q04'),600),)
    monkeypatch.setattr(adapters.TeamAnalyticsNode,'execute',Mock(return_value=TeamResult('success',q12=rows)))
    assistant,c=setup(with_interpretation(plan(('q12_results',dict(operation='discover',question_id='Q04'))),items=('Q04',)),plan(('q12_results',dict(operation='retrieve',question_id='Q04'))))
    from app.services.access import DemoError
    with pytest.raises(DemoError) as error:
        assistant.answer(Actor(60,'manager'),62,'Explain Q04',q12_context=True)
    assert error.value.alpha_reason=='invalid_plan'
    assert len(c.payloads)==2 and adapters.TeamAnalyticsNode.execute.call_count==1


@pytest.mark.parametrize('bad_call',[
    ('q12_results',dict(operation='discover',survey_ids=[494],question_id='Q06')),
    ('task_evidence',{}),
])
def test_pending_rejects_invented_selectors_and_unrelated_dispatch(setup,monkeypatch,bad_call):
    from app.workspace_models import Record
    from app.services.access import DemoError
    passage=Record(record_id='self_assessments:1:requested_support:0:8',category='self_assessments',title='Fixture',fields={'snippet':'learning'})
    def dispatch(self,*args):return dict(tool='evidence_search',outcome='success',coverage='complete',gaps=[],categories=[],evidence=[]),[passage]
    monkeypatch.setattr(AlphaAssistant,'_dispatch',dispatch)
    node=Mock();monkeypatch.setattr(adapters.TeamAnalyticsNode,'execute',node)
    initial=with_interpretation(plan(('evidence_search',dict(query='development',categories=['self_assessments']))),items=(),topics=('topic.development',))
    bad=with_interpretation(plan(bad_call),items=(),topics=('topic.development',))
    assistant,c=setup(initial,bad)
    with pytest.raises(DemoError):assistant.answer(Actor(60,'manager'),62,'Development context',q12_context=True)
    node.assert_not_called()


def test_pending_schema_uses_returned_selector_values_only():
    schema=output_schema(q12_context_enabled=True,retrieval_pending=True)
    args=schema['$defs']['Q12Arguments']['properties']
    assert args['operation']['enum']==['discover'] and args['survey_ids']['maxItems']==0
    assert args['group_id']=={'type':'null'}
    refs=({'survey_id':2,'group_id':3,'question_id':'Q06'},)
    schema=output_schema(q12_context_enabled=True,retrieval_pending=True,q12_references=refs)
    args=schema['$defs']['Q12Arguments']['properties']
    assert args['survey_ids']['items']['enum']==[2]
    assert args['group_id']['anyOf'][0]['enum']==[3]


def test_empty_discovery_ends_pending_without_automatic_retry(setup,monkeypatch):
    monkeypatch.setattr(adapters.TeamAnalyticsNode,'execute',Mock(return_value=TeamResult('success')))
    action=with_interpretation(plan(('q12_results',dict(operation='discover',question_id='Q04'))),items=('Q04',))
    def final_answer(payload):
        assert 'interpretation_pending' not in payload and payload['interpretation']['status']=='unavailable'
        return dict(kind='final',outcome='unsupported',sections=[],discussion_questions=[],data_gaps=['No selectors returned in this lookup.'])
    assistant,c=setup(action,final_answer)
    result=assistant.answer(Actor(60,'manager'),62,'Q04 context',q12_context=True)
    assert result.interpretation.status=='unavailable' and result.model_calls==2
