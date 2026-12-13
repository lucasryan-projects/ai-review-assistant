"""Resolve current evidence before lookup and again before atomic publication."""
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import fcntl
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .contracts import Artifact
from ..ai.task_generation import GenerationUnavailable
from ..services.access import DemoError, require_manager

STORE = Path(__file__).resolve().parents[2] / '.insights'


class InsightStore:
    def __init__(self, workspace, directory=STORE):
        self.workspace = workspace
        self.directory = directory

    def _resolve(self, definition, scope):
        require_manager(scope.actor)
        if definition.category not in scope.categories:
            raise DemoError(403, 'insight_access_denied', 'Insight category unavailable.')
        return definition.evidence(self.workspace, scope)

    def _path(self, definition, scope, evidence):
        key = [definition.key, scope.actor.employee_id, scope.subject_id, evidence.context]
        return self.directory / (sha256(json.dumps(key, sort_keys=True).encode()).hexdigest() + '.json')

    def _existing(self, path, definition, scope, evidence):
        try:
            record = Artifact.model_validate_json(path.read_bytes())
        except (OSError, ValueError):
            return None
        if (record.insight_type == definition.key and record.manager_id == scope.actor.employee_id
                and record.employee_id == scope.subject_id and record.method == definition.method
                and record.evidence == evidence and definition.validate(evidence, record.narrative)):
            return record
        return None

    def read(self, definition, scope):
        evidence = self._resolve(definition, scope)
        if evidence is not None:
            return self._existing(self._path(definition, scope, evidence), definition, scope, evidence)
        return None

    def prepare(self, definition, scope, generate=None, *, regenerate=False):
        evidence = self._resolve(definition, scope)
        if evidence is None:
            raise GenerationUnavailable(reason='evidence_unavailable')
        path = self._path(definition, scope, evidence)
        with publication_lock(path):
            if self._resolve(definition, scope) != evidence:
                raise GenerationUnavailable(reason='evidence_changed')
            existing = self._existing(path, definition, scope, evidence)
            if existing and not regenerate:
                return 'already exists', existing
            if definition.method == 'template':
                narrative = definition.template(evidence)
            else:
                narrative = generate(definition, evidence)
            if not definition.validate(evidence, narrative):
                raise GenerationUnavailable(reason='model_response_invalid')
            record = Artifact(insight_type=definition.key, manager_id=scope.actor.employee_id,
                              employee_id=scope.subject_id, method=definition.method,
                              generated_at=datetime.now(timezone.utc), evidence=evidence, narrative=narrative)
            if self._resolve(definition, scope) != evidence:
                raise GenerationUnavailable(reason='evidence_changed')
            publish(path, record)
            return 'prepared', record


@contextmanager
def publication_lock(path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def publish(path, record):
    tmp = NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with tmp:
            tmp.write(record.model_dump_json().encode())
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
