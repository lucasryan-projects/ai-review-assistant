import json
from unittest.mock import Mock

from fastapi.testclient import TestClient

from app.config import Settings
from app.database import DatabaseUnavailable
from app.main import create_app
from app.presentation import Presentation
from app.services.access import unavailable
from app.workspace_models import AnswerResult, WorkspaceAnswer
from test_demo import EMPLOYEE, URL
from test_workspace import bundle

RECORD = '/manager/reports/7/record'
ENGAGEMENT = '/manager/reports/7/engagement'
MANAGER = {'X-Demo-Employee-Id': '60'}
HR = {'X-Demo-Employee-Id': '1'}


def fixture(tmp_path):
    path = tmp_path / 'presentation.json'
    path.write_text(json.dumps({
        'personas': [{'employee_id': 60, 'role': 'manager', 'employees': [7]}],
        'pages': {'records': ['/manager/reports/{employee_id}/record'],
                  'team_overview': ['/manager/reports/{employee_id}/engagement']},
    }))
    presentation = Presentation(path)
    app = create_app(Settings(database_url=URL, demo_identity_enabled=True), presentation=presentation)
    app.state.database.check = Mock()
    app.state.demo_service.repository = Mock()
    app.state.demo_service.repository.employee.side_effect = lambda value: dict(EMPLOYEE, employee_id=value)
    app.state.demo_service.repository.reports.return_value = []
    app.state.workspace_service.repository = Mock()
    app.state.workspace_service.repository.bundle.side_effect = (
        lambda actor, subject: bundle().model_copy(update={'gaps': [str(actor.employee_id)]})
    )
    app.state.workspace_service.repository.engagement.return_value = dict(
        groups=[], surveys=[], results=[], scope_note='No fixture results', truncated=False)
    app.state.workspace_service.repository.engagement_scope.return_value = ((1, 2, 12, 'Team'),)
    presentation.initialize_agent = Mock(return_value=None)
    return app, presentation, app.state.workspace_service.repository


async def finish(presentation):
    await presentation.task


def test_warm_scoped_cache_and_live_turns(tmp_path):
    app, presentation, repository = fixture(tmp_path)
    app.state.workspace_assistant.answer = Mock(return_value=AnswerResult(
        content=WorkspaceAnswer(answer='Live fixture', discussion_questions=[], data_gaps=[], cited_record_ids=[]),
        sources=[], mode='openai'))

    with TestClient(app, root_path='/api') as client:
        client.portal.call(finish, presentation)
        assert presentation.cache.count() == 2
        app.state.workspace_assistant.answer.assert_not_called()
        first = client.get('/api' + RECORD, headers=MANAGER)
        assert first.headers['x-presentation-cache'] == 'hit'
        assert first.headers['cache-control'] == 'no-store'
        assert first.json()['gaps'] == ['60']
        repository.bundle.assert_called_once()

        assert client.get('/api' + RECORD).status_code == 401
        assert client.get('/api' + RECORD, headers={'X-Demo-Employee-Id': '69'}).status_code == 401
        assert client.get('/api' + RECORD + '?unrecognized=1', headers=MANAGER).status_code == 422
        assert client.get('/api/demo/personas').json()['personas'][-1]['employee_id'] == 1
        assert client.get('/api' + RECORD, headers=HR).json()['gaps'] == ['1']
        assert 'x-presentation-cache' not in client.get('/api/manager/reports/8/record', headers=MANAGER).headers

        repository.require_report.side_effect = unavailable()
        assert client.get('/api' + RECORD, headers=MANAGER).status_code == 404
        repository.require_report.side_effect = None

        assert client.get('/api' + ENGAGEMENT, headers=MANAGER).headers['x-presentation-cache'] == 'hit'
        repository.engagement_scope.return_value = ((9, 2, 34, 'Team'),)
        assert client.get('/api' + ENGAGEMENT, headers=MANAGER).headers['x-presentation-cache'] == 'miss'

        for _ in range(2):
            response = client.post('/api/manager/reports/7/conversation', headers=MANAGER, json={'question': 'Summary'})
            assert response.status_code == 200 and 'x-presentation-cache' not in response.headers
        assert app.state.workspace_assistant.answer.call_count == 2
        assert client.get('/api' + RECORD, headers=MANAGER).headers['x-presentation-cache'] == 'hit'


def test_failed_startup_retry_and_committed_update(tmp_path):
    app, presentation, repository = fixture(tmp_path)
    app.state.database.check.side_effect = DatabaseUnavailable()

    @app.patch('/manager/test-record')
    def edit_fixture():
        repository.bundle.side_effect = None
        repository.bundle.return_value = bundle().model_copy(update={'gaps': ['Changed record']})
        return {'status': 'saved'}

    with TestClient(app) as client:
        client.portal.call(finish, presentation)
        failed = client.get('/presentation/status').json()
        assert failed['steps']['database']['issues'] == 1
        assert not failed['running']
        assert failed['cached'] == 0
        repository.bundle.assert_not_called()

        app.state.database.check.side_effect = None
        assert client.post('/presentation/retry').status_code == 202
        client.portal.call(finish, presentation)
        assert client.get(RECORD, headers=MANAGER).headers['x-presentation-cache'] == 'hit'
        assert client.patch('/manager/test-record').status_code == 200
        changed = client.get(RECORD, headers=MANAGER)
        assert changed.headers['x-presentation-cache'] == 'miss'
        assert changed.json()['gaps'] == ['Changed record']
        assert client.get(RECORD, headers=MANAGER).headers['x-presentation-cache'] == 'hit'


def test_normal_workflow_has_no_readiness_routes():
    app = create_app(Settings(database_url=URL))
    assert TestClient(app).get('/presentation/status').status_code == 404
