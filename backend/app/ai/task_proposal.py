"""TASK-108 proposal contracts; proposals alone are never retrieved evidence."""
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from ..task_models import TaskSelection, TaskStatus

MAX_PROPOSAL_BYTES = 4096


class Question(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, frozen=True, hide_input_in_errors=True)
    question: str = Field(min_length=1, max_length=1000)

    @model_validator(mode='after')
    def nonblank(self):
        if not self.question.strip():
            raise ValueError('invalid_question')
        return self


class TaskProposal(TaskSelection):
    """Model may choose filters and ordering, never SQL, identity or bounds."""
    operation: Literal['task_records']


class UnsupportedProposal(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, frozen=True, hide_input_in_errors=True)
    operation: Literal['unsupported']
    gap: Literal['source_not_supported', 'metric_not_defined', 'period_not_defined', 'policy']


class ProposalResult(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, frozen=True, hide_input_in_errors=True)
    status: Literal['proposed', 'unsupported', 'invalid', 'denied', 'unavailable']
    proposal: TaskProposal | None = None
    gap: Literal['source_not_supported', 'metric_not_defined', 'period_not_defined', 'policy',
                 'invalid_proposal', 'configuration_gate', 'scope_denied'] | None = None
    coverage: Literal['proposal_only_no_evidence'] = 'proposal_only_no_evidence'

    @model_validator(mode='after')
    def consistent(self):
        if (self.status == 'proposed') != (self.proposal is not None):
            raise ValueError('invalid_result')
        if (self.status == 'proposed') == (self.gap is not None):
            raise ValueError('invalid_result')
        return self


def parse_proposal(payload: bytes) -> ProposalResult:
    """Validate bounded untrusted JSON; never return input or validation details."""
    if type(payload) is not bytes or len(payload) > MAX_PROPOSAL_BYTES:
        return ProposalResult(status='invalid', gap='invalid_proposal')
    try:
        proposal = TaskProposal.model_validate_json(payload)
        return ProposalResult(status='proposed', proposal=proposal)
    except (ValidationError, ValueError):
        pass
    try:
        unsupported = UnsupportedProposal.model_validate_json(payload)
        return ProposalResult(status='unsupported', gap=unsupported.gap)
    except (ValidationError, ValueError):
        return ProposalResult(status='invalid', gap='invalid_proposal')


def repairable_proposal(payload: bytes) -> bool:
    """Only bounded malformed JSON or known task-schema value/missing-key errors.

    Extra keys and unknown operations may be scope/policy bypasses; never repair.
    """
    if type(payload) is not bytes or len(payload) > MAX_PROPOSAL_BYTES:
        return False
    try:
        value = json.loads(payload)
    except (ValueError, UnicodeError, RecursionError):
        return True
    return (type(value) is dict and value.get('operation') == 'task_records'
            and not set(value) - set(TaskProposal.model_fields))
