"""The knowledge index — docs/LEARNING_SUITE.md §7 (C5).

canopy indexes what the learning suite knows (house rules, decision checks, components' profiles,
lessons and run recipes) so that a component, a decision or a project shows it and links to it:
titles and links, never content, and never one row per fact.

**`apply_push` is the only writer of `KnowledgeEntry` rows** (and of their component links),
pinned by `tests/test_knowledge_index.py`. A push upserts by reference (`source`, `ref`); a push
that says it is complete for its scope retires the scope's entries it does not list, as
`mark_source_missing` does for a complete artifact listing; `retired` retires the references it
names. Nothing else writes an entry: the project's cascade deletes them with the project.

**Visibility follows the home document.** A push names its register or knowledge sheet as a
canopy document (`home_doc_id`). Shared only when that document is shared (not personal, and
shared in Claude for a Claude document) and the caller may see it; otherwise the push is
personal: its entries are seen only by the person who pushed them, under
`design_docs.visible_clause`'s rule — not by admins, and not under impersonation.

**Who pushes what** (§15): a shared push for a project's scope needs a planner of the project;
for the workspace's scope, a planner or an admin; a personal push is anyone's (an agent token
as its issuer). An entry keeps its scope and its owner: a push naming a reference that someone
else's personal index holds, or one a scope the caller may not write holds, answers 409
`knowledge_ref_taken`.

**Stale.** An active or proposed entry is shown as stale while its scope's latest push carried
another version than the entry's (`shown_state`), so a partial push at a new version leaves
the entries it did not list marked as behind.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import delete, or_, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement
from sqlmodel import col, select

from app.models.architecture import ArchitectureComponent, ArchitectureDecision
from app.models.base import KnowledgeKind, KnowledgeScope, KnowledgeState, UserRole, utcnow
from app.models.learning import KnowledgeComponentLink, KnowledgeEntry, ProjectRepository
from app.models.project import Project
from app.models.user import User
from app.services import access, design_docs
from app.services.doc_urls import DocUrlError, classify_doc_url

SOURCE = "learning-suite"
PUSH_LIMIT = 500  # entries in one push (§15)
TITLE_LIMIT = 300
HOME_URL_LIMIT = 2048
OFTEN_WAIVED = 3  # a house rule waived at least this often is listed as often waived
GLOBAL_LABEL = "Global"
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


@dataclass
class EntryIn:
    ref: str
    kind: str
    title: str
    level: str | None = None
    state: str = KnowledgeState.active.value
    home_url: str | None = None
    adr: str | None = None  # a decision's key in the push's project, e.g. ADR-0012
    adr_id: int | None = None
    components: list[str] = field(default_factory=list)  # components' names in the project
    component_ids: list[int] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)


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
    """An entry as a read shows it: the row, its components and its shown state."""

    entry: KnowledgeEntry
    component_ids: list[int]
    shown_state: str


# --------------------------------------------------------------------------- #
# Visibility
# --------------------------------------------------------------------------- #


def visible_clause(user: User, impersonator: User | None = None) -> ColumnElement[bool]:
    """Shared entries, plus the user's own personal ones (none while impersonated) — the rule
    `design_docs.visible_clause` applies to personal documents."""
    shared = col(KnowledgeEntry.private_to_user_id).is_(None)
    if impersonator is not None or user.id is None:
        return shared
    return or_(shared, col(KnowledgeEntry.private_to_user_id) == user.id)


def _scope_key(entry: KnowledgeEntry) -> tuple[str, str, int | None, str | None, int | None]:
    return (entry.source, entry.scope_level, entry.scope_id, entry.scope_label,
            entry.private_to_user_id)


def _planner_or_admin(user: User) -> bool:
    role = UserRole(user.role)
    return role == UserRole.admin or role in design_docs.PLANNER_ROLES


async def _may_write_scope(
    session: AsyncSession, user: User, scope_level: str, scope_id: int | None, *, shared: bool
) -> bool:
    if not shared:
        return True
    if scope_level == KnowledgeScope.workspace.value:
        return _planner_or_admin(user)
    project = await session.get(Project, scope_id) if scope_id is not None else None
    if project is None:
        return False
    return await access.project_can_edit(session, user, project)


# --------------------------------------------------------------------------- #
# The push — the only writer
# --------------------------------------------------------------------------- #


def _check_entries(push: PushIn) -> None:
    if len(push.entries) > PUSH_LIMIT:
        raise KnowledgeError("too_many_entries",
                             f"A push holds at most {PUSH_LIMIT} entries; send the rest in "
                             "another push (without `complete`).", 422)
    kinds = {k.value for k in KnowledgeKind}
    states = {s.value for s in KnowledgeState}
    seen: set[str] = set()
    for entry in push.entries:
        if entry.ref in seen:
            raise KnowledgeError("duplicate_ref", f"{entry.ref} is listed twice in this push.",
                                 422, ref=entry.ref)
        seen.add(entry.ref)
        if entry.kind not in kinds:
            raise KnowledgeError("invalid_kind", f"{entry.ref}: kind {entry.kind!r} is not one "
                                 f"of {', '.join(sorted(kinds))}.", 422, ref=entry.ref)
        if entry.state not in states:
            raise KnowledgeError("invalid_state", f"{entry.ref}: state {entry.state!r} is not "
                                 f"one of {', '.join(sorted(states))}.", 422, ref=entry.ref)
        if entry.level is not None and entry.level not in LEVELS:
            raise KnowledgeError("invalid_level", f"{entry.ref}: level {entry.level!r} is not "
                                 f"one of {', '.join(LEVELS)}.", 422, ref=entry.ref)
    if push.complete and push.retired:
        raise KnowledgeError("complete_and_retired", "A complete push retires what it does not "
                             "list; leave `retired` out of it.", 422)


_ADR_KEY = re.compile(r"^ADR-?0*(\d{1,6})$", re.IGNORECASE)


@dataclass
class _Targets:
    adr_ids: dict[str, int | None]  # ref -> the decision its check comes from
    component_ids: dict[str, list[int]]  # ref -> its components
    unmatched_components: list[str]
    unmatched_adrs: list[str]


async def _resolve_targets(session: AsyncSession, push: PushIn) -> _Targets:
    """Each entry's decision and components, in the push's project. Ids must be the project's
    (422); names and keys the project lacks are reported, not refused — the suite names
    components as its context file does, which canopy's map may not match yet."""
    components = (await session.execute(
        select(ArchitectureComponent).where(ArchitectureComponent.project_id == push.project_id)
    )).scalars().all()
    by_id = {c.id for c in components}
    by_name: dict[str, int] = {}
    for comp in components:
        assert comp.id is not None
        by_name.setdefault(comp.name.strip().casefold(), comp.id)
    decisions = (await session.execute(
        select(ArchitectureDecision).where(ArchitectureDecision.project_id == push.project_id)
    )).scalars().all()
    adr_by_id = {d.id for d in decisions}
    adr_by_number = {d.number: d.id for d in decisions}

    out = _Targets({}, {}, [], [])
    for entry in push.entries:
        adr_id = entry.adr_id
        if adr_id is not None and adr_id not in adr_by_id:
            raise KnowledgeError("invalid_adr", f"{entry.ref}: decision {adr_id} is not one of "
                                 "this project's decisions.", 422, ref=entry.ref, adr_id=adr_id)
        if adr_id is None and entry.adr:
            match = _ADR_KEY.match(entry.adr.strip())
            adr_id = adr_by_number.get(int(match.group(1))) if match else None
            if adr_id is None and entry.adr not in out.unmatched_adrs:
                out.unmatched_adrs.append(entry.adr)
        out.adr_ids[entry.ref] = adr_id
        ids: list[int] = []
        for component_id in entry.component_ids:
            if component_id not in by_id:
                raise KnowledgeError("invalid_component", f"{entry.ref}: component "
                                     f"{component_id} is not one of this project's components.",
                                     422, ref=entry.ref, component_id=component_id)
            ids.append(component_id)
        for name in entry.components:
            found = by_name.get(name.strip().casefold())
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


