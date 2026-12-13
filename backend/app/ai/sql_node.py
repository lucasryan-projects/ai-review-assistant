"""Fixed, scoped task evidence query; no caller-supplied SQL is accepted."""
from dataclasses import dataclass
from hashlib import sha256
from time import monotonic

from sqlalchemy import text

from ..database import Database, DatabaseUnavailable
from ..services.access import Actor, manager_capable, is_admin
from ..source_registry import SourceReference, reference_from_row
from .diagnostics import Diagnostics

# Reviewed against database/schema.sql and docs/schema.dbml. No writable CTE,
# locking clause, user-defined function, dynamic identifier or caller SQL.
_TASK_QUERY = '''SELECT e.employee_id, r.id, r.label, r.status, r.date
FROM public.employees e
LEFT JOIN LATERAL (
 SELECT t.task_id AS id, left(t.title, 180) AS label,
 left(t.task_status, 32) AS status, t.complete_date AS date
 FROM public.project_tasks t WHERE t.employee_id=e.employee_id
 ORDER BY t.created_date DESC, t.task_id DESC LIMIT 8
) r ON TRUE
WHERE e.employee_id=:subject_id AND (:is_admin OR (e.supervisor_id=:actor_id
 AND e.employee_id<>:actor_id AND e.employment_status IN ('Active','Leave')))
 AND EXISTS (SELECT 1 FROM public.employees a WHERE a.employee_id=:actor_id
 AND a.employment_status='Active')'''
# An exact digest pins the reviewed statement; changes require explicit re-review.
_TASK_QUERY_SHA256 = '4a772671b52a2c5bbf22efaa703380105c37e317e3be5ee73eb979a3dcdc9cec'

@dataclass(frozen=True)
class SqlResult:
    status: str
    rows: tuple[SourceReference, ...] = ()
    truncated: bool = False


def _verified_query(query: str) -> bool:
    return sha256(query.encode('utf-8')).hexdigest() == _TASK_QUERY_SHA256


def execute_task_evidence(database: Database, actor: Actor, subject_id: int,
                          operation: str, params: dict, diagnostics: Diagnostics, *,
                          deadline: float | None = None) -> SqlResult:
    """Execute one reviewed operation. Actor and subject are server-owned context."""
    if operation != 'task_evidence':
        return SqlResult('denied')
    if params != {} or type(subject_id) is not int or not 0 < subject_id <= 2147483647:
        return SqlResult('invalid_input')
    if not manager_capable(actor):
        return SqlResult('denied')
    if not _verified_query(_TASK_QUERY):
        return SqlResult('unavailable')
    started = monotonic()
    result = SqlResult('unavailable')
    if deadline is not None and deadline - monotonic() < 8:
        return result
    try:
        with database.read() as connection:
            # SHOW is a fixed, side-effect-free PostgreSQL setting read. Fail closed.
            if connection.execute(text('SHOW transaction_read_only')).scalar_one() != 'on':
                return result
            if deadline is not None and monotonic() >= deadline:
                return result
            rows = connection.execute(text(_TASK_QUERY),
                {'subject_id': subject_id, 'actor_id': actor.employee_id, 'is_admin': is_admin(actor)}).mappings().all()
            if deadline is not None and monotonic() >= deadline:
                return result
            if not rows:
                result = SqlResult('denied')
            else:
                refs = tuple(reference_from_row('project_tasks', dict(row))
                             for row in rows if row['id'] is not None)
                # Eight rows may be a partial sample; never claim completeness.
                result = SqlResult('success', refs, len(refs) == 8)
    except (DatabaseUnavailable, ValueError, KeyError, TypeError):
        result = SqlResult('unavailable')
    finally:
        try:
            diagnostics.emit('sql_task_evidence', result.status, started)
        except Exception:
            pass
    return result
