"""Server-owned constraints for one integrated controller decision."""
from dataclasses import dataclass
from ..services.analytics import DEFINITIONS
from ..source_registry import NARRATIVE_REGISTRY


@dataclass(frozen=True)
class TurnCapabilities:
    tools: tuple[str, ...]
    employee_operations: tuple[str, ...]
    narrative_categories: tuple[str, ...]
    references: frozenset[tuple[int, int, str]]
    prior_tools: tuple[str, ...]
    result_kinds: frozenset[str]
    turns_left: int
    dispatches_left: int
    calls_left: int
    final_allowed: bool
    interpretation_enabled: bool
    pending: bool
    correction: str | None
    pending_items: tuple[str, ...]
    pending_topics: tuple[str, ...]

    @property
    def plan_allowed(self):
        return bool(self.tools)

    @property
    def q12_operations(self):
        if not self.pending:
            return ('discover', 'retrieve', 'compare')
        if not self.references:
            return ('discover',)
        pairs = {(g, q) for _, g, q in self.references}
        if len(pairs) < len(self.references):
            return ('discover', 'retrieve', 'compare')
        return ('discover', 'retrieve')


def capabilities(categories, artifacts, observed, *, turns_left, dispatches_left, calls_left,
                 final_only, pending, enabled, correction, selection=None):
    prior = tuple(a.tool for a in artifacts)
    operations = tuple(k for k, d in DEFINITIONS.items() if d.table in categories)
    narratives = tuple(sorted(categories.intersection(NARRATIVE_REGISTRY)))
    allowed = {
        'task_evidence': 'project_tasks' in categories and not {'task_evidence', 'text_sql'}.intersection(prior),
        'text_sql': 'project_tasks' in categories and 'task_evidence' not in prior and calls_left >= 2,
        'evidence_search': bool(narratives),
        'employee_analytics': bool(operations),
        'review_comparison': 'performance_reviews' in categories,
        'q12_results': 'q12_results' in categories,
    }
    tools = tuple(k for k, v in allowed.items() if v and not final_only and (not pending or k == 'q12_results'))
    return TurnCapabilities(tools, operations, narratives, observed, prior,
                            frozenset(a.payload.kind for a in artifacts), turns_left, dispatches_left,
                            calls_left, not pending, enabled and 'q12_results' in categories, pending, correction,
                            tuple(selection.items) if pending and selection else (),
                            tuple(selection.topics) if pending and selection else ())


class TurnPayload(dict):
    """The model sees the dictionary. Local request builders also receive the trusted view."""
    def __init__(self, view, **values):
        super().__init__(**values)
        self.view = view
