"""Development profiles, stored — docs/LEARNING_SUITE.md §3.

The pure resolver and validator are `dev_profile.py`; this module loads the layers, answers a
scope's profile and a task's effective one, writes a profile with the floor's checks, deletes
one, and records a session's run below the floor (`WorkEvent` `profile_waived`).

Who may set what (§3.3):

* **project** — a planner of the project, and a person: an agent token stages a `dev_profile`
  proposal item instead, which a planner applies.
* **feature** — a planner of the project, or the feature's owner if they are a contributor
  (an agent token acting for either too). The floor only a planner, and only a person.
* **task** — a planner of the project, or the task's assignee if they are a contributor (an
  agent token acting for either too). The floor (`minimum`, `required`) only a planner, and
  only a person.
* **a waiver** (a run below the floor) — a contributor who plans the project, is the task's
  assignee, or holds the task's active claim (the same person and token that claimed it).

A token scoped to some projects (`AgentTokenRecord.project_ids`) writes in those alone.

A write that adds a choice below a floor set at its own level or a less specific one is refused
(422 `below_floor`, naming the floor and where it was set); one that adds a problem to the
profile itself is refused too (422 `invalid_profile`). What was already there before the write
(a floor raised later over a task's choice, a name the suite has since dropped) is kept and
shown, never rewritten. A write sets the fields its body names, whole; `null` clears one.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.models.base import ClaimState, DevProfileScope, UserRole, WorkEventKind, utcnow
from app.models.learning import DevProfile
from app.models.lifecycle import ProductFeature
from app.models.project import Project, Task
from app.models.user import User
from app.models.work import WorkClaim, WorkEvent
from app.services import dev_profile, learning_suite, work_service
from app.services.learning_suite import SuiteError
from app.services.work_service import Caller

LEVELS: tuple[str, ...] = (
    DevProfileScope.project.value, DevProfileScope.feature.value, DevProfileScope.task.value,
)
FLOOR_FIELDS: tuple[str, ...] = ("minimum", "required")
# Fields whose empty value means "unset" (an empty `kits` list is a choice: no kits).
_EMPTY_IS_UNSET = ("stages", "skip", "required", "note")
WAIVER_REASON_LIMIT = 500
# Who writes their own work: planners and engineers, not viewers (`api.deps.is_contributor`;
# a legacy `member` reads as an architect).
CONTRIBUTOR_ROLES = frozenset({UserRole.admin, UserRole.architect, UserRole.engineering_manager,
                               UserRole.member, UserRole.engineer})
WAIVER_VIOLATIONS = 20
_VIOLATION_KEYS = ("field", "stage", "value", "floor", "chosen_at", "floor_at")


@dataclass
class Target:
    """A profile's scope: a project, a feature or a task (with its project)."""

    level: str
    project: Project
    task: Task | None = None
    feature: ProductFeature | None = None

    @property
    def scope_id(self) -> int:
        row: Task | ProductFeature | Project = (
            self.task if self.task is not None
            else self.feature if self.feature is not None
            else self.project
        )
        assert row.id is not None
        return row.id

    @property
    def key(self) -> str:
        if self.task is not None:
            return self.task.key or f"T{self.task.id}"
        if self.feature is not None:
            return self.feature.key
        return self.project.key


async def target_for(session: AsyncSession, level: str, scope_id: int) -> Target:
    if level == DevProfileScope.feature.value:
        feature = await session.get(ProductFeature, scope_id)
        project = await session.get(Project, feature.project_id) if feature is not None else None
        if feature is None or project is None:
            raise SuiteError("not_found", "Feature not found", 404)
        return Target(level, project, feature=feature)
    if level == DevProfileScope.task.value:
        task = await session.get(Task, scope_id)
        project = await session.get(Project, task.project_id) if task is not None else None
        if task is None or project is None:
            raise SuiteError("not_found", "Task not found", 404)
        return Target(level, project, task)
    if level == DevProfileScope.project.value:
        project = await session.get(Project, scope_id)
        if project is None:
            raise SuiteError("not_found", "Project not found", 404)
        return Target(level, project)
    raise SuiteError("not_found", f"No profiles on a {level} yet", 404)


async def load(session: AsyncSession, level: str, scope_id: int) -> DevProfile | None:
    return (
        await session.execute(
            select(DevProfile).where(
                col(DevProfile.scope_level) == level, col(DevProfile.scope_id) == scope_id
            )
        )
    ).scalars().first()


