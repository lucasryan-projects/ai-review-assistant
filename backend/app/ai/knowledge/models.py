"""Pinned resource and internal selection contracts; DTOs convey no authorization."""
from typing import Annotated, Literal
import json

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from ...source_registry import Q12Reference

ItemId = Literal['Q01','Q02','Q03','Q04','Q05','Q06','Q07','Q08','Q09','Q10','Q11','Q12']
TopicId = Literal['topic.preparedness','topic.productivity','topic.recognition','topic.support',
                  'topic.development','topic.purpose','topic.connection','topic.challenges']
HierarchyId = Literal['basic_needs','individual_contribution','teamwork','growth']
RuleId = Literal['rule.synthetic_context','rule.evidence_and_unknowns','rule.no_individual_inference',
                 'rule.no_employment_conclusions','rule.no_invented_statistics','rule.preserve_recorded_context']
PolicyId = Literal['SPEC-7','DEC-023','TASK-115-approvals']
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]
Short = Annotated[str, StringConstraints(min_length=1, max_length=100, pattern=r'^[a-zA-Z0-9_.:-]+$')]
Section = Annotated[str, StringConstraints(min_length=1, max_length=100, pattern=r'^[1-9][0-9]?-[a-z0-9-]+$')]
Sections = Annotated[tuple[Section, ...], Field(min_length=1, max_length=4)]
Texts = Annotated[tuple[Text, ...], Field(min_length=1, max_length=4)]
ITEMS = tuple(f'Q{i:02}' for i in range(1, 13))
HIERARCHY = {'basic_needs': ITEMS[:2], 'individual_contribution': ITEMS[2:6],
             'teamwork': ITEMS[6:10], 'growth': ITEMS[10:]}
RULES = ('rule.synthetic_context','rule.evidence_and_unknowns','rule.no_individual_inference',
         'rule.no_employment_conclusions','rule.no_invented_statistics','rule.preserve_recorded_context')
POLICIES = ('SPEC-7', 'DEC-023', 'TASK-115-approvals')
MAX_ITEMS = 3
MAX_TOPICS = 1
MAX_SUGGESTIONS = 2
MAX_GUIDANCE_CHARACTERS = 6000
MAX_RESOURCE_BYTES = 65536


class Frozen(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, frozen=True, hide_input_in_errors=True)


class Hierarchy(Frozen):
    id: HierarchyId
    label: Text
    items: Annotated[tuple[ItemId, ...], Field(min_length=2, max_length=4)]


class Topic(Frozen):
    id: TopicId
    label: Text
    authority: Literal['project_relevance']
    items: Annotated[tuple[ItemId, ...], Field(min_length=1, max_length=12)]
    limits: Text
    source_sections: Sections


class Item(Frozen):
    id: ItemId
    entry_id: Short
    hierarchy: HierarchyId
    meaning: Text
    need: Text
    topics: Annotated[tuple[TopicId, ...], Field(min_length=1, max_length=8)]
    limits: Texts
    questions: Annotated[tuple[Text, ...], Field(max_length=2)]
    actions: Annotated[tuple[Text, ...], Field(max_length=2)]
    source_sections: Sections


class Rule(Frozen):
    id: RuleId
    authority: Literal['project_policy']
    text: Text
    policy_ids: Annotated[tuple[PolicyId, ...], Field(min_length=1, max_length=3)]
    source_sections: Sections


def unique(values):
    if len(values) != len(set(values)):
        raise ValueError('duplicate_identity')


class Knowledge(Frozen):
    schema_version: Literal['q12-knowledge.v1']
    knowledge_version: Literal['1.0.0']
    source_document: Literal['TASK-115/01_q12_interpretation_context.md']
    source_sha256: Annotated[str, StringConstraints(pattern=r'^[a-f0-9]{64}$')]
    policy_revision: Literal['q12-policy.2026-11-25']
    reviewed_policy_ids: tuple[PolicyId, PolicyId, PolicyId]
    reviewed_on: Literal['2026-11-25']
    approval: Literal['class-project-approved']
    permitted_use: Text
    hierarchy: Annotated[tuple[Hierarchy, ...], Field(min_length=4, max_length=4)]
    topics: Annotated[tuple[Topic, ...], Field(min_length=8, max_length=8)]
    items: Annotated[tuple[Item, ...], Field(min_length=12, max_length=12)]
    rules: Annotated[tuple[Rule, ...], Field(min_length=6, max_length=6)]

    @model_validator(mode='after')
    def references(self):
        for entries in (self.hierarchy, self.topics, self.items, self.rules):
            unique(tuple(e.id for e in entries))
        if set(i.id for i in self.items) != set(ITEMS):
            raise ValueError('incomplete_items')
        if set(self.reviewed_policy_ids) != set(POLICIES) or set(r.id for r in self.rules) != set(RULES):
            raise ValueError('incomplete_policy')
        for h in self.hierarchy:
            if h.items != HIERARCHY[h.id]:
                raise ValueError('incorrect_hierarchy')
        topics = {t.id: t for t in self.topics}
        for i in self.items:
            unique(i.topics)
            if i.entry_id != 'item.' + i.id or i.id not in HIERARCHY[i.hierarchy]:
                raise ValueError('incorrect_item_identity')
            if set(i.topics) != {t.id for t in self.topics if i.id in t.items}:
                raise ValueError('inconsistent_topics')
            if not set(i.topics) <= topics.keys():
                raise ValueError('unresolved_topic')
        if topics['topic.development'].items != ('Q06','Q11','Q12'):
            raise ValueError('incorrect_development_mapping')
        for entry in (*self.items, *self.topics, *self.rules):
            unique(entry.source_sections)
        for t in self.topics:
            unique(t.items)
        for r in self.rules:
            unique(r.policy_ids)
        return self


