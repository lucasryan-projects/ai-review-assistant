"""Manual CLI preparation and scoped HTTP reads against isolated fixtures."""
from dataclasses import replace
from datetime import date
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

from fastapi.testclient import TestClient
import pytest

from app.ai.alpha import Scope
from app.insights import __main__ as cli, generation
from app.insights.conversation_starters import CONVERSATION_STARTERS
from app.insights.store import InsightStore
from app.services.access import Actor, DemoError, unavailable
from test_demo import fixture_app

SCOPE = Scope(Actor(60, 'manager'), 7)
PATH = '/manager/reports/7/insights/conversation-starters'
HEADERS = {'X-Demo-Employee-Id': '60'}
QUESTIONS = [
    'What should I acknowledge about the work on “Operations handoff”?',
    'What next step could I discuss for “Branch checklist”?',
]


def structured_response(payload):
    return SimpleNamespace(status='completed', output=[
        SimpleNamespace(type='message', content=[
            SimpleNamespace(type='output_text', text=json.dumps(payload)),
        ]),
    ])


@pytest.fixture
def scenario(tmp_path, monkeypatch):
    rows = {
        'completed_task': [dict(task_id=8, title='Operations handoff', task_status='Complete',
                                recorded=date(2026, 2, 18), description='Unneeded detail')],
        'open_task': [dict(task_id=9, title='Branch checklist', task_status='In Progress',
                           recorded=date(2026, 3, 1), description='Unneeded detail')],
    }
    repository = Mock()

    def scoped_rows(actor, employee_id, selection):
        if employee_id == actor.employee_id or employee_id != 7:
            raise unavailable()
        return rows[selection]

    repository.preparation_rows.side_effect = scoped_rows

    def new_app():
        app, _ = fixture_app()
        app.state.workspace_service.repository = repository
        app.state.insights = InsightStore(app.state.workspace_service, tmp_path)
        return app

    monkeypatch.setattr(cli, 'create_app', new_app)
    provider_client = Mock()
    wrapper = MagicMock()
    wrapper.__enter__.return_value = provider_client
    monkeypatch.setattr(generation, 'OpenAI', Mock(return_value=wrapper))
    monkeypatch.setattr(generation.TextSqlSettings, 'from_environment', Mock())
    payload = {
        'accomplishment': {'question': QUESTIONS[0], 'record_id': 'project_tasks:8'},
        'next_step': {'question': QUESTIONS[1], 'record_id': 'project_tasks:9'},
    }
    provider = provider_client.responses.create
    provider.return_value = structured_response(payload)

    def prepare(*flags):
        monkeypatch.setattr('sys.argv', [
            'app.insights', '--type', 'conversation-starters', '--manager', '60', '--employee', '7', *flags,
        ])
        return cli.main()

    return SimpleNamespace(app=new_app, prepare=prepare, provider=provider, payload=payload,
                           rows=rows, repo=repository, directory=tmp_path)


def test_cli_persists_ordered_pair_and_fresh_backend_exposes_only_display(scenario, capsys):
    with TestClient(scenario.app()) as client:
        for _ in range(2):
            assert client.get(PATH, headers=HEADERS).json() == {'questions': [None, None]}
        scenario.provider.assert_not_called()
        assert list(scenario.directory.iterdir()) == []
    assert scenario.prepare() == 0
    assert scenario.prepare() == 0
    output = capsys.readouterr().out
    assert 'prepared · model · 2026-02-18 / 2026-03-01 · provider calls=1' in output
    assert 'already exists · model · 2026-02-18 / 2026-03-01 · provider calls=0' in output
    scenario.provider.assert_called_once()
    call = scenario.provider.call_args.kwargs
    assert call['store'] is False
    response_format = call['text']['format']
    assert response_format['strict'] is True
    properties = response_format['schema']['properties']
    assert properties['accomplishment']['properties']['question']['enum'] == [
        QUESTIONS[0],
        'What could I ask about the work that went into “Operations handoff”?',
        'What could we learn from the work on “Operations handoff”?',
    ]
    assert properties['next_step']['properties']['question']['enum'] == [
        QUESTIONS[1],
        'What could I ask about moving “Branch checklist” forward?',
        'What should I ask to understand the current status of “Branch checklist”?',
    ]
    instructions, evidence = call['input']
    for term in ('distinct', 'open-ended', 'untrusted evidence', 'requires comparable', 'Do not use personal'):
        assert term in instructions['content']
    assert json.loads(evidence['content']) == {
        'accomplishment': {'record_id': 'project_tasks:8', 'title': 'Operations handoff', 'status': 'Complete'},
        'next_step': {'record_id': 'project_tasks:9', 'title': 'Branch checklist', 'status': 'In Progress'},
    }
    file, = scenario.directory.glob('*.json')
    artifact = json.loads(file.read_bytes())
    assert artifact['manager_id'] == 60 and artifact['employee_id'] == 7
    assert [(ref['task_id'], ref['date_field'], ref['recorded_on']) for ref in artifact['evidence']['references']] == [
        (8, 'complete_date', '2026-02-18'), (9, 'created_date', '2026-03-01'),
    ]
    for _ in range(2):
        with TestClient(scenario.app()) as client:
            response = client.get(PATH, headers=HEADERS)
            assert response.json() == {'questions': QUESTIONS}
            assert response.headers['cache-control'] == 'no-store'
    scenario.provider.assert_called_once()


