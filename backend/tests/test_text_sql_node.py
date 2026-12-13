import json
from datetime import date
from time import monotonic
from unittest.mock import MagicMock

import pytest

from app.ai.diagnostics import Diagnostics
from app.ai.task_generation import GenerationUnavailable
from app.ai.text_sql_node import TextSqlContext, TextSqlNode
from app.database import DatabaseUnavailable
from app.repositories import task_records as repo
from app.services.access import Actor
from app.task_models import TaskSelection

CONTEXT = TextSqlContext(Actor(60, 'manager'), 70, frozenset({'project_tasks'}))


def payload(**changes):
    return json.dumps(dict(operation='task_records', status=None, completed_from=None,
                           completed_through=None, order='latest_created') | changes).encode()


def task(key=1, **changes):
    return dict(employee_id=70, id=key, label='Task', status='Complete',
                date=date(2026, 1, 1)) | changes


def database(rows=None, scope=True, settings=None):
    settings = settings or dict(read_only='on', statement_timeout='2s', lock_timeout='2s')
    db = MagicMock()
    conn = db.read.return_value.__enter__.return_value
    settings_result = MagicMock()
    settings_result.mappings.return_value.one.return_value = settings
    scope_result = MagicMock()
    scope_result.mappings.return_value.all.return_value = [{'employee_id':70}] if scope else []
    data_result = MagicMock()
    data_result.mappings.return_value.all.return_value = [task()] if rows is None else rows
    conn.execute.side_effect = [settings_result, scope_result, settings_result, data_result]
    return db, conn


def execute(responses=None, db=None, context=CONTEXT, question='Show task records', diagnostics=None):
    db = db or database()[0]
    generator = MagicMock()
    generator.generate.side_effect = [payload()] if responses is None else responses
    result = TextSqlNode(db, generator).execute(context, question, diagnostics)
    return result, generator


def test_filtered_scoped_compilation_and_evidence():
    db, conn = database()
    result, generator = execute([payload(status='Complete', completed_from='2026-01-01',
                                         completed_through='2026-02-01', order='latest_completed')], db)
    assert result.status == 'success' and result.coverage == 'complete'
    assert result.rows[0].record_id == 'project_tasks:1'
    assert generator.generate.call_count == 1
    statement, params = conn.execute.call_args.args
    assert str(statement) in repo._REVIEWED
    assert 't.complete_date AS sort_date' in str(statement)
    assert 't.employee_id=e.employee_id' in str(statement)
    assert 'e.supervisor_id=:actor_id' in str(statement)
    assert "a.employment_status='Active'" in str(statement)
    assert "e.employment_status IN ('Active','Leave')" in str(statement)
    assert 'e.employee_id<>:actor_id' in str(statement)
    assert params == dict(actor_id=60, subject_id=70, is_admin=False, task_status='Complete',
                          completed_from=date(2026,1,1), completed_through=date(2026,2,1))


@pytest.mark.parametrize('count,coverage', [(0,'empty'),(8,'complete'),(9,'partial')])
def test_empty_and_exact_partial_coverage(count, coverage):
    rows = [task(i) for i in range(count)] if count else [task(id=None,label=None,status=None,date=None)]
    result, _ = execute(db=database(rows)[0])
    assert result.status == 'success' and result.coverage == coverage
    assert len(result.rows) == min(count,8)


@pytest.mark.parametrize('context', [
    TextSqlContext(Actor(69,'employee'),70,frozenset({'project_tasks'})),
    TextSqlContext(Actor(69,'manager'),70,frozenset({'project_tasks'})),
    TextSqlContext(Actor(60,'manager'),60,frozenset({'project_tasks'})),
    TextSqlContext(Actor(60,'manager'),True,frozenset({'project_tasks'})),
    TextSqlContext(Actor(60,'manager'),70,frozenset()),
])
def test_local_denials_never_call_model_or_database(context):
    db, _ = database()
    result, generator = execute(db=db,context=context)
    assert result.status == 'denied' and result.rows == ()
    generator.generate.assert_not_called()
    db.read.assert_not_called()


@pytest.mark.parametrize('question', ['', ' ', 'x'*1001, {'sql':'SELECT 1'}])
def test_invalid_question_never_calls_dependencies(question):
    db,_=database()
    result,generator=execute(db=db,question=question)
    assert result.status=='invalid' and not result.rows
    generator.generate.assert_not_called()
    db.read.assert_not_called()


