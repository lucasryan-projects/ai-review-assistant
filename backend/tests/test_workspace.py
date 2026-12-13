"""Integration boundaries for imported manager features, no private configuration."""
from contextlib import contextmanager
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from fastapi.testclient import TestClient
from app.config import Settings
from app.main import create_app
from app.services.access import Actor, DemoError
from app.workspace_models import RecordBundle, Record, WorkspaceAnswer
from app.ai.workspace import WorkspaceAssistant
from app.services.workspace import WorkspaceService, preceding_survey
from app.workspace_models import EngagementSurvey
from app.repositories.workspace import WorkspaceRepository
from test_demo import fixture_app, EMPLOYEE, URL


def bundle():
    return RecordBundle(employee=EMPLOYEE, records=[Record(record_id='employee_goals:4',category='goals',title='Recorded goal', fields={'goal_description':'Untrusted source text'})], counts={'goals':1}, gaps=[])


@pytest.mark.parametrize('suffix', ['record', 'engagement', 'conversation'])
def test_workspace_authorization_and_validation(suffix):
    app, _ = fixture_app()
    repository = Mock()
    repository.bundle.return_value = bundle()
    repository.engagement.return_value = dict(groups=[],surveys=[],results=[],scope_note='Group context',truncated=False)
    app.state.workspace_service.repository = repository
    with TestClient(app) as client:
        def request(id=60,subject=7,**kwargs):
            method = client.post if suffix == 'conversation' else client.get
            if suffix == 'conversation': kwargs.setdefault('json', {'question':'Discuss recorded goals'})
            return method(f'/manager/reports/{subject}/{suffix}',headers={'X-Demo-Employee-Id':str(id)},**kwargs)
        for id in (69,): assert request(id).status_code == 403
        repository.bundle.assert_not_called()
        repository.engagement.assert_not_called()
        response = request()
        assert response.status_code == (503 if suffix == 'conversation' else 200)
        if suffix == 'conversation':
            assert response.json()['detail']['code'] == 'assistant_unavailable'
        assert response.headers['cache-control'] == 'no-store'
        assert request(params={'employee_id':8}).status_code == 422
        if suffix == 'conversation':
            assert request(json={'question':'Discuss goals','employee_id':8}).status_code == 422
        repository.bundle.side_effect = DemoError(404,'employee_unavailable','Employee unavailable')
        repository.engagement.side_effect = DemoError(404,'employee_unavailable','Employee unavailable')
        assert request(subject=999).status_code == 404
    disabled, _ = fixture_app(False)
    with TestClient(disabled) as client:
        assert client.get('/manager/reports/7/'+suffix).status_code == 404


def test_every_corporate_query_repeats_scope_and_rejects_self_without_rows():
    connection = Mock()
    connection.execute.return_value.mappings.return_value.first.return_value = EMPLOYEE
    connection.execute.return_value.scalar_one.return_value = 0
    connection.execute.return_value.mappings.return_value.all.return_value = []
    @contextmanager
    def read(): yield connection
    repo = WorkspaceRepository(SimpleNamespace(read=read))
    repo.bundle(Actor(60,'manager'),7)
    repo.engagement(Actor(60,'manager'),7)
    for call in connection.execute.call_args_list:
        sql, params = str(call.args[0]), call.args[1]
        assert 'e.supervisor_id=:actor_id' in sql
        assert 'e.employee_id<>:actor_id' in sql
        assert 'actor_statuses' in sql and 'target_statuses' in sql
        assert params['subject_id']==7 and params['actor_id']==60
        assert not any(table in sql for table in ('email_records','manager_notes','feedback_survey_data'))
    connection.execute.return_value.mappings.return_value.first.return_value = None
    with pytest.raises(DemoError) as error: repo.bundle(Actor(60,'manager'),60)
    assert error.value.status == 404


def test_manager_engagement_route_is_independent_and_manager_only():
    app, _ = fixture_app()
    repository = Mock()
    repository.engagement.return_value = dict(groups=[], surveys=[], results=[], scope_note='Group context', truncated=False)
    app.state.workspace_service.repository = repository
    with TestClient(app) as client:
        for id in (69,):
            assert client.get('/manager/engagement', headers={'X-Demo-Employee-Id': str(id)}).status_code == 403
        repository.engagement.assert_not_called()
        response = client.get('/manager/engagement', headers={'X-Demo-Employee-Id': '60'})
        assert response.status_code == 200
        assert response.headers['cache-control'] == 'no-store'
        repository.engagement.assert_called_once_with(Actor(60, 'manager'), None)
        assert client.get('/manager/engagement?employee_id=7', headers={'X-Demo-Employee-Id': '60'}).status_code == 422
        assert client.get('/manager/engagement').status_code == 401
    disabled, _ = fixture_app(False)
    with TestClient(disabled) as client:
        assert client.get('/manager/engagement').status_code == 404


