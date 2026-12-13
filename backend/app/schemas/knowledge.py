"""Shapes of the knowledge index — docs/LEARNING_SUITE.md §7 and §16.10 (C5).

An entry is titles and links, never content: a push that carries anything else is refused
(`extra="forbid"`), so a body or a rule's text never reaches canopy.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.models.base import KnowledgeKind, KnowledgeScope, KnowledgeState
from app.services.knowledge_index import HOME_URL_LIMIT, PUSH_LIMIT, TITLE_LIMIT

Ref = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128,
                                       pattern=r"^\S+$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Level = Literal["must-fix", "should-fix", "fix-when-touching", "note"]
COUNT_KEYS = 20


class KnowledgeEntryIn(BaseModel):
    """One entry of a push: the suite's reference, what it is, its one line and its link."""

    model_config = ConfigDict(extra="forbid")
    ref: Ref
    kind: KnowledgeKind
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1,
                                            max_length=TITLE_LIMIT)]
    level: Level | None = None
    state: KnowledgeState = KnowledgeState.active
    home_url: Annotated[str, StringConstraints(max_length=HOME_URL_LIMIT)] | None = None
    adr: Annotated[str, StringConstraints(strip_whitespace=True, max_length=32)] | None = None
    adr_id: int | None = None
    components: list[Name] = Field(default_factory=list, max_length=50)
    component_ids: list[int] = Field(default_factory=list, max_length=50)
    counts: dict[str, int] = Field(default_factory=dict)

    @field_validator("counts")
    @classmethod
    def _counts(cls, value: dict[str, int]) -> dict[str, int]:
        if len(value) > COUNT_KEYS:
            raise ValueError(f"at most {COUNT_KEYS} counts")
        for key, number in value.items():
            if not key or len(key) > 32:
                raise ValueError("a count's name is 1 to 32 characters")
            if number < 0:
                raise ValueError("a count is not negative")
        return value


class KnowledgePush(BaseModel):
    """A push for one scope: its entries, the references it retires, and its version."""

    model_config = ConfigDict(extra="forbid")
    project_id: int
    entries: list[KnowledgeEntryIn] = Field(max_length=PUSH_LIMIT)
    scope_level: KnowledgeScope = KnowledgeScope.project
    scope_label: Name | None = None
    source_version: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1,
                                                     max_length=64)] | None = None
    complete: bool = False
    retired: list[Ref] = Field(default_factory=list, max_length=PUSH_LIMIT)
    home_doc_id: int | None = None


class KnowledgeScopeRead(BaseModel):
    level: str
    id: int | None
    label: str | None
    version: str | None
    complete: bool


class KnowledgeUnmatched(BaseModel):
    components: list[str]
    adrs: list[str]


class KnowledgePushResult(BaseModel):
    added: int
    updated: int
    unchanged: int
    retired: int
    not_found: list[str]
    visibility: Literal["shared", "personal"]
    unmatched: KnowledgeUnmatched
    scope: KnowledgeScopeRead


class KnowledgeEntryRead(BaseModel):
    id: int
    source: str
    ref: str
    kind: str
    title: str
    level: str | None
    state: str  # as pushed
    shown_state: str  # stale while the scope's latest push carried another version
    scope_level: str
    scope_id: int | None
    scope_label: str | None
    adr_id: int | None
    home_url: str | None
    home_provider: str | None
    home_doc_id: int | None
    source_version: str | None
    counts: dict[str, int]
    personal: bool
    component_ids: list[int]
    pushed_at: datetime | None


class KnowledgeBrief(BaseModel):
    id: int
    ref: str
    title: str
    counts: dict[str, int]
    home_url: str | None


class RunRecipeRead(KnowledgeBrief):
    repo: str | None
    mapped: bool  # the recipe's scope is one of the project's repositories


class ComponentBrief(BaseModel):
    id: int
    name: str


class KnowledgeSummary(BaseModel):
    by_kind: dict[str, int]
    stale: int
    components_without_profile: list[ComponentBrief]
    rules_never_cited: list[KnowledgeBrief]
    rules_often_waived: list[KnowledgeBrief]
    run_recipes: list[RunRecipeRead]


class KnowledgeList(BaseModel):
    entries: list[KnowledgeEntryRead]
    summary: KnowledgeSummary | None = None  # with a project


class ComponentKnowledge(BaseModel):
    """What reviewers know about a component."""

    component_id: int
    component_name: str
    house_rules: list[KnowledgeEntryRead]
    decision_checks: list[KnowledgeEntryRead]
    profiles: list[KnowledgeEntryRead]
    lessons: list[KnowledgeEntryRead]
    run_recipes: list[KnowledgeEntryRead]