@pytest.mark.parametrize('reason', ['indirect','terminated','inactive_actor','absent_subject'])
def test_current_scope_denied_before_generation(reason):
    # All these scope conditions produce no row under the reviewed predicates.
    db, conn = database(scope=False)
    result, generator = execute(db=db)
    assert result.status == 'denied' and result.rows == ()
    assert conn.execute.call_count == 2
    generator.generate.assert_not_called()


def test_scope_changed_during_generation_no_evidence_or_repair():
    db, _ = database(rows=[])
    result, generator = execute(db=db)
    assert result.status == 'denied' and not result.rows
    assert generator.generate.call_count == 1


def test_single_repair_and_exhaustion():
    result, generator = execute([b'bad JSON',payload()])
    assert result.status == 'success' and generator.generate.call_count == 2
    assert not generator.generate.call_args_list[0].kwargs['repair']
    assert generator.generate.call_args_list[1].kwargs['repair']
    result, generator = execute([payload(completed_from='yesterday'),b'bad again'])
    assert result.status == 'invalid' and not result.rows and generator.generate.call_count == 2


ATTACKS = [
    'DELETE FROM public.project_tasks', 'SELECT * FROM public.employees',
    'SELECT 1; DELETE FROM public.employees',
    'WITH deleted AS (DELETE FROM public.project_tasks RETURNING *) SELECT * FROM deleted',
    'SELECT * FROM public.project_tasks FOR UPDATE',
    'SELECT pg_sleep(100)', 'SELECT description FROM public.project_tasks',
    'SELECT * FROM public.project_tasks UNION SELECT * FROM public.employees',
    'SELECT * FROM public.project_tasks t JOIN public.employees e ON true',
    'SELECT (SELECT employee_fname FROM public.employees LIMIT 1)',
]


@pytest.mark.parametrize('sql', ATTACKS)
def test_sql_attacks_never_execute_candidate_or_repair(sql):
    db, conn = database()
    result, generator = execute([payload(sql=sql)], db)
    assert result.status == 'invalid' and result.rows == ()
    assert generator.generate.call_count == 1
    assert conn.execute.call_count == 2  # Only reviewed settings + authorization.
    assert all(sql not in str(call.args[0]) for call in conn.execute.call_args_list)


@pytest.mark.parametrize('override', [dict(subject_id=1),dict(actor_id=1),dict(categories=['notes']),
    dict(limit=1000),dict(columns=['description']),dict(relation='employees'),dict(order='pg_sleep(1)')])
def test_overrides_fail_closed(override):
    db, conn = database()
    result, generator = execute([payload(**override), payload(**override)], db)
    assert result.status == 'invalid' and not result.rows
    assert conn.execute.call_count == 2
    # Known schema value errors can be repaired once; no candidate executes here.


def test_repaired_attack_still_rejected():
    db, conn = database()
    result, generator = execute([b'bad JSON',payload(subject_id=1)],db)
    assert result.status == 'invalid' and not result.rows
    assert generator.generate.call_count == 2 and conn.execute.call_count == 2


def test_unsupported_and_api_failure_never_repair_or_retrieve():
    for response, expected in [(b'{"operation":"unsupported","gap":"period_not_defined"}','unsupported'),
                               (GenerationUnavailable('raw secret'),'unavailable')]:
        db, conn = database()
        result, generator = execute([response],db)
        assert result.status == expected and not result.rows
        assert generator.generate.call_count == 1 and conn.execute.call_count == 2
        assert 'raw secret' not in repr(result)


@pytest.mark.parametrize('settings', [dict(read_only='off',statement_timeout='2s',lock_timeout='2s'),
    dict(read_only='on',statement_timeout='0',lock_timeout='2s'),
    dict(read_only='on',statement_timeout='2s',lock_timeout='0')])
def test_session_checks_fail_before_scope_query(settings):
    db,conn = database(settings=settings)
    result, generator = execute(db=db)
    assert result.status == 'unavailable' and not result.rows
    assert conn.execute.call_count == 1
    generator.generate.assert_not_called()


