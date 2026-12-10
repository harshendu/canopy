"""The repository map — docs/LEARNING_SUITE.md §2.3. Core and ungated, like the project's other
settings: the work queue's `find_work(repo=…)` reads it in either mode of the learning-suite
link. Reads are open; a project's planners map and unmap its repositories."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlmodel import col, select

from app.api.deps import AgentTokenDep, CurrentUser, SessionDep
from app.core.events import publish
from app.models.learning import ProjectRepository
from app.models.project import Project
from app.schemas.learning_suite import (
    FoundProject,
    ProjectRepositoryCreate,
    ProjectRepositoryRead,
)
from app.services import learning_suite, repositories

router = APIRouter()


async def _project(session: SessionDep, project_id: int) -> Project:
    project = await session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    return project


async def _ensure_planner(session: SessionDep, user: CurrentUser, project: Project) -> None:
    if not await learning_suite.may_plan(session, user, project):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={
            "code": "not_project_planner",
            "message": f"Only the planners of {project.key} map its repositories",
        })


@router.get("/projects/{project_id}/repositories", response_model=list[ProjectRepositoryRead])
async def list_repositories(
    session: SessionDep, _: CurrentUser, project_id: int
) -> list[ProjectRepository]:
    await _project(session, project_id)
    return await repositories.list_for_project(session, project_id)


@router.post("/projects/{project_id}/repositories", response_model=ProjectRepositoryRead)
async def add_repository(
    session: SessionDep, user: CurrentUser, project_id: int, payload: ProjectRepositoryCreate,
    response: Response,
) -> ProjectRepository:
    """Map a repository (with path prefixes, for a monorepo) to the project. Mapping one again
    adds its new prefixes. 201 when new, 200 when it was mapped already."""
    project = await _project(session, project_id)
    await _ensure_planner(session, user, project)
    try:
        row, created = await repositories.add(
            session, project_id, payload.repo, paths=payload.paths,
            is_primary=payload.is_primary, user_id=user.id,
        )
    except repositories.RepositoryError as exc:
        await session.rollback()
        raise HTTPException(status_code=422, detail={
            "code": "invalid_repository", "message": str(exc)}) from exc
    await session.commit()
    await session.refresh(row)
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    await publish({"type": "project", "project_id": project_id, "what": "repositories"})
    return row


@router.delete("/projects/{project_id}/repositories/{row_id}", status_code=204)
async def remove_repository(
    session: SessionDep, user: CurrentUser, project_id: int, row_id: int
) -> Response:
    project = await _project(session, project_id)
    await _ensure_planner(session, user, project)
    if not await repositories.remove(session, project_id, row_id):
        raise HTTPException(status_code=404, detail="Repository not mapped to this project")
    await session.commit()
    await publish({"type": "project", "project_id": project_id, "what": "repositories"})
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/repositories/projects", response_model=list[FoundProject])
async def projects_for_repository(
    session: SessionDep,
    _: CurrentUser,
    token: AgentTokenDep,
    repo: str,
    path: Annotated[list[str] | None, Query()] = None,
) -> list[FoundProject]:
    """Which projects a change in `repo` (at `path`s, in a monorepo) belongs to: the map first
    (a mapping whose prefixes cover the paths wins), then the components' code bindings."""
    try:
        found = await repositories.find_projects(session, repo, path)
    except repositories.RepositoryError as exc:
        raise HTTPException(status_code=422, detail={
            "code": "invalid_paths", "message": str(exc)}) from exc
    ids = [f.project_id for f in found]
    projects = {
        p.id: p for p in (await session.execute(
            select(Project).where(col(Project.id).in_(ids or [-1])))).scalars().all()
    }
    allowed = set(token.project_ids) if token is not None and token.project_ids else None
    out: list[FoundProject] = []
    for item in found:
        project = projects.get(item.project_id)
        if project is None or project.id is None or (
            allowed is not None and project.id not in allowed
        ):
            continue
        out.append(FoundProject(id=project.id, key=project.key, name=project.name,
                                found_by=item.found_by, is_primary=item.is_primary,
                                paths=item.paths))
    return out
