"""Read-only document content shared by the Word and PDF renderers."""
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import groupby
import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict

from ..brief_models import (
    MANAGER_SECTIONS, Brief, ClaimScope, EvidenceType, Period, Section, SectionKey,
)
from ..source_registry import NARRATIVE_REGISTRY, REGISTRY
from .brief_overview import format_overview_date

TITLE = 'Performance Review Brief'
DISCLOSURE = (
    'Gallup Again assisted in preparing this brief. AI-generated observations and recommendations '
    'support managerial judgment. The reviewing manager is responsible for verifying the information '
    'and determining the final performance assessment.'
)
EVIDENCE_LABELS: dict[EvidenceType, str] = {
    'performance_finding': 'Performance finding',
    'supporting_observation': 'Supporting observation',
    'engagement_insight': 'Engagement insight',
    'discussion_question': 'Discussion question (suggestion)',
    'proposed_action': 'Proposed action (suggestion)',
}
_SOURCE_TABLES = '|'.join((*REGISTRY, *NARRATIVE_REGISTRY, 'employees', 'positions', 'departments', 'teams',
                           'employee_goals'))
_INLINE_REFERENCE = re.compile(
    rf'(?<!\w)[\[(]?(?:(?:{_SOURCE_TABLES}):-?\d+(?::[a-z_]+:\d+:\d+)?'
    r'|q12_results:survey=\d+:group=\d+:question=Q\d+)[\])]?(?!\w)'
)
_ISO_DATE = re.compile(
    r'\b(\d{4})-(\d{2})-(\d{2})(?:[Tt ]\d{2}:\d{2}'
    r'(?::\d{2}(?:[.,]\d+)?)?(?:[Zz]|[+-]\d{2}(?::?\d{2})?)?)?\b'
)
_MONTH_NAMES = ('January', 'February', 'March', 'April', 'May', 'June',
                'July', 'August', 'September', 'October', 'November', 'December')
_MONTHS = {name[:3].lower(): f'{month:02d}' for month, name in enumerate(_MONTH_NAMES, 1)}
_NAMED_DATE = re.compile(
    rf'\b({"|".join(_MONTH_NAMES + tuple(_MONTHS))})\.?[ \t]+(\d{{1,2}}),?[ \t]+(\d{{4}})\b',
    re.IGNORECASE,
)


class BriefExportError(ValueError):
    """Safe to report without attaching the snapshot or the underlying exception."""


class _SavedFields(BaseModel):
    model_config = ConfigDict(strict=True, extra='ignore')


class _SavedOverview(_SavedFields):
    display_text: str


class _SavedSource(_SavedFields):
    category: str


class _SavedEvidence(_SavedFields):
    type: EvidenceType
    display_text: str
    sources: list[_SavedSource]
    claim_scope: ClaimScope
    intended_section: SectionKey | None = None


class _SavedBrief(_SavedFields):
    employee_label: str
    period: Period
    state: Literal['draft', 'approved']
    approved_at: datetime | None = None
    approved_by: str | None = None
    overview: _SavedOverview
    sections: list[Section]
    evidence: list[_SavedEvidence]


Role = Literal['title', 'employee', 'metadata', 'section', 'heading', 'body',
               'context', 'quote', 'notes', 'disclosure']


@dataclass(frozen=True)
class Paragraph:
    role: Role
    text: str
    keep_with_next: bool = False
    branded: bool = False


@dataclass(frozen=True)
class BulletList:
    items: tuple[str, ...]


@dataclass(frozen=True)
class BriefExport:
    content: tuple[Paragraph | BulletList, ...]


def _display_text(text: str) -> str:
    return _INLINE_REFERENCE.sub('', text)


def _evidence_text(text: str) -> str:
    # Use the recorded calendar date even when the timestamp includes an offset.
    text = _ISO_DATE.sub(r'\2-\3-\1', _display_text(text))
    return _NAMED_DATE.sub(
        lambda match: f'{_MONTHS[match[1][:3].lower()]}-{match[2].zfill(2)}-{match[3]}', text,
    )


