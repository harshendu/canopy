"""The learning-suite link and its handshake — docs/LEARNING_SUITE.md §2.

canopy works with the learning suite only when an admin has turned the link on (`connected`)
and the gate `integrations.learning_suite` is on; otherwise it is standalone, and nothing of the
suite is shown, stored or answered (§2.4).

Single writers (`tests/test_learning_suite_link.py`): `set_mode` is the only writer of
`SuiteLink.mode` (and who turned it on, and when); `record_handshake` is the only writer of the
handshake's fields (the suite's name and versions, the vocabulary, when each kit was last seen
and its change, the link to the suite's knowledge home, the last session). A handshake that
leaves out the vocabulary or the knowledge home's link keeps the stored ones. The demo seed
records its handshake through `seed_handshake`, which checks it as a session's is.

A handshake's vocabulary is the handshaking session's: the suite's own kits plus any kit bound
on that machine, in that repository or for that session. So the stored vocabulary is merged,
not replaced (`merge_vocabulary`): the lists (levels, stages, concerns, dimensions, sources) are
the last handshake's, each kit a handshake carries replaces its stored entry, and a kit it
leaves out is kept, lenses and all, until no handshake has carried it for `KIT_KEEP_DAYS`.
Everything that reads the vocabulary (`vocabulary`: the profiles' validator and resolver, the
brief, the claim's profile, the rule suggestions' classes) reads that merge, so which session
shook hands last no longer flips a bound kit's names to unknown.

The handshake (`handshake`) answers a session with the umbrella plan's Appendix A.1 shapes:
standalone with a reason (`link_off`, `contract_major`) and nothing stored; or connected, with
the projects for the session's repository, the caller's rights on each, canopy's vocabulary and
the gate map. With no project found it lists the projects the caller may plan (`plannable`), so
the session can ask its person and call `link_repository`.

An artifact's `provenance` and `citations` (§6.3) are the suite's too: `artifact_fields` keeps
them, shape-checked, while connected, and nothing standalone; `hide_artifact_fields` takes them
out of a read while canopy is standalone.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.models.agent_token import AgentTokenRecord
from app.models.base import SuiteMode, TokenScope, utcnow
from app.models.learning import LINK_KEY, DevProfile, SuiteLink
from app.models.project import Project, Task
from app.models.user import User
from app.services import access, doc_kinds, repositories, suite_vocabulary
from app.services.features import effective_features, feature_enabled

GATE = "integrations.learning_suite"
RULEBOOK_LIMIT = 2000
UNKNOWN_LIST_LIMIT = 20
# How long a kit no handshake carries stays in the stored vocabulary: a kit bound in some
# sessions only (on one machine, in one repository) is kept while others shake hands.
KIT_KEEP_DAYS = 30


class SuiteError(Exception):
    """A refused learning-suite operation, with an HTTP status and a machine-readable code."""

    def __init__(self, code: str, message: str, status_code: int, **extra: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.extra = extra

    def detail(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, **self.extra}


def off() -> SuiteError:
    return SuiteError(
        "learning_suite_off",
        "The learning-suite link is off: canopy works standalone. An admin turns it on in "
        "Admin → Integrations → Learning suite.",
        409,
    )


# --------------------------------------------------------------------------- #
# The link
# --------------------------------------------------------------------------- #


async def get_link(session: AsyncSession) -> SuiteLink | None:
    return (
        await session.execute(select(SuiteLink).where(col(SuiteLink.link_key) == LINK_KEY))
    ).scalars().first()


async def gate_on(session: AsyncSession) -> bool:
    return await feature_enabled(session, GATE)


async def is_connected(session: AsyncSession) -> bool:
    """Connected: the gate on and the link on. Everything of the suite reads this."""
    if not await gate_on(session):
        return False
    link = await get_link(session)
    return link is not None and link.mode == SuiteMode.connected.value


async def require_connected(session: AsyncSession) -> SuiteLink:
    """The link, when connected; 409 `learning_suite_off` otherwise."""
    link = await get_link(session)
    if link is None or link.mode != SuiteMode.connected.value or not await gate_on(session):
        raise off()
    return link


async def vocabulary(session: AsyncSession) -> dict[str, Any] | None:
    """The suite's vocabulary as the handshakes left it (`merge_vocabulary`: the last one's
    lists, and every kit a handshake carried within `KIT_KEEP_DAYS`, counted now —
    `current_vocabulary`), or None before the first one (when the profile's names can be
    checked for their form only)."""
    link = await get_link(session)
    if link is None or link.mode != SuiteMode.connected.value or not link.vocabulary:
        return None
    return current_vocabulary(link.vocabulary, link.kits_seen, utcnow())


async def set_mode(session: AsyncSession, mode: SuiteMode, user: User) -> SuiteLink:
    """Turn the link on or off — an admin's decision, people-only (the route checks both).
    The only writer of `SuiteLink.mode`. Turning it off keeps every record already made."""
    link = await get_link(session)
    if link is None:
        link = SuiteLink(link_key=LINK_KEY)
        session.add(link)
    if link.mode != mode.value:
        link.mode = mode.value
        if mode == SuiteMode.connected:
            link.enabled_by_user_id = user.id
            link.enabled_at = utcnow()
    await session.flush()
    return link


# --------------------------------------------------------------------------- #
# Merging a handshake's vocabulary (pure)
# --------------------------------------------------------------------------- #


def _seen_at(entry: Any) -> datetime | None:
    """When a `kits_seen` entry says its kit was last carried (naive UTC), or None."""
    at = entry.get("at") if isinstance(entry, dict) else None
    if not isinstance(at, str):
        return None
    try:
        parsed = datetime.fromisoformat(at)
    except ValueError:
        return None
    return parsed.astimezone(UTC).replace(tzinfo=None) if parsed.tzinfo is not None else parsed


def _seen_repo(entry: Any) -> str | None:
    repo = entry.get("repo") if isinstance(entry, dict) else None
    return repo if isinstance(repo, str) and repo else None


def _size(vocab: dict[str, Any]) -> int:
    return len(json.dumps(vocab, separators=(",", ":"), default=str).encode())


def merge_vocabulary(
    stored: dict[str, Any] | None,
    seen: dict[str, Any] | None,
    carried: dict[str, Any],
    *,
    now: datetime,
    repo: str | None,
    fallback: datetime | None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The vocabulary to keep after a handshake that carried `carried` (checked, holding a
    name), and when each of its kits was last seen ({kit: {"at", "repo"}}). Pure.

    The lists (levels, stages, concerns, dimensions, sources) are the handshake's. Each kit it
    carries replaces its stored entry, seen `now` from `repo`. A stored kit it leaves out is
    kept with its lenses and modes while it was last seen within `KIT_KEEP_DAYS` — one with no
    `seen` entry (stored before kits were merged) counts as seen at `fallback`, the link's last
    handshake, or `now` — and dropped after that. The whole stays within a handshake's 16 KB:
    past it, the kept kits go, the one seen longest ago first. When the handshake's own
    vocabulary is past it already (its checked form, which fills in each kit's `lenses` and
    `modes`, can outgrow what was sent), dropping kept kits cannot help, and none goes."""
    merged: dict[str, Any] = {key: value for key, value in carried.items() if key != "kits"}
    carried_kits = carried.get("kits")
    kits: dict[str, Any] = dict(carried_kits) if isinstance(carried_kits, dict) else {}
    stamp = now.isoformat()
    kits_seen: dict[str, Any] = {kit: {"at": stamp, "repo": repo} for kit in kits}
    old_kits = (stored or {}).get("kits")
    old_seen = seen or {}
    horizon = now - timedelta(days=KIT_KEEP_DAYS)
    kept: list[tuple[datetime, str]] = []
    for kit, entry in (old_kits.items() if isinstance(old_kits, dict) else []):
        if kit in kits:
            continue
        at = _seen_at(old_seen.get(kit)) or fallback or now
        if at < horizon:
            continue  # no handshake has carried it for the whole window: dropped
        kits[kit] = entry
        kits_seen[kit] = {"at": at.isoformat(), "repo": _seen_repo(old_seen.get(kit))}
        kept.append((at, kit))
    if isinstance(carried_kits, dict) or kits:
        merged["kits"] = kits
    if _size(carried) <= suite_vocabulary.VOCABULARY_LIMIT:  # else no trim could bring it under
        for _, kit in sorted(kept):  # the oldest first, while the whole is over the bound
            if _size(merged) <= suite_vocabulary.VOCABULARY_LIMIT:
                break
            del kits[kit]
            del kits_seen[kit]
    return merged, kits_seen


