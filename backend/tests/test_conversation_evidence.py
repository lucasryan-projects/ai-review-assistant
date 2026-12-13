"""Conversation collection through the public routes, with fixed provider and repository inputs."""
from statistics import median
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from app.ai.alpha_models import (AlphaAnswerResult, AnswerComponent, EmployeePayload, GuidanceProvenance, PassagePayload,
                                 Q12Payload, ToolResult)
from app.ai.employee_analytics import AnalyticsResult
from app.ai.knowledge.models import ArtifactReference
from app.ai.team_analytics import TeamResult
from app.config import Settings
from app.services.access import unavailable
from app.services.analytics import DEFINITIONS, calculate
from app.services.team_analytics import q12_record
from app.source_registry import AnalyticsReference
from app.workspace_models import Record, WorkspaceAnswer
from test_alpha import TASK, controller, final, plan, ready
from test_demo import URL
from test_review_brief import P, api, open_brief
from test_team_analytics import qrow
from test_workspace import bundle

CHAT = '/manager/reports/7/conversation'
ASK = {'question': 'Help prepare for our meeting.'}
QUESTION = 'What support would help you most?'


def context(handle):
    return {'x-review-session-id': handle.session_id, 'x-review-brief-id': handle.brief_id}


def enable_alpha(client):
    state = client.app.state
    state.settings = state.settings.model_copy(update={'orchestration_alpha': True})
    return state


def standard(client, monkeypatch):
    state = client.app.state
    state.workspace_service.repository = Mock()
    state.workspace_service.repository.bundle.return_value = bundle()
    state.workspace_assistant.settings = Settings(database_url=URL, assistant_mode='openai', openai_api_key='fixture')
    provider = MagicMock()
    monkeypatch.setattr('app.ai.workspace.OpenAI', provider)
    parse = provider.return_value.__enter__.return_value.responses.parse
    parse.return_value = SimpleNamespace(status='completed', output_parsed=WorkspaceAnswer(
        answer='Recorded goal', cited_record_ids=['employee_goals:4'], data_gaps=[],
        discussion_questions=[QUESTION, 'What support would help given the missed deadlines?']))
    return parse


@pytest.mark.parametrize('orchestrated', [False, True])
def test_provider_replay_and_selection(api, monkeypatch, ready, orchestrated):
    client, store = api
    path, handle, before = open_brief(client)
    headers = context(handle)
    row = Record(record_id=TASK.record_id, title=TASK.label, category='tasks',
                 fields={'title': TASK.label, 'task_status': TASK.status})
    store.repository.rows = [(7, row)]
    if orchestrated:
        state = enable_alpha(client)
        response = final()
        response['sections'].append(dict(text='Recorded task is Suspended and deadlines were missed.',
                                         citations=[TASK.record_id]))
        response['discussion_questions'] = [QUESTION]
    else:
        parse = standard(client, monkeypatch)

    timings = {False: [], True: []}
    for bound in [False, True] * 5:
        if orchestrated:
            fake = controller(plan(('task_evidence', {})), response)
            state.alpha_assistant = ready(fake)
        start = perf_counter()
        reply = client.post(CHAT, json=ASK, headers=headers if bound else {})
        timings[bound].append((perf_counter() - start) * 1000)
        assert reply.status_code == 200, reply.text
        body = reply.json()
        if orchestrated:
            assert body['model_calls'] == fake.turn.call_count == 2
        if not bound:
            assert body['turn_id'] is None and body['candidates'] == []
            ordinary = body
        else:
            for key in ordinary.keys() - {'turn_id', 'candidates', 'evidence_anchors', 'execution', 'sections', 'components', 'results'}:
                assert body[key] == ordinary[key]
    print('median route ms', 'alpha' if orchestrated else 'standard',
          {bound: round(median(values), 3) for bound, values in timings.items()})
    if not orchestrated:
        assert parse.call_count == 10
        assert all(call.kwargs == parse.call_args.kwargs for call in parse.call_args_list)
        assert handle.brief_id not in str(parse.call_args) and 'tab-a' not in str(parse.call_args)
    items = body['candidates']
    assert [c['original_text'] for c in items] == [QUESTION] + (['Recorded task is Suspended.'] if orchestrated else [])
    assert items[0]['claim_scope']['level'] == 'suggestion' and items[0]['intended_section'] == 'discussion'
    assert len({c['candidate_id'] for c in items}) == len(items)
    assert {c['turn_id'] for c in items} == {body['turn_id']}
    assert body['evidence_anchors'] == (
        {'opening': {'candidate_id': items[-1]['candidate_id'], 'component_index': 0}, 'passages': []}
        if orchestrated else None)
    assert client.get(path).json() == before
    item = items[-1]
    ids = {key: item[key] for key in ('turn_id', 'candidate_id')}
    assert client.post(path+'/evidence', json=dict(ids, candidate_id='forged')).status_code == 404
    selected = client.post(path+'/evidence', json=ids).json()
    entry, = selected['evidence']
    assert entry['display_text'] == item['original_text']
    assert selected['sections'] == before['sections'] and selected['overview'] == before['overview']
    assert client.post(path+'/evidence', json=ids).json() == selected
    if orchestrated:
        assert item['type'] == 'supporting_observation' and item['intended_section'] is None
        assert client.post(path+'/source-inspections', json=dict(entry_id=entry['entry_id'],
                           record_id=TASK.record_id)).json()['detail']['task_status'] == TASK.status
        state.alpha_assistant = ready(controller(plan(('task_evidence', {})), response))
    later = client.post(CHAT, headers=headers, json=ASK).json()
    assert later['turn_id'] and later['turn_id'] != body['turn_id']