class KnowledgeReference(Frozen):
    """Guidance provenance only. Never a Record/citation/source_id."""
    schema_version: Literal['q12-knowledge.v1'] = 'q12-knowledge.v1'
    knowledge_version: Literal['1.0.0'] = '1.0.0'
    entry_id: Short

    @model_validator(mode='after')
    def known_entry(self):
        from typing import get_args
        if self.entry_id not in (*('item.' + i for i in ITEMS), *get_args(TopicId), *RULES):
            raise ValueError('unknown_knowledge_entry')
        return self


class ArtifactReference(Frozen):
    """Narrow reference/coverage from Q12Payload/ChangePayload, not a corporate record.

    Future orchestrator MUST verify current-request artifact/source membership,
    retrieve/compare (not discovery), retained scope and coverage against originals.
    These validated shapes convey no authorization.
    """
    result_id: Short
    reference: Q12Reference
    coverage: Literal['complete_selection','partial']
    gaps: Annotated[tuple[Text, ...], Field(max_length=12)] = ()

    @model_validator(mode='after')
    def valid_reference(self):
        r = self.reference
        if (type(r) is not Q12Reference or type(r.survey_id) is not int or type(r.group_id) is not int
                or not 0 < r.survey_id <= 2147483647 or not 0 < r.group_id <= 2147483647
                or r.question_id not in ITEMS):
            raise ValueError('invalid_q12_reference')
        return self


class SelectionInput(Frozen):
    topics: Annotated[tuple[TopicId, ...], Field(max_length=MAX_TOPICS)] = ()
    items: Annotated[tuple[ItemId, ...], Field(max_length=MAX_ITEMS)] = ()
    artifacts: Annotated[tuple[ArtifactReference, ...], Field(min_length=1, max_length=12)]

    @model_validator(mode='after')
    def distinct(self):
        unique(self.items)
        unique(self.topics)
        unique(tuple((a.result_id, a.reference) for a in self.artifacts))
        return self


class SelectedItem(Frozen):
    item_id: ItemId
    knowledge: KnowledgeReference
    meaning: Text
    need: Text
    hierarchy: HierarchyId
    limits: Texts
    artifacts: Annotated[tuple[ArtifactReference, ...], Field(min_length=1, max_length=12)]

    @model_validator(mode='after')
    def consistent(self):
        if self.knowledge.entry_id != 'item.' + self.item_id or any(
                a.reference.question_id != self.item_id for a in self.artifacts):
            raise ValueError('mismatched_item')
        return self


class SelectionOutput(Frozen):
    """Bounded guidance handoff, separate from factual artifacts.

    The helper checks text/identity membership in the pinned snapshot. Core rules
    are mandatory for available/partial output; omit detail to fit, never core rules.
    Serialized guidance also counts toward existing overall model-input budgets.
    """
    status: Literal['available','partial','unavailable','omitted']
    schema_version: Literal['q12-knowledge.v1'] = 'q12-knowledge.v1'
    knowledge_version: Literal['1.0.0'] = '1.0.0'
    items: Annotated[tuple[SelectedItem, ...], Field(max_length=MAX_ITEMS)] = ()
    topic: TopicId | None = None
    topic_context: Topic | None = None
    rules: Annotated[tuple[Rule, ...], Field(max_length=6)] = ()
    suggestions: Annotated[tuple[Text, ...], Field(max_length=MAX_SUGGESTIONS)] = ()
    limitations: Annotated[tuple[Text, ...], Field(max_length=8)] = ()
    omitted_detail: bool = False

    @model_validator(mode='after')
    def bounded(self):
        unique(tuple(i.item_id for i in self.items))
        if self.status in ('available','partial'):
            if not self.items or len(self.rules) != 6 or set(r.id for r in self.rules) != set(RULES):
                raise ValueError('missing_guidance_or_core_constraints')
        elif self.items or self.rules or self.suggestions or self.topic is not None or self.topic_context is not None:
            raise ValueError('unavailable_has_guidance')
        if self.status in ('partial','unavailable') and not self.limitations:
            raise ValueError('missing_limitation')
        if self.topic_context is not None and self.topic_context.id != self.topic:
            raise ValueError('mismatched_topic')
        if len(json.dumps(self.model_dump(mode='json'), ensure_ascii=True)) > MAX_GUIDANCE_CHARACTERS:
            raise ValueError('guidance_budget_exceeded')
        return self
