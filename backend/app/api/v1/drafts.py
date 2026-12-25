"""Draft plans: stage a proposed plan, review it, then finalise it into real work.

Drafts live apart from the live schedule (the Gantt/CPM/board never see them). Finalising
(`/finalize`) creates canopy tasks in a native project, or writes ticket **content** to the
project's tracker (summary/description/story points) — never status — in a mirrored one; the
next sync pulls the new items back as canopy tasks. Writes are by who may plan the project (its
owner included); finalising is human-only.

C3 (docs/LEARNING_SUITE.md §5.3): a draft task delivers a story of the project's specs and
carries the profile of the task it becomes; draft tasks depend on each other; finalising links
the tasks to their stories and specs, makes the dependencies, applies the profiles and, when
asked (gate `ai.work_queue`), delegates the leaf tasks and opens the intake. The creates take
a `client_ref`, so a create sent twice makes one record. A draft task's profile shows only
while the learning suite is connected (standalone, canopy shows nothing of the suite's). A
change to a draft task after a mirrored plan's finalise withdraws the person's approval of it
(`drafts.approve`), so the reconciliation does not act for them on it.
"""

from fastapi import APIRouter, HTTPException, Response, status
from sqlmodel import col, select

from app.api import refs
from app.api.deps import (
    ContributorWriter,
    CurrentUser,
    DraftFinaliseHuman,
    SessionDep,
    require_feature,
)
from app.api.v1.work import CallerDep
from app.core.events import publish
from app.models.base import ClientRefEntity
from app.models.doc import DocReference
from app.models.draft import DraftDependency, DraftPlan, DraftTask
from app.models.project import Project, Task
from app.models.spec import SpecStory
from app.models.user import User
from app.schemas.entities import (
    CLIENT_REF_FIELDS,
    DraftDependencyCreate,
    DraftDependencyRead,
    DraftFinalizeRequest,
    DraftFinalizeResult,
    DraftPlanCreate,
    DraftPlanDetail,
    DraftPlanRead,
    DraftPlanStory,
    DraftPlanUpdate,
    DraftRecordPushRequest,
    DraftRecordPushResult,
    DraftTaskCreate,
    DraftTaskRead,
    DraftTaskUpdate,
)
from app.services import (
    client_refs,
    draft_sync,
    drafts,
    learning_suite,
    lifecycle_service,
    tracker_sync,
)
from app.services.access import ensure_project_planner, project_can_govern

router = APIRouter()


def _http(exc: drafts.DraftError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail())


async def _get_plan(session: SessionDep, plan_id: int) -> DraftPlan:
    plan = await session.get(DraftPlan, plan_id)
    if plan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Draft plan not found")
    return plan


async def _task_read(session: SessionDep, task: DraftTask, *, existing: bool = False
                     ) -> DraftTaskRead:
    read = DraftTaskRead.model_validate(task)
    if not await learning_suite.is_connected(session):
        read.profile = None
    if task.story_id is not None:
        story = await session.get(SpecStory, task.story_id)
        read.story_ref = story.ref if story is not None else None
    if task.task_id is not None:
        made = await session.get(Task, task.task_id)
        read.task_key = made.key if made is not None else None
    read.existing = existing
    return read


@router.get("/projects/{project_id}/draft-plans", response_model=list[DraftPlanRead])
async def list_draft_plans(
    session: SessionDep, _: CurrentUser, project_id: int
) -> list[DraftPlan]:
    rows = await session.execute(
        select(DraftPlan)
        .where(DraftPlan.project_id == project_id)
        .order_by(col(DraftPlan.id).desc())
    )
    return list(rows.scalars().all())


async def _check_feature(session: SessionDep, project_id: int, feature_id: int | None) -> None:
    """A plan names a feature of its own project (docs/LEARNING_SUITE.md §4.2): finalising it
    is the feature's plan stage."""
    try:
        await lifecycle_service.check_link(session, project_id, feature_id)
    except lifecycle_service.LifecycleError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail()) from exc


async def _check_source_doc(session: SessionDep, doc_id: int | None) -> None:
    """A plan is shared work: its source must be a shared, tracked design doc (§V9)."""
    if doc_id is None:
        return
    doc = await session.get(DocReference, doc_id)
    if doc is None or doc.private_to_user_id is not None:
        raise HTTPException(
            status_code=422,  # (the starlette constant was renamed; keep the number)
            detail={"code": "invalid_source_doc",
                    "message": "The source doc must be a shared, tracked design doc."},
        )


