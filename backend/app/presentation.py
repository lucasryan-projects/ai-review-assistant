"""Local readiness checks and bounded warm-up through the application's own API."""

import asyncio
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
import sys
from resource import RUSAGE_SELF, getrusage
from time import monotonic
from typing import Literal

from fastapi import APIRouter, Request, Response
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel, ConfigDict, Field, PositiveInt
from starlette.concurrency import run_in_threadpool

from .ai.availability import require_live_assistant
from .ai.q12_interpretation import load_knowledge
from .presentation_cache import PresentationCache
from .services.access import PERSONAS

# Only these existing read-only routes can be scheduled. The manifest selects a subset.
PAGES = {
    'employee_overview': {'/manager/reports/{employee_id}/dashboard', '/manager/reports/{employee_id}/overview'},
    'team_overview': {'/manager/engagement', '/manager/reports/{employee_id}/engagement'},
    'records': {'/manager/reports/{employee_id}/record'},
    'contextual_insights': {
        '/manager/reports/{employee_id}/insights/team-q12',
        '/manager/reports/{employee_id}/insights/agenda',
        '/manager/reports/{employee_id}/insights/conversation-starters',
        '/manager/engagement/{group_id}/{survey_id}/insights',
    },
    'governance': set(),
}
WARM_CONCURRENCY = 4


class PersonaPlan(BaseModel):
    model_config = ConfigDict(extra='forbid')
    employee_id: PositiveInt
    role: Literal['manager', 'hr_admin']
    employees: list[PositiveInt] = Field(default_factory=list, max_length=25)
    team_waves: list[tuple[PositiveInt, PositiveInt]] = Field(default_factory=list, max_length=25)


class Manifest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    personas: list[PersonaPlan] = Field(min_length=1, max_length=2)
    pages: dict[str, list[str]]

    @classmethod
    def read(cls, path: Path):
        plan = cls.model_validate_json(path.read_bytes())
        if (len({p.employee_id for p in plan.personas}) != len(plan.personas)
                or any(PERSONAS.get(p.employee_id) != p.role for p in plan.personas)
                or any(page not in PAGES or not set(routes) <= PAGES[page] for page, routes in plan.pages.items())):
            raise ValueError('Invalid presentation persona or page/endpoint mapping.')
        return plan


@dataclass(frozen=True)
class Resource:
    category: str
    path: str
    actor: int | None = None


def plan_resources(manifest):
    yield Resource('personas', '/demo/personas')
    for persona in manifest.personas:
        yield Resource('personas', '/demo/me', persona.employee_id)
        yield Resource('personas', '/manager/reports', persona.employee_id)
        for category, routes in manifest.pages.items():
            for route in routes:
                if '{employee_id}' in route:
                    paths = (route.format(employee_id=subject) for subject in persona.employees)
                elif '{group_id}' in route:
                    paths = (route.format(group_id=group, survey_id=survey) for group, survey in persona.team_waves)
                else:
                    paths = (route,)
                for path in paths:
                    yield Resource(category, path, persona.employee_id)


router = APIRouter(prefix='/presentation')


@router.get('/status')
async def status(request: Request, response: Response):
    response.headers['Cache-Control'] = 'no-store'
    return request.app.state.presentation.status()


@router.post('/retry', status_code=202)
async def retry(request: Request, response: Response):
    response.headers['Cache-Control'] = 'no-store'
    request.app.state.presentation.start(request.app, refresh=True)
    return request.app.state.presentation.status()


