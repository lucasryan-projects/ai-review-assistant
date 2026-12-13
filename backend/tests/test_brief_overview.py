from datetime import date

from app.repositories.workspace import PROJECTIONS
from app.workspace_models import Record
from test_review_brief import P, SCOPE, api, open_brief


def row(category, number, status=None, title='Record', **fields):
    return Record(category=category, record_id=f'{PROJECTIONS[category][0]}:{number}',
                  title=title, fields=fields, status=status)


def metrics(brief):
    return {m['key']: m for m in brief['overview']['metrics']}


def test_annual_snapshot_and_sources(api, monkeypatch):
    client, store = api
    store.today = lambda: date(2026, 9, 30)
    rows = [
        row('goals', 1, 'Completed', start_date='2025-12-30', end_date='2026-01-01'),
        row('goals', 2, 'Cancelled', end_date='2026-12-31'),
        row('goals', 3, None, start_date='2026-05-01'),
        row('goals', 4, 'Completed', start_date='2027-01-01'),
        row('goals', 5, 'Completed', end_date='2025-12-31', start_date='2026-01-01'),
        row('training', 1, 'Completed', assigned_date='2026-01-01', completion_date='2027-01-02'),
        row('training', 2, 'Withdrawn', assigned_date='2026-09-30'),
        row('training', 3, 'Completed', assigned_date='2025-12-31', completion_date='2026-01-02'),
        row('tasks', 1, 'Complete', due_date='2026-01-01', complete_date='2026-01-01T23:00'),
        row('tasks', 2, 'Complete', due_date='2026-12-31', complete_date='2027-01-01'),
        row('tasks', 3, 'Complete', due_date='2026-02-02', complete_date='2026-01-31'),
        row('tasks', 4, 'Complete'), row('tasks', 5, 'In Progress', due_date='2025-01-01'),
        row('reviews', 1, title='2025-Q4', rating_overall=3.5),
        row('reviews', 2, title='2026-Q3', rating_overall=4.25),
        row('reviews', 3, title='2026-Q4', rating_overall=1),
        row('reviews', 4, title='annual', rating_overall=2),
    ]
    reads = store.repository
    profile_facts = reads.profile_facts

    def org_profile(*args):
        return dict(profile_facts(*args), department_id=3, department_name='Retail Banking',
                    team_id=4, team_name='Branch Operations')

    monkeypatch.setattr(reads, 'profile_facts', org_profile)
    reads.rows = [(7, r) for r in rows] + [(8, row('goals', 99, 'Completed', start_date='2026-01-01'))]
    path, handle, brief = open_brief(client)
    assert brief['state'] == 'draft' and not brief['evidence']
    assert all(not s['blocks'] for s in brief['sections'])
    overview = brief['overview']
    assert overview['template_version'] == 'annual-v2' and overview['as_of'] == '2026-09-30'
    paragraph = overview['original_text']
    assert overview['display_text'] == paragraph
    assert paragraph.startswith('Test Person is an Analyst in the Retail Banking department '
                                'on the Branch Operations team. ')
    for clause in ('Counts reflect statuses observed on September 30, 2026.',
                   'with the company since May 1, 2020', 'in the current role since January 3, 2024',
                   '3 goals with planned dates overlapping 2026',
                   '1 was recorded as Completed', '1 non-withdrawn training assignment with assignment dates in 2026',
                   '3 tasks due in 2026 were recorded as Complete, with 2 on time (66.7%)',
                   '2026-Q3 overall rating was 4.25 out of 5, 0.75 rating points higher than 2025-Q4'):
        assert clause in paragraph
    m = metrics(brief)
    for key, unit, value, numerator, denominator, ids in [
        ('completed_goals', 'goals', 1, 1, 3, ['employee_goals:1','employee_goals:2','employee_goals:3']),
        ('completed_training', 'assignments', 1, 1, 1, ['employee_training:1']),
        ('on_time_delivery', 'percent', 66.7, 2, 3, ['project_tasks:1','project_tasks:2','project_tasks:3']),
    ]:
        metric = m[key]
        assert (metric['unit'], metric['value'], metric['numerator'], metric['denominator']) == (
            unit, value, numerator, denominator)
        assert [s['record_id'] for s in metric['sources']] == ids
    assert m['on_time_delivery']['exclusions'] == dict(incomplete_all_years=1, missing_due_all_years=1,
                                                        missing_completion_in_due_year=0)
    assert m['completed_goals']['exclusions']['missing_or_reversed_period_all_years'] == 1
    assert m['rating_overall']['comparator']['value'] == 3.5
    assert m['rating_overall']['exclusions'] == dict(after_cutoff_all_years=1, unrecognized_period_all_years=1)
    for key, record_id, field, expected in [('position_title','positions:2','position_title','Analyst'),
            ('on_time_delivery','project_tasks:2','complete_date','2027-01-01'),
            ('rating_overall','performance_reviews:1','rating_overall',3.5)]:
        response = client.post(path+'/source-inspections', json=dict(metric_key=key, record_id=record_id))
        assert response.json()['detail'][field] == expected
    denied = dict(metric_key='rating_overall', record_id='performance_reviews:3')
    assert client.post(path+'/source-inspections', json=denied).status_code == 404
    reads.rows.reverse()
    another = client.post(P, json={}, headers={'x-review-workspace':'other'}).json()
    assert another['overview'] == overview
    assert client.get(path, headers={'x-review-workspace':'other'}).status_code == 404
    rows[-3].fields['rating_overall'] = 2
    assert client.patch(path+'/overview', json=dict(display_text='Edited')).status_code == 200
    resumed = client.post(P, json=dict(review_session_id=handle.session_id, brief_id=handle.brief_id))
    assert resumed.status_code == 200 and resumed.json()['brief_id'] == brief['brief_id']
    assert resumed.json()['overview'] == dict(overview, display_text='Edited')
    reads.report = False
    for response in [client.get(path), client.post(path+'/source-inspections', json=denied)]:
        assert response.status_code == 404 and 'Analyst' not in response.text


