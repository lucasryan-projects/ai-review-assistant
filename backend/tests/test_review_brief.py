"""Review Brief contract through the application and deterministic store checks."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.brief_models import BlockInput, Blocks, Candidate, Initialize
from app.repositories.review_brief import BriefRepository
from app.services.access import Actor, DemoError, PERSONAS, unavailable
from app.services.review_brief import BriefStore, Handle, Scope, profile_snapshot
from test_demo import fixture_app

P = '/manager/reports/7/review-sessions'
HEADERS = {'x-demo-employee-id': '60', 'x-review-workspace': 'tab-a'}
SCOPE = Scope(sha256(b'tab-a').hexdigest(), Actor(60, 'manager'), 7)


class Reads(BriefRepository):
    def __init__(self):
        self.report = True
        self.group = True
        self.name = 'Test Person'
        self.rows = []
        self.workspace = self

    def profile_facts(self, actor, employee_id):
        return dict(employee_id=employee_id, display_name=self.profile(actor, employee_id),
                    position_id=2, position_title='Analyst', department_id=None, department_name=None,
                    team_id=None, team_name=None, hire_date=date(2020, 5, 1), role_start_date=date(2024, 1, 3))

    def overview_records(self, actor, employee_id):
        self.profile(actor, employee_id)
        records = [r for owner, r in self.rows if owner == employee_id]
        counts = Counter(r.category for r in records)
        return SimpleNamespace(employee=SimpleNamespace(employee_id=employee_id), records=records,
                               counts={k: counts[k] for k in ('goals', 'tasks', 'training', 'reviews')})

    def profile(self, actor, employee_id):
        if actor.role != 'manager':
            return super().profile(actor, employee_id)
        if not self.report:
            raise unavailable()
        return self.name

    def detail(self, actor, employee_id, source, profile):
        if source.category == 'q12_results':
            if self.group:
                return {'group_id': 3, 'survey_id': 8, 'wave': 'Q3', 'group_name':'Team', 'group_type':'Team'}
            raise unavailable()
        if source.category != 'profile':
            for owner, r in self.rows:
                if owner == employee_id and r.record_id == source.record_id and r.category == source.category:
                    return r.fields
            raise unavailable()
        return super().detail(actor, employee_id, source, profile)


@pytest.fixture
def api():
    app, _ = fixture_app()
    store = BriefStore(Reads(), today=lambda: date(2026, 12, 31))
    app.state.briefs = store
    with TestClient(app, headers=HEADERS) as client:
        yield client, store


def open_brief(client):
    response = client.post(P, json={})
    assert response.status_code == 201
    brief = response.json()
    session, document = brief['review_session_id'], brief['brief_id']
    return P + f'/{session}/briefs/{document}', Handle(SCOPE, session, document), brief


def candidate(id):
    return Candidate(turn_id='T', candidate_id=id, type='engagement_insight',
        original_text='Group survey context', result_ids=['R'], intended_section='engagement',
        claim_scope=dict(level='group', period='2026-Q3', group_id=3, group_name='Team',
                         group_type='Team', survey_id=8, wave='Q3'),
        sources=[dict(record_id='q12_results:survey=8:group=3:question=Q01', label='Team survey',
                      category='q12_results', coverage_role='contributing')])


def test_blocks_approval_resume(api):
    client, store = api
    path, handle, brief = open_brief(client)
    assert brief['period'] == dict(year=2026, start='2026-01-01', end='2026-12-31')
    assert [s['key'] for s in brief['sections']] == ['strengths','development','engagement','discussion','goals']
    assert {'revision', 'approved_revision'}.isdisjoint(brief)
    assert not brief['evidence'] and all(not s['blocks'] for s in brief['sections'])
    text = {'display_text': 'Edited overview'}
    assert client.patch(path+'/overview', json=text).status_code == 200
    store.repository.name = 'Updated name'
    assert client.post(P, json={}).json()['employee_label'] == brief['employee_label']
    store.today = lambda: date(2027, 1, 1)
    pair = dict(review_session_id=handle.session_id, brief_id=handle.brief_id)
    resumed = client.post(P, json=pair).json()
    assert resumed['overview'] == dict(brief['overview'], **text)
    assert resumed['period'] == brief['period']
    assert client.post(P, json=dict(pair, year=2027)).status_code == 422
    assert client.post(P, json={}).json()['brief_id'] == brief['brief_id']
    assert client.post(P, json={'year': 2028}).status_code == 422
    assert client.post(P, json={'year': '2025'}).status_code == 422
    assert client.put(path+'/sections/extra/blocks', json={'blocks': []}).status_code == 422
    section = path+'/sections/strengths/blocks'
    saved = client.put(section, json={'blocks': [text]}).json()['sections'][0]['blocks'][0]
    assert saved['type'] == 'paragraph'
    block = dict(block_id=saved['block_id'], display_text='Manager edit')
    assert client.put(path+'/sections/goals/blocks', json={'blocks':[block]}).status_code == 404
    assert client.put(section, json={'blocks':[text, block]}).json()['sections'][0]['blocks'][1]['block_id'] == saved['block_id']
    approved = client.post(path+'/approval').json()
    assert approved['state'] == 'approved' and approved['approved_at']
    assert {'revision', 'approved_revision'}.isdisjoint(approved)
    projection = store._sessions[handle.session_id].approved
    assert projection['overview']['display_text'] == 'Edited overview'
    assert 'original_text' not in projection['overview']
    assert projection['sections'] == approved['sections']
    assert client.patch(path+'/overview', json=text).status_code == 409
    reopened = client.post(path+'/reopen').json()
    assert reopened['sections'] == approved['sections'] and reopened['state'] == 'draft' and reopened['approved_at'] is None
    assert store._sessions[handle.session_id].approved is None
    assert client.patch(path+'/overview', json={'display_text':'Again'}).status_code == 200
    assert client.post(path+'/approval').json()['overview']['display_text'] == 'Again'


def test_typed_blocks_are_ordered_and_validated_atomically(api):
    client, _ = api
    path, _, initial = open_brief(client)
    endpoint = path + '/sections/strengths/blocks'
    blocks = [dict(type=kind, display_text=kind) for kind in ('paragraph', 'heading', 'bullet')]
    saved = client.put(endpoint, json={'blocks': blocks}).json()
    stored = saved['sections'][0]['blocks']
    assert [block['type'] for block in stored] == ['paragraph', 'heading', 'bullet']
    assert len({block['block_id'] for block in stored}) == 3
    retained = [{k: v for k, v in block.items() if k != 'origin'} for block in stored]
    for inputs, status in (([dict(blocks[0], type='image')], 422), ([retained[0]] * 2, 422),
                           ([dict(retained[0], block_id='foreign')], 404)):
        assert client.put(endpoint, json={'blocks': inputs}).status_code == status
        assert client.get(path).json() == saved
    updated = [dict(retained[2], display_text='Edited bullet'), retained[1]]
    response = client.put(endpoint, json={'blocks': updated}).json()
    assert response['sections'][0]['blocks'] == [dict(block, origin='manager') for block in updated]
    assert response['sections'][1:] == initial['sections'][1:]
    assert client.get(path).json() == response


def test_collect_and_inspect(api):
    client, store = api
    path, handle, brief = open_brief(client)
    add = path+'/evidence'
    ids = dict(turn_id='T', candidate_id='C')
    assert client.post(add, json=ids).status_code == 404
    for id in ('C','D'):
        store.register(handle, candidate(id))
    assert client.post(add, json=dict(ids, original_text='forged')).status_code == 422
    first = client.post(add, json=ids).json()['evidence'][0]
    other = client.post(add, json=dict(ids, candidate_id='D')).json()['evidence'][1]
    a, b = first['entry_id'], other['entry_id']
    assert client.patch(add+'/'+a, json={'display_text':'Discuss group context'}).status_code == 200
    retry = client.post(add, json=ids).json()
    assert len(retry['evidence']) == 2
    assert retry['evidence'][0] == dict(first, display_text='Discuss group context')
    assert retry['sections'] == brief['sections']
    assert client.put(path+'/evidence-order', json={'entry_ids':[a,a]}).status_code == 422
    ordered = client.put(path+'/evidence-order', json={'entry_ids':[b,a]}).json()
    assert [e['entry_id'] for e in ordered['evidence']] == [b,a]
    source = dict(entry_id=a, record_id=first['sources'][0]['record_id'])
    inspect = path+'/source-inspections'
    result = client.post(inspect, json=source).json()
    assert result['detail']['wave'] == 'Q3'
    assert result['source'] == first['sources'][0]
    assert client.post(inspect, json={'record_id': source['record_id']}).status_code == 422
    assert client.post(inspect, json=dict(source, entry_id='forged')).status_code == 404
    assert client.post(inspect, json=dict(source, locator=dict(field='wave', start=0, end=1))).status_code == 404
    assert client.post(inspect, json=dict(source, record_id='employees:7')).status_code == 404
    assert client.post(inspect, json=dict(record_id='employees:7', metric_key='display_name')).status_code == 200
    assert client.get(path).json() == ordered
    store.repository.group = False
    for response in (client.get(path), client.post(P, json={}), client.post(inspect,json=source),
                     client.post(add,json=ids), client.post(path+'/approval')):
        assert response.status_code == 404 and 'evidence' not in response.text
    store.repository.group = True
    assert [entry['entry_id'] for entry in client.delete(add+'/'+a).json()['evidence']] == [b]
    again = client.post(add, json=ids).json()
    assert again['evidence'][1]['entry_id'] != a


def test_scope_and_failures(api, monkeypatch):
    client, store = api
    store.snapshot = Mock(side_effect=ValueError('sensitive'))
    failure = client.post(P, json={})
    assert failure.status_code == 503 and 'sensitive' not in failure.text
    assert not store._sessions and not store._periods
    store.snapshot = profile_snapshot
    path, handle, brief = open_brief(client)
    for role in (69, 1):
        assert client.get(path, headers={'x-demo-employee-id':str(role)}).status_code == 403
    monkeypatch.setitem(PERSONAS, 69, 'manager')
    assert client.get(path, headers={'x-demo-employee-id':'69'}).status_code == 404
    assert client.post(P, headers={'x-demo-employee-id':'69'}, json={}).status_code == 404
    for wrong in (path.replace('/7/', '/8/'), path+'x', path.replace(handle.session_id,'foreign')):
        assert client.get(wrong).status_code == 404
    assert client.get(path, headers={'x-review-workspace':'tab-b'}).status_code == 404
    assert client.post(P, json={'review_session_id':handle.session_id}).status_code == 422
    assert client.post(P, json={'year':2025}).status_code == 422
    store.repository.report = False
    assert client.patch(path+'/overview', json={'display_text':'denied'}).status_code == 404
    store.repository.report = True
    assert client.get(path).json() == brief
    client.headers.pop('x-review-workspace')
    assert client.get(path).status_code == 422
    client.headers.pop('x-demo-employee-id')
    assert client.get(path).status_code == 401


def test_atomic_open_and_save():
    store = BriefStore(Reads(), snapshot=Mock(wraps=profile_snapshot))
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda _: store.initialize(SCOPE, Initialize()), range(8)))
        brief = results[0][0]
        assert {r[0].brief_id for r in results} == {brief.brief_id}
        assert sum(r[1] for r in results) == 1 and store.snapshot.call_count == 1
        handle = Handle(SCOPE, brief.review_session_id, brief.brief_id)
        overview = pool.submit(store.edit_overview, handle, 'Updated overview')
        section = pool.submit(store.blocks, handle, 'strengths', Blocks(blocks=[BlockInput(display_text='Strength')]))
        assert overview.result().overview.display_text == 'Updated overview'
        assert section.result().sections[0].blocks[0].display_text == 'Strength'
        saved = store.fetch(handle)
        assert saved.overview.display_text == 'Updated overview'
        assert saved.sections[0].blocks[0].display_text == 'Strength'


def test_idle_timeout_and_restart(api):
    client, store = api
    clock = Mock(return_value=0)
    store.clock = clock
    path, handle, _ = open_brief(client)
    store.register(handle, candidate('test'))
    assert client.post(path+'/approval').status_code == 200
    clock.return_value = 3599
    assert client.get(path).status_code == 200
    clock.return_value = 7198
    assert client.patch(path+'/overview', json={'display_text':'denied'}).status_code == 409
    clock.return_value = 7199
    assert client.get(path).status_code == 404
    assert not store._periods and not store._sessions
    pair = dict(review_session_id=handle.session_id, brief_id=handle.brief_id)
    assert client.post(P, json=pair).status_code == 404
    path, _, _ = open_brief(client)
    clock.return_value += 3600
    store.sweep()
    assert not store._sessions and not store._periods
    with pytest.raises(DemoError) as failure:
        BriefStore(Reads()).initialize(SCOPE, Initialize(**pair))
    assert failure.value.status == 404


def test_lifespan_sweeps_without_traffic(monkeypatch):
    from threading import Event

    app, _ = fixture_app()
    store = BriefStore(Reads(), clock=Mock(return_value=0))
    app.state.briefs = store
    store.initialize(SCOPE, Initialize())
    store.clock.return_value = 3600
    cleaned = Event()
    sweep = store.sweep

    def observe_cleanup():
        sweep()
        cleaned.set()

    monkeypatch.setattr('app.main.BRIEF_SWEEP_SECONDS', 0.01)
    monkeypatch.setattr(store, 'sweep', observe_cleanup)
    with TestClient(app):
        assert cleaned.wait(2)
        assert not store._sessions and not store._periods


def test_source_projections_repeat_row_and_group_scope():
    from unittest.mock import MagicMock
    from app.brief_models import Source

    workspace = MagicMock()
    connection = workspace.database.read.return_value.__enter__.return_value
    result = connection.execute.return_value.mappings.return_value
    repo = BriefRepository(workspace)
    ref = Source(category='reviews', record_id='performance_reviews:15', label='Review',
                 coverage_role='sample', locator=dict(field='comments_overall', start=2, end=6))
    result.first.return_value = {'passage':'good'}
    assert repo.detail(SCOPE.actor, 7, ref, 'Test') == {'passage':'good'}
    query, args = connection.execute.call_args.args
    assert 'e.employee_id=t.employee_id' in str(query) and 'e.supervisor_id=:actor_id' in str(query)
    assert args['subject_id'] == 7 and args['source_key'] == 15 and args['is_admin'] is False
    assert (args['position'], args['size']) == (3, 4)
    # A peer sample does not match the subject join.
    result.first.return_value = None
    with pytest.raises(DemoError) as denied:
        repo.detail(SCOPE.actor, 7, ref, 'Test')
    assert denied.value.status == 404
    group_ref = candidate('C').sources[0]
    with pytest.raises(DemoError):
        repo.detail(SCOPE.actor, 7, group_ref, 'Test')
    query, args = connection.execute.call_args.args
    assert "g.group_type='Team' AND g.team_id=e.team_id" in str(query)
    assert 'e.supervisor_id=:actor_id' in str(query)
    assert (args['subject_id'], args['survey_id'], args['group_id'], args['question']) == (7,8,3,'Q01')
    connection.execute.reset_mock()
    with pytest.raises(DemoError):
        repo.detail(SCOPE.actor, 7, ref.model_copy(update={'category':'training'}), 'Test')
    connection.execute.assert_not_called()


def test_candidate_registry_is_private_and_session_bound(api):
    client, store = api
    _, handle, brief = open_brief(client)
    selected = candidate('C')
    store.register(handle, selected)
    selected.claim_scope.wave = 'forged change'
    selected.original_text = 'different'
    with pytest.raises(DemoError):
        store.register(handle, selected)
    ids = {'turn_id':'T', 'candidate_id':'C'}
    workspace = {'x-review-workspace': 'other'}
    other = client.post(P, json={}, headers=workspace).json()
    other_path = P + '/' + other['review_session_id'] + '/briefs/' + other['brief_id']
    assert client.post(other_path+'/evidence', headers=workspace, json=ids).status_code == 404
    assert client.get(other_path, headers=workspace).json()['evidence'] == []
    path = P + '/' + handle.session_id + '/briefs/' + handle.brief_id
    assert client.get(path).json() == brief
    result = client.post(path+'/evidence', json=ids).json()
    assert result['evidence'][0]['original_text'] == 'Group survey context'
    assert result['evidence'][0]['claim_scope']['wave'] == 'Q3'
