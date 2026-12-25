"""The knowledge index — docs/LEARNING_SUITE.md §7 (C5), as built §16.10, reviewed §16.12.

canopy indexes what the learning suite knows (house rules, decision checks, components' profiles,
lessons and run recipes) so that a component, a decision or a project shows it and links to it:
titles and links, never content, and never one row per fact. The suite pushes one scope of its
review store at a time, each the scope's whole list at the suite's version token (a digest of
the list): the repository's own packs, and the organisation's library packs as the workspace's
`Global`. A reference is the suite's id — an item's id (`<pack>.<item>`) for a house rule or a
decision check, `component:<pack id>` for a profile (`component:<name>` before suite 0.34.2),
`lesson:<item id>` for a lesson — and an entry's link is its row in the suite's knowledge sheet.
Since suite 0.34.1 the pushes carry none of canopy's own project rules (the suite reads those as
its `canopy.<project>` packs); `tests/test_knowledge_index.py` replays the suite's own pushes,
each pinned release's (`tests/data/suite-knowledge-pushes-<release>.json`: 0.34.1 and 0.34.2).

**`apply_push` is the only writer of `KnowledgeEntry` rows** (and of their component links),
pinned by `tests/test_knowledge_index.py`; the project's cascade (`drop_for_project`) and a home
document's deletion (`drop_for_doc`) delete them. **`share_index` and `_end_share` are the only
writers of `KnowledgeShare` rows** (the same pin), which the project's cascade deletes too.

**An index belongs to its scope and its home.** An entry is one per (source, scope, home,
reference), the reference compared case-folded (`entry_key`). The scope is the workspace (the
library's `Global`) or a project's repository scope (its label, case-folded); the home is the
push's home document — the suite's knowledge sheet registered in canopy (kind `knowledge`) —
or, with none, the person who pushed it (a personal index: the suite pushes with no home
document, so its entries are personal to the pusher until a shared sheet is registered). So
two people's personal `lesson:1`, two repositories' `component:api` and a personal copy of a
shared rule are separate entries, and a push touches only its own scope and home: `retired`
and `complete` reach nothing else (an empty complete push at a new version retires the
scope's whole index), and a reference they name that the scope and home lack is reported in
`not_found`, whoever else holds one.

**Visibility is worked out on each read from the home document** (`visible_clause`): while it
is shared (not personal, and shared in Claude for a Claude document) its entries are seen by
whoever may see it — everyone, as `design_docs.visible_clause` shows a shared document;
otherwise, and for an entry with no home document, only the person who last pushed it sees it,
never an admin and never under impersonation. A home document unshared later takes its
entries out of view; its owner's next push from it updates the same entries.

**A person shares their own index** (USER_FLOWS §LS5b). `index_key` (`index_key_for`) names one
pusher's index of one scope (a personal home only). While a project's `KnowledgeShare` of that
key is not stopped, its live entries are seen by everyone who uses canopy, and later pushes to it
are shared too. Sharing is a person's act (human-only, refused under impersonation): the owner,
when an admin, a planner who may edit the project, or a contributor with an engineer record who
has a part in it (its owner, an assignee, or a claim on one of its tasks) — `_sharers_among`;
the owner, such a planner or an admin stops it, and nothing else ends it. It publishes only while
its owner could still make it: once their account is off, a viewer's or without a part, it is
**paused** (`_publishing`, worked out at each push and each read, nothing written): the entries
are its owner's alone, a push answers `share_paused`, and it shows again if they can again.
It names what was listed (`index_digest`), covers project scopes only, and a `Global` index stays
personal. canopy shows nobody a count or title of another person's unshared entries.

**Who pushes what** (§15): with a home document that is not personal, the caller must be a
writer of it (`design_docs.ensure_doc_writable`) and, for a project's scope, a planner of the
project — for the workspace's, a planner or an admin — since its entries are shared once it
is; a personal document's owner, or a push with no home, writes a personal index, anyone's (an
agent token as its issuer). Under impersonation only a push that is shared when made is taken.

**A workspace entry links nothing at push.** It keeps its components' names and its
decision's key (`targets`), and each project matches them to its own components and decisions
when it reads them, so pushing the library's Global scope from any repository's session leaves
every project's links as they are. A project entry links its components and its decision at
push, and reports in `unmatched` the names and keys the project lacks.

**States.** The suite pushes active, proposed (an item to verify, or disputed, in its review
store) or retired (superseded or retired there). **Stale** is canopy's own, never pushed: an
active or proposed entry is shown as stale while its scope and home's latest push carried
another version than the entry's (`shown_states`), so a partial push at a new version leaves
the entries it did not list marked as behind.

**Counts.** A profile carries the suite's `facts` and `lessons`; a house rule or a decision
check may carry `citations` and `waivers`, which the summary's never-cited and often-waived
lists read. Suite 0.34.1 sends no rule counts; from 0.34.2 the suite sends both on every house
rule and decision check, but only from a team-wide read of its review log (none without it).
So the summary says whether any were sent (`rule_counts_sent`) rather than showing two empty
lists as if every rule were cited.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, TypedDict

from fastapi import HTTPException
from sqlalchemy import delete, or_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement
from sqlmodel import col, select

from app.models.architecture import ArchitectureComponent, ArchitectureDecision
from app.models.base import (
    SHARED_VISIBILITIES,
    DocProvider,
    KnowledgeKind,
    KnowledgeScope,
    KnowledgeState,
    UserRole,
    utcnow,
)
from app.models.doc import DocReference
from app.models.learning import (
    KnowledgeComponentLink,
    KnowledgeEntry,
    KnowledgeShare,
    ProjectRepository,
)
from app.models.project import Project, Task
from app.models.team import Engineer
from app.models.user import User
from app.models.work import WorkClaim
from app.services import access, design_docs
from app.services.doc_urls import DocUrlError, classify_doc_url
from app.services.repositories import normalize_repo
from app.services.work_brief import sanitize
from app.services.work_queue import person_name

SOURCE = "learning-suite"
PUSH_LIMIT = 500  # entries in one push, and references it retires (§15)
REF_LIMIT = 128
TITLE_LIMIT = 300
HOME_URL_LIMIT = 2048
SCOPE_LABEL_LIMIT = 200
SCOPE_KEY_LIMIT = 255
COMPONENT_LIMIT = 50  # names, or ids, an entry gives
COMPONENT_NAME_LIMIT = 200
COUNT_LIMIT = 20
NAME_LIMIT = 80  # a person's name as a read shows it
ADR_KEY_LIMIT = 32
RUN_TARGET_LIMIT = 20
RUN_KINDS = ("processes", "compose", "url", "manual")
SERVICE_LIMIT = 200
PUSH_STATES = (KnowledgeState.active.value, KnowledgeState.proposed.value,
               KnowledgeState.retired.value)  # `stale` is canopy's own, worked out per read
# Control and zero-width characters: never in a reference, a title, a label or a name.
_UNSEEN = re.compile("[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2060-\u2064"
                     "\u2066-\u2069\ufeff]")
_COUNT_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,31}$")
_VERSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:+-]{0,63}$")  # r41, a commit, 2026-12-01
_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$")  # a run target's or machine's name
_SERVICE = re.compile(r"^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$")  # a path in the repository
OFTEN_WAIVED = 3  # a house rule waived at least this often is listed as often waived
GLOBAL_LABEL = "Global"
WORKSPACE_KEY = "workspace"
LEVELS = ("must-fix", "should-fix", "fix-when-touching", "note")


class KnowledgeError(Exception):
    """A refused knowledge-index operation, with an HTTP status and a machine-readable code."""

    def __init__(self, code: str, message: str, status_code: int, **extra: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.extra = extra

    def detail(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, **self.extra}


class PushUnmatched(TypedDict):
    components: list[str]
    adrs: list[str]


class PushScope(TypedDict):
    level: str
    id: int | None
    label: str | None
    version: str | None
    complete: bool


class PushResult(TypedDict):
    """What a push did (`KnowledgePushResult` at the route)."""

    added: int
    updated: int
    unchanged: int
    retired: int
    not_found: list[str]
    visibility: Literal["shared", "personal"]
    unmatched: PushUnmatched
    scope: PushScope
    # how everyone sees what was pushed: a shared home document, or the pusher's own share of
    # this index; None while it is personal
    shared_through: Literal["home_document", "share"] | None
    # the pusher shares this index, but could no longer make that share: personal until they can
    share_paused: bool


class Brief(TypedDict):
    id: int | None
    ref: str
    kind: str
    title: str
    counts: dict[str, int]
    home_url: str | None


class RecipeBrief(Brief):
    repo: str | None
    repo_key: str | None
    mapped: bool
    targets: list[dict[str, str]]


class ComponentRef(TypedDict):
    id: int | None
    name: str


class Summary(TypedDict):
    """The Knowledge tab beyond the list (`KnowledgeSummary` at the route). `rule_counts_sent`
    tells an empty never-cited or often-waived list (counts sent, none to list) from no counts
    at all: suite 0.34.1 sends none for its rules, and 0.34.2 sends none without a team-wide
    read of its review log."""

    by_kind: dict[str, int]
    stale: int
    components_without_profile: list[ComponentRef]
    rule_counts_sent: bool
    rules_never_cited: list[Brief]
    rules_often_waived: list[Brief]
    run_recipes: list[RecipeBrief]


@dataclass
class EntryIn:
    ref: str
    kind: str
    title: str
    level: str | None = None
    state: str = KnowledgeState.active.value
    home_url: str | None = None
    adr: str | None = None  # a decision's key, e.g. ADR-0012
    adr_id: int | None = None  # a project push only
    components: list[str] = field(default_factory=list)  # components' names
    component_ids: list[int] = field(default_factory=list)  # a project push only
    counts: dict[str, int] = field(default_factory=dict)
    targets: list[dict[str, str]] = field(default_factory=list)  # a run recipe's, tokens


@dataclass
class PushIn:
    project_id: int
    entries: list[EntryIn]
    scope_level: str = KnowledgeScope.project.value
    scope_label: str | None = None
    source_version: str | None = None
    complete: bool = False
    retired: list[str] = field(default_factory=list)
    home_doc_id: int | None = None


@dataclass
class Shown:
    """An entry as a read shows it: the row, its components and decision (a workspace entry's
    as the project reading it matches them), its shown state, whether it is personal (seen by
    its pusher alone), whose share of their own index shows it, and whether the caller pushed
    it."""

    entry: KnowledgeEntry
    component_ids: list[int]
    shown_state: str
    adr_id: int | None = None
    personal: bool = False
    shared_by: str | None = None
    yours: bool = False


class IndexTitle(TypedDict):
    """One entry of the caller's own index, as the share dialog lists it."""

    ref: str
    kind: str
    title: str
    state: str  # the shown state: stale too
    home_url: str | None
    targets: list[dict[str, str]]


