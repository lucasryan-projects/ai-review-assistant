"""Offline deterministic guidance; the orchestrator owns authorization and deadlines."""
from time import monotonic
from pydantic import ValidationError
from .knowledge.models import (SelectionInput, SelectionOutput, SelectedItem,
    KnowledgeReference, ArtifactReference)
from .alpha_models import GuidanceProvenance


def load_knowledge():
    # Even importing the orchestrator does not import/load the optional asset.
    from .knowledge.loader import load_knowledge as load
    return load()


def unavailable():
    return SelectionOutput(status='unavailable', limitations=(
        'Q12 interpretation guidance is unavailable for this selection; recorded evidence remains separate.',))


def retrieval_required():
    return SelectionOutput(status='unavailable', limitations=(
        'Q12 interpretation was not supplied because relevant recorded Q12 results were not retrieved.',))


def relevant_items(selection):
    if selection.items:
        return set(selection.items)
    if selection.topics:
        loaded = load_knowledge()
        if loaded.status == 'available':
            return {i for t in loaded.snapshot.topics if t.id in selection.topics for i in t.items}
    return set()


def awaiting_retrieval(selection, artifacts):
    """Unattempted retrieval is pending, not a failed guidance selection.

    This asks the existing controller to choose retrieval; it dispatches nothing
    and grants no eligibility. An attempted relevant retrieval (even empty/failed)
    ends this state so genuine unavailable evidence is not retried automatically.
    """
    relevant = relevant_items(selection)
    attempted = any(a.tool == 'q12_results' and a.operation in ('retrieve','compare')
        and a.selection.get('question_id') in (None, *relevant) for a in artifacts)
    discoveries = [a for a in artifacts if a.tool == 'q12_results' and a.operation == 'discover'
        and a.selection.get('question_id') in (None, *relevant)]
    if discoveries and not any(a.payload.result.q12 for a in discoveries):
        return False  # An empty/failed selector lookup is not an automatic retry loop.
    return bool(relevant) and not attempted


def select(request: SelectionInput, *, deadline: float) -> SelectionOutput:
    """Explicit items first; otherwise resource topic order. Never order by scores.

    Only exact pinned resource text is copied. Degrade suggestions then trailing
    items, preserving complete item limits and all six rules. No narrative inputs.
    """
    if not request.items and not request.topics:
        return SelectionOutput(status='omitted')
    if monotonic() >= deadline:
        return unavailable()
    loaded = load_knowledge()
    if loaded.status != 'available':
        return unavailable()
    snapshot = loaded.snapshot
    topic = next((t for t in snapshot.topics if t.id in request.topics), None)
    wanted = request.items or topic.items
    eligible = {a.reference.question_id for a in request.artifacts}
    chosen = [i for i in wanted if i in eligible][:3]
    if not chosen:
        return unavailable()
    topic_missing = topic is not None and not set(chosen).intersection(topic.items)
    if topic_missing:
        topic = None  # Explicit items cannot authorize unrelated topic guidance.
    entries = {i.id: i for i in snapshot.items}
    selected = tuple(SelectedItem(item_id=i, knowledge=KnowledgeReference(entry_id=entries[i].entry_id),
        meaning=entries[i].meaning, need=entries[i].need, hierarchy=entries[i].hierarchy,
        limits=entries[i].limits, artifacts=tuple(a for a in request.artifacts if a.reference.question_id == i))
        for i in chosen)
    suggestions = tuple(s for i in chosen for s in entries[i].questions)[:2]
    standing_caveats = {'group_context_not_individual_response', 'synthetic_benchmark',
                        'two_recorded_snapshots_not_continuous_trend_or_stable_panel'}
    partial = topic_missing or set(chosen) != set(wanted) or any(
        a.coverage == 'partial' or set(a.gaps) - standing_caveats for i in selected for a in i.artifacts)
    omitted = False
    while selected:
        limitations = ('Q12 guidance covers only returned selected items; missing context, record caveats or omitted detail limit interpretation.',) if partial or omitted else ()
        try:
            result = SelectionOutput(status='partial' if partial or omitted else 'available',
                items=selected, topic=topic.id if topic else None, topic_context=topic, rules=snapshot.rules,
                suggestions=suggestions, limitations=limitations, omitted_detail=omitted)
            return result if monotonic() < deadline else unavailable()
        except ValidationError:
            if suggestions:
                suggestions = ()
            else:
                selected = selected[:-1]
            omitted = True
    return unavailable()