Overlay = dict[tuple[str, int], dict[str, Any]]


async def layers_for(
    session: AsyncSession, target: Target, overlay: Overlay | None = None
) -> list[dict[str, Any]]:
    """The layers canopy holds for a scope, most specific first: a task's own, its feature's
    (the first live feature it belongs to, with `planning.lifecycle` on), then its project's.
    `overlay` holds profiles not written yet, by (level, scope id) — a proposal's earlier
    items — and a layer it holds is read from there instead of the database."""

    async def profile(level: str, scope_id: int) -> dict[str, Any]:
        if overlay is not None and (level, scope_id) in overlay:
            return dict(overlay[(level, scope_id)])
        row = await load(session, level, scope_id)
        return row.as_profile() if row is not None else {}

    layers: list[dict[str, Any]] = []
    feature = target.feature
    if target.task is not None:
        layers.append({"level": DevProfileScope.task.value, "key": target.key,
                       "profile": await profile(DevProfileScope.task.value, target.scope_id)})
        from app.services import lifecycle_service

        feature = await lifecycle_service.feature_for_profile(session, target.task)
    if feature is not None and feature.id is not None:
        layers.append({"level": DevProfileScope.feature.value, "key": feature.key,
                       "profile": await profile(DevProfileScope.feature.value, feature.id)})
    assert target.project.id is not None
    layers.append({"level": DevProfileScope.project.value, "key": target.project.key,
                   "profile": await profile(DevProfileScope.project.value, target.project.id)})
    return layers


def _kit_names(vocab: dict[str, Any] | None) -> list[str] | None:
    kits = (vocab or {}).get("kits")
    return list(kits) if isinstance(kits, dict) else None


def resolve(layers: list[dict[str, Any]], vocab: dict[str, Any] | None) -> dict[str, Any]:
    """Layers a caller assembled itself, resolved against the suite's kit names (the feature
    lifecycle reads a whole board's profiles in one pass, `lifecycle_service.load_many`)."""
    return dev_profile.resolve(layers, _kit_names(vocab))


def _unknown(layers: list[dict[str, Any]], vocab: dict[str, Any] | None) -> list[str]:
    out: list[str] = []
    for layer in layers:
        for name in dev_profile.unknown_names(layer["profile"], vocab):
            if name not in out:
                out.append(name)
    return out


async def view(session: AsyncSession, target: Target) -> dict[str, Any]:
    """A scope's own profile, as its editor reads it."""
    vocab = await learning_suite.vocabulary(session)
    row = await load(session, target.level, target.scope_id)
    profile = row.as_profile() if row is not None else {}
    updated_by = await session.get(User, row.updated_by_user_id) if (
        row is not None and row.updated_by_user_id is not None) else None
    return {
        "scope_level": target.level,
        "scope_id": target.scope_id,
        "key": target.key,
        "profile": profile,
        "updated_at": row.updated_at if row is not None else None,
        "updated_by": (updated_by.full_name or updated_by.email) if updated_by else None,
        "names_checked": vocab is not None,
        "unknown": dev_profile.unknown_names(profile, vocab),
    }


async def effective(session: AsyncSession, target: Target) -> dict[str, Any]:
    """A task's effective profile (the umbrella's Appendix A.2): canopy's layers resolved, with
    the layers themselves, so the suite can place its own around them."""
    vocab = await learning_suite.vocabulary(session)
    layers = await layers_for(session, target)
    resolved = dev_profile.resolve(layers, _kit_names(vocab))
    return {
        "task": target.key,
        "effective": resolved["effective"],
        "from": resolved["from"],
        "violations": resolved["violations"],
        "raised": resolved["raised"],
        "layers": layers,
        "unknown": _unknown(layers, vocab),
        "names_checked": vocab is not None,
    }


# --------------------------------------------------------------------------- #
# Writing
# --------------------------------------------------------------------------- #


