"""Explicit opt-in live read-only smoke. Prints counts/flags only; no model call."""
import logging
from pathlib import Path
import re
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy import text
from app.ai.evidence_search import EvidenceSearchNode, SearchContext, SearchArgs
from app.config import Settings, ConfigurationError
from app.database import Database, DatabaseUnavailable
from app.services.access import Actor
from app.source_registry import NARRATIVE_REGISTRY


def main():
    logging.disable(logging.CRITICAL)
    database = None
    try:
        database = Database(Settings.from_environment())
        with database.read() as conn:
            catalog = conn.execute(text("""SELECT table_name,column_name,data_type,is_nullable
FROM information_schema.columns WHERE table_schema='public'
AND table_name IN ('performance_reviews','self_assessments','feedback_survey_data','manager_notes')""")).mappings().all()
            actual = {(r['table_name'], r['column_name']): (r['data_type'], r['is_nullable']) for r in catalog}
            expected = {}
            for category, m in NARRATIVE_REGISTRY.items():
                expected[category, m.primary_key] = ('integer', 'NO')
                expected[category, m.employee_column] = ('integer', 'NO')
                for f in m.fields:
                    expected[category, f] = ('text', 'NO' if f == 'observation_text' else 'YES')
                for f in m.metadata:
                    expected[category, f] = ('text' if f.endswith('period') else 'timestamp without time zone',
                        'YES' if f in ('observed_date', 'feedback_period') else 'NO')
                pk = conn.execute(text("""SELECT a.attname FROM pg_catalog.pg_index i
JOIN pg_catalog.pg_attribute a ON a.attrelid=i.indrelid AND a.attnum=ANY(i.indkey)
WHERE i.indrelid=CAST(:table_name AS regclass) AND i.indisprimary"""),
                    {'table_name': 'public.' + category}).scalars().all()
                assert pk == [m.primary_key]
            assert all(actual.get(k) == v for k, v in expected.items())
            print('catalog_columns_verified:', len(expected), 'primary_keys_verified:', 4)
            settings = conn.execute(text("""SELECT current_setting('transaction_read_only'),
current_setting('statement_timeout'),current_setting('lock_timeout')""")).one()
            assert tuple(settings) == ('on', '2s', '2s')
            print('read_only_and_timeouts_verified:', True)
        node = EvidenceSearchNode(database)
        subjects, populated = set(), 0
        for category, m in NARRATIVE_REGISTRY.items():
            # Independent scope/query: select one known nonblank source field under
            # the documented primary-key sample; prefix bounded in the database.
            found = None
            with database.read() as conn:
                for f in m.fields:
                    sql = f'''SELECT e.employee_id,t.{m.primary_key} AS id,
left(t.{f},4000) AS narrative FROM public.employees e
JOIN public.{category} t ON t.{m.employee_column}=e.employee_id
WHERE e.supervisor_id=:actor AND e.employee_id<>:actor
AND e.employment_status IN ('Active','Leave')
AND EXISTS (SELECT 1 FROM public.employees a WHERE a.employee_id=:actor AND a.employment_status='Active')
AND t.{m.primary_key} IN (SELECT s.{m.primary_key} FROM public.{category} s
 WHERE s.{m.employee_column}=e.employee_id ORDER BY s.{m.primary_key} LIMIT 40)
AND length(trim(t.{f}))>0 ORDER BY e.employee_id,t.{m.primary_key} LIMIT 1'''
                    row = conn.execute(text(sql), {'actor': 60}).mappings().first()
                    if row and re.findall(r'[^\W_]+', row['narrative'][:500].casefold()):
                        found = row
                        query = re.findall(r'[^\W_]+', row['narrative'][:500].casefold())[0][:500]
                        break
            if found is None:
                print(category, 'no_eligible_tokenizable_population_in_window')
                continue
            subjects.add(found['employee_id'])
            context = SearchContext(Actor(60, 'manager'), found['employee_id'], frozenset(NARRATIVE_REGISTRY))
            result = node.execute(context, SearchArgs(query, (category,)))
            assert result.status == 'success' and result.passages
            with database.read() as conn:
                for p in result.passages:
                    r = p.reference
                    sql = f'''SELECT substring(t.{r.field} FROM :start FOR :length) AS passage,
{', '.join('t.' + f for f in m.metadata)}
FROM public.{category} t JOIN public.employees e ON e.employee_id=t.{m.employee_column}
WHERE t.{m.primary_key}=:key AND e.employee_id=:subject AND e.supervisor_id=:actor
AND e.employee_id<>:actor AND e.employment_status IN ('Active','Leave')
AND EXISTS (SELECT 1 FROM public.employees a WHERE a.employee_id=:actor AND a.employment_status='Active')'''
                    check = conn.execute(text(sql), dict(start=r.start+1, length=r.end-r.start,
                        key=r.key, subject=context.subject_id, actor=60)).mappings().one()
                    assert check['passage'] == p.text
                    assert all(check[f] == value for f, value in r.metadata)
                    assert query.casefold() in p.text.casefold()
            repeated = node.execute(context, SearchArgs(query, (category,)))
            assert repeated == result
            together = node.execute(context, SearchArgs(query))
            assert together.status == 'success' and len(together.coverage) == 4
            populated += 1
            print(category, 'verified_passages:', len(result.passages), 'coverage:', result.completeness)
        for subject in subjects:
            denied = node.execute(SearchContext(Actor(69, 'employee'), subject,
                frozenset(NARRATIVE_REGISTRY)), SearchArgs('work'))
            assert denied.status == 'denied' and not denied.passages
        for subject in (60, 2147483647):
            denied = node.execute(SearchContext(Actor(60, 'manager'), subject,
                frozenset(NARRATIVE_REGISTRY)), SearchArgs('work'))
            assert denied.status == 'denied' and not denied.passages
        print('populated_categories_verified:', populated, 'denied_scope_verified:', True)
        return 0 if populated == 4 else 2
    except (ConfigurationError, DatabaseUnavailable):
        print('smoke_status: unavailable')
        return 1
    except Exception:
        print('smoke_status: verification_failed')
        return 1
    finally:
        if database:
            database.close()


if __name__ == '__main__':
    raise SystemExit(main())
