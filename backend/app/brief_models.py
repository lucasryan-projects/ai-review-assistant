"""Review Brief document and transport contracts."""
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


Id = Annotated[str, Field(min_length=1)]
SectionKey = Literal['strengths', 'development', 'engagement', 'discussion', 'goals']
BlockType = Literal['paragraph', 'heading', 'bullet']
EvidenceType = Literal['performance_finding', 'supporting_observation', 'engagement_insight',
                       'discussion_question', 'proposed_action']
MANAGER_SECTIONS: tuple[tuple[SectionKey, str], ...] = (
    ('strengths', 'Strengths & Accomplishments'), ('development', 'Development Opportunities'),
    ('engagement', 'Engagement & Working Environment'), ('discussion', 'Meeting Discussion Guide'),
    ('goals', 'Goals & Follow-up Actions'),
)


class Initialize(StrictModel):
    review_session_id: Id | None = None
    brief_id: Id | None = None

    @model_validator(mode='after')
    def paired_handles(self):
        supplied_handle = self.model_fields_set.intersection({'review_session_id', 'brief_id'})
        if supplied_handle and (self.review_session_id is None or self.brief_id is None):
            raise ValueError('Both handles are required')
        return self


class Display(StrictModel):
    display_text: str


class BlockInput(Display):
    block_id: Id | None = None
    type: BlockType = 'paragraph'


class Blocks(StrictModel):
    blocks: list[BlockInput]


class Selection(StrictModel):
    turn_id: Id
    candidate_id: Id


class Order(StrictModel):
    entry_ids: list[Id]


class Locator(StrictModel):
    field: Id
    start: int = Field(ge=0)
    end: int = Field(gt=0)

    @model_validator(mode='after')
    def ordered(self):
        if self.end <= self.start:
            raise ValueError('Empty passage')
        return self


class Inspection(StrictModel):
    record_id: Id
    entry_id: Id | None = None
    metric_key: Id | None = None
    locator: Locator | None = None

    @model_validator(mode='after')
    def owner(self):
        if (self.entry_id is None) == (self.metric_key is None):
            raise ValueError('Select exactly one owner')
        return self


class Source(StrictModel):
    record_id: Id
    label: str
    category: Id
    period: str | None = None
    locator: Locator | None = None
    coverage_role: Literal['contributing', 'sample']


class Period(StrictModel):
    year: int
    start: date
    end: date


class Comparator(StrictModel):
    value: int | float | str
    period: str
    sources: list[Source]


class Metric(StrictModel):
    key: Id
    definition: str
    value: int | float | str | None
    unit: str
    as_of: date
    coverage: dict
    scope: int
    sources: list[Source]
    missing_reason: str | None = None
    numerator: int | None = None
    denominator: int | None = None
    exclusions: dict[str, int] | None = None
    comparator: Comparator | None = None

    def references(self):
        yield from self.sources
        if self.comparator:
            yield from self.comparator.sources


class Overview(Display):
    origin: Literal['deterministic'] = 'deterministic'
    original_text: str
    template_version: str
    as_of: date
    metrics: list[Metric]


class Block(Display):
    block_id: Id
    origin: Literal['manager'] = 'manager'
    type: BlockType = 'paragraph'


class Section(StrictModel):
    key: SectionKey
    title: str
    blocks: list[Block] = Field(default_factory=list)


class ClaimScope(StrictModel):
    level: Literal['employee', 'group', 'suggestion']
    period: Id
    employee_id: int | None = None
    group_id: int | None = None
    group_name: str | None = None
    group_type: str | None = None
    survey_id: int | None = None
    wave: str | None = None
    coverage_notes: str | None = None


class Candidate(Selection):
    type: EvidenceType
    subtype: Id | None = None
    original_text: Id
    sources: list[Source]
    result_ids: list[Id]
    claim_scope: ClaimScope
    intended_section: SectionKey | None = None


class Entry(Candidate, Display):
    entry_id: Id
    origin: Literal['ai'] = 'ai'
    duplicate_key: tuple[str, str]
    added_at: datetime


class Brief(StrictModel):
    brief_id: Id
    review_session_id: Id
    manager_id: int
    employee_id: int
    employee_label: str
    period: Period
    created_at: datetime
    updated_at: datetime
    state: Literal['draft', 'approved'] = 'draft'
    approved_at: datetime | None = None
    overview: Overview
    sections: list[Section]
    evidence: list[Entry] = Field(default_factory=list)
