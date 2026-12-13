"""Independent deterministic employee analytics; no model call or public route."""
from dataclasses import dataclass, field
from datetime import date, datetime
import re
from time import monotonic
from typing import Literal
from uuid import uuid4

from ..database import DatabaseUnavailable
from ..repositories import analytics
from ..services.access import Actor, manager_capable
from ..services.analytics import DEFINITIONS, StatusMetric, DataContractError, calculate
from ..source_registry import AnalyticsReference
from .diagnostics import Diagnostics


@dataclass(frozen=True)
class AnalyticsBudgets:
    seconds: float = 30.0
    samples: int = 8
    label_characters: int = 180


@dataclass(frozen=True)
class AnalyticsContext:
    actor: Actor
    subject_id: int
    categories: frozenset[str]
    request_id: str = field(default_factory=lambda: uuid4().hex)
    budgets: AnalyticsBudgets = field(default_factory=AnalyticsBudgets)


@dataclass(frozen=True)
class AnalyticsArgs:
    operation: str
    window: str = 'all_time'


@dataclass(frozen=True)
class AnalyticsResult:
    status: Literal['success', 'unsupported', 'invalid', 'denied', 'unavailable']
    metric: StatusMetric | None = None
    definition_id: str | None = None
    source_mapping: tuple[tuple[str, str], ...] = ()
    window: str | None = None
    sources: tuple[AnalyticsReference, ...] = ()
    sample_limit: int = 0
    sample_truncated: bool = False
    gap: str | None = None


class EmployeeAnalyticsNode:
    def __init__(self, database):
        self.database = database

    def execute(self, context: AnalyticsContext, args: AnalyticsArgs,
                diagnostics: Diagnostics | None = None) -> AnalyticsResult:
        started = monotonic()
        result = AnalyticsResult('invalid', gap='invalid_input')
        try:
            result = self._execute(context, args, started)
            return result
        finally:
            try:
                sink = diagnostics or Diagnostics(False)
                sink.request_id = context.request_id
                sink.emit('employee_analytics', result.status, started,
                          reason=args.operation if args.operation in DEFINITIONS else None,
                          count=len(result.sources))
            except Exception:
                pass

    def _execute(self, c, args, started):
        if (type(args) is not AnalyticsArgs or type(args.operation) is not str
                or not 1 <= len(args.operation) <= 80 or type(args.window) is not str
                or not 1 <= len(args.window) <= 40):
            return AnalyticsResult('invalid', gap='invalid_arguments')
        if type(c) is not AnalyticsContext or type(c.actor) is not Actor:
            return AnalyticsResult('invalid', gap='invalid_context')
        b = c.budgets
        categories = frozenset(d.table for d in DEFINITIONS.values())
        if (type(c.subject_id) is not int or not 0 < c.subject_id <= 2147483647
                or type(c.actor.employee_id) is not int or not 0 < c.actor.employee_id <= 2147483647
                or type(c.categories) is not frozenset or not c.categories <= categories
                or type(c.request_id) is not str or not re.fullmatch('[a-f0-9]{32}', c.request_id)
                or type(b) is not AnalyticsBudgets or type(b.seconds) not in (int, float)
                or not 0 < b.seconds <= 30 or type(b.samples) is not int or not 1 <= b.samples <= 8
                or type(b.label_characters) is not int or not 1 <= b.label_characters <= 180):
            return AnalyticsResult('invalid', gap='invalid_context')
        if not manager_capable(c.actor):
            return AnalyticsResult('denied', gap='role_denied')
        d = DEFINITIONS.get(args.operation)
        if d is None or args.window != 'all_time':
            return AnalyticsResult('unsupported', gap='unsupported_metric_or_window')
        if d.table not in c.categories:
            return AnalyticsResult('denied', gap='category_denied')
        deadline = started + b.seconds
        try:
            counts, rows = analytics.retrieve(self.database, c, d, deadline, monotonic)
            metric = calculate(d, counts)
            if len(rows) != min(metric.total, b.samples):
                raise DataContractError('inconsistent_sample')
            refs = []
            for row in rows:
                if (type(row['id']) is not int or not 0 < row['id'] <= 2147483647
                        or type(row['label']) is not str or len(row['label']) > b.label_characters
                        or row['status'] not in (*d.statuses, None)
                        or row['status'] is None and not d.nullable_status
                        or any(row[f] is not None and type(row[f]) not in (date, datetime) for f in d.dates)):
                    raise DataContractError('invalid_source')
                refs.append(AnalyticsReference(d.table, row['id'], row['label'], row['status'],
                                              tuple((f, row[f]) for f in d.dates)))
            if len({r.key for r in refs}) != len(refs):
                raise DataContractError('duplicate_source')
            if monotonic() >= deadline:
                raise TimeoutError
            return AnalyticsResult('success', metric, d.definition_id,
                (('table', d.table), ('key', d.key), ('employee', 'employee_id'), ('status', d.status)),
                'all_time', tuple(refs), b.samples, metric.total > len(refs))
        except analytics.ScopeDenied:
            return AnalyticsResult('denied', gap='scope_denied')
        except TimeoutError:
            return AnalyticsResult('unavailable', gap='budget_exhausted')
        except (DataContractError, KeyError, TypeError, ValueError):
            return AnalyticsResult('unavailable', gap='data_contract_failure')
        except DatabaseUnavailable:
            return AnalyticsResult('unavailable', gap='database_unavailable')
