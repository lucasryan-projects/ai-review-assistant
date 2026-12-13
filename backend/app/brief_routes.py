"""Manager-scoped Review Brief HTTP operations."""
from hashlib import sha256
import re
from typing import Annotated
from unicodedata import normalize
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute

from .ai.diagnostics import BriefFailure, BriefOperation, Diagnostics
from .brief_models import Blocks, Brief, Display, Initialize, Inspection, Order, SectionKey, Selection, StrictModel
from .database import DatabaseUnavailable
from .demo_routes import actor, no_query
from .services.access import DemoError
from .services.brief_export import BriefExportError, ExportFormat, project_brief, render_brief
from .services.review_brief import BriefStore, Handle, Scope, invalid

BRIEF = '/{session_id}/briefs/{brief_id}'
LIFECYCLE_OPERATIONS: dict[str, BriefOperation] = {
    'approve': 'review_brief_approval', 'reopen': 'review_brief_reopen', 'download': 'review_brief_download',
}
REJECTION_REASONS: dict[int, BriefFailure] = {
    400: 'invalid_request', 401: 'access_unavailable', 403: 'access_unavailable', 404: 'access_unavailable',
    409: 'state_conflict', 422: 'invalid_request',
}


class BriefRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()
        operation = LIFECYCLE_OPERATIONS.get(self.name)
        if operation is None:
            return handler

        async def report_outcome(request: Request):
            if not request.app.state.settings.demo_diagnostics:
                return await handler(request)
            diagnostics = Diagnostics(True)
            requested_format = request.path_params.get('file_format')
            file_format = requested_format if requested_format in ('docx', 'pdf') else None
            reason: BriefFailure | None = 'operation_failed'
            try:
                response = await handler(request)
                reason = None
                return response
            except RequestValidationError:
                reason = 'invalid_request'
                raise
            except DemoError as error:
                reason = ('render_unavailable' if error.code == 'brief_export_unavailable'
                          else REJECTION_REASONS.get(error.status, 'operation_failed'))
                raise
            except HTTPException as error:
                reason = REJECTION_REASONS.get(error.status_code, 'operation_failed')
                raise
            except DatabaseUnavailable:
                reason = 'data_unavailable'
                raise
            finally:
                diagnostics.emit_brief_lifecycle(operation, file_format=file_format, reason=reason)

        return report_outcome


router = APIRouter(prefix='/manager/reports/{employee_id}/review-sessions', dependencies=[Depends(no_query)],
                   route_class=BriefRoute)


def scope(employee_id: int, request: Request, resolved=Depends(actor)):
    values = request.headers.getlist('x-review-workspace')
    if len(values) != 1 or not re.fullmatch(r'[!-~]{1,512}', values[0]) or ',' in values[0]:
        raise invalid()
    return Scope(sha256(values[0].encode()).hexdigest(), resolved[0], employee_id)


def conversation_handle(employee_id, request, resolved):
    ids = []
    for header in ('x-review-session-id', 'x-review-brief-id'):
        values = request.headers.getlist(header)
        if len(values) != 1 or not re.fullmatch(r'[0-9a-f]{32}', values[0]):
            return None
        ids.append(values[0])
    return Handle(scope(employee_id, request, resolved), *ids)


def handle(session_id: str, brief_id: str, scope: Scope = Depends(scope)):
    return Handle(scope, session_id, brief_id)


def store(request: Request):
    return request.app.state.briefs


Store = Annotated[BriefStore, Depends(store)]
Target = Annotated[Handle, Depends(handle)]


@router.post('', response_model=Brief)
def initialize(response: Response, store: Store, scope: Scope = Depends(scope), body: Initialize = Initialize()):
    brief, created = store.initialize(scope, body)
    response.status_code = 201 if created else 200
    return brief


@router.get(BRIEF)
def fetch(store: Store, target: Target, body: StrictModel = StrictModel()) -> Brief:
    return store.fetch(target)


@router.patch(BRIEF + '/overview')
def edit_overview(store: Store, target: Target, body: Display) -> Brief:
    return store.edit_overview(target, body.display_text)


@router.put(BRIEF + '/sections/{key}/blocks')
def blocks(store: Store, target: Target, key: SectionKey, body: Blocks) -> Brief:
    return store.blocks(target, key, body)


@router.post(BRIEF + '/evidence')
def collect(store: Store, target: Target, body: Selection) -> Brief:
    return store.add(target, body)


@router.patch(BRIEF + '/evidence/{entry_id}')
def edit_entry(store: Store, target: Target, entry_id: str, body: Display) -> Brief:
    return store.edit_entry(target, entry_id, body.display_text)


@router.delete(BRIEF + '/evidence/{entry_id}')
def remove_entry(store: Store, target: Target, entry_id: str, body: StrictModel = StrictModel()) -> Brief:
    return store.edit_entry(target, entry_id, None)


@router.put(BRIEF + '/evidence-order')
def reorder(store: Store, target: Target, body: Order) -> Brief:
    return store.reorder(target, body.entry_ids)


@router.post(BRIEF + '/source-inspections')
def inspect(store: Store, target: Target, body: Inspection):
    return store.inspect(target, body)


@router.post(BRIEF + '/approval')
def approve(store: Store, target: Target, body: StrictModel = StrictModel(), resolved=Depends(actor)) -> Brief:
    return store.transition(target, approver_name=resolved[1].persona.display_name)


@router.post(BRIEF + '/reopen')
def reopen(store: Store, target: Target, body: StrictModel = StrictModel()) -> Brief:
    return store.transition(target, reopen=True)


def _attachment_name(employee: str, year: int, file_format: ExportFormat) -> str:
    name = re.sub(r'[^\w]+', '-', normalize('NFC', employee.lower())).strip('-_')
    ascii_name = normalize('NFKD', name).encode('ascii', 'ignore').decode().strip('-_')
    suffix = f'{year}-review-brief.{file_format}'
    filename = f'{ascii_name}-{suffix}' if ascii_name else suffix
    disposition = f'attachment; filename="{filename}"'
    if name and name != ascii_name:
        disposition += f"; filename*=UTF-8''{quote(f'{name}-{suffix}', safe='')}"
    return disposition


@router.get(BRIEF + '/download/{file_format}')
def download(store: Store, target: Target, file_format: ExportFormat):
    snapshot = store.approved_snapshot(target)
    try:
        projection = project_brief(snapshot)
        content = render_brief(projection, file_format)
    except BriefExportError:
        raise DemoError(503, 'brief_export_unavailable', 'Could not generate the approved brief.') from None
    content_type = ('application/pdf' if file_format == 'pdf' else
                    'application/vnd.openxmlformats-officedocument.wordprocessingml.document')
    return Response(content, media_type=content_type, headers={
        'Content-Disposition': _attachment_name(snapshot['employee_label'], snapshot['period']['year'], file_format),
        'X-Content-Type-Options': 'nosniff',
    })