@dataclass
class IndexView:
    """One pusher's index of a project, as the caller sees it (`KnowledgeIndexRead`)."""

    index_key: str
    project_id: int
    scope_label: str | None
    owner: str
    yours: bool
    shared: bool
    share_id: int | None
    shared_at: datetime | None
    stopped_at: datetime | None
    stopped_by: str | None
    stopped_by_owner: bool  # the owner stopped it: names alone cannot say (namesakes)
    entries: int  # live ones; 0 where the caller may not know (another's unshared)
    titles: list[IndexTitle]  # yours only
    digest: str | None  # yours only
    can_share: bool
    can_stop: bool
    # shared, but its owner could no longer make the share: hidden from others until they can
    paused: bool
    changed: bool = False  # the act that answered with this view changed the share


# --------------------------------------------------------------------------- #
# Keys: an entry is one per (source, scope, home, reference)
# --------------------------------------------------------------------------- #


def fold(text: str | None) -> str:
    """How references and scope labels compare: stripped and case-folded, the same on every
    dialect (MariaDB's collation is case-blind, PostgreSQL's and SQLite's are not)."""
    return (text or "").strip().casefold()


def scope_key_for(scope_level: str, project_id: int | None, label: str | None) -> str:
    if scope_level == KnowledgeScope.workspace.value:
        return WORKSPACE_KEY
    return f"project:{project_id}:{fold(label)}"


def home_key_for(home_doc_id: int | None, user_id: int | None) -> str:
    return f"doc:{home_doc_id}" if home_doc_id is not None else f"user:{user_id}"


def index_key_for(source: str, scope_key: str, home_key: str) -> str:
    """What names one pusher's index of one scope, the thing a share covers (set on entries of a
    personal home only; the migration that added it hashes the same way)."""
    raw = "\x1f".join((source, scope_key, home_key))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def index_digest(entries: Sequence[KnowledgeEntry]) -> str:
    """What a share names: the live entries' references (folded), kinds, titles, links and run
    targets. A push that changes none of them leaves the digest, one that changes any, or adds or
    retires an entry, moves it."""
    listed = sorted(
        (fold(e.ref), e.kind, e.title, e.home_url or "",
         sorted(json.dumps(t, sort_keys=True) for t in run_targets(e)))
        for e in entries if e.state != KnowledgeState.retired.value)
    return hashlib.sha256(json.dumps(listed).encode("utf-8")).hexdigest()


def entry_key_for(source: str, scope_key: str, home_key: str, ref: str) -> str:
    """The unique key: a SHA-256 of the four, so the comparison is bytewise everywhere."""
    raw = "\x1f".join((source, scope_key, home_key, fold(ref)))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- #
# Visibility
# --------------------------------------------------------------------------- #


def _shared_doc_clause() -> ColumnElement[bool]:
    """A document whose entries are shared: not personal and, for a Claude document, shared
    in Claude (`design_docs.shared_at_source`)."""
    shared_values = [v.value for v in SHARED_VISIBILITIES]
    return col(DocReference.private_to_user_id).is_(None) & or_(
        col(DocReference.provider) != DocProvider.claude.value,
        col(DocReference.visibility).in_(shared_values),
    )


def is_shared_home(doc: DocReference | None) -> bool:
    return doc is not None and not design_docs.is_personal(doc) and (
        design_docs.shared_at_source(doc))


def visible_clause(
    user: User, impersonator: User | None = None, *, publishing: Iterable[str] = ()
) -> ColumnElement[bool]:
    """Entries whose home document is shared, the live entries of a shared index (`publishing`:
    `_publishing`'s keys), plus the ones the user last pushed while their home is personal (none
    while impersonated) — the rule `design_docs.visible_clause` applies to personal documents,
    worked out on each read."""
    shared = col(KnowledgeEntry.home_doc_id).in_(
        select(col(DocReference.id)).where(_shared_doc_clause()))
    by_share = col(KnowledgeEntry.index_key).in_(sorted(publishing) or [""]) & (
        col(KnowledgeEntry.state) != KnowledgeState.retired.value)
    if impersonator is not None or user.id is None:
        return or_(shared, by_share)
    return or_(shared, by_share, col(KnowledgeEntry.pushed_by_user_id) == user.id)


async def _publishing(session: AsyncSession, project_id: int | None) -> set[str]:
    """The keys of the indexes shared now, on a project or on any: their share is not stopped
    and its owner could still make it (`_sharers_among`). A share whose owner no longer could is
    paused, not ended: nothing is written, and it shows again once they can."""
    query = select(KnowledgeShare).where(col(KnowledgeShare.stopped_at).is_(None))
    if project_id is not None:
        query = query.where(KnowledgeShare.scope_id == project_id)
    shares = (await session.execute(query)).scalars().all()
    if not shares:
        return set()
    owners = (await session.execute(select(User).where(
        col(User.id).in_({s.owner_user_id for s in shares})))).scalars().all()
    projects = (await session.execute(select(Project).where(
        col(Project.id).in_({s.scope_id for s in shares})))).scalars().all()
    may = await _sharers_among(session, owners, projects)
    return {s.index_key for s in shares if (s.owner_user_id, s.scope_id) in may}


