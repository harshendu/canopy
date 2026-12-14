"""Activity feed + CI/observability event ingest (§J8). The feed surfaces deploys, build
failures, and incidents, newest first by when they happened (`occurred_at` where given, else
when recorded); an `incident_open` event auto-opens a postmortem (§P2)."""

from fastapi import APIRouter, HTTPException, status
from sqlmodel import col, select

from app.api.deps import CurrentUser, PlannerWriter, SessionDep
from app.models.activity import ActivityEvent
from app.models.base import utcnow
from app.models.project import Project
from app.schemas.entities import ActivityEventCreate, ActivityEventRead
from app.services.activity import (
    ActivityError,
    event_time_column,
    parse_occurred_at,
    record_activity,
)

router = APIRouter()


@router.get("/projects/{project_id}/activity", response_model=list[ActivityEventRead])
async def list_activity(
    session: SessionDep, _: CurrentUser, project_id: int, limit: int = 100
) -> list[ActivityEvent]:
    result = await session.execute(
        select(ActivityEvent)
        .where(ActivityEvent.project_id == project_id)
        .order_by(event_time_column().desc(), col(ActivityEvent.id).desc())
        .limit(limit)
    )
    return list(result.scalars().all())


@router.post(
    "/projects/{project_id}/activity",
    response_model=ActivityEventRead,
    status_code=status.HTTP_201_CREATED,
)
async def ingest_activity(
    session: SessionDep, _: PlannerWriter, project_id: int, payload: ActivityEventCreate
) -> ActivityEvent:
    """Record a CI/observability event (also exposed as an unauthenticated HMAC webhook at
    `/webhooks/events`). An `incident_open` auto-opens a postmortem. `occurred_at` is when it
    happened (a deploy recorded after the fact); not a date and time, before 1970 or more than
    5 minutes ahead is 422 `invalid_occurred_at`, before anything is saved."""
    try:
        occurred_at = parse_occurred_at(payload.occurred_at, utcnow())
    except ActivityError as exc:
        raise HTTPException(status_code=422, detail=exc.detail()) from exc
    if await session.get(Project, project_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    return await record_activity(
        session,
        project_id=project_id,
        kind=payload.kind,
        summary=payload.summary,
        component_id=payload.component_id,
        source=payload.source,
        reference=payload.reference,
        occurred_at=occurred_at,
    )