def authorized_input(selection, artifacts, evidence, categories, request_id):
    """Build from originals only. Models cannot submit locators, grants or coverage.

    Reject inconsistent server artifacts rather than accepting a shape-valid DTO.
    Discovery never authorizes interpretation, even though it shares payload types.
    Stable ledger order is retained; reference ceiling truncation is disclosed.
    """
    if 'q12_results' not in categories:
        return None
    relevant = relevant_items(selection)
    refs = []
    for artifact in artifacts:
        if artifact.tool != 'q12_results' or artifact.operation not in ('retrieve','compare'):
            continue
        if not artifact.result_id.startswith(f'result:{request_id}:'):
            raise ValueError('cross_request_guidance')
        if artifact.payload.kind not in ('q12_records','q12_change'):
            raise ValueError('invalid_guidance_artifact')
        result = artifact.payload.result
        if (result.status != artifact.outcome or artifact.selection.get('operation') != artifact.operation):
            raise ValueError('invalid_guidance_artifact')
        if result.status != 'success' and not (artifact.operation == 'compare' and result.status in ('unavailable','unsupported')):
            continue
        for row in result.q12:
            r = row.reference
            if r.question_id not in relevant:
                continue
            source = evidence.get(r.record_id)
            if (r.record_id not in artifact.source_ids or source is None or source.category != 'q12_results'
                or any(source.fields.get(k) != getattr(r,k) for k in ('survey_id','group_id','question_id'))
                or artifact.selection.get('question_id') not in (None,r.question_id)
                or artifact.selection.get('group_id') not in (None,r.group_id)
                or artifact.selection.get('survey_ids') and r.survey_id not in artifact.selection['survey_ids']):
                raise ValueError('invalid_guidance_source')
            gaps = tuple(dict.fromkeys((*row.gaps, *artifact.gaps)))
            # Long original caveats are retained in factual results. Never copy labels
            # or arbitrary text into policy; the handoff conveys bounded coverage.
            if len(gaps) > 12 or any(len(g) > 600 for g in gaps):
                return None
            refs.append(ArtifactReference(result_id=artifact.result_id, reference=r,
                coverage='partial' if artifact.coverage != 'complete_selection' or result.status != 'success' else 'complete_selection',
                gaps=gaps))
    if not refs:
        return None
    # Select only relevant refs before bounding, so earlier unrelated rows cannot
    # crowd an explicit item out. Topic candidates follow resource selection later.
    if selection.items:
        refs = [a for a in refs if a.reference.question_id in selection.items]
    if not refs:
        return None
    if len(refs) > 12:
        refs = [a.model_copy(update={'coverage':'partial'}) for a in refs[:12]]
    return SelectionInput(items=tuple(selection.items), topics=tuple(selection.topics), artifacts=tuple(refs))


def provenance(output):
    return GuidanceProvenance(status=output.status,
        entries=[*(i.knowledge.entry_id for i in output.items),
                 *([output.topic] if output.topic else []), *(r.id for r in output.rules)],
        supporting_artifacts=[a for i in output.items for a in i.artifacts],
        limitations=list(output.limitations), omitted_detail=output.omitted_detail)


def validate_delivery(output, request, *, deadline):
    """Reconstruct from the pinned snapshot and original input; shapes grant nothing."""
    if output.status in ('available','partial') and (request is None or output != select(request, deadline=deadline)):
        return unavailable()
    return output
