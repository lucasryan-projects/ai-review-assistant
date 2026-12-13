import json
import logging
from datetime import date, datetime, timedelta, timezone
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app import brief_routes
from app.ai.diagnostics import Diagnostics
from app.ai.assistant import Assistant
from app.config import Settings
from app.services.access import Actor
from app.services.brief_export import BriefExportError
from app.services.review_brief import BriefStore
from test_demo import fixture_app
from test_review_brief import HEADERS, Reads, open_brief


def events(caplog):
    return [json.loads(record.message.removeprefix('assistant_event '))
            for record in caplog.records if record.message.startswith('assistant_event ')]


def test_bounded_sources_and_request_isolation(caplog):
    caplog.set_level(logging.INFO, logger='uvicorn.error')
    first, second = Diagnostics(True), Diagnostics(True)
    first.emit('get_work_progress', 'success', first.started,
               ['project_tasks:1', 'private text'] + ['employee_training:2'] * 20)
    second.emit('get_work_progress', 'failure', second.started, ['project_tasks:1'])
    a, b = events(caplog)
    assert a['request_id'] != b['request_id']
    assert len(a['source_ids']) == 15 and 'private text' not in str(a)
    assert 'source_ids' not in b and a['duration_ms'] >= 0


def test_empty_evidence_is_explicit(caplog):
    caplog.set_level(logging.INFO, logger='uvicorn.error')
    diagnostic = Diagnostics(True)
    diagnostic.emit('get_work_progress', 'success', diagnostic.started, [])
    assert events(caplog)[0]['source_ids'] == []


def test_disabled_and_failing_sink_are_nonblocking(caplog, monkeypatch):
    caplog.set_level(logging.INFO, logger='uvicorn.error')
    disabled = Diagnostics(False)
    disabled.emit('request', 'success', disabled.started)
    assert not events(caplog)
    monkeypatch.setattr(logging.getLogger('uvicorn.error'), 'info', Mock(side_effect=RuntimeError('sink')))
    enabled = Diagnostics(True)
    enabled.emit('request', 'success', enabled.started)


def test_failed_retrieval_has_no_sources(caplog):
    caplog.set_level(logging.INFO, logger='uvicorn.error')
    service = Mock()
    service.overview.side_effect = RuntimeError('sensitive error')
    assistant = Assistant(service, Settings(database_url='postgresql://x:x@localhost/x', demo_diagnostics=True))
    with pytest.raises(RuntimeError):
        assistant.answer(Actor(60, 'manager'), 70, 'private question')
    observed = events(caplog)
    assert [(e['operation'], e['outcome']) for e in observed] == [
        ('request', 'started'), ('get_work_progress', 'failure'), ('request', 'failure')]
    assert 'sensitive' not in str(observed) and 'source_ids' not in str(observed)


@pytest.mark.parametrize('enabled,path,reason', [
    (True, '/missing-route', 'api_route_not_found'),
    (False, '/manager/reports/7/conversation', 'demo_feature_disabled'),
])
def test_http_404_reason_without_path_or_body(caplog, enabled, path, reason):
    from fastapi.testclient import TestClient
    from app.main import create_app
    caplog.set_level(logging.INFO, logger='uvicorn.error')
    app = create_app(Settings(database_url='postgresql://x:x@localhost/x',
                              demo_diagnostics=True, demo_identity_enabled=enabled))
    with TestClient(app) as client:
        reply = client.get(path)
    assert reply.status_code == 404
    event = events(caplog)[-1]
    assert event['reason'] == reason and event['request_id'] == reply.headers['x-request-id']
    assert path not in str(event)


