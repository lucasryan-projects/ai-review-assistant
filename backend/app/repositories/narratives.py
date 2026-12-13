"""Fixed scoped narrative projections. No caller-selected identifiers or SQL."""
from dataclasses import dataclass
from datetime import datetime
from time import monotonic
from types import MappingProxyType

from sqlalchemy import text

from ..database import Database, DatabaseUnavailable
from ..services.access import Actor, manager_capable, is_admin, unavailable
from ..source_registry import NARRATIVE_REGISTRY, NarrativeMapping
from .demo import SCOPE, scoped, scope_params

CANDIDATE_LIMIT = 40
TEXT_LIMIT = 4000
_SETTINGS = """SELECT pg_catalog.current_setting('transaction_read_only') AS read_only,
pg_catalog.current_setting('statement_timeout') AS statement_timeout,
pg_catalog.current_setting('lock_timeout') AS lock_timeout"""


def _query(mapping: NarrativeMapping) -> str:
    # All identifiers originate in the immutable server registry, never arguments.
    columns = [f't.{mapping.primary_key} AS id']
    for field in mapping.fields:
        columns += [f'pg_catalog.left(t.{field},4000) AS {field}',
                    f'(pg_catalog.length(t.{field})>4000) AS {field}_truncated']
    for field in mapping.metadata:
        columns.append(f'pg_catalog.left(t.{field},181) AS {field}'
                       if field.endswith('period') else f't.{field}')
    return f'''SELECT e.employee_id, r.* FROM public.employees e
LEFT JOIN LATERAL (
 SELECT {', '.join(columns)} FROM public.{mapping.table} t
 WHERE t.{mapping.employee_column}=e.employee_id
 ORDER BY t.{mapping.primary_key} ASC LIMIT 41
) r ON TRUE
WHERE e.employee_id=:subject_id AND (:is_admin OR (e.supervisor_id=:actor_id
 AND e.employee_id<>:actor_id AND e.employment_status IN ('Active','Leave')))
 AND EXISTS (SELECT 1 FROM public.employees a WHERE a.employee_id=:actor_id
 AND a.employment_status='Active')
ORDER BY r.id ASC'''


QUERIES = MappingProxyType({key: _query(value) for key, value in NARRATIVE_REGISTRY.items()})
_REVIEWED = frozenset((_SETTINGS, *QUERIES.values()))


@dataclass(frozen=True)
class Candidates:
    status: str
    # Category and immutable tuple of validated projected rows, request-local only.
    rows: tuple[tuple[str, tuple[dict[str, object], ...]], ...] = ()


def local_allowed(actor: Actor, subject_id: int) -> bool:
    return (manager_capable(actor)
            and type(subject_id) is int and 0 < subject_id <= 2147483647
            and (is_admin(actor) or subject_id != actor.employee_id))


def read_passage(database: Database, actor: Actor, subject_id: int, category: str,
                 record_id: str, field: str, start: int, end: int) -> str:
    mapping = NARRATIVE_REGISTRY.get(category)
    prefix, _, key = record_id.partition(':')
    digits = key.removeprefix('-')
    if (not local_allowed(actor, subject_id) or not mapping or prefix != mapping.table
            or field not in mapping.fields or not digits.isascii() or not digits.isdecimal()
            or len(digits) > 10 or not -2147483648 <= int(key) <= 2147483647
            or str(int(key)) != key or not 0 <= start < end <= TEXT_LIMIT):
        raise unavailable()
    # PostgreSQL substring positions are one-based. Both systems index Unicode code points.
    statement = scoped(f'''SELECT pg_catalog.substr(t.{field}, :position, :size) AS passage
        FROM public.{mapping.table} t JOIN public.employees e ON e.employee_id=t.{mapping.employee_column}
        WHERE {SCOPE} AND t.{mapping.primary_key}=:source_key''')
    with database.read() as connection:
        row = connection.execute(statement, dict(scope_params(actor, subject_id),
                                 position=start + 1, size=end - start, source_key=int(key))).mappings().first()
    passage = row['passage'] if row else None
    if not isinstance(passage, str) or len(passage) != end - start:
        raise unavailable()
    return passage


def retrieve(database: Database, actor: Actor, subject_id: int, categories: tuple[str, ...],
             grants: frozenset[str], deadline: float) -> Candidates:
    if not local_allowed(actor, subject_id) or not set(categories).issubset(grants):
        return Candidates('denied')
    if not categories or any(c not in QUERIES for c in categories):
        return Candidates('invalid')
    # 3s connection + settings and each category at 2s + validation margin.
    reserve = 4 + 2 * (1 + len(categories))
    if deadline - monotonic() < reserve:
        return Candidates('unavailable')
    try:
        output = []
        with database.read() as conn:
            def execute(sql, parameters):
                if sql not in _REVIEWED or monotonic() >= deadline:
                    raise ValueError('budget')
                return conn.execute(text(sql), parameters).mappings()
            settings = execute(_SETTINGS, {}).one()
            if dict(settings) != dict(read_only='on', statement_timeout='2s', lock_timeout='2s'):
                return Candidates('unavailable')
            for category in categories:
                mapping = NARRATIVE_REGISTRY[category]
                rows = execute(QUERIES[category], dict(actor_id=actor.employee_id, is_admin=is_admin(actor),
                                                      subject_id=subject_id)).all()
                if not rows:
                    return Candidates('denied')
                if len(rows) > CANDIDATE_LIMIT + 1:
                    raise ValueError('limit')
                seen = set()
                for row in rows:
                    if type(row['employee_id']) is not int or row['employee_id'] != subject_id:
                        raise ValueError('scope')
                    if row['id'] is None:
                        if len(rows) != 1 or any(v is not None for k, v in row.items() if k != 'employee_id'):
                            raise ValueError('sentinel')
                        rows = []
                        break
                    if type(row['id']) is not int or not -2147483648 <= row['id'] <= 2147483647 or row['id'] in seen:
                        raise ValueError('key')
                    seen.add(row['id'])
                    for field in mapping.fields:
                        value, truncated = row[field], row[field + '_truncated']
                        if ((value is not None and (type(value) is not str or len(value) > TEXT_LIMIT))
                                or (value is None and truncated is not None)
                                or (value is not None and type(truncated) is not bool)
                                or (truncated and len(value) != TEXT_LIMIT)):
                            raise ValueError('text')
                    for field in mapping.metadata:
                        value = row[field]
                        if field.endswith('period'):
                            if (value is None and field == 'review_period') or (value is not None and
                                    (type(value) is not str or len(value) > 180)):
                                raise ValueError('period')
                        elif ((value is None and field != 'observed_date') or
                              (value is not None and (type(value) is not datetime or value.tzinfo is not None))):
                            raise ValueError('timestamp')
                output.append((category, tuple(dict(r) for r in rows)))
        if monotonic() >= deadline:
            return Candidates('unavailable')
        return Candidates('success', tuple(output))
    except (DatabaseUnavailable, ValueError, KeyError, TypeError):
        return Candidates('unavailable')
