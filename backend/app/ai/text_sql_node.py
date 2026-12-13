"""Independent task-record Text-to-SQL slice; no chat or tool-loop integration."""
from dataclasses import dataclass
from time import monotonic
from typing import Literal

from pydantic import ValidationError

from ..database import Database
from ..repositories.task_records import authorize, retrieve, DATABASE_RESERVE_SECONDS
from ..services.access import Actor
from ..source_registry import SourceReference
from ..task_models import TaskSelection
from .diagnostics import Diagnostics
from .task_generation import ProposalGenerator, GenerationUnavailable, MODEL_TIMEOUT_SECONDS
from .task_proposal import Question, TaskProposal, parse_proposal, repairable_proposal

REQUEST_TIMEOUT_SECONDS = 30.0
MAX_MODEL_CALLS = 2
TextSqlGap = Literal['invalid_question', 'scope_denied', 'dependency_unavailable',
                     'budget_exhausted', 'model_unavailable', 'invalid_proposal',
                     'source_not_supported', 'metric_not_defined', 'period_not_defined', 'policy']


@dataclass(frozen=True)
class TextSqlContext:
    """Created only by trusted backend callers, never decoded from model output."""
    actor: Actor
    subject_id: int
    categories: frozenset[str]


@dataclass(frozen=True)
class TextSqlResult:
    status: Literal['success', 'unsupported', 'invalid', 'denied', 'unavailable']
    rows: tuple[SourceReference, ...] = ()
    coverage: Literal['no_evidence', 'empty', 'complete', 'partial'] = 'no_evidence'
    gap: TextSqlGap | None = None
    proposal: TaskProposal | None = None


class TextSqlNode:
    def __init__(self, database: Database, generator: ProposalGenerator):
        self.database, self.generator = database, generator

    def execute(self, context: TextSqlContext, question: str,
                diagnostics: Diagnostics | None = None, *, deadline: float | None = None) -> TextSqlResult:
        diagnostics = diagnostics or Diagnostics(False)
        started = monotonic()
        result = TextSqlResult('unavailable', gap='dependency_unavailable')
        try:
            result = self._execute(context, question, min(started + REQUEST_TIMEOUT_SECONDS,
                deadline if deadline is not None else started + REQUEST_TIMEOUT_SECONDS), diagnostics)
            return result
        finally:
            self._emit(diagnostics, 'text_sql', result.status, started)

    @staticmethod
    def _emit(diagnostics, operation, status, started):
        try:
            diagnostics.emit(operation, status, started)
        except Exception:
            pass

    def _execute(self, context, question, deadline, diagnostics):
        try:
            question = Question(question=question)
        except (ValidationError, ValueError):
            return TextSqlResult('invalid', gap='invalid_question')
        status = authorize(self.database, context.actor, context.subject_id,
                           context.categories, deadline)
        if status != 'success':
            return TextSqlResult(status, gap='scope_denied' if status == 'denied'
                                 else 'dependency_unavailable')
        for attempt in range(MAX_MODEL_CALLS):
            # Reserve the entire bounded database phase, rather than initiating
            # a database call too late and extending its configured timeouts.
            timeout = min(MODEL_TIMEOUT_SECONDS, deadline - monotonic() - DATABASE_RESERVE_SECONDS)
            if timeout <= 0:
                return TextSqlResult('unavailable', gap='budget_exhausted')
            started = monotonic()
            try:
                payload = self.generator.generate(question, repair=bool(attempt), timeout=timeout)
            except GenerationUnavailable as error:
                self._emit(diagnostics, 'text_sql_generation', 'unavailable', started)
                try:
                    diagnostics.emit('text_sql_model_failure', 'unavailable', started,
                                     reason=error.reason)
                except Exception:
                    pass
                return TextSqlResult('unavailable', gap='model_unavailable')
            if monotonic() >= deadline:
                self._emit(diagnostics, 'text_sql_generation', 'unavailable', started)
                return TextSqlResult('unavailable', gap='budget_exhausted')
            parsed = parse_proposal(payload)
            self._emit(diagnostics, 'text_sql_generation', parsed.status, started)
            if parsed.status == 'unsupported':
                return TextSqlResult('unsupported', gap=parsed.gap)
            if parsed.status == 'proposed':
                # Projection into a shared domain contract removes the AI-only
                # operation discriminator. Repository validation runs again.
                selection = TaskSelection.model_validate(parsed.proposal.model_dump(exclude={'operation'}))
                rows = retrieve(self.database, context.actor, context.subject_id,
                                context.categories, selection, deadline)
                if monotonic() >= deadline:
                    return TextSqlResult('unavailable', gap='budget_exhausted')
                if rows.status != 'success':
                    return TextSqlResult(rows.status, gap='scope_denied' if rows.status == 'denied'
                                         else 'dependency_unavailable')
                coverage = 'partial' if rows.partial else 'complete' if rows.rows else 'empty'
                return TextSqlResult('success', rows.rows, coverage, proposal=parsed.proposal)
            if attempt == MAX_MODEL_CALLS - 1 or not repairable_proposal(payload):
                return TextSqlResult('invalid', gap='invalid_proposal')
        return TextSqlResult('invalid', gap='invalid_proposal')
