"""Opt-in local activity files. No provider payloads or retrieved records are serialized."""
from datetime import datetime, timezone
from functools import wraps
import fcntl
import json
import logging
import os
from pathlib import Path
import re
from threading import Lock
from time import monotonic
from sqlalchemy.engine import make_url
from .prompt_stats import prompt_component_bytes, response_token_usage

LOG_DIRECTORY = Path(__file__).resolve().parent / 'logs'
_WRITE_LOCK = Lock()
_CODE = re.compile(r'[a-z][a-z0-9_]{0,79}\Z')
_RATE_HEADERS = {
    'retry-after', 'retry-after-ms', 'x-ms-retry-after-ms',
    *(f'x-ratelimit-{kind}-{unit}' for kind in ('limit', 'remaining', 'reset')
      for unit in ('requests', 'tokens')),
}
_PRIVATE_HEADER = re.compile(
    r'(?i)\b((?:set-cookie|cookie|(?:proxy-)?authorization)[ \t]*:[ \t]*)'
    r'(?:(?:bearer|basic)[ \t]+[^\s,;&"\'<>]+|[^\r\n]+)')
_USERINFO = re.compile(r'(://)[^/\s?#@]+@')
_AUTH = re.compile(r'''(?i)\b(bearer[ \t]+)("[^"\r\n]*"|'[^'\r\n]*'|[^\s,;&"'<>]+)''')
_ASSIGNMENT = re.compile(
    r'''(?ix)\b((?:[\w-]*api[-_\x20]?key|subscription[-_]key|access[-_]token|token|sig|(?<=[?&])key|
    password|client[-_]secret|authorization)["']?[ \t]*[:=][ \t]*)
    ("[^"\r\n]*"|'[^'\r\n]*'|(?:bearer|basic)[ \t]+[^\s,;&"'<>]+|[^\s,;&"'<>]+)''')


def provider_redactor(model_settings, settings):
    secrets = [model_settings.api_key.get_secret_value()]
    database_url = None
    if settings is not None:
        database_url = settings.database_url.get_secret_value()
        secrets.append(make_url(database_url).password)
        if settings.openai_api_key:
            secrets.append(settings.openai_api_key.get_secret_value())
    secrets = sorted(filter(None, secrets), key=len, reverse=True)

    def redact(value):
        if not isinstance(value, str):
            return None
        # Replace full configured URLs before masking their userinfo.
        if database_url:
            value = value.replace(database_url, '[REDACTED]')
        value = _USERINFO.sub(r'\1[REDACTED]@', value)
        value = _PRIVATE_HEADER.sub(r'\1[REDACTED]', value)
        value = _AUTH.sub(r'\1[REDACTED]', value)
        value = _ASSIGNMENT.sub(r'\1[REDACTED]', value)
        for secret in secrets:
            value = value.replace(secret, '[REDACTED]')
        return value

    return redact


def provider_fields(error, model_settings, settings):
    redact = provider_redactor(model_settings, settings)
    body = getattr(error, 'body', None)
    if isinstance(body, dict):
        # SDK status messages can contain a repr of the entire response body.
        detail = body.get('error', body)
        detail = detail if isinstance(detail, dict) else {}
        message = detail.get('message')
    elif body is None:
        detail = {'type': getattr(error, 'type', None), 'code': getattr(error, 'code', None)}
        message = getattr(error, 'message', None)
        if message is None and len(error.args) == 1:
            message = error.args[0]
    else:
        detail = {}
        message = body if isinstance(body, str) else None
    response = getattr(error, 'response', None)
    headers = getattr(response, 'headers', {})
    status = getattr(error, 'status_code', None)
    code = detail.get('code')
    return dict(model=redact(model_settings.model), message=redact(message),
                http_status=status if type(status) is int else None,
                error_type=redact(detail.get('type')), error_code=code if type(code) is int else redact(code),
                headers={key.lower(): redact(value) for key, value in headers.items()
                         if key.lower() in _RATE_HEADERS})


def safe_code(value, fallback='unavailable'):
    return value if isinstance(value, str) and _CODE.fullmatch(value) else fallback


def best_effort(method):
    @wraps(method)
    def guarded(self, *args, **kwargs):
        if not self.enabled:
            return
        try:
            return method(self, *args, **kwargs)
        except Exception:
            # One warning per request; failed requests do not resume recording.
            was_enabled = self.enabled
            self.enabled = False
            if not was_enabled:
                return
            try:
                logging.getLogger('uvicorn.error').warning(
                    'agent_log_failure reason=storage_or_serialization_failed request_id=%s', self.request_id)
            except Exception:
                pass
    return guarded


