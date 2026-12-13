"""Application factory. Startup validates configuration without connecting to PostgreSQL."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from threading import Event, Thread

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .config import Settings
from .insights.store import InsightStore
from .database import Database
from .routes import router
from .demo_routes import router as demo_router
from .repositories.demo import DemoRepository
from .services.demo import DemoService
from .services.access import DemoError
from .ai.assistant import Assistant
from .database import DatabaseUnavailable
from .workspace_routes import router as workspace_router
from .repositories.workspace import WorkspaceRepository
from .services.workspace import WorkspaceService
from .ai.workspace import WorkspaceAssistant
from .ai.alpha import BetaAssistant
from .ai.diagnostics import Diagnostics, request_id_context
from .brief_routes import router as brief_router
from .repositories.review_brief import BriefRepository
from .services.review_brief import BriefStore

BRIEF_SWEEP_SECONDS = 30

def create_app(settings: Settings | None = None, *, presentation=None) -> FastAPI:
    settings = settings if settings is not None else Settings.from_environment()
    database = Database(settings, presentation=True) if presentation else Database(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        stop = Event()

        def expire_briefs():
            while not stop.wait(BRIEF_SWEEP_SECONDS):
                app.state.briefs.sweep()

        sweeper = Thread(target=expire_briefs, name='review-brief-expiry', daemon=True)
        sweeper.start()
        if presentation:
            presentation.start(app)
        try:
            yield
        finally:
            stop.set()
            sweeper.join()
            try:
                if presentation:
                    await presentation.task
            finally:
                if presentation:
                    app.state.alpha_assistant.close()
                database.close()

    app = FastAPI(
        title="Gallup Again", lifespan=lifespan,
        docs_url=None, redoc_url=None, openapi_url=None,
    )
    app.state.database = database
    app.state.settings = settings
    app.state.demo_service = DemoService(DemoRepository(database), settings)
    app.state.assistant = Assistant(app.state.demo_service, settings)
    app.state.workspace_service = WorkspaceService(WorkspaceRepository(database))
    app.state.briefs = BriefStore(BriefRepository(app.state.workspace_service.repository))
    app.state.insights = InsightStore(app.state.workspace_service)
    app.state.workspace_assistant = WorkspaceAssistant(app.state.workspace_service, settings)
    app.state.alpha_assistant = BetaAssistant(database, settings)
    if presentation:
        from .presentation import router as presentation_router

        app.state.presentation = presentation
        app.state.presentation_cache = presentation.cache
        app.include_router(presentation_router)

    @app.middleware('http')
    async def demo_metadata(request, call_next):
        diagnostic = Diagnostics(settings.demo_diagnostics)
        token = request_id_context.set(diagnostic.request_id)
        path = request.url.path.removeprefix(request.scope.get('root_path', ''))
        is_demo = path.startswith(('/demo/', '/manager/'))
        try:
            if is_demo and not settings.demo_identity_enabled:
                request.state.diagnostic_reason = 'demo_feature_disabled'
                response = JSONResponse(status_code=404, content={'detail': {'code': 'not_found', 'message': 'Demo feature unavailable.'}})
            else:
                response = await call_next(request)
            if is_demo:
                response.headers['Cache-Control'] = 'no-store'
            if presentation:
                cache_status = getattr(request.state, 'presentation_cache', None)
                if cache_status:
                    response.headers['X-Presentation-Cache'] = cache_status
                # Review sessions and chat have their own request-scoped state
                # and never change the corporate projections warmed here.
                if (response.status_code < 400 and is_demo
                        and request.method in ('POST', 'PATCH', 'PUT', 'DELETE')
                        and '/review-sessions' not in path
                        and not path.endswith(('/chat', '/conversation'))):
                    presentation.cache.invalidate()
            if settings.demo_diagnostics:
                response.headers['X-Request-Id'] = diagnostic.request_id
            reason = getattr(request.state, 'diagnostic_reason', None)
            if response.status_code == 404 and reason is None:
                reason = 'api_route_not_found'
            diagnostic.emit('http_response', str(response.status_code), diagnostic.started, reason=reason)
            return response
        except Exception:
            diagnostic.emit('http_response', '500', diagnostic.started, reason='unexpected_backend_error')
            raise
        finally:
            request_id_context.reset(token)

    @app.exception_handler(DemoError)
    async def demo_error(request, error):
        request.state.diagnostic_reason = error.code
        return JSONResponse(status_code=error.status, content={'detail': {'code': error.code, 'message': error.message}})

    @app.exception_handler(DatabaseUnavailable)
    async def data_error(request, error):
        request.state.diagnostic_reason = 'data_unavailable'
        return JSONResponse(status_code=503, content={'detail': {'code': 'data_unavailable', 'message': 'Corporate data is unavailable. Check the database connection and retry.'}})

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, error):
        request.state.diagnostic_reason = 'invalid_demo_request'
        return JSONResponse(status_code=422, content={'detail': {'code': 'invalid_demo_request', 'message': 'Invalid request fields.'}})

    app.include_router(router)
    app.include_router(demo_router)
    app.include_router(workspace_router)
    app.include_router(brief_router)
    return app
