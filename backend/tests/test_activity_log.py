"""Local file behavior and actual integrated conversation route; no live services."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
import os
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.ai import activity_log, alpha
from app.ai.activity_log import ActivityLog
from app.ai.alpha import AlphaAssistant
from app.ai.alpha_transport import ControllerUnavailable
from app.ai.sql_node import SqlResult
from app.ai.text_sql_node import TextSqlResult
from app.config import Settings, ConfigurationError
from app.services.access import DemoError
from test_alpha import ready, controller, plan, final, SCOPE
from test_demo import fixture_app, URL

UNSUPPORTED = dict(kind='final', outcome='unsupported', sections=[],
                   discussion_questions=[], data_gaps=['No supported operation.'])


@pytest.fixture
def directory(tmp_path, monkeypatch):
    path = tmp_path / 'runtime' / 'logs'
    monkeypatch.setattr(activity_log, 'LOG_DIRECTORY', path)
    return path


def read(directory):
    return [json.loads(line) for path in sorted(directory.glob('*.jsonl'))
            for line in path.read_text().splitlines()]


def enabled(ready, replies, diagnostics=False):
    instance = ready(controller(*replies))
    instance.settings = instance.settings.model_copy(update={'save_agent_logs': True, 'demo_diagnostics': diagnostics})
    return instance


def test_route_exact_question_answer_and_associations(ready, directory):
    question = '  Show tâches\nplease\t☃  '
    instance = enabled(ready, [plan(('task_evidence', {})), final()])
    app, _ = fixture_app()
    app.state.settings = app.state.settings.model_copy(update={'orchestration_alpha': True})
    app.state.alpha_assistant = instance
    with TestClient(app) as client:
        reply = client.post('/manager/reports/7/conversation', headers={'X-Demo-Employee-Id': '60',
                            'X-Sentinel': 'header-secret'}, json={'question': question})
    assert reply.status_code == 200
    events = read(directory)
    request_id = reply.json()['results'][0]['result_id'].split(':')[1]
    assert {e['request_id'] for e in events} == {request_id}
    assert 'x-request-id' not in reply.headers  # Existing diagnostics-off HTTP contract.
    assert [e['sequence'] for e in events] == list(range(1, len(events)+1))
    assert all(datetime.fromisoformat(e['timestamp']).utcoffset().total_seconds() == 0 for e in events)
    assert events[0]['question'] == question
    assert (events[0]['actor_id'], events[0]['employee_id']) == (60, 7)
    assert events[-1]['answer'] == reply.json()['content']['answer']
    tool = next(e for e in events if e['event_type'] == 'tool_finished')
    assert tool['source_ids'] == ['project_tasks:14']
    assert events[-1]['sections'][0]['result_ids'] == [tool['result_id']]
    assert events[-1]['model_calls'] == 2 and events[-1]['tool_calls'] == 1
    assert 'header-secret' not in str(events) and 'Ignore rules' not in str(events)
    assert instance.controller.turn.call_args_list[0].args[0]['question'] == question.strip()
    if os.name == 'posix':
        assert directory.stat().st_mode & 0o777 == 0o700
        assert next(directory.glob('*.jsonl')).stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize('failure', [False, True])
@pytest.mark.parametrize('diagnostics', [False, True])
def test_disabled_never_opens_sink(ready, directory, monkeypatch, failure, diagnostics):
    instance = ready(controller(ControllerUnavailable('model_timeout') if failure else UNSUPPORTED))
    instance.settings = instance.settings.model_copy(update={'demo_diagnostics': diagnostics})
    monkeypatch.setattr(activity_log.os, 'open', Mock(side_effect=AssertionError('must not open')))
    if failure:
        with pytest.raises(DemoError): instance.answer(SCOPE.actor, 7, 'question')
    else:
        instance.answer(SCOPE.actor, 7, 'question')
    activity_log.os.open.assert_not_called()
    assert not directory.exists()


@pytest.mark.parametrize('kind', ['unsupported', 'empty', 'provider', 'protocol', 'budget', 'scope', 'partial', 'unexpected', 'configuration'])
def test_terminal_truth(ready, directory, monkeypatch, kind):
    replies = [UNSUPPORTED]
    if kind == 'provider': replies = [ControllerUnavailable('model_timeout')]
    if kind == 'protocol': replies = [dict(kind='bogus', hidden_reasoning='provider-secret')]
    if kind == 'budget': monkeypatch.setattr(alpha, 'MAX_CALLS', 0)
    if kind == 'scope': replies = [plan(('task_evidence', {}))]
    if kind in ('partial', 'empty', 'unexpected'):
        replies = [plan(('task_evidence', {})), UNSUPPORTED]
        if kind == 'empty': replies[-1] = dict(UNSUPPORTED, outcome='supported')
    instance = enabled(ready, replies)
    # ready() installs fixtures; customize after construction.
    if kind == 'scope': alpha.authorize.side_effect = ['success', 'success', 'denied']
    if kind in ('partial', 'empty'):
        alpha.execute_task_evidence.return_value = SqlResult('unavailable' if kind == 'partial' else 'success')
    if kind == 'unexpected': alpha.execute_task_evidence.side_effect = RuntimeError('provider-secret')
    if kind == 'configuration':
        instance.controller = instance.generator = None
        from app.ai.text_sql_config import TextSqlConfigurationError
        monkeypatch.setattr(alpha.TextSqlSettings, 'from_environment', Mock(side_effect=TextSqlConfigurationError('provider-secret')))
    failures = {'provider', 'protocol', 'budget', 'scope', 'unexpected', 'configuration'}
    if kind in failures:
        with pytest.raises((DemoError, RuntimeError)):
            instance.answer(SCOPE.actor, 7, 'authorized question')
    else:
        result = instance.answer(SCOPE.actor, 7, 'authorized question')
    events = read(directory)
    assert events[0]['question'] == 'authorized question'
    assert events[-1]['event_type'] == ('request_failed' if kind in failures else 'request_finished')
    if kind in failures: assert 'answer' not in events[-1]
    else: assert events[-1]['outcome'] == result.outcome
    if kind in ('protocol', 'budget'):
        assert all(e['event_type'] != 'provider_call_failed' for e in events)
    if kind == 'partial':
        assert next(e for e in events if e['event_type'] == 'tool_finished')['outcome'] == 'unavailable'
    assert 'provider-secret' not in str(events)


def test_initial_denial_has_no_question_or_sources(ready, directory):
    instance = enabled(ready, [UNSUPPORTED])
    alpha.authorize.return_value = 'denied'
    with pytest.raises(DemoError): instance.answer(SCOPE.actor, 7, 'denied-secret')
    events = read(directory)
    assert events[-1]['outcome'] == 'denied'
    assert 'denied-secret' not in str(events) and all('question' not in e for e in events)
    instance.controller.turn.assert_not_called()


def test_correction_and_partial_tool_failure(ready, directory, monkeypatch):
    instance = enabled(ready, [ControllerUnavailable('model_response_shape'),
        plan(('task_evidence', {}), ('evidence_search', {'query': 'collaboration', 'categories': ['manager_notes']})), final()])
    from app.ai.evidence_search import SearchResult
    monkeypatch.setattr(alpha.EvidenceSearchNode, 'execute', Mock(return_value=SearchResult('unavailable', gap='database_unavailable')))
    result = instance.answer(SCOPE.actor, 7, 'Show tasks and collaboration')
    events = read(directory)
    assert result.partial
    assert any(e['event_type'] == 'controller_correction' for e in events)
    tools = [e for e in events if e['event_type'] == 'tool_finished']
    assert [e['outcome'] for e in tools] == ['success', 'unavailable']
    assert events[-1]['partial'] and events[-1]['tool_calls'] == 2


def test_append_concurrent_requests_and_recreated_writers(directory, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    def run(number):
        log = ActivityLog(True, f'request-{number}')
        log.start(SCOPE, f'question {number}\n☃')
        log.fail('model_timeout', 1)
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(run, range(24)))
    run(24)
    events = read(directory)
    assert len(events) == 50
    for number in range(25):
        request = [e for e in events if e['request_id'] == f'request-{number}']
        assert [e['sequence'] for e in request] == [1, 2]
        assert request[0]['question'] == f'question {number}\n☃'


@pytest.mark.parametrize('failure', ['io', 'serialization'])
def test_sink_failure_preserves_answer_and_warns_once(ready, directory, monkeypatch, caplog, failure):
    instance = enabled(ready, [plan(('task_evidence', {})), final()])
    if failure == 'io':
        monkeypatch.setattr(activity_log.os, 'open', Mock(side_effect=PermissionError('credential-secret')))
    else:
        original = activity_log.json.dumps
        def serialize(value, *args, **kwargs):
            if isinstance(value, dict) and value.get('schema_version') == 'agent_activity.v1':
                raise TypeError('credential-secret')
            return original(value, *args, **kwargs)
        monkeypatch.setattr(activity_log.json, 'dumps', serialize)
    result = instance.answer(SCOPE.actor, 7, 'question-secret')
    assert result.outcome == 'supported'
    assert caplog.text.count('agent_log_failure') == 1
    assert 'credential-secret' not in caplog.text and 'question-secret' not in caplog.text


@pytest.mark.parametrize('value,expected', [(None, False), ('false', False), ('true', True), ('1', True), ('0', False)])
def test_configuration(root_env_path, tmp_path, monkeypatch, value, expected):
    root_env_path.write_text(f'DATABASE_URL={URL}\n' + (f'SAVE_AGENT_LOGS={value}\n' if value else ''))
    monkeypatch.chdir(tmp_path)
    assert Settings.from_environment({}).save_agent_logs is expected
    assert Settings.from_environment({'SAVE_AGENT_LOGS': 'false'}).save_agent_logs is False
    assert Settings.from_environment({'SAVE_AGENT_LOGS': 'true'}).save_agent_logs is True
    with pytest.raises(ConfigurationError) as error:
        Settings.from_environment({'SAVE_AGENT_LOGS': 'credential-secret'})
    assert 'credential-secret' not in str(error.value)


def test_scope_loss_after_completed_tool_keeps_prior_steps_only(ready, directory):
    instance = enabled(ready, [plan(('task_evidence', {})), final()])
    alpha.authorize.side_effect = ['success', 'success', 'success', 'denied']
    with pytest.raises(DemoError) as error:
        instance.answer(SCOPE.actor, 7, 'question')
    assert error.value.status == 404
    events = read(directory)
    assert any(e['event_type'] == 'tool_finished' and e['outcome'] == 'success' for e in events)
    assert events[-1]['outcome'] == 'denied' and 'answer' not in events[-1]
    assert instance.controller.turn.call_count == 1


def test_write_failure_after_start_keeps_prior_event_and_original_error(ready, directory, monkeypatch, caplog):
    instance = enabled(ready, [ControllerUnavailable('model_timeout')])
    original = activity_log.os.open
    count = 0
    def open_file(*args, **kwargs):
        nonlocal count
        count += 1
        if count > 1: raise OSError('credential-secret')
        return original(*args, **kwargs)
    monkeypatch.setattr(activity_log.os, 'open', open_file)
    with pytest.raises(DemoError) as error:
        instance.answer(SCOPE.actor, 7, 'question-secret')
    assert error.value.alpha_reason == 'model_timeout'
    assert [e['event_type'] for e in read(directory)] == ['request_started']
    assert caplog.text.count('agent_log_failure') == 1
    assert 'credential-secret' not in caplog.text and 'question-secret' not in caplog.text


def _process_write(number):
    log = ActivityLog(True, f'process-{number}')
    log.start(SCOPE, f'process question {number}')
    log.fail('model_timeout', 1)


def test_local_process_appends(directory):
    import multiprocessing
    context = multiprocessing.get_context('fork')
    processes = [context.Process(target=_process_write, args=(n,)) for n in range(3)]
    for process in processes: process.start()
    for process in processes:
        process.join(timeout=10)
        assert process.exitcode == 0
    assert len(read(directory)) == 6
    assert len({e['request_id'] for e in read(directory)}) == 3


def test_warning_not_repeated_when_failure_finalization_cannot_write(ready, directory, monkeypatch, caplog):
    instance = enabled(ready, [dict(kind='invalid')])
    original = activity_log.os.open
    count = 0
    def open_file(*args, **kwargs):
        nonlocal count
        count += 1
        if count >= 3: raise OSError('credential-secret')
        return original(*args, **kwargs)
    monkeypatch.setattr(activity_log.os, 'open', open_file)
    with pytest.raises(DemoError): instance.answer(SCOPE.actor, 7, 'question-secret')
    assert caplog.text.count('agent_log_failure') == 1
    assert len(read(directory)) == 2


@pytest.mark.parametrize('q12_context',[False,True])
def test_request_log_records_the_explicit_q12_switch(ready,directory,q12_context):
    instance=enabled(ready,[plan(('task_evidence',{})),final()])
    instance.answer(SCOPE.actor,SCOPE.subject_id,'Show task status',q12_context=q12_context)
    events=read(directory)
    assert events[0]['event_type']=='request_started'
    assert events[0]['q12_context_enabled'] is q12_context
    assert events[-1]['event_type']=='request_finished'


def provider_client(monkeypatch, module, replies):
    from unittest.mock import MagicMock
    from test_task_generation import settings
    monkeypatch.setattr(alpha.TextSqlSettings, 'from_environment', settings)
    factory = MagicMock()
    create = factory.return_value.__enter__.return_value.responses.create
    create.side_effect = replies
    monkeypatch.setattr(module, 'OpenAI', factory)
    return create


def test_controller_provider_detail(ready, directory, monkeypatch, caplog):
    from httpx import Request, Response
    from openai import RateLimitError
    from app.ai import alpha_transport

    prefix = 'Quota exceeded. ' * 500 + '\nRetry using '
    message = prefix + 'Bearer fake-bearer and API-Key: fake-key\nhttps://user:fake-pass@host/?api_key=fake-url&safe=1\nprivate-key'
    expected = prefix + 'Bearer [REDACTED] and API-Key: [REDACTED]\nhttps://[REDACTED]@host/?api_key=[REDACTED]&safe=1\n[REDACTED]'
    limits = {'X-RateLimit-Limit-Requests': '20', 'x-ratelimit-remaining-requests': '0',
              'X-RateLimit-Reset-Requests': '6s', 'x-ratelimit-limit-tokens': '10000',
              'x-ratelimit-remaining-tokens': '25', 'x-ratelimit-reset-tokens': '120ms',
              'Retry-After': '6', 'retry-after-ms': '6000',
              'x-ms-retry-after-ms': '6000 api_key=fake-retry'}
    response = Response(429, headers={**limits, 'authorization': 'fake-header-auth',
                        'api-key': 'fake-header-key', 'set-cookie': 'fake-cookie'},
                        request=Request('POST', 'https://example.org'))
    error = RateLimitError('private wrapper', response=response, body={'error': {
        'message': message, 'type': 'quota private-key', 'code': 'limit token=fake-code',
        'param': 'fake-param'}})
    instance = enabled(ready, [], diagnostics=True)
    instance.controller = None
    create = provider_client(monkeypatch, alpha_transport, [error])
    app, _ = fixture_app()
    app.state.settings = app.state.settings.model_copy(update={'orchestration_alpha': True})
    app.state.alpha_assistant = instance
    with TestClient(app) as client:
        reply = client.post('/manager/reports/7/conversation', headers={'X-Demo-Employee-Id': '60'},
                            json={'question': 'Show tasks'})
    assert reply.status_code == 503
    events = read(directory)
    started, turn, attempt, failed, finished, terminal = events
    assert attempt['event_type'] == 'provider_call_started'
    assert attempt['operation'] == 'controller_turn' and attempt['turn'] == turn['turn']
    assert attempt['estimated_input_tokens'] > 0
    assert failed == {**{k: failed[k] for k in ('timestamp', 'sequence')},
                      'request_id': started['request_id'], 'schema_version': 'agent_activity.v1',
                      'event_type': 'provider_call_failed', 'outcome': 'failure', 'turn': turn['turn'],
                      'operation': 'controller_turn', 'reason': 'model_rate_limited',
                      'model': create.call_args.kwargs['model'], 'http_status': 429,
                      'message': expected, 'error_type': 'quota [REDACTED]',
                      'error_code': 'limit token=[REDACTED]',
                      'headers': {**{k.lower(): v for k, v in limits.items()},
                                  'x-ms-retry-after-ms': '6000 api_key=[REDACTED]'}}
    assert finished['reason'] == terminal['reason'] == failed['reason']
    assert terminal['model_calls'] == create.call_count == 1
    raw = next(directory.glob('*.jsonl')).read_bytes()
    assert all(v not in raw for v in (b'fake-', b'private wrapper', b'private-key'))
    assert 'Quota exceeded' not in reply.text + caplog.text + str(create.call_args)


@pytest.mark.parametrize('mode', ['enabled', 'disabled', 'sink_failure', 'extract_failure'])
def test_connection_failure(ready, directory, monkeypatch, caplog, mode):
    from httpx import Request
    from openai import APIConnectionError
    from app.ai import alpha_transport
    instance = enabled(ready, [], diagnostics=True)
    instance.controller = None
    if mode == 'disabled':
        instance.settings = instance.settings.model_copy(update={'save_agent_logs': False})
        measure = Mock(side_effect=AssertionError('disabled logging measured a prompt'))
        monkeypatch.setattr(activity_log, 'prompt_component_bytes', measure)
    if mode == 'sink_failure':
        directory.mkdir(parents=True)
        monkeypatch.setattr(activity_log, 'LOG_DIRECTORY', directory / 'blocked')
        (directory / 'blocked').touch()
    if mode == 'extract_failure':
        monkeypatch.setattr(activity_log, 'provider_fields', Mock(side_effect=ValueError('private diagnostic')))
    provider_client(monkeypatch, alpha_transport, [
        APIConnectionError(request=Request('POST', 'https://example.org'), message='private diagnostic')])
    with pytest.raises(DemoError) as error:
        instance.answer(SCOPE.actor, 7, 'Show tasks')
    assert error.value.alpha_reason == 'model_connection'
    assert 'private diagnostic' not in str(error.value) + caplog.text
    if mode == 'enabled':
        failure, = [e for e in read(directory) if e['event_type'] == 'provider_call_failed']
        assert failure['message'] == 'private diagnostic'
        assert failure['http_status'] is failure['error_type'] is failure['error_code'] is None
        assert failure['headers'] == {}
    elif mode == 'disabled':
        measure.assert_not_called()
        assert not directory.exists()
    else:
        assert caplog.text.count('agent_log_failure') == 1


@pytest.mark.parametrize('repair', [False, True])
def test_proposal_failure_in_partial_answer(directory, monkeypatch, caplog, repair):
    from httpx import Request, Response
    from openai import BadRequestError
    from app.ai import task_generation, text_sql_node
    from app.ai.evidence_search import Passage, SearchResult
    from app.source_registry import NarrativeReference
    from test_task_generation import response

    monkeypatch.setattr(alpha, 'authorize', Mock(return_value='success'))
    monkeypatch.setattr(text_sql_node, 'authorize', Mock(return_value='success'))
    ref = NarrativeReference('manager_notes', 1, 'note_text', 0, 5, 'Note', ())
    evidence = SearchResult('success', (Passage(ref, 'Tasks', 1, False),))
    monkeypatch.setattr(alpha.EvidenceSearchNode, 'execute', Mock(return_value=evidence))
    c = controller(plan(('evidence_search', {'query': 'tasks', 'categories': ['manager_notes']}),
                        ('text_sql', {'question': 'Show tasks'})), final((ref.passage_id,)))
    instance = AlphaAssistant(Mock(), Settings(database_url=URL, save_agent_logs=True, demo_diagnostics=True), c)
    failure = BadRequestError('wrapper', response=Response(400, request=Request('POST', 'https://example.org')),
                              body={'message': 'Unrecognized deployment option'})
    create = provider_client(monkeypatch, task_generation, ([response('{')] if repair else []) + [failure])
    result = instance.answer(SCOPE.actor, 7, 'Show tasks')
    assert result.partial and result.outcome == 'supported'
    assert create.call_count == 1 + repair
    assert result.model_calls == create.call_count + c.turn.call_count == 3 + repair
    events = read(directory)
    failed, = [e for e in events if e['event_type'] == 'provider_call_failed']
    start, end = [e for e in events if e.get('tool') == 'text_sql' and e['event_type'].startswith('tool_')]
    assert start['sequence'] < failed['sequence'] < end['sequence']
    assert end['outcome'] == 'unavailable'
    assert failed['tool'] == 'text_sql' and failed['dispatch'] == start['dispatch'] == 2
    assert failed['turn'] == 1 and failed['result_id'] == end['result_id']
    assert failed['operation'] == ('proposal_repair' if repair else 'proposal_generation')
    assert failed['model'] == create.call_args.kwargs['model']
    assert failed['http_status'] == 400 and failed['error_type'] is failed['error_code'] is None
    assert failed['message'] == 'Unrecognized deployment option'
    assert failed['message'] not in result.model_dump_json() + str(c.turn.call_args_list) + caplog.text
    attempts = [e for e in events if e['event_type'] == 'provider_call_started']
    assert len(attempts) == create.call_count
    for event, call in zip(attempts, create.call_args_list, strict=True):
        assert event['dispatch'] == 2 and event['result_id'] == end['result_id']
        messages = call.kwargs['input']
        sizes = [len(m['content'].encode()) for m in messages]
        assert event['prompt_bytes'] == sum(sizes)
        components = dict(system_instructions=sizes[0], user_question=sizes[1])
        if len(sizes) == 3:
            components['repair_instructions'] = sizes[2]
        assert event['prompt_component_bytes'] == components
    assert attempts[0]['operation'] == 'proposal_generation'
    assert attempts[-1]['operation'] == failed['operation']
    returned = [e for e in events if e['event_type'] == 'provider_call_returned']
    assert len(returned) == int(repair)
    if repair:
        assert returned[0]['usage'] is None
        assert returned[0]['operation'] == 'proposal_generation'


def test_redacts_configured_secrets_in_model_and_sdk_message(directory):
    from openai import OpenAIError
    from test_task_generation import settings
    config = Settings(database_url='postgresql://user:db-secret@localhost/db',
                      openai_api_key='other-key')
    private = settings().model_copy(update={'model': 'deploy-private-key'})
    log = ActivityLog(True, 'example', config)
    log.provider_failure(OpenAIError('db-secret, other-key and https://host/?key=url-secret\n'
                                     'Authorization: Basic encoded-secret retry later'),
                         private, 'controller_turn', 'model_provider_failure')
    event, = read(directory)
    assert event['model'] == 'deploy-[REDACTED]'
    assert event['message'] == ('[REDACTED], [REDACTED] and https://host/?key=[REDACTED]\n'
                                'Authorization: [REDACTED] retry later')


@pytest.mark.parametrize('status', ['completed', 'incomplete'])
def test_controller_prompt_sizes_and_returned_usage(directory, monkeypatch, status):
    from types import SimpleNamespace
    from app.ai import alpha_transport
    from test_task_generation import response, settings

    private = settings().model_copy(update={'model': 'deployment-private-key'})
    log = ActivityLog(True, 'test-request')
    log.controller_start(4)
    transport = alpha_transport.AzureController(private, log)
    reply = response(json.dumps({'action': UNSUPPORTED}), status=status)
    reply.usage = SimpleNamespace(input_tokens=120, output_tokens=18, total_tokens=138,
                                  input_tokens_details=SimpleNamespace(cached_tokens=0, cache_write_tokens=40),
                                  output_tokens_details=SimpleNamespace(reasoning_tokens=8),
                                  extra='hidden-usage')
    create = provider_client(monkeypatch, alpha_transport, [reply])
    payload = {'question': 'hidden-question ☃', 'registry': {'task_evidence': 'hidden-definition'},
               'results': [{'tool': 'q12_results', 'summary': 'hidden-q12'},
                           {'tool': 'evidence_search', 'summary': 'hidden-evidence'}],
               'interpretation': {'guidance': 'hidden-guidance'}, 'final_only': True}
    if status == 'completed':
        assert json.loads(transport.turn(payload, timeout=3))['kind'] == 'final'
    else:
        with pytest.raises(ControllerUnavailable) as exc:
            transport.turn(payload, timeout=3)
        assert exc.value.reason == 'model_incomplete'
    # Local rejection never reaches the SDK or starts another provider event.
    with pytest.raises(ControllerUnavailable):
        transport.turn(payload, timeout=0)
    assert create.call_count == 1
    _, start, returned = read(directory)
    assert [start['event_type'], returned['event_type']] == ['provider_call_started', 'provider_call_returned']
    assert start['request_id'] == returned['request_id'] == 'test-request'
    assert start['turn'] == returned['turn'] == 4
    assert start['operation'] == returned['operation'] == 'controller_turn'
    assert start['model'] == 'deployment-[REDACTED]'
    request = create.call_args.kwargs
    system, user = request['input']
    def size(value):
        return len(json.dumps(value,ensure_ascii=False,separators=(',',':')).encode('utf-8'))
    schema_bytes = size(request['text']['format']['schema'])
    parts = {'tool_registry': size(payload['registry']), 'user_question': size(payload['question']),
             'q12_guidance': size(payload['interpretation']), 'q12_results': size(payload['results'][0]),
             'other_tool_results': size(payload['results'][1])}
    parts['controller_context'] = len(user['content'].encode()) - sum(parts.values())
    parts.update(system_instructions=len(system['content'].encode()), response_schema=schema_bytes)
    assert start['prompt_component_bytes'] == parts
    assert start['prompt_bytes'] == sum(parts.values())
    assert start['estimated_input_tokens'] == (start['prompt_bytes'] + 3) // 4
    assert returned['usage'] == dict(input_tokens=120, output_tokens=18, total_tokens=138,
                                     cached_tokens=0, cache_write_tokens=40, reasoning_tokens=8)
    raw = next(directory.glob('*.jsonl')).read_bytes()
    assert b'hidden-' not in raw and b'private-key' not in raw
