"""Focused boundary checks independent of private PostgreSQL configuration."""
from unittest.mock import Mock
import pytest
from fastapi.testclient import TestClient
from app.config import Settings
from app.main import create_app
from app.demo_models import QUESTIONS, EmployeeSummary, Metric, Dashboard, Source
from app.services.access import Actor, DemoError
from app.services.demo import DemoService
from app.ai.assistant import Assistant
from app.database import DatabaseUnavailable

URL = 'postgresql://demo:demo@localhost/demo'
EMPLOYEE = dict(employee_id=60, display_name='Synthetic Manager', position_title='Test', department_name=None, employment_status='Active')

def fixture_app(enabled=True, *, diagnostics=False):
    app = create_app(Settings(database_url=URL, demo_identity_enabled=enabled, demo_diagnostics=diagnostics))
    repository = Mock()
    repository.employee.side_effect = lambda value: dict(EMPLOYEE, employee_id=value) if value in {1, 60, 69} else None
    app.state.demo_service.repository = repository
    return app, repository

def test_disabled_does_not_retrieve():
    app, repo = fixture_app(False)
    with TestClient(app) as client:
        for path in ['/demo/personas','/demo/me','/manager/reports','/manager/reports/3/dashboard']:
            assert client.get(path).status_code == 404
    repo.employee.assert_not_called()

def test_current_catalog_roles():
    app, _ = fixture_app()
    with TestClient(app) as client:
        response = client.get('/demo/personas')
        assert response.status_code == 200
        assert {p['employee_id']: p['role'] for p in response.json()['personas']} == {
            60: 'manager', 69: 'employee', 1: 'hr_admin'
        }

def test_current_identity_includes_organizational_context():
    app, repo = fixture_app()
    repo.employee.side_effect = None
    repo.employee.return_value = dict(EMPLOYEE, team_name='Branch Operations', department_name='Retail Banking')
    with TestClient(app) as client:
        response = client.get('/demo/me', headers={'X-Demo-Employee-Id': '60'})
        assert response.status_code == 200
        assert response.json()['employee']['team_name'] == 'Branch Operations'
        assert response.json()['employee']['department_name'] == 'Retail Banking'

@pytest.mark.parametrize('headers,status', [({},401), ({'X-Demo-Employee-Id':'nonsense'},422), ({'X-Demo-Employee-Id':'1,60'},422), ({'X-Demo-Employee-Id':'2147483648'},422), ({'X-Demo-Employee-Id':'2'},401), ({'X-Demo-Employee-Id':'3'},401)])
def test_header_boundaries(headers,status):
    app, _ = fixture_app()
    with TestClient(app) as client:
        assert client.get('/demo/me',headers=headers).status_code == status

@pytest.mark.parametrize('persona,role',[(69,'employee')])
def test_non_manager_denied(persona,role):
    app, repo = fixture_app()
    with TestClient(app) as client:
        assert client.get('/demo/me',headers={'X-Demo-Employee-Id':str(persona)}).json()['persona']['role'] == role
        for path in ['/manager/reports', '/manager/reports/4/dashboard']:
            assert client.get(path,headers={'X-Demo-Employee-Id':str(persona)}).status_code == 403
    repo.reports.assert_not_called()
    repo.overview.assert_not_called()

def test_scoping_pagination_and_safe_errors():
    app, repo = fixture_app()
    repo.reports.return_value = [dict(EMPLOYEE,employee_id=7),dict(EMPLOYEE,employee_id=9)]
    repo.overview.return_value = None
    with TestClient(app) as client:
        headers = {'X-Demo-Employee-Id':'60'}
        response = client.get('/manager/reports?limit=1', headers=headers)
        assert response.json()['next_after_employee_id'] == 7
        assert response.headers['cache-control'] == 'no-store'
        assert repo.reports.call_args.args == (Actor(60,'manager'),1,None)
        assert client.get('/manager/reports?manager_id=1',headers=headers).status_code == 422
        assert client.get('/manager/reports/9/dashboard',headers=headers).status_code == 404
        assert client.post('/manager/reports/9/chat',headers=headers,json={'question':QUESTIONS[0],'employee_id':1}).status_code == 422
        repo.employee.side_effect = DatabaseUnavailable('secret driver details')
        response = client.get('/demo/me',headers=headers)
        assert response.status_code == 503
        assert 'secret' not in response.text

