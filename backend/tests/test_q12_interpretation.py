"""TASK-117 fixtures: deterministic selection and existing request-loop integration."""
from dataclasses import replace
from time import monotonic
from unittest.mock import Mock
import pytest
from pydantic import ValidationError
from app.ai import alpha, q12_interpretation as g, analytics_adapters as adapters
from app.ai.alpha import Budget, Scope
from app.ai.alpha_models import InterpretationRequest, Plan
from app.ai.knowledge.models import SelectionInput, ArtifactReference
from app.ai.knowledge.loader import Unavailable, load_knowledge
from app.source_registry import Q12Reference
from app.ai.team_analytics import TeamResult
from app.services.team_analytics import q12_record
from app.services.access import Actor, DemoError
from test_team_analytics import qrow
from test_orchestration_analytics import setup, answer_for
from test_alpha import plan


def request(items=(), topics=(), ids=('Q06','Q11','Q12')):
    return SelectionInput(items=items, topics=topics, artifacts=tuple(ArtifactReference(
        result_id='result:fixture:1', reference=Q12Reference(1,3,i), coverage='complete_selection') for i in ids))


def select(r): return g.select(r, deadline=monotonic()+20)


def test_stable_topic_and_explicit_precedence():
    r=request(topics=('topic.development',))
    result=select(r)
    assert result == select(r)
    assert [i.item_id for i in result.items] == ['Q06','Q11','Q12']
    assert len(result.rules)==6 and len(result.suggestions)<=2
    assert len(result.model_dump_json())<=6000
    snapshot=load_knowledge().snapshot
    for i in result.items:
        original=next(x for x in snapshot.items if x.id==i.item_id)
        assert (i.meaning,i.need,i.hierarchy,i.limits)==(original.meaning,original.need,original.hierarchy,original.limits)
    assert [i.item_id for i in select(request(items=('Q11',),topics=('topic.recognition',))).items]==['Q11']
    assert select(request(items=('Q11',),topics=('topic.recognition',))).topic == 'topic.recognition'
    assert select(request(items=('Q11',),topics=('topic.preparedness',))).topic is None
    assert select(request(items=('Q04',))).status=='unavailable'
    assert select(request(topics=('topic.development',),ids=('Q06',))).status=='partial'


@pytest.mark.parametrize('field,value',[('items',('Q00',)),('topics',('topic.unknown',))])
def test_allowlists(field,value):
    with pytest.raises(ValidationError): request(**{field:value})


def test_omitted_no_load_and_failures(monkeypatch):
    loader=Mock(return_value=Unavailable('release_mismatch'))
    monkeypatch.setattr(g,'load_knowledge',loader)
    assert select(request()).status=='omitted'
    loader.assert_not_called()
    assert select(request(items=('Q06',))).status=='unavailable'
    assert g.select(request(items=('Q06',)),deadline=0).status=='unavailable'


def test_multiple_waves_and_tamper():
    r=request(items=('Q06',),ids=('Q06',))
    r=r.model_copy(update={'artifacts':(*r.artifacts,replace_ref(r.artifacts[0]))})
    result=select(r)
    assert len(result.items)==1 and len(result.items[0].artifacts)==2
    forged=result.model_copy(update={'items':(result.items[0].model_copy(update={'meaning':'invented'}),)})
    assert g.validate_delivery(forged,r,deadline=monotonic()+20).status=='unavailable'


def replace_ref(a):
    return a.model_copy(update={'reference':Q12Reference(2,3,'Q06')})


def with_interpretation(action,items=('Q06',),topics=()):
    return {**action,'interpretation':dict(items=list(items),topics=list(topics))}


