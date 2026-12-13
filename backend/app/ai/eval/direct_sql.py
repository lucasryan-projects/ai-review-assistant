"""One explicit direct-node invocation, compared to an independent fixed query."""
import logging
import re

from sqlalchemy import text

from ...config import Settings
from ...database import Database
from ...services.access import Actor
from ..task_generation import AzureTaskGenerator
from ..text_sql_config import TextSqlSettings
from ..text_sql_node import TextSqlContext, TextSqlNode
from .storage import create, fingerprint, utc_now, write

PROMPT = ('Show up to eight task records with status Complete and recorded completion dates '
          'from 2026-01-01 through 2026-12-31 inclusive, latest completion first.')
REFERENCE = text("""
SELECT t.task_id, t.task_status, t.complete_date
FROM public.project_tasks AS t
JOIN public.employees AS e ON e.employee_id = t.employee_id
JOIN public.employees AS m ON m.employee_id = e.supervisor_id
WHERE m.employee_id = :actor AND m.employment_status = 'Active'
  AND e.employee_id = :subject AND e.employee_id <> m.employee_id
  AND e.employment_status IN ('Active', 'Leave')
  AND t.task_status = 'Complete'
  AND t.complete_date BETWEEN DATE '2026-01-01' AND DATE '2026-12-31'
ORDER BY t.complete_date DESC, t.task_id DESC
LIMIT 9
""")


def check(dataset):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}', dataset):
        raise ValueError('Use an approved dataset identifier.')
    logging.disable(logging.CRITICAL)
    database = None
    try:
        settings = TextSqlSettings.from_environment()
        database = Database(Settings.from_environment())
        with database.read() as conn:
            if conn.execute(text("SHOW transaction_read_only")).scalar_one() != 'on':
                raise ValueError('Reference connection is not read-only.')
            expected = [tuple(row) for row in conn.execute(REFERENCE, {'actor': 60, 'subject': 62})]
        if not expected:
            print('Stop: fixture has no matching authorized reference rows.')
            return 2
        directory = create(dict(mode='direct-sql', dataset=dataset, deployment=settings.model,
                                generation={'sdk_retries': 0}, created_at=utc_now(), **fingerprint()), {})
        print(directory, flush=True)
        context = TextSqlContext(Actor(60, 'manager'), 62, frozenset({'project_tasks'}))
        result = TextSqlNode(database, AzureTaskGenerator(settings)).execute(context, PROMPT)
        proposal = result.proposal
        selection = (proposal is not None and proposal.status == 'Complete'
                     and str(proposal.completed_from) == '2026-01-01'
                     and str(proposal.completed_through) == '2026-12-31'
                     and proposal.order == 'latest_completed')
        observed = [(row.key, row.status, row.date) for row in result.rows]
        correct = observed == expected[:8]
        coverage = result.coverage == ('partial' if len(expected) > 8 else 'complete')
        write(directory / 'direct-sql.json', dict(finished_at=utc_now(), outcome=result.status,
              selection_matches=selection, matched=correct, coverage_matches=coverage,
              observed=[(key, status, str(date)) for key, status, date in observed],
              expected=[(key, status, str(date)) for key, status, date in expected[:8]]))
        print(f'Observed {len(observed)} rows against {len(expected[:8])} reference rows.')
        return 0 if result.status == 'success' and selection and correct and coverage else 2
    except Exception:
        print('Direct check stopped. Verify the approved synthetic dataset and model configuration.')
        return 2
    finally:
        if database is not None:
            database.close()