@router.post(
    "/projects/{project_id}/draft-plans",
    response_model=DraftPlanRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_draft_plan(
    session: SessionDep, user: ContributorWriter, caller: CallerDep, project_id: int,
    payload: DraftPlanCreate, response: Response,
) -> DraftPlanRead:
    if await session.get(Project, project_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    await ensure_project_planner(session, user, project_id)
    ref_key, found = await refs.lookup(
        session, ClientRefEntity.draft_plan, payload.client_ref, payload.client_namespace,
        caller.user_id, parent=("project_id", project_id),
    )
    if found is not None:
        refs.answered(response)
        return DraftPlanRead.model_validate(found).model_copy(update={"existing": True})
    await _check_source_doc(session, payload.source_doc_id)
    await _check_feature(session, project_id, payload.feature_id)
    plan = DraftPlan(project_id=project_id, **payload.model_dump(exclude=CLIENT_REF_FIELDS))
    session.add(plan)
    await session.flush()
    client_refs.remember(session, ref_key, plan.id, caller.user_id, caller.token_id)
    winner = await refs.commit(
        session, ref_key, caller.user_id, parent=("project_id", project_id),
    )
    if winner is not None:
        refs.answered(response)
        return DraftPlanRead.model_validate(winner).model_copy(update={"existing": True})
    await session.refresh(plan)
    await publish({"type": "draft_plan", "project_id": project_id})
    return DraftPlanRead.model_validate(plan)


@router.get("/draft-plans/{plan_id}", response_model=DraftPlanDetail)
async def get_draft_plan(session: SessionDep, _: CurrentUser, plan_id: int) -> DraftPlanDetail:
    """The plan, its draft tasks (each with its story and, once finalised, its task), the
    dependencies between them, and the stories it delivers with each story's task."""
    plan = await _get_plan(session, plan_id)
    rows = (await session.execute(
        select(DraftTask)
        .where(DraftTask.plan_id == plan_id)
        .order_by(col(DraftTask.sort_order), col(DraftTask.id))
    )).scalars().all()
    story_ids = sorted({t.story_id for t in rows if t.story_id is not None})
    stories = {
        s.id: s for s in (await session.execute(
            select(SpecStory).where(col(SpecStory.id).in_(story_ids))
        )).scalars().all()
    } if story_ids else {}
    task_ids = {t.task_id for t in rows if t.task_id is not None} | {
        s.task_id for s in stories.values() if s.task_id is not None}
    keys = {
        t.id: t.key for t in (await session.execute(
            select(Task).where(col(Task.id).in_(sorted(task_ids)))
        )).scalars().all()
    } if task_ids else {}
    connected = await learning_suite.is_connected(session)
    tasks: list[DraftTaskRead] = []
    delivered: list[DraftPlanStory] = []
    for row in rows:
        read = DraftTaskRead.model_validate(row)
        if not connected:
            read.profile = None
        story = stories.get(row.story_id) if row.story_id is not None else None
        read.story_ref = story.ref if story is not None else None
        read.task_key = keys.get(row.task_id) if row.task_id is not None else None
        tasks.append(read)
        if story is not None and story.id is not None and row.id is not None:
            delivered.append(DraftPlanStory(
                story_id=story.id, ref=story.ref, title=story.title, spec_id=story.spec_id,
                draft_task_id=row.id, task_id=story.task_id,
                task_key=keys.get(story.task_id) if story.task_id is not None else None,
            ))
    dependencies = [DraftDependencyRead.model_validate(d)
                    for d in await drafts.plan_dependencies(session, plan_id)]
    return DraftPlanDetail(**DraftPlanRead.model_validate(plan).model_dump(), tasks=tasks,
                           dependencies=dependencies, stories=delivered)


@router.patch("/draft-plans/{plan_id}", response_model=DraftPlanRead)
async def update_draft_plan(
    session: SessionDep, user: ContributorWriter, plan_id: int, payload: DraftPlanUpdate
) -> DraftPlan:
    plan = await _get_plan(session, plan_id)
    await ensure_project_planner(session, user, plan.project_id)
    changes = payload.model_dump(exclude_unset=True)
    if changes.get("source_doc_id") is not None:
        await _check_source_doc(session, changes["source_doc_id"])
    if "feature_id" in changes:
        await _check_feature(session, plan.project_id, changes["feature_id"])
    for field, value in changes.items():
        setattr(plan, field, value)
    await session.commit()
    await session.refresh(plan)
    return plan


@router.delete("/draft-plans/{plan_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_draft_plan(
    session: SessionDep, user: ContributorWriter, caller: CallerDep, plan_id: int
) -> None:
    """The plan with its draft tasks and dependencies (the tasks it made stay). A plan holding
    a draft task with a person's floor is a person's to delete (403 `human_only` for an agent
    token, `drafts.check_delete`)."""
    plan = await session.get(DraftPlan, plan_id)
    if plan is None:
        return
    await ensure_project_planner(session, user, plan.project_id)
    if caller.is_agent:
        profiles = (await session.execute(
            select(DraftTask.profile).where(col(DraftTask.plan_id) == plan_id)
        )).scalars().all()
        try:
            drafts.check_delete(True, profiles)
        except drafts.DraftError as exc:
            raise _http(exc) from exc
    await drafts.delete_plans(session, [plan_id])
    await session.delete(plan)
    await session.commit()


@router.post(
    "/draft-plans/{plan_id}/tasks",
    response_model=DraftTaskRead,
    status_code=status.HTTP_201_CREATED,
)
async def add_draft_task(
    session: SessionDep, user: ContributorWriter, caller: CallerDep, plan_id: int,
    payload: DraftTaskCreate, response: Response,
) -> DraftTaskRead:
    plan = await _get_plan(session, plan_id)
    await ensure_project_planner(session, user, plan.project_id)
    ref_key, found = await refs.lookup(
        session, ClientRefEntity.draft_task, payload.client_ref, payload.client_namespace,
        caller.user_id, parent=("plan_id", plan_id),
    )
    if found is not None:
        refs.answered(response)
        return await _task_read(session, found, existing=True)
    try:
        drafts.check_floor(caller.is_agent, None, payload.profile)
        await drafts.check_story(session, plan, payload.story_id)
        await drafts.check_parent(session, plan_id, payload.parent_id)
        await drafts.check_profile(session, payload.profile)
    except drafts.DraftError as exc:
        raise _http(exc) from exc
    task = DraftTask(plan_id=plan_id, **payload.model_dump(exclude=CLIENT_REF_FIELDS))
    session.add(task)
    await session.flush()
    client_refs.remember(session, ref_key, task.id, caller.user_id, caller.token_id)
    winner = await refs.commit(
        session, ref_key, caller.user_id, parent=("plan_id", plan_id),
    )
    if winner is not None:
        refs.answered(response)
        return await _task_read(session, winner, existing=True)
    await session.refresh(task)
    return await _task_read(session, task)


@router.patch("/draft-tasks/{task_id}", response_model=DraftTaskRead)
async def update_draft_task(
    session: SessionDep, user: ContributorWriter, caller: CallerDep, task_id: int,
    payload: DraftTaskUpdate,
) -> DraftTaskRead:
    """A draft task's fields; `profile` replaces its profile (null takes it away). Its floor
    (`minimum`, `required`) is a person's: an agent token that sets or clears it gets 403
    `human_only`."""
    task = await session.get(DraftTask, task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Draft task not found")
    plan = await _get_plan(session, task.plan_id)
    await ensure_project_planner(session, user, plan.project_id)
    changes = payload.model_dump(exclude_unset=True)
    try:
        if "profile" in changes:
            drafts.check_floor(caller.is_agent, task.profile, changes["profile"])
        if changes.get("parent_id") is not None:
            await drafts.check_parent(
                session, task.plan_id, changes["parent_id"], draft_task_id=task.id
            )
        if changes.get("story_id") is not None:
            await drafts.check_story(session, plan, changes["story_id"], draft_task_id=task.id)
        if changes.get("profile") is not None:
            await drafts.check_profile(session, changes["profile"], task.profile)
    except drafts.DraftError as exc:
        raise _http(exc) from exc
    for field, value in changes.items():
        setattr(task, field, value)
    if changes:  # no longer as a person approved it at a finalise
        drafts.withdraw_approval(task)
    await session.commit()
    await session.refresh(task)
    return await _task_read(session, task)


@router.delete("/draft-tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_draft_task(
    session: SessionDep, user: ContributorWriter, caller: CallerDep, task_id: int
) -> None:
    """The draft task with its dependencies; its children move up to its parent. A draft task
    with a person's floor (`minimum`, `required`) is a person's to delete: an agent token gets
    403 `human_only` (`drafts.check_delete`)."""
    task = await session.get(DraftTask, task_id)
    if task is None:
        return
    plan = await _get_plan(session, task.plan_id)
    await ensure_project_planner(session, user, plan.project_id)
    try:
        drafts.check_delete(caller.is_agent, [task.profile])
    except drafts.DraftError as exc:
        raise _http(exc) from exc
    await drafts.delete_task(session, task)
    await session.commit()


@router.post(
    "/draft-plans/{plan_id}/dependencies",
    response_model=DraftDependencyRead,
    status_code=status.HTTP_201_CREATED,
)
async def add_draft_dependency(
    session: SessionDep, user: ContributorWriter, caller: CallerDep, plan_id: int,
    payload: DraftDependencyCreate, response: Response,
) -> DraftDependencyRead:
    """Join two draft tasks of the plan (FS/SS/FF/SF with a lag); a self-dependency, a pair
    already joined or a cycle is refused."""
    plan = await _get_plan(session, plan_id)
    await ensure_project_planner(session, user, plan.project_id)
    ref_key, found = await refs.lookup(
        session, ClientRefEntity.draft_dependency, payload.client_ref, payload.client_namespace,
        caller.user_id, parent=("plan_id", plan_id),
    )
    if found is not None:
        refs.answered(response)
        return DraftDependencyRead.model_validate(found).model_copy(update={"existing": True})
    try:
        dependency = await drafts.add_dependency(
            session, plan, predecessor_id=payload.predecessor_id,
            successor_id=payload.successor_id, type_=payload.type.upper(), lag=payload.lag,
        )
    except drafts.DraftError as exc:
        raise _http(exc) from exc
    client_refs.remember(session, ref_key, dependency.id, caller.user_id, caller.token_id)
    winner = await refs.commit(
        session, ref_key, caller.user_id, parent=("plan_id", plan_id),
    )
    if winner is not None:
        refs.answered(response)
        return DraftDependencyRead.model_validate(winner).model_copy(update={"existing": True})
    await session.refresh(dependency)
    return DraftDependencyRead.model_validate(dependency)


@router.delete("/draft-dependencies/{dependency_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_draft_dependency(
    session: SessionDep, user: ContributorWriter, dependency_id: int
) -> None:
    dependency = await session.get(DraftDependency, dependency_id)
    if dependency is None:
        return
    plan = await _get_plan(session, dependency.plan_id)
    await ensure_project_planner(session, user, plan.project_id)
    await drafts.delete_dependency(session, dependency)
    await session.commit()


async def _check_connection(
    session: SessionDep, user: User, project_id: int, connection_id: int | None
) -> None:
    """Naming a tracker connection the project is not bound to pushes its plan somewhere else:
    that takes a planner's role, as every tracker setting does. 403 `planner_role_needed`."""
    if connection_id is None:
        return
    project = await session.get(Project, project_id)
    if project is None or await project_can_govern(session, user, project):
        return
    binding = await tracker_sync.binding_for_project(session, project_id)
    if binding is None or binding.connection_id != connection_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={
            "code": "planner_role_needed",
            "message": "This project is not bound to that tracker connection. An architect or "
            "engineering manager who may plan the project can finalise into it.",
        })


@router.post("/draft-plans/{plan_id}/finalize", response_model=DraftFinalizeResult)
async def finalize_draft_plan(
    session: SessionDep,
    user: ContributorWriter,
    __: DraftFinaliseHuman,
    caller: CallerDep,
    plan_id: int,
    payload: DraftFinalizeRequest,
) -> DraftFinalizeResult:
    """Turn a reviewed plan into real work, following the project's tracking mode: a native
    project gets canopy tasks (keys, first statuses, parents, then a replan); a mirrored project
    pushes the content to its bound tracker (never status — the next sync brings the items
    back). Either way the tasks are linked to their stories and specs, the dependencies are
    made and the profiles applied (a mirrored plan's when the sync brings its items back, and
    then only for the draft tasks as this person finalised them); `delegate` and `open_intake`
    hand the leaf tasks to agents (gate `ai.work_queue`). Human-only in every mode: a draft
    plan exists so a person reviews work before it becomes real."""
    existing = await session.get(DraftPlan, plan_id)  # a missing plan is draft_sync's 400
    if existing is not None:
        await ensure_project_planner(session, user, existing.project_id)
        await _check_connection(session, user, existing.project_id, payload.connection_id)
    if payload.delegate or payload.open_intake:
        await require_feature("ai.work_queue")(session)
    try:
        return await draft_sync.finalize_plan(
            session,
            plan_id,
            connection_id=payload.connection_id,
            user_id=user.id,
            author=user.full_name or user.email,
            person=caller,
            delegate=payload.delegate,
            open_intake=payload.open_intake,
        )
    except drafts.DraftError as exc:  # nesting that loops
        await session.rollback()
        raise _http(exc) from exc
    except draft_sync.DraftWriteBlockedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except draft_sync.DraftPushError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/draft-plans/{plan_id}/record-push", response_model=DraftRecordPushResult)
async def record_draft_push(
    session: SessionDep, user: ContributorWriter, plan_id: int, payload: DraftRecordPushRequest
) -> DraftRecordPushResult:
    """Write-back for `write_strategy=mcp`: Claude created the tracker items itself; record
    their ids here so re-pushing is idempotent and the plan flips to synced. Internal write —
    allowed for agent-scope tokens (no `HumanOnly` gate), unlike finalising above."""
    existing = await session.get(DraftPlan, plan_id)
    if existing is not None:
        await ensure_project_planner(session, user, existing.project_id)
    try:
        return await draft_sync.record_external_push(session, plan_id, payload.results)
    except draft_sync.DraftPushError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
