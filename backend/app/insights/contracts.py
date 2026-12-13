"""Private artifact contract. Definitions own their evidence and narrative validation."""
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from ..ai.alpha import Scope
from ..services.workspace import WorkspaceService


class Evidence(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    context: dict[str, int | str]
    period: str
    source: str
    display: dict[str, JsonValue]
    references: list[dict[str, int | str]]


class Artifact(BaseModel):
    model_config = ConfigDict(extra='forbid')
    insight_type: str
    manager_id: int
    employee_id: int
    method: Literal['model', 'template']
    generated_at: datetime
    evidence: Evidence
    narrative: str = Field(min_length=1, max_length=1000)


@dataclass(frozen=True)
class Definition:
    key: str
    method: Literal['model', 'template']
    category: str
    objective: str
    instructions: str
    evidence: Callable[[WorkspaceService, Scope], Evidence | None]
    validate: Callable[[Evidence, str], bool]
    template: Callable[[Evidence], str] | None = None
    model_input: Callable[[Evidence], dict[str, JsonValue]] | None = None
