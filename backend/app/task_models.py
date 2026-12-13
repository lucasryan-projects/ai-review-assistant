"""Task-record selection shared by AI transport and trusted data access."""
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

TaskStatus = Literal['Not Started', 'In Progress', 'Suspended', 'Complete', 'Cancelled']


class TaskSelection(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, frozen=True,
                              hide_input_in_errors=True, revalidate_instances='always')
    status: TaskStatus | None
    completed_from: date | None
    completed_through: date | None
    order: Literal['latest_created', 'latest_completed']

    @model_validator(mode='after')
    def ordered_dates(self):
        if (self.completed_from is not None and self.completed_through is not None
                and self.completed_from > self.completed_through):
            raise ValueError('invalid_date_range')
        return self
