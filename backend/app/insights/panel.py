from pydantic import BaseModel
from .agenda import AGENDA
from .contracts import Artifact
from ..database import DatabaseUnavailable
from ..services.access import DemoError, require_manager


class PanelNarrative(BaseModel):
    narrative: str
    source: str
    period: str
    record_id: str

    @classmethod
    def from_artifact(cls, artifact: Artifact):
        evidence = artifact.evidence
        ref, = evidence.references
        table = ref['table']
        key = {'project_tasks': 'task_id', 'self_assessments': 'assessment_id'}[table]
        return cls(narrative=artifact.narrative, source=evidence.source,
                   period=evidence.period, record_id=f'{table}:{ref[key]}')


class AgendaPanel(BaseModel):
    manager_id: int
    employee_id: int
    can_view_goals: bool
    narratives: dict[str, PanelNarrative | None]


def read_panel(store, scope):
    require_manager(scope.actor)
    narratives = {}
    for definition in AGENDA:
        try:
            artifact = store.read(definition, scope)
        except DemoError as error:
            if error.code != 'insight_access_denied':
                raise
            artifact = None
        except DatabaseUnavailable:
            artifact = None
        narratives[definition.key] = PanelNarrative.from_artifact(artifact) if artifact else None
    try:
        can_view_goals = store.workspace.can_view_goals(scope)
    except DatabaseUnavailable:
        can_view_goals = False
    return AgendaPanel(manager_id=scope.actor.employee_id, employee_id=scope.subject_id,
                      can_view_goals=can_view_goals, narratives=narratives)