@pytest.mark.parametrize('enabled', [True, False])
def test_brief_lifecycle_payloads(caplog, monkeypatch, enabled):
    caplog.set_level(logging.INFO, logger='uvicorn.error')
    app, _ = fixture_app(diagnostics=enabled)
    reads = Reads()
    reads.name = 'PRIVATE_EMPLOYEE_NAME'
    app.state.briefs = BriefStore(reads, today=lambda: date(2026, 12, 6))
    headers = dict(HEADERS, authorization='Bearer PRIVATE_CREDENTIAL', **{'x-request-id': 'PRIVATE_CLIENT_ID'})
    with TestClient(app, headers=headers) as client:
        path, _, _ = open_brief(client)
        assert client.patch(path + '/overview', json={'display_text': 'PRIVATE_OVERVIEW'}).is_success

        def check(response, action, status, *, reason=None, file_format=None):
            assert response.status_code == status
            if status >= 400:
                assert 'content-disposition' not in response.headers
                assert response.headers['content-type'] == 'application/json'
            observed = [event for event in events(caplog) if event['operation'].startswith('review_brief_')]
            caplog.clear()
            if not enabled:
                assert not observed
                return
            event, = observed
            timestamp = datetime.fromisoformat(event.pop('timestamp'))
            assert timestamp.utcoffset() == timedelta(0)
            assert abs(datetime.now(timezone.utc) - timestamp) < timedelta(minutes=1)
            correlation = response.headers['x-request-id']
            assert len(correlation) == 32 and correlation != headers['x-request-id']
            expected = dict(operation=f'review_brief_{action}', request_id=correlation,
                            outcome='failure' if reason else 'success')
            if reason:
                expected['reason'] = reason
            if file_format:
                expected['format'] = file_format
            assert event == expected

        check(client.post(path + '/approval', json={'forged': 'PRIVATE_TEXT'}), 'approval', 422,
              reason='invalid_request')
        check(client.get(path + '/download/PRIVATE_FORMAT'), 'download', 422, reason='invalid_request')
        check(client.post(path + '/approval'), 'approval', 200)
        check(client.post(path + '/approval'), 'approval', 409, reason='state_conflict')
        for file_format in ('pdf', 'docx'):
            check(client.get(path + f'/download/{file_format}'), 'download', 200, file_format=file_format)
        check(client.get(path + '/download/pdf', headers={'x-review-workspace': 'PRIVATE_OTHER_WORKSPACE'}),
              'download', 404, reason='access_unavailable', file_format='pdf')
        check(client.get(path + 'x/download/pdf'), 'download', 404, reason='access_unavailable', file_format='pdf')
        with monkeypatch.context() as patch:
            patch.setattr(brief_routes, 'render_brief', Mock(side_effect=BriefExportError('PRIVATE_RENDER_FAILURE')))
            failure = client.get(path + '/download/docx')
            assert 'PRIVATE_RENDER_FAILURE' not in failure.text
            check(failure, 'download', 503, reason='render_unavailable', file_format='docx')
        check(client.post(path + '/reopen?PRIVATE_QUERY=1'), 'reopen', 422, reason='invalid_request')
        check(client.post(path + '/reopen'), 'reopen', 200)
        check(client.get(path + '/download/pdf'), 'download', 409, reason='state_conflict', file_format='pdf')


def test_failing_lifecycle_logger_preserves_approval_and_attachment(monkeypatch):
    app, _ = fixture_app(diagnostics=True)
    app.state.briefs = BriefStore(Reads())
    logger = logging.getLogger('uvicorn.error')
    info = logger.info

    def broken_sink(message, *args):
        if message == 'assistant_event %s' and json.loads(args[0])['operation'].startswith('review_brief_'):
            raise RuntimeError('sink unavailable')
        return info(message, *args)

    with TestClient(app, headers=HEADERS) as client:
        path, _, _ = open_brief(client)
        monkeypatch.setattr(logger, 'info', broken_sink)
        approval = client.post(path + '/approval')
        assert approval.status_code == 200 and approval.json()['state'] == 'approved'
        assert client.get(path).json() == approval.json()
        assert client.get(path + '/download/pdf').content.startswith(b'%PDF-')
        assert client.post(path + '/reopen').json()['state'] == 'draft'
