from dataclasses import replace
from datetime import datetime
from unittest.mock import Mock

import pytest
from app.ai.alpha import Scope
from app.ai.task_generation import GenerationUnavailable
from app.database import DatabaseUnavailable
from app.insights.agenda import FIX, HEADLINE, PRAISE, SUPPORT
from app.insights.panel import read_panel
from app.insights.store import InsightStore
from app.services.access import Actor, DemoError, unavailable
from app.services.workspace import WorkspaceService

SCOPE = Scope(Actor(60, 'manager'), 62)


@pytest.mark.parametrize('definition,text', [
    (FIX, '“Handoff” is marked Suspended. Discuss the next step together.'),
    (HEADLINE, 'This conversation: discuss what “Handoff” needs next.'),
    (PRAISE, 'Recognize the completion of “Handoff”.'),
    (SUPPORT, 'Requested a weekly check-in.'),
])
def test_scoped_prepared_card(tmp_path, definition, text):
    repo = Mock()
    row = dict(task_id=8, recorded=datetime(2025, 12, 5).date(), title='Handoff: Operations',
               task_status='Complete' if definition == PRAISE else 'Suspended', assessment_id=3,
               submission_date=datetime(2025, 12, 5), review_period='2025-Q4', requested_support='I would like a weekly check-in.')
    repo.preparation_rows.return_value = [row]
    store = InsightStore(WorkspaceService(repo), tmp_path)
    provider = Mock(return_value=text)
    status, artifact = store.prepare(definition, SCOPE, provider)
    assert status == 'prepared' and artifact.narrative == text
    assert store.prepare(definition, SCOPE, provider) == ('already exists', artifact)
    assert store.read(definition, SCOPE) == artifact
    provider.assert_called_once()
    path, = tmp_path.glob('*.json')
    saved = path.read_bytes()
    with pytest.raises(GenerationUnavailable):
        store.prepare(definition, SCOPE, Mock(return_value='Assume the approval is blocked.'), regenerate=True)
    assert path.read_bytes() == saved
    for scope in [replace(SCOPE, categories=SCOPE.categories - {definition.category}),
                  replace(SCOPE, actor=Actor(69, 'employee'))]:
        for action in (store.prepare, store.read):
            with pytest.raises(DemoError):
                action(definition, scope)
    row.update(title='Changed task', requested_support='A different request.')
    assert store.read(definition, SCOPE) is None
    repo.preparation_rows.return_value = []
    assert store.read(definition, SCOPE) is None
    with pytest.raises(GenerationUnavailable):
        store.prepare(definition, SCOPE, provider)
    repo.preparation_rows.side_effect = unavailable()
    with pytest.raises(DemoError):
        store.read(definition, SCOPE)
    with pytest.raises(DemoError):
        store.prepare(definition, SCOPE, provider)


def test_goal_banner_access_and_missing_narratives(tmp_path):
    repo = Mock()
    repo.preparation_rows.return_value = []
    store = InsightStore(WorkspaceService(repo), tmp_path)
    assert read_panel(store, SCOPE).can_view_goals
    repo.require_report.assert_called_once_with(SCOPE.actor, SCOPE.subject_id)
    assert {call.args[-1] for call in repo.preparation_rows.call_args_list} == {'open_task', 'completed_task', 'support_request'}
    repo.require_report.side_effect = DatabaseUnavailable()
    repo.preparation_rows.side_effect = DatabaseUnavailable()
    panel = read_panel(store, SCOPE)
    assert not panel.can_view_goals and not any(panel.narratives.values())


def test_support_permission_and_reassignment_are_checked_before_publication(tmp_path):
    repo = Mock()
    row = dict(assessment_id=5, submission_date=datetime(2025, 12, 5),
               review_period='2025-Q4', requested_support='I would like a weekly review.')
    repo.preparation_rows.return_value = [row]
    store = InsightStore(WorkspaceService(repo), tmp_path)
    text = 'Requested a weekly review.'
    store.prepare(SUPPORT, SCOPE, Mock(return_value=text))
    file, = tmp_path.glob('*.json')
    original = file.read_bytes()

    def lose_access(*_):
        repo.preparation_rows.side_effect = unavailable()
        return text

    with pytest.raises(DemoError):
        store.prepare(SUPPORT, SCOPE, lose_access, regenerate=True)
    assert file.read_bytes() == original
    repo.preparation_rows.side_effect = None
    restricted = replace(SCOPE, categories=frozenset({'self_assessments'}))
    panel = read_panel(store, restricted)
    assert not panel.can_view_goals
    assert panel.narratives[SUPPORT.key].narrative == text
    assert panel.narratives[HEADLINE.key] is None


@pytest.mark.parametrize('value', [' ', 'N/A', 'None.', 'No support requested.'])
def test_missing_request_cannot_be_published(tmp_path, value):
    repo = Mock()
    repo.preparation_rows.return_value = [dict(requested_support=value)]
    store = InsightStore(WorkspaceService(repo), tmp_path)
    generator = Mock(side_effect=AssertionError)
    with pytest.raises(GenerationUnavailable):
        store.prepare(SUPPORT, SCOPE, generator)
    generator.assert_not_called()


@pytest.mark.parametrize('definition,title,status,good,bad', [
    (HEADLINE, 'Prepare workflow handoff: Branch controls', 'In Progress',
     'This conversation: agree on the next step for the workflow handoff.',
     'This conversation: agree on the next step for the delayed workflow handoff.'),
    (PRAISE, 'Validate revised branch examples: Controls', 'Complete',
     'Give credit for checking the revised branch examples.',
     'Give credit for publishing the revised branch examples.'),
    (FIX, 'Prepare workflow handoff: Operations', 'Suspended',
     'The workflow handoff is marked Suspended. Discuss the next step together.',
     'The workflow handoff is marked In Progress. Discuss the next step together.'),
])
def test_grounded_title_summaries(definition, title, status, good, bad):
    workspace = Mock()
    workspace.preparation_rows.return_value = [dict(title=title, task_status=status, task_id=1,
                                                    recorded=datetime(2026, 1, 1).date())]
    evidence = definition.evidence(workspace, SCOPE)
    assert definition.validate(evidence, good)
    assert not definition.validate(evidence, bad)