async def _shared_doc_ids(session: AsyncSession, doc_ids: Iterable[int | None]) -> set[int]:
    ids = sorted({d for d in doc_ids if d is not None})
    if not ids:
        return set()
    rows = (await session.execute(
        select(col(DocReference.id)).where(col(DocReference.id).in_(ids), _shared_doc_clause())
    )).scalars().all()
    return {doc_id for doc_id in rows if doc_id is not None}


def _planner_or_admin(user: User) -> bool:
    role = UserRole(user.role)
    return role == UserRole.admin or role in design_docs.PLANNER_ROLES


async def _person_names(session: AsyncSession, user_ids: Iterable[int | None]) -> dict[int, str]:
    """Each account's name on one line, clipped, or `user <id>` when it has none to show
    (`work_queue.person_name`: never an email address)."""
    ids = sorted({i for i in user_ids if i is not None})
    if not ids:
        return {}
    names: dict[int | None, str | None] = {
        row[0]: row[1] for row in (await session.execute(
            select(col(User.id), col(User.full_name)).where(col(User.id).in_(ids)))).all()}
    lines = {i: " ".join(sanitize(names.get(i)).split()) for i in ids}
    return {i: (person_name(lines[i]) or f"user {i}")[:NAME_LIMIT].rstrip() for i in ids}


async def _share_of(
    session: AsyncSession, index_key: str, *, latest: bool = False
) -> KnowledgeShare | None:
    """The share row of an index, stopped or not. `latest` reads the newest committed row (a
    MySQL transaction's snapshot would not see one a concurrent request just made), under a
    shared lock: a request whose insert the unique key refused holds one already, and several
    of them asking to lock the row for update deadlock (MySQL, MariaDB)."""
    query = select(KnowledgeShare).where(KnowledgeShare.index_key == index_key)
    if latest:
        query = query.with_for_update(read=True)
    return (await session.execute(query)).scalars().first()


async def _sharers_among(
    session: AsyncSession, users: Sequence[User], projects: Sequence[Project]
) -> set[tuple[int, int]]:
    """Who may share their own index on which project, as (user id, project id): an active
    account that is an admin, a planner who may edit the project, or a contributor with an
    engineer record who has a part in it (never a viewer). The one rule for making a share and
    for keeping it shown, read for all of them at once."""
    users = [u for u in users if u.is_active]
    out = await access.plannable_pairs(session, users, projects)
    people = {u.id for u in users if u.id is not None and UserRole(u.role) in (
        design_docs.PLANNER_ROLES | {UserRole.engineer})}
    project_ids = {p.id for p in projects if p.id is not None}
    if not people or not project_ids:
        return out
    user_of: dict[int, int] = {row[0]: row[1] for row in (await session.execute(
        select(col(Engineer.id), col(Engineer.user_id)).where(
            col(Engineer.user_id).in_(people)))).all()}
    if not user_of:
        return out
    out |= {(user_of[p.owner_engineer_id], p.id) for p in projects
            if p.id is not None and p.owner_engineer_id in user_of}
    assigned = (await session.execute(
        select(col(Task.assignee_engineer_id), col(Task.project_id)).where(
            col(Task.project_id).in_(project_ids),
            col(Task.assignee_engineer_id).in_(user_of)).distinct())).all()
    out |= {(user_of[row[0]], row[1]) for row in assigned}
    claimed = (await session.execute(
        select(col(WorkClaim.user_id), col(Task.project_id))
        .join(Task, col(Task.id) == col(WorkClaim.task_id))
        .where(col(Task.project_id).in_(project_ids),
               col(WorkClaim.user_id).in_(set(user_of.values()))).distinct())).all()
    return out | {(row[0], row[1]) for row in claimed}


async def _may_share(session: AsyncSession, user: User, project: Project) -> bool:
    return (user.id, project.id) in await _sharers_among(session, [user], [project])


async def _may_stop(
    session: AsyncSession, user: User, share: KnowledgeShare, project: Project
) -> bool:
    """Who may stop a share: the person who shared it, a planner who may edit the project, or an
    admin."""
    if share.owner_user_id == user.id:
        return True
    return await access.project_can_edit(session, user, project)


# --------------------------------------------------------------------------- #
# The push — the only writer
# --------------------------------------------------------------------------- #


def _refuse(code: str, message: str, **extra: Any) -> KnowledgeError:
    return KnowledgeError(code, message, 422, **extra)


def _check_ref(ref: str) -> None:
    if not ref or len(ref) > REF_LIMIT or any(c.isspace() for c in ref) or _UNSEEN.search(ref):
        raise _refuse("invalid_ref", f"{ref[:REF_LIMIT]!r}: a reference is 1 to {REF_LIMIT} "
                      "characters, with no spaces or control characters.", ref=ref[:REF_LIMIT])


def _check_title(entry: EntryIn) -> None:
    title = entry.title.strip()
    if not title or len(title) > TITLE_LIMIT or _UNSEEN.search(title):
        raise _refuse("invalid_title", f"{entry.ref}: a title is one line of 1 to "
                      f"{TITLE_LIMIT} characters, with no control or zero-width characters "
                      "(the suite's one line, never a rule's text).", ref=entry.ref)


def _check_targets(entry: EntryIn) -> None:
    if len(entry.components) > COMPONENT_LIMIT or len(entry.component_ids) > COMPONENT_LIMIT:
        raise _refuse("invalid_components", f"{entry.ref}: at most {COMPONENT_LIMIT} "
                      "components, by name or by id.", ref=entry.ref)
    for name in entry.components:
        if not name.strip() or len(name) > COMPONENT_NAME_LIMIT or _UNSEEN.search(name):
            raise _refuse("invalid_components", f"{entry.ref}: a component's name is 1 to "
                          f"{COMPONENT_NAME_LIMIT} characters on one line.", ref=entry.ref)
    if entry.adr is not None and (len(entry.adr) > ADR_KEY_LIMIT or _UNSEEN.search(entry.adr)):
        raise _refuse("invalid_adr", f"{entry.ref}: a decision's key (ADR-0012) is at most "
                      f"{ADR_KEY_LIMIT} characters.", ref=entry.ref)


def _check_run_targets(entry: EntryIn) -> None:
    """A run recipe's targets (§7.6: configuration, so canopy shows where verify runs): at most
    20 of `{name, kind, on, service?}`, each value a token — `kind` processes | compose | url |
    manual, `on` anywhere or `machine:<name>`, `service` a path in the repository. What a
    target needs stays in the suite."""
    if not entry.targets:
        return

    def refuse(why: str) -> KnowledgeError:
        return _refuse("invalid_targets", f"{entry.ref}: {why}", ref=entry.ref)

    if entry.kind != KnowledgeKind.run_recipe.value:
        raise refuse("only a run recipe carries targets.")
    if len(entry.targets) > RUN_TARGET_LIMIT:
        raise refuse(f"at most {RUN_TARGET_LIMIT} targets.")
    names: set[str] = set()
    for target in entry.targets:
        if not isinstance(target, dict) or not {"name", "kind", "on"} <= set(target) or (
            set(target) - {"name", "kind", "on", "service"}
        ):
            raise refuse("a target is {name, kind, on} and an optional service, nothing else.")
        name, kind, on = target["name"], target["kind"], target["on"]
        service = target.get("service")
        if not isinstance(name, str) or not _TOKEN.match(name) or name.casefold() in names:
            raise refuse("a target's name is a token (letters, digits, . _ + -, up to 64), "
                         "once in a recipe.")
        names.add(name.casefold())
        if kind not in RUN_KINDS:
            raise refuse(f"a target's kind is one of {', '.join(RUN_KINDS)}.")
        machine = on[len("machine:"):] if isinstance(on, str) and on.startswith(
            "machine:") else None
        if on != "anywhere" and (machine is None or not _TOKEN.match(machine)):
            raise refuse("a target runs `anywhere` or on `machine:<name>`.")
        if service is not None and (
            not isinstance(service, str) or len(service) > SERVICE_LIMIT
            or not _SERVICE.match(service) or ".." in service.split("/")
        ):
            raise refuse(f"a target's service is a path in the repository, at most "
                         f"{SERVICE_LIMIT} characters, without `..`.")