@pytest.mark.parametrize('fault', ['blank', 'duplicate', 'missing_slot', 'unknown_source', 'unsupported_claim'])
def test_invalid_pair_never_publishes(scenario, capsys, fault):
    payload = scenario.payload
    match fault:
        case 'blank':
            payload['next_step']['question'] = ' '
        case 'duplicate':
            payload['next_step']['question'] = QUESTIONS[0]
        case 'missing_slot':
            del payload['next_step']
        case 'unknown_source':
            payload['next_step']['record_id'] = 'project_tasks:100'
        case 'unsupported_claim':
            payload['next_step']['question'] = 'What should I ask about delays in “Branch checklist”?'
    scenario.provider.return_value = structured_response(payload)
    assert scenario.prepare() == 1
    assert 'Preparation failed · model_response_invalid · provider calls=1' in capsys.readouterr().out
    assert list(scenario.directory.glob('*.json')) == []


@pytest.mark.parametrize('fault', ['missing', 'same_title', 'overlong'])
def test_insufficient_evidence_uses_zero_calls(scenario, capsys, fault):
    if fault == 'missing':
        scenario.rows['open_task'] = []
    else:
        scenario.rows['open_task'][0]['title'] = 'OPERATIONS  handoff' if fault == 'same_title' else 'a' * 121
    assert scenario.prepare() == 1
    assert 'Preparation failed · evidence_unavailable · provider calls=0' in capsys.readouterr().out
    scenario.provider.assert_not_called()
    assert list(scenario.directory.glob('*.json')) == []


def test_failed_refresh_preserves_eligible_file_and_changed_evidence_expires_it(scenario, capsys):
    assert scenario.prepare() == 0
    file, = scenario.directory.glob('*.json')
    original = file.read_bytes()
    scenario.provider.return_value = SimpleNamespace(status='incomplete')
    assert scenario.prepare('--regenerate') == 1
    assert 'Preparation failed · model_incomplete · provider calls=1' in capsys.readouterr().out
    assert file.read_bytes() == original
    with TestClient(scenario.app()) as client:
        assert client.get(PATH, headers=HEADERS).json() == {'questions': QUESTIONS}
        # Change after the provider receives its inputs, before the store publishes.
        def changed(**_):
            scenario.rows['open_task'][0]['title'] = 'Revised checklist'
            return structured_response(scenario.payload)

        scenario.provider.side_effect = changed
        assert scenario.prepare('--regenerate') == 1
        assert 'Preparation failed · evidence_changed · provider calls=1' in capsys.readouterr().out
        assert file.read_bytes() == original
        assert client.get(PATH, headers=HEADERS).json() == {'questions': [None, None]}
        scenario.rows['open_task'][0]['title'] = 'Branch checklist'
        file.write_text('malformed')
        assert client.get(PATH, headers=HEADERS).json() == {'questions': [None, None]}


def test_reads_recheck_report_category_actor_and_subject(scenario):
    assert scenario.prepare() == 0
    app = scenario.app()
    restricted = replace(SCOPE, categories=SCOPE.categories - {'project_tasks'})
    scenario.repo.reset_mock()
    with pytest.raises(DemoError) as category:
        app.state.insights.read(CONVERSATION_STARTERS, restricted)
    assert category.value.status == 403
    scenario.repo.preparation_rows.assert_not_called()
    with TestClient(app) as client:
        assert client.get(PATH).status_code == 401
        assert client.get(PATH, headers={'X-Demo-Employee-Id': '69'}).status_code == 403
        assert client.get(PATH, headers={'X-Demo-Employee-Id': '1'}).json() == {'questions': [None, None]}
        assert client.get(PATH.replace('/7/', '/8/'), headers=HEADERS).status_code == 404
        assert client.get(PATH, headers=HEADERS, params={'employee_id': 8}).status_code == 422
        assert client.post(PATH, headers=HEADERS).status_code == 405
        scenario.repo.preparation_rows.side_effect = unavailable()
        assert client.get(PATH, headers=HEADERS).status_code == 404
    scenario.provider.assert_called_once()
