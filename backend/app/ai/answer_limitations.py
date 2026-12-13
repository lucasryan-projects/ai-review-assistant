"""Server-owned explanations of tool gaps, separate from cited factual findings."""
from .alpha_models import ToolResult


def has_finding(result: ToolResult) -> bool:
    """A valid zero/null metric is useful even without illustrative source rows."""
    if result.operation == 'discover':
        return False
    p = result.payload
    if p.kind in ('records', 'passages'):
        return bool(result.source_ids)
    if p.kind == 'employee_metric':
        return result.outcome == 'success' and p.result.metric is not None
    if p.kind == 'review_comparison':
        return result.outcome == 'success' and p.result.review is not None
    return bool(p.result.q12 or p.result.change)


def limitation_text(result: ToolResult) -> str | None:
    # Labels come from the registered operation, never model prose or source text.
    label = {
        'task_evidence': 'The recent task lookup',
        'text_sql': 'The selected task lookup',
        'evidence_search': 'The written-evidence search',
        'employee_analytics': {
            'task_completion': 'The task completion calculation',
            'goal_status_completion': 'The goal status completion calculation',
            'training_completion': 'The training completion calculation',
        }.get(result.operation, 'The completion calculation'),
        'review_comparison': 'The recorded review comparison',
        'q12_results': 'The survey lookup or comparison',
    }[result.tool]
    if result.outcome != 'success':
        status = 'is not supported for this selection' if result.outcome == 'unsupported' else 'could not be completed'
        context = ' Any returned records provide context only; they do not establish the requested result.' if has_finding(result) else ''
        return f'{label} {status}.{context} This does not establish absence of records or a zero value.'
    if result.operation == 'discover' and result.source_ids:
        return None
    if has_finding(result):
        return None
    if result.payload.kind in ('records', 'passages', 'q12_records'):
        return f'{label} returned no matching records within its retrieval limits. This does not establish absence of relevant records.'
    return f'{label} returned no usable calculation. A missing result is not a zero value.'
