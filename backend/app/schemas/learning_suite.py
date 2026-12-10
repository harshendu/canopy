"""Shapes of the learning-suite link, the repository map and development profiles —
docs/LEARNING_SUITE.md §2, §3 and §11, and the umbrella plan's Appendix A.1 and A.2."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.models.base import SuiteMode

_read = ConfigDict(from_attributes=True)

# --------------------------------------------------------------------------- #
# The link and the handshake
# --------------------------------------------------------------------------- #


class SuiteModeUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: SuiteMode


class SuiteSeen(BaseModel):
    name: str | None = None
    version: str | None = None
    contract: str | None = None


class HandshakeSeen(BaseModel):
    at: datetime
    by: str | None = None
    session: str | None = None


class UnknownInProfile(BaseModel):
    scope_level: str
    scope_id: int
    key: str | None = None
    names: list[str]


class LearningSuiteRead(BaseModel):
    """The link, as the admin card, the profile editors and the sessions read it."""

    mode: str
    reason: str | None = None  # link_off, when standalone
    contract: str  # the contract canopy speaks
    enabled_at: datetime | None = None
    enabled_by: str | None = None
    suite: SuiteSeen | None = None  # from the last handshake
    last_handshake: HandshakeSeen | None = None
    vocabulary: dict[str, Any] = {}
    vocabulary_changed_at: datetime | None = None
    vocabulary_change: dict[str, Any] = {}  # lost, added, from_version, to_version
    rulebook_url: str | None = None
    profiles_with_unknown_names: list[UnknownInProfile] = []


class SuiteInfo(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    version: str = Field(min_length=1, max_length=32)


class HandshakeRequest(BaseModel):
    """What the suite sends (Appendix A.1). Keys a newer minor adds are ignored."""

    model_config = ConfigDict(extra="ignore")
    suite: SuiteInfo
    contract: str = Field(min_length=1, max_length=16)
    vocabulary: dict[str, Any] | None = None
    rulebook: str | None = Field(default=None, max_length=2000)
    repo: str | None = Field(default=None, max_length=300)
    paths: list[str] = Field(default_factory=list, max_length=50)
    session: str | None = Field(default=None, max_length=200)


class HandshakeProject(BaseModel):
    id: int
    key: str
    name: str
    found_by: str  # repository | code_binding


class ProjectRights(BaseModel):
    plan: bool
    approve: bool
    delegate: bool


class ProjectRef(BaseModel):
    id: int
    key: str
    name: str


class HandshakeAnswer(BaseModel):
    """canopy's answer (Appendix A.1); the route leaves out the fields a mode does not use."""

    mode: str
    reason: str | None = None  # link_off | contract_major, when standalone
    contract: str
    suite_contract: str | None = None
    update: str | None = None  # which side to update, on another major
    projects: list[HandshakeProject] | None = None
    rights: dict[str, ProjectRights] | None = None
    vocabulary: dict[str, Any] | None = None
    features: dict[str, bool] | None = None
    token_scope: str | None = None
    plannable: list[ProjectRef] | None = None  # when no project was found
    vocabulary_change: dict[str, Any] | None = None
    ignored_vocabulary: list[str] | None = None


# --------------------------------------------------------------------------- #
# The repository map
# --------------------------------------------------------------------------- #


class ProjectRepositoryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    repo: str = Field(min_length=1, max_length=300)  # owner/name, or a git URL
    paths: list[str] = Field(default_factory=list, max_length=50)
    is_primary: bool | None = None


class ProjectRepositoryRead(BaseModel):
    model_config = _read
    id: int
    project_id: int
    repo: str
    paths: list[str] = []
    is_primary: bool = False
    added_by_user_id: int | None = None
    created_at: datetime | None = None


class FoundProject(BaseModel):
    id: int
    key: str
    name: str
    found_by: str  # repository | code_binding
    is_primary: bool = False
    paths: list[str] | None = None


# --------------------------------------------------------------------------- #
# Development profiles
# --------------------------------------------------------------------------- #


class DevProfileWrite(BaseModel):
    """The fields a write sets, whole; `null` clears one. The values are checked by
    `dev_profile.validate` (422 `invalid_profile`), not here, so that a session reads every
    problem at once."""

    model_config = ConfigDict(extra="forbid")
    effort: str | None = Field(default=None, max_length=32)
    stages: dict[str, str] | None = None
    kits: list[str] | None = Field(default=None, max_length=64)
    skip: list[str] | None = Field(default=None, max_length=64)
    lead: str | None = Field(default=None, max_length=64)
    minimum: str | dict[str, str] | None = None
    required: list[str] | None = Field(default=None, max_length=64)
    verify_on: list[str] | None = Field(default=None, max_length=16)
    note: str | None = Field(default=None, max_length=2000)


class DevProfileRead(BaseModel):
    scope_level: str
    scope_id: int
    key: str
    profile: dict[str, Any]
    updated_at: datetime | None = None
    updated_by: str | None = None
    names_checked: bool  # false before the first handshake: the form is checked, not names
    unknown: list[str] = []  # names the last handshake's vocabulary lacks


class ProfileLayer(BaseModel):
    level: str
    key: str
    profile: dict[str, Any]


class EffectiveProfileRead(BaseModel):
    """A task's profile as canopy answers it (Appendix A.2)."""

    model_config = ConfigDict(populate_by_name=True)
    task: str
    effective: dict[str, Any]
    from_: dict[str, str] = Field(alias="from")
    violations: list[dict[str, Any]] = []
    raised: list[dict[str, Any]] = []
    layers: list[ProfileLayer]
    unknown: list[str] = []
    names_checked: bool


class WaiverCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(max_length=2000)
    violations: list[dict[str, Any]] = Field(default_factory=list, max_length=50)
    session: str | None = Field(default=None, max_length=200)