class Presentation:
    def __init__(self, manifest_path):
        self.manifest_path = manifest_path
        self.cache = PresentationCache()
        self.task = None
        self.started = monotonic()
        self.elapsed = None
        self.pages = []
        self.steps = {}
        self.issues = []
        self.resources = ()

    def status(self):
        rss_bytes = getrusage(RUSAGE_SELF).ru_maxrss * (1 if sys.platform == 'darwin' else 1024)
        return dict(steps=self.steps, issues=self.issues, pages=self.pages, cached=self.cache.count(),
                    elapsed_seconds=round(self.elapsed if self.elapsed is not None else monotonic() - self.started, 1),
                    peak_memory_mib=round(rss_bytes / 1024**2, 1), running=self.elapsed is None)

    def start(self, app, *, refresh=False):
        if self.task is not None and not self.task.done():
            return
        self.started, self.elapsed = monotonic(), None
        self.pages, self.issues = [], []
        self.steps = {name: dict(total=1, done=0, issues=0) for name in ('backend', 'database', 'agent', 'manifest')}
        if refresh:
            self.cache.invalidate()
        self.task = asyncio.create_task(self.run(app), name='presentation-warmup')

    def complete(self, category, issue=None):
        self.steps[category]['done'] += 1
        if issue:
            self.steps[category]['issues'] += 1
            self.issues.append(issue)

    def initialize_agent(self, app):
        loaded = load_knowledge()
        if loaded.status != 'available':
            # The immutable loader also caches failure. Allow a restored asset on retry.
            load_knowledge.cache_clear()
        if app.state.settings.orchestration_alpha:
            app.state.alpha_assistant.warm()
        else:
            require_live_assistant(app.state.settings)
        return None if loaded.status == 'available' else 'The Q12 interpretation knowledge release is unavailable.'

    async def run(self, app):
        try:
            try:
                plan = Manifest.read(self.manifest_path)
                self.pages = list(plan.pages)
                self.resources = tuple(dict.fromkeys(plan_resources(plan)))
                self.cache.configure((r.actor, r.path) for r in self.resources if r.category != 'personas')
                for category, count in Counter(r.category for r in self.resources).items():
                    self.steps[category] = dict(total=count, done=0, issues=0)
                self.complete('manifest')
            except (OSError, ValueError):
                self.resources = ()
                self.cache.configure(())
                self.complete('manifest', 'The presentation manifest could not be read or has an invalid persona, page or endpoint.')

            async with AsyncClient(transport=ASGITransport(app=app, raise_app_exceptions=False),
                                   base_url='http://presentation') as client:
                backend, database, _ = await asyncio.gather(
                    self.probe(client, 'backend', '/health'),
                    self.probe(client, 'database', '/health/db'),
                    self.warm_agent(app),
                )
                if backend and database:
                    await self.warm_reads(client)
                else:
                    for category in dict.fromkeys(entry.category for entry in self.resources):
                        step = self.steps[category]
                        step.update(done=step['total'], issues=step['total'])
                    if self.resources:
                        self.issues.append('API resource warming was skipped because connectivity is unavailable.')
        finally:
            self.elapsed = monotonic() - self.started

    async def warm_agent(self, app):
        try:
            issue = await run_in_threadpool(self.initialize_agent, app)
        except Exception:
            issue = 'The live assistant could not initialize. Check the configured model credentials and retry.'
        self.complete('agent', issue)

    async def probe(self, client, category, path):
        try:
            ready = (await client.get(path)).status_code == 200
        except Exception:
            ready = False
        self.complete(category, None if ready else f'{category.capitalize()} connectivity check failed.')
        return ready

    async def warm_reads(self, client):
        resources = iter(self.resources)

        async def worker():
            for entry in resources:
                headers = {'X-Demo-Employee-Id': str(entry.actor)} if entry.actor is not None else {}
                label = f'{entry.path} (persona {entry.actor})' if entry.actor is not None else entry.path
                try:
                    result = await client.get(entry.path, headers=headers)
                    if result.status_code != 200:
                        issue = f'{label} returned HTTP {result.status_code}.'
                    else:
                        issue = missing_resource(entry, result.json(), label)
                except Exception:
                    issue = f'{label} could not be warmed.'
                self.complete(entry.category, issue)

        await asyncio.gather(*(worker() for _ in range(WARM_CONCURRENCY)))


def missing_resource(entry, value, label):
    if entry.category == 'contextual_insights':
        if value is None or (
            entry.path.endswith('/conversation-starters') and not all(value['questions'])
        ):
            return f'No saved insight or conversation starters for {label}.'
        if entry.path.endswith('/agenda') and any(v is None for v in value['narratives'].values()):
            return f'Some saved agenda narratives are missing for {label}.'
    if entry.category == 'team_overview' and not value['results']:
        return f'No recorded engagement results for {label}.'
    return None