def test_missing_stale_and_revoked_context(api, monkeypatch):
    client, store = api
    parse = standard(client, monkeypatch)
    path, handle, before = open_brief(client)
    headers = context(handle)
    other = client.post(P, json={}, headers={'x-review-workspace': 'other'}).json()
    for url, extra in [(CHAT, {'x-review-session-id': handle.session_id}),
                       (CHAT, dict(headers, **{'x-review-workspace': 'wrong'})),
                       (CHAT, dict(headers, **{'x-review-workspace': 'tab-a,b'})),
                       (CHAT, dict(headers, **{'x-review-brief-id': other['brief_id']})),
                       (CHAT.replace('/7/', '/8/'), headers)]:
        answer = client.post(url, json=ASK, headers=extra).json()
        assert answer['content']['answer'] == 'Recorded goal' and not answer['candidates']
    assert client.post(CHAT, json=ASK, headers=dict(headers, **{'x-demo-employee-id':'69'})).status_code == 403
    parse.return_value.output_parsed.discussion_questions = []
    assert client.post(CHAT, json=ASK, headers=headers).json()['turn_id'] is None
    parse.return_value.output_parsed.discussion_questions = [QUESTION]
    reply = parse.return_value
    def revoke(**kwargs):
        store.repository.report = False
        return reply
    parse.side_effect = revoke
    assert client.post(CHAT, json=ASK, headers=headers).json()['candidates'] == []
    parse.side_effect = None
    store.repository.report = True
    store.clock = lambda: float('inf')
    assert client.post(CHAT, json=ASK, headers=headers).json()['candidates'] == []
    assert not store._sessions


