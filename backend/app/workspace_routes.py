"""Manager-only workspace endpoints with server-pinned employee/team context."""
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from .brief_models import Candidate
from .brief_routes import conversation_handle
from .database import DatabaseUnavailable
from .services.conversation_evidence import package
from .demo_routes import actor, no_query
from .workspace_models import RecordBundle, WorkspaceQuestion, AnswerResult, EngagementBundle
from .ai.alpha_models import AlphaAnswerResult
from .services.employee_overview import EmployeeOverview
from .services.access import DemoError
from .insights.team import TeamScope, TeamSet, read_team
from .insights.contracts import Artifact
from .insights.conversation_starters import StarterQuestions, read_starters
from .insights.panel import AgendaPanel, read_panel
from .insights.q12 import Q12
from .ai.alpha import Scope
from .presentation_cache import PresentationReadRoute, warmable

router = APIRouter(dependencies=[Depends(no_query)], route_class=PresentationReadRoute)


@router.get('/manager/reports/{employee_id}/overview', response_model=EmployeeOverview)
@warmable
def overview(employee_id: int, request: Request, resolved=Depends(actor)):
    return request.app.state.workspace_service.overview(resolved[0], employee_id)


@router.get('/manager/engagement', response_model=EngagementBundle)
@warmable
def team_engagement(request: Request, resolved=Depends(actor)):
    return request.app.state.workspace_service.engagement(resolved[0])


@router.get('/manager/reports/{employee_id}/record', response_model=RecordBundle)
@warmable
def record(employee_id: int, request: Request, resolved=Depends(actor)):
    return request.app.state.workspace_service.bundle(resolved[0], employee_id)


@router.get('/manager/reports/{employee_id}/engagement', response_model=EngagementBundle)
@warmable
def engagement(employee_id: int, request: Request, resolved=Depends(actor)):
    return request.app.state.workspace_service.engagement(resolved[0], employee_id)


class OpeningAnchor(BaseModel):
    component_index: int
    candidate_id: str


class PassageAnchor(BaseModel):
    result_id: str
    record_id: str
    candidate_id: str


class EvidenceAnchors(BaseModel):
    opening: OpeningAnchor | None = None
    passages: list[PassageAnchor] = Field(default_factory=list)


class ConversationResult(AnswerResult):
    turn_id: str | None = None
    candidates: list[Candidate] = Field(default_factory=list)
    evidence_anchors: EvidenceAnchors | None = None


class OrchestratedConversationResult(AlphaAnswerResult, ConversationResult):
    pass


@router.post('/manager/reports/{employee_id}/conversation', response_model=OrchestratedConversationResult | ConversationResult)
def conversation(employee_id: int, body: WorkspaceQuestion, request: Request, resolved=Depends(actor)):
    if request.app.state.settings.orchestration_alpha:
        answer = request.app.state.alpha_assistant.answer(resolved[0], employee_id, body.question,
            q12_context=body.q12_context)
    elif 'q12_context' in body.model_fields_set and body.q12_context:
        raise DemoError(422, 'q12_context_unavailable', 'Q12 context is not enabled for this conversation assistant.')
    else:
        answer = request.app.state.workspace_assistant.answer(resolved[0], employee_id, body.question)
    try:
        handle = conversation_handle(employee_id, request, resolved)
        if handle:
            return package(answer, request.app.state.briefs, handle)
    except (DemoError, DatabaseUnavailable):
        pass
    return answer


@router.get('/manager/reports/{employee_id}/insights/team-q12', response_model=Artifact | None)
@warmable
def team_insight(employee_id: int, request: Request, resolved=Depends(actor)):
    return request.app.state.insights.read(Q12, Scope(resolved[0], employee_id))


@router.get('/manager/reports/{employee_id}/insights/agenda', response_model=AgendaPanel)
@warmable
def agenda(employee_id: int, request: Request, resolved=Depends(actor)):
    return read_panel(request.app.state.insights, Scope(resolved[0], employee_id))


@router.get('/manager/reports/{employee_id}/insights/conversation-starters', response_model=StarterQuestions)
@warmable
def conversation_starters(employee_id: int, request: Request, resolved=Depends(actor)):
    return read_starters(request.app.state.insights, Scope(resolved[0], employee_id))


@router.get('/manager/engagement/{group_id}/{survey_id}/insights', response_model=TeamSet | None)
@warmable
def team_takeaways(group_id: int, survey_id: int, request: Request, resolved=Depends(actor)):
    return read_team(request.app.state.insights, TeamScope(resolved[0], group_id, survey_id))
