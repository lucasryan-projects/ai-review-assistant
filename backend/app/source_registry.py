"""Server-owned provenance mappings; references never grant access."""
from dataclasses import dataclass
from datetime import date
from types import MappingProxyType
from typing import Literal

SourceType = Literal['project_tasks', 'employee_training']

@dataclass(frozen=True)
class SourceMapping:
    table: SourceType
    primary_key: str
    label_column: str
    status_column: str
    date_column: str

REGISTRY = MappingProxyType({
    'project_tasks': SourceMapping('project_tasks', 'task_id', 'title', 'task_status', 'complete_date'),
    'employee_training': SourceMapping('employee_training', 'training_id', 'program_name', 'completion_status', 'completion_date'),
})

@dataclass(frozen=True)
class SourceReference:
    source_type: SourceType
    key: int
    label: str
    status: str
    date: date | None

    @property
    def record_id(self) -> str:
        return f'{self.source_type}:{self.key}'

def reference_from_row(source_type: str, row: dict) -> SourceReference:
    mapping = REGISTRY.get(source_type)
    if mapping is None or type(row['id']) is not int or not -2147483648 <= row['id'] <= 2147483647:
        raise ValueError('Unsupported source or invalid key')
    return SourceReference(mapping.table, row['id'], row['label'], row['status'], row['date'])

def citations_valid(citations: list[str], references: list[str]) -> bool:
    """Check membership in this response's evidence, not authorization or entailment."""
    return set(citations).issubset(references) and (not references or bool(citations))


@dataclass(frozen=True)
class NarrativeMapping:
    table: str
    primary_key: str
    employee_column: str
    fields: tuple[str, ...]
    metadata: tuple[str, ...]


NARRATIVE_REGISTRY = MappingProxyType({
    'performance_reviews': NarrativeMapping('performance_reviews', 'review_id', 'employee_id',
        ('comments_work_quality', 'comments_time_mgmt', 'comments_comm', 'comments_adapt',
         'comments_overall', 'development_areas'), ('review_period',)),
    'self_assessments': NarrativeMapping('self_assessments', 'assessment_id', 'employee_id',
        ('major_accomplishments', 'challenges_encountered', 'goal_reflections', 'skills_developed',
         'areas_for_improvement', 'career_interests', 'requested_support'),
        ('submission_date', 'review_period')),
    'feedback_survey_data': NarrativeMapping('feedback_survey_data', 'survey_id', 'subject_employee_id',
        ('feedback_text',), ('survey_date', 'feedback_period')),
    'manager_notes': NarrativeMapping('manager_notes', 'note_id', 'employee_id',
        ('observation_text',), ('recorded_date', 'observed_date')),
})


@dataclass(frozen=True)
class NarrativeReference:
    source_type: str
    key: int
    field: str
    start: int
    end: int
    label: str
    # Original naive PostgreSQL timestamps and period strings; no inferred date.
    metadata: tuple[tuple[str, object], ...]

    @property
    def record_id(self) -> str:
        return f'{self.source_type}:{self.key}'

    @property
    def passage_id(self) -> str:
        return f'{self.record_id}:{self.field}:{self.start}:{self.end}'


@dataclass(frozen=True)
class AnalyticsReference:
    """Minimal row metadata; goal dates are source timestamps, never completion dates."""
    source_type: str
    key: int
    label: str
    status: str | None
    metadata: tuple[tuple[str, object], ...]

    @property
    def record_id(self) -> str:
        return f'{self.source_type}:{self.key}'


@dataclass(frozen=True)
class ReviewRatingReference:
    key: int
    employee_id: int
    owner: Literal['subject', 'peer']
    rating: float | None
    review_period: str
    period_truncated: bool = False

    @property
    def record_id(self) -> str:
        return f'performance_reviews:{self.key}'


@dataclass(frozen=True)
class Q12Reference:
    survey_id: int
    group_id: int
    question_id: str

    @property
    def record_id(self) -> str:
        return f'q12_results:survey={self.survey_id}:group={self.group_id}:question={self.question_id}'