def test_guidance_before_existing_final_and_independent_failure(setup,monkeypatch):
    row=q12_record(qrow(question_id='Q06'),600)
    monkeypatch.setattr(adapters.TeamAnalyticsNode,'execute',Mock(return_value=TeamResult('success',q12=(row,))))
    def final(payload):
        assert payload['interpretation']['items'][0]['item_id']=='Q06'
        assert 'item.Q06' not in str(payload['results'])
        return answer_for(payload)
    assistant,c=setup(with_interpretation(plan(('q12_results',dict(operation='retrieve',question_id='Q06')))),final)
    result=assistant.answer(Actor(60,'manager'),62,'Explain Q06',q12_context=True)
    assert result.model_calls==2 and result.interpretation.entries[0]=='item.Q06'
    assert result.sources[0].record_id==row.reference.record_id
    artifact=result.results[0]
    evidence={s.record_id:s for s in result.sources}
    selection=InterpretationRequest(items=['Q06'])
    rid=artifact.result_id.split(':')[1]
    assert g.authorized_input(selection,[artifact],evidence,{'q12_results'},rid)
    assert g.authorized_input(selection,[artifact],evidence,set(),rid) is None
    for changed in (artifact.model_copy(update={'result_id':'result:other:1'}),
                    artifact.model_copy(update={'source_ids':[]}),
                    artifact.model_copy(update={'selection':{'group_id':999}})):
        with pytest.raises(ValueError): g.authorized_input(selection,[changed],evidence,{'q12_results'},rid)
    assert g.authorized_input(selection,[artifact.model_copy(update={'operation':'discover'})],evidence,{'q12_results'},rid) is None
    monkeypatch.setattr(g,'load_knowledge',Mock(return_value=Unavailable('missing_resource')))
    assistant,c=setup(with_interpretation(plan(('q12_results',dict(operation='retrieve',question_id='Q06')))),answer_for)
    result=assistant.answer(Actor(60,'manager'),62,'Explain Q06',q12_context=True)
    assert result.outcome=='supported' and result.sources and result.interpretation.status=='unavailable'
    assert any('interpretation guidance is unavailable' in gap for gap in result.content.data_gaps)


def test_discovery_empty_and_old_plans(setup,monkeypatch):
    monkeypatch.setattr(adapters.TeamAnalyticsNode,'execute',Mock(return_value=TeamResult('success',q12=())))
    a=with_interpretation(plan(('q12_results',dict(operation='retrieve',question_id='Q06'))))
    def final(payload):
        assert payload['interpretation']['status']=='unavailable'
        return dict(kind='final',outcome='unsupported',sections=[],discussion_questions=[],data_gaps=['No returned item.'])
    assistant,c=setup(a,final)
    assert assistant.answer(Actor(60,'manager'),62,'Explain Q06',q12_context=True).interpretation.status=='unavailable'
    assert Plan.model_validate(plan(('task_evidence',{}))).interpretation is None


def test_forged_guidance_citation_still_fails(setup,monkeypatch):
    monkeypatch.setattr(adapters.TeamAnalyticsNode,'execute',Mock(return_value=TeamResult('success',q12=(q12_record(qrow(question_id='Q06'),600),))))
    def final(payload):
        value=answer_for(payload);value['sections'][0]['citations']=['item.Q06'];return value
    assistant,c=setup(with_interpretation(plan(('q12_results',dict(operation='retrieve',question_id='Q06')))),final,final)
    with pytest.raises(DemoError): assistant.answer(Actor(60,'manager'),62,'Explain Q06',q12_context=True)


