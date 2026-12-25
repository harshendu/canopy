from collections.abc import Mapping
from typing import Any

from fastapi import APIRouter, HTTPException, status
from sqlmodel import col, select

from app.api.deps import (
    ContributorWriter,
    CurrentUser,
    Impersonator,
    SessionDep,
    TokenScopeDep,
    current_engineer,
    is_planner,
)
from app.core.db import get_named
from app.core.events import publish
from app.models.architecture import ArchitectureDecision
from app.models.base import ActorKind, Delegation, TaskType, TokenScope
from app.models.project import Project, Task, TaskStatusHistory
from app.models.spec import Spec
from app.models.team import Engineer
from app.models.user import User
from app.schemas.entities import (
    TaskCreate,
    TaskExternalLinksRead,
    TaskMoveRequest,
    TaskMoveResponse,
    TaskRead,
    TaskStatusHistoryRead,
    TaskUpdate,
)
from app.services import gates as gate_service
from app.services import work_service
from app.services.access import (
    ensure_project_editable,
    ensure_project_planner,
    ensure_task_planner,
    project_can_edit,
)
from app.services.cascade import delete_task_cascade
from app.services.features import feature_enabled
from app.services.links import collect_task_links, external_urls
from app.services.metadata import normalize_tags
from app.services.wbs import INVALID_PARENT, parent_problem
from app.services.workflow import TrackingError, initialise_native_task
from app.services.workflow import move_task as workflow_move

router = APIRouter()


@router.get("", response_model=list[TaskRead])
async def list_tasks(
    session: SessionDep, _: CurrentUser, project_id: int | None = None
) -> list[Task]:
    stmt = select(Task)
    if project_id is not None:
        stmt = stmt.where(Task.project_id == project_id)
    result = await session.execute(stmt.order_by(col(Task.id)))
    return list(result.scalars().all())


def actor_name(user: User) -> str:
    """How a person appears in status history (`TaskStatusHistory.author`)."""
    return user.full_name or user.email


def actor_kind_of(scope: TokenScope) -> str:
    """How a caller appears in status history and work events: `agent` for an agent-scope
    token (it acts for the person who issued it), else `human`."""
    return ActorKind.agent.value if scope == TokenScope.agent else ActorKind.human.value


def _tracking_http_error(exc: TrackingError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail())


async def _check_parent(session: SessionDep, parent_id: int, task_id: int | None = None) -> None:
    """422 `invalid_parent` unless `parent_id` can be the task's parent (`services/wbs.py`)."""
    problem = await parent_problem(session, parent_id, task_id)
    if problem is not None:
        raise HTTPException(
            status_code=422,
            detail={"code": INVALID_PARENT, "message": problem, "field": "parent_id"},
        )


# The ids a task body may name besides its project, parent and decision (each has its own check).
_NAMED: tuple[tuple[str, type[Any], str, str], ...] = (
    ("spec_id", Spec, "invalid_spec", "Spec"),
    ("assignee_engineer_id", Engineer, "invalid_engineer", "Engineer"),
)


def _missing(code: str, what: str, value: int, field: str) -> HTTPException:
    return HTTPException(
        status_code=422,
        detail={"code": code, "message": f"{what} {value} does not exist.", "field": field},
    )


async def _check_named(
    session: SessionDep, data: Mapping[str, Any], task: Task | None = None
) -> None:
    """422 unless the spec and engineer `data` names exist. A value `task` holds already is
    not judged, so sending it back unchanged stays possible."""
    for field, model, code, what in _NAMED:
        value = data.get(field)
        if value is None or (task is not None and value == getattr(task, field)):
            continue
        if await get_named(session, model, value) is None:
            raise _missing(code, what, value, field)


async def _check_reach(
    session: SessionDep, user: User, data: Mapping[str, Any], project_id: int
) -> None:
    """A project's owner without a planner's role plans that project alone: a parent or a spec
    of another project takes the right to plan that one too."""
    if is_planner(user):
        return
    parent = await session.get(Task, data["parent_id"]) if data.get("parent_id") else None
    spec = await session.get(Spec, data["spec_id"]) if data.get("spec_id") else None
    for named in (parent, spec):
        if named is not None and named.project_id != project_id:
            await ensure_project_planner(session, user, named.project_id)


