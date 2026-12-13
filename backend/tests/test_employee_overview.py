from datetime import date
import pytest
from app.services.employee_overview import summarize
from app.workspace_models import Record, RecordBundle
from test_demo import EMPLOYEE

TODAY = date(2026, 11, 17)
def record(category, id, status=None, title='Record', **fields):
    return Record(record_id=f'{category}:{id}',category=category,title=title,status=status,fields=fields)
def summary(*records):
    return summarize(RecordBundle(employee=EMPLOYEE,records=list(records),counts={},gaps=[]),TODAY)

def test_empty_is_unavailable_and_not_zero_percent():
    d=summary()
    assert d.delivery.percent is None and d.delivery.eligible==0
    assert d.latest is None and d.latest_task is None
    assert d.goals.total==d.training.total==0
    assert d.heatmap_scale is None


@pytest.mark.parametrize('ratings,expected', [
    ((3.7, 3.8), (3.25, 4.25)),
    ((4, 4), (3.5, 4.5)),
    ((1, 1.1), (1, 2)),
    ((4.9, 5), (4, 5)),
    ((1, 5), (1, 5)),
    ((2, 4), (2, 4)),
])
def test_heatmap_stretches_shared_range_without_changing_scores(ratings, expected):
    first=record('reviews',1,title='2026-Q1',rating_work_quality=ratings[0],rating_comm=None)
    second=record('reviews',2,title='2026-Q2',rating_adapt=ratings[1])
    unrecognized=record('reviews',3,title='Unrecognized',rating_work_quality=1)
    d=summary(first,second,unrecognized)
    assert (d.heatmap_scale.minimum,d.heatmap_scale.maximum)==pytest.approx(expected)
    assert d.reviews[0].fields['rating_adapt']==ratings[1]
    assert d.reviews[1].fields['rating_work_quality']==ratings[0]
    assert d.reviews[1].fields['rating_comm'] is None
    assert first.fields['rating_work_quality']==ratings[0]


def test_overall_score_sets_color_scale_even_without_competencies():
    d=summary(record('reviews',1,title='2026-Q1',rating_work_quality=None,rating_overall=4))
    assert (d.heatmap_scale.minimum, d.heatmap_scale.maximum) == (3.5, 4.5)

def test_delivery_denominator_and_recent_activity():
    d=summary(
        record('tasks',1,'Complete',due_date='2026-01-01',complete_date='2025-12-31'),
        record('tasks',2,'Complete',due_date='2026-02-01',complete_date='2026-02-02'),
        record('tasks',3,'Complete',due_date=None,complete_date='2026-03-01'),
        record('tasks',4,'Complete',due_date='2026-02-01',complete_date=None),
        record('tasks',5,'In Progress',due_date='2026-11-16',complete_date=None),
        record('tasks',6,'Cancelled',due_date='2026-01-01'),
        record('tasks',7,'Not Started',due_date='2026-11-17'),
        record('tasks',8,'Complete',due_date='2025-12-31',complete_date='2026-04-01'))
    assert (d.delivery.on_time,d.delivery.eligible,d.delivery.percent)==(1,3,None)
    assert d.delivery.missing_due==d.delivery.missing_completion==1
    assert d.latest_task.record_id=='tasks:8'
    assert [r.record_id for r in d.overdue_tasks]==['tasks:5']

def test_annual_goal_periods_and_training_assignment_year():
    d=summary(
        record('goals',1,'Completed',start_date='2025-12-01',end_date='2026-01-31'),
        record('goals',2,'In Progress',end_date='2026-12-31'),
        record('goals',3,'Cancelled',start_date='2026-02-01'),
        record('goals',4,None),
        record('goals',5,'Completed',start_date='2027-01-01',end_date='2026-01-01'),
        record('goals',6,'Completed',start_date='2025-01-01',end_date='2025-12-31'),
        record('training',1,'Completed',assigned_date='2026-01-01'),
        record('training',2,'Withdrawn',assigned_date='2026-01-01'),
        record('training',3,'In progress',assigned_date='2026-02-01'),
        record('training',4,'Not started',assigned_date='2025-01-01',due_date=None))
    assert (d.goals.completed,d.goals.total)==(1,3)
    assert (d.training.completed,d.training.total)==(1,2)
    assert len(d.outstanding_training)==2

def test_quarter_order_point_changes_missing_ratings_and_duplicates():
    a=record('reviews',99,title='2025-Q4',rating_work_quality=4.,rating_comm=2.,rating_overall=3.5)
    b=record('reviews',1,title='2026-Q2',rating_work_quality=3.5,rating_comm=None,rating_overall=4.)
    bad=record('reviews',2,title='Unknown',rating_work_quality=5.)
    d=summary(bad,a,b)
    assert d.latest.record.record_id=='reviews:1'
    assert d.latest.previous_period=='2025-Q4'
    assert d.latest.changes['rating_work_quality']==-.5
    assert d.latest.changes['rating_overall']==.5
    assert d.latest.changes['rating_comm'] is None
    assert len(d.reviews)==2
    assert summary(a,b,record('reviews',3,title='2026-Q2')).latest is None
    assert summary(a,b,record('reviews',4,title='2025-Q4')).latest.previous_period is None

def test_overview_api_authorization_and_query_rejection():
    from unittest.mock import Mock
    from fastapi.testclient import TestClient
    from test_demo import fixture_app
    from app.services.access import DemoError
    app,_=fixture_app()
    repo=Mock()
    repo.overview_records.return_value=RecordBundle(employee=EMPLOYEE,records=[],counts={},gaps=[])
    app.state.workspace_service.repository=repo
    with TestClient(app) as client:
        path='/manager/reports/7/overview'
        assert client.get(path).status_code==401
        for actor in (69,):
            assert client.get(path,headers={'X-Demo-Employee-Id':str(actor)}).status_code==403
        repo.overview_records.assert_not_called()
        headers={'X-Demo-Employee-Id':'60'}
        response=client.get(path,headers=headers)
        assert response.status_code==200 and response.headers['cache-control']=='no-store'
        assert response.json()['delivery']['percent'] is None
        assert client.get(path+'?employee_id=8',headers=headers).status_code==422
        repo.overview_records.side_effect=DemoError(404,'employee_unavailable','Unavailable')
        assert client.get(path,headers=headers).status_code==404

def test_full_population_repository_keeps_scope_and_no_limit():
    from contextlib import contextmanager
    from types import SimpleNamespace
    from unittest.mock import Mock
    from app.repositories.workspace import WorkspaceRepository
    from app.services.access import Actor, DemoError
    import pytest
    c=Mock()
    c.execute.return_value.mappings.return_value.first.return_value=EMPLOYEE
    c.execute.return_value.mappings.return_value.all.return_value=[]
    c.execute.return_value.scalar_one.return_value=0
    @contextmanager
    def read(): yield c
    repo=WorkspaceRepository(SimpleNamespace(read=read))
    repo.overview_records(Actor(60,'manager'),7)
    for call in c.execute.call_args_list:
        sql,params=str(call.args[0]),call.args[1]
        assert 'LIMIT' not in sql
        assert 'e.supervisor_id=:actor_id' in sql and 'e.employee_id<>:actor_id' in sql
        assert 'actor_statuses' in sql and 'target_statuses' in sql
        assert params['actor_id']==60 and params['subject_id']==7
        assert 'self_assessments' not in sql
    c.reset_mock()
    c.execute.return_value.mappings.return_value.first.return_value=None
    with pytest.raises(DemoError): repo.overview_records(Actor(60,'manager'),60)
    assert c.execute.call_count==1