def test_manager_engagement_pins_active_actor_context_on_every_query():
    connection = Mock()
    connection.execute.return_value.mappings.return_value.first.return_value = EMPLOYEE
    connection.execute.return_value.mappings.return_value.all.return_value = []
    @contextmanager
    def read(): yield connection
    repo = WorkspaceRepository(SimpleNamespace(read=read))
    assert repo.engagement(Actor(60, 'manager'))['results'] == []
    assert connection.execute.call_count == 2
    for call in connection.execute.call_args_list:
        sql, params = str(call.args[0]), call.args[1]
        assert 'e.employee_id=:actor_id' in sql
        assert 'e.employment_status IN' in sql
        assert params['actor_id'] == params['subject_id'] == 60
        assert params['actor_statuses'] == ('Active',)
    sql = str(connection.execute.call_args.args[0])
    for predicate in ("g.group_type='Company'", 'g.team_id=e.team_id', 'g.department_id=e.department_id', 'g.manager_id=:actor_id'):
        assert predicate in sql
    assert "g.group_type='Location'" not in sql
    assert 'r.is_suppressed' in sql and 'LIMIT 2401' in sql
    connection.reset_mock()
    connection.execute.return_value.mappings.return_value.first.return_value = None
    with pytest.raises(DemoError):
        repo.engagement(Actor(60, 'manager'))
    assert connection.execute.call_count == 1


@pytest.mark.parametrize('citations', [['employee_goals:4'],['employee_goals:999'],[]])
def test_live_workspace_citations_and_provider_contract(monkeypatch,citations):
    service = Mock(); service.bundle.return_value = bundle()
    provider = Mock()
    provider.responses.parse.return_value = SimpleNamespace(status='completed',output_parsed=WorkspaceAnswer(
        answer='Recorded goal',discussion_questions=[],data_gaps=[],cited_record_ids=citations))
    wrapper = Mock(); wrapper.__enter__=Mock(return_value=provider); wrapper.__exit__=Mock(return_value=False)
    monkeypatch.setattr('app.ai.workspace.OpenAI',Mock(return_value=wrapper))
    assistant = WorkspaceAssistant(service,Settings(database_url=URL,assistant_mode='openai',openai_api_key='fixture'))
    if citations == ['employee_goals:4']:
        assert assistant.answer(Actor(60,'manager'),7,'Discuss goals').sources[0].record_id == citations[0]
    else:
        with pytest.raises(DemoError): assistant.answer(Actor(60,'manager'),7,'Discuss goals')
    kwargs=provider.responses.parse.call_args.kwargs
    assert kwargs['store'] is False and 'tools' not in kwargs
    service.bundle.assert_called_once_with(Actor(60,'manager'),7)


def test_group_calculations_keep_small_suppressed_and_missing_values():
    repo=Mock()
    item=dict(question_id='Q01',text='Question',engagement_need=None,mean_score=4.0,top_box_pct=None,benchmark_pct=None,response_count=1,score_1_count=None,score_2_count=0,score_3_count=0,score_4_count=1,score_5_count=0,is_suppressed=True)
    repo.engagement.return_value=dict(groups=[],surveys=[],results=[dict(group_id=1,survey_id=1,items=[item])],scope_note='Group context',truncated=False)
    data=WorkspaceService(repo).engagement(Actor(60,'manager'),7)
    assert data.results[0].items[0].is_suppressed
    assert data.results[0].fours == ['Q01']
    item['response_count']=0
    assert not WorkspaceService(repo).engagement(Actor(60,'manager'),7).results[0].fours


def engagement_item(question_id, mean_score, response_count=1):
    return dict(question_id=question_id, text='Recorded question', engagement_need=None,
                mean_score=mean_score, top_box_pct=None, benchmark_pct=None,
                response_count=response_count, score_1_count=None, score_2_count=None,
                score_3_count=None, score_4_count=None, score_5_count=None,
                is_suppressed=True)