@router.post("", response_model=TaskRead, status_code=status.HTTP_201_CREATED)
async def create_task(session: SessionDep, user: ContributorWriter, payload: TaskCreate) -> Task:
    if await get_named(session, Project, payload.project_id) is None:
        raise _missing("invalid_project", "Project", payload.project_id, "project_id")
    await ensure_project_planner(session, user, payload.project_id)
    if payload.parent_id is not None:
        await _check_parent(session, payload.parent_id)
    data = payload.model_dump(exclude={"status"})
    await _check_named(session, data)
    await _check_reach(session, user, data, payload.project_id)
    data["tags"] = normalize_tags(data.get("tags") or [])
    task = Task(**data)
    session.add(task)
    await session.flush()
    try:
        # Its key and its first status (a workflow column, else the first `todo` column) —
        # recorded as a transition like every status write.
        await initialise_native_task(
            session,
            task,
            status=payload.status,
            native_enabled=await feature_enabled(session, "tracking.native"),
            author=actor_name(user),
        )
    except TrackingError as exc:
        await session.rollback()
        raise _tracking_http_error(exc) from exc
    await session.commit()
    await session.refresh(task)
    await publish({"type": "board", "project_id": task.project_id, "task_id": task.id})
    return task


@router.get("/{task_id}", response_model=TaskRead)
async def get_task(session: SessionDep, _: CurrentUser, task_id: int) -> Task:
    task = await session.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    return task


@router.get("/{task_id}/links", response_model=TaskExternalLinksRead)
async def get_task_links(
    session: SessionDep, user: CurrentUser, impersonator: Impersonator, task_id: int
) -> TaskExternalLinksRead:
    """A task's external resource links: its Jira issue, the GitHub PRs implementing it, and the
    design docs (GitHub/Drive) scoped to it. Canopy links out; it never stores the resources."""
    task = await session.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    # an impersonating admin never sees the impersonated person's personal docs
    return await collect_task_links(session, task_id, None if impersonator else user)


@router.get("/{task_id}/history", response_model=list[TaskStatusHistoryRead])
async def get_task_history(
    session: SessionDep, _: CurrentUser, task_id: int
) -> list[TaskStatusHistory]:
    result = await session.execute(
        select(TaskStatusHistory)
        .where(TaskStatusHistory.task_id == task_id)
        .order_by(col(TaskStatusHistory.changed_at))
    )
    return list(result.scalars().all())


@router.patch("/{task_id}", response_model=TaskRead)
async def update_task(
    session: SessionDep, user: ContributorWriter, task_id: int, payload: TaskUpdate
) -> Task:
    task = await session.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    # Who may plan the project edits its tasks; an engineer who may not, only their own.
    await ensure_project_editable(session, user, task.project_id)
    project = await session.get(Project, task.project_id)
    planner = project is not None and await project_can_edit(session, user, project)
    if not planner:
        engineer = await current_engineer(session, user)
        if engineer is None or task.assignee_engineer_id != engineer.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Engineers may only edit tasks assigned to them",
            )
    data = payload.model_dump(exclude_unset=True)
    if "tags" in data and data["tags"] is not None:
        data["tags"] = normalize_tags(data["tags"])
    if data.get("implements_adr_id") is not None:
        # A task implements a decision of its own project (the traceability ledger joins them).
        adr = await get_named(session, ArchitectureDecision, data["implements_adr_id"])
        if adr is None or adr.project_id != task.project_id:
            raise HTTPException(
                status_code=422,
                detail={"code": "adr_not_in_project",
                        "message": "A task implements a decision of its own project"},
            )
    parent_id = data.get("parent_id")
    if parent_id is not None and parent_id != task.parent_id:
        await _check_parent(session, parent_id, task_id)
    await _check_named(session, data, task)
    if planner:
        await _check_reach(
            session, user,
            {k: v for k, v in data.items() if v != getattr(task, k)}, task.project_id)
    for field, value in data.items():
        setattr(task, field, value)
    await session.commit()
    await session.refresh(task)
    return task


async def _own_card_rules(
    session: SessionDep, user: User, task: Task, payload: TaskMoveRequest
) -> int | None:
    """Without planning rights on the project, a contributor moves their own cards, or pulls an
    unassigned one into another column (which assigns it to them — reordering it alone does
    not). Returns the engineer to assign on a pull."""
    engineer = await current_engineer(session, user)
    if engineer is None or engineer.id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Link your login to an engineer profile to move cards",
        )
    if task.assignee_engineer_id == engineer.id:
        return None
    if task.assignee_engineer_id is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Engineers may only move their own cards or pull an unassigned one",
        )
    changing = payload.to_status is not None and payload.to_status.strip().casefold() != (
        task.status or ""
    ).casefold()
    if not changing:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Pull an unassigned card by moving it to another column; reordering it "
            "doesn't take it",
        )
    return engineer.id  # pulling unassigned work assigns it to you


