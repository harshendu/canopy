"""The learning-suite link, the repository map and development profiles —
docs/LEARNING_SUITE.md §2 and §3.

* `SuiteLink` — whether canopy works with the learning suite (connected) or alone (standalone),
  and the last handshake a session made. At most one row (`link_key` is unique); no row means
  standalone, as no `IntegrationSetting` row means the default policy. `mode` is written only by
  `learning_suite.set_mode`, the handshake's fields only by `learning_suite.record_handshake`
  (`tests/test_learning_suite_link.py`).
* `ProjectRepository` — the repositories a project's code lives in, with optional path prefixes
  for a monorepo. Core and ungated: the work queue's `find_work(repo=…)` reads it in either mode.
* `DevProfile` — which of the suite's kits review a scope's work, how hard, what is left out, a
  floor, and where verify starts the application. Scoped polymorphically (project | feature |
  task, like the risk register), so the core models stay untouched; the pure resolver and
  validator are `app/services/dev_profile.py`.

The user ids here are plain integers (audit metadata), so they never block deleting a user.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Column, Text, UniqueConstraint
from sqlmodel import Field

from app.models.base import DevProfileScope, SuiteMode, TimestampMixin

LINK_KEY = "learning-suite"

# The forms a development profile's values take (docs/LEARNING_SUITE.md §3.1 and §15). Every
# value is a constrained token, so a profile carries no prose beyond its note: a vocabulary
# name, a kit's lens (`<kit>.<lens>`), `source:` or `stage:` and a name, `path:` or
# `component:` and a path, or a run target. The API's schemas and the pure validator
# (`dev_profile.validate`) read the same forms.
PROFILE_LIST_LIMIT = 64  # the entries of a list (kits, skip, required, verify_on) or a map
PROFILE_NOTE_LIMIT = 200
PROFILE_SCOPE_LIMIT = 200  # the characters after `path:` or `component:`
_NAME = r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}"
_TARGET = r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}"
_SCOPE = rf"[A-Za-z0-9._/*@+-]{{1,{PROFILE_SCOPE_LIMIT}}}"
PROFILE_NAME = rf"^{_NAME}$"  # a level, a stage, a kit, a lens, a concern
PROFILE_SCOPE = rf"^{_SCOPE}$"  # a path or a component, after its prefix
# A name in `skip` or `required`; which kinds each field takes is the validator's to say.
PROFILE_SCOPED = (
    rf"^(?:{_NAME}(?:\.{_NAME})?|(?:source|stage):{_NAME}|(?:path|component):{_SCOPE})$"
)
PROFILE_TARGET = rf"^(?:machine:)?{_TARGET}$"  # where verify starts the application


class SuiteLink(TimestampMixin, table=True):
    __table_args__ = (UniqueConstraint("link_key", name="uq_suitelink_link_key"),)

    id: int | None = Field(default=None, primary_key=True)
    link_key: str = Field(default=LINK_KEY, max_length=32)  # keeps the table to one row
    mode: str = Field(default=SuiteMode.standalone.value, max_length=16)  # SuiteMode
    enabled_by_user_id: int | None = None  # who last turned it on
    enabled_at: datetime | None = None
    # From the last handshake (§2.2).
    suite_name: str | None = Field(default=None, max_length=64)
    suite_version: str | None = Field(default=None, max_length=32)
    contract_version: str | None = Field(default=None, max_length=16)
    # The suite's kits (with their lenses and modes), concerns, risk dimensions, sources,
    # levels and stages: names only, at most 16 KB. The lists are the last handshake's; the
    # kits are every kit a handshake carried within `learning_suite.KIT_KEEP_DAYS` (a kit bound
    # on one machine, repository or session only is kept while other sessions shake hands).
    vocabulary: dict = Field(default_factory=dict, sa_column=Column(JSON))
    # When each kit of `vocabulary` was last carried by a handshake, and from which repository:
    # {kit: {"at": ISO-8601 naive UTC, "repo": "owner/name" | None}}. NULL before the first
    # handshake that merged kits (each stored kit then counts as seen at the last handshake).
    kits_seen: dict | None = Field(default=None, sa_column=Column(JSON))
    vocabulary_changed_at: datetime | None = None
    # What the last change of vocabulary lost and added ({"lost": [...], "added": [...],
    # "from_version", "to_version"}), for the admin page and the profile editors.
    vocabulary_change: dict = Field(default_factory=dict, sa_column=Column(JSON))
    # The link the suite sends as its knowledge home: shown, never read. From suite 0.34.2 its
    # review store's knowledge sheet (none from a machine with no store, and the link stored
    # last is then kept); 0.34.1 sent its rulebook catalog's, frozen since 0.29
    # (docs/LEARNING_SUITE.md §16.19, ask 7).
    rulebook_url: str | None = Field(default=None, sa_column=Column(Text))
    last_handshake_at: datetime | None = None
    last_handshake_user_id: int | None = None
    last_handshake_session: str | None = Field(default=None, max_length=200)


class ProjectRepository(TimestampMixin, table=True):
    __table_args__ = (
        UniqueConstraint("project_id", "repo", name="uq_projectrepository_repo"),
    )

    id: int | None = Field(default=None, primary_key=True)
    project_id: int = Field(foreign_key="project.id", index=True)
    repo: str = Field(max_length=200, index=True)  # owner/name, case-folded
    # Path prefixes in a monorepo (each ends with "/"); empty means the whole repository.
    paths: list = Field(default_factory=list, sa_column=Column(JSON))
    is_primary: bool = False
    added_by_user_id: int | None = None


class DevProfile(TimestampMixin, table=True):
    __table_args__ = (
        UniqueConstraint("scope_level", "scope_id", name="uq_devprofile_scope"),
    )

    id: int | None = Field(default=None, primary_key=True)
    scope_level: str = Field(default=DevProfileScope.project.value, max_length=16)
    scope_id: int = Field(index=True)
    effort: str | None = Field(default=None, max_length=16)  # light | medium | heavy
    stages: dict = Field(default_factory=dict, sa_column=Column(JSON))  # {"review": "heavy"}
    # The kits allowed; NULL leaves it to the next layer (every kit the suite's routing picks).
    kits: list | None = Field(default=None, sa_column=Column(JSON))
    skip: list = Field(default_factory=list, sa_column=Column(JSON))
    lead: str | None = Field(default=None, max_length=64)
    # The floor: a level ("medium"), or a level per stage ({"review": "heavy"}).
    minimum: Any = Field(default=None, sa_column=Column(JSON))
    required: list = Field(default_factory=list, sa_column=Column(JSON))
    # Where verify starts the application, in order: target names, anywhere, machine:<name>, url.
    verify_on: list | None = Field(default=None, sa_column=Column(JSON))
    note: str | None = Field(default=None, max_length=200)
    updated_by_user_id: int | None = None

    def as_profile(self) -> dict[str, Any]:
        """The profile as the resolver and the contract read it: only the fields it sets."""
        out: dict[str, Any] = {}
        if self.effort is not None:
            out["effort"] = self.effort
        if self.stages:
            out["stages"] = dict(self.stages)
        if self.kits is not None:
            out["kits"] = list(self.kits)
        if self.skip:
            out["skip"] = list(self.skip)
        if self.lead is not None:
            out["lead"] = self.lead
        if self.minimum is not None and self.minimum != {}:
            out["minimum"] = dict(self.minimum) if isinstance(self.minimum, dict) else self.minimum
        if self.required:
            out["required"] = list(self.required)
        if self.verify_on is not None:
            out["verify_on"] = list(self.verify_on)
        if self.note:
            out["note"] = self.note
        return out


class KnowledgeEntry(TimestampMixin, table=True):
    """One entry of the knowledge index (docs/LEARNING_SUITE.md §7): a house rule, a decision
    check, a component's profile, a lesson or a run recipe the learning suite knows — its title
    and its link, never its content, and never one row per fact. Written only by
    `knowledge_index.apply_push` (`tests/test_knowledge_index.py`).

    An entry belongs to its **scope** and its **home**, and is one per (source, scope, home,
    reference), the reference compared case-folded: `scope_key` is `workspace` or
    `project:<id>:<scope label, case-folded>`, `home_key` is `doc:<home_doc_id>` (the suite's
    knowledge sheet, registered) or `user:<pusher's id>` (a personal index). `entry_key`
    is the SHA-256 of the four, so the unique compares bytes on every dialect, whatever its
    collation (MariaDB's ignore case and accents). Visibility is not stored: a read works it
    out from the home document and, for a personal index, its owner's share
    (`KnowledgeShare`; `knowledge_index.visible_clause`).

    A workspace entry links nothing: it keeps its components' names and its decision's key in
    `targets`, which each project matches at read. A project entry links its components
    (`KnowledgeComponentLink`) and its decision (`adr_id`, a foreign key the project's cascade
    clears). `scope_id`, `home_doc_id` and `pushed_by_user_id` are plain ids, so none of them
    blocks deleting what they name; a deleted home document's entries go with it.

    A run recipe keeps its targets in `run_targets` (name, kind, where, service; tokens, never
    the text of what a target needs), so canopy shows where verify runs."""

    __table_args__ = (UniqueConstraint("entry_key", name="uq_knowledgeentry_key"),)

    id: int | None = Field(default=None, primary_key=True)
    source: str = Field(default="learning-suite", max_length=32)
    # the suite's id: an item's id (`<pack>.<item>`), `component:<pack id>` (`component:<name>`
    # before suite 0.34.2) or `lesson:<item id>`
    ref: str = Field(max_length=128)
    kind: str = Field(max_length=32)  # KnowledgeKind
    title: str = Field(max_length=300)
    level: str | None = Field(default=None, max_length=32)  # must-fix … note, for a rule
    state: str = Field(default="active", max_length=16)  # KnowledgeState, as pushed
    scope_level: str = Field(default="project", max_length=16)  # KnowledgeScope
    scope_id: int | None = Field(default=None, index=True)
    scope_label: str | None = Field(default=None, max_length=200)  # Global, acme/pay
    scope_key: str = Field(max_length=255, index=True)  # workspace | project:<id>:<label>
    home_key: str = Field(max_length=40, index=True)  # doc:<id> | user:<id>
    entry_key: str = Field(max_length=64)  # sha256(source, scope_key, home_key, ref folded)
    adr_id: int | None = Field(default=None, foreign_key="architecturedecision.id", index=True)
    targets: dict | None = Field(default=None, sa_column=Column(JSON))  # a workspace entry's names
    # a run recipe's targets: [{name, kind, on, service?}], tokens only (§7.6)
    run_targets: list | None = Field(default=None, sa_column=Column(JSON))
    home_url: str | None = Field(default=None, sa_column=Column(Text))  # shown, never fetched
    home_doc_id: int | None = Field(default=None, index=True)
    source_version: str | None = Field(default=None, max_length=64)
    counts: dict = Field(default_factory=dict, sa_column=Column(JSON))
    pushed_at: datetime | None = None
    pushed_by_user_id: int | None = None
    # One value for one pusher's index of one scope (`knowledge_index.index_key_for`), set only
    # for a personal (`user:`) home: what a person's share names
    index_key: str | None = Field(default=None, max_length=64, index=True)


class KnowledgeShare(TimestampMixin, table=True):
    """A person's share of their own index of a project (USER_FLOWS §LS5b): while it is not
    stopped, the live entries of `index_key` are seen by everyone who uses canopy. Written only by
    `knowledge_index.share_index` and `_end_share`, and deleted only with its project
    (`drop_for_project`); stopped, never deleted otherwise. `scope_id` (the project) and the
    user ids are plain ids, as the index's are."""

    __table_args__ = (UniqueConstraint("index_key", name="uq_knowledgeshare_index"),)

    id: int | None = Field(default=None, primary_key=True)
    index_key: str = Field(max_length=64)
    scope_id: int = Field(index=True)
    scope_label: str | None = Field(default=None, max_length=200)  # as the index's entries say
    owner_user_id: int
    shared_at: datetime
    stopped_at: datetime | None = None
    stopped_by_user_id: int | None = None


class KnowledgeComponentLink(TimestampMixin, table=True):
    """An entry tied to a canopy component: what reviewers know about it."""

    __table_args__ = (
        UniqueConstraint("entry_id", "component_id", name="uq_knowledgecomponentlink"),
    )

    id: int | None = Field(default=None, primary_key=True)
    entry_id: int = Field(foreign_key="knowledgeentry.id", index=True)
    component_id: int = Field(foreign_key="architecturecomponent.id", index=True)