@pytest.mark.parametrize('means,expected,count', [
    ([4.0, 2.0, None], 3.0, 2),
    ([4.483870967741935, 2.3440860215053765], 3.413978494623656, 2),
    ([None, None], None, 0),
    ([], None, 0),
    ([0.0, None], 0.0, 1),
])
def test_engagement_grand_mean_uses_unrounded_equal_question_weights(means, expected, count):
    repo = Mock()
    # Unequal and zero response counts must not weight or suppress item means.
    rows = [engagement_item(f'Q{i + 1:02}', mean, i * 100) for i, mean in enumerate(means)]
    repo.engagement.return_value = dict(groups=[], surveys=[], scope_note='Group context',
        truncated=False, results=[dict(group_id=1, survey_id=1, items=rows)])
    result = WorkspaceService(repo).engagement(Actor(60, 'manager')).results[0]
    assert result.engagement_mean == (pytest.approx(expected) if expected is not None else None)
    assert result.scored_item_count == count
    assert [r.mean_score for r in result.items] == means
    assert all(r.is_suppressed for r in result.items)


@pytest.mark.parametrize('path', ['/manager/engagement', '/manager/reports/7/engagement'])
def test_engagement_grand_mean_api_keeps_group_wave_boundaries(path):
    app, _ = fixture_app()
    repo = Mock()
    repo.engagement.return_value = dict(groups=[
        dict(group_id=1, group_name='Team', group_type='Team'),
        dict(group_id=2, group_name='Company', group_type='Company')], surveys=[
        dict(survey_id=1, reporting_period='Wave A', respondent_count=2200, start_date='2026-01-01', end_date='2026-06-30'),
        dict(survey_id=2, reporting_period='Wave B', respondent_count=0, start_date='2025-07-01', end_date='2025-12-31')], scope_note='Group context',
        truncated=False, results=[
            dict(group_id=1, survey_id=1, items=[engagement_item('Q01', 2), engagement_item('Q02', 4)]),
            dict(group_id=2, survey_id=1, items=[engagement_item('Q01', 5)]),
            dict(group_id=1, survey_id=2, items=[engagement_item('Q01', 1), engagement_item('Q02', None)]),
        ])
    app.state.workspace_service.repository = repo
    with TestClient(app) as client:
        response = client.get(path, headers={'X-Demo-Employee-Id': '60'})
    assert response.status_code == 200
    assert response.headers['cache-control'] == 'no-store'
    assert [s['respondent_count'] for s in response.json()['surveys']] == [2200, 0]
    assert [(r['group_id'], r['survey_id'], r['engagement_mean'], r['scored_item_count'])
            for r in response.json()['results']] == [(1, 1, 3, 2), (2, 1, 5, 1), (1, 2, 1, 1)]
    assert [(r['category_aggregates'][0]['mean_score'], r['category_aggregates'][0]['included_mean_count'])
            for r in response.json()['results']] == [(3, 2), (5, 1), (1, 1)]
    assert all(len(r['category_aggregates']) == 4 for r in response.json()['results'])
    assert [(r['previous_survey_id'], r['previous_mean_delta'], r['company_mean_delta'])
            for r in response.json()['results']] == [(2, 2, -2), (2, None, 0), (None, None, None)]


@pytest.mark.parametrize('respondents', [0, 2200])
def test_engagement_repository_keeps_wave_respondents_separate_from_group_item_counts(respondents):
    connection = Mock()
    connection.execute.return_value.mappings.return_value.first.return_value = EMPLOYEE
    row = dict(**engagement_item('Q01', 4, response_count=186), group_id=3,
               group_name='Team A', group_type='Team', survey_id=1,
               reporting_period='Wave A', survey_respondent_count=respondents,
               survey_start_date=date(2026, 1, 1), survey_end_date=date(2026, 6, 30))
    connection.execute.return_value.mappings.return_value.all.return_value = [row]
    @contextmanager
    def read(): yield connection
    repo = WorkspaceRepository(SimpleNamespace(read=read))
    data = WorkspaceService(repo).engagement(Actor(60, 'manager'))
    assert data.surveys[0].respondent_count == respondents
    assert data.surveys[0].start_date == date(2026, 1, 1)
    assert data.surveys[0].end_date == date(2026, 6, 30)
    assert data.results[0].items[0].response_count == 186
    assert data.results[0].engagement_mean == 4
    assert connection.execute.call_count == 2
    assert 's.respondent_count AS survey_respondent_count' in str(connection.execute.call_args.args[0])
    # Survey metadata belongs on surveys, not inside question result dictionaries.
    raw = repo.engagement(Actor(60, 'manager'))
    assert 'survey_respondent_count' not in raw['results'][0]['items'][0]
    assert 'survey_start_date' not in raw['results'][0]['items'][0]