def _check_counts(entry: EntryIn) -> None:
    if len(entry.counts) > COUNT_LIMIT or any(
        not isinstance(name, str) or not _COUNT_NAME.match(name) or not isinstance(n, int)
        or n < 0 for name, n in entry.counts.items()
    ):
        raise _refuse("invalid_counts", f"{entry.ref}: at most {COUNT_LIMIT} counts, each a "
                      "name (a letter, then letters, digits or _, up to 32) and a whole "
                      "number, not negative.", ref=entry.ref)


def check_push(push: PushIn) -> None:
    """Every bound of a push, each refused with its own code, before anything is read or
    written."""
    if len(push.entries) > PUSH_LIMIT or len(push.retired) > PUSH_LIMIT:
        raise _refuse("too_many_entries", f"A push holds at most {PUSH_LIMIT} entries (and "
                      f"retires at most {PUSH_LIMIT}); push a large scope in parts at one "
                      "`source_version`, the last part with `complete`.")
    label = push.scope_label
    if label is not None and (not label.strip() or len(label) > SCOPE_LABEL_LIMIT
                              or _UNSEEN.search(label)):
        raise _refuse("invalid_scope_label", f"A scope's label is its name (Global, "
                      f"acme/pay): 1 to {SCOPE_LABEL_LIMIT} characters on one line.")
    if push.source_version is not None and not _VERSION.match(push.source_version):
        raise _refuse("invalid_version", "A source version is a token of up to 64 "
                      "characters (letters, digits, . _ : + -), such as r41 or a commit.")
    if push.complete and push.retired:
        raise _refuse("complete_and_retired", "A complete push retires what it does not "
                      "list; leave `retired` out of it.")
    if push.complete and push.source_version is None:
        raise _refuse("version_required", "A complete push names its `source_version`: it "
                      "retires the scope's entries that no push at that version listed.")
    kinds = {k.value for k in KnowledgeKind}
    seen: set[str] = set()
    for entry in push.entries:
        _check_ref(entry.ref)
        if fold(entry.ref) in seen:
            raise _refuse("duplicate_ref", f"{entry.ref} is listed twice in this push "
                          "(references compare case-folded).", ref=entry.ref)
        seen.add(fold(entry.ref))
        if entry.kind not in kinds:
            raise _refuse("invalid_kind", f"{entry.ref}: kind {entry.kind!r} is not one of "
                          f"{', '.join(sorted(kinds))}.", ref=entry.ref)
        if entry.state not in PUSH_STATES:
            raise _refuse("invalid_state", f"{entry.ref}: state {entry.state!r} is not one "
                          f"of {', '.join(PUSH_STATES)} (stale is canopy's own).",
                          ref=entry.ref)
        if entry.level is not None and entry.level not in LEVELS:
            raise _refuse("invalid_level", f"{entry.ref}: level {entry.level!r} is not one "
                          f"of {', '.join(LEVELS)}.", ref=entry.ref)
        _check_title(entry)
        _check_targets(entry)
        _check_run_targets(entry)
        _check_counts(entry)
        if push.scope_level == KnowledgeScope.workspace.value and (
            entry.component_ids or entry.adr_id is not None
        ):
            raise _refuse("workspace_by_name", f"{entry.ref}: a workspace entry names its "
                          "components (`components`) and its decision (`adr`), which each "
                          "project matches to its own when it reads them; ids belong to one "
                          "project.", ref=entry.ref)
    for ref in push.retired:
        _check_ref(ref)


_ADR_KEY = re.compile(r"^ADR-?0*(\d{1,6})$", re.IGNORECASE)


def adr_number(key: str | None) -> int | None:
    match = _ADR_KEY.match((key or "").strip())
    return int(match.group(1)) if match else None


@dataclass
class _ProjectMap:
    """A project's components by id and by folded name, and its decisions by id and number."""

    component_ids: set[int]
    by_name: dict[str, int]
    adr_ids: set[int]
    adr_by_number: dict[int, int]

    def components(self, names: Iterable[str]) -> list[int]:
        return sorted({self.by_name[fold(n)] for n in names if fold(n) in self.by_name})

    def adr(self, key: str | None) -> int | None:
        number = adr_number(key)
        return self.adr_by_number.get(number) if number is not None else None


async def _project_map(session: AsyncSession, project_id: int) -> _ProjectMap:
    components = (await session.execute(
        select(ArchitectureComponent).where(ArchitectureComponent.project_id == project_id)
    )).scalars().all()
    by_name: dict[str, int] = {}
    for comp in sorted(components, key=lambda c: c.id or 0):
        assert comp.id is not None
        by_name.setdefault(fold(comp.name), comp.id)
    decisions = (await session.execute(
        select(ArchitectureDecision).where(ArchitectureDecision.project_id == project_id)
    )).scalars().all()
    return _ProjectMap(
        component_ids={c.id for c in components if c.id is not None}, by_name=by_name,
        adr_ids={d.id for d in decisions if d.id is not None},
        adr_by_number={d.number: d.id for d in decisions if d.id is not None})


@dataclass
class _Targets:
    adr_ids: dict[str, int | None]  # ref -> the decision its check comes from (a project push)
    component_ids: dict[str, list[int]]  # ref -> its components (a project push)
    names: dict[str, dict[str, Any] | None]  # ref -> what a workspace entry names
    unmatched_components: list[str]
    unmatched_adrs: list[str]


def _names(entry: EntryIn) -> dict[str, Any]:
    """A workspace entry's components and decision as given, each name once (folded)."""
    seen: set[str] = set()
    components: list[str] = []
    for name in entry.components:
        if name.strip() and fold(name) not in seen:
            seen.add(fold(name))
            components.append(name.strip())
    return {"components": components, "adr": (entry.adr or "").strip() or None}


async def _resolve_targets(session: AsyncSession, push: PushIn) -> _Targets:
    """Each entry's decision and components. A project push resolves them in its project: ids
    must be the project's (422), names and keys the project lacks are reported, not refused —
    the suite names components as its context file does, which canopy's map may not match yet.
    A workspace push keeps the names, matched per project at read."""
    out = _Targets({}, {}, {}, [], [])
    if push.scope_level == KnowledgeScope.workspace.value:
        for entry in push.entries:
            out.adr_ids[entry.ref], out.component_ids[entry.ref] = None, []
            out.names[entry.ref] = _names(entry)
        return out
    pmap = await _project_map(session, push.project_id)
    for entry in push.entries:
        out.names[entry.ref] = None
        adr_id = entry.adr_id
        if adr_id is not None and adr_id not in pmap.adr_ids:
            raise KnowledgeError("invalid_adr", f"{entry.ref}: decision {adr_id} is not one of "
                                 "this project's decisions.", 422, ref=entry.ref, adr_id=adr_id)
        if adr_id is None and entry.adr:
            adr_id = pmap.adr(entry.adr)
            if adr_id is None and entry.adr not in out.unmatched_adrs:
                out.unmatched_adrs.append(entry.adr)
        out.adr_ids[entry.ref] = adr_id
        ids: list[int] = []
        for component_id in entry.component_ids:
            if component_id not in pmap.component_ids:
                raise KnowledgeError("invalid_component", f"{entry.ref}: component "
                                     f"{component_id} is not one of this project's components.",
                                     422, ref=entry.ref, component_id=component_id)
            ids.append(component_id)
        for name in entry.components:
            found = pmap.by_name.get(fold(name))
            if found is None:
                if name not in out.unmatched_components:
                    out.unmatched_components.append(name)
            else:
                ids.append(found)
        out.component_ids[entry.ref] = sorted(set(ids))
    return out