def test_mixed_passage_and_q12_next_existing_turn(setup,monkeypatch):
    from app.ai.alpha_models import ToolResult, PassagePayload
    from app.workspace_models import Record
    passage=Record(record_id='self_assessments:1:requested_support:0:8',category='self_assessments',title='Fixture self assessment',fields={'snippet':'learning'})
    row=q12_record(qrow(question_id='Q06',mean_score=None,top_box_pct=0.),600)
    monkeypatch.setattr(adapters.TeamAnalyticsNode,'execute',Mock(return_value=TeamResult('unavailable',q12=(row,),gap='missing_comparison_record')))
    original=alpha.AlphaAssistant._dispatch
    def dispatch(self,name,args,*rest):
        if name=='evidence_search':
            return dict(tool=name,outcome='success',coverage='complete',gaps=[],categories=[],evidence=[]),[passage]
        return original(self,name,args,*rest)
    monkeypatch.setattr(alpha.AlphaAssistant,'_dispatch',dispatch)
    action=with_interpretation(plan(('evidence_search',dict(query='learning',categories=['self_assessments'])),('q12_results',dict(operation='compare',survey_ids=[1,2],group_id=3,question_id='Q06'))),topics=('topic.development',))
    def final(payload):
        assert payload['interpretation']['status']=='partial'
        assert payload['interpretation']['items'][0]['artifacts'][0]['gaps']
        value=answer_for(payload)
        value['sections'][0]['citations']=[passage.record_id]
        return value
    assistant,c=setup(action,final)
    result=assistant.answer(Actor(60,'manager'),62,'Explain development context',q12_context=True)
    assert result.outcome=='supported' and result.model_calls==2
    assert result.results[1].payload.result.change is None
    assert result.results[1].payload.result.q12[0].mean_score is None
    assert result.results[1].payload.result.q12[0].top_box_pct==0
    assert result.results[1].payload.result.q12[0].is_suppressed
    assert result.content.cited_record_ids==[passage.record_id]


def test_budget_pressure_keeps_all_rules_or_withholds(monkeypatch):
    r=request(items=('Q06',),ids=('Q06',))
    refs=tuple(r.artifacts[0].model_copy(update={'result_id':f'result:fixture:{i}', 'gaps':('x'*600,)*12}) for i in range(12))
    pressured=r.model_copy(update={'artifacts':refs})
    output=select(pressured)
    assert output.status=='unavailable'
    many=request(topics=('topic.preparedness',),ids=tuple(f'Q{i:02}' for i in range(1,13)))
    output=select(many)
    assert len(output.items)<=3 and len(output.rules)==6
    assert len(__import__('json').dumps(output.model_dump(mode='json'),ensure_ascii=True))<=6000


def test_transport_schema_and_input_overhead():
    from app.ai.alpha_transport import output_schema,input_size,SYSTEM
    schema=output_schema()
    plan_schema=schema['$defs']['StructuredPlan']
    assert 'interpretation' in plan_schema['required']
    assert input_size({'results':[]}) > len(SYSTEM)


def test_withheld_on_total_input_pressure(setup,monkeypatch):
    from app.ai import alpha_transport
    monkeypatch.setattr(adapters.TeamAnalyticsNode,'execute',Mock(return_value=TeamResult('success',q12=(q12_record(qrow(question_id='Q06'),600),))))
    monkeypatch.setattr(alpha_transport,'MAX_INPUT_BYTES',1)
    def final(payload):
        assert payload['interpretation']['status']=='unavailable'
        return answer_for(payload)
    assistant,c=setup(with_interpretation(plan(('q12_results',dict(operation='retrieve',question_id='Q06')))),final)
    result=assistant.answer(Actor(60,'manager'),62,'Explain Q06',q12_context=True)
    assert result.outcome=='supported' and result.interpretation.status=='unavailable'


def test_standing_caveats_preserved_without_claiming_missing_guidance():
    r=request(items=('Q06',),ids=('Q06',))
    a=r.artifacts[0].model_copy(update={'gaps':('group_context_not_individual_response','synthetic_benchmark')})
    output=select(r.model_copy(update={'artifacts':(a,)}))
    assert output.status=='available'
    assert output.items[0].artifacts[0].gaps==a.gaps


