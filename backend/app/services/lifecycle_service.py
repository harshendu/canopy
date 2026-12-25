"""The feature lifecycle, stored — docs/LEARNING_SUITE.md §4.

`lifecycle.py` (pure) decides; this module loads a feature's inputs, answers its views and makes
its moves:

* **create** — any contributor who can see the project adds an idea, as anyone may raise a
  blocker (an agent token too, acting for its person). Its key is `<PROJECT>-F<n>` from
  `Project.next_feature_number`, bumped with an UPDATE like a native task's key.
* **update** — the idea's fields, the owner, the outcome and the epic: the feature's owner or a
  planner of its project, and sessions acting for them. Never the stage or the state.
* **advance, reopen, state** — §4.4: forward past the exit checks (a blocking check waived only
  by a person), back with a reason, pause and resume, close from learn, abandon (people only).
* **follow** — canopy moves a feature through plan, build and review as its stories move
  (`follow_stories`, after `workflow.record_transition` or `work_service.add_artifact` noted a
  story in the session), as the system, never past a check that blocks.
* **record_stage** — the ONLY writer of `ProductFeature.stage`, `.state`, `.stage_entered_at`
  and `.closed_at`, and the one place a `FeatureStageEvent` is made
  (`tests/test_lifecycle_single_writer.py`).

A feature's tasks are its specs' tasks, its stories' tasks, its epic's descendants and the
tasks its finalised plans made (C3). Where its specs have stories, the checks count stories
(`lifecycle.FeatureInputs.live_stories`). With the gate `planning.lifecycle` off the routes
answer 403 and canopy follows nothing; the `feature_id` columns on specs, plans and decisions
stay, unused.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, and_, func, or_, update
from sqlalchemy import select as sa_select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.core.config import settings
from app.models.activity import ActivityEvent
from app.models.architecture import ADRComponentLink, ArchitectureDecision, TaskComponentLink
from app.models.base import (
    ActivityKind,
    ActorKind,
    ArtifactKind,
    DevProfileScope,
    DocLinkEntity,
    FeatureMove,
    FeatureSize,
    FeatureState,
    GateKind,
    GateStatus,
    LifecycleStage,
    MoveSource,
    OutcomeScope,
    TaskType,
    UserRole,
    utcnow,
)
from app.models.doc import DocLink, DocReference
from app.models.draft import DraftPlan, DraftTask
from app.models.gate import Gate
from app.models.integration import PullRequest
from app.models.learning import DevProfile
from app.models.lifecycle import (
    FEATURE_TITLE_LIMIT,
    PROJECT_KEY_LIMIT,
    FeatureStageEvent,
    ProductFeature,
)
from app.models.notify import OutboxMessage
from app.models.outcome import Outcome
from app.models.project import Project, Task, TaskStatusHistory
from app.models.retro import Retrospective
from app.models.spec import Spec, SpecCriterion, SpecStory
from app.models.team import Engineer
from app.models.user import User
from app.models.work import TaskArtifact
from app.services import (
    access,
    activity,
    dev_profile_service,
    doc_kinds,
    learning_suite,
    lifecycle,
    review_criteria,
    stage_policy,
    work_queue,
)
from app.services.alerts import AlertFeature, feature_alerts
from app.services.features import feature_enabled
from app.services.work_service import Caller

GATE = "planning.lifecycle"
IDEA_LIMIT = 8000  # each of the idea's long fields
REASON_LIMIT = 2000
SOURCE_LABEL_LIMIT = 200
SOURCE_KIND_LIMIT = 32
URL_LIMIT = 2048
_URL = re.compile(r"^https?://[^\s]+$")
FINAL_STATES = frozenset({FeatureState.closed.value, FeatureState.abandoned.value})
# Who writes their own work: planners and engineers, not viewers (`api.deps.is_contributor`;
# a legacy `member` reads as an architect).
CONTRIBUTOR_ROLES = frozenset({UserRole.admin, UserRole.architect, UserRole.engineering_manager,
                               UserRole.member, UserRole.engineer})
# The fields a person or a session edits (and a `feature` proposal item stages).
EDITABLE = ("title", "idea", "for_whom", "why_now", "size", "owner_engineer_id", "outcome_id",
            "no_outcome", "epic_task_id", "source_kind", "source_label", "source_url")
_FOLLOW_REASONS = {
    LifecycleStage.build.value: "Its first story started.",
    LifecycleStage.review.value: "Every story is built.",
    LifecycleStage.verify.value: "Every story is reviewed.",
}
_DESCENDANT_DEPTH = 12  # an epic's tree is a few levels deep; a cycle never loops forever
# The stages whose exit checks can wait on a person (an approval or a one-way decision).
WAITING_STAGES = tuple(sorted({
    check.stage for check in lifecycle.CHECKS
    if check.cls in (lifecycle.CheckClass.approval, lifecycle.CheckClass.door)
}))


class LifecycleError(Exception):
    """A refusal, with the code and status the API answers with."""

    def __init__(self, code: str, message: str, status_code: int = 400, **extra: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.extra = extra

    def detail(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, **self.extra}


@dataclass(frozen=True)
class Actor:
    """Who made a move: a person, an agent token acting for one, or canopy itself."""

    kind: str
    user_id: int | None = None
    token_id: int | None = None

    @classmethod
    def of(cls, caller: Caller) -> Actor:
        return cls(caller.actor_kind, caller.user_id, caller.token_id)


SYSTEM = Actor(ActorKind.system.value)


# --------------------------------------------------------------------------- #
# The one writer of a feature's stage and state
# --------------------------------------------------------------------------- #


def record_stage(
    session: AsyncSession,
    feature: ProductFeature,
    *,
    move: FeatureMove,
    actor: Actor,
    to_stage: str | None = None,
    to_state: str | None = None,
    reason: str | None = None,
    checks: list[dict[str, Any]] | None = None,
    waived: list[dict[str, Any]] | None = None,
    source: MoveSource = MoveSource.api,
    at: datetime | None = None,
) -> FeatureStageEvent:
    """Set a feature's stage and/or state and append the event that says who, when and why,
    with the checks as they stood and what was waived. The ONLY writer of `stage`, `state`,
    `stage_entered_at` and `closed_at` (`retime`, for the demo seed alone, only re-dates what
    this just recorded). The feature must have an id (flush first); the caller commits."""
    assert feature.id is not None
    now = at or utcnow()
    created = move == FeatureMove.created
    from_stage = None if created else feature.stage
    from_state = None if created else feature.state
    stage = to_stage or feature.stage or LifecycleStage.idea.value
    state = to_state or feature.state or FeatureState.active.value
    if stage not in lifecycle.STAGES:
        raise ValueError(f"{stage!r} is not a stage")
    if state not in {s.value for s in FeatureState}:
        raise ValueError(f"{state!r} is not a state")
    if created or stage != from_stage:
        feature.stage_entered_at = now
    feature.stage = stage
    feature.state = state
    if state in FINAL_STATES:
        if from_state not in FINAL_STATES or feature.closed_at is None:
            feature.closed_at = now
    else:
        feature.closed_at = None
    feature.updated_at = now
    event = FeatureStageEvent(
        feature_id=feature.id, at=now, move=FeatureMove(move).value, from_stage=from_stage,
        to_stage=stage,
        from_state=from_state, to_state=state, actor_kind=actor.kind, user_id=actor.user_id,
        agent_token_id=actor.token_id, reason=_clip(reason, REASON_LIMIT),
        checks=list(checks or []), waived=list(waived or []), source=MoveSource(source).value,
    )
    session.add(event)
    return event


def retime(
    feature: ProductFeature, events: Sequence[FeatureStageEvent], times: Sequence[datetime]
) -> None:
    """Give events just recorded the times they happened (the demo seed makes its moves
    through this module, then dates them weeks back), and the feature's `stage_entered_at` and
    `closed_at` follow them as `record_stage` set them. Never changes a stage or a state."""
    for event, at in zip(events, times, strict=True):
        event.at = at
        if event.move == FeatureMove.created.value or event.to_stage != event.from_stage:
            feature.stage_entered_at = at
        if event.to_state in FINAL_STATES and event.from_state not in FINAL_STATES:
            feature.closed_at = at
        feature.updated_at = at


# --------------------------------------------------------------------------- #
# Finding features, and who may do what
# --------------------------------------------------------------------------- #


def _clip(value: str | None, limit: int) -> str | None:
    text = (value or "").strip()
    return text[:limit] if text else None


async def gate_on(session: AsyncSession) -> bool:
    return await feature_enabled(session, GATE)


async def find(session: AsyncSession, ref: str | int) -> ProductFeature | None:
    """A feature by its id or its key: the key as written first, then another case only where
    one feature alone answers to it (two projects' keys may differ in case alone: `PAY`, `pay`)."""
    text = str(ref).strip()
    if text.isdigit():
        return await session.get(ProductFeature, int(text))
    for feature in (await session.execute(
        select(ProductFeature).where(col(ProductFeature.key) == text).limit(2)
    )).scalars().all():
        if feature.key == text:  # a case-blind collation (MySQL's) answers any case
            return feature
    rows = (await session.execute(
        select(ProductFeature).where(func.upper(col(ProductFeature.key)) == text.upper())
        .limit(2)
    )).scalars().all()
    return rows[0] if len(rows) == 1 else None


async def require(session: AsyncSession, ref: str | int) -> ProductFeature:
    feature = await find(session, ref)
    if feature is None:
        raise LifecycleError("not_found", f"No feature {ref}", 404)
    return feature


async def project_of(session: AsyncSession, feature: ProductFeature) -> Project:
    project = await session.get(Project, feature.project_id)
    if project is None:
        raise LifecycleError("not_found", "Project not found", 404)
    return project


def _contributor(user: User) -> bool:
    return UserRole(user.role) in CONTRIBUTOR_ROLES


def within_token(caller: Caller, project: Project) -> None:
    """A token scoped to some projects acts in those alone (403 `not_permitted`)."""
    token = caller.token
    if token is not None and token.project_ids and project.id not in set(token.project_ids):
        raise LifecycleError(
            "not_permitted",
            f"This agent token works only in its own projects, not {project.key}", 403,
        )


def is_owner(caller: Caller, feature: ProductFeature) -> bool:
    return (
        caller.engineer_id is not None
        and feature.owner_engineer_id == caller.engineer_id
        and _contributor(caller.user)
    )


async def is_planner(session: AsyncSession, caller: Caller, project: Project) -> bool:
    return await access.project_can_edit(session, caller.user, project)


async def may_edit(
    session: AsyncSession, caller: Caller, feature: ProductFeature, project: Project
) -> bool:
    """The feature's owner or a planner of its project (sessions acting for them too)."""
    return is_owner(caller, feature) or await is_planner(session, caller, project)


async def ensure_may_edit(
    session: AsyncSession, caller: Caller, feature: ProductFeature, project: Project
) -> None:
    within_token(caller, project)
    if not await may_edit(session, caller, feature, project):
        raise LifecycleError(
            "not_permitted",
            f"Only {feature.key}'s owner or a planner of {project.key} changes it", 403,
        )


def _human_only(what: str, **extra: Any) -> LifecycleError:
    return LifecycleError(
        "human_only",
        f"{what} is a person's decision: ask them to do it in canopy's UI.", 403, **extra,
    )


async def abilities(
    session: AsyncSession, caller: Caller, feature: ProductFeature, project: Project
) -> dict[str, bool]:
    """What the caller may do to this feature, for the cockpit's buttons."""
    token_ok = not (
        caller.token is not None and caller.token.project_ids
        and project.id not in set(caller.token.project_ids)
    )
    planner = token_ok and await is_planner(session, caller, project)
    edit = token_ok and (planner or is_owner(caller, feature))
    final = feature.state in FINAL_STATES
    active = feature.state == FeatureState.active.value
    person = not caller.is_agent
    return {
        "edit": edit,
        "advance": edit and active and feature.stage != LifecycleStage.learn.value,
        "reopen": edit and not final and feature.stage != LifecycleStage.idea.value,
        "pause": edit and active,
        "resume": edit and feature.state == FeatureState.paused.value,
        "close": edit and active and feature.stage == LifecycleStage.learn.value,
        "abandon": edit and person and not final,
        "waive": edit and person,
        "delete": planner and person and (
            feature.stage == LifecycleStage.idea.value
            or feature.state == FeatureState.abandoned.value
        ),
        "plan": planner,
    }


# --------------------------------------------------------------------------- #
# Creating and editing
# --------------------------------------------------------------------------- #


async def _validated(
    session: AsyncSession,
    project: Project,
    changes: dict[str, Any],
    feature: ProductFeature | None = None,
) -> dict[str, Any]:
    """The fields `changes` names, checked and cleaned; raises a 422 (or 409) LifecycleError."""
    out: dict[str, Any] = {}
    unknown = set(changes) - set(EDITABLE)
    if unknown:
        raise LifecycleError("invalid_field", f"Not a feature field: {', '.join(sorted(unknown))}",
                             422)
    if "title" in changes:
        title = " ".join(str(changes["title"] or "").split())
        if not title:
            raise LifecycleError("invalid_field", "A feature needs a title", 422, field="title")
        out["title"] = title[:FEATURE_TITLE_LIMIT]
    for name in ("idea", "for_whom", "why_now"):
        if name in changes:
            out[name] = _clip(None if changes[name] is None else str(changes[name]), IDEA_LIMIT)
    if "size" in changes:
        size = changes["size"]
        if size is not None and str(size) not in {s.value for s in FeatureSize}:
            raise LifecycleError("invalid_field", f"{size!r} is not a size (xs, s, m, l, xl)",
                                 422, field="size")
        out["size"] = None if size is None else str(size)
    if "owner_engineer_id" in changes:
        owner = changes["owner_engineer_id"]
        if owner is not None and await session.get(Engineer, int(owner)) is None:
            raise LifecycleError("invalid_field", f"No engineer {owner}", 422,
                                 field="owner_engineer_id")
        out["owner_engineer_id"] = None if owner is None else int(owner)
    if "outcome_id" in changes:
        outcome_id = changes["outcome_id"]
        if outcome_id is not None:
            outcome = await session.get(Outcome, int(outcome_id))
            if outcome is None or not _outcome_serves(outcome, project):
                raise LifecycleError(
                    "invalid_field",
                    f"Outcome {outcome_id} is not a bet of {project.key} or its initiative",
                    422, field="outcome_id",
                )
        out["outcome_id"] = None if outcome_id is None else int(outcome_id)
        if outcome_id is not None:
            out["no_outcome"] = False
    if "no_outcome" in changes and "no_outcome" not in out:
        out["no_outcome"] = bool(changes["no_outcome"])
        if out["no_outcome"]:
            out["outcome_id"] = None
    if "epic_task_id" in changes:
        epic_id = changes["epic_task_id"]
        if epic_id is not None:
            epic = await session.get(Task, int(epic_id))
            if epic is None or epic.project_id != project.id or epic.type != TaskType.summary:
                raise LifecycleError(
                    "invalid_field",
                    f"Task {epic_id} is not an epic (a summary task) of {project.key}", 422,
                    field="epic_task_id",
                )
            taken = (
                await session.execute(
                    select(ProductFeature.key).where(
                        ProductFeature.epic_task_id == int(epic_id),
                        col(ProductFeature.id) != (feature.id if feature is not None else -1),
                    )
                )
            ).scalars().first()
            if taken is not None:
                raise LifecycleError("epic_taken", f"That epic is already {taken}'s", 409,
                                     feature=taken)
        out["epic_task_id"] = None if epic_id is None else int(epic_id)
    if "source_kind" in changes:
        out["source_kind"] = _clip(changes["source_kind"], SOURCE_KIND_LIMIT)
    if "source_label" in changes:
        out["source_label"] = _clip(changes["source_label"], SOURCE_LABEL_LIMIT)
    if "source_url" in changes:
        url = _clip(changes["source_url"], URL_LIMIT + 1)
        if url is not None and (len(url) > URL_LIMIT or not _URL.match(url)):
            raise LifecycleError("invalid_field", "source_url must be an http(s) link", 422,
                                 field="source_url")
        out["source_url"] = url
    return out


async def check_link(session: AsyncSession, project_id: int, feature_id: int | None) -> None:
    """A spec, a draft plan or a decision names a feature of its own project, while the gate
    is on (403 `feature_disabled` when off; 422 `invalid_field` across projects). Clearing the
    link is always allowed."""
    if feature_id is None:
        return
    if not await gate_on(session):
        raise LifecycleError("feature_disabled", "Features (planning.lifecycle) are turned off",
                             403, feature=GATE)
    feature = await session.get(ProductFeature, feature_id)
    if feature is None or feature.project_id != project_id:
        raise LifecycleError("invalid_field", f"Feature {feature_id} is not in this project",
                             422, field="feature_id")


async def check_fields(
    session: AsyncSession,
    project: Project,
    changes: dict[str, Any],
    feature: ProductFeature | None = None,
) -> dict[str, Any]:
    """The fields checked as a write would check them (a proposal's stage and apply time)."""
    return await _validated(session, project, changes, feature)


def _outcome_serves(outcome: Outcome, project: Project) -> bool:
    level = str(outcome.scope_level)
    if level == OutcomeScope.project.value:
        return outcome.scope_id == project.id
    return project.initiative_id is not None and outcome.scope_id == project.initiative_id


async def _next_number(session: AsyncSession, project: Project) -> tuple[int, str]:
    """The project's next feature number and key (`<the whole project key>-F<n>`), bumped with
    an UPDATE that row-locks the project until commit; a key already in use (anywhere) is
    skipped."""
    assert project.id is not None
    prefix = project.key.strip()
    if len(prefix) > PROJECT_KEY_LIMIT:
        raise LifecycleError(
            "project_key_too_long",
            f"A feature key carries the whole project key, and this one is longer than "
            f"{PROJECT_KEY_LIMIT} characters.", 422)
    for _ in range(10_000):
        await session.execute(
            update(Project)
            .where(col(Project.id) == project.id)
            .values(next_feature_number=col(Project.next_feature_number) + 1)
            .execution_options(synchronize_session=False)
        )
        bumped = (
            await session.execute(
                select(Project.next_feature_number).where(col(Project.id) == project.id)
            )
        ).scalar_one()
        number = int(bumped) - 1
        key = f"{prefix}-F{number}"
        taken = (
            await session.execute(
                select(ProductFeature.id).where(
                    or_(
                        col(ProductFeature.key) == key,
                        and_(col(ProductFeature.project_id) == project.id,
                             col(ProductFeature.number) == number),
                    )
                )
            )
        ).scalars().first()
        if taken is None:
            return number, key
    raise LifecycleError("no_key", "No free feature key", 409)


async def create(
    session: AsyncSession,
    project: Project,
    fields: dict[str, Any],
    *,
    actor: Actor,
    created_by_user_id: int | None,
    source: MoveSource = MoveSource.api,
) -> ProductFeature:
    """Make a feature in its idea stage (no permission checks: `create_feature` and a
    proposal's apply check first). The caller commits."""
    assert project.id is not None
    if "title" not in fields:
        raise LifecycleError("invalid_field", "A feature needs a title", 422, field="title")
    cleaned = await _validated(session, project, fields)
    number, key = await _next_number(session, project)
    feature = ProductFeature(project_id=project.id, number=number, key=key,
                             created_by_user_id=created_by_user_id, **cleaned)
    session.add(feature)
    await session.flush()
    record_stage(session, feature, move=FeatureMove.created, actor=actor,
                 to_stage=LifecycleStage.idea.value, to_state=FeatureState.active.value,
                 source=source)
    await session.flush()
    return feature


async def create_feature(
    session: AsyncSession,
    project: Project,
    caller: Caller,
    fields: dict[str, Any],
    *,
    source: MoveSource = MoveSource.api,
) -> ProductFeature:
    """Add an idea: any contributor who can see the project (§4.5), a session too. The owner
    defaults to the caller's engineer record."""
    within_token(caller, project)
    if not _contributor(caller.user):
        raise LifecycleError("not_permitted", "Viewers cannot add ideas", 403)
    values = dict(fields)
    if "owner_engineer_id" not in values and caller.engineer_id is not None:
        values["owner_engineer_id"] = caller.engineer_id
    return await create(session, project, values, actor=Actor.of(caller),
                        created_by_user_id=caller.user_id, source=source)


async def update_feature(
    session: AsyncSession, feature: ProductFeature, caller: Caller, changes: dict[str, Any]
) -> ProductFeature:
    """Edit the idea's fields, the owner, the outcome or the epic: its owner or a planner."""
    project = await project_of(session, feature)
    await ensure_may_edit(session, caller, feature, project)
    await apply_changes(session, feature, project, changes)
    return feature


async def apply_changes(
    session: AsyncSession, feature: ProductFeature, project: Project, changes: dict[str, Any]
) -> None:
    """Write checked fields (never the stage or the state). The caller commits."""
    for name, value in (await _validated(session, project, changes, feature)).items():
        setattr(feature, name, value)
    feature.updated_at = utcnow()
    await session.flush()


# --------------------------------------------------------------------------- #
# A feature's tasks
# --------------------------------------------------------------------------- #


async def _descendants(session: AsyncSession, epic_ids: Iterable[int]) -> dict[int, list[Task]]:
    """Every task under each epic, level by level."""
    out: dict[int, list[Task]] = {}
    for epic_id in set(epic_ids):
        out[epic_id] = []
    root_of: dict[int, int] = {e: e for e in out}
    frontier = set(out)
    seen = set(out)
    for _ in range(_DESCENDANT_DEPTH):
        if not frontier:
            break
        children = (
            await session.execute(select(Task).where(col(Task.parent_id).in_(sorted(frontier))))
        ).scalars().all()
        frontier = set()
        for child in children:
            if child.id is None or child.id in seen or child.parent_id is None:
                continue
            seen.add(child.id)
            root = root_of[child.parent_id]
            root_of[child.id] = root
            out[root].append(child)
            frontier.add(child.id)
    return out


async def feature_tasks(session: AsyncSession, feature: ProductFeature) -> list[Task]:
    """Its specs' tasks and its epic's descendants, summaries left out."""
    loaded = await load_many(session, [feature], with_profiles=False)
    return loaded[0].tasks


async def _linked_features(
    session: AsyncSession, task_ids: Sequence[int], feature_ids: Sequence[int] | None = None
) -> dict[int, set[int]]:
    """Task id → the features it belongs to through a story it delivers or a plan that made
    it (C3), within `feature_ids` when given."""
    out: dict[int, set[int]] = {}
    if not task_ids:
        return out
    story = (
        select(SpecStory.task_id, Spec.feature_id)
        .join(Spec, col(Spec.id) == col(SpecStory.spec_id))
        .where(col(SpecStory.task_id).in_(list(task_ids)), col(Spec.feature_id).is_not(None))
    )
    plan = (
        select(DraftTask.task_id, DraftPlan.feature_id)
        .join(DraftPlan, col(DraftPlan.id) == col(DraftTask.plan_id))
        .where(col(DraftTask.task_id).in_(list(task_ids)), col(DraftPlan.feature_id).is_not(None))
    )
    if feature_ids is not None:
        story = story.where(col(Spec.feature_id).in_(list(feature_ids)))
        plan = plan.where(col(DraftPlan.feature_id).in_(list(feature_ids)))
    for query in (story, plan):
        for task_id, feature_id in (await session.execute(query)).all():
            if task_id is not None and feature_id is not None:
                out.setdefault(int(task_id), set()).add(int(feature_id))
    return out


async def features_for_task(session: AsyncSession, task: Task) -> list[ProductFeature]:
    """The features a task belongs to: through the spec it implements, a story it delivers, a
    plan that made it, or an epic above it."""
    found: dict[int, ProductFeature] = {}
    if task.spec_id is not None:
        for feature in (
            await session.execute(
                select(ProductFeature).join(Spec, col(Spec.feature_id) == col(ProductFeature.id))
                .where(Spec.id == task.spec_id)
            )
        ).scalars().all():
            if feature.id is not None:
                found[feature.id] = feature
    if task.id is not None:
        linked = (await _linked_features(session, [task.id])).get(task.id, set())
        for fid in sorted(linked - set(found)):
            hit = await session.get(ProductFeature, fid)
            if hit is not None:
                found[fid] = hit
    ancestors: list[int] = []
    current = task.parent_id
    for _ in range(_DESCENDANT_DEPTH):
        if current is None or current in ancestors:
            break
        ancestors.append(current)
        parent = await session.get(Task, current)
        current = parent.parent_id if parent is not None else None
    if ancestors:
        for feature in (
            await session.execute(
                select(ProductFeature).where(col(ProductFeature.epic_task_id).in_(ancestors))
            )
        ).scalars().all():
            if feature.id is not None:
                found[feature.id] = feature
    return sorted(found.values(), key=lambda f: f.id or 0)


async def decision_ids_for(session: AsyncSession, task: Task) -> list[int]:
    """The decisions of the features a task belongs to, by number: what its brief shows as "a
    decision of its feature" (`work_service.decisions_for`). None of an abandoned feature's, and
    none with the gate off: a hidden feature's decisions reach a task by their own links."""
    if not await gate_on(session):
        return []
    fids = [f.id for f in await features_for_task(session, task)
            if f.state != FeatureState.abandoned.value]
    if not fids:
        return []
    return [int(i) for i in (await session.execute(
        select(ArchitectureDecision.id).where(col(ArchitectureDecision.feature_id).in_(fids))
        .order_by(col(ArchitectureDecision.number), col(ArchitectureDecision.id))
    )).scalars().all() if i is not None]


async def feature_for_profile(session: AsyncSession, task: Task) -> ProductFeature | None:
    """The feature whose profile sits between a task's and its project's: the first live one
    the task belongs to (`dev_profile_service.layers_for`). None with the gate off: a hidden
    feature's profile binds nothing."""
    if not await gate_on(session):
        return None
    features = await features_for_task(session, task)
    live = [f for f in features if f.state != FeatureState.abandoned.value]
    chosen = live or features
    return chosen[0] if chosen else None


# --------------------------------------------------------------------------- #
# Loading the inputs of the exit checks
# --------------------------------------------------------------------------- #


@dataclass
class Loaded:
    """A feature with what its checks and its views read."""

    feature: ProductFeature
    project: Project
    inputs: lifecycle.FeatureInputs
    tasks: list[Task] = field(default_factory=list)
    docs: list[DocReference] = field(default_factory=list)
    specs: list[Spec] = field(default_factory=list)
    criteria: dict[int, list[SpecCriterion]] = field(default_factory=dict)
    stories: dict[int, list[SpecStory]] = field(default_factory=dict)  # by spec id
    decisions: list[ArchitectureDecision] = field(default_factory=list)
    plans: list[DraftPlan] = field(default_factory=list)
    outcome: Outcome | None = None
    epic: Task | None = None
    owner: Engineer | None = None
    profile: dict[str, Any] | None = None  # the feature's resolved profile, connected
    prs: dict[int, list[PullRequest]] = field(default_factory=dict)
    # Its tasks' hand-offs, reviews and QA reports, every revision, by task id — read once here
    # for the checks; the measures and the trace reuse them rather than read them again.
    artifacts: dict[int, list[TaskArtifact]] = field(default_factory=dict)


def _group(rows: Iterable[Any], key: str) -> dict[int, list[Any]]:
    out: dict[int, list[Any]] = {}
    for row in rows:
        out.setdefault(int(getattr(row, key)), []).append(row)
    return out


async def load_many(
    session: AsyncSession, features: Sequence[ProductFeature], *, with_profiles: bool = True
) -> list[Loaded]:
    """Every feature's inputs in a fixed number of queries, whatever their number."""
    features = [f for f in features if f.id is not None]
    if not features:
        return []
    fids = [int(f.id or 0) for f in features]
    pids = sorted({f.project_id for f in features})
    projects = {
        p.id: p for p in (
            await session.execute(select(Project).where(col(Project.id).in_(pids)))
        ).scalars().all()
    }
    owners = await _by_id(session, Engineer, {f.owner_engineer_id for f in features})
    outcomes = await _by_id(session, Outcome, {f.outcome_id for f in features})
    epics = await _by_id(session, Task, {f.epic_task_id for f in features})

    specs = list((await session.execute(
        select(Spec).where(col(Spec.feature_id).in_(fids)).order_by(col(Spec.id))
    )).scalars().all())
    spec_ids = [int(s.id or 0) for s in specs]
    criteria = _group((await session.execute(
        select(SpecCriterion).where(col(SpecCriterion.spec_id).in_(spec_ids))
        .order_by(col(SpecCriterion.sort_order), col(SpecCriterion.id))
    )).scalars().all(), "spec_id") if spec_ids else {}
    decisions = list((await session.execute(
        select(ArchitectureDecision).where(col(ArchitectureDecision.feature_id).in_(fids))
        .order_by(col(ArchitectureDecision.number))
    )).scalars().all())
    adr_ids = [int(d.id or 0) for d in decisions]
    adr_components = _group((await session.execute(
        select(ADRComponentLink).where(col(ADRComponentLink.adr_id).in_(adr_ids))
    )).scalars().all(), "adr_id") if adr_ids else {}
    plans = list((await session.execute(
        select(DraftPlan).where(col(DraftPlan.feature_id).in_(fids)).order_by(col(DraftPlan.id))
    )).scalars().all())
    stories_of = _group((await session.execute(
        select(SpecStory).where(col(SpecStory.spec_id).in_(spec_ids))
        .order_by(col(SpecStory.sort_order), col(SpecStory.id))
    )).scalars().all(), "spec_id") if spec_ids else {}
    plan_ids = [int(p.id or 0) for p in plans]
    plan_task_ids: dict[int, list[int]] = {}
    plan_drafts: dict[int, int] = {}
    if plan_ids:
        for plan_id, task_id in (await session.execute(
            select(DraftTask.plan_id, DraftTask.task_id)
            .where(col(DraftTask.plan_id).in_(plan_ids))
        )).all():
            plan_drafts[int(plan_id)] = plan_drafts.get(int(plan_id), 0) + 1
            if task_id is not None:
                plan_task_ids.setdefault(int(plan_id), []).append(int(task_id))

    # The tasks: each epic's descendants, the tasks of each spec and of its stories, and the
    # tasks each plan made.
    under = await _descendants(session, list(epics))
    spec_tasks = _group((await session.execute(
        select(Task).where(col(Task.spec_id).in_(spec_ids))
    )).scalars().all(), "spec_id") if spec_ids else {}
    linked_tasks = await _by_id(session, Task, {
        *(st.task_id for sts in stories_of.values() for st in sts),
        *(t for ts in plan_task_ids.values() for t in ts),
    })
    specs_of = _group(specs, "feature_id")
    plans_of = _group(plans, "feature_id")
    tasks_of: dict[int, list[Task]] = {}
    for feature in features:
        fid = int(feature.id or 0)
        pool: dict[int, Task] = {}
        if feature.epic_task_id is not None:
            for task in under.get(feature.epic_task_id, []):
                pool[int(task.id or 0)] = task
        for spec in specs_of.get(fid, []):
            for task in spec_tasks.get(int(spec.id or 0), []):
                pool[int(task.id or 0)] = task
            for story in stories_of.get(int(spec.id or 0), []):
                task_ = linked_tasks.get(story.task_id or -1)
                if task_ is not None:
                    pool[int(task_.id or 0)] = task_
        for plan in plans_of.get(fid, []):
            for task_id in plan_task_ids.get(int(plan.id or 0), []):
                task_ = linked_tasks.get(task_id)
                if task_ is not None and task_.project_id == feature.project_id:
                    pool[task_id] = task_
        tasks_of[fid] = sorted((t for t in pool.values() if t.type != TaskType.summary),
                               key=lambda t: t.id or 0)
    task_ids = sorted({int(t.id or 0) for ts in tasks_of.values() for t in ts})
    prs = _group((await session.execute(
        select(PullRequest).where(col(PullRequest.task_id).in_(task_ids))
    )).scalars().all(), "task_id") if task_ids else {}
    artifacts = _group((await session.execute(
        select(TaskArtifact).where(
            col(TaskArtifact.task_id).in_(task_ids),
            col(TaskArtifact.kind).in_([ArtifactKind.handoff.value, ArtifactKind.review.value,
                                        ArtifactKind.qa_report.value]),
        )
    )).scalars().all(), "task_id") if task_ids else {}
    signoffs = _group((await session.execute(
        select(Gate).where(col(Gate.task_id).in_(task_ids), Gate.kind == GateKind.signoff.value)
    )).scalars().all(), "task_id") if task_ids else {}
    task_components = _group((await session.execute(
        select(TaskComponentLink).where(col(TaskComponentLink.task_id).in_(task_ids))
    )).scalars().all(), "task_id") if task_ids else {}
    status_changed = {
        int(row[0]): row[1] for row in (await session.execute(
            select(TaskStatusHistory.task_id, func.max(TaskStatusHistory.changed_at))
            .where(col(TaskStatusHistory.task_id).in_(task_ids))
            .group_by(col(TaskStatusHistory.task_id))
        )).all()
    } if task_ids else {}

    # Documents linked to the feature, its specs or its decisions (shared ones only).
    link_clauses = [and_(col(DocLink.entity_type) == DocLinkEntity.feature.value,
                         col(DocLink.entity_id).in_(fids))]
    if spec_ids:
        link_clauses.append(and_(col(DocLink.entity_type) == DocLinkEntity.spec.value,
                                 col(DocLink.entity_id).in_(spec_ids)))
    if adr_ids:
        link_clauses.append(and_(col(DocLink.entity_type) == DocLinkEntity.decision.value,
                                 col(DocLink.entity_id).in_(adr_ids)))
    links = (await session.execute(select(DocLink).where(or_(*link_clauses)))).scalars().all()
    doc_rows = await _by_id(session, DocReference, {link.doc_id for link in links})
    shared = {i: d for i, d in doc_rows.items() if d.private_to_user_id is None}
    spec_feature = {int(s.id or 0): s.feature_id for s in specs}
    adr_feature = {int(d.id or 0): d.feature_id for d in decisions}
    docs_of: dict[int, dict[int, DocReference]] = {}
    for link in links:
        doc = shared.get(link.doc_id)
        if doc is None:
            continue
        if link.entity_type == DocLinkEntity.feature.value:
            owner_id: int | None = link.entity_id
        elif link.entity_type == DocLinkEntity.spec.value:
            owner_id = spec_feature.get(link.entity_id)
        else:
            owner_id = adr_feature.get(link.entity_id)
        if owner_id is not None:
            docs_of.setdefault(owner_id, {})[link.doc_id] = doc
    catalog = await doc_kinds.load_catalog(session) if shared else {}

    # The project's deploys and retrospectives since the oldest feature was made.
    since = min(f.created_at for f in features)
    deploys = _group((await session.execute(
        select(ActivityEvent).where(col(ActivityEvent.project_id).in_(pids),
                                    ActivityEvent.kind == ActivityKind.deploy.value,
                                    activity.event_time_column() >= since)
    )).scalars().all(), "project_id")
    retros = _group((await session.execute(
        select(Retrospective).where(col(Retrospective.project_id).in_(pids),
                                    col(Retrospective.created_at) >= since)
        .order_by(col(Retrospective.created_at))
    )).scalars().all(), "project_id")
    released = {
        int(row[0]): row[1] for row in (await session.execute(
            select(FeatureStageEvent.feature_id, func.max(FeatureStageEvent.at))
            .where(col(FeatureStageEvent.feature_id).in_(fids),
                   FeatureStageEvent.to_stage == LifecycleStage.release.value)
            .group_by(col(FeatureStageEvent.feature_id))
        )).all()
    }
    reopened = {
        int(row[0]): row[1] for row in (await session.execute(
            select(FeatureStageEvent.feature_id, func.max(FeatureStageEvent.at))
            .where(col(FeatureStageEvent.feature_id).in_(fids),
                   FeatureStageEvent.move == FeatureMove.reopened.value)
            .group_by(col(FeatureStageEvent.feature_id))
        )).all()
    }
    # The moves into and out of a pause (a reopen while paused stays paused).
    paused = FeatureState.paused.value
    pause_moves: dict[int, list[tuple[datetime, str | None, str | None]]] = {}
    for row in (await session.execute(
        select(FeatureStageEvent.feature_id, FeatureStageEvent.at,
               FeatureStageEvent.from_state, FeatureStageEvent.to_state)
        .where(col(FeatureStageEvent.feature_id).in_(fids),
               or_(col(FeatureStageEvent.to_state) == paused,
                   col(FeatureStageEvent.from_state) == paused))
        .order_by(col(FeatureStageEvent.at), col(FeatureStageEvent.id))
    )).all():
        pause_moves.setdefault(int(row[0]), []).append((row[1], row[2], row[3]))

    connected = await learning_suite.is_connected(session) if with_profiles else False
    profiles: dict[tuple[str, int], dict[str, Any]] = {}
    vocab: dict[str, Any] | None = None
    if connected:
        profiles = await _profiles(session, fids, pids, task_ids)
        vocab = await learning_suite.vocabulary(session)

    out: list[Loaded] = []
    for feature in features:
        fid = int(feature.id or 0)
        project = projects.get(feature.project_id)
        if project is None:
            continue
        owner = owners.get(feature.owner_engineer_id or -1)
        outcome = outcomes.get(feature.outcome_id or -1)
        epic = epics.get(feature.epic_task_id or -1)
        feature_specs = specs_of.get(fid, [])
        feature_decisions = [d for d in decisions if d.feature_id == fid]
        feature_tasks_ = tasks_of.get(fid, [])
        feature_docs = sorted(docs_of.get(fid, {}).values(), key=lambda d: d.id or 0)
        stories = [
            _story(task, prs.get(int(task.id or 0), []), artifacts.get(int(task.id or 0), []),
                   signoffs.get(int(task.id or 0), []), task_components.get(int(task.id or 0), []),
                   status_changed.get(int(task.id or 0)))
            for task in feature_tasks_
        ]
        inputs = lifecycle.FeatureInputs(
            key=feature.key, title=feature.title, stage=feature.stage, state=feature.state,
            stage_entered_at=feature.stage_entered_at,
            owner_engineer_id=feature.owner_engineer_id,
            owner_name=owner.name if owner is not None else None,
            idea=feature.idea, for_whom=feature.for_whom,
            outcome=lifecycle.OutcomeInput(int(outcome.id or 0), outcome.statement,
                                           outcome.target_date, outcome.check_at)
            if outcome is not None else None,
            no_outcome=feature.no_outcome,
            epic_key=(epic.key or epic.name) if epic is not None else None,
            docs=[_doc_input(doc, catalog) for doc in feature_docs],
            specs=[
                lifecycle.SpecInput(
                    int(spec.id or 0), spec.title, str(spec.status),
                    [lifecycle.CriterionInput(int(c.id or 0), c.text, str(c.status),
                                              c.verification, ref=c.ref, story_id=c.story_id,
                                              design_ref=c.design_ref)
                     for c in criteria.get(int(spec.id or 0), [])],
                    [lifecycle.SpecStoryInput(int(st.id or 0), st.ref, st.title, st.priority,
                                              st.task_id)
                     for st in stories_of.get(int(spec.id or 0), [])],
                )
                for spec in feature_specs
            ],
            decisions=[
                lifecycle.DecisionInput(
                    int(d.id or 0), d.number, d.title, str(d.status),
                    str(d.reversibility) if d.reversibility is not None else None,
                    [link.component_id for link in adr_components.get(int(d.id or 0), [])],
                    d.updated_at,
                )
                for d in feature_decisions
            ],
            plans=[lifecycle.PlanInput(int(p.id or 0), p.title, p.status,
                                       plan_drafts.get(int(p.id or 0), 0))
                   for p in plans if p.feature_id == fid],
            stories=stories,
            deploys=[activity.event_time(e) for e in deploys.get(feature.project_id, [])],
            retros=[lifecycle.RetroInput(int(r.id or 0), r.title, r.created_at)
                    for r in retros.get(feature.project_id, [])],
            release_entered_at=released.get(fid),
            reopened_at=reopened.get(fid),
            pauses=lifecycle.paused_spans(pause_moves.get(fid, []), feature.stage_entered_at),
            connected=connected,
        )
        profile: dict[str, Any] | None = None
        if connected:
            layers = _layers(profiles, feature, None)
            profile = dev_profile_service.resolve(layers, vocab)
            inputs.efforts = lifecycle.stage_efforts(profile["effective"])
            inputs.verify_on = profile["effective"].get("verify_on") or None
            inputs.profile_violations = [
                story.label for story, task in zip(stories, feature_tasks_, strict=True)
                if dev_profile_service.resolve(_layers(profiles, feature, task), vocab)[
                    "violations"]
            ]
        out.append(Loaded(
            feature=feature, project=project, inputs=inputs, tasks=feature_tasks_,
            docs=feature_docs, specs=feature_specs,
            criteria={int(s.id or 0): criteria.get(int(s.id or 0), []) for s in feature_specs},
            stories={int(s.id or 0): stories_of.get(int(s.id or 0), []) for s in feature_specs},
            decisions=feature_decisions, plans=[p for p in plans if p.feature_id == fid],
            outcome=outcome, epic=epic, owner=owner, profile=profile,
            prs={int(t.id or 0): prs.get(int(t.id or 0), []) for t in feature_tasks_},
            artifacts={int(t.id or 0): artifacts.get(int(t.id or 0), [])
                       for t in feature_tasks_},
        ))
    return out


async def load(session: AsyncSession, feature: ProductFeature) -> Loaded:
    loaded = await load_many(session, [feature])
    if not loaded:
        raise LifecycleError("not_found", "Project not found", 404)
    return loaded[0]


async def _by_id(session: AsyncSession, model: Any, ids: Iterable[int | None]) -> dict[int, Any]:
    wanted = sorted({i for i in ids if i is not None})
    if not wanted:
        return {}
    rows = (await session.execute(select(model).where(col(model.id).in_(wanted)))).scalars()
    return {int(row.id): row for row in rows.all()}


def _story(
    task: Task,
    prs: list[PullRequest],
    artifacts: list[TaskArtifact],
    signoffs: list[Gate],
    components: list[TaskComponentLink],
    status_at: datetime | None = None,
) -> lifecycle.StoryInput:
    from app.services.workflow import category_of_task, parse_remote_time

    # A merge counts only on a pull request the sync matched by key: one a hand-off only named
    # is the session's word for which pull request it is (docs/LEARNING_SUITE.md §6.4).
    merges = [pr.merged_at for pr in prs
              if pr.merged_at is not None and pr.link_basis != stage_policy.LINK_NAMED]
    reviews = sorted((a for a in artifacts if a.kind == ArtifactKind.review.value),
                     key=lambda a: (a.revision, a.id or 0))
    handoffs = [a.created_at for a in artifacts if a.kind == ArtifactKind.handoff.value]
    open_since = [g.created_at for g in signoffs if g.status == GateStatus.open.value]
    # A pull request's last activity canopy saw: first seen, updated on the host, merged.
    pr_seen = [
        at for pr in prs
        for at in (pr.created_at, pr.merged_at, parse_remote_time(pr.remote_updated))
        if at is not None
    ]
    return lifecycle.StoryInput(
        id=int(task.id or 0), key=task.key, name=task.name, category=category_of_task(task),
        status=task.status,
        has_pr=bool(prs), merged_at=max(merges) if merges else None,
        has_handoff=any(a.kind == ArtifactKind.handoff.value for a in artifacts),
        review_verdict=reviews[-1].verdict if reviews else None,
        has_qa_report=any(a.kind == ArtifactKind.qa_report.value for a in artifacts),
        signoff_approved=any(g.status == GateStatus.approved.value for g in signoffs),
        signoff_open_since=min(open_since) if open_since else None,
        component_ids=[c.component_id for c in components],
        status_at=status_at,
        pr_at=max(pr_seen) if pr_seen else None,
        handoff_at=max(handoffs) if handoffs else None,
        review_at=reviews[-1].created_at if reviews else None,
    )


def _doc_input(doc: DocReference, catalog: dict[str, doc_kinds.KindInfo]) -> lifecycle.DocInput:
    info = doc_kinds.resolve_kind(catalog, doc.kind)
    in_review = doc.review_status == "in_review"
    return lifecycle.DocInput(
        id=int(doc.id or 0), title=doc.title or info.label, kind=doc.kind, stage=info.stage,
        expected=info.expected, review_status=doc.review_status,
        asked_at=doc.review_requested_at if in_review else None,
    )


async def _profiles(
    session: AsyncSession, fids: list[int], pids: list[int], task_ids: list[int]
) -> dict[tuple[str, int], dict[str, Any]]:
    clauses = [
        and_(col(DevProfile.scope_level) == DevProfileScope.feature.value,
             col(DevProfile.scope_id).in_(fids)),
        and_(col(DevProfile.scope_level) == DevProfileScope.project.value,
             col(DevProfile.scope_id).in_(pids)),
    ]
    if task_ids:
        clauses.append(and_(col(DevProfile.scope_level) == DevProfileScope.task.value,
                            col(DevProfile.scope_id).in_(task_ids)))
    rows = (await session.execute(select(DevProfile).where(or_(*clauses)))).scalars().all()
    return {(row.scope_level, row.scope_id): row.as_profile() for row in rows}


def _layers(
    profiles: dict[tuple[str, int], dict[str, Any]], feature: ProductFeature, task: Task | None
) -> list[dict[str, Any]]:
    layers: list[dict[str, Any]] = []
    if task is not None:
        layers.append({"level": DevProfileScope.task.value, "key": task.key or f"T{task.id}",
                       "profile": profiles.get((DevProfileScope.task.value, int(task.id or 0)),
                                               {})})
    layers.append({"level": DevProfileScope.feature.value, "key": feature.key,
                   "profile": profiles.get((DevProfileScope.feature.value, int(feature.id or 0)),
                                           {})})
    layers.append({"level": DevProfileScope.project.value, "key": "",
                   "profile": profiles.get((DevProfileScope.project.value, feature.project_id),
                                           {})})
    return layers


# --------------------------------------------------------------------------- #
# Moving a feature (§4.4)
# --------------------------------------------------------------------------- #


@dataclass
class MoveResult:
    feature: ProductFeature
    event: FeatureStageEvent
    followed: list[FeatureStageEvent] = field(default_factory=list)  # canopy's moves after it
    recorded: list[lifecycle.CheckResult] = field(default_factory=list)  # failing, not blocking
    unused_waivers: list[str] = field(default_factory=list)


def _require_active(feature: ProductFeature) -> None:
    if feature.state in FINAL_STATES:
        raise LifecycleError("feature_closed", f"{feature.key} is {feature.state}", 409,
                             state=feature.state)
    if feature.state != FeatureState.active.value:
        raise LifecycleError("feature_not_active",
                             f"{feature.key} is {feature.state}: resume it first", 409,
                             state=feature.state)


def _failing(checks: Iterable[lifecycle.CheckResult]) -> list[dict[str, Any]]:
    return [{**c.snapshot(), "label": c.label, "todo": c.todo, "waivable": c.waivable,
             "people_only": c.people_only} for c in checks]


async def advance(
    session: AsyncSession,
    feature: ProductFeature,
    caller: Caller,
    *,
    target: str | None = None,
    waivers: dict[str, str] | None = None,
    go_on: bool = False,
    note: str | None = None,
    source: MoveSource = MoveSource.api,
) -> MoveResult:
    """Move a feature forward past its exit checks. A failing check that does not block is
    recorded in the event; a blocking one answers 409 `exit_checks_failing` with the list;
    waiving a blocking check is a person's (403 `human_only` for an agent token)."""
    project = await project_of(session, feature)
    await ensure_may_edit(session, caller, feature, project)
    _require_active(feature)
    loaded = await load(session, feature)
    try:
        assessment = lifecycle.assess(loaded.inputs, target, waivers=waivers, go_on=go_on)
    except lifecycle.AdvanceError as exc:
        raise LifecycleError(exc.code, exc.message, 422) from exc
    if not assessment.ok:
        raise LifecycleError(
            "exit_checks_failing",
            f"{len(assessment.blocking)} exit check(s) block {feature.key} from "
            f"{assessment.target}",
            409, target=assessment.target, checks=_failing(assessment.blocking),
        )
    if caller.is_agent and assessment.people_only:
        raise _human_only(
            "Waiving a check that blocks",
            checks=[w.check for w in assessment.people_only],
        )
    event = record_stage(
        session, feature, move=FeatureMove.advanced, actor=Actor.of(caller),
        to_stage=assessment.target, reason=note,
        checks=[c.snapshot() for c in assessment.checks],
        waived=[w.snapshot(caller.user_id) for w in assessment.waivers], source=source,
    )
    await session.flush()
    followed = await follow(session, feature)
    recorded = [c for c in assessment.checks
                if c.status == lifecycle.CheckStatus.failed.value and c.asked
                and c.key not in {w.check for w in assessment.waivers}]
    return MoveResult(feature, event, followed, recorded, assessment.unused_waivers)


async def reopen(
    session: AsyncSession,
    feature: ProductFeature,
    caller: Caller,
    *,
    target: str,
    reason: str,
    source: MoveSource = MoveSource.api,
) -> MoveResult:
    """Move a feature back to an earlier stage, with a reason (reversible: its owner, a planner
    or a session acting for them)."""
    project = await project_of(session, feature)
    await ensure_may_edit(session, caller, feature, project)
    if feature.state in FINAL_STATES:
        raise LifecycleError("feature_closed", f"{feature.key} is {feature.state}", 409,
                             state=feature.state)
    if target not in lifecycle.STAGES:
        raise LifecycleError("invalid_target", f"{target!r} is not a stage", 422)
    if lifecycle.stage_index(target) >= lifecycle.stage_index(feature.stage):
        raise LifecycleError("invalid_target",
                             f"{target} is not behind {feature.stage}: advance to go forward",
                             422)
    text = _clip(reason, REASON_LIMIT)
    if text is None:
        raise LifecycleError("reason_required", "Say why it goes back", 422)
    event = record_stage(session, feature, move=FeatureMove.reopened, actor=Actor.of(caller),
                         to_stage=target, reason=text, source=source)
    await session.flush()
    return MoveResult(feature, event)


STATE_ACTIONS = ("pause", "resume", "close", "abandon")


async def set_state(
    session: AsyncSession,
    feature: ProductFeature,
    caller: Caller,
    *,
    action: str,
    reason: str | None = None,
    waivers: dict[str, str] | None = None,
    source: MoveSource = MoveSource.api,
) -> MoveResult:
    """Pause or resume (owner, planner, sessions); close from learn once its checks pass or
    are waived with a reason (a check that blocks waived by a person only); abandon (people
    only, with a reason). Closed and abandoned are final."""
    project = await project_of(session, feature)
    await ensure_may_edit(session, caller, feature, project)
    if action not in STATE_ACTIONS:
        raise LifecycleError("invalid_action", f"{action!r}: pause, resume, close or abandon",
                             422)
    if feature.state in FINAL_STATES:
        raise LifecycleError("feature_closed", f"{feature.key} is {feature.state}", 409,
                             state=feature.state)
    text = _clip(reason, REASON_LIMIT)
    actor = Actor.of(caller)
    if action == "pause":
        if feature.state != FeatureState.active.value:
            raise LifecycleError("feature_not_active", f"{feature.key} is {feature.state}", 409)
        event = record_stage(session, feature, move=FeatureMove.paused, actor=actor,
                             to_state=FeatureState.paused.value, reason=text, source=source)
        return MoveResult(feature, event)
    if action == "resume":
        if feature.state != FeatureState.paused.value:
            raise LifecycleError("feature_not_paused", f"{feature.key} is {feature.state}", 409)
        event = record_stage(session, feature, move=FeatureMove.resumed, actor=actor,
                             to_state=FeatureState.active.value, reason=text, source=source)
        await session.flush()
        followed = await follow(session, feature)
        return MoveResult(feature, event, followed)
    if action == "abandon":
        if caller.is_agent:
            raise _human_only("Abandoning a feature")
        if text is None:
            raise LifecycleError("reason_required", "Say why it is abandoned", 422)
        event = record_stage(session, feature, move=FeatureMove.abandoned, actor=actor,
                             to_state=FeatureState.abandoned.value, reason=text, source=source)
        return MoveResult(feature, event)
    # close
    _require_active(feature)
    if feature.stage != LifecycleStage.learn.value:
        raise LifecycleError("not_in_learn",
                             f"{feature.key} is in {feature.stage}: it closes from learn", 409)
    loaded = await load(session, feature)
    results = lifecycle.evaluate(loaded.inputs, LifecycleStage.learn.value)
    given = dict((waivers or {}).items())
    unknown = sorted(set(given) - {c.key for c in results})
    if unknown:
        raise LifecycleError("invalid_waiver",
                             f"{', '.join(unknown)}: not a check of the learn stage", 422)
    blocking: list[lifecycle.CheckResult] = []
    waived: list[lifecycle.Waiver] = []
    for result in results:
        if result.status != lifecycle.CheckStatus.failed.value:
            continue
        why = (given.get(result.key) or "").strip()
        if not why:
            blocking.append(result)
            continue
        waived.append(lifecycle.Waiver(result.key, result.stage, why,
                                       people_only=result.blocks))
    if blocking:
        raise LifecycleError(
            "exit_checks_failing",
            f"{len(blocking)} check(s) of learn fail: meet them or waive each with a reason",
            409, target="closed", checks=_failing(blocking),
        )
    if caller.is_agent and any(w.people_only for w in waived):
        raise _human_only("Waiving a check that blocks",
                          checks=[w.check for w in waived if w.people_only])
    event = record_stage(
        session, feature, move=FeatureMove.closed, actor=actor,
        to_state=FeatureState.closed.value, reason=text,
        checks=[c.snapshot() for c in results],
        waived=[w.snapshot(caller.user_id) for w in waived], source=source,
    )
    return MoveResult(feature, event)


async def delete_feature(session: AsyncSession, feature: ProductFeature, caller: Caller) -> None:
    """A planner's, a person's, and only while it is an idea or abandoned (otherwise it is
    abandoned, not deleted). The caller commits."""
    project = await project_of(session, feature)
    within_token(caller, project)
    if caller.is_agent:
        raise _human_only("Deleting a feature")
    if not await is_planner(session, caller, project):
        raise LifecycleError("not_permitted", f"Only a planner of {project.key} deletes a feature",
                             403)
    if feature.stage != LifecycleStage.idea.value and (
            feature.state != FeatureState.abandoned.value):
        raise LifecycleError("feature_in_progress",
                             f"{feature.key} is in {feature.stage}: abandon it instead", 409)
    from app.services.cascade import delete_feature_cascade

    assert feature.id is not None
    await delete_feature_cascade(session, feature.id)


# --------------------------------------------------------------------------- #
# Following the stories (§4.4): canopy's own moves
# --------------------------------------------------------------------------- #


async def follow(session: AsyncSession, feature: ProductFeature) -> list[FeatureStageEvent]:
    """Move an active feature in plan, build or review as far as its stories say, one stage at
    a time, as the system — never past a check that blocks (a heavy stage's record waits for a
    person's waiver)."""
    if (feature.state != FeatureState.active.value
            or feature.stage not in lifecycle.FOLLOWS_STORIES):
        return []
    loaded = await load(session, feature)
    inputs = loaded.inputs
    events: list[FeatureStageEvent] = []
    for _ in range(len(lifecycle.FOLLOWS_STORIES)):
        target = lifecycle.follow_target(inputs)
        if target is None:
            break
        assessment = lifecycle.assess(inputs, target)
        if not assessment.ok:
            break
        event = record_stage(
            session, feature, move=FeatureMove.advanced, actor=SYSTEM, to_stage=target,
            reason=_FOLLOW_REASONS.get(target), source=MoveSource.system,
            checks=[c.snapshot() for c in assessment.checks],
        )
        events.append(event)
        inputs.stage = target
        inputs.stage_entered_at = event.at
    if events:
        await session.flush()
    return events


async def follow_stories(session: AsyncSession) -> list[FeatureStageEvent]:
    """After an operation that moved stories (a board move, a sync, a hand-off, a review):
    move the features they belong to. Reads the tasks `lifecycle.queue_story_event` noted in the
    session; one query when none of their projects has a feature that follows its stories."""
    task_ids = lifecycle.take_story_events(session.info)
    if not task_ids:
        return []
    tasks = list((
        await session.execute(select(Task).where(col(Task.id).in_(task_ids)))
    ).scalars().all())
    if not tasks:
        return []
    project_ids = sorted({t.project_id for t in tasks})
    spec_ids = sorted({t.spec_id for t in tasks if t.spec_id is not None})
    following = select(ProductFeature).where(
        ProductFeature.state == FeatureState.active.value,
        col(ProductFeature.stage).in_(list(lifecycle.FOLLOWS_STORIES)),
    )
    scope: ColumnElement[bool] = col(ProductFeature.project_id).in_(project_ids)
    if spec_ids:
        scope = or_(scope, col(ProductFeature.id).in_(
            select(Spec.feature_id).where(col(Spec.id).in_(spec_ids))))
    candidates = list((await session.execute(following.where(scope))).scalars().all())
    if not candidates or not await gate_on(session):
        return []
    by_epic = {f.epic_task_id: f for f in candidates if f.epic_task_id is not None}
    by_id = {int(f.id or 0): f for f in candidates}
    spec_feature = {
        int(row[0]): row[1] for row in (await session.execute(
            select(Spec.id, Spec.feature_id).where(col(Spec.feature_id).in_(list(by_id)))
        )).all()
    }
    linked = await _linked_features(session, [int(t.id or 0) for t in tasks], list(by_id))
    affected: dict[int, ProductFeature] = {}
    for task in tasks:
        fid = spec_feature.get(task.spec_id or -1)
        if fid is not None and fid in by_id:
            affected[fid] = by_id[fid]
        for fid in linked.get(int(task.id or 0), set()):
            affected[fid] = by_id[fid]
        current, seen = task.parent_id, 0
        while current is not None and seen < _DESCENDANT_DEPTH:
            hit = by_epic.get(current)
            if hit is not None and hit.id is not None:
                affected[hit.id] = hit
            parent = await session.get(Task, current)
            current = parent.parent_id if parent is not None else None
            seen += 1
    events: list[FeatureStageEvent] = []
    for fid in sorted(affected):
        events.extend(await follow(session, affected[fid]))
    return events


async def on_story_event(session: AsyncSession, task: Task) -> list[FeatureStageEvent]:
    """A story's task changed (a hand-off, a review, a QA report): note it and follow."""
    lifecycle.queue_story_event(session.info, task.id)
    return await follow_stories(session)


async def link_finalised_plan(
    session: AsyncSession, plan: DraftPlan, created: dict[int, int], *, top_level: list[int],
    summaries: set[int],
) -> None:
    """A finalised feature's plan (§4.2): its one top-level summary becomes the feature's epic
    (when it has none). Its tasks are the feature's whatever its shape, through the plan
    (`load_many`); their stories and specs are `plan_links`'. `created` maps draft task ids to
    their tasks; `top_level` lists the top-level drafts."""
    if plan.feature_id is None or not await gate_on(session):
        return
    feature = await session.get(ProductFeature, plan.feature_id)
    if feature is None or feature.project_id != plan.project_id:
        return
    tops = [d for d in top_level if d in summaries]
    if (len(tops) == 1 and len(top_level) == 1 and feature.epic_task_id is None
            and created.get(tops[0]) is not None):
        feature.epic_task_id = created[tops[0]]
        feature.updated_at = utcnow()


# --------------------------------------------------------------------------- #
# Views
# --------------------------------------------------------------------------- #


def _hours(since: datetime, now: datetime) -> float:
    return round(max(0.0, (now - since).total_seconds() / 3600), 1)


def card(loaded: Loaded, now: datetime | None = None) -> dict[str, Any]:
    """A feature at a glance: the lifecycle board's card."""
    now = now or utcnow()
    feature, inputs = loaded.feature, loaded.inputs
    results = lifecycle.evaluate(inputs)
    pending = lifecycle.waits(inputs, results)
    progress = lifecycle.story_progress(inputs)
    step = lifecycle.next_step(inputs, results)
    return {
        "id": feature.id, "key": feature.key, "number": feature.number,
        "project_id": feature.project_id, "project_key": loaded.project.key,
        "title": feature.title, "size": feature.size, "stage": feature.stage,
        "state": feature.state, "stage_entered_at": feature.stage_entered_at,
        "days_in_stage": round(lifecycle.days_in_stage(inputs, now), 1),
        "closed_at": feature.closed_at, "created_at": feature.created_at,
        "owner_engineer_id": feature.owner_engineer_id,
        "owner_name": loaded.owner.name if loaded.owner is not None else None,
        "outcome_id": feature.outcome_id, "epic_task_id": feature.epic_task_id,
        "checks": [
            {"key": r.key, "label": r.label, "status": r.status, "cls": r.cls,
             "effort": r.effort, "asked": r.asked, "blocks": r.blocks}
            for r in results
        ],
        "passing": sum(1 for r in results if r.status == lifecycle.CheckStatus.passed.value),
        "failing": sum(1 for r in results if r.status == lifecycle.CheckStatus.failed.value),
        "blocking": sum(1 for r in results if r.blocks),
        "waiting": (
            {"check": pending[0].check, "what": pending[0].what, "since": pending[0].since,
             "hours": _hours(pending[0].since, now)} if pending else None
        ),
        "stories": {"total": progress.total, "started": progress.started,
                    "built": progress.built, "reviewed": progress.reviewed,
                    "done": progress.done},
        "behind": [{"task_id": b.task_id, "label": b.label, "where": b.where}
                   for b in lifecycle.behind(inputs)],
        "next_step": {"text": step.text, "action": step.action, "waiting_on": step.waiting_on},
    }


async def list_cards(
    session: AsyncSession, project_ids: Sequence[int], *, include_closed: bool = True
) -> list[dict[str, Any]]:
    if not project_ids:
        return []
    query = select(ProductFeature).where(col(ProductFeature.project_id).in_(list(project_ids)))
    if not include_closed:
        query = query.where(col(ProductFeature.state).not_in(sorted(FINAL_STATES)))
    features = list((await session.execute(
        query.order_by(col(ProductFeature.project_id), col(ProductFeature.number))
    )).scalars().all())
    now = utcnow()
    return [card(loaded, now) for loaded in await load_many(session, features)]


def board_columns() -> list[dict[str, str]]:
    return [{"stage": stage, "label": stage.capitalize()} for stage in lifecycle.STAGES]


async def history(session: AsyncSession, feature: ProductFeature) -> list[dict[str, Any]]:
    rows = (await session.execute(
        select(FeatureStageEvent).where(FeatureStageEvent.feature_id == feature.id)
        .order_by(col(FeatureStageEvent.at), col(FeatureStageEvent.id))
    )).scalars().all()
    return await event_views(session, rows)


async def event_views(
    session: AsyncSession, rows: Sequence[FeatureStageEvent]
) -> list[dict[str, Any]]:
    """Stage events as the history shows them: who made each move (canopy, a person, or a
    person's agent), why, the checks as they stood and what was waived."""
    users = await _by_id(session, User, {r.user_id for r in rows})
    out: list[dict[str, Any]] = []
    for row in rows:
        user = users.get(row.user_id or -1)
        if row.actor_kind == ActorKind.system.value:
            who = "canopy"
        else:
            who = (user.full_name or user.email) if user is not None else "someone"
            if row.actor_kind == ActorKind.agent.value:
                who = f"{who} (agent)"
        out.append({
            "id": row.id, "at": row.at, "move": row.move, "from_stage": row.from_stage,
            "to_stage": row.to_stage, "from_state": row.from_state, "to_state": row.to_state,
            "actor_kind": row.actor_kind, "actor": who, "reason": row.reason,
            "checks": list(row.checks or []), "waived": list(row.waived or []),
            "source": row.source,
        })
    return out


def _doc_view(doc: DocReference, catalog: dict[str, doc_kinds.KindInfo]) -> dict[str, Any]:
    info = doc_kinds.resolve_kind(catalog, doc.kind)
    return {"id": doc.id, "title": doc.title or info.label, "kind": doc.kind,
            "kind_label": info.label, "stage": info.stage, "url": doc.url,
            "review_status": doc.review_status, "provider": doc.provider}


async def cockpit(session: AsyncSession, loaded: Loaded, caller: Caller) -> dict[str, Any]:
    """Everything the feature cockpit shows (§4.8)."""
    feature, inputs, project = loaded.feature, loaded.inputs, loaded.project
    all_results = lifecycle.evaluate_all(inputs)
    current = lifecycle.stage_index(feature.stage)
    catalog = await doc_kinds.load_catalog(session)
    docs = [_doc_view(d, catalog) for d in loaded.docs]
    stages: list[dict[str, Any]] = []
    for index, stage in enumerate(lifecycle.STAGES):
        doc_stage = lifecycle.DOC_STAGE[stage]
        expected = [k.key for k in catalog.values() if k.stage == doc_stage and k.expected]
        named = list(lifecycle.STAGE_KINDS.get(stage, ()))
        stages.append({
            "stage": stage, "index": index, "current": index == current,
            "reached": index <= current, "effort": lifecycle.effort_of(inputs, stage),
            "checks": [result_view(r) for r in all_results[stage]],
            "kinds_expected": sorted(set(expected) | set(named), key=(expected + named).index),
            "kinds_present": sorted({d["kind"] for d in docs if d["stage"] == doc_stage}),
        })
    assignees = await _assignee_names(session, loaded.tasks)
    waits = await _card_waits(session, loaded)
    view = card(loaded)
    view.update({
        "idea": feature.idea, "for_whom": feature.for_whom, "why_now": feature.why_now,
        "no_outcome": feature.no_outcome, "source_kind": feature.source_kind,
        "source_label": feature.source_label, "source_url": feature.source_url,
        "project_name": project.name, "initiative_id": project.initiative_id,
        "outcome": (
            {"id": loaded.outcome.id, "statement": loaded.outcome.statement,
             "target_date": loaded.outcome.target_date, "check_at": loaded.outcome.check_at,
             "status": str(loaded.outcome.status)}
            if loaded.outcome is not None else None
        ),
        "epic": (
            {"id": loaded.epic.id, "key": loaded.epic.key, "name": loaded.epic.name}
            if loaded.epic is not None else None
        ),
        "stages": stages,
        "docs": docs,
        "specs": [_spec_view(loaded, s) for s in loaded.specs],
        "decisions": [
            {"id": d.id, "number": d.number, "title": d.title, "status": str(d.status),
             "reversibility": str(d.reversibility) if d.reversibility is not None else None}
            for d in loaded.decisions
        ],
        "plans": [{"id": p.id, "title": p.title, "status": p.status} for p in loaded.plans],
        "tasks": [
            _task_view(t, s, loaded.prs.get(int(t.id or 0), []),
                       assignees.get(t.assignee_engineer_id or -1),
                       waits.get(int(t.id or 0), []))
            for t, s in zip(loaded.tasks, inputs.stories, strict=True)
        ],
        "waits": [{"check": w.check, "what": w.what, "since": w.since,
                   "hours": _hours(w.since, utcnow())}
                  for w in lifecycle.waits(inputs)],
        "connected": inputs.connected,
        "profile": (
            {"effective": loaded.profile["effective"], "from": loaded.profile["from"],
             "violations": loaded.profile["violations"]}
            if loaded.profile is not None else None
        ),
        "verify_on": inputs.verify_on,
        "efforts": {stage: lifecycle.effort_of(inputs, stage) for stage in lifecycle.STAGES},
        "can": await abilities(session, caller, feature, project),
    })
    return view


def _spec_view(loaded: Loaded, spec: Spec) -> dict[str, Any]:
    """A spec on the cockpit: its stories (with their tasks) and criteria (C3)."""
    from app.services import specs as spec_service

    stories = loaded.stories.get(int(spec.id or 0), [])
    by_story = {st.id: st for st in stories}
    keys = {int(t.id or 0): t.key or t.name for t in loaded.tasks}
    return {
        "id": spec.id, "title": spec.title, "status": str(spec.status),
        "criteria": [
            {"id": c.id, "text": c.text, "status": str(c.status), "verification": c.verification,
             "ref": c.ref, "story_id": c.story_id, "kind": c.kind,
             "priority": spec_service.effective_priority(c, by_story.get(c.story_id)),
             "design_ref": c.design_ref}
            for c in loaded.criteria.get(int(spec.id or 0), [])
        ],
        "stories": [
            {"id": st.id, "ref": st.ref, "title": st.title, "priority": st.priority,
             "task_id": st.task_id, "task_key": keys.get(st.task_id or -1)}
            for st in stories
        ],
    }


def result_view(result: lifecycle.CheckResult) -> dict[str, Any]:
    return {
        "key": result.key, "label": result.label, "status": result.status, "cls": result.cls,
        "detail": result.detail, "todo": result.todo, "effort": result.effort,
        "asked": result.asked, "blocks": result.blocks, "waivable": result.waivable,
        "people_only": result.people_only,
        "evidence": [{"label": e.label, "kind": e.kind, "id": e.id} for e in result.evidence],
    }


async def _assignee_names(session: AsyncSession, tasks: Sequence[Task]) -> dict[int, str]:
    """Engineer id → the name of each task's assignee, as the queue names an engineer (the
    record's, else their login's; never an email address). One with neither is left out."""
    ids = {t.assignee_engineer_id for t in tasks if t.assignee_engineer_id is not None}
    if not ids:
        return {}
    rows = (await session.execute(
        sa_select(col(Engineer.id), col(Engineer.name), col(User.full_name))
        .outerjoin(User, col(User.id) == col(Engineer.user_id))
        .where(col(Engineer.id).in_(sorted(ids)))
    )).all()
    out: dict[int, str] = {}
    for engineer_id, name, full_name in rows:
        found = work_queue.person_name(name, full_name)
        if found:
            out[int(engineer_id)] = work_queue.one_line(found, review_criteria.NAME_LIMIT)
    return out


async def _card_waits(
    session: AsyncSession, loaded: Loaded
) -> dict[int, list[work_queue.CardWait]]:
    """What each delegated card of an active feature waits for before a session can claim it."""
    if loaded.feature.state != FeatureState.active.value:
        return {}
    from app.services import work_service

    ids = [int(t.id or 0) for t in loaded.tasks
           if t.delegation is not None and t.project_id == loaded.project.id]
    return await work_service.card_waits(session, loaded.project, ids)


def _task_view(
    task: Task, story: lifecycle.StoryInput, prs: list[PullRequest], assignee_name: str | None,
    waits: Sequence[work_queue.CardWait] = (),
) -> dict[str, Any]:
    return {
        "assignee_name": assignee_name, "waits": [vars(w) for w in waits],
        "id": task.id, "key": task.key, "name": task.name, "status": task.status,
        "category": story.category, "built": story.built, "reviewed": story.reviewed,
        "has_handoff": story.has_handoff, "review_verdict": story.review_verdict,
        "has_qa_report": story.has_qa_report, "merged_at": story.merged_at,
        "pull_requests": [{"repo": pr.repo, "number": pr.number, "state": pr.state,
                           "merged": pr.merged, "url": pr.url} for pr in prs],
    }


async def stage_counts(
    session: AsyncSession, project_ids: Sequence[int]
) -> dict[int, dict[str, Any]]:
    """Per project: its live features by stage, and how many wait on a person (the workspace
    context, §10.4)."""
    if not project_ids:
        return {}
    features = list((await session.execute(
        select(ProductFeature).where(
            col(ProductFeature.project_id).in_(list(project_ids)),
            col(ProductFeature.state).not_in(sorted(FINAL_STATES)),
        )
    )).scalars().all())
    out: dict[int, dict[str, Any]] = {}
    for loaded in await load_many(session, features):
        row = out.setdefault(loaded.feature.project_id, {"by_stage": {}, "waiting_on_person": 0})
        row["by_stage"][loaded.feature.stage] = row["by_stage"].get(loaded.feature.stage, 0) + 1
        if lifecycle.waits(loaded.inputs):
            row["waiting_on_person"] += 1
    return out


async def _may_take(
    session: AsyncSession, user: User, step: lifecycle.PersonStep, *, planner: bool,
    owner: bool, docs: set[int],
) -> bool:
    """Is this step this person's: a sign-off's gate they may decide, a document they may
    approve (`docs`), else a planner's; the move itself, a planner's or the owner's."""
    if step.kind in (lifecycle.StepKind.advance.value, lifecycle.StepKind.close.value):
        return planner or owner
    if step.doc_id is not None:
        return step.doc_id in docs
    if step.task_id is not None:
        from app.services import gates

        for gate in (await session.execute(
            select(Gate).where(Gate.task_id == step.task_id, Gate.kind == GateKind.signoff.value,
                               Gate.status == GateStatus.open.value)
        )).scalars().all():
            if (await gates.may_decide(session, gate, user))[0] and (
                    user.id not in gates.excluded_users(gate)):
                return True
        return False
    return planner


async def steps_for(
    session: AsyncSession, user: User, project_ids: Sequence[int] | None = None
) -> list[tuple[Loaded, lifecycle.PersonStep]]:
    """The active features that wait on this person, each with the first step that is theirs:
    what only they can clear, the longest wait first, then the features ready to move on. My
    work's Features block and a session's `waiting_for_you` both read it. Empty with the gate
    off."""
    if not await gate_on(session):
        return []
    query = select(Project)
    if project_ids is not None:
        query = query.where(col(Project.id).in_(list(project_ids)))
    projects = list((await session.execute(query)).scalars().all())
    plannable = await access.plannable_project_ids(session, user, projects)
    mine = await access.engineer_ids_for_user(session, user) if _contributor(user) else set()
    if not plannable and not mine:
        return []
    features = list((await session.execute(
        select(ProductFeature).where(
            ProductFeature.state == FeatureState.active.value,
            col(ProductFeature.project_id).in_([int(p.id or 0) for p in projects]),
            or_(col(ProductFeature.project_id).in_(sorted(plannable)),
                col(ProductFeature.owner_engineer_id).in_(sorted(mine))),
        ).order_by(col(ProductFeature.stage_entered_at), col(ProductFeature.id))
    )).scalars().all())
    waiting = [(loaded, steps) for loaded in await load_many(session, features)
               if (steps := lifecycle.person_steps(loaded.inputs))]
    docs: set[int] = set()
    if any(step.doc_id is not None for _, steps in waiting for step in steps):
        from app.services import design_docs

        docs = {int(d.id or 0) for d in await design_docs.docs_awaiting_approval(session, user)}
    out: list[tuple[Loaded, lifecycle.PersonStep]] = []
    for loaded, steps in waiting:
        for step in steps:
            if await _may_take(session, user, step, docs=docs,
                               planner=loaded.project.id in plannable,
                               owner=loaded.feature.owner_engineer_id in mine):
                out.append((loaded, step))
                break
    ready = (lifecycle.StepKind.advance.value, lifecycle.StepKind.close.value)
    return sorted(out, key=lambda row: (row[1].kind in ready, row[1].since))


async def waiting_for(
    session: AsyncSession, user: User, project_ids: Sequence[int], limit: int = 3
) -> list[str]:
    """The features of these projects that wait on this person, in canopy's own words
    ("PAY-F3: the requirements wait for a person's approval in canopy"): the list of
    `steps_for`, as a session reads it."""
    return [f"{loaded.feature.key}: {step.words} in canopy"
            for loaded, step in (await steps_for(session, user, project_ids))[:limit]]


# --------------------------------------------------------------------------- #
# Alerts and notifications (§4.7)
# --------------------------------------------------------------------------- #


async def stall_thresholds(session: AsyncSession, project: Project) -> dict[str, float]:
    """Days per stage past which a feature of this project's team is stalled: the team's 85th
    percentile, once five features have left the stage (time paused there left out)."""
    from app.services.org import project_team_id, team_project_ids

    team_id = await project_team_id(session, project)
    project_ids = await team_project_ids(session, team_id) if team_id is not None else []
    if project.id is not None and project.id not in project_ids:
        project_ids = [*project_ids, project.id]
    rows = (await session.execute(
        sa_select(col(FeatureStageEvent.feature_id), col(FeatureStageEvent.at),
                  col(FeatureStageEvent.from_stage), col(FeatureStageEvent.to_stage),
                  col(FeatureStageEvent.from_state), col(FeatureStageEvent.to_state))
        .join(ProductFeature, col(ProductFeature.id) == col(FeatureStageEvent.feature_id))
        .where(col(ProductFeature.project_id).in_(project_ids))
    )).all()
    moves = [lifecycle.StageMove(int(r[0]), r[1], r[2], str(r[3]), r[4], r[5]) for r in rows]
    return lifecycle.stall_thresholds(lifecycle.stays(moves))


async def alert_facts(session: AsyncSession, project: Project) -> list[AlertFeature]:
    """The facts `alerts.feature_alerts` reads, for the project's live features (an empty list
    with the gate off)."""
    if project.id is None or not await gate_on(session):
        return []
    features = list((await session.execute(
        select(ProductFeature).where(ProductFeature.project_id == project.id,
                                     ProductFeature.state == FeatureState.active.value)
    )).scalars().all())
    if not features:
        return []
    thresholds = await stall_thresholds(session, project)
    now = utcnow()
    out: list[AlertFeature] = []
    for loaded in await load_many(session, features):
        inputs = loaded.inputs
        pending = lifecycle.waits(inputs)
        unmet = 0
        if inputs.stage in (LifecycleStage.release.value, LifecycleStage.learn.value):
            unmet = sum(1 for c in inputs.criteria if c.status not in ("met", "waived"))
        out.append(AlertFeature(
            id=int(loaded.feature.id or 0), key=loaded.feature.key, title=loaded.feature.title,
            stage=inputs.stage,
            waiting_hours=_hours(pending[0].since, now) if pending else None,
            waiting_check=(lifecycle.WAIT_WORDS.get(pending[0].check, "a decision")
                           if pending else None),
            days_in_stage=lifecycle.days_in_stage(inputs, now),
            stall_days=thresholds.get(inputs.stage),
            unmet_criteria=unmet,
            sla_hours=float(project.decision_sla_hours or 72),
        ))
    return out


async def features_attention(
    session: AsyncSession, project_ids: Sequence[int]
) -> tuple[list[str], list[str]]:
    """The projects' features waiting on a person past the decision SLA and those stalled
    past the team's P85: the `feature_waiting` and `feature_stalled` alerts themselves
    (`alert_facts` + `alerts.feature_alerts`), so the initiative digest and the project alerts
    never disagree. Empty while `planning.lifecycle` is off."""
    waiting: list[str] = []
    stalled: list[str] = []
    projects = (await session.execute(
        select(Project).where(col(Project.id).in_(list(project_ids))).order_by(col(Project.key))
    )).scalars().all() if project_ids else []
    for project in projects:
        for alert in feature_alerts(await alert_facts(session, project)):
            if alert.kind == "feature_waiting":
                waiting.append(alert.message)
            elif alert.kind == "feature_stalled":
                stalled.append(alert.message)
    return waiting, stalled


def feature_url(project_id: int, key: str) -> str:
    return f"{settings.FRONTEND_BASE_URL.rstrip('/')}/projects/{project_id}/features/{key}"


async def deciders(
    session: AsyncSession, project: Project, known: dict[int, list[User]] | None = None
) -> list[User]:
    """The active people with an email address who may decide what a feature waits on: the
    project's planners (who approve its documents and settle its decisions). `known` keeps
    each project's answer for the rest of a sweep, so each person's right to plan a project is
    asked once, however many of its features wait."""
    if known is not None and project.id in known:
        return known[project.id]
    out: list[User] = []
    for user in (await session.execute(
        select(User).where(col(User.is_active).is_(True))
    )).scalars().all():
        if user.email and await access.project_can_edit(session, user, project):
            out.append(user)
    if known is not None and project.id is not None:
        known[project.id] = out
    return out


async def notify_waiting(session: AsyncSession, now: datetime | None = None) -> int:
    """`feature.waiting` for every active feature whose oldest wait on a person is older than
    its project's `decision_sla_hours`: to the webhooks that hear it and, by email, to the
    project's planners — once per feature, check and wait. Does not commit."""
    from app.services import notify

    if not await gate_on(session):
        return 0
    now = now or utcnow()
    features = list((await session.execute(
        select(ProductFeature).where(
            ProductFeature.state == FeatureState.active.value,
            col(ProductFeature.stage).in_(list(WAITING_STAGES)),
        )
    )).scalars().all())
    if not features:
        return 0
    count = 0
    known: dict[int, list[User]] = {}  # each project's deciders, asked once per sweep
    # A connected profile can make an approval "not asked" (light); waits read the efforts, so
    # the profiles are loaded too.
    for loaded in await load_many(session, features):
        pending = lifecycle.waits(loaded.inputs)
        if not pending:
            continue
        sla = float(loaded.project.decision_sla_hours or 72)
        first = pending[0]
        if _hours(first.since, now) < sla:
            continue
        feature, project = loaded.feature, loaded.project
        stamp = f"{feature.id}:{first.check}:{first.since.isoformat()}"
        sent = (await session.execute(
            select(OutboxMessage.id)
            .where(col(OutboxMessage.dedupe_key).startswith(f"feature.waiting:{stamp}:"))
            .limit(1)
        )).first()
        if sent is not None:
            continue  # this wait was announced on an earlier sweep
        payload: dict[str, Any] = {
            "event": "feature.waiting", "feature_id": feature.id, "feature_key": feature.key,
            "stage": feature.stage, "check": first.check,
            "check_label": lifecycle.CHECKS_BY_KEY[first.check].label,
            "waiting": lifecycle.WAIT_WORDS.get(first.check, "it waits on a person"),
            "since": first.since.isoformat(), "project_id": project.id,
            "project_key": project.key,
            "url": feature_url(int(project.id or 0), feature.key),
        }
        for hook in await notify.hooks_for(session, project, "feature.waiting"):
            if await notify.queue(session, channel=notify.WEBHOOK, event="feature.waiting",
                                  payload=payload, webhook_id=hook.id, project_id=project.id,
                                  dedupe_key=f"feature.waiting:{stamp}:hook:{hook.id}"):
                count += 1
        if notify.email_enabled():
            for user in await deciders(session, project, known):
                if await notify.queue(session, channel=notify.EMAIL, event="feature.waiting",
                                      payload=payload, project_id=project.id,
                                      recipient=user.email,
                                      dedupe_key=f"feature.waiting:{stamp}:mail:{user.id}"):
                    count += 1
    return count
