"""Prepared, read-only Team Overview interpretations. Private evidence stays in the store."""
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
from typing import Literal, NamedTuple

from pydantic import BaseModel, ConfigDict
from .store import publication_lock, publish
from ..ai.alpha import CATEGORIES
from ..ai.q12_interpretation import load_knowledge
from ..ai.task_generation import GenerationUnavailable
from ..services.access import Actor, DemoError, PERSONAS, require_manager
from ..services.q12_findings import Candidate, PANELS, VERSION, analyze

INSTRUCTIONS = (
    'Select a complementary set for a manager preparing a team discussion. For each nonempty list '
    'prefer the first candidate unless another adds distinct evidence. Use different items when possible. '
    'Copy candidate_id, metric_id and one permitted narrative verbatim. Use null for supporting_candidate_id '
    'unless an eligible supporting item is explicitly offered. Return null for empty lists.'
)


@dataclass(frozen=True)
class TeamScope:
    actor: Actor
    group_id: int
    survey_id: int
    categories: frozenset[str] = CATEGORIES


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Choice(Strict):
    candidate_id: str
    metric_id: str
    supporting_candidate_id: str | None
    narrative: str


class Selection(Strict):
    strengths: Choice | None
    focus: Choice | None
    watch: Choice | None

    @classmethod
    def provider_schema(cls, options):
        # Each branch couples the permitted text to its source and metric.
        panels = {}
        for panel, candidates in options.items():
            branches = []
            for candidate in candidates:
                pairs = [(None, candidate['narratives'])]
                if 'supporting_candidate_id' in candidate:
                    pairs.append((candidate['supporting_candidate_id'], [candidate['supporting_narrative']]))
                for support, narratives in pairs:
                    fields = {
                        'candidate_id': {'type': 'string', 'enum': [candidate['candidate_id']]},
                        'metric_id': {'type': 'string', 'enum': [candidate['metric_id']]},
                        'supporting_candidate_id': {'type': 'string', 'enum': [support]} if support else {
                            'type': 'null'},
                        'narrative': {'type': 'string', 'enum': narratives},
                    }
                    branches.append({'type': 'object', 'properties': fields, 'required': list(fields),
                                     'additionalProperties': False})
            panels[panel] = {'anyOf': branches} if branches else {'type': 'null'}
        return {'type': 'object', 'properties': panels, 'required': list(panels), 'additionalProperties': False}


class Finding(Strict):
    state: Literal['available', 'no_pattern', 'insufficient']
    item: str | None = None
    supporting_item: str | None = None
    metric_id: str | None = None
    units: Literal['scale points', 'percent', 'percentage points'] | None = None
    wave_dates: tuple[tuple[str, str], ...] = ()
    value: float | None = None
    label: str | None = None
    narrative: str | None = None
    periods: tuple[str, ...] = ()
    reference: str | None = None
    evidence_level: Literal['descriptive', 'preliminary'] | None = None


class TeamSet(Strict):
    group_id: int
    survey_id: int
    method: Literal['model', 'rules']
    version: str
    guidance_version: str
    strengths: Finding
    focus: Finding
    watch: Finding


class Saved(Strict):
    manager_id: int
    generated_at: datetime
    fingerprint: str
    rows: list[dict]
    analysis: dict
    selection: Selection
    result: TeamSet


class TeamEvidence(NamedTuple):
    fingerprint: str
    rows: list[dict]
    options: dict[str, list[Candidate]]
    coverage: dict[str, int]
    guidance_version: str
    audit: dict


def resolve(store, scope):
    require_manager(scope.actor)
    if PERSONAS.get(scope.actor.employee_id) != scope.actor.role or 'q12_results' not in scope.categories:
        raise DemoError(403, 'insight_access_denied', 'Insight category unavailable.')
    rows = store.workspace.repository.team_insight_rows(scope.actor, scope.group_id, scope.survey_id)
    loaded = load_knowledge()
    if loaded.status != 'available':
        raise GenerationUnavailable(reason='guidance_unavailable')
    snapshot = loaded.snapshot
    options, coverage, audit = analyze(rows, scope.survey_id, {i.id: i for i in snapshot.items})
    choices = payload(options)
    inputs = [VERSION, INSTRUCTIONS, scope.actor.employee_id, scope.group_id, scope.survey_id, rows,
              snapshot.model_dump(mode='json'), choices, Selection.provider_schema(choices), coverage]
    fingerprint = sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()
    return TeamEvidence(fingerprint, rows, options, coverage, snapshot.knowledge_version, audit)


