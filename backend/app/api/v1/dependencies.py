from fastapi import APIRouter, HTTPException, status
from sqlmodel import select

from app.api.deps import ContributorWriter, CurrentUser, SessionDep
from app.models.project import Dependency, Project, Task
from app.schemas.entities import DependencyCreate, DependencyRead
from app.services.access import ensure_project_planner, ensure_task_planner
from app.services.cascade import delete_planning_row

router = APIRouter()


@router.get("", response_model=list[DependencyRead])
async def list_dependencies(
    session: SessionDep, _: CurrentUser, project_id: int | None = None
) -> list[Dependency]:
    if project_id is None:
        result = await session.execute(select(Dependency))
        return list(result.scalars().all())
    # Filter to dependencies whose endpoints belong to the project.
    task_ids = (
        await session.execute(select(Task.id).where(Task.project_id == project_id))
    ).scalars().all()
    task_id_set = set(task_ids)
    result = await session.execute(select(Dependency))
    return [
        d
        for d in result.scalars().all()
        if d.predecessor_id in task_id_set or d.successor_id in task_id_set
    ]


@router.post("", response_model=DependencyRead, status_code=status.HTTP_201_CREATED)
async def create_dependency(
    session: SessionDep, user: ContributorWriter, payload: DependencyCreate
) -> Dependency:
    if payload.predecessor_id == payload.successor_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Self-dependency")
    pred = await session.get(Task, payload.predecessor_id)
    succ = await session.get(Task, payload.successor_id)
    if pred is None or succ is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    await ensure_project_planner(session, user, pred.project_id)
    await ensure_project_planner(session, user, succ.project_id)
    # A cross-project dependency (a hand-off between teams) is only allowed when both
    # projects belong to the same initiative; it then shows on the initiative critical path.
    if pred.project_id != succ.project_id:
        pred_project = await session.get(Project, pred.project_id)
        succ_project = await session.get(Project, succ.project_id)
        pred_init = pred_project.initiative_id if pred_project else None
        succ_init = succ_project.initiative_id if succ_project else None
        if pred_init is None or pred_init != succ_init:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cross-project dependencies are only allowed within the same initiative",
            )
    dependency = Dependency(**payload.model_dump())
    session.add(dependency)
    await session.commit()
    await session.refresh(dependency)
    return dependency


@router.delete("/{dependency_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_dependency(
    session: SessionDep, user: ContributorWriter, dependency_id: int
) -> None:
    """By who may plan both ends, as it was made."""
    dependency = await session.get(Dependency, dependency_id)
    if dependency is not None:
        for task_id in (dependency.predecessor_id, dependency.successor_id):
            await ensure_task_planner(session, user, task_id)
        await delete_planning_row(session, dependency)
        await session.commit()