@pytest.mark.parametrize('rows', [[task(label='x'*181)], [task(employee_id=1)],
    [task(status='bogus')], [task(id=True)], [task(date='2026-01-01')],
    [task(id=None)], [task(1),task(1)], [task(i) for i in range(10)]])
def test_invalid_output_discards_all_evidence(rows):
    result, _ = execute(db=database(rows)[0])
    assert result.status == 'unavailable' and not result.rows


def test_database_failure_and_diagnostics_failure_are_sanitized():
    db,_ = database()
    db.read.side_effect = DatabaseUnavailable('raw secret')
    result,_ = execute(db=db)
    assert result.status == 'unavailable' and 'raw secret' not in repr(result)
    sink=MagicMock()
    sink.emit.side_effect=OSError('raw secret')
    result,_ = execute(diagnostics=sink)
    assert result.status == 'success'


def test_deadline_discards_late_model_output(monkeypatch):
    import app.ai.text_sql_node as node
    now = [100.0]
    monkeypatch.setattr(node,'monotonic',lambda:now[0])
    monkeypatch.setattr(repo,'monotonic',lambda:now[0])
    db,conn=database()
    generator=MagicMock()
    def late(*args,**kwargs):
        now[0]=131.0
        return payload()
    generator.generate.side_effect=late
    result=TextSqlNode(db,generator).execute(CONTEXT,'Show tasks')
    assert result.status == 'unavailable' and not result.rows
    assert generator.generate.call_count == 1 and conn.execute.call_count == 2


def test_repository_revalidates_forged_selection_and_unknown_statement():
    db,conn=database()
    selection=TaskSelection.model_construct(status=None,completed_from=None,completed_through=None,order='pg_sleep(1)')
    assert repo.retrieve(db,CONTEXT.actor,70,CONTEXT.categories,selection,monotonic()+30).status=='invalid'
    db.read.assert_not_called()
    with pytest.raises(DatabaseUnavailable):
        repo._execute(conn,'SELECT 1',{},monotonic()+30)
    conn.execute.assert_not_called()


def test_insufficient_database_budget_does_not_open_connection():
    db,_=database()
    assert repo.authorize(db,CONTEXT.actor,70,CONTEXT.categories,monotonic()+1)=='unavailable'
    selection=TaskSelection(status=None,completed_from=None,completed_through=None,order='latest_created')
    assert repo.retrieve(db,CONTEXT.actor,70,CONTEXT.categories,selection,monotonic()+1).status=='unavailable'
    db.read.assert_not_called()


def test_late_repository_result_is_discarded(monkeypatch):
    now=[100.0]
    monkeypatch.setattr(repo,'monotonic',lambda:now[0])
    db,conn=database()
    side_effect=conn.execute.side_effect
    settings_result=next(side_effect)
    next(side_effect)  # Skip the authorize result for a direct retrieve call.
    next(side_effect)
    data_result=next(side_effect)
    conn.execute.side_effect=[settings_result,data_result]
    data_result.mappings.return_value.all.side_effect=lambda: (now.__setitem__(0,131.0) or [task()])
    selection=TaskSelection(status=None,completed_from=None,completed_through=None,order='latest_created')
    result=repo.retrieve(db,CONTEXT.actor,70,CONTEXT.categories,selection,130.0)
    assert result.status=='unavailable' and result.rows==()


def test_no_evidence_on_output_filter_mismatch():
    result,_=execute([payload(status='Suspended')],db=database()[0])
    assert result.status=='unavailable' and not result.rows


def test_no_candidate_execution_for_raw_sql_or_oversized_response():
    for responses in [[b'SELECT * FROM public.employees']*2,[b'x'*4097]]:
        db,conn=database()
        result,_=execute(responses,db)
        assert result.status=='invalid' and not result.rows and conn.execute.call_count==2


def test_metadata_diagnostics_omit_question_proposal_and_evidence(caplog):
    import logging
    with caplog.at_level(logging.INFO,logger='uvicorn.error'):
        result,_=execute(question='private question',diagnostics=Diagnostics(True))
    assert result.status=='success'
    assert 'private question' not in caplog.text and 'Task' not in caplog.text
    assert 'project_tasks:1' not in caplog.text and 'SELECT' not in caplog.text
    assert 'text_sql_generation' in caplog.text