@pytest.mark.parametrize('previous_intervals,expected', [
    ([('2025-07-01', '2025-12-31')], 2),
    ([], None),
    ([('2025-07-01', '2026-01-01')], None),  # Overlap/touch is not a preceding wave.
    ([('2025-07-01', '2025-01-01')], None),
    ([('2025-07-01', None)], None),
    ([('2025-07-01', '2025-12-31'), ('2025-07-01', '2025-12-30')], None),
    ([('2024-01-01', '2024-12-31'), ('2025-07-01', '2026-02-01')], None),
])
def test_engagement_previous_wave_requires_unambiguous_adjacent_nonoverlapping_dates(previous_intervals, expected):
    current = EngagementSurvey(survey_id=1, reporting_period='Arbitrary label',
                              start_date='2026-01-01', end_date='2026-06-30')
    surveys = [current, *(EngagementSurvey(survey_id=i + 2, reporting_period='Not sortable',
        start_date=start, end_date=end) for i, (start, end) in enumerate(previous_intervals))]
    previous = preceding_survey(current, surveys)
    assert (previous.survey_id if previous else None) == expected
    assert preceding_survey(EngagementSurvey(survey_id=99, reporting_period='Undated'), surveys) is None


@pytest.mark.parametrize('current_mean,previous_mean,expected', [(4.0, 3.9, 0.1), (3.9, 4.0, -0.1), (4.0, 4.0, 0), (None, 4.0, None), (4.0, None, None)])
def test_engagement_deltas_preserve_sign_zero_missing_and_do_not_skip_missing_previous_mean(current_mean, previous_mean, expected):
    repo = Mock()
    repo.engagement.return_value = dict(groups=[], scope_note='Group context', truncated=False,
        surveys=[dict(survey_id=1, reporting_period='Current', start_date='2026-01-01', end_date='2026-06-30'),
                 dict(survey_id=2, reporting_period='Previous', start_date='2025-07-01', end_date='2025-12-31'),
                 dict(survey_id=3, reporting_period='Older', start_date='2025-01-01', end_date='2025-06-30')],
        results=[dict(group_id=1, survey_id=1, items=[engagement_item('Q01', current_mean)]),
                 dict(group_id=1, survey_id=2, items=[engagement_item('Q01', previous_mean)]),
                 dict(group_id=1, survey_id=3, items=[engagement_item('Q01', 1)])])
    result = WorkspaceService(repo).engagement(Actor(60, 'manager')).results[0]
    assert result.previous_survey_id == 2
    assert result.previous_mean_delta == (pytest.approx(expected) if expected is not None else None)
    assert result.company_mean_delta is None


def test_category_membership_unrounded_weights_sparse_null_zero_and_unknowns():
    repo = Mock()
    rows = [engagement_item('Q12', None), engagement_item('Q00', 5),
            engagement_item('Q02', 2.3440860215053765, 999),
            engagement_item('unknown', 5), engagement_item('Q01', 4.483870967741935, 0),
            engagement_item('Q04', 0), engagement_item('Q03', None)]
    repo.engagement.return_value = dict(groups=[], surveys=[], scope_note='Group context',
        truncated=True, results=[dict(group_id=1, survey_id=1, items=rows)])
    data = WorkspaceService(repo).engagement(Actor(60, 'manager'))
    categories = data.results[0].category_aggregates
    assert [(c.category_id, c.label, c.question_ids) for c in categories] == [
        ('basic_needs', 'Basic Needs', ['Q01', 'Q02']),
        ('individual', 'Individual', ['Q03', 'Q04', 'Q05', 'Q06']),
        ('teamwork', 'Teamwork', ['Q07', 'Q08', 'Q09', 'Q10']),
        ('growth', 'Growth', ['Q11', 'Q12'])]
    assert [c.included_mean_count for c in categories] == [2, 1, 0, 0]
    assert categories[0].mean_score == pytest.approx(3.413978494623656)
    assert [c.mean_score for c in categories[1:]] == [0, None, None]
    assert data.truncated
    assert [r.model_dump(exclude={'response_distribution', 'company_comparison'}) for r in data.results[0].items] == rows


