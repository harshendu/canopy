"""The reviews and checks a person can take (USER_FLOWS §AE2): work ready now on a task assigned
to someone else, at a column whose "Who may claim" admits them.

It judges each task as a claim does (`work_service.judge`), so nothing is listed that a claim
would refuse; the caller's own claim limit is the route's to ask (`at_claim_limit`). The facts are
read for a project's tasks together, never one query per task. A planner may claim more than this
lists: only what a column's setting opens is offered.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.models.base import AgentIntake, ArtifactKind, Delegation, TaskType, utcnow
from app.models.policy import StagePolicy
from app.models.project import Project, Task, TaskStatusHistory
from app.models.work import TaskArtifact
from app.services import flow, policy_service, review_criteria, work_queue, work_service
from app.services.access import engineer_ids_for_user
from app.services.stage_policy import StageDef
from app.services.work_service import Caller
from app.services.workflow import category_of_task


@dataclass
class AvailableWork:
    task_id: int
    key: str | None
    name: str
    project_id: int
    project_key: str
    project_name: str
    status: str | None
    stage: str
    role: str
    hands_off: str
    named: bool
    built_by: str | None = None
    waiting_since: datetime | None = None


async def available(
    session: AsyncSession, caller: Caller, *, now: datetime | None = None
) -> list[AvailableWork]:
    """What the caller can take: the columns that name them first, then the projects they have
    open tasks in, then what has waited longest."""
    now = now or utcnow()
    engineers = await engineer_ids_for_user(session, caller.user)
    if not engineers or not await _any_column_widened(session):
        return []
    found: list[AvailableWork] = []
    for project in await _projects(session, caller, engineers):
        found += await _in_project(session, caller, project, engineers, now)
    # Nobody checks their own work, whoever it is assigned to now.
    handoffs = (await session.execute(
        select(TaskArtifact.task_id, TaskArtifact.author_user_id)
        .where(TaskArtifact.kind == ArtifactKind.handoff.value,
               col(TaskArtifact.task_id).in_([w.task_id for w in found]))
        .order_by(col(TaskArtifact.id))
    )).all() if found else []
    own = {task_id for task_id, author in handoffs if author == caller.user_id}
    found = [w for w in found if w.task_id not in own]
    if not found:
        return []
    ids = [w.task_id for w in found]
    built_by = {task_id: author for task_id, author in handoffs if author is not None}
    names = await review_criteria.names_of(session, set(built_by.values()))
    since: dict[int, datetime] = {}
    for task_id, at in (await session.execute(
        select(TaskStatusHistory.task_id, func.max(TaskStatusHistory.changed_at))
        .where(col(TaskStatusHistory.task_id).in_(ids))
        .group_by(col(TaskStatusHistory.task_id))
    )).all():
        since[task_id] = at
    for work in found:
        author = built_by.get(work.task_id)
        work.built_by = names[author] if author is not None else None
        work.waiting_since = since.get(work.task_id)
    familiar = {
        t.project_id for t in (await session.execute(
            select(Task).where(col(Task.assignee_engineer_id).in_(engineers),
                               Task.type != TaskType.summary)
        )).scalars().all() if category_of_task(t) not in (flow.DONE, flow.CANCELLED)
    }
    return sorted(found, key=lambda w: (
        not w.named, w.project_id not in familiar, w.waiting_since or now, w.task_id))


async def at_claim_limit(session: AsyncSession, caller: Caller) -> bool:
    """Whether a claim of anything new would be refused `claim_limit`, counted as it counts."""
    held = await work_service.active_claims_of(session, caller)
    return len(held) >= work_service.claim_limit(caller)


async def _any_column_widened(session: AsyncSession) -> bool:
    """Whether any column anywhere has the setting: most workspaces answer here."""
    rows = await session.execute(select(StagePolicy.claimants))
    return any(rows.scalars())


async def _projects(session: AsyncSession, caller: Caller, engineers: set[int]) -> list[Project]:
    """The projects taking agent work, in the token's scope, with a delegated task assigned to
    someone else."""
    others = select(Task.project_id).where(
        Task.delegation == Delegation.agent.value, Task.type != TaskType.summary,
        col(Task.assignee_engineer_id).is_not(None),
        col(Task.assignee_engineer_id).not_in(engineers))
    stmt = select(Project).where(
        col(Project.archived).is_(False), Project.agent_intake == AgentIntake.on.value,
        col(Project.id).in_(others)).order_by(col(Project.id))
    if caller.token is not None and caller.token.project_ids:
        stmt = stmt.where(col(Project.id).in_(list(caller.token.project_ids)))
    return list((await session.execute(stmt)).scalars().all())


async def _in_project(
    session: AsyncSession, caller: Caller, project: Project, engineers: set[int], now: datetime
) -> list[AvailableWork]:
    assert project.id is not None
    pipeline = await policy_service.resolve_pipeline(session, project)
    if not any(s.claimants is not None for s in pipeline.stages):
        return []
    facts = await work_service.caller_facts(session, caller, project)
    opened = [s for s in pipeline.stages if work_queue.claimant_admits(s.claimants, facts)]
    if not opened:
        return []
    work = await work_service.load_project_work(session, project)
    offers: list[tuple[Task, StageDef]] = []
    for task in work.tasks:
        assert task.id is not None
        if task.assignee_engineer_id is None or task.assignee_engineer_id in engineers:
            continue
        for stage in opened:
            verdict = work_service.judge(work, task.id, str(stage.worked_by), facts, None, now)
            if verdict.ready and verdict.stage == stage.status_name:
                offers.append((task, stage))
    # Then the stage's checks, read for every task left at once.
    contexts = await policy_service.evaluation_contexts(
        session, [task for task, _ in offers], work.pipeline, actor="agent",
        current=caller.actor_fact())
    return [
        AvailableWork(
            task_id=task.id, key=task.key, name=task.name, project_id=project.id,
            project_key=project.key, project_name=project.name, status=task.status,
            stage=stage.status_name, role=str(stage.worked_by), hands_off=stage.hands_off,
            named=stage.claimants is not None and stage.claimants.also == "engineers",
        )
        for task, stage in offers
        if task.id is not None and work_service.judge(
            work, task.id, str(stage.worked_by), facts, contexts[task.id], now).ready
    ]
