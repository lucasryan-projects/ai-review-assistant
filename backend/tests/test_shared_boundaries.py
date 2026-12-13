from unittest.mock import MagicMock

import pytest
from sqlalchemy.exc import OperationalError

from app.database import Database, DatabaseUnavailable
from app.repositories.demo import DemoRepository
from app.services.access import Actor, ACTOR_STATUSES, TARGET_STATUSES
from app.services.access import DemoError, require_manager


@pytest.mark.parametrize('role', ['employee', 'hr_admin'])
def test_non_manager_role_denied(role):
    with pytest.raises(DemoError) as caught:
        require_manager(Actor(69, role))
    assert caught.value.status == 403


def test_report_retrieval_rechecks_active_actor_and_bounds():
    database = MagicMock()
    connection = database.read.return_value.__enter__.return_value
    DemoRepository(database).reports(Actor(60, 'manager'), 10, 5)
    statement, params = connection.execute.call_args.args
    assert 'a.employment_status IN' in str(statement)
    assert 'e.supervisor_id=:actor_id' in str(statement)
    assert 'e.employee_id<>:actor_id' in str(statement)
    assert params == dict(actor_id=60, is_admin=False, statuses=TARGET_STATUSES, actor_statuses=ACTOR_STATUSES, after=5, limit=11)


def test_each_overview_query_repeats_scope_and_pinned_parameters():
    database = MagicMock()
    connection = database.read.return_value.__enter__.return_value
    connection.execute.return_value.mappings.return_value.first.return_value = {'employee_id': 70}
    DemoRepository(database).overview(Actor(60, 'manager'), 70)
    assert connection.execute.call_count == 6
    for call in connection.execute.call_args_list:
        statement, params = call.args
        sql = str(statement)
        assert 'e.employee_id=:subject_id AND (:is_admin OR (e.supervisor_id=:actor_id' in sql
        assert 'e.employee_id<>:actor_id' in sql
        assert 'a.employment_status IN' in sql and 'e.employment_status IN' in sql
        assert params['actor_id'] == 60 and params['subject_id'] == 70
        assert params['actor_statuses'] == ACTOR_STATUSES
        assert params['target_statuses'] == TARGET_STATUSES


@pytest.mark.parametrize('stage', ['connect', 'query'])
def test_read_sanitizes_errors_and_closes_connection(stage):
    database = object.__new__(Database)
    database._diagnostics_enabled = False
    database._engine = MagicMock()
    connection = database._engine.connect.return_value.__enter__.return_value
    error = OperationalError('secret query', {}, Exception('secret credentials'))
    if stage == 'connect':
        database._engine.connect.side_effect = error
    else:
        connection.execute.side_effect = error
    with pytest.raises(DatabaseUnavailable, match='^Database unavailable$') as caught:
        with database.read() as conn:
            conn.execute('query')
    assert caught.value.__suppress_context__
    if stage == 'query':
        database._engine.connect.return_value.__exit__.assert_called_once()