def test_typed_artifacts_mixed_support_and_revocation(api, monkeypatch):
    client, store = api
    path, handle, _ = open_brief(client)
    state = enable_alpha(client)
    task = Record(record_id='project_tasks:14', category='tasks', title='Task A',
                  fields={'title':'Task A', 'task_status':'Complete'})
    store.repository.rows = [(7, task)]
    definition = DEFINITIONS['task_completion']
    metric = calculate(definition, [{'status':'Complete', 'count':3}])
    sample = AnalyticsReference('project_tasks', 14, 'Task A', 'Complete', ())
    survey = q12_record(qrow(8, group_name='Team', reporting_period='Q3', is_suppressed=True), 600)
    snippet = 'Explained the tradeoffs.'
    row_id = 'performance_reviews:9'
    passage_id = f'{row_id}:development_areas:0:{len(snippet)}'
    passage = Record(record_id=passage_id, category='performance_reviews', title='Review passage',
                     fields=dict(row_id=row_id, field='development_areas', start=0, end=len(snippet),
                                 review_period='2023-Q4', snippet=snippet))
    def artifact(id, tool, operation, payload, key):
        return ToolResult(result_id=id, tool=tool, operation=operation, payload=payload, outcome='success',
                          selection={}, gaps=[], coverage='complete', source_ids=[key])
    artifacts = [
        artifact('m', 'employee_analytics', definition.operation, EmployeePayload(result=AnalyticsResult(
            'success', metric, definition.definition_id, window='all_time', sources=(sample,))), task.record_id),
        artifact('q', 'q12_results', 'retrieve', Q12Payload(result=TeamResult('success', q12=(survey,))),
                 survey.reference.record_id),
        artifact('p', 'evidence_search', 'evidence_search', PassagePayload(records=[passage], categories=[]), passage_id),
    ]
    def component(i, text):
        a = artifacts[i]
        return AnswerComponent(kind=a.payload.kind, text=text, result_ids=[a.result_id], source_ids=a.source_ids)
    metric_text = '3 of 3 eligible tasks were completed (100%).'
    group_text = 'Team recorded a mean score of 3.5 on Q01 in Q3.'
    components = [component(0, metric_text), component(1, group_text), component(2, snippet),
                  component(0, metric_text+' This exceeds expectations.'), component(1, 'The employee scored 3.5.'),
                  component(2, snippet).model_copy(update={'source_ids':[task.record_id]}),
                  component(0, metric_text).model_copy(update={'result_ids':['foreign']}),
                  component(0, metric_text).model_copy(update={'source_ids':[]})]
    answer = AlphaAnswerResult(mode='alpha', content=WorkspaceAnswer(answer='\n'.join(c.text for c in components),
        discussion_questions=[], cited_record_ids=[], data_gaps=[]), sections=[], sources=[], components=components,
        results=artifacts, execution=[], model_calls=2, controller_turns=2, outcome='supported', partial=True,
        interpretation=GuidanceProvenance(status='partial', entries=['item.Q01'], supporting_artifacts=[
            ArtifactReference(result_id='q', reference=survey.reference, coverage='partial')],
            limitations=['Only part of the requested survey selection was available.']))
    state.alpha_assistant = Mock()
    state.alpha_assistant.answer.return_value = answer
    original = store.repository.detail
    def detail(actor, employee, source, profile):
        if source.record_id == row_id and source.locator:
            return {'passage': snippet}
        data = original(actor, employee, source, profile)
        return dict(data, mean_score=3.5, question='Question') if source.category == 'q12_results' else data
    monkeypatch.setattr(store.repository, 'detail', detail)
    question = dict(ASK, q12_context=True)
    unbound = client.post(CHAT, json=question)
    assert unbound.status_code == 200
    assert unbound.json()['interpretation']['supporting_artifacts'][0]['reference'] == {
        'survey_id': 8, 'group_id': 3, 'question_id': 'Q01'}

    def items():
        response = client.post(CHAT, headers=context(handle), json=question)
        assert response.status_code == 200
        body = response.json()
        assert body['interpretation'] == unbound.json()['interpretation']
        assert body['evidence_anchors']['opening']['candidate_id'] == body['candidates'][0]['candidate_id']
        return body['candidates']
    finding, group, historical = items()
    assert [(i['original_text'], i['type'], i['intended_section']) for i in (finding, group, historical)] == [
        (metric_text, 'performance_finding', None), (group_text, 'engagement_insight','engagement'),
        (snippet,'performance_finding','development')]
    assert finding['claim_scope']['period'] == 'all_time' and definition.text in finding['claim_scope']['coverage_notes']
    assert finding['sources'][0]['coverage_role'] == 'sample'
    assert finding['result_ids'] == [finding['turn_id']+':m']
    assert historical['claim_scope']['period'] == '2023-Q4'
    ids = {key: group[key] for key in ('turn_id','candidate_id')}
    entry, = client.post(path+'/evidence', json=ids).json()['evidence']
    scope = entry['claim_scope']
    assert (scope['survey_id'], scope['group_id'], scope['group_name'], scope['group_type'], scope['wave']) == (
        8, 3, 'Team', 'Team', 'Q3')
    assert scope['coverage_notes'] == 'Recorded responses: 2. Suppression flag: True.'
    passage.fields['snippet'] = 'Wrong passage'
    assert len(items()) == 2
    store.repository.group = False
    assert [item['original_text'] for item in items()] == [metric_text]
    assert client.post(path+'/evidence', json=ids).status_code == 404


