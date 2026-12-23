"""Editing a draft plan (docs/LEARNING_SUITE.md §5.3): the story a draft task delivers, the
profile of the task it becomes, the dependencies between draft tasks, and deletes that keep the
foreign keys whole on every dialect. Finalising lives in `draft_sync`.

- **A story** belongs to a spec of the plan's project (and of the plan's feature, when the plan
  names one), and a plan delivers each story through one draft task: a second answers 409
  `story_in_plan`, naming the first.
- **A profile** is kept only while the learning suite is connected (409 `learning_suite_off`
  otherwise: standalone, canopy stores nothing of the suite's), checked for the problems a
  write adds over the draft task's current profile (422 `invalid_profile`); its floor is
  checked when finalising makes the task. The floor
  (`minimum`, `required`) is a person's, as on a task's own profile: an agent token that sets
  or clears it gets 403 `human_only` (`check_floor`); the other fields stay open.
- **A dependency** joins two draft tasks of the same plan, typed FS/SS/FF/SF with a lag; a
  self-dependency, a pair already joined or a cycle is refused (422 / 409).
- **A person's approval** (`approve`): finalising a mirrored plan stamps each pushed draft task
  with when, and a digest of its id, item, story and profile. The reconciliation acts for that
  person (delegation, the profile) only on a draft task still approved (`is_approved`). Any
  later change to a draft task withdraws it — an edit (the route), a dependency added or
  removed at either end, a parent deleted, a push a session records — until a person
  finalises again.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from sqlalchemy import delete, or_, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.core.db import get_named
from app.models.base import ClientRefEntity, DependencyType
from app.models.draft import DraftDependency, DraftPlan, DraftTask
from app.models.spec import Spec, SpecStory
from app.services import client_refs, learning_suite, wbs
from app.services.cascade import detach_children, promote_children

MAX_LAG = 365


class DraftError(Exception):
    """A refused draft edit, with an HTTP status and a machine-readable code."""

    def __init__(self, code: str, message: str, status_code: int, **extra: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.extra = extra

    def detail(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, **self.extra}


async def check_story(
    session: AsyncSession, plan: DraftPlan, story_id: int | None, *,
    draft_task_id: int | None = None,
) -> SpecStory | None:
    """The story a draft task of `plan` delivers, checked (see the module docstring)."""
    if story_id is None:
        return None
    story = await session.get(SpecStory, story_id)
    spec = await session.get(Spec, story.spec_id) if story is not None else None
    if story is None or spec is None or spec.project_id != plan.project_id:
        raise DraftError("invalid_story", "The story is not one of this project's specs'.", 422,
                         field="story_id")
    if plan.feature_id is not None and spec.feature_id != plan.feature_id:
        raise DraftError(
            "invalid_story",
            "The plan delivers a feature: its stories are that feature's spec's.", 422,
            field="story_id",
        )
    other = (
        await session.execute(
            select(DraftTask.id).where(
                DraftTask.plan_id == plan.id, DraftTask.story_id == story_id,
                col(DraftTask.id) != (draft_task_id or -1),
            )
        )
    ).scalars().first()
    if other is not None:
        raise DraftError(
            "story_in_plan",
            f"Draft task {other} already delivers {story.ref} in this plan: one draft task per "
            "story.", 409, draft_task_id=other,
        )
    return story


async def check_parent(
    session: AsyncSession, plan_id: int, parent_id: int | None, *,
    draft_task_id: int | None = None,
) -> None:
    """A draft task is nested under another draft task of its own plan, never itself or one
    nested under it (422 `invalid_parent`): finalising looks for a parent in the plan alone,
    and no task is its own ancestor."""
    if parent_id is None:
        return
    parent = await get_named(session, DraftTask, parent_id)
    if parent is None or parent.plan_id != plan_id or parent_id == draft_task_id:
        raise DraftError(wbs.INVALID_PARENT,
                         "A draft task's parent is another draft task of its plan.", 422,
                         field="parent_id")
    if draft_task_id is None:
        return  # a new draft task has nothing under it
    rows = await session.execute(
        select(DraftTask.id, DraftTask.parent_id).where(DraftTask.plan_id == plan_id))
    parents = {int(row[0]): row[1] for row in rows.all()}
    if parents.get(draft_task_id) != parent_id and wbs.makes_loop(parents, draft_task_id,
                                                                  parent_id):
        raise DraftError(wbs.INVALID_PARENT,
                         "That draft task is nested under this one, so this would loop.", 422,
                         field="parent_id")


async def check_profile(
    session: AsyncSession, profile: dict[str, Any] | None,
    before: dict[str, Any] | None = None,
) -> None:
    """A draft task's profile: only while the learning suite is connected, and with no problem
    the write adds over the draft task's current profile (`before`; none on a create), as a
    scope's own profile is checked (`dev_profile_service.check_profile`). So re-sending a
    profile unchanged never fails because the suite's vocabulary has since lost a name it
    uses; a new problem is refused (422 `invalid_profile`, listing only the new ones)."""
    if profile is None:
        return
    try:
        await learning_suite.require_connected(session)
    except learning_suite.SuiteError as exc:
        raise DraftError(exc.code, "A draft task's profile is kept only while the learning "
                         "suite is connected.", exc.status_code) from exc
    from app.services import dev_profile_service

    problems = await dev_profile_service.form_problems(session, profile)
    if problems and before:
        known = await dev_profile_service.form_problems(session, before)
        problems = [problem for problem in problems if problem not in known]
    if problems:
        raise DraftError("invalid_profile", "The profile has problems; nothing was saved.", 422,
                         problems=problems)


FLOOR_WHAT_TO_DO = (
    "Send the profile with its floor as it is (get_draft_plan shows it): the other fields are "
    "yours to change. Ask the user to set or clear the floor in canopy's draft plan; once the "
    "task exists, a `dev_profile` proposal item stages a change to its floor."
)


def check_floor(
    is_agent: bool, before: dict[str, Any] | None, after: dict[str, Any] | None
) -> None:
    """A draft task's floor (`minimum`, `required`) is a person's, as on a task's own profile
    (`PUT /tasks/{id}/dev-profile`): finalising writes it as the person who finalises, so an
    agent token that sets or clears it is refused (403 `human_only`). Pure."""
    from app.services import dev_profile_service

    if is_agent and dev_profile_service.changes_floor(before or {}, after or {}):
        raise DraftError(
            "human_only",
            "A draft task's floor (minimum, required) is set by a person in canopy.", 403,
            field="profile", what_to_do=FLOOR_WHAT_TO_DO,
        )


DELETE_WHAT_TO_DO = (
    "Leave it, and ask the user to remove it in canopy's draft plan (or to clear its floor "
    "there first). The plan's other draft tasks, and this one's other fields, are yours to "
    "change."
)


def check_delete(is_agent: bool, profiles: Iterable[dict[str, Any] | None]) -> None:
    """A draft task whose profile carries a floor (`minimum`, `required`) is removed by a
    person, and so is a draft plan that holds one: deleting it takes the person's floor away,
    as clearing it would (`check_floor`). An agent token is refused (403 `human_only`). Pure."""
    from app.services import dev_profile_service

    if is_agent and any(dev_profile_service.changes_floor(profile or {}, {})
                        for profile in profiles):
        raise DraftError(
            "human_only",
            "A draft task with a floor (minimum, required) is removed by a person in canopy.",
            403, field="profile", what_to_do=DELETE_WHAT_TO_DO,
        )


def approval_digest(task: DraftTask) -> str:
    """What a person approves of a pushed draft task when they finalise: its id, its item, its
    story and its profile, as a digest. Pure."""
    facts = {"draft": task.id, "provider": task.external_provider, "item": task.external_id,
             "story": task.story_id, "profile": task.profile or None}
    text = json.dumps(facts, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def approve(task: DraftTask, at: datetime) -> None:
    """Stamp a draft task with what a person approved by finalising, and when."""
    task.finalise_approved_at = at
    task.finalise_digest = approval_digest(task)


def withdraw_approval(task: DraftTask) -> None:
    task.finalise_approved_at = None
    task.finalise_digest = None


def is_approved(task: DraftTask) -> bool:
    """Approved, and still as it was approved."""
    return task.finalise_approved_at is not None and task.finalise_digest == approval_digest(task)


_WITHDRAWN: dict[str, Any] = {"finalise_approved_at": None, "finalise_digest": None}


def would_cycle(edges: list[tuple[int, int]], predecessor: int, successor: int) -> bool:
    """Whether adding predecessor → successor closes a cycle among `edges`. Pure."""
    after: dict[int, list[int]] = {}
    for a, b in edges:
        after.setdefault(a, []).append(b)
    stack, seen = [successor], set()
    while stack:
        node = stack.pop()
        if node == predecessor:
            return True
        if node in seen:
            continue
        seen.add(node)
        stack.extend(after.get(node, []))
    return False


async def plan_dependencies(session: AsyncSession, plan_id: int) -> list[DraftDependency]:
    rows = await session.execute(
        select(DraftDependency).where(DraftDependency.plan_id == plan_id)
        .order_by(col(DraftDependency.id))
    )
    return list(rows.scalars().all())


async def add_dependency(
    session: AsyncSession, plan: DraftPlan, *, predecessor_id: int, successor_id: int,
    type_: str = DependencyType.FS.value, lag: int = 0,
) -> DraftDependency:
    """Join two draft tasks of `plan` (flushed; the caller commits)."""
    assert plan.id is not None
    if predecessor_id == successor_id:
        raise DraftError("invalid_dependency", "A draft task cannot depend on itself.", 422)
    try:
        kind = DependencyType(type_).value
    except ValueError as exc:
        raise DraftError("invalid_dependency", "type is FS, SS, FF or SF.", 422,
                         field="type") from exc
    if not -MAX_LAG <= lag <= MAX_LAG:
        raise DraftError("invalid_dependency", f"lag is at most {MAX_LAG} working days either "
                         "way.", 422, field="lag")
    ends = {
        t.id: t for t in (
            await session.execute(
                select(DraftTask).where(col(DraftTask.id).in_([predecessor_id, successor_id]))
            )
        ).scalars().all()
    }
    for end in (predecessor_id, successor_id):
        task = ends.get(end)
        if task is None or task.plan_id != plan.id:
            raise DraftError("invalid_dependency",
                             f"Draft task {end} is not in plan {plan.id}.", 422)
    existing = await plan_dependencies(session, plan.id)
    if any(d.predecessor_id == predecessor_id and d.successor_id == successor_id
           for d in existing):
        raise DraftError("dependency_exists", "These two draft tasks are already joined.", 409)
    if would_cycle([(d.predecessor_id, d.successor_id) for d in existing],
                   predecessor_id, successor_id):
        raise DraftError("dependency_cycle",
                         "That dependency would close a cycle among the plan's tasks.", 422)
    dependency = DraftDependency(plan_id=plan.id, predecessor_id=predecessor_id,
                                 successor_id=successor_id, type=kind, lag=lag)
    session.add(dependency)
    for task in ends.values():  # the plan a person approved had no such dependency
        withdraw_approval(task)
    await session.flush()
    return dependency


async def delete_dependency(session: AsyncSession, dependency: DraftDependency) -> None:
    """A dependency, and the approval of both its ends (the caller commits)."""
    await session.execute(
        update(DraftTask)
        .where(col(DraftTask.id).in_([dependency.predecessor_id, dependency.successor_id]))
        .values(**_WITHDRAWN)
    )
    await client_refs.forget(session, ClientRefEntity.draft_dependency, [dependency.id])
    await session.delete(dependency)


async def delete_task(session: AsyncSession, task: DraftTask) -> None:
    """A draft task, its dependencies and references; its children move up to its parent, and a
    story it became forgets it. The caller commits."""
    assert task.id is not None
    # Its children move up, and the draft tasks it depended on or that depended on it lose a
    # dependency: none of them is as a person approved it any more.
    await session.execute(
        update(DraftTask).where(col(DraftTask.parent_id) == task.id).values(**_WITHDRAWN)
    )
    await promote_children(session, DraftTask, task)
    touching = or_(col(DraftDependency.predecessor_id) == task.id,
                   col(DraftDependency.successor_id) == task.id)
    ends = (await session.execute(
        select(DraftDependency.predecessor_id, DraftDependency.successor_id).where(touching)
    )).all()
    others = sorted({end for pair in ends for end in pair} - {task.id})
    if others:
        await session.execute(
            update(DraftTask).where(col(DraftTask.id).in_(others)).values(**_WITHDRAWN)
        )
    gone = select(col(DraftDependency.id)).where(touching)
    await client_refs.forget(session, ClientRefEntity.draft_dependency, gone)
    await session.execute(delete(DraftDependency).where(touching))
    await session.execute(
        update(SpecStory).where(col(SpecStory.draft_task_id) == task.id)
        .values(draft_task_id=None)
    )
    await client_refs.forget(session, ClientRefEntity.draft_task, [task.id])
    await session.delete(task)


async def delete_plans(session: AsyncSession, plan_ids: Any) -> None:
    """Every row of the plans (a list of ids or a subquery): dependencies before tasks, parents
    unwound first (Postgres/MySQL enforce the self-reference), references with them. The plans
    themselves are the caller's to delete."""
    task_ids = select(col(DraftTask.id)).where(col(DraftTask.plan_id).in_(plan_ids))
    dep_ids = select(col(DraftDependency.id)).where(col(DraftDependency.plan_id).in_(plan_ids))
    await client_refs.forget(session, ClientRefEntity.draft_dependency, dep_ids)
    await session.execute(delete(DraftDependency).where(col(DraftDependency.plan_id).in_(plan_ids)))
    await session.execute(
        update(SpecStory).where(col(SpecStory.draft_task_id).in_(task_ids))
        .values(draft_task_id=None)
    )
    await client_refs.forget(session, ClientRefEntity.draft_task, task_ids)
    await session.execute(
        update(DraftTask).where(col(DraftTask.plan_id).in_(plan_ids)).values(parent_id=None)
    )
    await detach_children(session, DraftTask, task_ids)
    await session.execute(delete(DraftTask).where(col(DraftTask.plan_id).in_(plan_ids)))
    await client_refs.forget(session, ClientRefEntity.draft_plan, plan_ids)
