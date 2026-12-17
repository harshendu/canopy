"""Shapes of the learning-suite link, the repository map and development profiles —
docs/LEARNING_SUITE.md §2, §3 and §11, and the umbrella plan's Appendix A.1 and A.2."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.models.base import SuiteMode
from app.models.learning import (
    PROFILE_LIST_LIMIT,
    PROFILE_NAME,
    PROFILE_NOTE_LIMIT,
    PROFILE_SCOPED,
    PROFILE_TARGET,
)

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


class KitSeen(BaseModel):
    """When a handshake last carried a kit, and from which repository (`owner/name`)."""

    at: datetime | None = None
    repo: str | None = None


class KitKept(BaseModel):
    """A kit the last handshake left out, kept from an earlier one (bound in other sessions)
    until no handshake has carried it for `kit_keep_days`."""

    kit: str
    last_seen: datetime
    repo: str | None = None


class LearningSuiteRead(BaseModel):
    """The link, as the admin card, the profile editors and the sessions read it."""

    mode: str
    reason: str | None = None  # link_off, when standalone
    contract: str  # the contract canopy speaks
    enabled_at: datetime | None = None
    enabled_by: str | None = None
    suite: SuiteSeen | None = None  # from the last handshake
    last_handshake: HandshakeSeen | None = None
    # The last handshake's lists, and every kit a handshake carried within `kit_keep_days`.
    vocabulary: dict[str, Any] = {}
    kits_seen: dict[str, KitSeen] = {}  # each stored kit's last handshake
    kits_not_in_last_handshake: list[KitKept] = []  # kept from earlier handshakes
    kit_keep_days: int  # how long a kit no handshake carries is kept
    vocabulary_changed_at: datetime | None = None
    vocabulary_change: dict[str, Any] = {}  # lost, added, from_version, to_version
    # The link the suite sends as its knowledge home: shown, never read. From suite 0.34.2 its
    # review store's knowledge sheet (none from a machine with no store, and the link stored
    # last is then kept); 0.34.1 sent its rulebook catalog's, frozen since 0.29
    # (docs/LEARNING_SUITE.md §16.19, ask 7).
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
    # The link the suite sends as its knowledge home: shown, never read. From suite 0.34.2 its
    # review store's knowledge sheet, or none (an absent or empty one keeps the stored link).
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


# Every value of a profile is a token (docs/LEARNING_SUITE.md §16.1): a name, a kit's lens or a
# scoped name, or a run target. Which names a field takes, and whether the vocabulary knows them,
# is `dev_profile.validate`'s to say (422 `invalid_profile`, every problem at once).
ProfileName = Annotated[str, StringConstraints(pattern=PROFILE_NAME)]
ProfileScoped = Annotated[str, StringConstraints(pattern=PROFILE_SCOPED)]
ProfileTarget = Annotated[str, StringConstraints(pattern=PROFILE_TARGET)]


class ProfileFields(BaseModel):
    """A profile's fields as a write sets them, whole; `null` clears one. Shared by the API's
    writes and a proposal's `dev_profile` item."""

    model_config = ConfigDict(extra="forbid")
    effort: ProfileName | None = None
    stages: dict[ProfileName, ProfileName] | None = Field(default=None,
                                                          max_length=PROFILE_LIST_LIMIT)
    kits: list[ProfileName] | None = Field(default=None, max_length=PROFILE_LIST_LIMIT)
    skip: list[ProfileScoped] | None = Field(default=None, max_length=PROFILE_LIST_LIMIT)
    lead: ProfileName | None = None
    minimum: ProfileName | dict[ProfileName, ProfileName] | None = Field(
        default=None, max_length=PROFILE_LIST_LIMIT)
    required: list[ProfileScoped] | None = Field(default=None, max_length=PROFILE_LIST_LIMIT)
    verify_on: list[ProfileTarget] | None = Field(default=None, max_length=PROFILE_LIST_LIMIT)
    note: str | None = Field(default=None, max_length=PROFILE_NOTE_LIMIT)


class DevProfileWrite(ProfileFields):
    """The fields a write sets (`PUT …/dev-profile`)."""


class DevProfileRead(BaseModel):
    scope_level: str
    scope_id: int
    key: str
    profile: dict[str, Any]
    updated_at: datetime | None = None
    updated_by: str | None = None
    names_checked: bool  # false before the first handshake: the form is checked, not names
    unknown: list[str] = []  # names the stored vocabulary lacks (`learning_suite.vocabulary`)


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
