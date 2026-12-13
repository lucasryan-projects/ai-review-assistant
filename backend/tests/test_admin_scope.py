"""TASK-301: exercise server-owned role and SQL scope against employee states."""
import sqlite3

import pytest

from app.repositories.demo import SCOPE, scope_params
from app.repositories.narratives import QUERIES, local_allowed
from app.repositories.task_records import local_scope_allowed
from app.services.access import Actor, DemoError, require_manager


@pytest.mark.parametrize('actor,allowed', [
    (Actor(1, 'hr_admin'), True), (Actor(60, 'manager'), True),
    (Actor(69, 'employee'), False), (Actor(60, 'hr_admin'), False),
    (Actor(1, 'manager'), False), (Actor(999, 'hr_admin'), False),
])
def test_server_catalog_controls_role(actor, allowed):
    if allowed:
        require_manager(actor)
    else:
        with pytest.raises(DemoError):
            require_manager(actor)


@pytest.mark.parametrize('actor,subject,expected', [
    (Actor(1, 'hr_admin'), 1, True), (Actor(1, 'hr_admin'), 70, True),
    (Actor(1, 'hr_admin'), 71, True), (Actor(1, 'hr_admin'), 999, False),
    (Actor(60, 'manager'), 70, True), (Actor(60, 'manager'), 71, False),
    (Actor(60, 'manager'), 1, False), (Actor(60, 'manager'), 60, False),
])
def test_repeated_subject_predicate(actor, subject, expected):
    # Exercise the actual predicate with a small in-memory fixture, not corporate data.
    with sqlite3.connect(':memory:') as db:
        db.execute('CREATE TABLE employees(employee_id INTEGER, supervisor_id INTEGER, employment_status TEXT)')
        db.executemany('INSERT INTO employees VALUES (?,?,?)', [
            (1, 1, 'Active'), (60, 1, 'Active'), (70, 60, 'Active'), (71, 70, 'Terminated')])
        params = scope_params(actor, subject)
        sql = SCOPE.replace('public.employees', 'employees').replace('IN :target_statuses', "IN ('Active','Leave')").replace('IN :actor_statuses', "IN ('Active')")
        assert bool(db.execute('SELECT e.employee_id FROM employees e WHERE ' + sql, params).fetchall()) == expected
        if actor.role == 'hr_admin' and subject == 71:
            db.execute("UPDATE employees SET employment_status='Leave' WHERE employee_id=1")
            assert not db.execute('SELECT e.employee_id FROM employees e WHERE ' + sql, params).fetchall()


def test_tool_guards_allow_admin_self_and_deny_spoofing():
    assert local_allowed(Actor(1, 'hr_admin'), 1)
    assert local_scope_allowed(Actor(1, 'hr_admin'), 1, frozenset({'project_tasks'}))
    assert not local_allowed(Actor(60, 'hr_admin'), 1)
    assert not local_scope_allowed(Actor(60, 'hr_admin'), 1, frozenset({'project_tasks'}))
    assert all(':is_admin' in query and "a.employment_status='Active'" in query for query in QUERIES.values())