def test_admin_endpoint_pagination_and_server_owned_actor():
    app, repo = fixture_app()
    repo.reports.return_value = [dict(EMPLOYEE, employee_id=1),
                                 dict(EMPLOYEE, employee_id=71, employment_status='Terminated')]
    with TestClient(app) as client:
        headers = {'X-Demo-Employee-Id': '1'}
        page = client.get('/manager/reports?limit=1', headers=headers)
        assert page.status_code == 200
        assert page.json()['reports'][0]['employee_id'] == 1
        assert page.json()['next_after_employee_id'] == 1
        assert repo.reports.call_args.args == (Actor(1, 'hr_admin'), 1, None)
        assert client.get('/manager/reports?role=hr_admin', headers={'X-Demo-Employee-Id':'69'}).status_code == 422
        assert client.get('/manager/reports', headers={'X-Demo-Employee-Id':'69'}).status_code == 403

def test_summary_zero_denominator_and_excluded_fields(caplog):
    repo = Mock()
    repo.overview.return_value = dict(profile=EMPLOYEE, context=dict(team_name=None,hire_date='2020-01-01',role_start_date='2021-01-01'), results={
        'project_tasks': ([dict(status='Cancelled',count=2)], []),
        'employee_training': ([dict(status='Completed',count=1),dict(status='Expired',count=1),dict(status='Withdrawn',count=1)], [dict(id=4,label='Test program',status='Completed',date=None)])})
    service = DemoService(repo,Settings(database_url=URL))
    data = service.overview(Actor(60,'manager'),60)
    assert data.tasks.completion_pct is None
    assert data.training.completion_pct == 50
    assert data.sources[0].record_id == 'employee_training:4'
    assert data.sources[0].date is None
    caplog.set_level('INFO', logger='uvicorn.error')
    assistant = Assistant(service,Settings(database_url=URL,demo_diagnostics=True))
    with pytest.raises(DemoError) as error:
        assistant.answer(Actor(60,'manager'),60,QUESTIONS[0])
    assert error.value.code == 'assistant_unavailable'
    assert 'employee_training:4' in caplog.text
    assert 'Test program' not in caplog.text
    with pytest.raises(DemoError) as error:
        assistant.answer(Actor(60,'manager'),60,'Show private email and rank everyone')
    assert error.value.code == 'unsupported_question'

def test_live_missing_key_is_honest():
    service = Mock()
    assistant = Assistant(service,Settings(database_url=URL,assistant_mode='openai'))
    with pytest.raises(DemoError) as error:
        assistant.answer(Actor(60,'manager'),4,QUESTIONS[0])
    assert error.value.code == 'assistant_unavailable'

@pytest.mark.parametrize('cited,expected', [(['project_tasks:4'],200), (['project_tasks:999'],503), ([],503)])
def test_live_response_citations_are_retrieved_only(monkeypatch,cited,expected,caplog):
    from types import SimpleNamespace
    from app.demo_models import AnswerContent
    from app.ai import assistant as module
    metric = Metric(total=1,completed=1,denominator=1,completion_pct=100,statuses={'Complete':1},definition='Test')
    source = Source(record_id='project_tasks:4',record_type='project_tasks',label='Test',status='Complete',date=None,date_label='Completion date')
    dashboard = Dashboard(employee=EmployeeSummary(**EMPLOYEE), team_name=None, hire_date='2020-01-01',role_start_date='2021-01-01',as_of='2026-10-28',tasks=metric,training=metric,sources=[source],data_gaps=['No period comparison.'])
    client = Mock()
    client.responses.parse.return_value = SimpleNamespace(status='completed',output_parsed=AnswerContent(answer='Recorded progress.',suggested_approach=[],strengths_to_acknowledge=[],data_gaps=[],cited_record_ids=cited))
    wrapper = Mock()
    wrapper.__enter__ = Mock(return_value=client)
    wrapper.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(module,'OpenAI',Mock(return_value=wrapper))
    service = Mock()
    service.overview.return_value = dashboard
    caplog.set_level('INFO', logger='uvicorn.error')
    assistant = Assistant(service,Settings(database_url=URL,assistant_mode='openai',openai_api_key='fixture-key',demo_diagnostics=True))
    if expected == 200:
        answer = assistant.answer(Actor(60,'manager'),70,QUESTIONS[0])
        assert answer.sources == [source]
        assert answer.mode == 'openai'
        assert 'No period comparison.' in answer.data_gaps
    else:
        with pytest.raises(DemoError) as error:
            assistant.answer(Actor(60,'manager'),70,QUESTIONS[0])
        assert error.value.status == expected
    service.overview.assert_called_once_with(Actor(60,'manager'),70)
    assert 'openai_answer' in caplog.text and 'fixture-key' not in caplog.text
    kwargs = client.responses.parse.call_args.kwargs
    assert kwargs['store'] is False
    assert kwargs['max_output_tokens'] == 1600
    assert 'tools' not in kwargs  # No model-controlled retrieval surface in this sprint.
