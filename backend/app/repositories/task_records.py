"""Trusted compilation of a finite task-record query family; no caller SQL."""
from dataclasses import dataclass
from datetime import date
from time import monotonic
from types import MappingProxyType
from typing import Literal, Mapping, get_args

from pydantic import ValidationError
from sqlalchemy import text

from ..database import Database, DatabaseUnavailable
from ..services.access import Actor, manager_capable, is_admin
from ..source_registry import SourceReference, reference_from_row
from ..task_models import TaskSelection, TaskStatus

ROW_LIMIT = 8
# Reserve connection(3s), two statements(2s each), and validation margin.
DATABASE_RESERVE_SECONDS = 8.0
_SETTINGS = """SELECT pg_catalog.current_setting('transaction_read_only') AS read_only,
pg_catalog.current_setting('statement_timeout') AS statement_timeout,
pg_catalog.current_setting('lock_timeout') AS lock_timeout"""
_SCOPE = '''SELECT e.employee_id FROM public.employees e
WHERE e.employee_id=:subject_id AND (:is_admin OR (e.supervisor_id=:actor_id
 AND e.employee_id<>:actor_id AND e.employment_status IN ('Active','Leave')))
 AND EXISTS (SELECT 1 FROM public.employees a WHERE a.employee_id=:actor_id
 AND a.employment_status='Active')'''
_BASE = '''SELECT e.employee_id, r.id, r.label, r.status, r.date
FROM public.employees e
LEFT JOIN LATERAL (
 SELECT t.task_id AS id, {sort_column} AS sort_date, pg_catalog.left(t.title,180) AS label,
 pg_catalog.left(t.task_status,32) AS status, t.complete_date AS date
 FROM public.project_tasks t WHERE t.employee_id=e.employee_id
 AND (CAST(:task_status AS text) IS NULL OR t.task_status=CAST(:task_status AS text))
 AND (CAST(:completed_from AS date) IS NULL OR t.complete_date>=CAST(:completed_from AS date))
 AND (CAST(:completed_through AS date) IS NULL OR t.complete_date<=CAST(:completed_through AS date))
 ORDER BY sort_date DESC NULLS LAST, t.task_id DESC LIMIT 9
) r ON TRUE
WHERE e.employee_id=:subject_id AND (:is_admin OR (e.supervisor_id=:actor_id
 AND e.employee_id<>:actor_id AND e.employment_status IN ('Active','Leave')))
 AND EXISTS (SELECT 1 FROM public.employees a WHERE a.employee_id=:actor_id
 AND a.employment_status='Active')
ORDER BY r.sort_date DESC NULLS LAST, r.id DESC'''
# The internal sort date preserves ordering across the lateral boundary; it is
# never part of the returned evidence projection. Only these two constants vary.
_QUERIES = MappingProxyType({
    'latest_created': _BASE.format(sort_column='t.created_date'),
    'latest_completed': _BASE.format(sort_column='t.complete_date'),
})
# Every supporting/candidate statement is selected from reviewed constants.
_REVIEWED = frozenset((_SETTINGS, _SCOPE, *_QUERIES.values()))


@dataclass(frozen=True)
class TaskRows:
    status: Literal['success', 'denied', 'invalid', 'unavailable']
    rows: tuple[SourceReference, ...] = ()
    partial: bool = False


@dataclass(frozen=True)
class CompiledTaskQuery:
    sql: str
    parameters: Mapping[str, object]


def compile_task_query(selection: TaskSelection, *, actor_id: int,
                       subject_id: int, admin_scope: bool = False) -> CompiledTaskQuery:
    """Compile validated filters; callers must authorize before executing.

    Shared by retrieval and the explicit local developer demonstration so its
    SQL/parameter display uses the same compiler as the actual evidence query.
    This function performs no database access and accepts no SQL text.
    """
    selection = TaskSelection.model_validate(selection)
    if any(type(key) is not int or not 0 < key <= 2147483647 for key in (actor_id, subject_id)):
        raise ValueError('invalid_scope')
    return CompiledTaskQuery(_QUERIES[selection.order], MappingProxyType({
        'actor_id': actor_id, 'subject_id': subject_id, 'is_admin': admin_scope, 'task_status': selection.status,
        'completed_from': selection.completed_from, 'completed_through': selection.completed_through,
    }))


