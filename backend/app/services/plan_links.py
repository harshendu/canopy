"""What a finalised plan's work is linked to (docs/LEARNING_SUITE.md §5.3).

Finalising a plan makes tasks (native) or tracker items that a sync brings back as tasks
(mirrored). Either way, once a draft task has its task, `link_plan` makes the same links:

- **the story** a draft task delivers gets the task as its `task_id` (and remembers the draft
  task that became it), unless another live task already delivers the story — then a note says
  so and nothing is overwritten; a story whose task was cancelled takes the new one;
- **the spec**: the task implements its story's spec, or — a task that delivers no story — the
  feature's only live spec (with `planning.lifecycle` on, as C2 did), never replacing one it has;
- **the dependencies** between draft tasks become `Dependency` rows between their tasks
  (canopy's own, never a tracker's links): made once, their type and lag kept up to date, and
  skipped with a note when one would close a cycle in the project's schedule;
- **the profile** of a draft task becomes its task's `DevProfile`, written as the person who
  finalised (with every check of `dev_profile_service.write`, so their rights as they are
  now), only while the learning suite is connected; a refusal is a note, never a failed
  finalise;
- **delegate**: the leaf tasks are marked for agents (`work_service.set_delegation`), as that
  person — only while the `ai.work_queue` gate is on, and only where the person may still
  delegate the task as the delegation route lets them (an active contributor who is a planner
  who may edit the project, or the task's assignee).

The profile and the delegation are a person's acts. At a finalise the person is there; the
reconciliation acts for them later, so it names in `acting` the draft tasks still as they
approved them (`draft_sync.reconcile_synced_plans`). The feature's epic stays
`lifecycle_service.link_finalised_plan`'s. Nothing here commits.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.models.base import (
    DependencyType,
    DevProfileScope,
    SpecStatus,
    StatusCategory,
    TaskType,
    UserRole,
    utcnow,
)
from app.models.draft import DraftDependency, DraftPlan, DraftTask
from app.models.project import Dependency, Project, Task
from app.models.spec import Spec, SpecStory
from app.models.user import User
from app.services import dev_profile_service, drafts, learning_suite, work_service
from app.services.access import project_can_edit
from app.services.features import feature_enabled
from app.services.work_service import Caller, WorkError

logger = logging.getLogger(__name__)

NOTES_LIMIT = 20  # a long plan's notes are summarised past this many


@dataclass
class LinkReport:
    """What linking a plan's tasks did, for the finalise result and the reconciliation's log."""

    stories: list[str] = field(default_factory=list)  # "S-2 → PAY-41"
    specs: int = 0  # tasks given a spec
    dependencies: int = 0  # dependencies made
    dependencies_updated: int = 0  # type or lag brought up to date
    profiles: int = 0  # task profiles written
    # Each profile written: {"task_id", "task_key", "profile"} (the task's profile after it).
    applied_profiles: list[dict[str, Any]] = field(default_factory=list)
    delegated: int = 0  # tasks marked for agents
    linked: int = 0  # draft tasks newly matched to a task (the reconciliation)
    notes: list[str] = field(default_factory=list)
    project_ids: set[int] = field(default_factory=set)

    def note(self, text: str) -> None:
        if len(self.notes) < NOTES_LIMIT:
            self.notes.append(text)
        elif len(self.notes) == NOTES_LIMIT:
            self.notes.append("…and more.")

    def merge(self, other: LinkReport) -> None:
        self.stories += other.stories
        self.specs += other.specs
        self.dependencies += other.dependencies
        self.dependencies_updated += other.dependencies_updated
        self.profiles += other.profiles
        self.applied_profiles += other.applied_profiles
        self.delegated += other.delegated
        self.linked += other.linked
        for text in other.notes:
            self.note(text)
        self.project_ids |= other.project_ids


def _name(task: Task) -> str:
    return task.key or task.name


def _cancelled(task: Task) -> bool:
    from app.services.workflow import category_of_task

    return category_of_task(task) == StatusCategory.cancelled.value


async def caller_of(session: AsyncSession, user_id: int | None) -> Caller | None:
    """The person a plan was finalised by, as a caller (their own session, not an agent's)."""
    if user_id is None:
        return None
    user = await session.get(User, user_id)
    if user is None or not user.is_active:
        return None
    return await work_service.caller_for(session, user, None, is_agent=False)


async def _feature_spec(session: AsyncSession, plan: DraftPlan) -> int | None:
    """The feature's only live spec, for the tasks that deliver no story (C2's rule)."""
    if plan.feature_id is None:
        return None
    from app.services import lifecycle_service

    if not await lifecycle_service.gate_on(session):
        return None
    ids = (await session.execute(
        select(Spec.id).where(Spec.feature_id == plan.feature_id,
                              col(Spec.status) != SpecStatus.archived.value)
    )).scalars().all()
    return int(ids[0]) if len(ids) == 1 and ids[0] is not None else None


async def _project_edges(session: AsyncSession, project_id: int) -> list[Dependency]:
    """Every dependency whose ends lie in the project (a cross-project hand-off counts too: it
    is part of the schedule a cycle would break)."""
    in_project = select(Task.id).where(Task.project_id == project_id)
    rows = await session.execute(
        select(Dependency).where(or_(col(Dependency.predecessor_id).in_(in_project),
                                     col(Dependency.successor_id).in_(in_project)))
    )
    return list(rows.scalars().all())


async def link_plan(
    session: AsyncSession,
    plan: DraftPlan,
    task_for: dict[int, int],
    *,
    person: Caller | None,
    delegate: bool,
    only: Iterable[int] | None = None,
    acting: Iterable[int] | None = None,
) -> LinkReport:
    """Link the tasks `task_for` maps draft task ids to (see the module docstring). `only`
    limits the stories, specs, profiles and delegation to those draft tasks, and the
    dependencies to those touching one (the reconciliation links what a sync just brought;
    what it linked before, and a person may have changed since, stays as it is). `acting`
    limits the person's acts (the profiles, the delegation) further: None when the person is
    finalising now."""
    report = LinkReport(project_ids={plan.project_id})
    if not task_for:
        return report
    fresh = set(task_for) if only is None else set(only) & set(task_for)
    theirs = fresh if acting is None else fresh & set(acting)
    drafts_by_id = {
        d.id: d for d in (await session.execute(
            select(DraftTask).where(DraftTask.plan_id == plan.id)
        )).scalars().all()
    }
    tasks = {
        t.id: t for t in (await session.execute(
            select(Task).where(col(Task.id).in_(sorted(set(task_for.values()))))
        )).scalars().all()
    }
    await _link_stories(session, plan, task_for, fresh, drafts_by_id, tasks, report)
    await _link_dependencies(session, plan, task_for, fresh, report)
    await _write_profiles(session, task_for, theirs, drafts_by_id, tasks, person, report)
    if delegate:
        await _delegate(session, plan, task_for, theirs, tasks, person, report)
    return report


async def _link_stories(
    session: AsyncSession, plan: DraftPlan, task_for: dict[int, int], fresh: set[int],
    drafts_by_id: dict[int | None, DraftTask], tasks: dict[int | None, Task],
    report: LinkReport,
) -> None:
    story_ids = sorted({
        d.story_id for i in fresh if (d := drafts_by_id.get(i)) is not None and d.story_id
    })
    stories = {
        s.id: s for s in (await session.execute(
            select(SpecStory).where(col(SpecStory.id).in_(story_ids))
        )).scalars().all()
    } if story_ids else {}
    holders = {
        t.id: t for t in (await session.execute(
            select(Task).where(col(Task.id).in_(sorted(
                {s.task_id for s in stories.values() if s.task_id is not None})))
        )).scalars().all()
    } if stories else {}
    default_spec = await _feature_spec(session, plan)
    for draft_id in sorted(fresh):
        draft = drafts_by_id.get(draft_id)
        task = tasks.get(task_for[draft_id])
        if draft is None or task is None or task.type == TaskType.summary:
            continue
        story = stories.get(draft.story_id) if draft.story_id is not None else None
        if story is not None:
            holder = holders.get(story.task_id) if story.task_id not in (None, task.id) else None
            if holder is not None and not _cancelled(holder):
                report.note(f"{story.ref} is already delivered by {_name(holder)}: "
                            f"{_name(task)} was not linked to it.")
                story = None
            elif task.spec_id is not None and task.spec_id != story.spec_id:
                report.note(f"{_name(task)} implements another spec: it was not linked to "
                            f"{story.ref}.")
                continue
            else:
                if story.task_id != task.id:
                    story.task_id = task.id
                    story.updated_at = utcnow()
                    report.stories.append(f"{story.ref} → {_name(task)}")
                story.draft_task_id = draft_id
        spec_id = story.spec_id if story is not None else default_spec
        if spec_id is not None and task.spec_id is None:
            task.spec_id = spec_id
            report.specs += 1


async def _link_dependencies(
    session: AsyncSession, plan: DraftPlan, task_for: dict[int, int], fresh: set[int],
    report: LinkReport,
) -> None:
    wanted = [
        d for d in await drafts.plan_dependencies(session, plan.id or 0)
        if d.predecessor_id in task_for and d.successor_id in task_for
        and (d.predecessor_id in fresh or d.successor_id in fresh)
    ]
    if not wanted:
        return
    edges = await _project_edges(session, plan.project_id)
    existing = {(e.predecessor_id, e.successor_id): e for e in edges}
    pairs = [(e.predecessor_id, e.successor_id) for e in edges]
    for draft_dep in wanted:
        pred, succ = task_for[draft_dep.predecessor_id], task_for[draft_dep.successor_id]
        kind = DependencyType(draft_dep.type)
        row = existing.get((pred, succ))
        if row is not None:
            if row.type != kind or row.lag != draft_dep.lag:
                row.type, row.lag = kind, draft_dep.lag
                report.dependencies_updated += 1
            continue
        if pred == succ or drafts.would_cycle(pairs, pred, succ):
            report.note(f"The dependency {_dep_label(draft_dep)} would close a cycle in the "
                        "schedule: it was not made.")
            continue
        row = Dependency(predecessor_id=pred, successor_id=succ, type=kind, lag=draft_dep.lag)
        session.add(row)
        existing[(pred, succ)] = row
        pairs.append((pred, succ))
        report.dependencies += 1
    await session.flush()


def _dep_label(dep: DraftDependency) -> str:
    return f"draft task {dep.predecessor_id} → {dep.successor_id} ({dep.type})"


async def _write_profiles(
    session: AsyncSession, task_for: dict[int, int], fresh: set[int],
    drafts_by_id: dict[int | None, DraftTask], tasks: dict[int | None, Task],
    person: Caller | None, report: LinkReport,
) -> None:
    with_profile = [i for i in sorted(fresh)
                    if (d := drafts_by_id.get(i)) is not None and d.profile]
    if not with_profile:
        return
    if not await learning_suite.is_connected(session):
        report.note(f"{len(with_profile)} draft task profile(s) not applied: the learning suite "
                    "is not connected.")
        return
    if person is None:
        report.note(f"{len(with_profile)} draft task profile(s) not applied: the person who "
                    "finalised the plan is no longer active.")
        return
    for draft_id in with_profile:
        draft = drafts_by_id[draft_id]
        task = tasks.get(task_for[draft_id])
        if task is None or task.id is None:
            continue
        try:
            target = await dev_profile_service.target_for(
                session, DevProfileScope.task.value, task.id)
            row = await dev_profile_service.write(
                session, target, dict(draft.profile or {}), person)
        except learning_suite.SuiteError as exc:
            report.note(f"{_name(task)}'s profile was not applied: {exc.message}")
            continue
        report.profiles += 1
        report.applied_profiles.append({
            "task_id": task.id, "task_key": task.key,
            "profile": row.as_profile() if row is not None else {},
        })


async def _delegate(
    session: AsyncSession, plan: DraftPlan, task_for: dict[int, int], fresh: set[int],
    tasks: dict[int | None, Task], person: Caller | None, report: LinkReport,
) -> None:
    """Mark the leaf tasks for agents as `person`, with the delegation route's own rules as
    they are now: the `ai.work_queue` gate, and a contributor who is a planner who may edit the
    project or the task's assignee."""
    leaves = [
        task for draft_id in sorted(fresh)
        if (task := tasks.get(task_for[draft_id])) is not None and task.type == TaskType.task
        and task.delegation is None and not _cancelled(task)
    ]
    if not leaves:
        return
    if not await feature_enabled(session, "ai.work_queue"):
        report.note(f"{len(leaves)} task(s) not delegated: the agent work queue "
                    "(ai.work_queue) is switched off.")
        return
    if person is None:
        report.note(f"{len(leaves)} task(s) not delegated: the person who finalised the plan "
                    "is no longer active.")
        return
    contributor = UserRole(person.user.role) in dev_profile_service.CONTRIBUTOR_ROLES
    project = await session.get(Project, plan.project_id)
    planner = contributor and project is not None and await project_can_edit(
        session, person.user, project)
    refused: list[Task] = []
    for task in leaves:
        assignee = (contributor and person.engineer_id is not None
                    and task.assignee_engineer_id == person.engineer_id)
        if not (planner or assignee):
            refused.append(task)
            continue
        try:
            await work_service.set_delegation(session, task, person, "agent")
        except WorkError as exc:
            report.note(f"{_name(task)} was not delegated: {exc.message}")
            continue
        report.delegated += 1
    if refused:
        report.note(f"{len(refused)} task(s) not delegated ({', '.join(map(_name, refused[:5]))}"
                    f"{', …' if len(refused) > 5 else ''}): the person who finalised the plan "
                    "may no longer delegate them — a planner who may edit the project, or a "
                    "task's assignee, can.")
