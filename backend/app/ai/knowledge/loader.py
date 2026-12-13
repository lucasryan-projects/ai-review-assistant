"""Fixed, lazy, offline loading; invoked only for requested interpretation."""
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from importlib.resources import files
import json
from typing import Literal

from pydantic import ValidationError

from .models import Knowledge, MAX_RESOURCE_BYTES
from .release import RESOURCE_SHA256, SOURCE_SHA256

ASSET = 'q12_interpretation.v1.json'


@dataclass(frozen=True)
class Available:
    snapshot: Knowledge
    status: Literal['available'] = 'available'


@dataclass(frozen=True)
class Unavailable:
    code: Literal['missing_resource','invalid_resource','release_mismatch']
    status: Literal['unavailable'] = 'unavailable'


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate_key')
        result[key] = value
    return result


def _reject_constant(_):
    raise ValueError('invalid_constant')


def _validate(raw: bytes) -> Available | Unavailable:
    """Private byte boundary for bounded validation; callers cannot select a path."""
    try:
        if type(raw) is not bytes or len(raw) > MAX_RESOURCE_BYTES:
            return Unavailable('invalid_resource')
        # Check duplicates before Pydantic's JSON decoder can discard them.
        json.loads(raw, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
        snapshot = Knowledge.model_validate_json(raw)
        if sha256(raw).hexdigest() != RESOURCE_SHA256 or snapshot.source_sha256 != SOURCE_SHA256:
            return Unavailable('release_mismatch')
        return Available(snapshot)
    except (ValidationError, ValueError, TypeError, UnicodeError, RecursionError):
        return Unavailable('invalid_resource')


@lru_cache(maxsize=1)
def load_knowledge() -> Available | Unavailable:
    """Cache one immutable release/outcome per worker; reviewed updates need restart."""
    try:
        with files('app.ai.knowledge').joinpath(ASSET).open('rb') as stream:
            raw = stream.read(MAX_RESOURCE_BYTES + 1)
    except (OSError, ModuleNotFoundError):
        return Unavailable('missing_resource')
    return _validate(raw)
