"""Typed manager record, engagement and bounded preparation contracts."""
from datetime import date
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictFloat, StrictStr
from .demo_models import EmployeeSummary

class Record(BaseModel):
    record_id: str
    category: str
    title: str
    status: str | None = None
    date: str | None = None
    # Preserve locator integers and flags when nested beside typed float metrics
    # in API response unions; never coerce offsets/IDs or booleans into floats.
    fields: dict[str, StrictStr | StrictBool | StrictInt | StrictFloat | None]

class RecordBundle(BaseModel):
    employee: EmployeeSummary
    records: list[Record]
    counts: dict[str, int]
    gaps: list[str]

class WorkspaceQuestion(BaseModel):
    model_config = ConfigDict(extra='forbid')
    question: str = Field(min_length=1, max_length=2000)
    q12_context: StrictBool = True

class WorkspaceAnswer(BaseModel):
    model_config = ConfigDict(extra='forbid')
    answer: str
    discussion_questions: list[str]
    data_gaps: list[str]
    cited_record_ids: list[str]

class AnswerResult(BaseModel):
    content: WorkspaceAnswer
    sources: list[Record]
    mode: Literal['simulated','openai']


class EngagementDistribution(BaseModel):
    status: Literal['available', 'incomplete', 'empty', 'inconsistent']
    percentages: list[float] | None = Field(default=None, min_length=5, max_length=5,
        description='Shares for scores 1 through 5 using the recorded item response_count; null unless all counts reconcile with a positive total.')


class EngagementCompanyComparison(BaseModel):
    mean_score: float | None = None
    difference_pct: float | None = Field(default=None,
        description='(Selected mean - same-wave company mean) / company mean * 100; null for missing means or a zero company mean.')
    included_mean_count: int = 0


class EngagementItem(BaseModel):
    question_id: str
    text: str
    engagement_need: str | None
    mean_score: float | None
    top_box_pct: float | None
    benchmark_pct: float | None
    response_count: int | None
    score_1_count: int | None
    score_2_count: int | None
    score_3_count: int | None
    score_4_count: int | None
    score_5_count: int | None
    is_suppressed: bool
    response_distribution: EngagementDistribution | None = None
    company_comparison: EngagementCompanyComparison | None = None


class EngagementCategory(BaseModel):
    category_id: str
    label: str
    question_ids: list[str]
    mean_score: float | None
    included_mean_count: int
    company_comparison: EngagementCompanyComparison | None = None


class EngagementResult(BaseModel):
    group_id: int
    survey_id: int
    items: list[EngagementItem]
    category_aggregates: list[EngagementCategory] = Field(default_factory=list)
    engagement_mean: float | None = Field(default=None, description='Unweighted mean of non-null item means for this group and survey; null when none are available.')
    scored_item_count: int = Field(default=0, description='Number of recorded item means included in engagement_mean.')
    previous_survey_id: int | None = None
    previous_mean_delta: float | None = Field(default=None, description='Current minus preceding survey grand mean for this same group, in rating points.')
    company_mean_delta: float | None = Field(default=None, description='Selected group minus Company grand mean for the same survey, in rating points.')
    strongest: list[str] = Field(default_factory=list)
    opportunities: list[str] = Field(default_factory=list)
    fours: list[str] = Field(default_factory=list)


class EngagementGroup(BaseModel):
    group_id: int
    group_name: str
    group_type: str


class EngagementSurvey(BaseModel):
    survey_id: int
    reporting_period: str
    respondent_count: int | None = Field(default=None, ge=0, description='Stored respondent total across the entire survey wave, not a selected group or question count.')
    start_date: date | None = None
    end_date: date | None = None


class EngagementBundle(BaseModel):
    groups: list[EngagementGroup]
    surveys: list[EngagementSurvey]
    results: list[EngagementResult]
    scope_note: str
    truncated: bool
