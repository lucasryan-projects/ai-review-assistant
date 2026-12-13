"""Read-only workspace smoke check. The optional live question uses Azure."""
import argparse

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.config import ConfigurationError, Settings
from app.main import create_app
from app.services.access import PERSONAS


RECORD_TABLES = {
    'goals': ('employee_goals', 'goal_id'),
    'tasks': ('project_tasks', 'task_id'),
    'training': ('employee_training', 'training_id'),
    'reviews': ('performance_reviews', 'review_id'),
    'self_assessments': ('self_assessments', 'assessment_id'),
}


def expect(response, status, operation):
    assert response.status_code == status, f'{operation}: expected {status}, received {response.status_code}'
    return response


def headers(employee_id):
    return {'X-Demo-Employee-Id': str(employee_id)}


def check_workspace(app, client, live_conversation):
    manager = next(employee_id for employee_id, role in PERSONAS.items() if role == 'manager')
    employee = next(employee_id for employee_id, role in PERSONAS.items() if role == 'employee')
    admin = next(employee_id for employee_id, role in PERSONAS.items() if role == 'hr_admin')
    actor = headers(manager)
    expect(client.get('/health/db'), 200, 'read-only database connectivity')
    expect(client.get('/demo/me', headers=actor), 200, 'manager persona')
    reports = expect(client.get('/manager/reports', headers=actor), 200, 'manager reports').json()['reports']
    assert reports, 'Manager persona has no eligible reports'
    subject = reports[0]['employee_id']
    base = f'/manager/reports/{subject}'

    for suffix in ('overview', 'record', 'engagement'):
        response = expect(client.get(f'{base}/{suffix}', headers=actor), 200, suffix)
        assert response.headers['cache-control'] == 'no-store', f'{suffix}: expected no-store'
    records = expect(client.get(f'{base}/record', headers=actor), 200, 'record bundle').json()
    engagement = expect(client.get(f'{base}/engagement', headers=actor), 200, 'employee engagement').json()
    with app.state.database.read() as connection:
        assert connection.execute(text('SHOW transaction_read_only')).scalar_one() == 'on'
        for category, (table, primary_key) in RECORD_TABLES.items():
            count = connection.execute(text(f'SELECT count(*) FROM public.{table} WHERE employee_id=:id'),
                                       {'id': subject}).scalar_one()
            sample = [record for record in records['records'] if record['category'] == category]
            assert records['counts'][category] == count, f'{category}: incorrect record total'
            assert len(sample) == min(count, 200), f'{category}: incorrect sample size'
            for record in sample:
                source_table, key = record['record_id'].split(':')
                assert source_table == table, f'{category}: incorrect source table'
                owner = connection.execute(
                    text(f'SELECT employee_id FROM public.{table} WHERE {primary_key}=:key'),
                    {'key': int(key)},
                ).scalar_one()
                assert owner == subject, f'{category}: source outside selected employee'
        other = connection.execute(text(
            'SELECT employee_id FROM public.employees '
            'WHERE supervisor_id<>:manager AND employee_id<>:manager ORDER BY employee_id LIMIT 1'
        ), {'manager': manager}).scalar_one_or_none()
        assert other is not None, 'Cannot verify out-of-scope access without another employee'
        for result in engagement['results']:
            for item in result['items']:
                row = connection.execute(text(
                    'SELECT mean_score, is_suppressed FROM public.q12_results '
                    'WHERE group_id=:group_id AND survey_id=:survey_id AND question_id=:question_id'
                ), {'group_id': result['group_id'], 'survey_id': result['survey_id'],
                    'question_id': item['question_id']}).one()
                assert row.mean_score == item['mean_score'] and row.is_suppressed == item['is_suppressed']

    for suffix in ('record', 'engagement'):
        for denied in (manager, other):
            expect(client.get(f'/manager/reports/{denied}/{suffix}', headers=actor), 404, f'{suffix} scope')
        expect(client.get(f'{base}/{suffix}', headers=headers(employee)), 403, f'{suffix} employee role')
        expect(client.get(f'{base}/{suffix}', headers=headers(admin)), 200, f'{suffix} admin role')

    question = {'question': 'Summarize recorded training completion.', 'q12_context': False}
    expect(client.post(f'/manager/reports/{other}/conversation', headers=actor, json=question),
           404, 'conversation scope')
    print('PASS: workspace data, read-only transactions, source membership and role/scope checks.')

    if live_conversation:
        answer = expect(client.post(f'{base}/conversation', headers=actor, json=question),
                        200, 'live integrated conversation').json()
        assert answer.get('schema_version') == 'orchestration.v1', 'Expected the integrated response schema'
        assert answer.get('model_calls', 0) > 0, 'Expected a live model call'
        print('PASS: live integrated conversation.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live-conversation', action='store_true',
                        help='Send one authorized review question to the configured Azure deployment.')
    args = parser.parse_args()
    try:
        settings = Settings.from_environment().model_copy(update={
            'demo_identity_enabled': True,
            'demo_diagnostics': False,
            'save_agent_logs': False,
            'orchestration_alpha': True,
        })
    except ConfigurationError as error:
        parser.exit(1, f'Workspace check could not start: {error}\n')
    app = create_app(settings)
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            check_workspace(app, client, args.live_conversation)
    except AssertionError as error:
        parser.exit(1, f'Workspace check failed: {error or "database evidence differs from the API"}\n')


if __name__ == '__main__':
    main()