def test_complete_category_means_use_exact_membership_in_source_independent_order():
    repo = Mock()
    rows = [engagement_item(f'Q{i:02}', i / 3, response_count=i * 10) for i in range(12, 0, -1)]
    repo.engagement.return_value = dict(groups=[], surveys=[], scope_note='Group context',
        truncated=False, results=[dict(group_id=1, survey_id=1, items=rows),
                                  dict(group_id=2, survey_id=1, items=[]),
                                  dict(group_id=1, survey_id=2, items=[engagement_item('Q01', None)])])
    results = WorkspaceService(repo).engagement(Actor(60, 'manager')).results
    assert [c.mean_score for c in results[0].category_aggregates] == pytest.approx([0.5, 1.5, 8.5 / 3, 11.5 / 3])
    assert [c.included_mean_count for c in results[0].category_aggregates] == [2, 4, 4, 2]
    for result in results[1:]:
        assert [c.mean_score for c in result.category_aggregates] == [None] * 4
        assert [c.included_mean_count for c in result.category_aggregates] == [0] * 4


@pytest.mark.parametrize('counts,total,status,percentages', [
    ([0, 0, 10, 76, 100], 186, 'available', [0, 0, 10 / 186 * 100, 76 / 186 * 100, 100 / 186 * 100]),
    ([1, 1, 1, 0, 0], 3, 'available', [100 / 3, 100 / 3, 100 / 3, 0, 0]),
    ([0, 0, 0, 0, 1], 1, 'available', [0, 0, 0, 0, 100]),
    ([0, 0, 0, 0, 0], 0, 'empty', None),
    ([None, 0, 0, 0, 1], 1, 'incomplete', None),
    ([None] * 5, None, 'incomplete', None),
    ([0, 0, 0, 0, 1], None, 'incomplete', None),
    ([0, 0, 0, 0, 1], 10, 'inconsistent', None),
    ([0, 0, 0, 0, 1], 0, 'inconsistent', None),
    ([-1, 0, 0, 0, 2], 1, 'inconsistent', None),
    ([0, 0, 0, 0, 0], -1, 'inconsistent', None),
])
def test_response_distribution_uses_only_reconciled_recorded_item_counts(counts, total, status, percentages):
    repo = Mock()
    row = engagement_item('Q01', None, response_count=total)
    row.update({f'score_{score}_count': count for score, count in enumerate(counts, 1)})
    # Stored top-box and mean may be missing/different; never backfill count shares.
    row['top_box_pct'] = 17
    repo.engagement.return_value = dict(groups=[], surveys=[], scope_note='Group context',
        truncated=False, results=[dict(group_id=1, survey_id=1, items=[row])])
    item = WorkspaceService(repo).engagement(Actor(60, 'manager')).results[0].items[0]
    assert item.response_distribution.status == status
    assert item.response_distribution.percentages == (pytest.approx(percentages) if percentages else None)
    assert item.model_dump(exclude={'response_distribution', 'company_comparison'}) == row
    assert item.is_suppressed


@pytest.mark.parametrize('path', ['/manager/engagement', '/manager/reports/7/engagement'])
def test_response_distributions_serialize_without_mixing_questions_groups_or_waves(path):
    app, _ = fixture_app()
    repo = Mock()
    def row(qid, counts):
        return dict(engagement_item(qid, 3, response_count=sum(counts)),
                    **{f'score_{i}_count': count for i, count in enumerate(counts, 1)})
    repo.engagement.return_value = dict(groups=[], surveys=[], scope_note='Group context',
        truncated=False, results=[
            dict(group_id=1, survey_id=1, items=[row('Q01', [0, 0, 0, 0, 1]), row('Q02', [2, 0, 0, 0, 0])]),
            dict(group_id=2, survey_id=1, items=[row('Q01', [0, 1, 0, 0, 0])]),
            dict(group_id=1, survey_id=2, items=[row('Q01', [0, 0, 1, 0, 0])])])
    app.state.workspace_service.repository = repo
    with TestClient(app) as client:
        response = client.get(path, headers={'X-Demo-Employee-Id': '60'})
    assert response.status_code == 200
    assert [[item['response_distribution']['percentages'] for item in result['items']]
            for result in response.json()['results']] == [
                [[0, 0, 0, 0, 100], [100, 0, 0, 0, 0]],
                [[0, 100, 0, 0, 0]], [[0, 0, 100, 0, 0]]]
    repo.engagement.assert_called_once()