def _manager_section(section: Section, title: str) -> Iterator[Paragraph | BulletList]:
    yield Paragraph('section', title, keep_with_next=True)
    blocks = [(block.type, _display_text(block.display_text)) for block in section.blocks]
    if not any(text.strip() for _, text in blocks):
        yield Paragraph('notes', '\n\n')
        return
    for kind, grouped in groupby(enumerate(blocks), key=lambda item: item[1][0]):
        if kind == 'bullet':
            yield BulletList(tuple(text for _, (_, text) in grouped))
        else:
            for index, (_, text) in grouped:
                if kind == 'heading':
                    yield Paragraph('heading', text, keep_with_next=index < len(blocks) - 1)
                else:
                    yield Paragraph('body', text)


def _evidence(entries: list[_SavedEvidence]) -> Iterator[Paragraph]:
    yield Paragraph('section', 'Evidence from Gallup Again', keep_with_next=True, branded=True)
    if not entries:
        yield Paragraph('body', 'No evidence has been collected.')
    titles = dict(MANAGER_SECTIONS)
    for entry in entries:
        yield Paragraph('heading', EVIDENCE_LABELS[entry.type], keep_with_next=True)
        claim = entry.claim_scope
        context = []
        if claim.level == 'group':
            prefix = 'Q12 group context' if any(s.category == 'q12_results' for s in entry.sources) else 'Group context'
            context.extend(filter(None, (prefix, claim.group_name, claim.group_type,
                                         f'Wave {claim.wave}' if claim.wave else None)))
        if claim.period != 'unspecified':
            period = 'all time' if claim.period == 'all_time' else claim.period
            context.append(f'Coverage {period}')
        if context:
            yield Paragraph('context', _evidence_text(' · '.join(context)), keep_with_next=True)
        yield Paragraph('quote', _evidence_text(entry.display_text))
        if entry.intended_section:
            yield Paragraph('context', f'Suggested section · {titles[entry.intended_section]}')


def project_brief(snapshot: Brief | dict, *, manager_name: str | None = None) -> BriefExport:
    """Project a detached, already authorized saved Brief or its frozen approval dictionary."""
    try:
        payload = snapshot.model_dump_json() if isinstance(snapshot, Brief) else json.dumps(snapshot)
        saved = _SavedBrief.model_validate_json(payload)
    except (TypeError, ValueError):
        raise BriefExportError('Invalid saved brief snapshot.') from None

    if saved.state == 'approved' and (saved.approved_at is None or saved.approved_at.utcoffset() is None):
        raise BriefExportError('Invalid approval metadata for the saved brief.')
    if saved.state == 'draft' and saved.approved_at is not None:
        raise BriefExportError('Invalid approval metadata for the saved brief.')

    if saved.period.start > saved.period.end or tuple(s.key for s in saved.sections) != tuple(
        key for key, _ in MANAGER_SECTIONS
    ):
        raise BriefExportError('Invalid section order or review dates.')
    start, end = map(format_overview_date, (saved.period.start, saved.period.end))
    content: list[Paragraph | BulletList] = [
        Paragraph('title', TITLE, keep_with_next=True),
        Paragraph('employee', saved.employee_label, keep_with_next=True),
        Paragraph('metadata', f'Review of the period starting {start}, ending {end}', keep_with_next=True),
        Paragraph('section', 'Employee Overview', keep_with_next=True),
    ]
    overview = _display_text(saved.overview.display_text)
    content.append(Paragraph('body', overview) if overview.strip() else Paragraph('notes', '\n\n'))
    for section, (_, title) in zip(saved.sections, MANAGER_SECTIONS, strict=True):
        content.extend(_manager_section(section, title))
    content.extend(_evidence(saved.evidence))
    disclosure = DISCLOSURE
    if saved.approved_at is not None:
        approver = (saved.approved_by or manager_name or '').strip()
        if not approver:
            raise BriefExportError('Invalid approval metadata for the saved brief.')
        approved = format_overview_date(saved.approved_at.astimezone(timezone.utc).date())
        disclosure += f' This document was approved by {approver} on {approved}.'
    content.append(Paragraph('disclosure', disclosure))
    return BriefExport(tuple(content))
