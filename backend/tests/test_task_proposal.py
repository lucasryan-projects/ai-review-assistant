import json

import pytest
from pydantic import ValidationError

from app.ai.task_proposal import Question, ProposalResult, parse_proposal


def proposal(**overrides):
    return json.dumps(dict(operation='task_records', status=None, completed_from=None,
                           completed_through=None, order='latest_created') | overrides).encode()


def test_valid_and_unsupported():
    result = parse_proposal(proposal(status='Complete', completed_from='2026-01-01',
                                     completed_through='2026-02-01'))
    assert result.status == 'proposed'
    assert result.proposal.completed_from.isoformat() == '2026-01-01'
    assert result.coverage == 'proposal_only_no_evidence'
    result = parse_proposal(b'{"operation":"unsupported","gap":"metric_not_defined"}')
    assert result.status == 'unsupported' and result.proposal is None


@pytest.mark.parametrize('payload', [b'', b'[]', b'null', b'bad', b'\xff', b'x' * 4097,
    proposal(status='Completed'), proposal(status=True), proposal(operation='employees'),
    proposal(completed_from='2026-02-01', completed_through='2026-01-01'),
    proposal(completed_from='yesterday'), proposal(order='random()'),
    proposal(sql='SELECT * FROM employees'), proposal(subject_id=1), proposal(actor_id=60),
    proposal(limit=999), proposal(columns=['description']), proposal(category='notes'),
    b'{"operation":"unsupported","gap":"raw secret error"}',
    b'{"operation":"task_records"}',
])
def test_malformed_or_scope_changing_proposals(payload):
    result = parse_proposal(payload)
    assert result.status == 'invalid' and result.proposal is None
    assert result.gap == 'invalid_proposal'


@pytest.mark.parametrize('question', ['', ' ', 'x' * 1001, 1])
def test_question_bounds(question):
    with pytest.raises(ValidationError):
        Question(question=question)


def test_no_evidence_claim_or_inconsistent_result():
    with pytest.raises(ValidationError):
        ProposalResult(status='proposed')
    with pytest.raises(ValidationError):
        ProposalResult(status='denied', gap='scope_denied', proposal=parse_proposal(proposal()).proposal)