def test_action_eligibility(api, ready):
    client, store = api
    _, handle, _ = open_brief(client)
    state = enable_alpha(client)
    action = 'Schedule a follow-up to review goals.'
    end = final()
    end['sections'] = [dict(text=text, citations=[TASK.record_id]) for text in
                       (action, 'Recorded task is Suspended. '+action, 'Schedule a follow-up because the employee missed deadlines.')]
    store.repository.rows = [(7, Record(record_id=TASK.record_id, category='tasks', title=TASK.label,
                                        fields={'title': TASK.label, 'task_status': TASK.status}))]
    state.alpha_assistant = ready(controller(plan(('task_evidence', {})), end))
    item, grounded = client.post(CHAT, headers=context(handle), json=ASK).json()['candidates']
    assert grounded['original_text'] == 'Recorded task is Suspended. '+action
    assert grounded['sources'][0]['record_id'] == TASK.record_id
    assert (item['type'], item['original_text'], item['intended_section']) == ('proposed_action', action, 'goals')


def test_registration_rechecks_binding_after_validation(api, monkeypatch):
    client, store = api
    path, handle, _ = open_brief(client)
    standard(client, monkeypatch)
    register = store.register

    def after_approval(handle, candidate):
        store.transition(handle)
        return register(handle, candidate)

    monkeypatch.setattr(store, 'register', after_approval)
    answer = client.post(CHAT, headers=context(handle), json=ASK).json()
    assert answer['content']['answer'] == 'Recorded goal'
    assert answer['candidates'] == [] and answer['turn_id'] is None
    assert client.get(path).json()['state'] == 'approved'


