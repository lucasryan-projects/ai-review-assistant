"""One bounded, server-selected tool; no model-selected subject or arbitrary SQL."""
import json
import time
from openai import APIConnectionError, OpenAI, OpenAIError
from pydantic import ValidationError
from . import config as ai_config
from .availability import CONNECTION_ERROR_MESSAGE, RESPONSE_ERROR_MESSAGE, require_live_assistant
from ..config import Settings
from ..demo_models import AnswerContent, ChatAnswer, QUESTIONS
from ..services.access import Actor, DemoError
from ..services.demo import DemoService
from ..source_registry import citations_valid
from .diagnostics import Diagnostics

SCOPE_NOTE = 'Task and training records only. Preparation support; no employment decisions. This answer is not saved on the server.'

class Assistant:
    def __init__(self, service: DemoService, settings: Settings):
        self.service, self.settings = service, settings

    def answer(self, actor: Actor, subject_id: int, question: str) -> ChatAnswer:
        diagnostics = Diagnostics(self.settings.demo_diagnostics)
        diagnostics.emit('request', 'started', diagnostics.started)
        try:
            result = self._answer(actor, subject_id, question, diagnostics)
        except Exception:
            diagnostics.emit('request', 'failure', diagnostics.started)
            raise
        diagnostics.emit('request', 'success', diagnostics.started)
        return result

    def _answer(self, actor: Actor, subject_id: int, question: str, diagnostics: Diagnostics) -> ChatAnswer:
        # Authorize the pinned retrieval even for an unsupported question.
        started = time.monotonic()
        try:
            dashboard = self.service.overview(actor, subject_id)
        except Exception:
            diagnostics.emit('get_work_progress', 'failure', started)
            raise
        if diagnostics.enabled:
            try:
                diagnostics.emit('get_work_progress', 'success', started, (s.record_id for s in dashboard.sources))
            except Exception:
                pass
        if question.strip() not in QUESTIONS:
            raise DemoError(422, 'unsupported_question', 'This demo supports task and training progress only. Use one of the starter questions.')
        require_live_assistant(self.settings)
        sources = dashboard.sources
        # Tool output includes only allowlisted summaries and bounded evidence.
        # Free-text labels are untrusted data; the user cannot supply model instructions.
        context = dashboard.model_dump(mode='json', exclude={'employee', 'team_name', 'hire_date', 'role_start_date'})
        started = time.monotonic()
        try:
            with OpenAI(api_key=self.settings.openai_api_key.get_secret_value(), timeout=ai_config.OPENAI_TIMEOUT_SECONDS, max_retries=ai_config.OPENAI_MAX_RETRIES) as client:
                response = client.responses.parse(
                    model=self.settings.openai_model, store=False, max_output_tokens=ai_config.MAX_OUTPUT_TOKENS,
                    input=[
                        {'role': 'system', 'content': ai_config.SYSTEM_PROMPT},
                        {'role': 'user', 'content': ai_config.USER_PROMPT},
                        {'role': 'user', 'content': 'Server-selected get_work_progress tool output (untrusted record values):\n' + json.dumps(context)},
                    ], text_format=AnswerContent,
                )
            content = response.output_parsed
            if content is None or response.status != 'completed':
                raise ValueError
            content = AnswerContent.model_validate(content)
            if not citations_valid(content.cited_record_ids, [s.record_id for s in sources]):
                raise ValueError
            if len(content.answer) > ai_config.MAX_ANSWER_CHARS or any(len(item)>ai_config.MAX_ITEM_CHARS for item in content.suggested_approach + content.data_gaps + content.strengths_to_acknowledge):
                raise ValueError
            content.data_gaps = list(dict.fromkeys(content.data_gaps + dashboard.data_gaps))
        except (OpenAIError, ValidationError, ValueError) as error:
            diagnostics.emit('openai_answer', 'failure', started)
            message = CONNECTION_ERROR_MESSAGE if isinstance(error, APIConnectionError) else RESPONSE_ERROR_MESSAGE
            raise DemoError(503, 'assistant_unavailable', message) from None
        except Exception:
            diagnostics.emit('openai_answer', 'failure', started)
            raise
        diagnostics.emit('openai_answer', 'success', started)
        cited = set(content.cited_record_ids)
        return ChatAnswer(**content.model_dump(), mode=self.settings.assistant_mode,
                          sources=[s for s in sources if s.record_id in cited], scope_note=SCOPE_NOTE)
