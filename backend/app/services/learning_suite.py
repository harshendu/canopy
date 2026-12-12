"""The learning-suite link and its handshake — docs/LEARNING_SUITE.md §2.

canopy works with the learning suite only when an admin has turned the link on (`connected`)
and the gate `integrations.learning_suite` is on; otherwise it is standalone, and nothing of the
suite is shown, stored or answered (§2.4).

Single writers (`tests/test_learning_suite_link.py`): `set_mode` is the only writer of
`SuiteLink.mode` (and who turned it on, and when); `record_handshake` is the only writer of the
handshake's fields (the suite's name and versions, the vocabulary and its change, the rulebook's
link, the last session). A handshake that leaves out the vocabulary or the rulebook keeps the
stored ones. The demo seed records its handshake through `seed_handshake`, which checks it as a
session's is.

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

from dataclasses import dataclass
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
    """The suite's vocabulary from the last handshake, or None before the first one (when the
    profile's names can be checked for their form only)."""
    link = await get_link(session)
    if link is None or link.mode != SuiteMode.connected.value or not link.vocabulary:
        return None
    return dict(link.vocabulary)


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
) -> dict[str, Any]:
    """Keep the last handshake on the link. The only writer of the handshake's fields.

    A handshake that leaves out the vocabulary (it holds no name) or the rulebook keeps the
    stored one: a session that has not read them yet erases nothing. One that carries a
    vocabulary is compared with the stored one, and `vocabulary_change` becomes what it lost
    and added, with the two versions, or nothing when it is the same or nothing was stored
    before. Returns that change ({} for none)."""
    change: dict[str, Any] = {}
    if suite_vocabulary.carries_names(suite_vocabulary_):
        compared = suite_vocabulary.compare(link.vocabulary or None, suite_vocabulary_)
        if compared["lost"] or compared["added"]:
            change = {**compared, "from_version": link.suite_version,
                      "to_version": suite_version}
            link.vocabulary_changed_at = utcnow()
        link.vocabulary_change = change
        link.vocabulary = suite_vocabulary_
    if rulebook_url:
        link.rulebook_url = rulebook_url
    link.suite_name = suite_name
    link.suite_version = suite_version
    link.contract_version = contract
    link.last_handshake_at = utcnow()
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
    `invalid_vocabulary`), the rulebook's link (422 `invalid_rulebook`), at canopy's own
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
                         "The rulebook's link must be one https URL (it is shown, never read).",
                         422)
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
    """The profiles that name something the last handshake's vocabulary lacks (vocabulary
    drift: nothing is rewritten, each is flagged)."""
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
    view["vocabulary"] = dict(link.vocabulary or {})
    view["vocabulary_changed_at"] = link.vocabulary_changed_at
    view["vocabulary_change"] = dict(link.vocabulary_change or {})
    view["rulebook_url"] = link.rulebook_url
    if connected:
        view["profiles_with_unknown_names"] = await profiles_with_unknown_names(
            session, link.vocabulary or None)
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
            "effort, the cross-validation counts and the distinctness — tokens and numbers, at "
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