def _home_url(entry: EntryIn) -> str | None:
    """An entry's link: https only, classified like a document's (`doc_urls`), never fetched."""
    if entry.home_url is None or not entry.home_url.strip():
        return None
    if len(entry.home_url) > HOME_URL_LIMIT:
        raise KnowledgeError("invalid_home_url", f"{entry.ref}: a link is at most "
                             f"{HOME_URL_LIMIT} characters.", 422, ref=entry.ref)
    try:
        return classify_doc_url(entry.home_url, strict=True).url
    except DocUrlError as exc:
        raise KnowledgeError("invalid_home_url", f"{entry.ref}: {exc}", 422,
                             ref=entry.ref) from exc


def home_provider(url: str | None) -> str | None:
    """Where an entry's link leads, as `doc_urls` classifies it (a read's label)."""
    if not url:
        return None
    try:
        return classify_doc_url(url, strict=False).provider.value
    except DocUrlError:
        return None


async def _check_push_rights(
    session: AsyncSession, user: User, impersonator: User | None, push: PushIn, project: Project
) -> bool:
    """Whether the push is shared, once the caller may make it (raises otherwise)."""
    doc: DocReference | None = None
    if push.home_doc_id is not None:
        try:
            doc = await design_docs.get_visible_doc(session, user, push.home_doc_id,
                                                    impersonator)
        except design_docs.DocError as exc:
            raise KnowledgeError("home_doc_not_found", "The push's home document is not one "
                                 "you can see in canopy: register the suite's knowledge sheet "
                                 "first (register_design_doc), or push with no home document.",
                                 404, home_doc_id=push.home_doc_id) from exc
    shared = is_shared_home(doc)
    if not shared and impersonator is not None:
        raise KnowledgeError("impersonating", "A personal index is its owner's alone: it is "
                             "neither read nor written while you act as someone else.", 403)
    if doc is None or design_docs.is_personal(doc):
        return shared  # a personal index: anyone's
    workspace = push.scope_level == KnowledgeScope.workspace.value
    may = (_planner_or_admin(user) if workspace
           else await access.project_can_edit(session, user, project))
    if not may:
        who = "a planner or an admin" if workspace else "a planner who may edit this project"
        raise KnowledgeError("not_planner", f"A push from a shared home document for this "
                             f"scope needs {who}; a personal push (no home document, or a "
                             "personal one) is anyone's.", 403)
    try:
        await design_docs.ensure_doc_writable(session, user, doc)
    except (design_docs.DocError, HTTPException) as exc:  # the ownership checks raise the latter
        raise KnowledgeError("home_not_writable", "Only a writer of the home document (a "
                             "planner on its home, or who registered it) pushes its index.",
                             403, home_doc_id=push.home_doc_id) from exc
    return shared


def _fields(entry: EntryIn, home_url: str | None, adr_id: int | None,
            names: dict[str, Any] | None) -> dict[str, Any]:
    return {
        "kind": entry.kind, "title": entry.title.strip()[:TITLE_LIMIT], "level": entry.level,
        "state": entry.state, "home_url": home_url, "adr_id": adr_id, "targets": names,
        "counts": dict(entry.counts),
        "run_targets": [dict(t) for t in entry.targets] or None,
    }


async def _links(session: AsyncSession, entry_ids: Iterable[int]) -> dict[int, list[int]]:
    ids = list(entry_ids)
    out: dict[int, list[int]] = defaultdict(list)
    if not ids:
        return out
    for link in (await session.execute(
        select(KnowledgeComponentLink).where(col(KnowledgeComponentLink.entry_id).in_(ids))
        .order_by(col(KnowledgeComponentLink.component_id))
    )).scalars().all():
        out[link.entry_id].append(link.component_id)
    return out


async def _set_links(
    session: AsyncSession, entry_id: int, component_ids: Sequence[int], current: list[int],
    *, new: bool = False,
) -> bool:
    wanted = sorted(set(component_ids))
    if wanted == sorted(current):
        return False
    if not new:  # a new entry has none, and on MySQL deleting none still locks the gap
        await session.execute(
            delete(KnowledgeComponentLink).where(col(KnowledgeComponentLink.entry_id) == entry_id))
    for component_id in wanted:
        session.add(KnowledgeComponentLink(entry_id=entry_id, component_id=component_id))
    return True


async def apply_push(
    session: AsyncSession, *, user: User, impersonator: User | None, push: PushIn,
    token_project_ids: Sequence[int] = (),
) -> PushResult:
    """Upsert a push's entries in its scope and home (the only writer of `KnowledgeEntry`
    rows). Checks everything before it writes anything, so a refused push leaves the index as
    it was. `token_project_ids` are the projects an agent token is limited to (none: any): it
    may not add to an index shared on another one."""
    project = await session.get(Project, push.project_id)
    if project is None:
        raise KnowledgeError("not_found", "Project not found", 404)
    check_push(push)
    homes = {entry.ref: _home_url(entry) for entry in push.entries}
    targets = await _resolve_targets(session, push)
    shared = await _check_push_rights(session, user, impersonator, push, project)
    workspace = push.scope_level == KnowledgeScope.workspace.value
    scope_id = None if workspace else push.project_id
    scope_label = (push.scope_label or (GLOBAL_LABEL if workspace else None))
    scope_key = scope_key_for(push.scope_level, scope_id, scope_label)
    if len(scope_key) > SCOPE_KEY_LIMIT:
        raise KnowledgeError("invalid_scope_label", "The scope's label is too long once "
                             "case-folded.", 422)
    home_key = home_key_for(push.home_doc_id, user.id)
    index_key = (index_key_for(SOURCE, scope_key, home_key)
                 if push.home_doc_id is None else None)
    standing = by_share = False
    if index_key is not None and not workspace:
        found = await _share_of(session, index_key)
        standing = found is not None and found.stopped_at is None
        by_share = standing and await _may_share(session, user, project)
    # A paused share too: what is pushed into it now is shown once its owner may share again.
    if standing and token_project_ids and push.project_id not in set(token_project_ids):
        raise KnowledgeError(
            "token_project_scope", "This agent token is limited to other projects, and these "
            "entries are shared on one it does not cover.", 403)

    def key(ref: str) -> str:
        return entry_key_for(SOURCE, scope_key, home_key, ref)

    keys = [key(e.ref) for e in push.entries] + [key(r) for r in push.retired]
    existing = {
        e.entry_key: e for e in (await session.execute(
            select(KnowledgeEntry).where(col(KnowledgeEntry.entry_key).in_(keys or [""]))
        )).scalars().all()
    }
    links = await _links(session, [e.id for e in existing.values() if e.id is not None])
    now = utcnow()
    added = updated = unchanged = retired = 0
    listed: set[str] = set()
    # In key order, so two pushes of the same entries never wait on each other's in turn (a
    # deadlock): the one that loses a key is read again (the route).
    for entry_in in sorted(push.entries, key=lambda e: key(e.ref)):
        listed.add(key(entry_in.ref))
        wanted = _fields(entry_in, homes[entry_in.ref], targets.adr_ids[entry_in.ref],
                         targets.names[entry_in.ref]) | {
            "ref": entry_in.ref, "scope_level": push.scope_level, "scope_id": scope_id,
            "scope_label": scope_label, "home_doc_id": push.home_doc_id,
            "source_version": push.source_version,
        }
        row = existing.get(key(entry_in.ref))
        if row is None:
            row = KnowledgeEntry(source=SOURCE, scope_key=scope_key, home_key=home_key,
                                 entry_key=key(entry_in.ref), index_key=index_key,
                                 pushed_at=now, pushed_by_user_id=user.id, **wanted)
            session.add(row)
            await session.flush()
            assert row.id is not None
            await _set_links(session, row.id, targets.component_ids[entry_in.ref], [], new=True)
            added += 1
            continue
        assert row.id is not None
        row.index_key = index_key  # of its home, so it never changes what a resend counts
        changed = any(getattr(row, name) != value for name, value in wanted.items())
        for name, value in wanted.items():
            setattr(row, name, value)
        changed = await _set_links(session, row.id, targets.component_ids[entry_in.ref],
                                   links.get(row.id, [])) or changed
        # A resend of the same entry at the same version changes nothing, its push time included.
        if changed:
            row.pushed_at = now
            row.pushed_by_user_id = user.id
            updated += 1
        else:
            unchanged += 1

    not_found: list[str] = []
    for ref in push.retired:
        row = existing.get(key(ref))
        if row is None:
            not_found.append(ref)
        elif row.state != KnowledgeState.retired.value:
            row.state = KnowledgeState.retired.value
            row.pushed_at = now
            row.pushed_by_user_id = user.id
            retired += 1
    if push.complete:
        # The scope and home's live entries that no push at this version listed: the parts of
        # a large scope, pushed at one version, retire nothing of each other.
        for row in (await session.execute(
            select(KnowledgeEntry).where(
                KnowledgeEntry.scope_key == scope_key, KnowledgeEntry.home_key == home_key,
                KnowledgeEntry.source == SOURCE,
                col(KnowledgeEntry.state) != KnowledgeState.retired.value)
        )).scalars().all():
            if row.entry_key not in listed and row.source_version != push.source_version:
                row.state = KnowledgeState.retired.value
                row.pushed_at = now
                row.pushed_by_user_id = user.id
                retired += 1
    await session.flush()
    return PushResult(
        added=added, updated=updated, unchanged=unchanged, retired=retired,
        # Shared through its owner's share too: a suite before 0.39.0 reads only this, and would
        # otherwise say only the pusher sees entries everyone does.
        not_found=not_found, visibility="shared" if shared or by_share else "personal",
        unmatched=PushUnmatched(components=targets.unmatched_components,
                                adrs=targets.unmatched_adrs),
        scope=PushScope(level=push.scope_level, id=scope_id, label=scope_label,
                        version=push.source_version, complete=push.complete),
        shared_through="home_document" if shared else "share" if by_share else None,
        share_paused=standing and not by_share,
    )


