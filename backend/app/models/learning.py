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
    # levels and stages: names only, at most 16 KB.
    vocabulary: dict = Field(default_factory=dict, sa_column=Column(JSON))
    vocabulary_changed_at: datetime | None = None
    # What the last change of vocabulary lost and added ({"lost": [...], "added": [...],
    # "from_version", "to_version"}), for the admin page and the profile editors.
    vocabulary_change: dict = Field(default_factory=dict, sa_column=Column(JSON))
    rulebook_url: str | None = Field(default=None, sa_column=Column(Text))  # shown, never read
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