@router.post("/{task_id}/move", response_model=TaskMoveResponse)
async def move_task(
    session: SessionDep,
    user: ContributorWriter,
    scope: TokenScopeDep,
    task_id: int,
    payload: TaskMoveRequest,
) -> TaskMoveResponse:
    """Move a card on the board: change its status (canopy-owned tasks only — a mirrored task's
    status belongs to its tracker: 409 `status_externally_owned`) and/or its place in the
    column. The one status write path for people and agents: every change is recorded in the
    task's history. Who may plan the project moves any card in it; an engineer moves their
    own cards, or pulls an unassigned one (which assigns it to them). WIP limits warn or block
    per the workflow's enforcement."""
    task = await session.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    if task.type == TaskType.summary:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "not_a_card", "message": "Summary tasks (phases) are not cards"},
        )
    pull_for: int | None = None
    project = await session.get(Project, task.project_id)
    planner_ok = project is not None and await project_can_edit(session, user, project)
    # Agent work (docs/AGENT_EXECUTION.md §9.2): a delegated card's status moves through the
    # queue for agents, and a person's move is checked (warnings) and ends any running claim.
    status_change = payload.to_status is not None and (
        payload.to_status.strip().casefold() != (task.status or "").casefold()
    )
    agent_work = (
        status_change
        and task.delegation == Delegation.agent.value
        and await feature_enabled(session, "ai.work_queue")
    )
    if agent_work and scope == TokenScope.agent:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "use_work_claim",
                "message": "This task is delegated to agents: claim it (claim_work) and hand "
                "off with submit_work — the queue moves it",
            },
        )
    if not planner_ok:
        # Engineer rules — also for a planner outside this project (their own cards still move).
        try:
            pull_for = await _own_card_rules(session, user, task, payload)
        except HTTPException:
            if is_planner(user):
                await ensure_project_editable(session, user, task.project_id)  # says why
            raise
    caller: work_service.Caller | None = None
    policy_warnings: list[str] = []
    previous = task.status
    if agent_work and payload.to_status is not None:
        caller = await work_service.caller_for(session, user, None, is_agent=False)
        try:
            policy_warnings = await work_service.check_person_move(
                session, task, caller, payload.to_status,
                override_reason=payload.override_reason, may_override=planner_ok,
            )
        except work_service.WorkError as exc:
            await session.rollback()
            raise HTTPException(status_code=exc.status_code, detail=exc.detail()) from exc
    try:
        outcome = await workflow_move(
            session,
            task,
            to_status=payload.to_status,
            after_task_id=payload.after_task_id,
            before_task_id=payload.before_task_id,
            position=payload.position,
            expected_status=payload.expected_status,
            author=actor_name(user),
            native_enabled=await feature_enabled(session, "tracking.native"),
            actor_kind=actor_kind_of(scope),
        )
    except TrackingError as exc:
        await session.rollback()
        if exc.code == "status_externally_owned":
            urls = await external_urls(session, [task_id])
            exc.extra["url"] = urls.get(task_id)
        raise _tracking_http_error(exc) from exc
    if pull_for is not None:
        task.assignee_engineer_id = pull_for
    if outcome.changed and await feature_enabled(session, "ai.work_queue"):
        noted = await gate_service.note_own_move(
            session, task,
            caller or await work_service.caller_for(
                session, user, None, is_agent=scope == TokenScope.agent),
            previous,
        )
        if noted is not None:
            policy_warnings.append(noted)
    if caller is not None and outcome.changed:
        await work_service.on_person_move(session, task, caller)
    await session.commit()
    await session.refresh(task)
    await publish({"type": "board", "project_id": task.project_id, "task_id": task.id})
    if caller is not None:
        await work_service.notify(task.project_id, task.id)
    return TaskMoveResponse(
        task=TaskRead.model_validate(task),
        changed=outcome.changed,
        warnings=[*outcome.warnings, *policy_warnings],
    )


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task(session: SessionDep, user: ContributorWriter, task_id: int) -> None:
    await ensure_task_planner(session, user, task_id)
    # Clear FK-referencing rows first (deps, history, blockers, allocations, PR/scenario refs)
    # and promote children — a bare delete 500s on Postgres/MySQL for any linked task.
    await delete_task_cascade(session, task_id)
    await session.commit()