async def _visibility(
    session: AsyncSession, user: User, impersonator: User | None, home_doc_id: int | None
) -> bool:
    """Whether the push is shared: its home document is a shared one the caller may see."""
    if home_doc_id is None:
        return False
    try:
        doc = await design_docs.get_visible_doc(session, user, home_doc_id, impersonator)
    except design_docs.DocError as exc:
        raise KnowledgeError("home_doc_not_found", "The push's home document is not one you "
                             "can see in canopy: register it first (register_design_doc).",
                             404, home_doc_id=home_doc_id) from exc
    return not design_docs.is_personal(doc) and design_docs.shared_at_source(doc)


def _fields(entry: EntryIn, home_url: str | None, adr_id: int | None) -> dict[str, Any]:
    return {
        "kind": entry.kind, "title": entry.title.strip()[:TITLE_LIMIT], "level": entry.level,
        "state": entry.state, "home_url": home_url, "adr_id": adr_id,
        "counts": dict(entry.counts),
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
    session: AsyncSession, entry_id: int, component_ids: Sequence[int], current: list[int]
) -> bool:
    wanted = sorted(set(component_ids))
    if wanted == sorted(current):
        return False
    await session.execute(
        delete(KnowledgeComponentLink).where(col(KnowledgeComponentLink.entry_id) == entry_id))
    for component_id in wanted:
        session.add(KnowledgeComponentLink(entry_id=entry_id, component_id=component_id))
    return True


