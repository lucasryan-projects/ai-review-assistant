"""Cache designated API results inside the normal FastAPI dependency boundary."""

from functools import wraps
from threading import Lock

from fastapi.responses import Response
from fastapi.routing import APIRoute


class PresentationCache:
    def __init__(self):
        self.keys = frozenset()
        self.entries = {}
        self.lock = Lock()
        self.version = 0

    def count(self):
        with self.lock:
            return len(self.entries)

    def invalidate(self):
        with self.lock:
            self.entries.clear()
            self.version += 1

    def configure(self, keys):
        with self.lock:
            self.keys = frozenset(keys)

    def read(self, request, actor, subject, load):
        key = actor.employee_id, request.url.path.removeprefix(request.scope.get('root_path', ''))
        with self.lock:
            designated = key in self.keys
            version = self.version
            entry = self.entries.get(key)
        if not designated:
            return load()

        repository = request.app.state.workspace_service.repository
        path = key[1]
        organization = None
        if '/engagement' in path or path.endswith('/team-q12'):
            organization = repository.engagement_scope(actor, subject)
        elif entry is not None:
            repository.require_report(actor, subject)

        with self.lock:
            if entry is not None and version == self.version and entry[0] == organization:
                request.state.presentation_cache = 'hit'
                return Response(entry[1], media_type='application/json')
            if entry is not None and self.entries.get(key) is entry:
                self.entries.pop(key, None)

        value = load()
        request.state.presentation_pending = (key, version, organization)
        request.state.presentation_cache = 'miss'
        return value

    def store(self, pending, body):
        key, version, organization = pending
        with self.lock:
            if version == self.version and key in self.keys:
                self.entries[key] = (organization, body)


class PresentationReadRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def read(request):
            response = await handle(request)
            pending = getattr(request.state, 'presentation_pending', None)
            if pending and response.status_code == 200 and response.body != b'null':
                request.app.state.presentation_cache.store(pending, response.body)
            return response

        return read


def warmable(endpoint):
    """Called after route validation and live persona resolution."""
    @wraps(endpoint)
    def read(request, resolved, **params):
        cache = getattr(request.app.state, 'presentation_cache', None)

        def load():
            return endpoint(request=request, resolved=resolved, **params)

        if cache is None:
            return load()
        return cache.read(request, resolved[0], params.get('employee_id'), load)

    return read