def test_gaps_and_measured_zeros(api):
    client, store = api
    _, _, empty = open_brief(client)
    assert metrics(empty)['completed_goals']['value'] == 0
    assert metrics(empty)['on_time_delivery']['denominator'] == 0
    assert metrics(empty)['on_time_delivery']['value'] is None
    text = empty['overview']['original_text']
    assert 'Analyst' in text and all(n not in text for n in ('goal', 'assignment', 'rating', 'task'))
    store.repository.rows = [(7, r) for r in [
        row('goals', 1), row('training', 1, 'Completed'),
        row('tasks', 1, 'Complete', due_date='2026-01-01'),
        row('reviews', 1, title='2026-Q1', rating_overall=4),
        row('reviews', 2, title='2026 Q1', rating_overall=3),
    ]]
    def open_workspace(tab):
        return client.post(P, json={}, headers={'x-review-workspace':tab}).json()
    missing = open_workspace('missing')
    m = metrics(missing)
    for key in ('completed_goals','completed_training','on_time_delivery','rating_overall'):
        assert m[key]['value'] is None and m[key]['missing_reason']
    assert m['on_time_delivery']['denominator'] == 1 and m['on_time_delivery']['numerator'] is None
    assert '1 task due in 2026 was recorded as Complete.' in missing['overview']['original_text']
    store.repository.rows.append((7, row('reviews', 3, title='2026-Q2', rating_overall=2, rating_comm=6)))
    m = metrics(open_workspace('duplicate-prior'))
    assert m['rating_overall']['value'] == 2 and m['rating_overall']['comparator'] is None
    assert m['rating_comm']['value'] is None
    store.repository.rows = store.repository.rows[-1:]
    assert metrics(open_workspace('no-prior'))['rating_overall']['comparator'] is None


def test_required_read_failure_allows_clean_retry(api, monkeypatch):
    client, store = api
    reads = store.repository
    read = reads.overview_records

    def incomplete(*args):
        bundle = read(*args)
        bundle.counts['goals'] += 1
        return bundle

    monkeypatch.setattr(reads, 'overview_records', incomplete)
    failed = client.post(P, json={})
    assert failed.status_code == 503 and failed.json()['detail']['code'] == 'snapshot_unavailable'
    assert not store._sessions and not store._periods
    monkeypatch.setattr(reads, 'overview_records', read)
    path, _, brief = open_brief(client)
    assert client.get(path).json() == brief
