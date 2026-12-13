"""Serve the presentation build and existing API from one loopback process."""

from contextlib import asynccontextmanager
import os
from pathlib import Path

from starlette.applications import Starlette
from starlette.routing import Mount
from starlette.staticfiles import StaticFiles

from .main import create_app
from .presentation import Presentation


def create_presentation_app():
    api = create_app(presentation=Presentation(Path(os.environ['PRESENTATION_MANIFEST'])))
    frontend = StaticFiles(directory=os.environ['PRESENTATION_DIST'], html=True)

    @asynccontextmanager
    async def lifespan(_app):
        async with api.router.lifespan_context(api):
            yield

    return Starlette(
        routes=[Mount('/api', app=api), Mount('/', app=frontend)],
        lifespan=lifespan,
    )
