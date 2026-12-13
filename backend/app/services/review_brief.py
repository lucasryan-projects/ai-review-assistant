"""Single-process Review Brief sessions. All published values are private to the store."""
from collections.abc import Callable
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from functools import partial
from threading import Lock
from time import monotonic
from uuid import uuid4

from ..brief_models import (
    MANAGER_SECTIONS, Block, Blocks, Brief, Candidate, Entry, Initialize, Inspection, Metric, Overview,
    Period, Section, SectionKey, Selection, Source,
)
from ..config import REVIEW_YEAR
from ..repositories.review_brief import BriefRepository
from .brief_overview import annual_snapshot
from .access import Actor, DemoError, unavailable

def uid() -> str:
    return uuid4().hex


def invalid():
    return DemoError(422, 'invalid_demo_request', 'Invalid request fields.')


@dataclass(frozen=True)
class Scope:
    workspace_digest: str
    actor: Actor
    employee_id: int


@dataclass(frozen=True)
class Handle:
    scope: Scope
    session_id: str
    brief_id: str


@dataclass
class Session:
    scope: Scope
    brief: Brief
    last_used: float
    candidates: dict[tuple[str, str], Candidate] = field(default_factory=dict)
    approved: dict | None = None


def profile_snapshot(scope: Scope, profile: str, period: Period, observed: date) -> Overview:
    wording = f'The employee profile lists {profile} as of {observed.isoformat()}.'
    source = Source(record_id=f'employees:{scope.employee_id}', category='profile',
                    label='Employee profile', coverage_role='contributing')
    metric = Metric(key='display_name', definition='Current employee profile name', value=profile,
                    unit='name', as_of=observed, coverage={'as_of': observed}, scope=scope.employee_id,
                    sources=[source])
    return Overview(original_text=wording, display_text=wording, template_version='profile-v1',
                    as_of=observed, metrics=[metric])


SnapshotProvider = Callable[[Scope, str, Period, date], Overview]