@pytest.mark.parametrize('mean,company,expected', [
    (4.483870967741935, 4, 12.096774193548374), (3, 4, -25), (0, 4, -100),
    (4, 4, 0), (None, 4, None), (4, None, None), (4, 0, None), (0, 0, None),
])
def test_bar_company_comparison_preserves_unrounded_relative_difference(mean, company, expected):
    from app.services.workspace import company_comparison
    comparison = company_comparison(mean, company, int(company is not None))
    assert comparison.mean_score == company
    assert comparison.difference_pct == (pytest.approx(expected) if expected is not None else None)


@pytest.mark.parametrize('path', ['/manager/engagement', '/manager/reports/7/engagement'])
def test_bar_company_comparisons_match_category_question_and_exact_wave(path):
    app, _ = fixture_app()
    repo = Mock()
    repo.engagement.return_value = dict(groups=[
        dict(group_id=1, group_name='Team A', group_type='Team'),
        dict(group_id=2, group_name='Team B', group_type='Team'),
        dict(group_id=3, group_name='Company', group_type='Company')],
        surveys=[], scope_note='Group context', truncated=True, results=[
            dict(group_id=1, survey_id=1, items=[engagement_item('Q02', 0, 0),
                engagement_item('Q01', 4.483870967741935, 999), engagement_item('Q04', None)]),
            dict(group_id=2, survey_id=1, items=[engagement_item('Q01', 3)]),
            dict(group_id=3, survey_id=1, items=[engagement_item('Q01', 4),
                engagement_item('Q02', 0), engagement_item('Q04', 2)]),
            dict(group_id=3, survey_id=2, items=[engagement_item('Q01', 1)]),
            dict(group_id=1, survey_id=2, items=[engagement_item('Q01', 1)]),
            dict(group_id=1, survey_id=3, items=[engagement_item('Q01', 4)])])
    app.state.workspace_service.repository = repo
    with TestClient(app) as client:
        response = client.get(path, headers={'X-Demo-Employee-Id': '60'})
    assert response.status_code == 200
    results = response.json()['results']
    first = results[0]
    assert first['items'][0]['company_comparison'] == dict(mean_score=0, difference_pct=None, included_mean_count=1)
    assert first['items'][1]['company_comparison']['difference_pct'] == pytest.approx(12.096774193548374)
    assert first['items'][2]['company_comparison'] == dict(mean_score=2, difference_pct=None, included_mean_count=1)
    assert first['category_aggregates'][0]['company_comparison']['mean_score'] == 2
    assert first['category_aggregates'][0]['company_comparison']['difference_pct'] == pytest.approx(12.096774193548374)
    assert first['category_aggregates'][0]['company_comparison']['included_mean_count'] == 2
    assert first['category_aggregates'][1]['company_comparison'] == dict(mean_score=2, difference_pct=None, included_mean_count=1)
    assert first['category_aggregates'][2]['company_comparison'] == dict(mean_score=None, difference_pct=None, included_mean_count=0)
    assert results[1]['items'][0]['company_comparison']['difference_pct'] == -25
    assert results[2]['items'][0]['company_comparison']['difference_pct'] == 0
    assert results[4]['items'][0]['company_comparison'] == dict(mean_score=1, difference_pct=0, included_mean_count=1)
    assert results[5]['items'][0]['company_comparison'] == dict(mean_score=None, difference_pct=None, included_mean_count=0)
    assert response.json()['truncated']


def test_ambiguous_company_groups_do_not_supply_bar_benchmarks():
    repo = Mock()
    repo.engagement.return_value = dict(groups=[
        dict(group_id=2, group_name='Company A', group_type='Company'),
        dict(group_id=3, group_name='Company B', group_type='Company')],
        surveys=[], scope_note='Group context', truncated=False, results=[
            dict(group_id=1, survey_id=1, items=[engagement_item('Q01', 4)]),
            dict(group_id=2, survey_id=1, items=[engagement_item('Q01', 3)]),
            dict(group_id=3, survey_id=1, items=[engagement_item('Q01', 5)])])
    result = WorkspaceService(repo).engagement(Actor(60, 'manager')).results[0]
    assert result.items[0].company_comparison.mean_score is None
    assert result.category_aggregates[0].company_comparison.mean_score is None