def merge(before: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    """The profile after a write: each field the body names replaces the stored one whole;
    `None` (or an empty value, except `kits`) clears it."""
    after = dict(before)
    for key, value in changes.items():
        if value is None or (key in _EMPTY_IS_UNSET and not value) or (
            key == "minimum" and value == {}
        ):
            after.pop(key, None)
        else:
            after[key] = value
    return after


async def _may_plan(session: AsyncSession, caller: Caller, target: Target) -> bool:
    return await learning_suite.may_plan(session, caller.user, target.project)


def _contributor(caller: Caller) -> bool:
    return UserRole(caller.user.role) in CONTRIBUTOR_ROLES


def _within_token(caller: Caller, project: Project) -> None:
    """A token scoped to some projects acts in those alone, as it finds work only there
    (`work_service.scoped_projects`); raises a 403 SuiteError."""
    token = caller.token
    if token is not None and token.project_ids and project.id not in set(token.project_ids):
        raise SuiteError(
            "not_permitted", f"This agent token works only in its own projects, not {project.key}",
            403,
        )


def _human_only(what: str) -> SuiteError:
    return SuiteError(
        "human_only",
        f"{what} is set by a person in canopy. Stage a `dev_profile` proposal item instead "
        "(propose_changes), which a planner reviews and applies.",
        403,
    )


async def check_permission(
    session: AsyncSession, target: Target, caller: Caller, *, floor_change: bool
) -> None:
    """Who may set what (§3.3); raises a 403 SuiteError."""
    _within_token(caller, target.project)
    if caller.is_agent and target.level == DevProfileScope.project.value:
        raise _human_only("A project's profile")
    if caller.is_agent and floor_change:
        raise _human_only("A floor (minimum, required)")
    planner = await _may_plan(session, caller, target)
    if planner:
        return
    mine = _contributor(caller) and caller.engineer_id is not None and (
        (target.task is not None and target.task.assignee_engineer_id == caller.engineer_id)
        or (target.task is None and target.feature is not None
            and target.feature.owner_engineer_id == caller.engineer_id)
    )
    if not mine:
        raise SuiteError(
            "not_permitted",
            "Only the project's planners (or, on a task, its assignee; on a feature, its owner) "
            "can change this profile",
            403,
        )
    if floor_change:
        who = "owner" if target.task is None else "assignee"
        raise SuiteError(
            "floor_planners_only",
            f"The {who} may change anything above the floor, and not the floor itself: ask "
            "a planner of the project, or stage a `dev_profile` proposal item.",
            403,
        )


def _new(after: list[dict[str, Any]], before: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [item for item in after if item not in before]


async def form_problems(session: AsyncSession, profile: dict[str, Any]) -> list[dict[str, Any]]:
    """A profile's own problems against the suite's vocabulary as the handshakes left it
    (`learning_suite.vocabulary`), before any scope has it (a draft task's,
    docs/LEARNING_SUITE.md §5.3; its floor is checked when the task is made)."""
    return dev_profile.validate(profile, await learning_suite.vocabulary(session))


def changes_floor(before: dict[str, Any], after: dict[str, Any]) -> bool:
    """Whether a change touches a profile's floor (`minimum`, `required`), which only people
    set: the resolver's own comparison, for a draft task's profile (`drafts.check_floor`),
    whose module does not import the resolver."""
    return dev_profile.changes_floor(before, after)


async def check_profile(
    session: AsyncSession,
    target: Target,
    before: dict[str, Any],
    after: dict[str, Any],
    *,
    overlay: Overlay | None = None,
) -> None:
    """The write's own problems and the floor across the layers; raises a 422 SuiteError for
    what the write adds. `overlay`: the layers' profiles as a proposal's earlier items leave
    them (`layers_for`)."""
    vocab = await learning_suite.vocabulary(session)
    problems = _new(dev_profile.validate(after, vocab), dev_profile.validate(before, vocab))
    if problems:
        raise SuiteError("invalid_profile", "The profile has problems; nothing was saved.", 422,
                         problems=problems, names_checked=vocab is not None)
    layers = await layers_for(session, target, overlay)  # the scope's own layer comes first
    kit_names = _kit_names(vocab)
    layers_before = [{**layers[0], "profile": before}, *layers[1:]]
    layers_after = [{**layers[0], "profile": after}, *layers[1:]]
    added = _new(dev_profile.resolve(layers_after, kit_names)["violations"],
                 dev_profile.resolve(layers_before, kit_names)["violations"])
    below = [v for v in added if v["chosen_at"] == target.level]
    if below:
        first = below[0]
        raise SuiteError(
            "below_floor",
            f"{first['field']} {first['value']!s} is below the floor ({first['floor']}) set on "
            f"the {first['floor_at']}; nothing was saved.",
            422,
            violations=below,
        )


def _store(row: DevProfile, profile: dict[str, Any]) -> None:
    row.effort = profile.get("effort")
    row.stages = dict(profile.get("stages") or {})
    row.kits = list(profile["kits"]) if profile.get("kits") is not None else None
    row.skip = list(profile.get("skip") or [])
    row.lead = profile.get("lead")
    minimum = profile.get("minimum")
    row.minimum = dict(minimum) if isinstance(minimum, dict) else minimum
    row.required = list(profile.get("required") or [])
    row.verify_on = list(profile["verify_on"]) if profile.get("verify_on") is not None else None
    row.note = profile.get("note")


async def write(
    session: AsyncSession, target: Target, changes: dict[str, Any], caller: Caller
) -> DevProfile | None:
    """Set the fields `changes` names on a scope's profile, with every check. Returns the row,
    or None when the profile became empty (and was removed). The caller commits."""
    row = await load(session, target.level, target.scope_id)
    before = row.as_profile() if row is not None else {}
    after = merge(before, changes)
    await check_permission(session, target, caller,
                           floor_change=dev_profile.changes_floor(before, after))
    await check_profile(session, target, before, after)
    if not after:
        if row is not None:
            await session.delete(row)
            await session.flush()
        return None
    if row is None:
        row = DevProfile(scope_level=target.level, scope_id=target.scope_id)
        session.add(row)
    _store(row, after)
    row.updated_by_user_id = caller.user_id
    row.updated_at = utcnow()
    await session.flush()
    return row


async def remove(session: AsyncSession, target: Target, caller: Caller) -> bool:
    """Delete a scope's profile: whoever may write it, and a planner (a person) when it holds
    a floor."""
    row = await load(session, target.level, target.scope_id)
    if row is None:
        return False
    before = row.as_profile()
    await check_permission(session, target, caller,
                           floor_change=any(before.get(f) for f in FLOOR_FIELDS))
    await session.delete(row)
    await session.flush()
    return True


async def _holds_claim(session: AsyncSession, task: Task, caller: Caller) -> bool:
    """Does the caller hold the task's active claim, as the same person and the same token
    (`work_service.ensure_holder`)?"""
    if task.active_claim_id is None:
        return False
    claim = await session.get(WorkClaim, task.active_claim_id)
    return (
        claim is not None
        and claim.state == ClaimState.active.value
        and claim.user_id == caller.user_id
        and claim.agent_token_id == caller.token_id
    )


async def check_waiver_permission(session: AsyncSession, task: Task, caller: Caller) -> None:
    """Who may record a run below the floor on a task (§3.3): a contributor who plans its
    project, is its assignee, or holds its active claim; a token only in its own projects.
    Raises a 403 SuiteError."""
    project = await session.get(Project, task.project_id)
    if project is None:
        raise SuiteError("not_found", "Project not found", 404)
    _within_token(caller, project)
    if not _contributor(caller):
        raise SuiteError("not_permitted", "Viewers cannot record work on a task", 403)
    if await learning_suite.may_plan(session, caller.user, project):
        return
    if caller.engineer_id is not None and task.assignee_engineer_id == caller.engineer_id:
        return
    if await _holds_claim(session, task, caller):
        return
    raise SuiteError(
        "not_permitted",
        "Only a planner of the project, the task's assignee or the session holding the task's "
        "claim records a waiver on it",
        403,
    )


def _clean_violation(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    out: dict[str, Any] = {}
    for key in _VIOLATION_KEYS:
        value = raw.get(key)
        if value is None or isinstance(value, bool):
            out[key] = None
        else:
            out[key] = str(value)[:64]
    return out


def record_waiver(
    session: AsyncSession,
    task: Task,
    caller: Caller,
    *,
    reason: str,
    violations: list[Any],
    session_ref: str | None = None,
) -> WorkEvent:
    """Record a session's run below the floor (the suite's `--below-floor`) on the task, for
    the retrospective to count. The caller commits."""
    text = " ".join((reason or "").split())
    if not text:
        raise SuiteError("reason_required", "Say why the run went below the floor.", 422)
    cleaned = [v for v in (_clean_violation(raw) for raw in violations) if v is not None]
    data: dict[str, Any] = {
        "reason": text[:WAIVER_REASON_LIMIT],
        "violations": cleaned[:WAIVER_VIOLATIONS],
    }
    if session_ref:
        data["session"] = session_ref[:200]
    return work_service.record_event(
        session, kind=WorkEventKind.profile_waived, project_id=task.project_id,
        task_id=task.id, caller=caller, data=data,
    )