class BriefStore:
    def __init__(self, repository: BriefRepository, snapshot: SnapshotProvider | None = None, *,
                 today=date.today, clock=monotonic, now=lambda: datetime.now(timezone.utc)):
        self.repository = repository
        self.snapshot = snapshot or partial(annual_snapshot, repository)
        self.today, self.clock, self.now = today, clock, now
        self._lock = Lock()
        self._sessions: dict[str, Session] = {}
        self._periods: dict[tuple[Scope, int], str] = {}

    def _expire(self):
        expired = [s for s in self._sessions.values() if self.clock() - s.last_used >= 3600]
        for session in expired:
            del self._sessions[session.brief.review_session_id]
            del self._periods[session.scope, session.brief.period.year]

    def sweep(self):
        with self._lock:
            self._expire()

    def _profile(self, scope):
        self._expire()
        profile = self.repository.profile(scope.actor, scope.employee_id)
        if any(s.scope.workspace_digest == scope.workspace_digest and s.scope.actor != scope.actor
               for s in self._sessions.values()):
            raise unavailable()
        return profile

    def _session(self, handle):
        session = self._sessions.get(handle.session_id)
        if session is None or session.scope != handle.scope or session.brief.brief_id != handle.brief_id:
            raise unavailable()
        return session

    def _detail(self, scope, source, profile):
        return self.repository.detail(scope.actor, scope.employee_id, source, profile)

    def _candidate_access(self, scope, candidate, profile):
        claim = candidate.claim_scope
        suggestion = candidate.type in ('discussion_question', 'proposed_action')
        if not candidate.sources and not (suggestion and claim.level == 'suggestion'):
            raise unavailable()
        if claim.level == 'employee' and claim.employee_id != scope.employee_id:
            raise unavailable()
        if candidate.type == 'engagement_insight' and claim.level != 'group':
            raise unavailable()
        group_verified = False
        for source in candidate.sources:
            detail = self._detail(scope, source, profile)
            if source.locator and detail.get('passage') != candidate.original_text:
                raise unavailable()
            if source.category == 'q12_results':
                if (claim.level != 'group' or
                        (claim.group_id, claim.group_name, claim.group_type, claim.survey_id, claim.wave) !=
                        (detail['group_id'], detail['group_name'], detail['group_type'], detail['survey_id'], detail['wave'])):
                    raise unavailable()
                group_verified = True
        if claim.level == 'group' and not group_verified:
            raise unavailable()

    def _visible(self, scope, brief, profile):
        seen = set()
        for metric in brief.overview.metrics:
            for source in metric.references():
                # A contributing row can support several ratings or profile facts.
                identity = (source.category, source.record_id, source.locator.model_dump_json() if source.locator else None)
                if identity not in seen:
                    self._detail(scope, source, profile)
                    seen.add(identity)
        for entry in brief.evidence:
            self._candidate_access(scope, entry, profile)

    def initialize(self, scope: Scope, body: Initialize) -> tuple[Brief, bool]:
        with self._lock:
            profile = self._profile(scope)
            observed = self.today()
            year = REVIEW_YEAR
            if body.review_session_id is not None:
                session = self._session(Handle(scope, body.review_session_id, body.brief_id))
            else:
                session = self._sessions.get(self._periods.get((scope, year)))
            if session:
                self._visible(scope, session.brief, profile)
                session.last_used = self.clock()
                return session.brief.model_copy(deep=True), False
            period = Period(year=year, start=date(year, 1, 1), end=date(year, 12, 31))
            try:
                overview = self.snapshot(scope, profile, period, observed)
                timestamp = self.now()
                brief = Brief(brief_id=uid(), review_session_id=uid(), manager_id=scope.actor.employee_id,
                              employee_id=scope.employee_id, employee_label=profile, period=period,
                              created_at=timestamp, updated_at=timestamp, overview=overview,
                              sections=[Section(key=k, title=t) for k, t in MANAGER_SECTIONS])
                self._visible(scope, brief, profile)
            except DemoError:
                raise
            except Exception:
                raise DemoError(503, 'snapshot_unavailable', 'Employee overview unavailable.') from None
            self._sessions[brief.review_session_id] = Session(scope, brief.model_copy(deep=True), self.clock())
            self._periods[scope, year] = brief.review_session_id
            return brief, True

    @contextmanager
    def _access(self, handle, *, disclose_brief=True):
        with self._lock:
            profile = self._profile(handle.scope)
            session = self._session(handle)
            if disclose_brief:
                self._visible(handle.scope, session.brief, profile)
            yield session, profile
            session.last_used = self.clock()

    def fetch(self, handle: Handle) -> Brief:
        with self._access(handle) as (session, _):
            return session.brief.model_copy(deep=True)

    def approved_snapshot(self, handle: Handle) -> dict:
        """Authorize the current sources and detach the approved document under the lock."""
        with self._access(handle) as (session, _):
            if session.brief.state != 'approved' or session.approved is None:
                raise DemoError(409, 'brief_state_conflict', 'Approve this brief before downloading.')
            return deepcopy(session.approved)

    def candidate_period(self, handle: Handle) -> str:
        with self._lock:
            self._profile(handle.scope)
            session = self._session(handle)
            if session.brief.state != 'draft':
                raise unavailable()
            return str(session.brief.period.year)

    def candidate_detail(self, handle: Handle, source: Source):
        with self._lock:
            profile = self._profile(handle.scope)
            self._session(handle)
            return self._detail(handle.scope, source, profile)

    def register(self, handle: Handle, candidate: Candidate):
        """Internal only. TASK-404 establishes item-level factual support before calling."""
        with self._access(handle, disclose_brief=False) as (session, profile):
            if session.brief.state != 'draft':
                raise unavailable()
            self._candidate_access(handle.scope, candidate, profile)
            key = (candidate.turn_id, candidate.candidate_id)
            if key in session.candidates and session.candidates[key] != candidate:
                raise unavailable()
            session.candidates[key] = candidate.model_copy(deep=True)

    def inspect(self, handle: Handle, body: Inspection):
        with self._access(handle) as (session, profile):
            brief = session.brief
            sources = [s for m in brief.overview.metrics if body.metric_key == m.key
                       for s in m.references()]
            owner = next((entry for entry in brief.evidence if body.entry_id == entry.entry_id), None)
            if owner:
                sources.extend(owner.sources)
            for source in sources:
                if source.record_id == body.record_id and body.locator == source.locator:
                    detail = self._detail(handle.scope, source, profile)
                    if owner and source.locator and detail.get('passage') != owner.original_text:
                        raise unavailable()
                    return dict(source=source.model_copy(deep=True), detail=detail)
            raise unavailable()

    def _change(self, handle, edit: Callable, *, selection=None, reopen=False, approver_name: str | None = None):
        with self._access(handle) as (session, profile):
            current = session.brief
            if (current.state == 'approved') != reopen:
                raise DemoError(409, 'brief_state_conflict', 'Operation unavailable in this state.')
            candidate = None
            if selection:
                key = (selection.turn_id, selection.candidate_id)
                candidate = session.candidates.get(key)
                if candidate is None:
                    raise unavailable()
                self._candidate_access(handle.scope, candidate, profile)
                if any(entry.duplicate_key == key for entry in current.evidence):
                    return current.model_copy(deep=True)
            working = current.model_copy(deep=True)
            working.updated_at = self.now()
            edit(working, candidate)
            if working.state == 'approved':
                session.approved = working.model_dump(mode='json', exclude={
                    'overview': {'original_text'}, 'evidence': {'__all__': {'original_text'}},
                })
                session.approved['approved_by'] = approver_name
            else:
                session.approved = None
            session.brief = working
            return working.model_copy(deep=True)

    def edit_overview(self, handle, text):
        def edit(brief, _):
            brief.overview.display_text = text
        return self._change(handle, edit)

    def blocks(self, handle, key: SectionKey, body: Blocks):
        def edit(brief, _):
            section = next(s for s in brief.sections if s.key == key)
            members = {b.block_id for b in section.blocks}
            retained = [b.block_id for b in body.blocks if b.block_id is not None]
            if len(set(retained)) != len(retained):
                raise invalid()
            if not members.issuperset(retained):
                raise unavailable()
            blocks = []
            for block in body.blocks:
                blocks.append(Block(block_id=block.block_id or uid(), type=block.type, display_text=block.display_text))
            section.blocks = blocks
        return self._change(handle, edit)

    def add(self, handle, selection: Selection):
        def append(brief, candidate):
            brief.evidence.append(Entry(**candidate.model_dump(), entry_id=uid(),
                duplicate_key=(candidate.turn_id, candidate.candidate_id), added_at=brief.updated_at,
                display_text=candidate.original_text))
        return self._change(handle, append, selection=selection)

    def edit_entry(self, handle, entry_id, text: str | None):
        def edit(brief, _):
            entry = next((e for e in brief.evidence if e.entry_id == entry_id), None)
            if entry is None:
                raise unavailable()
            if text is None:
                brief.evidence.remove(entry)
            else:
                entry.display_text = text
        return self._change(handle, edit)

    def reorder(self, handle, ids):
        def edit(brief, _):
            members = {e.entry_id: e for e in brief.evidence}
            if len(ids) != len(members) or set(ids) != members.keys():
                raise invalid()
            brief.evidence = [members[key] for key in ids]
        return self._change(handle, edit)

    def transition(self, handle, *, reopen=False, approver_name: str | None = None):
        def edit(brief, _):
            brief.state = 'draft' if reopen else 'approved'
            brief.approved_at = None if reopen else brief.updated_at
        return self._change(handle, edit, reopen=reopen, approver_name=approver_name)
