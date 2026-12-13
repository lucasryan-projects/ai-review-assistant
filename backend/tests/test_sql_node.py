from datetime import date
from unittest.mock import MagicMock

import pytest

from app.ai.diagnostics import Diagnostics
from app.ai.sql_node import _TASK_QUERY, _verified_query, execute_task_evidence
from app.database import DatabaseUnavailable
from app.services.access import Actor


def run(db, actor=Actor(60, 'manager'), subject=69, operation='task_evidence', params=None):
    return execute_task_evidence(db, actor, subject, operation, {} if params is None else params, Diagnostics(False))


def database(rows, mode='on'):
    db = MagicMock()
    connection = db.read.return_value.__enter__.return_value
    connection.execute.side_effect = [MagicMock(scalar_one=lambda: mode),
                                      MagicMock(mappings=lambda: MagicMock(all=lambda: rows))]
    return db, connection


def row(key=1):
    return dict(employee_id=69, id=key, label='Task', status='Complete', date=date(2026, 1, 1))


def test_reviewed_query_and_scoped_execution():
    assert _verified_query(_TASK_QUERY)
    for query in ['DELETE FROM public.employees', _TASK_QUERY + '; DELETE FROM public.employees', 'SELECT 1']:
        assert not _verified_query(query)
    db, conn = database([row()])
    result = run(db)
    assert result.status == 'success' and result.rows[0].record_id == 'project_tasks:1'
    assert not result.truncated
    statement, arguments = conn.execute.call_args.args
    assert str(statement) == _TASK_QUERY
    assert arguments == {'subject_id': 69, 'actor_id': 60, 'is_admin': False}
    assert 'e.supervisor_id=:actor_id' in str(statement)
    assert "a.employment_status='Active'" in str(statement)


def test_empty_denied_and_bounds():
    db, _ = database([dict(id=None)])
    assert run(db).status == 'success' and run(database([dict(id=None)])[0]).rows == ()
    assert run(database([])[0]).status == 'denied'
    result = run(database([row(i) for i in range(8)])[0])
    assert len(result.rows) == 8 and result.truncated


@pytest.mark.parametrize('kwargs,status', [
    ({'operation': 'unknown'}, 'denied'), ({'params': {'subject_id': 1}}, 'invalid_input'),
    ({'subject': True}, 'invalid_input'), ({'actor': Actor(69, 'employee')}, 'denied'),
    ({'actor': Actor(69, 'manager')}, 'denied'),
])
def test_invalid_requests_never_query(kwargs, status):
    db = MagicMock()
    assert run(db, **kwargs).status == status
    db.read.assert_not_called()


def test_read_only_off_and_database_failure():
    db, conn = database([], 'off')
    assert run(db).status == 'unavailable'
    assert conn.execute.call_count == 1
    db = MagicMock()
    db.read.side_effect = DatabaseUnavailable('secret')
    result = run(db)
    assert result.status == 'unavailable' and result.rows == ()


def test_unreviewed_query_fails_closed(monkeypatch):
    import app.ai.sql_node as node
    monkeypatch.setattr(node, '_TASK_QUERY', 'DELETE FROM public.employees')
    db = MagicMock()
    assert run(db).status == 'unavailable'
    db.read.assert_not_called()


def test_diagnostics_sink_failure_does_not_break_result(monkeypatch):
    import logging
    monkeypatch.setattr(logging.getLogger('uvicorn.error'), 'info', MagicMock(side_effect=OSError('secret')))
    db, _ = database([row()])
    result = execute_task_evidence(db, Actor(60, 'manager'), 69, 'task_evidence', {}, Diagnostics(True))
    assert result.status == 'success'