def supporting(options, c):
    return next((s for s in options if c.panel == 'strengths' and s.item != c.item
                 and s.hierarchy == c.hierarchy and s.metric == c.metric and not s.preliminary and not c.preliminary), None)


def payload(options):
    result = {}
    for panel, candidates in options.items():
        result[panel] = []
        for c in candidates:
            companion = supporting(candidates, c)
            entry = dict(candidate_id=c.id, metric_id=c.metric, narratives=list(c.claims))
            if c.publish_value:
                entry.update(value=round(c.value, 2), label=c.label.split(' since ')[0])
            entry.update(evidence_level='preliminary' if c.preliminary else 'descriptive', reference=c.reference)
            if companion:
                entry.update(supporting_candidate_id=companion.id,
                             supporting_narrative=c.claims[0] + f' {companion.item} also scored highly.')
            result[panel].append(entry)
    return result


def assemble(scope, evidence, selection):
    panels = {}
    for panel in PANELS:
        choice = getattr(selection, panel)
        choices = evidence.options[panel]
        if not choices and choice is None:
            panels[panel] = Finding(state='no_pattern' if evidence.coverage[panel] == 12 else 'insufficient')
            continue
        c = next((c for c in choices if choice and c.id == choice.candidate_id), None)
        if not c or c.metric != choice.metric_id:
            raise GenerationUnavailable(reason='model_response_invalid')
        companion = None
        allowed = c.claims
        if choice.supporting_candidate_id:
            companion = supporting(choices, c)
            if not companion or companion.id != choice.supporting_candidate_id:
                raise GenerationUnavailable(reason='model_response_invalid')
            allowed = [c.claims[0] + f' {companion.item} also scored highly.']
        if choice.narrative not in allowed:
            raise GenerationUnavailable(reason='model_response_invalid')
        units = 'percentage points' if 'percentage points' in c.label else 'percent' if '%' in c.label else 'scale points'
        dates = {r['survey_id']: (r['start_date'], r['end_date']) for r in evidence.rows}
        panels[panel] = Finding(state='available', metric_id=c.metric if c.publish_value else None,
                                units=units if c.publish_value else None,
                                wave_dates=tuple(dict.fromkeys(dates[k[0]] for k in c.sources)), item=c.item,
                                value=c.value if c.publish_value else None, label=c.label if c.publish_value else None,
                                narrative=choice.narrative, periods=c.periods, reference=c.reference,
                                supporting_item=companion.item if companion else None,
                                evidence_level='preliminary' if c.preliminary else 'descriptive')
    return TeamSet(group_id=scope.group_id, survey_id=scope.survey_id, version=VERSION,
                   guidance_version=evidence.guidance_version, method='model' if any(evidence.options.values()) else 'rules', **panels)


def path_for(store, scope):
    return store.directory / f'team-{scope.actor.employee_id}-{scope.group_id}-{scope.survey_id}.json'


def existing(path, scope, evidence):
    try:
        saved = Saved.model_validate_json(path.read_bytes())
        if (saved.manager_id == scope.actor.employee_id and saved.fingerprint == evidence.fingerprint
                and saved.rows == evidence.rows and saved.analysis == json.loads(json.dumps(evidence.audit))
                and saved.result == assemble(scope, evidence, saved.selection)):
            return saved.result
    except (ValueError, OSError, GenerationUnavailable):
        pass
    return None


def read_team(store, scope):
    try:
        evidence = resolve(store, scope)
    except GenerationUnavailable:
        raise DemoError(503, 'team_insights_unavailable', 'Team interpretations are unavailable.') from None
    return existing(path_for(store, scope), scope, evidence)


def prepare_team(store, scope, provider, regenerate=False):
    evidence = resolve(store, scope)
    path = path_for(store, scope)
    with publication_lock(path):
        if resolve(store, scope).fingerprint != evidence.fingerprint:
            raise GenerationUnavailable(reason='evidence_changed')
        current = existing(path, scope, evidence)
        if current and not regenerate:
            return 'already exists', current
        options = evidence.options
        selection = (provider.structured(payload(options), INSTRUCTIONS, Selection) if any(options.values())
                     else Selection(strengths=None, focus=None, watch=None))
        result = assemble(scope, evidence, selection)
        if resolve(store, scope).fingerprint != evidence.fingerprint:
            raise GenerationUnavailable(reason='evidence_changed')
        publish(path, Saved(manager_id=scope.actor.employee_id, generated_at=datetime.now(timezone.utc),
                            fingerprint=evidence.fingerprint, rows=evidence.rows, analysis=evidence.audit, selection=selection,
                            result=result))
        return 'prepared', result
