import pytest

from app.source_registry import REGISTRY, citations_valid, reference_from_row


@pytest.mark.parametrize('table,key', [('project_tasks', 'task_id'), ('employee_training', 'training_id')])
def test_reference_uses_mapped_primary_key_and_preserves_null_date(table, key):
    ref = reference_from_row(table, dict(id=4, label='Evidence', status='Complete', date=None))
    assert REGISTRY[table].primary_key == key
    assert ref.record_id == f'{table}:4'
    assert ref.date is None


@pytest.mark.parametrize('table,key', [('unknown', 1), ('project_tasks', '1'), ('employee_training', True)])
def test_invalid_mapping_or_key_rejected(table, key):
    with pytest.raises(ValueError):
        reference_from_row(table, dict(id=key, label='x', status='x', date=None))


def test_citations_are_limited_to_current_evidence():
    assert citations_valid(['project_tasks:1'], ['project_tasks:1'])
    assert not citations_valid(['project_tasks:01'], ['project_tasks:1'])
    assert not citations_valid(['employee_training:1'], ['project_tasks:1'])
    assert not citations_valid([], ['project_tasks:1'])
    assert citations_valid([], [])