# --------------------------------------------------------------------------- #
# Sharing a person's own index
# --------------------------------------------------------------------------- #


async def _project_or_404(session: AsyncSession, project_id: int) -> Project:
    project = await session.get(Project, project_id)
    if project is None:
        raise KnowledgeError("not_found", "Project not found", 404)
    return project


def _refuse_impersonation(impersonator: User | None) -> None:
    if impersonator is not None:
        raise KnowledgeError("impersonating", "A personal index is its owner's alone: it is "
                             "not shared or stopped while you act as someone else.", 403)


async def _index_rows(
    session: AsyncSession, project_id: int, index_key: str
) -> list[KnowledgeEntry]:
    """Every entry of one index of a project, retired ones included."""
    return list((await session.execute(select(KnowledgeEntry).where(
        KnowledgeEntry.index_key == index_key,
        KnowledgeEntry.scope_level == KnowledgeScope.project.value,
        KnowledgeEntry.scope_id == project_id))).scalars().all())


def _newest(entries: Sequence[KnowledgeEntry]) -> KnowledgeEntry | None:
    return max(entries, key=lambda e: (e.pushed_at or datetime.min, e.id or 0), default=None)


def _titles(rows: Sequence[KnowledgeEntry]) -> list[IndexTitle]:
    """The live entries as the dialog lists them, in the order the Knowledge tab does."""
    states = shown_states(rows)
    order = {k.value: i for i, k in enumerate(KnowledgeKind)}
    live = [e for e in rows if e.state != KnowledgeState.retired.value]
    live.sort(key=lambda e: (order.get(e.kind, 99), e.title.lower(), e.ref))
    return [IndexTitle(ref=sanitize(e.ref), kind=e.kind, title=sanitize(e.title),
                       state=states[e.id or 0], home_url=e.home_url, targets=run_targets(e))
            for e in live]


def _index_view(
    *, project_id: int, index_key: str, rows: Sequence[KnowledgeEntry],
    share: KnowledgeShare | None, user: User, impersonator: User | None, names: dict[int, str],
    may_share: bool, may_stop: bool, publishing: bool,
) -> IndexView:
    """One index as the caller sees it: the owner's titles and digest only for the owner, and
    a count only for the owner or while others see it (`publishing`)."""
    owner_id = share.owner_user_id if share is not None else user.id
    assert owner_id is not None
    yours = impersonator is None and owner_id == user.id
    standing = share is not None and share.stopped_at is None
    shared = standing and publishing
    live = [e for e in rows if e.state != KnowledgeState.retired.value]
    seen = yours or shared
    newest = _newest(live or rows) if seen else None
    label = (newest.scope_label if newest is not None
             else share.scope_label if share is not None else None)
    stopped_by = (share.stopped_by_user_id
                  if share is not None and share.stopped_at is not None else None)
    return IndexView(
        index_key=index_key, project_id=project_id, scope_label=sanitize(label) or None,
        owner=names[owner_id], yours=yours, shared=shared,
        share_id=share.id if share is not None else None,
        shared_at=share.shared_at if share is not None else None,
        stopped_at=share.stopped_at if share is not None else None,
        stopped_by=names[stopped_by] if stopped_by is not None else None,
        stopped_by_owner=stopped_by == owner_id,
        entries=len(live) if seen else 0,
        titles=_titles(rows) if yours else [],
        digest=index_digest(live) if yours else None,
        can_share=yours and not standing and bool(live) and may_share,
        can_stop=standing and impersonator is None and may_stop,
        paused=standing and not publishing,
    )


async def _view_of(
    session: AsyncSession, user: User, impersonator: User | None, project: Project,
    index_key: str, share: KnowledgeShare | None,
) -> IndexView:
    """An index as its share was just made or stopped. Whether it is shown is read from the row
    in hand, its maker's right to share having just been checked: a request that lost the race
    to share it would not find the winner's row in its own snapshot (MySQL, MariaDB)."""
    assert project.id is not None
    rows = await _index_rows(session, project.id, index_key)
    names = await _person_names(session, [
        share.owner_user_id if share is not None else user.id,
        share.stopped_by_user_id if share is not None else None])
    may_stop = share is not None and await _may_stop(session, user, share, project)
    return _index_view(
        project_id=project.id, index_key=index_key, rows=rows, share=share, user=user,
        impersonator=impersonator, names=names,
        may_share=await _may_share(session, user, project), may_stop=may_stop,
        publishing=share is not None and share.stopped_at is None)


