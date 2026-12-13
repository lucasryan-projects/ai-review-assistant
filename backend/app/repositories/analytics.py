"""Fixed parameterized queries; no model-selected identifiers or SQL."""
from sqlalchemy import text
from types import MappingProxyType
from ..services.analytics import DEFINITIONS, DataContractError
from .demo import SCOPE, scoped, scope_params

# Every aggregate/sample branch uses the current actor/subject predicate. Aggregates
# have a fixed number of columns regardless of population or unexpected statuses.
QUERIES = {}
for operation, d in DEFINITIONS.items():
    columns = ', '.join(f"count(*) FILTER (WHERE r.{d.status}='{s}') AS s{i}"
                        for i, s in enumerate(d.statuses))
    aggregate = f'''SELECT e.employee_id, a.* FROM public.employees e
JOIN LATERAL (SELECT count(*) AS total, {columns},
 count(*) FILTER (WHERE r.{d.status} IS NULL) AS unknown
 FROM public.{d.table} r WHERE r.employee_id=e.employee_id) a ON TRUE
WHERE {SCOPE}'''
    dates = ', '.join('r.' + f for f in d.dates)
    sample = f'''SELECT e.employee_id, a.* FROM public.employees e
LEFT JOIN LATERAL (SELECT r.{d.key} AS id, left(r.{d.label}, :label_limit) AS label,
 left(r.{d.status}, 32) AS status, {dates} FROM public.{d.table} r
 WHERE r.employee_id=e.employee_id
 ORDER BY r.{d.ordering} DESC, r.{d.key} DESC LIMIT :sample_limit) a ON TRUE
WHERE {SCOPE} ORDER BY a.id DESC'''
    # Final ordering is by primary key; selection uses latest creation/assignment.
    QUERIES[operation] = (scoped(aggregate), scoped(sample))
QUERIES = MappingProxyType(QUERIES)


class ScopeDenied(Exception):
    pass


def retrieve(database, context, definition, deadline, clock):
    from ..database import DatabaseUnavailable
    params = scope_params(context.actor, context.subject_id)
    params.update(sample_limit=context.budgets.samples, label_limit=context.budgets.label_characters)
    def check_time():
        if clock() >= deadline:
            raise TimeoutError
    with database.read() as c:
        check_time()
        settings = c.execute(text("""SELECT current_setting('transaction_read_only'),
current_setting('statement_timeout')::interval <= interval '2 seconds',
current_setting('statement_timeout')::interval > interval '0 seconds',
current_setting('lock_timeout')::interval <= interval '2 seconds',
current_setting('lock_timeout')::interval > interval '0 seconds'""")).one()
        if tuple(settings) != ('on', True, True, True, True):
            raise DatabaseUnavailable('Database unavailable')
        check_time()
        aggregate, sample = QUERIES[definition.operation]
        row = c.execute(aggregate, params).mappings().first()
        check_time()
        if row is None:
            raise ScopeDenied
        if row['employee_id'] != context.subject_id:
            raise DataContractError('invalid_subject')
        counts = [dict(status=s, count=row[f's{i}']) for i, s in enumerate(definition.statuses)]
        if definition.nullable_status:
            counts.append(dict(status=None, count=row['unknown']))
        elif row['unknown']:
            raise DataContractError('unexpected_null_status')
        if (type(row['total']) is not int or row['total'] < 0
                or any(type(r['count']) is not int or r['count'] < 0 for r in counts)
                or sum(r['count'] for r in counts) != row['total']):
            raise DataContractError('unexpected_status')
        check_time()
        rows = c.execute(sample, params).mappings().all()
        check_time()
        if not rows:
            raise ScopeDenied
        if any(r['employee_id'] != context.subject_id for r in rows):
            raise DataContractError('invalid_subject')
        return counts, [dict(r) for r in rows if r['id'] is not None]
