"""Inspect a live task-record query from proposal through scoped retrieval.

This command deliberately displays the validated proposal and SQL/parameters on
the terminal. These are not diagnostic events; no database/model credentials or
record contents are displayed. There is no public SQL endpoint or new executor.
"""
import argparse
import json
import logging

from pydantic import ValidationError
from sqlalchemy import text

from ..config import Settings, ConfigurationError
from ..database import Database, DatabaseUnavailable
from ..repositories.task_records import compile_task_query
from ..services.access import Actor
from ..task_models import TaskSelection
from .task_generation import AzureTaskGenerator
from .task_proposal import Question
from .text_sql_config import TextSqlSettings, TextSqlConfigurationError
from .text_sql_node import TextSqlContext, TextSqlNode

# Fixed read-only example-subject selection, separate from model inputs. The node
# reauthorizes the chosen subject; selection itself is never an access grant.
_EXAMPLE_SUBJECT = '''SELECT e.employee_id FROM public.employees e
WHERE e.supervisor_id=:actor_id AND e.employee_id<>:actor_id
 AND e.employment_status IN ('Active','Leave')
 AND EXISTS (SELECT 1 FROM public.employees a WHERE a.employee_id=:actor_id
 AND a.employment_status='Active')
 AND EXISTS (SELECT 1 FROM public.project_tasks t WHERE t.employee_id=e.employee_id)
ORDER BY e.employee_id LIMIT 1'''


class _VisibleGenerator:
    """Count real adapter invocations without logging its private configuration."""
    def __init__(self, delegate):
        self.delegate = delegate
        self.calls = 0

    def generate(self, question, *, repair, timeout):
        self.calls += 1
        print('Calling configured Azure LLM' + (' (repair)...' if repair else '...'), flush=True)
        payload = self.delegate.generate(question, repair=repair, timeout=timeout)
        print('Model response received.', flush=True)
        return payload


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--question', '-q', help='Question; prompts when omitted.')
    parser.add_argument('--subject-id', type=int,
                        help='Current direct report of demo manager 60; otherwise selects an eligible example.')
    args = parser.parse_args(argv)
    try:
        question = args.question if args.question is not None else input('Task-record question: ')
        Question(question=question)
    except (EOFError, KeyboardInterrupt):
        print('\nCancelled.')
        return 1
    except ValidationError:
        print('Enter a nonblank question of at most 1000 characters.')
        return 1
    database = None
    previous_logging = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        generator = _VisibleGenerator(AzureTaskGenerator(TextSqlSettings.from_environment()))
        database = Database(Settings.from_environment())
        subject_id = args.subject_id
        if subject_id is None:
            with database.read() as connection:
                subject_id = connection.execute(text(_EXAMPLE_SUBJECT),
                                                {'actor_id': 60}).scalar_one_or_none()
            if subject_id is None:
                print('No eligible direct report with task records is available for inspection.')
                return 1
        context = TextSqlContext(Actor(60, 'manager'), subject_id, frozenset({'project_tasks'}))
        print('Using a live Azure model and the existing database; demo manager: 60; subject:', subject_id)
        result = TextSqlNode(database, generator).execute(context, question)
        print('Model calls:', generator.calls)
        print('Outcome:', result.status, '| rows:', len(result.rows), '| coverage:', result.coverage,
              '| gap:', result.gap)
        if result.status == 'unsupported':
            print('This question is outside the current task-record slice. No evidence query was executed.')
            return 0
        if result.status != 'success' or result.proposal is None:
            print('No successful retrieval. Check the outcome/gap above; there is no simulated fallback.')
            return 1
        selection = TaskSelection.model_validate(result.proposal.model_dump(exclude={'operation'}))
        compiled = compile_task_query(selection, actor_id=context.actor.employee_id,
                                      subject_id=context.subject_id)
        print('\nValidated LLM proposal:')
        print(result.proposal.model_dump_json(indent=2))
        print('\nEvidence SQL compiled by backend code and executed by the node:')
        print(compiled.sql)
        print('\nBound parameters (values were passed separately from SQL):')
        print(json.dumps(dict(compiled.parameters), default=str, indent=2))
        print('\nThe model chose the filters/order. Backend code supplied SQL structure and employee scope.')
        return 0
    except TextSqlConfigurationError as error:
        print(str(error))
        return 1
    except ConfigurationError:
        print('Database configuration is invalid. Check the private root DATABASE_URL.')
        return 1
    except DatabaseUnavailable:
        print('Database unavailable. Check the configured connection or tunnel.')
        return 1
    finally:
        if database is not None:
            database.close()
        logging.disable(previous_logging)


if __name__ == '__main__':
    raise SystemExit(main())