async def list_indexes(
    session: AsyncSession, user: User, impersonator: User | None, project_id: int
) -> list[IndexView]:
    """The caller's own indexes of a project (with a live entry or a share row) and every one
    that is shared; under impersonation, the shared ones only, with no titles. Nothing of
    another person's unshared entries; a paused share of theirs is listed, without a count, to
    those who may stop it."""
    project = await _project_or_404(session, project_id)
    shares = {s.index_key: s for s in (await session.execute(
        select(KnowledgeShare).where(KnowledgeShare.scope_id == project_id))).scalars().all()}
    publishing = await _publishing(session, project_id)
    planner = await access.project_can_edit(session, user, project)
    wanted: ColumnElement[bool] = col(KnowledgeEntry.index_key).in_(sorted(publishing) or [""])
    mine = home_key_for(None, user.id)
    if impersonator is None:
        wanted = or_(wanted, col(KnowledgeEntry.home_key) == mine)
    rows: dict[str, list[KnowledgeEntry]] = defaultdict(list)
    for entry in (await session.execute(select(KnowledgeEntry).where(
        KnowledgeEntry.scope_level == KnowledgeScope.project.value,
        KnowledgeEntry.scope_id == project_id, col(KnowledgeEntry.index_key).is_not(None),
        wanted,
    ))).scalars().all():
        rows[entry.index_key or ""].append(entry)
    keys = publishing & set(shares)
    if impersonator is None:
        if planner:
            keys |= {k for k, s in shares.items() if s.stopped_at is None}
        keys |= {k for k, found in rows.items() if found[0].home_key == mine and any(
            e.state != KnowledgeState.retired.value for e in found)}
        keys |= {k for k, s in shares.items() if s.owner_user_id == user.id}
    names = await _person_names(session, [user.id, *(
        user_id for s in shares.values() for user_id in (s.owner_user_id, s.stopped_by_user_id))])
    may_share = await _may_share(session, user, project)
    out = []
    for index_key in keys:
        share = shares.get(index_key)
        out.append(_index_view(
            project_id=project_id, index_key=index_key, rows=rows.get(index_key, []),
            share=share, user=user, impersonator=impersonator, names=names, may_share=may_share,
            may_stop=share is not None and (share.owner_user_id == user.id or planner),
            publishing=index_key in publishing))
    out.sort(key=lambda v: (not v.yours, (v.scope_label or "").casefold(), v.owner.casefold(),
                            v.index_key))
    return out


async def share_index(
    session: AsyncSession, *, user: User, impersonator: User | None, project_id: int,
    index_key: str, digest: str,
) -> IndexView:
    """Share the caller's own index on a project (a person's act): everyone sees its live
    entries until it is stopped. `digest` names what the caller was shown. Already shared:
    nothing changes; stopped: the same row again."""
    _refuse_impersonation(impersonator)
    project = await _project_or_404(session, project_id)
    mine = home_key_for(None, user.id)
    # The caller's key is compared here as well as in SQL: MariaDB's and MySQL's collations
    # ignore case, and a share stored under another spelling is one no read would match.
    rows = [e for e in await _index_rows(session, project_id, index_key)
            if e.home_key == mine and e.index_key == index_key]
    share = await _share_of(session, index_key)
    if share is not None and (share.index_key, share.owner_user_id, share.scope_id) != (
            index_key, user.id, project_id):
        share = None
    if not rows and share is None:
        raise KnowledgeError(
            "not_found", "You have no entries under that repository in this project.", 404)
    if not await _may_share(session, user, project):
        raise KnowledgeError(
            "not_allowed_to_share", "Sharing on this project needs a part in it: a planner of "
            "this project, its owner, or a task you are assigned or have claimed (viewers "
            "cannot).", 403)
    changed = False
    if share is None or share.stopped_at is not None:
        live = [e for e in rows if e.state != KnowledgeState.retired.value]
        if not live:
            raise KnowledgeError(
                "nothing_to_share", "There is nothing to share: every entry from that repository "
                "is retired.", 409)
        if digest != index_digest(live):
            raise KnowledgeError(
                "index_changed", "These entries changed since they were listed. Read the list "
                "again, then share.", 409)
        newest = _newest(live)
        assert newest is not None and user.id is not None
        now = utcnow()
        if share is None:
            row = KnowledgeShare(
                index_key=index_key, scope_id=project_id, scope_label=newest.scope_label,
                owner_user_id=user.id, shared_at=now)
            try:
                async with session.begin_nested():
                    session.add(row)
                    await session.flush()
                changed = True
            except IntegrityError:  # another request shared it first: answer with its row
                found = await _share_of(session, index_key, latest=True)
                assert found is not None
                row = found
            share = row
        if share.stopped_at is not None:
            row = share
            row.scope_label, row.shared_at = newest.scope_label, now
            row.stopped_at, row.stopped_by_user_id = None, None
            row.updated_at = now
            await session.flush()
            changed = True
    view = await _view_of(session, user, impersonator, project, index_key, share)
    view.changed = changed
    return view


async def _end_share(session: AsyncSession, row: KnowledgeShare, user: User) -> None:
    row.stopped_at = utcnow()
    row.stopped_by_user_id = user.id
    row.updated_at = row.stopped_at
    await session.flush()


async def stop_sharing(
    session: AsyncSession, *, user: User, impersonator: User | None, share_id: int
) -> IndexView:
    """Stop a share (a person's act): its entries are its owner's alone again, and nothing is
    deleted. Already stopped: nothing changes."""
    _refuse_impersonation(impersonator)
    share = await session.get(KnowledgeShare, share_id)
    if share is None:
        raise KnowledgeError("not_found", "Share not found", 404)
    project = await _project_or_404(session, share.scope_id)
    if not await _may_stop(session, user, share, project):
        raise KnowledgeError(
            "not_allowed_to_stop", "Only the person who shared it, a planner of this project or "
            "an admin can stop it.", 403)
    changed = share.stopped_at is None
    if changed:
        await _end_share(session, share, user)
    view = await _view_of(session, user, impersonator, project, share.index_key, share)
    view.changed = changed
    return view


# --------------------------------------------------------------------------- #
# Reads
# --------------------------------------------------------------------------- #


def shown_states(entries: Sequence[KnowledgeEntry]) -> dict[int, str]:
    """Each entry's shown state: as pushed, except an active or proposed entry whose scope and
    home's latest push carried another version, which shows as stale."""
    latest: dict[tuple[str, str, str], KnowledgeEntry] = {}
    for entry in entries:
        if entry.state == KnowledgeState.retired.value:
            continue  # retiring stamps a push time, not a version
        group = (entry.source, entry.scope_key, entry.home_key)
        best = latest.get(group)
        if best is None or (entry.pushed_at or utcnow()) > (best.pushed_at or utcnow()):
            latest[group] = entry
    out: dict[int, str] = {}
    for entry in entries:
        assert entry.id is not None
        newest = latest.get((entry.source, entry.scope_key, entry.home_key))
        behind = (newest is not None and newest.source_version is not None
                  and entry.source_version != newest.source_version)
        live = entry.state in (KnowledgeState.active.value, KnowledgeState.proposed.value)
        out[entry.id] = KnowledgeState.stale.value if live and behind else entry.state
    return out


async def _scope_entries(
    session: AsyncSession, user: User, impersonator: User | None, project_id: int | None,
    publishing: set[str],
) -> list[KnowledgeEntry]:
    """The entries a project shows (its own scope and the workspace's), or every visible entry,
    retired ones included (a read leaves them out unless asked)."""
    query = select(KnowledgeEntry).where(
        visible_clause(user, impersonator, publishing=publishing))
    if project_id is not None:
        query = query.where(or_(
            col(KnowledgeEntry.scope_level) == KnowledgeScope.workspace.value,
            (col(KnowledgeEntry.scope_level) == KnowledgeScope.project.value)
            & (col(KnowledgeEntry.scope_id) == project_id),
        ))
    return list((await session.execute(query)).scalars().all())


async def list_entries(
    session: AsyncSession,
    user: User,
    impersonator: User | None = None,
    *,
    project_id: int | None = None,
    kind: str | None = None,
    component_id: int | None = None,
    adr_id: int | None = None,
    include_retired: bool = False,
) -> list[Shown]:
    """The entries the caller may see, shown as §7 shows them (retired ones left out unless
    asked for), ordered by kind and title. With a project, a workspace entry's components and
    decision are the project's that it names."""
    publishing = await _publishing(session, project_id)
    pool = await _scope_entries(session, user, impersonator, project_id, publishing)
    states = shown_states(pool)
    links = await _links(session, [e.id for e in pool if e.id is not None])
    shared = await _shared_doc_ids(session, (e.home_doc_id for e in pool))
    sharers = await _sharers(session, pool, publishing)
    pmap = await _project_map(session, project_id) if project_id is not None else None
    out: list[Shown] = []
    for entry in pool:
        assert entry.id is not None
        if not include_retired and entry.state == KnowledgeState.retired.value:
            continue
        if kind is not None and entry.kind != kind:
            continue
        components, shown_adr = links.get(entry.id, []), entry.adr_id
        if entry.scope_level == KnowledgeScope.workspace.value:
            names = entry.targets or {}
            components = pmap.components(names.get("components") or []) if pmap else []
            shown_adr = pmap.adr(names.get("adr")) if pmap else None
        if adr_id is not None and shown_adr != adr_id:
            continue
        if component_id is not None and component_id not in components:
            continue
        shared_by = (sharers.get(entry.index_key or "")
                     if entry.state != KnowledgeState.retired.value else None)
        out.append(Shown(
            entry, components, states[entry.id], adr_id=shown_adr,
            personal=entry.home_doc_id not in shared and shared_by is None,
            shared_by=shared_by,
            yours=impersonator is None and entry.pushed_by_user_id == user.id))
    order = {k.value: i for i, k in enumerate(KnowledgeKind)}
    out.sort(key=lambda s: (order.get(s.entry.kind, 99), s.entry.title.lower(), s.entry.ref))
    return out


