"""The demo must report model failures without returning synthetic answers."""
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient
from openai import APIConnectionError, APITimeoutError, AuthenticationError

from app.config import Settings
from app.demo_models import QUESTIONS
from app.services.access import DemoError
from app.workspace_models import RecordBundle
from test_demo import EMPLOYEE, URL, fixture_app


@pytest.fixture(params=['chat', 'conversation'])
def endpoint(request):
    app, repository = fixture_app()
    repository.overview.return_value = dict(
        profile=EMPLOYEE,
        context=dict(team_name=None, hire_date='2020-01-01', role_start_date='2021-01-01'),
        results={'project_tasks': ([], []), 'employee_training': ([], [])},
    )
    workspace_repository = Mock()
    workspace_repository.bundle.return_value = RecordBundle(
        employee=EMPLOYEE, records=[], counts={'goals': 0}, gaps=[],
    )
    app.state.workspace_service.repository = workspace_repository
    suffix = request.param
    assistant = app.state.assistant if suffix == 'chat' else app.state.workspace_assistant
    module = 'app.ai.assistant' if suffix == 'chat' else 'app.ai.workspace'
    return app, repository, workspace_repository, assistant, module, suffix


def ask(client, suffix, actor=60):
    return client.post(
        f'/manager/reports/7/{suffix}',
        headers={'X-Demo-Employee-Id': str(actor)}, json={'question': QUESTIONS[0]},
    )


@pytest.mark.parametrize('configuration', [{}, {'openai_api_key': 'unused-key'}, {'assistant_mode': 'openai'}])
def test_no_model_returns_an_explicit_error_without_calling_provider(endpoint, monkeypatch, configuration):
    app, _, _, assistant, module, suffix = endpoint
    assistant.settings = Settings(database_url=URL, **configuration)
    provider = Mock()
    monkeypatch.setattr(module + '.OpenAI', provider)
    with TestClient(app) as client:
        response = ask(client, suffix)
    assert response.status_code == 503
    assert response.headers['cache-control'] == 'no-store'
    body = response.json()
    assert set(body) == {'detail'}
    assert body['detail']['code'] == 'assistant_unavailable'
    assert 'language model connection is not configured or enabled' in body['detail']['message']
    assert 'Your question was not sent' in body['detail']['message']
    provider.assert_not_called()


@pytest.mark.parametrize('failure', ['connection', 'timeout', 'authentication', 'invalid_response'])
def test_model_failure_returns_a_sanitized_error_without_fallback(endpoint, monkeypatch, failure):
    app, _, _, assistant, module, suffix = endpoint
    assistant.settings = Settings(database_url=URL, assistant_mode='openai', openai_api_key='private-key')
    request = httpx.Request('POST', 'https://provider.invalid')
    if failure == 'connection':
        error = APIConnectionError(request=request, message='private connection details')
    elif failure == 'timeout':
        error = APITimeoutError(request=request)
    elif failure == 'authentication':
        error = AuthenticationError('private authentication details', response=httpx.Response(401, request=request), body=None)
    else:
        error = ValueError('private response details')
    provider_client = Mock()
    provider_client.responses.parse.side_effect = error
    provider = Mock()
    provider.return_value.__enter__ = Mock(return_value=provider_client)
    provider.return_value.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(module + '.OpenAI', provider)
    with TestClient(app) as client:
        response = ask(client, suffix)
    assert response.status_code == 503
    assert response.headers['cache-control'] == 'no-store'
    body = response.json()
    assert set(body) == {'detail'}
    assert body['detail']['code'] == 'assistant_unavailable'
    expected_message = 'could not connect to the language model' if failure in {'connection', 'timeout'} else 'could not return a valid response'
    assert expected_message in body['detail']['message']
    assert 'private' not in response.text
    assert 'simulat' not in response.text.lower()
    provider_client.responses.parse.assert_called_once()


def test_authorization_precedes_model_availability(endpoint):
    app, repository, workspace_repository, _, _, suffix = endpoint
    with TestClient(app) as client:
        for actor in (69,):
            assert ask(client, suffix, actor).status_code == 403
        repository.overview.return_value = None
        workspace_repository.bundle.side_effect = DemoError(404, 'employee_unavailable', 'Employee unavailable.')
        assert ask(client, suffix).status_code == 404