def local_scope_allowed(actor: Actor, subject_id: int, categories: frozenset[str]) -> bool:
    return (manager_capable(actor)
            and type(subject_id) is int and 0 < subject_id <= 2147483647
            and (is_admin(actor) or subject_id != actor.employee_id) and 'project_tasks' in categories)


def _execute(connection, query: str, params: dict, deadline: float):
    if query not in _REVIEWED or monotonic() >= deadline:
        raise DatabaseUnavailable('Task retrieval unavailable')
    return connection.execute(text(query), params)


def _settings_valid(connection, deadline: float) -> bool:
    settings = _execute(connection, _SETTINGS, {}, deadline).mappings().one()
    # Current Database session defaults: zero or unexpectedly large timeouts fail closed.
    return (settings['read_only'] == 'on' and settings['statement_timeout'] == '2s'
            and settings['lock_timeout'] == '2s')


def authorize(database: Database, actor: Actor, subject_id: int,
              categories: frozenset[str], deadline: float) -> str:
    if not local_scope_allowed(actor, subject_id, categories):
        return 'denied'
    return authorize_subject(database, actor, subject_id, deadline)


def authorize_subject(database: Database, actor: Actor, subject_id: int, deadline: float) -> str:
    """Actor/subject preflight independent of any source-category grant."""
    if (not manager_capable(actor)
            or type(subject_id) is not int or not 0 < subject_id <= 2147483647
            or (not is_admin(actor) and subject_id == actor.employee_id)):
        return 'denied'
    if deadline - monotonic() < DATABASE_RESERVE_SECONDS:
        return 'unavailable'
    try:
        with database.read() as connection:
            if not _settings_valid(connection, deadline):
                return 'unavailable'
            rows = _execute(connection, _SCOPE, {'subject_id': subject_id, 'is_admin': is_admin(actor),
                                                'actor_id': actor.employee_id}, deadline).mappings().all()
            if monotonic() >= deadline:
                return 'unavailable'
            return 'success' if len(rows) == 1 and rows[0]['employee_id'] == subject_id else 'denied'
    except (DatabaseUnavailable, ValueError, TypeError, KeyError):
        return 'unavailable'


def retrieve(database: Database, actor: Actor, subject_id: int, categories: frozenset[str],
             selection: TaskSelection, deadline: float) -> TaskRows:
    if not local_scope_allowed(actor, subject_id, categories):
        return TaskRows('denied')
    try:
        selection = TaskSelection.model_validate(selection)
    except (ValidationError, ValueError):
        return TaskRows('invalid')
    if deadline - monotonic() < DATABASE_RESERVE_SECONDS:
        return TaskRows('unavailable')
    try:
        compiled = compile_task_query(selection, actor_id=actor.employee_id, subject_id=subject_id, admin_scope=is_admin(actor))
        with database.read() as connection:
            if not _settings_valid(connection, deadline):
                return TaskRows('unavailable')
            rows = _execute(connection, compiled.sql, dict(compiled.parameters), deadline).mappings().all()
        if monotonic() >= deadline or len(rows) > ROW_LIMIT + 1:
            return TaskRows('unavailable')
        if not rows:
            return TaskRows('denied')
        references = []
        for row in rows:
            if row['employee_id'] != subject_id or type(row['employee_id']) is not int:
                raise ValueError('invalid_scope')
            if row['id'] is None:
                if len(rows) != 1 or any(row[k] is not None for k in ('label', 'status', 'date')):
                    raise ValueError('invalid_empty_row')
                return TaskRows('success')
            if (type(row['label']) is not str or len(row['label']) > 180
                    or row['status'] not in get_args(TaskStatus)
                    or (row['date'] is not None and type(row['date']) is not date)
                    or (selection.status is not None and row['status'] != selection.status)
                    or (selection.completed_from is not None and
                        (row['date'] is None or row['date'] < selection.completed_from))
                    or (selection.completed_through is not None and
                        (row['date'] is None or row['date'] > selection.completed_through))):
                raise ValueError('invalid_task_row')
            references.append(reference_from_row('project_tasks', dict(row)))
        if len({r.key for r in references}) != len(references):
            raise ValueError('duplicate_task')
        return TaskRows('success', tuple(references[:ROW_LIMIT]), len(references) > ROW_LIMIT)
    except (DatabaseUnavailable, ValueError, KeyError, TypeError):
        return TaskRows('unavailable')
