"""Versioned all-time status calculations, shared by overview and analytics node."""
from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True)
class Definition:
    operation: str
    table: str
    key: str
    label: str
    status: str
    ordering: str
    dates: tuple[str, ...]
    statuses: tuple[str, ...]
    completed: str
    excluded: str
    text: str
    nullable_status: bool = False

    @property
    def definition_id(self):
        return self.operation + ':v1'


DEFINITIONS = MappingProxyType({d.operation: d for d in (
    Definition('task_completion', 'project_tasks', 'task_id', 'title', 'task_status',
        'created_date', ('complete_date',),
        ('Not Started', 'In Progress', 'Suspended', 'Complete', 'Cancelled'),
        'Complete', 'Cancelled', 'Complete / all non-Cancelled assigned tasks; Suspended included.'),
    Definition('goal_status_completion', 'employee_goals', 'goal_id', 'goal_description',
        'complete_status', 'goal_id', ('start_date', 'end_date'),
        ('Not Started', 'In Progress', 'Completed', 'Cancelled'), 'Completed', 'Cancelled',
        'Completed / (Not Started + In Progress + Completed) goal records; Cancelled and null status excluded.', True),
    Definition('training_completion', 'employee_training', 'training_id', 'program_name',
        'completion_status', 'assigned_date', ('completion_date',),
        ('Not started', 'In progress', 'Completed', 'Withdrawn', 'Expired'),
        'Completed', 'Withdrawn', 'Completed / all non-Withdrawn training assignments; Expired included.'),
)})


class DataContractError(ValueError):
    pass


@dataclass(frozen=True)
class StatusMetric:
    total: int
    completed: int
    denominator: int
    excluded: int
    unknown: int
    completion_pct: float | None
    statuses: tuple[tuple[str | None, int], ...]
    definition: str
    gaps: tuple[str, ...]


def calculate(definition: Definition, counts) -> StatusMetric:
    statuses = {}
    for row in counts:
        status, count = row['status'], row['count']
        if (status not in definition.statuses and not (status is None and definition.nullable_status)
                or type(count) is not int or count < 0 or status in statuses):
            raise DataContractError('invalid_status_counts')
        statuses[status] = count
    total = sum(statuses.values())
    unknown = statuses.get(None, 0)
    excluded = statuses.get(definition.excluded, 0)
    denominator = total - excluded - unknown
    completed = statuses.get(definition.completed, 0)
    gaps = []
    if not total:
        gaps.append('No assigned records are available.')
    elif not denominator:
        gaps.append('All records have excluded or unknown status; no eligible denominator.')
    if unknown:
        gaps.append('Some goal statuses are unknown; these records are excluded from the denominator.')
    return StatusMetric(total, completed, denominator, excluded, unknown,
        round(completed / denominator * 100, 1) if denominator else None,
        tuple((s, statuses[s]) for s in (*definition.statuses, None) if s in statuses),
        definition.text, tuple(gaps))
