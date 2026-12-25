"""Shapes of the knowledge index — docs/LEARNING_SUITE.md §7 and §16.10 (C5), reviewed §16.12.

An entry is titles and links, never content: a push that carries anything else is refused
(`extra="forbid"`), so a body or a rule's text never reaches canopy. The bounds a session
should learn from are the service's, each with its own code (`knowledge_index.check_push`:
`too_many_entries`, `invalid_title`, `invalid_kind` …); the schema keeps only a generous
ceiling, ten times those, so an abusive body is still refused early, with a plain 422.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.models.base import KnowledgeScope
from app.services.knowledge_index import (
    COMPONENT_LIMIT,
    COUNT_LIMIT,
    HOME_URL_LIMIT,
    PUSH_LIMIT,
    REF_LIMIT,
    RUN_TARGET_LIMIT,
    TITLE_LIMIT,
)

CEILING = 10  # the schema's ceiling, as a multiple of the service's bound
SHORT = 64 * CEILING  # a kind, a level, a state, a version, a count's name, a decision's key


def _bounded(limit: int, *, strip: bool = True) -> StringConstraints:
    return StringConstraints(strip_whitespace=strip, max_length=limit * CEILING)


RefText = Annotated[str, _bounded(REF_LIMIT)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=SHORT)]
TitleText = Annotated[str, _bounded(TITLE_LIMIT, strip=False)]  # its lines are checked
UrlText = Annotated[str, _bounded(HOME_URL_LIMIT)]
NameText = Annotated[str, _bounded(200)]


class KnowledgeEntryIn(BaseModel):
    """One entry of a push: the suite's reference (an item's id `<pack>.<item>`,
    `component:<pack id>` — `component:<name>` before suite 0.34.2 — or `lesson:<item id>`),
    what it is, its one line and its link (its row in the suite's knowledge sheet)."""

    model_config = ConfigDict(extra="forbid")
    ref: RefText
    kind: ShortText
    title: TitleText
    level: ShortText | None = None
    state: ShortText = "active"
    home_url: UrlText | None = None
    adr: ShortText | None = None
    adr_id: int | None = None
    components: list[NameText] = Field(default_factory=list,
                                       max_length=COMPONENT_LIMIT * CEILING)
    component_ids: list[int] = Field(default_factory=list,
                                     max_length=COMPONENT_LIMIT * CEILING)
    counts: dict[ShortText, int] = Field(default_factory=dict,
                                         max_length=COUNT_LIMIT * CEILING)
    # a run recipe's: [{name, kind, on, service?}], tokens (knowledge_index.check_push)
    targets: list[dict[ShortText, ShortText]] = Field(default_factory=list,
                                                      max_length=RUN_TARGET_LIMIT * CEILING)


class KnowledgePush(BaseModel):
    """A push for one scope and home: its entries, the references it retires, its version (the
    suite's version token, a digest of the list). The scope is one of the suite's review store:
    a repository's own packs (project) or the organisation's library packs (workspace,
    `Global`); with no home document the entries are personal to the pusher."""

    model_config = ConfigDict(extra="forbid")
    project_id: int
    entries: list[KnowledgeEntryIn] = Field(max_length=PUSH_LIMIT * CEILING)
    scope_level: KnowledgeScope = KnowledgeScope.project
    scope_label: NameText | None = None
    source_version: ShortText | None = None
    complete: bool = False
    retired: list[RefText] = Field(default_factory=list, max_length=PUSH_LIMIT * CEILING)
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


class KnowledgeShareIn(BaseModel):
    """Share your own index of a project, naming what you were shown (`digest`)."""

    model_config = ConfigDict(extra="forbid")
    project_id: int
    index_key: Annotated[str, StringConstraints(max_length=64)]
    digest: Annotated[str, StringConstraints(max_length=64)]


class KnowledgePushResult(BaseModel):
    added: int
    updated: int
    unchanged: int
    retired: int
    not_found: list[str]
    visibility: Literal["shared", "personal"]
    unmatched: KnowledgeUnmatched
    scope: KnowledgeScopeRead
    # how everyone sees what was pushed; null while the index is personal
    shared_through: Literal["home_document", "share"] | None = None
    # you share this index, but could no longer make that share (a viewer, or no part in the
    # project): only you see it until you can again
    share_paused: bool = False


class RunTargetRead(BaseModel):
    """Where a run recipe's verify can run: a target's name, kind (processes | compose | url
    | manual), where (anywhere | machine:<name>) and service, as the suite pushed them."""

    name: str
    kind: str
    on: str
    service: str | None = None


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
    personal: bool  # no shared home and no share of it: seen by its pusher alone
    component_ids: list[int]
    targets: list[RunTargetRead] = Field(default_factory=list)  # a run recipe's
    pushed_at: datetime | None
    shared_by: str | None = None  # whose share of their own index shows it
    yours: bool = False  # the caller pushed it


class KnowledgeIndexTitle(BaseModel):
    """One entry of your own index, as the share dialog lists it."""

    ref: str
    kind: str
    title: str
    state: str  # the shown state: stale too
    home_url: str | None
    targets: list[RunTargetRead] = Field(default_factory=list)


class KnowledgeIndexRead(BaseModel):
    """One pusher's index on a project: the unit that is shared."""

    model_config = ConfigDict(from_attributes=True)
    index_key: str
    scope_label: str | None
    owner: str  # the pusher's name
    yours: bool
    shared: bool
    share_id: int | None
    shared_at: datetime | None
    stopped_at: datetime | None
    stopped_by: str | None  # a name
    stopped_by_owner: bool
    entries: int  # live ones; 0 for another person's unshared index
    titles: list[KnowledgeIndexTitle]  # yours only
    digest: str | None  # yours only
    can_share: bool
    can_stop: bool
    # its owner shares it but could no longer make the share: only they see it until they can
    paused: bool


class KnowledgeIndexList(BaseModel):
    indexes: list[KnowledgeIndexRead]


class KnowledgeBrief(BaseModel):
    id: int
    ref: str
    kind: str  # a rule's list holds house rules and decision checks
    title: str
    counts: dict[str, int]
    home_url: str | None


class RunRecipeRead(KnowledgeBrief):
    repo: str | None  # the scope's label, as pushed
    repo_key: str | None  # owner/name as the repository map keys it (normalize_repo)
    mapped: bool  # the recipe's repository is one of the project's
    targets: list[RunTargetRead] = Field(default_factory=list)


class ComponentBrief(BaseModel):
    id: int
    name: str


class KnowledgeSummary(BaseModel):
    by_kind: dict[str, int]
    stale: int
    components_without_profile: list[ComponentBrief]
    # whether any rule shown carries a `citations` or `waivers` count: without one, the two
    # lists below are empty for want of counts (suite 0.34.1 sends none for its rules; 0.34.2
    # sends both only from a team-wide read of its review log)
    rule_counts_sent: bool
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
