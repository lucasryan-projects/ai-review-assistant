"""Opt-in live smoke: from backend run ../.venv/bin/python tests/smoke_text_sql.py.

Uses private root configuration and one model request. Prints no employee records,
questions, proposals, model/endpoint values, credentials or raw errors.
"""
import logging
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text

from app.ai.task_generation import AzureTaskGenerator
from app.ai.text_sql_config import TextSqlSettings, TextSqlConfigurationError
from app.ai.text_sql_node import TextSqlNode, TextSqlContext
from app.config import Settings, ConfigurationError
from app.database import Database, DatabaseUnavailable
from app.services.access import Actor


def main():
    logging.disable(logging.CRITICAL)
    database = None
    try:
        model_settings = TextSqlSettings.from_environment()
        database = Database(Settings.from_environment())
        with database.read() as conn:
            catalog = conn.execute(text("""SELECT table_name,column_name,data_type,is_nullable
FROM information_schema.columns WHERE table_schema='public' AND
((table_name='project_tasks' AND column_name IN
('task_id','employee_id','title','task_status','created_date','complete_date')) OR
(table_name='employees' AND column_name IN ('employee_id','supervisor_id','employment_status')))""")).mappings().all()
            expected = {
                ('project_tasks','task_id'):('integer','NO'),
                ('project_tasks','employee_id'):('integer','YES'),
                ('project_tasks','title'):('text','NO'),
                ('project_tasks','task_status'):('text','NO'),
                ('project_tasks','created_date'):('date','NO'),
                ('project_tasks','complete_date'):('date','YES'),
                ('employees','employee_id'):('integer','NO'),
                ('employees','supervisor_id'):('integer','NO'),
                ('employees','employment_status'):('text','NO'),
            }
            catalog_matches = {(r['table_name'],r['column_name']):(r['data_type'],r['is_nullable'])
                               for r in catalog} == expected
            print('selected_catalog_matches:', catalog_matches)
            if not catalog_matches:
                return 1
            session = conn.execute(text("""SELECT current_setting('transaction_read_only') AS read_only,
current_setting('statement_timeout') AS statement_timeout,
current_setting('lock_timeout') AS lock_timeout""")).mappings().one()
            print('session_settings:',dict(session))
            privileges = conn.execute(text("""SELECT
has_table_privilege(current_user,'public.project_tasks','SELECT') AS task_select,
has_table_privilege(current_user,'public.project_tasks','INSERT,UPDATE,DELETE,TRUNCATE') AS task_write,
has_table_privilege(current_user,'public.employees','SELECT') AS employee_select,
has_table_privilege(current_user,'public.employees','INSERT,UPDATE,DELETE,TRUNCATE') AS employee_write""")).mappings().one()
            print('account_privilege_flags:',dict(privileges))
            subject = conn.execute(text("""SELECT e.employee_id FROM public.employees e
WHERE e.supervisor_id=:actor_id AND e.employee_id<>:actor_id
AND e.employment_status IN ('Active','Leave')
AND EXISTS (SELECT 1 FROM public.employees a WHERE a.employee_id=:actor_id AND a.employment_status='Active')
AND EXISTS (SELECT 1 FROM public.project_tasks t WHERE t.employee_id=e.employee_id AND t.task_status='Complete')
ORDER BY e.employee_id LIMIT 1"""),{'actor_id':60}).scalar_one_or_none()
        if subject is None:
            print('smoke_status: no_eligible_nonempty_subject')
            return 1
        context=TextSqlContext(Actor(60,'manager'),subject,frozenset({'project_tasks'}))
        result=TextSqlNode(database,AzureTaskGenerator(model_settings)).execute(
            context,'Show the most recently completed task records with status Complete.')
        print('node_status:',result.status,'row_count:',len(result.rows),'coverage:',result.coverage,
              'gap:',result.gap)
        if result.status!='success' or result.proposal is None:
            return 1
        # Independently specify the expected selection; do not use model-generated
        # filters or the production compiler to build the comparison query.
        proposal_matches=(result.proposal.status=='Complete' and result.proposal.completed_from is None
                          and result.proposal.completed_through is None
                          and result.proposal.order=='latest_completed')
        with database.read() as conn:
            rows=conn.execute(text("""SELECT t.task_id AS id,left(t.title,180) AS label,
left(t.task_status,32) AS status,t.complete_date AS date
FROM public.project_tasks t JOIN public.employees e ON e.employee_id=t.employee_id
WHERE e.employee_id=:subject_id AND e.supervisor_id=:actor_id AND e.employee_id<>:actor_id
AND e.employment_status IN ('Active','Leave') AND t.task_status='Complete'
AND EXISTS (SELECT 1 FROM public.employees a WHERE a.employee_id=:actor_id AND a.employment_status='Active')
ORDER BY t.complete_date DESC NULLS LAST,t.task_id DESC LIMIT 9"""),
                              {'actor_id':60,'subject_id':subject}).mappings().all()
        matches=([(r.key,r.label,r.status,r.date) for r in result.rows]
                 ==[(r['id'],r['label'],r['status'],r['date']) for r in rows[:8]])
        coverage_matches=result.coverage==('partial' if len(rows)>8 else 'complete' if rows else 'empty')
        print('proposal_matches_question:',proposal_matches,'rows_match_independent_query:',matches,
              'coverage_matches:',coverage_matches)
        denied=TextSqlNode(database,AzureTaskGenerator(model_settings)).execute(
            TextSqlContext(Actor(60,'manager'),60,frozenset({'project_tasks'})), 'Show tasks')
        print('self_denied:',denied.status=='denied' and not denied.rows)
        return 0 if proposal_matches and matches and coverage_matches and denied.status=='denied' else 1
    except (TextSqlConfigurationError,ConfigurationError):
        print('smoke_status: configuration_invalid (sanitized)')
        return 1
    except DatabaseUnavailable:
        print('smoke_status: database_unavailable (sanitized)')
        return 1
    except Exception:
        print('smoke_status: unexpected_failure (sanitized)')
        return 1
    finally:
        if database is not None:
            database.close()


if __name__=='__main__':
    raise SystemExit(main())
