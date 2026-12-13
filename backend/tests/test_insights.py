from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from fastapi.testclient import TestClient

from app.ai.alpha import Scope
from app.ai.task_generation import GenerationUnavailable
from app.insights.q12 import Q12
from app.insights.store import InsightStore
from app.services.access import Actor, DemoError, unavailable
from app.services.workspace import WorkspaceService
from test_demo import fixture_app
from test_workspace import engagement_item

SCOPE = Scope(Actor(60, 'manager'), 7)
URL = '/manager/reports/7/insights/team-q12'


def rows():
    return dict(groups=[dict(group_id=12, group_name='Fixture team', group_type='Team')],
                surveys=[dict(survey_id=5, reporting_period='Fixture wave', start_date='2025-01-01',
                              end_date='2025-01-15')], scope_note='', truncated=False,
                results=[dict(group_id=12, survey_id=5, items=[
                    engagement_item('Q11', 2.34), engagement_item('Q04', 2.34),
                    engagement_item('Q01', 2.344), engagement_item('Q07', None)])])


@pytest.fixture
def store(tmp_path):
    repo = Mock()
    repo.engagement.return_value = rows()
    repo.team_group_ids.return_value = [12]
    return InsightStore(WorkspaceService(repo), tmp_path)


def answer(definition, evidence):
    return evidence.display['finding'] + ' What would meaningful recognition look like on your next project?'


def test_preparation_and_reads(store, monkeypatch):
    provider = Mock(side_effect=answer)
    assert store.read(Q12, SCOPE) is None
    status, artifact = store.prepare(Q12, SCOPE, provider)
    assert status == 'prepared' and artifact.method == 'model'
    assert artifact.evidence.display['finding'] == 'Q04 was tied for the lowest team mean among 3 scored items.'
    assert [ref['question_id'] for ref in artifact.evidence.references] == ['Q04', 'Q11', 'Q01']
    assert store.prepare(Q12, SCOPE, provider) == ('already exists', artifact)
    provider.assert_called_once()
    _, refreshed = store.prepare(Q12, SCOPE, provider, regenerate=True)
    assert refreshed.generated_at >= artifact.generated_at and provider.call_count == 2
    file, = store.directory.glob('*.json')
    original = file.read_bytes()
    for broken in (Mock(return_value='Jessica scored 3.6.'), Mock(side_effect=GenerationUnavailable(reason='model_rate_limited'))):
        with pytest.raises(GenerationUnavailable):
            store.prepare(Q12, SCOPE, broken, regenerate=True)
        assert file.read_bytes() == original
    app, _ = fixture_app()
    app.state.insights = InsightStore(store.workspace, store.directory)
    monkeypatch.setattr('app.insights.generation.AzureSynthesis.__call__', lambda *args: pytest.fail('read called model'))
    with TestClient(app) as client:
        for _ in range(2):
            response = client.get(URL, headers={'X-Demo-Employee-Id':'60'})
            assert response.json() == refreshed.model_dump(mode='json')
        assert client.get(URL, headers={'X-Demo-Employee-Id':'69'}).status_code == 403
        assert client.get(URL).status_code == 401
        file.write_text('{')
        assert client.get(URL, headers={'X-Demo-Employee-Id':'60'}).json() is None
        file.unlink()
        assert client.get(URL, headers={'X-Demo-Employee-Id':'60'}).json() is None
        store.workspace.repository.engagement.side_effect = unavailable()
        assert client.get(URL, headers={'X-Demo-Employee-Id':'60'}).status_code == 404


def test_template_and_scope(store):
    template = replace(Q12, key='test-template', method='template', template=lambda e: answer(None, e))
    provider = Mock(side_effect=AssertionError)
    _, record = store.prepare(template, SCOPE, provider)
    assert record.method == 'template' and store.read(template, SCOPE) == record
    assert store.read(Q12, SCOPE) is None
    for denied in (replace(SCOPE, categories=frozenset()), replace(SCOPE, actor=Actor(69, 'employee'))):
        for operation in (store.prepare, store.read):
            with pytest.raises(DemoError):
                operation(template, denied)
    store.workspace.repository.engagement.side_effect = unavailable()
    with pytest.raises(DemoError):
        store.prepare(template, replace(SCOPE, subject_id=99), provider)
    provider.assert_not_called()


@pytest.mark.parametrize('change', ['team', 'wave', 'ambiguous-wave', 'ambiguous-team', 'missing-items',
                                    'undated', 'missing-group', 'truncated', 'changed-value'])
def test_current_scope_before_lookup(store, change):
    store.prepare(Q12, SCOPE, answer)
    repo = store.workspace.repository
    data = repo.engagement.return_value
    group, wave, result = data['groups'][0], data['surveys'][0], data['results'][0]
    if change == 'team':
        group['group_id'] = result['group_id'] = 88
        repo.team_group_ids.return_value = [88]
    elif change == 'wave':
        wave['survey_id'] = result['survey_id'] = 44
    elif change == 'ambiguous-wave':
        data['surveys'].append(dict(wave, survey_id=4))
        data['results'].append(dict(deepcopy(result), survey_id=4))
    elif change == 'ambiguous-team':
        repo.team_group_ids.return_value = [12, 13]
    elif change == 'undated':
        wave['start_date'] = None
    elif change == 'missing-group':
        data['groups'] = []
    elif change == 'truncated':
        data['truncated'] = True
    elif change == 'missing-items':
        result['items'] = []
    else:
        result['items'][1]['mean_score'] = 2.33
    assert store.read(Q12, SCOPE) is None
    if change not in ('wave', 'team', 'changed-value'):
        with pytest.raises(GenerationUnavailable, match='Model unavailable'):
            store.prepare(Q12, SCOPE, Mock(side_effect=AssertionError))


def test_scope_loss_during_refresh_preserves_saved_file(store):
    store.prepare(Q12, SCOPE, answer)
    file, = store.directory.glob('*.json')
    original = file.read_bytes()

    def lose_access(definition, evidence):
        store.workspace.repository.engagement.side_effect = unavailable()
        return answer(definition, evidence)

    with pytest.raises(DemoError):
        store.prepare(Q12, SCOPE, lose_access, regenerate=True)
    assert file.read_bytes() == original
    with pytest.raises(DemoError):
        store.read(Q12, SCOPE)


def test_malformed_model_output_is_rejected_before_publication(store, monkeypatch):
    from app.insights import generation

    settings = Mock()
    monkeypatch.setattr(generation.TextSqlSettings, 'from_environment', lambda: settings)
    client = Mock()
    context = MagicMock()
    context.__enter__.return_value = client
    monkeypatch.setattr(generation, 'OpenAI', lambda **kwargs: context)
    client.responses.create.return_value = SimpleNamespace(status='completed', output=[
        SimpleNamespace(type='message', content=[SimpleNamespace(type='output_text',
                        text='{"narrative":"A new claim","metric":4.2}')])])
    provider = generation.AzureSynthesis()
    with pytest.raises(GenerationUnavailable) as error:
        store.prepare(Q12, SCOPE, provider)
    assert error.value.reason == 'model_response_invalid'
    assert provider.calls == 1 and store.read(Q12, SCOPE) is None
