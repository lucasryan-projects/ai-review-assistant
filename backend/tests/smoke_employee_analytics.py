"""Opt-in read-only live verification; sanitized flags/counts only, no model calls."""
import logging
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy import text
from app.config import Settings, ConfigurationError
from app.database import Database, DatabaseUnavailable
from app.ai.employee_analytics import EmployeeAnalyticsNode, AnalyticsContext, AnalyticsArgs
from app.services.access import Actor
from app.services.analytics import DEFINITIONS


def main():
    logging.disable(logging.CRITICAL)
    database = None
    try:
        database = Database(Settings.from_environment())
        with database.read() as c:
            rows=c.execute(text("""SELECT column_name,data_type,is_nullable FROM information_schema.columns
WHERE table_schema='public' AND table_name='employee_goals'""")).all()
            actual={name:(kind,nullable) for name,kind,nullable in rows}
            expected={'goal_id':('integer','NO'), 'employee_id':('integer','NO'),
                'goal_description':('text','NO'), 'complete_status':('text','YES'),
                'start_date':('timestamp without time zone','YES'),
                'end_date':('timestamp without time zone','YES'), 'complete_desc':('text','YES')}
            assert actual == expected
            constraints=c.execute(text("""SELECT contype, pg_get_constraintdef(oid) AS definition
FROM pg_catalog.pg_constraint WHERE conrelid='public.employee_goals'::regclass""")).all()
            assert any(kind=='p' and definition=='PRIMARY KEY (goal_id)' for kind,definition in constraints)
            assert any(kind=='f' and 'FOREIGN KEY (employee_id) REFERENCES employees(employee_id)' == definition
                       for kind,definition in constraints)
            checks=[definition for kind,definition in constraints if kind=='c']
            assert len(checks)==1 and 'complete_status' in checks[0]
            import re
            assert re.findall("'([^']*)'",checks[0]) == ['Not Started','In Progress','Completed','Cancelled']
            assert tuple(c.execute(text("""SELECT current_setting('transaction_read_only'),
current_setting('statement_timeout'),current_setting('lock_timeout')""")).one()) == ('on','2s','2s')
            subjects=c.execute(text("""SELECT e.employee_id FROM public.employees e
WHERE e.supervisor_id=:actor AND e.employee_id<>:actor AND e.employment_status IN ('Active','Leave')
AND EXISTS (SELECT 1 FROM public.employees a WHERE a.employee_id=:actor AND a.employment_status='Active')
ORDER BY e.employee_id LIMIT 50"""),{'actor':60}).scalars().all()
        print('goal_catalog_and_read_only_settings_verified:',True)
        node=EmployeeAnalyticsNode(database)
        populated=set()
        empty=0
        for subject in subjects:
            context=AnalyticsContext(Actor(60,'manager'),subject,frozenset(d.table for d in DEFINITIONS.values()))
            for op,d in DEFINITIONS.items():
                result=node.execute(context,AnalyticsArgs(op))
                assert result.status=='success'
                # Independently scoped status population and deterministic sample.
                scope=""" e.employee_id=:subject AND e.supervisor_id=:actor AND e.employee_id<>:actor
AND e.employment_status IN ('Active','Leave') AND EXISTS
(SELECT 1 FROM public.employees a WHERE a.employee_id=:actor AND a.employment_status='Active')"""
                with database.read() as c:
                    params={'subject':subject,'actor':60}
                    counts=dict(c.execute(text(f'''SELECT r.{d.status},count(*) FROM public.{d.table} r
JOIN public.employees e ON e.employee_id=r.employee_id WHERE {scope} GROUP BY r.{d.status}'''),params).all())
                    sample=c.execute(text(f'''SELECT r.{d.key} AS id,left(r.{d.label},180) AS label,
r.{d.status} AS status,{', '.join('r.'+f for f in d.dates)} FROM public.{d.table} r
JOIN public.employees e ON e.employee_id=r.employee_id WHERE {scope}
ORDER BY r.{d.ordering} DESC,r.{d.key} DESC LIMIT 8'''),params).mappings().all()
                m=result.metric
                assert m.total==sum(counts.values())
                assert {s:n for s,n in m.statuses if n} == {s:n for s,n in counts.items() if n}
                den=sum(n for s,n in counts.items() if s is not None and s!=d.excluded)
                num=counts.get(d.completed,0)
                assert (m.completed,m.denominator,m.excluded,m.unknown)==(num,den,counts.get(d.excluded,0),counts.get(None,0))
                assert m.completion_pct == (round(num/den*100,1) if den else None)
                expected={r['id']:(r['label'],r['status'],tuple((f,r[f]) for f in d.dates)) for r in sample}
                assert {r.key:(r.label,r.status,r.metadata) for r in result.sources}==expected
                assert result.sample_truncated == (m.total>8)
                if m.total: populated.add(op)
                else: empty+=1
        for subject in (60,2147483647):
            for op in DEFINITIONS:
                r=node.execute(AnalyticsContext(Actor(60,'manager'),subject,
                    frozenset(d.table for d in DEFINITIONS.values())),AnalyticsArgs(op))
                assert r.status=='denied' and r.metric is None and not r.sources
        print('subjects_verified:',len(subjects),'populated_operations_verified:',len(populated),
              'empty_populations_verified:',empty,'denied_scope_verified:',True)
        for op in DEFINITIONS:
            print(op,'live_population_verified:',op in populated)
        return 0 if len(populated)==3 else 2
    except ConfigurationError:
        print('smoke_status: configuration_unavailable')
        return 1
    except DatabaseUnavailable:
        print('smoke_status: database_unavailable')
        return 1
    except Exception:
        print('smoke_status: verification_failed')
        return 1
    finally:
        if database: database.close()


if __name__=='__main__':
    raise SystemExit(main())
