"""Independent local lexical evidence search; retrieved text is never executed."""
from dataclasses import dataclass, field
import re
from time import monotonic
from typing import Literal
from uuid import uuid4

from ..repositories import narratives
from ..services.access import Actor
from ..source_registry import NARRATIVE_REGISTRY, NarrativeReference
from .diagnostics import Diagnostics

MAX_QUERY = 500
PASSAGE_LENGTH = 500
PASSAGE_LIMIT = 8
OUTPUT_LIMIT = 4000
TIMEOUT_SECONDS = 30.0


@dataclass(frozen=True)
class SearchBudgets:
    """Trusted callers may reduce, never increase server maxima."""
    seconds: float = TIMEOUT_SECONDS
    passages: int = PASSAGE_LIMIT
    output_characters: int = OUTPUT_LIMIT


@dataclass(frozen=True)
class SearchContext:
    actor: Actor
    subject_id: int
    categories: frozenset[str]
    request_id: str = field(default_factory=lambda: uuid4().hex)
    budgets: SearchBudgets = field(default_factory=SearchBudgets)


@dataclass(frozen=True)
class SearchArgs:
    query: str
    categories: tuple[str, ...] | None = None


@dataclass(frozen=True)
class Passage:
    reference: NarrativeReference
    text: str
    score: int
    field_truncated: bool


@dataclass(frozen=True)
class CategoryCoverage:
    category: str
    searched: bool = False
    unavailable: bool = False
    candidate_rows: int = 0
    candidate_limited: bool = False
    text_limited: bool = False
    matching_passages: int = 0
    returned_passages: int = 0
    output_limited: bool = False
    candidate_limit: int = narratives.CANDIDATE_LIMIT
    text_prefix_limit: int = narratives.TEXT_LIMIT
    passage_limit: int = PASSAGE_LIMIT
    passage_length: int = PASSAGE_LENGTH
    output_character_limit: int = OUTPUT_LIMIT
    search_window: str = 'lowest 40 primary keys; first 4000 Unicode code points per field'


@dataclass(frozen=True)
class SearchResult:
    status: Literal['success', 'unsupported', 'invalid', 'denied', 'unavailable']
    passages: tuple[Passage, ...] = ()
    coverage: tuple[CategoryCoverage, ...] = ()
    completeness: Literal['no_evidence', 'empty', 'complete', 'partial'] = 'no_evidence'
    gap: str | None = None


class EvidenceSearchNode:
    def __init__(self, database):
        self.database = database

    def execute(self, context: SearchContext, args: SearchArgs,
                diagnostics: Diagnostics | None = None) -> SearchResult:
        started = monotonic()
        result = SearchResult('invalid', gap='invalid_input')
        try:
            result = self._execute(context, args, started)
            return result
        finally:
            try:
                sink = diagnostics or Diagnostics(False)
                sink.request_id = context.request_id
                sink.emit('evidence_search', result.status, started)
            except Exception:
                pass

    def _execute(self, context, args, started):
        if (not isinstance(args, SearchArgs) or type(args.query) is not str
                or not 1 <= len(args.query) <= MAX_QUERY or not args.query.strip()
                or '\x00' in args.query):
            return SearchResult('invalid', gap='invalid_query')
        # Unicode word sequences; punctuation (including SQL wildcards) is a separator.
        tokens = frozenset(re.findall(r'[^\W_]+', args.query.casefold()))
        if not tokens:
            return SearchResult('invalid', gap='no_search_tokens')
        if (type(context.categories) is not frozenset
                or any(type(c) is not str or c not in NARRATIVE_REGISTRY for c in context.categories)):
            return SearchResult('invalid', gap='invalid_grants')
        categories = args.categories
        if categories is not None and (type(categories) is not tuple or not 1 <= len(categories) <= 4
                or any(type(c) is not str for c in categories) or len(set(categories)) != len(categories)
                or any(c not in NARRATIVE_REGISTRY for c in categories)):
            return SearchResult('invalid', gap='invalid_categories')
        categories = tuple(sorted(context.categories if categories is None else categories))
        if not categories or not set(categories).issubset(context.categories):
            return SearchResult('denied', gap='category_denied')
        b = context.budgets
        if (not isinstance(b, SearchBudgets) or type(b.seconds) not in (int, float)
                or not 0 < b.seconds <= TIMEOUT_SECONDS
                or type(b.passages) is not int or not 0 < b.passages <= PASSAGE_LIMIT
                or type(b.output_characters) is not int or not 0 < b.output_characters <= OUTPUT_LIMIT
                or type(context.request_id) is not str or not re.fullmatch('[a-f0-9]{32}', context.request_id)):
            return SearchResult('invalid', gap='invalid_context')
        deadline = started + b.seconds
        candidates = narratives.retrieve(self.database, context.actor, context.subject_id,
                                         categories, context.categories, deadline)
        if candidates.status != 'success':
            return SearchResult(candidates.status, gap='scope_denied' if candidates.status == 'denied'
                                else 'retrieval_unavailable', coverage=tuple(
                CategoryCoverage(c, unavailable=candidates.status == 'unavailable') for c in categories))
        matches, stats = [], {}
        for category, rows in candidates.rows:
            mapping = NARRATIVE_REGISTRY[category]
            text_limited = False
            count = 0
            for row in rows[:narratives.CANDIDATE_LIMIT]:
                metadata = tuple((f, row[f]) for f in mapping.metadata)
                for source_field in mapping.fields:
                    value = row[source_field]
                    text_limited |= bool(row[source_field + '_truncated'])
                    if value is None or not value.strip():
                        continue
                    for start in range(0, len(value), PASSAGE_LENGTH):
                        snippet = value[start:start + PASSAGE_LENGTH]
                        score = sum(token in snippet.casefold() for token in tokens)
                        if not score:
                            continue
                        reference = NarrativeReference(category, row['id'], source_field, start,
                            start + len(snippet), f'{category} / {source_field}'[:180], metadata)
                        matches.append(Passage(reference, snippet, score,
                                               row[source_field + '_truncated']))
                        count += 1
            stats[category] = dict(candidate_rows=min(len(rows), narratives.CANDIDATE_LIMIT),
                candidate_limited=len(rows) > narratives.CANDIDATE_LIMIT,
                text_limited=text_limited, matching_passages=count)
        matches.sort(key=lambda p: (-p.score, p.reference.source_type, p.reference.key,
                                   p.reference.field, p.reference.start))
        output, size = [], 0
        for passage in matches:
            if len(output) >= b.passages or size + len(passage.text) > b.output_characters:
                break
            output.append(passage)
            size += len(passage.text)
        if monotonic() >= deadline:
            return SearchResult('unavailable', gap='budget_exhausted', coverage=tuple(
                CategoryCoverage(c, unavailable=True) for c in categories))
        coverage = []
        for category in categories:
            returned = sum(p.reference.source_type == category for p in output)
            coverage.append(CategoryCoverage(category, searched=True, **stats[category],
                returned_passages=returned, output_limited=returned < stats[category]['matching_passages'],
                passage_limit=b.passages, output_character_limit=b.output_characters))
        partial = any(c.candidate_limited or c.text_limited or c.output_limited for c in coverage)
        return SearchResult('success', tuple(output), tuple(coverage),
                            'partial' if partial else 'complete' if output else 'empty')
