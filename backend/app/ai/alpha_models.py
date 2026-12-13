"""Bounded controller protocol and versioned server-owned result bundle."""
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from ..workspace_models import AnswerResult, Record
from .employee_analytics import AnalyticsResult
from .team_analytics import TeamResult
from .knowledge.models import ItemId, TopicId, ArtifactReference


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError('duplicate_key')
        obj[key] = value
    return obj

Text = Annotated[str, StringConstraints(min_length=1, max_length=1500)]
Citation = Annotated[str, StringConstraints(min_length=1, max_length=240)]
Category = Literal['performance_reviews', 'self_assessments', 'feedback_survey_data', 'manager_notes']
Tool = Literal['task_evidence', 'text_sql', 'evidence_search', 'employee_analytics', 'review_comparison', 'q12_results']


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, hide_input_in_errors=True)


class FixedArgs(Strict):
    pass


class TaskArgs(Strict):
    question: Annotated[str, StringConstraints(min_length=1, max_length=1000)]


class SearchArguments(Strict):
    query: Annotated[str, StringConstraints(min_length=1, max_length=500)]
    categories: list[Category] = Field(min_length=1, max_length=4)


class EmployeeArguments(Strict):
    operation: Literal['task_completion', 'goal_status_completion', 'training_completion']
    window: Literal['all_time'] = 'all_time'


class ReviewArguments(Strict):
    competency: Literal['communication', 'work_quality', 'time_management', 'adaptability', 'overall']
    window: Literal['all_time', 'exact_label'] = 'all_time'
    review_period: Annotated[str, StringConstraints(min_length=1, max_length=180)] | None = None

    @model_validator(mode='after')
    def consistent_window(self):
        if (self.window == 'all_time') != (self.review_period is None):
            raise ValueError('all_time_requires_null_period_exact_label_requires_source_label')
        return self


class Q12Arguments(Strict):
    operation: Literal['discover', 'retrieve', 'compare']
    survey_ids: list[Annotated[int, Field(gt=0, le=2147483647)]] = Field(default_factory=list, max_length=2)
    group_id: Annotated[int, Field(gt=0, le=2147483647)] | None = None
    question_id: Literal['Q01','Q02','Q03','Q04','Q05','Q06','Q07','Q08','Q09','Q10','Q11','Q12'] | None = None


class Call(Strict):
    tool: Tool
    arguments: dict


class InterpretationRequest(Strict):
    items: list[ItemId] = Field(default_factory=list, max_length=3)
    topics: list[TopicId] = Field(default_factory=list, max_length=1)

    @model_validator(mode='after')
    def distinct(self):
        if len(set(self.items)) != len(self.items) or len(set(self.topics)) != len(self.topics):
            raise ValueError('duplicate_interpretation_selection')
        return self


class Plan(Strict):
    kind: Literal['tools']
    calls: list[Call] = Field(min_length=1, max_length=6)
    interpretation: InterpretationRequest | None = None


class Section(Strict):
    text: Text
    citations: list[Citation] = Field(max_length=48)
    result_ids: list[Citation] = Field(default_factory=list, max_length=6)


class Final(Strict):
    kind: Literal['final']
    outcome: Literal['supported', 'unsupported']
    sections: list[Section] = Field(max_length=6)
    discussion_questions: list[Text] = Field(max_length=4)
    data_gaps: list[Text] = Field(max_length=8)


class FixedCall(Strict):
    tool: Literal['task_evidence']
    arguments: FixedArgs


class TaskCall(Strict):
    tool: Literal['text_sql']
    arguments: TaskArgs


class SearchCall(Strict):
    tool: Literal['evidence_search']
    arguments: SearchArguments


class EmployeeCall(Strict):
    tool: Literal['employee_analytics']
    arguments: EmployeeArguments


class ReviewCall(Strict):
    tool: Literal['review_comparison']
    arguments: ReviewArguments


class Q12Call(Strict):
    tool: Literal['q12_results']
    arguments: Q12Arguments


class StructuredPlan(Strict):
    kind: Literal['tools']
    calls: list[FixedCall | TaskCall | SearchCall | EmployeeCall | ReviewCall | Q12Call] = Field(min_length=1, max_length=6)
    interpretation: InterpretationRequest | None = None


class ControllerOutput(Strict):
    action: StructuredPlan | Final


class ExecutionEvent(BaseModel):
    tool: str
    outcome: str
    evidence_count: int
    duration_ms: int
    coverage: str
    operation: str = ''
    result_id: str = ''


class RecordPayload(BaseModel):
    kind: Literal['records'] = 'records'
    records: list[Record]


class PassagePayload(BaseModel):
    kind: Literal['passages'] = 'passages'
    records: list[Record]
    categories: list[dict]


class EmployeePayload(BaseModel):
    kind: Literal['employee_metric'] = 'employee_metric'
    result: AnalyticsResult
    unit: Literal['percent'] = 'percent'


class ReviewPayload(BaseModel):
    kind: Literal['review_comparison'] = 'review_comparison'
    result: TeamResult
    unit: Literal['rating_points'] = 'rating_points'


class Q12Payload(BaseModel):
    kind: Literal['q12_records'] = 'q12_records'
    result: TeamResult
    mean_unit: Literal['rating_points'] = 'rating_points'
    percentage_unit: Literal['percentage_points'] = 'percentage_points'


class ChangePayload(Q12Payload):
    kind: Literal['q12_change'] = 'q12_change'


class ToolResult(BaseModel):
    model_config = ConfigDict(extra='forbid')
    result_id: str
    tool: Tool
    operation: str
    selection: dict
    outcome: str
    coverage: str
    gaps: list[str]
    source_ids: list[str]
    payload: Annotated[RecordPayload | PassagePayload | EmployeePayload | ReviewPayload | Q12Payload | ChangePayload, Field(discriminator='kind')]


class AnswerComponent(BaseModel):
    kind: Literal['records', 'passages', 'employee_metric', 'review_comparison', 'q12_records', 'q12_change', 'mixed', 'limitation']
    text: str
    result_ids: list[str]
    source_ids: list[str]


class GuidanceProvenance(BaseModel):
    status: Literal['available','partial','unavailable','omitted']
    schema_version: str = 'q12-knowledge.v1'
    knowledge_version: str = '1.0.0'
    entries: list[str] = Field(default_factory=list)
    supporting_artifacts: list[ArtifactReference] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    omitted_detail: bool = False


class AlphaAnswerResult(AnswerResult):
    mode: Literal['alpha']  # Public orchestration.v1 rendering discriminator.
    assistant_generation: Literal['beta'] = 'beta'
    orchestrator_version: Literal['v2'] = 'v2'
    sections: list[Section]
    execution: list[ExecutionEvent]
    model_calls: int
    controller_turns: int
    outcome: Literal['supported', 'unsupported']
    schema_version: Literal['orchestration.v1'] = 'orchestration.v1'
    results: list[ToolResult] = Field(default_factory=list)
    components: list[AnswerComponent] = Field(default_factory=list)
    partial: bool = False
    interpretation: GuidanceProvenance | None = None