def current_vocabulary(
    vocab: dict[str, Any] | None, seen: dict[str, Any] | None, now: datetime
) -> dict[str, Any]:
    """The stored vocabulary as it stands at `now`: a kit kept from an earlier handshake (seen
    before the newest stamp) and unseen for more than `KIT_KEEP_DAYS` is left out, as the next
    handshake will drop it, so the window holds between handshakes too. The last handshake's
    kits stay however long ago it was, and so does a kit with no stamp (stored before kits
    were merged). Nothing is written: `record_handshake` stays the one writer, and the next
    handshake reports the drop. Pure."""
    current = dict(vocab or {})
    kits = current.get("kits")
    if not isinstance(kits, dict):
        return current
    entries = seen or {}
    stamps = {kit: at for kit in kits if (at := _seen_at(entries.get(kit))) is not None}
    if not stamps:
        return current
    latest = max(stamps.values())
    horizon = now - timedelta(days=KIT_KEEP_DAYS)
    current["kits"] = {kit: entry for kit, entry in kits.items()
                       if not (kit in stamps and stamps[kit] < latest and stamps[kit] < horizon)}
    return current


def kits_not_in_last_handshake(
    vocab: dict[str, Any] | None, seen: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """The stored kits the last handshake that carried kits left out — kept from an earlier
    one (a kit bound in other sessions), each with when and from which repository a handshake
    last carried it. Every kit a handshake carries is stamped with that handshake's time, so
    these are the kits seen before the newest stamp. Pure."""
    kits = (vocab or {}).get("kits")
    if not isinstance(kits, dict):
        return []
    entries = seen or {}
    known: dict[str, datetime] = {}
    for kit in kits:
        at = _seen_at(entries.get(kit))
        if at is not None:
            known[kit] = at
    if not known:
        return []
    latest = max(known.values())
    return [{"kit": kit, "last_seen": at, "repo": _seen_repo(entries.get(kit))}
            for kit, at in sorted(known.items()) if at < latest]


async def record_handshake(
    session: AsyncSession,
    link: SuiteLink,
    *,
    suite_name: str,
    suite_version: str,
    contract: str,
    suite_vocabulary_: dict[str, Any],
    rulebook_url: str | None,
    user_id: int | None,
    session_ref: str | None,
    repo: str | None = None,
) -> dict[str, Any]:
    """Keep the last handshake on the link. The only writer of the handshake's fields.

    A handshake that leaves out the vocabulary (it holds no name) or the knowledge home's link
    keeps the stored one: a session that has not read them yet erases nothing. One that
    carries a vocabulary is merged with the stored one (`merge_vocabulary`: a kit it leaves out
    is kept until unseen for `KIT_KEEP_DAYS`), and `vocabulary_change` becomes what the merge
    lost and added against the stored one, with the two versions (as data: the same version
    on both sides when only the session differs), or nothing when it is the same or nothing
    was stored before. So a kit bound in another session is not lost; a lens a carried kit no
    longer lists is, and so is a kit unseen past the window. Returns that change ({} for
    none)."""
    change: dict[str, Any] = {}
    now = utcnow()
    if suite_vocabulary.carries_names(suite_vocabulary_):
        merged, kits_seen = merge_vocabulary(
            link.vocabulary or None, link.kits_seen or None, suite_vocabulary_, now=now,
            repo=repo, fallback=link.last_handshake_at,
        )
        compared = suite_vocabulary.compare(link.vocabulary or None, merged)
        if compared["lost"] or compared["added"]:
            change = {**compared, "from_version": link.suite_version,
                      "to_version": suite_version}
            link.vocabulary_changed_at = now
        link.vocabulary_change = change
        link.vocabulary = merged
        link.kits_seen = kits_seen
    if rulebook_url:
        link.rulebook_url = rulebook_url
    link.suite_name = suite_name
    link.suite_version = suite_version
    link.contract_version = contract
    link.last_handshake_at = now
    link.last_handshake_user_id = user_id
    link.last_handshake_session = session_ref
    await session.flush()
    return change


def _checked_vocabulary(raw: Any) -> suite_vocabulary.VocabularyCheck:
    checked = suite_vocabulary.check_vocabulary(raw)
    if checked.problems:
        raise SuiteError("invalid_vocabulary",
                         "A handshake's vocabulary is names only, at most 16 KB.", 422,
                         problems=checked.problems[:UNKNOWN_LIST_LIMIT])
    return checked


async def seed_handshake(
    session: AsyncSession,
    link: SuiteLink,
    *,
    suite_name: str,
    suite_version: str,
    vocabulary: Any,
    rulebook_url: str | None,
    user_id: int | None,
    session_ref: str | None,
) -> dict[str, Any]:
    """Record the demo seed's handshake, checked as a session's is: the vocabulary (422
    `invalid_vocabulary`), the knowledge home's link (422 `invalid_rulebook`), at canopy's own
    contract version. The seed calls this, so that the vocabulary module stays with the link's
    code (`tests/test_learning_suite_isolation.py`)."""
    checked = _checked_vocabulary(vocabulary)
    return await record_handshake(
        session, link, suite_name=suite_name, suite_version=suite_version,
        contract=suite_vocabulary.CONTRACT_VERSION, suite_vocabulary_=checked.vocabulary,
        rulebook_url=_rulebook(rulebook_url), user_id=user_id, session_ref=session_ref,
    )


# --------------------------------------------------------------------------- #
# The handshake
# --------------------------------------------------------------------------- #


@dataclass
class HandshakeInput:
    suite_name: str
    suite_version: str
    contract: str
    vocabulary: Any = None
    rulebook: str | None = None
    repo: str | None = None
    paths: list[str] | None = None
    session_ref: str | None = None


def _rulebook(value: str | None) -> str | None:
    text = (value or "").strip()
    if not text:
        return None
    if not text.lower().startswith("https://") or len(text) > RULEBOOK_LIMIT or any(
        c.isspace() for c in text
    ):
        raise SuiteError("invalid_rulebook",
                         "The link to the suite's knowledge home must be one https URL (it is "
                         "shown, never read).", 422)
    return text


async def _visible_projects(
    session: AsyncSession, token: AgentTokenRecord | None, ids: list[int] | None = None
) -> list[Project]:
    stmt = select(Project).where(col(Project.archived).is_(False))
    if ids is not None:
        stmt = stmt.where(col(Project.id).in_(ids or [-1]))
    projects = list((await session.execute(stmt.order_by(col(Project.id)))).scalars().all())
    if token is not None and token.project_ids:
        allowed = set(token.project_ids)
        projects = [p for p in projects if p.id in allowed]
    return projects


async def may_plan(session: AsyncSession, user: User, project: Project) -> bool:
    """A planner of the project: an admin, or a planner role who may edit it."""
    return await access.project_can_edit(session, user, project)


async def handshake(
    session: AsyncSession,
    *,
    user: User,
    scope: TokenScope,
    token: AgentTokenRecord | None,
    request: HandshakeInput,
) -> dict[str, Any]:
    """Answer a session's handshake (§2.2). The gate is the route's; with the link off, or
    another contract major, nothing the request carried is stored."""
    ours = suite_vocabulary.CONTRACT_VERSION
    link = await get_link(session)
    if link is None or link.mode != SuiteMode.connected.value:
        return {"mode": SuiteMode.standalone.value, "reason": "link_off", "contract": ours}
    if not suite_vocabulary.same_major(request.contract):
        return {
            "mode": SuiteMode.standalone.value,
            "reason": "contract_major",
            "contract": ours,
            "suite_contract": request.contract,
            "update": suite_vocabulary.older_side(request.contract),
        }
    checked = _checked_vocabulary(request.vocabulary)
    rulebook = _rulebook(request.rulebook)
    try:
        paths = repositories.normalize_paths(request.paths)
    except repositories.RepositoryError as exc:
        raise SuiteError("invalid_paths", str(exc), 422) from exc
    change = await record_handshake(
        session, link,
        suite_name=request.suite_name, suite_version=request.suite_version,
        contract=request.contract, suite_vocabulary_=checked.vocabulary,
        rulebook_url=rulebook, user_id=user.id, session_ref=request.session_ref,
        repo=repositories.normalize_repo(request.repo),
    )
    found = await repositories.find_projects(session, request.repo, paths)

    visible = await _visible_projects(session, token, [f.project_id for f in found])
    by_id = {p.id: p for p in visible}
    planned = await access.plannable_project_ids(session, user, visible)
    projects: list[dict[str, Any]] = []
    rights: dict[str, dict[str, bool]] = {}
    for item in found:
        project = by_id.get(item.project_id)
        if project is None:
            continue
        projects.append({"id": project.id, "key": project.key, "name": project.name,
                         "found_by": item.found_by})
        plan = project.id in planned
        # The person's rights: approvals and delegation happen in canopy's UI, by them.
        rights[str(project.id)] = {"plan": plan, "approve": plan, "delegate": plan}
    kinds = {key: info.stage for key, info in (await doc_kinds.load_catalog(session)).items()}
    answer: dict[str, Any] = {
        "mode": SuiteMode.connected.value,
        "contract": ours,
        "projects": projects,
        "rights": rights,
        "vocabulary": suite_vocabulary.canopy_vocabulary(kinds),
        "features": await effective_features(session),
        "token_scope": scope.value,
    }
    if not projects:
        everything = await _visible_projects(session, token)
        plannable = await access.plannable_project_ids(session, user, everything)
        answer["plannable"] = [{"id": p.id, "key": p.key, "name": p.name}
                               for p in everything if p.id in plannable]
    if change:
        answer["vocabulary_change"] = change
    if checked.dropped:
        answer["ignored_vocabulary"] = checked.dropped
    return answer


# --------------------------------------------------------------------------- #
# What the admin card and the editors show
# --------------------------------------------------------------------------- #


async def _scope_keys(
    session: AsyncSession, rows: list[DevProfile]
) -> dict[tuple[str, int], str | None]:
    project_ids = [r.scope_id for r in rows if r.scope_level == "project"]
    task_ids = [r.scope_id for r in rows if r.scope_level == "task"]
    keys: dict[tuple[str, int], str | None] = {}
    if project_ids:
        for project in (await session.execute(
                select(Project).where(col(Project.id).in_(project_ids)))).scalars().all():
            assert project.id is not None
            keys[("project", project.id)] = project.key
    if task_ids:
        for task in (await session.execute(
                select(Task).where(col(Task.id).in_(task_ids)))).scalars().all():
            assert task.id is not None
            keys[("task", task.id)] = task.key or f"T{task.id}"
    return keys


async def profiles_with_unknown_names(
    session: AsyncSession, vocab: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """The profiles that name something the stored vocabulary lacks (vocabulary drift: a lens
    a kit no longer lists, a kit no handshake has carried for `KIT_KEEP_DAYS`; nothing is
    rewritten, each is flagged)."""
    if not vocab:
        return []
    from app.services import dev_profile

    rows = list((await session.execute(
        select(DevProfile).order_by(col(DevProfile.scope_level), col(DevProfile.scope_id))
    )).scalars().all())
    flagged = [(row, dev_profile.unknown_names(row.as_profile(), vocab)) for row in rows]
    flagged = [(row, names) for row, names in flagged if names]
    keys = await _scope_keys(session, [row for row, _ in flagged])
    return [
        {"scope_level": row.scope_level, "scope_id": row.scope_id,
         "key": keys.get((row.scope_level, row.scope_id)), "names": names}
        for row, names in flagged[:UNKNOWN_LIST_LIMIT]
    ]


async def _user_name(session: AsyncSession, user_id: int | None) -> str | None:
    if user_id is None:
        return None
    user = await session.get(User, user_id)
    return (user.full_name or user.email) if user is not None else None


async def link_view(session: AsyncSession) -> dict[str, Any]:
    """The link as the admin card, the profile editors and the sessions read it."""
    link = await get_link(session)
    connected = link is not None and link.mode == SuiteMode.connected.value
    view: dict[str, Any] = {
        "mode": SuiteMode.connected.value if connected else SuiteMode.standalone.value,
        "reason": None if connected else "link_off",
        "contract": suite_vocabulary.CONTRACT_VERSION,
        "enabled_at": None, "enabled_by": None, "suite": None, "last_handshake": None,
        "vocabulary": {}, "vocabulary_changed_at": None, "vocabulary_change": {},
        "kits_seen": {}, "kits_not_in_last_handshake": [], "kit_keep_days": KIT_KEEP_DAYS,
        "rulebook_url": None, "profiles_with_unknown_names": [],
    }
    if link is None:
        return view
    view["enabled_at"] = link.enabled_at
    view["enabled_by"] = await _user_name(session, link.enabled_by_user_id)
    if link.last_handshake_at is not None:
        view["suite"] = {"name": link.suite_name, "version": link.suite_version,
                         "contract": link.contract_version}
        view["last_handshake"] = {
            "at": link.last_handshake_at,
            "by": await _user_name(session, link.last_handshake_user_id),
            "session": link.last_handshake_session,
        }
    seen = dict(link.kits_seen or {})
    current = current_vocabulary(link.vocabulary, seen, utcnow())
    current_kits = current.get("kits")
    view["vocabulary"] = current
    view["kits_seen"] = {kit: {"at": _seen_at(entry), "repo": _seen_repo(entry)}
                         for kit, entry in seen.items()
                         if not isinstance(current_kits, dict) or kit in current_kits}
    view["kits_not_in_last_handshake"] = kits_not_in_last_handshake(current, seen)
    view["vocabulary_changed_at"] = link.vocabulary_changed_at
    view["vocabulary_change"] = dict(link.vocabulary_change or {})
    view["rulebook_url"] = link.rulebook_url
    if connected:
        view["profiles_with_unknown_names"] = await profiles_with_unknown_names(
            session, current or None)
    return view


# --------------------------------------------------------------------------- #
# An artifact's provenance and citations (§6.3)
# --------------------------------------------------------------------------- #

# The keys of an artifact's data that are the suite's: kept only while connected.
ARTIFACT_FIELDS: tuple[str, ...] = ("provenance", "citations")


async def artifact_fields(
    session: AsyncSession, raw: dict[str, Any]
) -> tuple[dict[str, Any], list[str]]:
    """What canopy keeps of an artifact's `provenance` and `citations` (docs/LEARNING_SUITE.md
    §6.3), and the provenance's keys it dropped: connected, their shape is checked — keys canopy
    does not know are dropped and named (`profile.skip`, `mood`), a bad shape is refused (422
    `invalid_provenance`, with the problems); standalone, nothing, and nothing named (§2.4).
    Empty ones are not kept."""
    if not any(raw.get(name) for name in ARTIFACT_FIELDS) or not await is_connected(session):
        return {}, []
    provenance = suite_vocabulary.check_provenance(raw.get("provenance") or None)
    citations = suite_vocabulary.check_citations(raw.get("citations") or None)
    problems = provenance.problems + citations.problems
    if problems:
        raise SuiteError(
            "invalid_provenance",
            "An artifact's provenance is the suite's versions, the profile, the reasoning "
            "effort, the cross-validation counts, the distinctness and, from contract 2.4, the "
            "suite's run, its packs and its item counts — tokens and numbers, at "
            "most 4 KB; its citations are at most 100 references of 1 to 300 characters.",
            422, problems=problems[:UNKNOWN_LIST_LIMIT],
        )
    kept: dict[str, Any] = {}
    if provenance.provenance:
        kept["provenance"] = provenance.provenance
    if citations.citations:
        kept["citations"] = citations.citations
    return kept, provenance.dropped[:UNKNOWN_LIST_LIMIT]


def hide_artifact_fields(data: dict[str, Any]) -> dict[str, Any]:
    """An artifact's data without the suite's fields — what a read shows while canopy is
    standalone (§2.4: a provenance kept while connected stays, hidden)."""
    if not any(name in data for name in ARTIFACT_FIELDS):
        return data
    return {k: v for k, v in data.items() if k not in ARTIFACT_FIELDS}