def test_inline_passages_include_uncited_rows_and_share_only_identical_locators(api, monkeypatch):
    client, store = api
    path, handle, before = open_brief(client)
    state = enable_alpha(client)
    text = 'Exact\npassage'

    def passage(table, field, start=0, snippet=text, key=9, **metadata):
        row_id = f'{table}:{key}'
        end = start + len(snippet)
        return Record(record_id=f'{row_id}:{field}:{start}:{end}', title=table, category=table,
                      fields=dict(row_id=row_id, field=field, start=start, end=end, snippet=snippet, **metadata))

    review = passage('performance_reviews', 'comments_overall', review_period='2025-Q2')
    later = passage('performance_reviews', 'comments_overall', start=40, review_period='2025-Q2')
    self_assessment = passage('self_assessments', 'requested_support', submission_date='2025-07-01T12:00:00')
    feedback = passage('feedback_survey_data', 'feedback_text', feedback_period='2025-Q2')
    note = passage('manager_notes', 'observation_text')
    other_employee = passage('manager_notes', 'observation_text', key=11)
    changed_text = passage('feedback_survey_data', 'feedback_text', key=12, snippet='Altered')
    wrong_offset = passage('self_assessments', 'requested_support', start=50)
    rows = [review, later, self_assessment, feedback, note, other_employee, changed_text, wrong_offset]
    allowed = {(r.fields['row_id'], r.fields['field'], r.fields['start']): text
               for r in [*rows[:5], changed_text]}
    original = store.repository.detail

    def detail(actor, employee_id, source, profile):
        if source.locator:
            key = (source.record_id, source.locator.field, source.locator.start)
            if employee_id != 7 or key not in allowed:
                raise unavailable()
            return {'passage': allowed[key]}
        return original(actor, employee_id, source, profile)

    monkeypatch.setattr(store.repository, 'detail', detail)

    def artifact(key, rows):
        return ToolResult(result_id=key, tool='evidence_search', operation='evidence_search', outcome='success',
                          selection={}, coverage='partial', gaps=[], source_ids=[r.record_id for r in rows],
                          payload=PassagePayload(records=rows, categories=[]))

    opening = AnswerComponent(kind='passages', text=text, result_ids=['first'], source_ids=[review.record_id])
    answer = AlphaAnswerResult(mode='alpha', content=WorkspaceAnswer(answer=text, discussion_questions=[QUESTION],
        cited_record_ids=[review.record_id], data_gaps=[]), sources=rows, sections=[], components=[opening],
        results=[artifact('first', rows), artifact('repeat', [review])], execution=[], model_calls=2,
        controller_turns=2, outcome='supported')
    state.alpha_assistant = Mock()
    state.alpha_assistant.answer.return_value = answer

    def chat():
        response = client.post(CHAT, headers=context(handle), json=ASK)
        assert response.status_code == 200
        return response.json()

    body = chat()
    candidates = {c['candidate_id']: c for c in body['candidates']}
    anchors = body['evidence_anchors']
    by_location = {(a['result_id'], a['record_id']): a for a in anchors['passages']}
    one, two, assessment, peer, manager = (by_location['first', row.record_id] for row in rows[:5])
    repeat = by_location['repeat', review.record_id]
    assert len(candidates) == 6
    assert one['candidate_id'] == repeat['candidate_id'] != two['candidate_id']
    assert anchors['opening'] == {'component_index': 0, 'candidate_id': one['candidate_id']}
    assert [candidates[a['candidate_id']]['sources'][0]['category'] for a in [one, assessment, peer, manager]] == [
        'reviews', 'self_assessments', 'feedback_survey_data', 'manager_notes']
    assert candidates[manager['candidate_id']]['claim_scope']['period'] == 'date not recorded'
    assert client.get(path).json() == before

    opening.text += ' An unchecked claim.'
    assert chat()['evidence_anchors']['opening'] is None
    ids = dict(turn_id=body['turn_id'], candidate_id=two['candidate_id'])
    assert client.post(path+'/evidence', json=dict(ids, turn_id='another')).status_code == 404
    assert client.post(path.replace(handle.brief_id, 'other')+'/evidence', json=ids).status_code == 404
    assert client.get(path).json() == before

    selected = client.post(path+'/evidence', json=ids).json()
    entry, = selected['evidence']
    assert entry['display_text'] == text and entry['sources'][0]['locator']['start'] == 40
    source = entry['sources'][0]
    inspection = dict(entry_id=entry['entry_id'], record_id=source['record_id'], locator=source['locator'])
    inspect = path + '/source-inspections'
    assert client.post(inspect, json=inspection).json() == {'source': source, 'detail': {'passage': text}}
    assert source['period'] == '2025-Q2' and source['coverage_role'] == 'contributing'
    for invalid in (dict(inspection, locator=None),
                    dict(inspection, locator=candidates[one['candidate_id']]['sources'][0]['locator']),
                    dict(inspection, entry_id='another')):
        response = client.post(inspect, json=invalid)
        assert response.status_code == 404 and 'passage' not in response.text
    assert client.get(path).json() == selected
    assert client.post(path+'/evidence', json=ids).json() == selected
    del allowed[(later.fields['row_id'], later.fields['field'], 40)]
    assert client.get(path).status_code == 404
    denied = client.post(inspect, json=inspection)
    assert denied.status_code == 404 and 'passage' not in denied.text
    allowed[(later.fields['row_id'], later.fields['field'], 40)] = text
    removed = client.delete(path+'/evidence/'+entry['entry_id']).json()
    assert removed['evidence'] == []
    allowed[(later.fields['row_id'], later.fields['field'], 40)] = 'Changed in storage'
    assert client.post(path+'/evidence', json=ids).status_code == 404
    assert client.get(path).json() == removed