async def apply_push(
    session: AsyncSession, *, user: User, impersonator: User | None, push: PushIn
) -> dict[str, Any]:
    """Upsert a push's entries (the only writer of `KnowledgeEntry` rows). Checks everything
    before it writes anything, so a refused push leaves the index as it was."""
    project = await session.get(Project, push.project_id)
    if project is None:
        raise KnowledgeError("not_found", "Project not found", 404)
    _check_entries(push)
    homes = {entry.ref: _home_url(entry) for entry in push.entries}
    targets = await _resolve_targets(session, push)
    shared = await _visibility(session, user, impersonator, push.home_doc_id)
    if not shared and impersonator is not None:
        raise KnowledgeError("impersonating", "A personal index is its owner's alone: it is "
                             "neither read nor written while you act as someone else.", 403)
    workspace = push.scope_level == KnowledgeScope.workspace.value
    scope_id = None if workspace else push.project_id
    scope_label = (push.scope_label or (GLOBAL_LABEL if workspace else None))
    if not await _may_write_scope(session, user, push.scope_level, scope_id, shared=shared):
        who = ("a planner or an admin" if workspace
               else "a planner who may edit this project")
        raise KnowledgeError("not_planner", f"A shared push for this scope needs {who}; a "
                             "push from a personal rulebook (no shared home document) is "
                             "anyone's.", 403)
    owner = None if shared else user.id

    refs = [e.ref for e in push.entries] + list(push.retired)
    existing = {
        e.ref: e for e in (await session.execute(
            select(KnowledgeEntry).where(KnowledgeEntry.source == SOURCE,
                                         col(KnowledgeEntry.ref).in_(refs or [""]))
        )).scalars().all()
    }
    # Every entry the push would change must be the caller's to change: check them all first.
    for ref in refs:
        held = existing.get(ref)
        if held is None:
            continue
        theirs = held.private_to_user_id is not None and held.private_to_user_id != user.id
        same_scope = (held.scope_level, held.scope_id) == (push.scope_level, scope_id)
        if theirs or (held.private_to_user_id is None and owner is not None) or (
            not same_scope and not await _may_write_scope(
                session, user, held.scope_level, held.scope_id,
                shared=held.private_to_user_id is None)
        ):
            raise KnowledgeError("knowledge_ref_taken", f"{ref} is held by another index "
                                 "(someone else's, a shared one this push would make personal, "
                                 "or a scope you may not write).", 409, ref=ref)

    links = await _links(session, [e.id for e in existing.values() if e.id is not None])
    now = utcnow()
    added = updated = unchanged = retired = 0
    listed: set[str] = set()
    for entry_in in push.entries:
        listed.add(entry_in.ref)
        wanted = _fields(entry_in, homes[entry_in.ref], targets.adr_ids[entry_in.ref]) | {
            "scope_level": push.scope_level, "scope_id": scope_id, "scope_label": scope_label,
            "home_doc_id": push.home_doc_id, "source_version": push.source_version,
            "private_to_user_id": owner,
        }
        row = existing.get(entry_in.ref)
        if row is None:
            row = KnowledgeEntry(source=SOURCE, ref=entry_in.ref, pushed_at=now,
                                 pushed_by_user_id=user.id, **wanted)
            session.add(row)
            await session.flush()
            assert row.id is not None
            await _set_links(session, row.id, targets.component_ids[entry_in.ref], [])
            added += 1
            continue
        assert row.id is not None
        changed = any(getattr(row, key) != value for key, value in wanted.items())
        for key, value in wanted.items():
            setattr(row, key, value)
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
        row = existing.get(ref)
        if row is None:
            not_found.append(ref)
        elif row.state != KnowledgeState.retired.value:
            row.state = KnowledgeState.retired.value
            row.pushed_at = now
            row.pushed_by_user_id = user.id
            retired += 1
    if push.complete:
        for row in (await session.execute(
            select(KnowledgeEntry).where(
                KnowledgeEntry.source == SOURCE,
                KnowledgeEntry.scope_level == push.scope_level,
                col(KnowledgeEntry.scope_id).is_(None) if scope_id is None
                else col(KnowledgeEntry.scope_id) == scope_id,
                col(KnowledgeEntry.scope_label).is_(None) if scope_label is None
                else col(KnowledgeEntry.scope_label) == scope_label,
                col(KnowledgeEntry.private_to_user_id).is_(None) if owner is None
                else col(KnowledgeEntry.private_to_user_id) == owner,
                col(KnowledgeEntry.state) != KnowledgeState.retired.value)
        )).scalars().all():
            if row.ref not in listed:
                row.state = KnowledgeState.retired.value
                row.pushed_at = now
                row.pushed_by_user_id = user.id
                retired += 1
    await session.flush()
    return {
        "added": added, "updated": updated, "unchanged": unchanged, "retired": retired,
        "not_found": not_found, "visibility": "shared" if shared else "personal",
        "unmatched": {"components": targets.unmatched_components,
                      "adrs": targets.unmatched_adrs},
        "scope": {"level": push.scope_level, "id": scope_id, "label": scope_label,
                  "version": push.source_version, "complete": push.complete},
    }