async def _sharers(
    session: AsyncSession, entries: Sequence[KnowledgeEntry], publishing: set[str]
) -> dict[str, str]:
    """For each index among `entries` that everyone sees through its owner's share, their name."""
    keys = sorted({e.index_key for e in entries if e.index_key is not None} & publishing)
    if not keys:
        return {}
    shares = (await session.execute(select(KnowledgeShare).where(
        col(KnowledgeShare.index_key).in_(keys)))).scalars().all()
    names = await _person_names(session, (s.owner_user_id for s in shares))
    return {s.index_key: names[s.owner_user_id] for s in shares}


def _cited(entry: KnowledgeEntry) -> int | None:
    value = (entry.counts or {}).get("citations")
    return int(value) if isinstance(value, int) else None


def _waived(entry: KnowledgeEntry) -> int:
    value = (entry.counts or {}).get("waivers")
    return int(value) if isinstance(value, int) else 0


def _counted(entry: KnowledgeEntry) -> bool:
    """Whether the suite sent a rule's citations or waivers (a count canopy reads)."""
    counts = entry.counts or {}
    return any(isinstance(counts.get(name), int) for name in ("citations", "waivers"))


async def summary(
    session: AsyncSession, project_id: int, shown: Sequence[Shown]
) -> Summary:
    """The project's Knowledge tab beyond the list: entries by kind, the components without a
    profile, the house rules never cited and those often waived (and whether any rule shown
    carries a citation or waiver count at all), and each repository's run recipe."""
    by_kind = {k.value: 0 for k in KnowledgeKind}
    for item in shown:
        by_kind[item.entry.kind] = by_kind.get(item.entry.kind, 0) + 1
    profiled = {c for item in shown if item.entry.kind == KnowledgeKind.component_profile.value
                for c in item.component_ids}
    components = (await session.execute(
        select(ArchitectureComponent).where(ArchitectureComponent.project_id == project_id)
        .order_by(col(ArchitectureComponent.name))
    )).scalars().all()
    # a decision check is a house rule of kind decision: cited and waived as one
    rule_kinds = (KnowledgeKind.house_rule.value, KnowledgeKind.decision_check.value)
    rules = [item for item in shown if item.entry.kind in rule_kinds]
    repos = {normalize_repo(r.repo) or r.repo for r in (await session.execute(
        select(ProjectRepository).where(ProjectRepository.project_id == project_id)
    )).scalars().all()}
    recipes = [item for item in shown if item.entry.kind == KnowledgeKind.run_recipe.value]
    return Summary(
        by_kind=by_kind,
        stale=sum(1 for item in shown if item.shown_state == KnowledgeState.stale.value),
        components_without_profile=[
            ComponentRef(id=c.id, name=c.name) for c in components if c.id not in profiled],
        rule_counts_sent=any(_counted(item.entry) for item in rules),
        rules_never_cited=[_brief(item) for item in rules if _cited(item.entry) == 0],
        rules_often_waived=[_brief(item) for item in rules
                            if _waived(item.entry) >= OFTEN_WAIVED],
        run_recipes=[_recipe(item, repos) for item in recipes],
    )


def _recipe(item: Shown, repos: set[str]) -> RecipeBrief:
    """A run recipe in the summary: its repository as pushed, the key the Repositories tab
    matches on (`repositories.normalize_repo`, the helper the map's own rows went through, so
    the two screens agree), whether the project maps it, and its targets."""
    key = normalize_repo(item.entry.scope_label)
    brief = _brief(item)
    return RecipeBrief(
        id=brief["id"], ref=brief["ref"], kind=brief["kind"], title=brief["title"],
        counts=brief["counts"], home_url=brief["home_url"],
        repo=sanitize(item.entry.scope_label) or None, repo_key=key,
        mapped=key is not None and key in repos, targets=run_targets(item.entry))


def run_targets(entry: KnowledgeEntry) -> list[dict[str, str]]:
    """A run recipe's targets as stored (checked tokens at the push)."""
    return [dict(t) for t in (entry.run_targets or []) if isinstance(t, dict)]


def _brief(item: Shown) -> Brief:
    """An entry in short, its text as content (`work_brief.sanitize`): pushed text goes back
    to sessions."""
    counts = {k: v for k, v in (item.entry.counts or {}).items() if isinstance(v, int)}
    return Brief(id=item.entry.id, ref=sanitize(item.entry.ref), kind=item.entry.kind,
                 title=sanitize(item.entry.title), counts=counts,
                 home_url=item.entry.home_url)


async def component_knowledge(
    session: AsyncSession, user: User, impersonator: User | None, component: ArchitectureComponent
) -> dict[str, list[Shown]]:
    """What reviewers know about a component: its house rules, decision checks, profile and
    lessons (the entries linked to it, retired ones left out)."""
    shown = await list_entries(session, user, impersonator, project_id=component.project_id,
                               component_id=component.id)
    groups: dict[str, list[Shown]] = {k.value: [] for k in KnowledgeKind}
    for item in shown:
        groups[item.entry.kind].append(item)
    return groups


async def drop_for_project(session: AsyncSession, project_id: int) -> None:
    """The project's cascade: its scoped entries with their component links, every link to its
    components, its shares, and entries that name its decisions lose them (docs §9.4). A
    workspace entry names its components and decision by name, so nothing of it is the
    project's."""
    scoped = (col(KnowledgeEntry.scope_level) == KnowledgeScope.project.value) & (
        col(KnowledgeEntry.scope_id) == project_id)
    entry_ids = select(col(KnowledgeEntry.id)).where(scoped)
    comp_ids = select(col(ArchitectureComponent.id)).where(
        ArchitectureComponent.project_id == project_id)
    adr_ids = select(col(ArchitectureDecision.id)).where(
        ArchitectureDecision.project_id == project_id)
    await session.execute(delete(KnowledgeComponentLink).where(or_(
        col(KnowledgeComponentLink.entry_id).in_(entry_ids),
        col(KnowledgeComponentLink.component_id).in_(comp_ids))))
    await session.execute(delete(KnowledgeEntry).where(scoped))
    await session.execute(delete(KnowledgeShare).where(
        col(KnowledgeShare.scope_id) == project_id))
    await session.execute(update(KnowledgeEntry).where(
        col(KnowledgeEntry.adr_id).in_(adr_ids)).values(adr_id=None))


async def drop_for_doc(session: AsyncSession, doc_id: int) -> None:
    """A home document's index goes with it: deleted, or folded into a shared copy or promoted
    by `design_docs.promote` (its owner's next push from the shared document is checked as a
    shared push)."""
    homed = col(KnowledgeEntry.home_doc_id) == doc_id
    await session.execute(delete(KnowledgeComponentLink).where(
        col(KnowledgeComponentLink.entry_id).in_(select(col(KnowledgeEntry.id)).where(homed))))
    await session.execute(delete(KnowledgeEntry).where(homed))
