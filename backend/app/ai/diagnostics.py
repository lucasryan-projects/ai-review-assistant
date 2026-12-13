"""Bounded, best-effort metadata for a single assistant execution."""
import json
import logging
import re
import time
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Literal

# Copied into FastAPI's sync worker context; no shared per-request mutable state.
request_id_context = ContextVar('assistant_request_id', default='')

BriefOperation = Literal['review_brief_approval', 'review_brief_reopen', 'review_brief_download']
BriefFailure = Literal['access_unavailable', 'invalid_request', 'state_conflict', 'data_unavailable',
                       'render_unavailable', 'operation_failed']


class Diagnostics:
    def __init__(self, enabled: bool):
        self.enabled = enabled
        self.request_id = request_id_context.get() or uuid.uuid4().hex
        self.started = time.monotonic()

    def emit(self, operation: str, outcome: str, started: float, sources=(), *,
             reason: str | None = None, count: int | None = None):
        if not self.enabled:
            return
        try:
            event = {
                'request_id': self.request_id, 'operation': operation,
                'outcome': outcome, 'duration_ms': min(3600000, max(0, round((time.monotonic() - started) * 1000))),
            }
            # Callers supply static machine codes, never exception/provider text.
            if reason and re.fullmatch('[a-z_]{1,80}', reason):
                event['reason'] = reason
            if type(count) is int:
                event['count'] = min(1000, max(0, count))
            if operation == 'get_work_progress' and outcome == 'success':
                event['source_ids'] = [value for value in list(sources)[:16]
                                       if isinstance(value, str) and re.fullmatch(r'(?:project_tasks|employee_training):[0-9]{1,20}', value)]
            logging.getLogger('uvicorn.error').info('assistant_event %s', json.dumps(event))
        except Exception:
            pass  # Diagnostics must never affect the response.

    def emit_brief_lifecycle(self, operation: BriefOperation, *, file_format: str | None = None,
                             reason: BriefFailure | None = None):
        if not self.enabled:
            return
        try:
            event = {
                'operation': operation,
                'timestamp': datetime.now(timezone.utc).isoformat(),
                'request_id': self.request_id,
                'outcome': 'failure' if reason else 'success',
            }
            if operation == 'review_brief_download' and file_format in ('docx', 'pdf'):
                event['format'] = file_format
            if reason:
                event['reason'] = reason
            logging.getLogger('uvicorn.error').info('assistant_event %s', json.dumps(event))
        except Exception:
            pass  # Diagnostics must never affect the response.