def test_discovery_is_pending_then_retrieve_supplies_guidance(setup,monkeypatch):
    """Reproduce the manual Q04 request; no false resource failure after discovery."""
    rows=(q12_record(qrow(question_id='Q04'),600),q12_record(qrow(2,question_id='Q04'),600))
    monkeypatch.setattr(adapters.TeamAnalyticsNode,'execute',Mock(return_value=TeamResult('success',q12=rows)))
    discovery=with_interpretation(plan(('q12_results',dict(operation='discover',question_id='Q04'))),items=('Q04',))
    def retrieve(payload):
        assert 'interpretation' not in payload
        assert 'interpretation_pending' in payload
        assert payload['results'][0]['operation']=='discover'
        return with_interpretation(plan(('q12_results',dict(operation='retrieve',question_id='Q04',group_id=3,survey_ids=[1,2]))),items=('Q04',))
    def final(payload):
        assert 'interpretation_pending' not in payload
        assert payload['interpretation']['status'] in ('available','partial')
        assert len(payload['interpretation']['items'])==1
        assert len(payload['interpretation']['items'][0]['artifacts'])==2
        assert all(a['result_id']==payload['results'][1]['result_id'] for a in payload['interpretation']['items'][0]['artifacts'])
        return answer_for(payload)
    assistant,c=setup(discovery,retrieve,final)
    result=assistant.answer(Actor(60,'manager'),62,'Explain accessible Company Q04 results using interpretation guidance',q12_context=True)
    assert len(c.payloads)==3 and len(result.results)==2 and result.model_calls==3
    assert result.interpretation.status in ('available','partial')
    assert all(a.result_id==result.results[1].result_id for a in result.interpretation.supporting_artifacts)


@pytest.mark.parametrize('exhausted',[False,True])
def test_discovery_only_final_is_not_a_resource_failure(setup,monkeypatch,exhausted):
    rows=(q12_record(qrow(question_id='Q04'),600),)
    monkeypatch.setattr(adapters.TeamAnalyticsNode,'execute',Mock(return_value=TeamResult('success',q12=rows)))
    if exhausted: monkeypatch.setattr(alpha,'MAX_DISPATCHES',1)
    def final(payload):
        if exhausted:
            assert payload['final_only'] and payload['interpretation']['status']=='unavailable'
            assert 'not retrieved' in payload['interpretation']['limitations'][0]
        else:
            assert 'interpretation_pending' in payload and 'interpretation' not in payload
        return answer_for(payload)
    assistant,c=setup(with_interpretation(plan(('q12_results',dict(operation='discover',question_id='Q04'))),items=('Q04',)),final)
    if not exhausted:
        with pytest.raises(DemoError) as error:
            assistant.answer(Actor(60,'manager'),62,'Explain Q04',q12_context=True)
        assert error.value.alpha_reason=='invalid_plan'
        assert len(c.payloads)==2  # No added corrective model pass.
        return
    result=assistant.answer(Actor(60,'manager'),62,'Explain Q04',q12_context=True)
    assert result.interpretation.status=='unavailable'
    assert 'not retrieved' in result.content.answer
    assert result.interpretation.entries==[]


def test_attempted_empty_retrieval_is_not_pending(setup,monkeypatch):
    row=q12_record(qrow(question_id='Q04'),600)
    monkeypatch.setattr(adapters.TeamAnalyticsNode,'execute',Mock(side_effect=[TeamResult('success',q12=(row,)),TeamResult('success')]))
    def retrieve(payload):
        assert 'interpretation_pending' in payload
        return with_interpretation(plan(('q12_results',dict(operation='retrieve',question_id='Q04'))),items=('Q04',))
    def final(payload):
        assert 'interpretation_pending' not in payload
        assert payload['interpretation']['status']=='unavailable'
        value=answer_for(payload)
        value['sections'][0]['result_ids']=[payload['results'][0]['result_id']]
        return value
    assistant,c=setup(with_interpretation(plan(('q12_results',dict(operation='discover',question_id='Q04'))),items=('Q04',)),retrieve,final)
    assert assistant.answer(Actor(60,'manager'),62,'Explain Q04',q12_context=True).interpretation.status=='unavailable'