# --------------------------------------------------------------------------- #
# Reads
# --------------------------------------------------------------------------- #


def shown_states(entries: Sequence[KnowledgeEntry]) -> dict[int, str]:
    """Each entry's shown state: as pushed, except an active or proposed entry whose scope's
    latest push carried another version, which shows as stale."""
    latest: dict[tuple[Any, ...], KnowledgeEntry] = {}
    for entry in entries:
        if entry.state == KnowledgeState.retired.value:
            continue  # retiring stamps a push time, not a version
        key = _scope_key(entry)
        best = latest.get(key)
        if best is None or (entry.pushed_at or utcnow()) > (best.pushed_at or utcnow()):
            latest[key] = entry
    out: dict[int, str] = {}
    for entry in entries:
        assert entry.id is not None
        newest = latest.get(_scope_key(entry))
        behind = (newest is not None and newest.source_version is not None
                  and entry.source_version != newest.source_version)
        live = entry.state in (KnowledgeState.active.value, KnowledgeState.proposed.value)
        out[entry.id] = KnowledgeState.stale.value if live and behind else entry.state
    return out


async def _scope_entries(
    session: AsyncSession, user: User, impersonator: User | None, project_id: int | None
) -> list[KnowledgeEntry]:
    """The entries a project shows (its own scope and the workspace's), or every visible entry,
    retired ones included (a read leaves them out unless asked)."""
    query = select(KnowledgeEntry).where(visible_clause(user, impersonator))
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
    asked for), ordered by kind and title."""
    pool = await _scope_entries(session, user, impersonator, project_id)
    states = shown_states(pool)
    links = await _links(session, [e.id for e in pool if e.id is not None])
    out: list[Shown] = []
    for entry in pool:
        assert entry.id is not None
        if not include_retired and entry.state == KnowledgeState.retired.value:
            continue
        if kind is not None and entry.kind != kind:
            continue
        if adr_id is not None and entry.adr_id != adr_id:
            continue
        components = links.get(entry.id, [])
        if component_id is not None and component_id not in components:
            continue
        out.append(Shown(entry, components, states[entry.id]))
    order = {k.value: i for i, k in enumerate(KnowledgeKind)}
    out.sort(key=lambda s: (order.get(s.entry.kind, 99), s.entry.title.lower(), s.entry.ref))
    return out


def _cited(entry: KnowledgeEntry) -> int | None:
    value = (entry.counts or {}).get("citations")
    return int(value) if isinstance(value, int) else None


def _waived(entry: KnowledgeEntry) -> int:
    value = (entry.counts or {}).get("waivers")
    return int(value) if isinstance(value, int) else 0


async def summary(
    session: AsyncSession, project_id: int, shown: Sequence[Shown]
) -> dict[str, Any]:
    """The project's Knowledge tab beyond the list: entries by kind, the components without a
    profile, the house rules never cited and those often waived, and each repository's run
    recipe."""
    by_kind = {k.value: 0 for k in KnowledgeKind}
    for item in shown:
        by_kind[item.entry.kind] = by_kind.get(item.entry.kind, 0) + 1
    profiled = {c for item in shown if item.entry.kind == KnowledgeKind.component_profile.value
                for c in item.component_ids}
    components = (await session.execute(
        select(ArchitectureComponent).where(ArchitectureComponent.project_id == project_id)
        .order_by(col(ArchitectureComponent.name))
    )).scalars().all()
    rules = [item for item in shown if item.entry.kind == KnowledgeKind.house_rule.value]
    repos = {r.repo.lower() for r in (await session.execute(
        select(ProjectRepository).where(ProjectRepository.project_id == project_id)
    )).scalars().all()}
    recipes = [item for item in shown if item.entry.kind == KnowledgeKind.run_recipe.value]
    return {
        "by_kind": by_kind,
        "stale": sum(1 for item in shown if item.shown_state == KnowledgeState.stale.value),
        "components_without_profile": [
            {"id": c.id, "name": c.name} for c in components if c.id not in profiled],
        "rules_never_cited": [_brief(item) for item in rules if _cited(item.entry) == 0],
        "rules_often_waived": [_brief(item) for item in rules
                               if _waived(item.entry) >= OFTEN_WAIVED],
        "run_recipes": [
            _brief(item) | {"repo": item.entry.scope_label,
                            "mapped": (item.entry.scope_label or "").lower() in repos}
            for item in recipes],
    }


def _brief(item: Shown) -> dict[str, Any]:
    return {"id": item.entry.id, "ref": item.entry.ref, "title": item.entry.title,
            "counts": dict(item.entry.counts or {}), "home_url": item.entry.home_url}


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
    components, and decision checks that name its decisions lose them (docs §9.4)."""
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
    await session.execute(update(KnowledgeEntry).where(
        col(KnowledgeEntry.adr_id).in_(adr_ids)).values(adr_id=None))