class ActivityLog:
    """Request-local counters; files are opened lazily for each completed event."""
    def __init__(self, enabled: bool, request_id: str, settings=None):
        self.enabled = enabled
        self.settings = settings
        self.request_id = request_id
        self.sequence = self.turns = self.dispatches = 0
        self.active_tool = None
        self.active_controller = None
        self.started = monotonic()

    def _write(self, event_type, **fields):
        now = datetime.now(timezone.utc)
        self.sequence += 1
        event = dict(schema_version='agent_activity.v1', timestamp=now.isoformat(),
                     request_id=self.request_id, sequence=self.sequence, event_type=event_type, **fields)
        # No default=str or automatic model/object serialization.
        line = (json.dumps(event, ensure_ascii=True, allow_nan=False) + '\n').encode('utf-8')
        with _WRITE_LOCK:
            LOG_DIRECTORY.mkdir(mode=0o700, parents=True, exist_ok=True)
            path = LOG_DIRECTORY / f'agent-{now:%Y-%m-%d}.jsonl'
            flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, 'O_NOFOLLOW', 0)
            fd = os.open(path, flags, 0o600)
            with os.fdopen(fd, 'ab') as sink:
                # Lock spans buffered write AND flush, including across processes.
                fcntl.flock(sink.fileno(), fcntl.LOCK_EX)
                sink.write(line)
                sink.flush()
                fcntl.flock(sink.fileno(), fcntl.LOCK_UN)

    @best_effort
    def start(self, scope, question, *, q12_context=False):
        self._write('request_started', outcome='authorized', mode='alpha',
                    assistant_generation='beta', orchestrator_version='v2',
                    actor_id=scope.actor.employee_id, employee_id=scope.subject_id, question=question,
                    q12_context_enabled=q12_context)

    def _provider_event(self, event, operation, **fields):
        if self.active_tool:
            name, result_id, _ = self.active_tool
            fields.update(tool=name, result_id=result_id, dispatch=self.dispatches)
        self._write(event, turn=self.turns, operation=operation, **fields)

    @best_effort
    def provider_start(self, model_settings, operation, messages, *, controller_payload=None, schema_bytes=None):
        components = prompt_component_bytes(messages, controller_payload, schema_bytes)
        total = sum(components.values())
        redact = provider_redactor(model_settings, self.settings)
        self._provider_event('provider_call_started', operation, outcome='started',
                             model=redact(model_settings.model), prompt_component_bytes=components,
                             prompt_bytes=total, estimated_input_tokens=(total + 3) // 4)

    @best_effort
    def provider_returned(self, operation, response):
        self._provider_event('provider_call_returned', operation, outcome='received',
                             usage=response_token_usage(response))

    @best_effort
    def provider_failure(self, error, model_settings, operation, reason):
        fields = provider_fields(error, model_settings, self.settings)
        self._provider_event('provider_call_failed', operation, outcome='failure', reason=reason, **fields)

    @best_effort
    def controller_start(self, turn):
        self.turns = turn
        self.active_controller = monotonic()
        self._write('controller_started', outcome='started', turn=turn)

    @best_effort
    def controller_end(self, action=None, tools=(), reason=None):
        self._write('controller_finished', outcome='failure' if reason else 'validated',
                    turn=self.turns, duration_ms=self._duration(self.active_controller),
                    action=action, selected_tools=list(tools), reason=reason)
        self.active_controller = None

    @best_effort
    def correction(self, reason):
        self._write('controller_correction', outcome='retry_selected', turn=self.turns, reason=reason)

    @best_effort
    def tool_start(self, name, args, result_id):
        self.dispatches += 1
        self.active_tool = (name, result_id, monotonic())
        # These are validated strict argument models, not arbitrary model dictionaries.
        keys = ('question', 'query', 'categories', 'operation', 'window', 'competency',
                'review_period', 'survey_ids', 'group_id', 'question_id')
        selection = {key: getattr(args, key) for key in keys if hasattr(args, key)}
        self._write('tool_started', outcome='started', tool=name, result_id=result_id,
                    dispatch=self.dispatches, turn=self.turns, selection=selection)

    @best_effort
    def tool_end(self, artifact):
        name, result_id, began = self.active_tool
        denied = artifact.outcome == 'denied'
        self._write('tool_finished', outcome=artifact.outcome, tool=name,
                    operation=artifact.operation, result_id=result_id, dispatch=self.dispatches,
                    duration_ms=self._duration(began), coverage=artifact.coverage,
                    gap_codes=[g for g in artifact.gaps if _CODE.fullmatch(g)], gap_count=len(artifact.gaps),
                    source_ids=[] if denied else list(artifact.source_ids),
                    evidence_count=0 if denied else len(artifact.source_ids))
        self.active_tool = None

    @best_effort
    def finish(self, result, calls):
        self._write('request_finished', outcome=result.outcome, partial=result.partial,
                    duration_ms=self._duration(self.started), model_calls=calls,
                    controller_turns=self.turns, tool_calls=self.dispatches,
                    answer=result.content.answer, discussion_questions=list(result.content.discussion_questions),
                    data_gaps=list(result.content.data_gaps), source_ids=list(result.content.cited_record_ids),
                    sections=[dict(text=s.text, source_ids=list(s.citations), result_ids=list(s.result_ids))
                              for s in result.sections],
                    components=[dict(kind=c.kind, text=c.text, source_ids=list(c.source_ids), result_ids=list(c.result_ids))
                                for c in result.components])

    @best_effort
    def fail(self, reason, calls, denied=False):
        reason = safe_code(reason)
        if self.active_controller is not None:
            self.controller_end(reason=reason)
            if not self.enabled:
                return
        if self.active_tool is not None:
            name, result_id, began = self.active_tool
            self._write('tool_finished', outcome='denied' if denied else 'failure', tool=name,
                        result_id=result_id, dispatch=self.dispatches,
                        duration_ms=self._duration(began), reason=reason, source_ids=[], evidence_count=0)
            self.active_tool = None
        self._write('request_failed', outcome='denied' if denied else 'unavailable', reason=reason,
                    duration_ms=self._duration(self.started), model_calls=calls,
                    controller_turns=self.turns, tool_calls=self.dispatches)

    @staticmethod
    def _duration(started):
        return max(0, round((monotonic() - started) * 1000)) if started is not None else 0
