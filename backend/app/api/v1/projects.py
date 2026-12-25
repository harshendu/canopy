import re
from datetime import date

from fastapi import APIRouter, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.api.deps import (
    ArchitectWriter,
    CurrentUser,
    SessionDep,
    TokenScopeDep,
    human_only_refusal,
)
from app.api.v1.drift import drift_score_from_events
from app.api.v1.risk import report_for
from app.models.activity import ActivityEvent
from app.models.architecture import ArchitectureDecision, DriftEvent
from app.models.base import RiskScope, RiskStatus, TaskType, TokenScope, UserRole, utcnow
from app.models.org import Pod, Team
from app.models.project import Holiday, Initiative, Project, Task
from app.models.risk_register import RiskItem
from app.models.team import Allocation, Engineer, EngineerAvailability
from app.models.user import User
from app.schemas.entities import (
    HolidayCreate,
    HolidayRead,
    PortfolioResponse,
    ProjectCreate,
    ProjectRead,
    ProjectSummary,
    ProjectUpdate,
)
from app.schemas.leadership import InitiativeLeadRead, ProjectAccess, ProjectPlannerRead
from app.services.access import (
    PLANS_AS_PROJECT_OWNER,
    ensure_initiative_editable,
    ensure_project_editable,
    planners_with_reasons,
    project_can_edit,
    project_can_govern,
)
from app.services.capacity import AvailabilitySpan
from app.services.cascade import delete_project_cascade
from app.services.drift import level as drift_level
from app.services.metadata import normalize_tags
from app.services.org import project_team_id
from app.services.tracking import default_tracking_mode
from app.services.work_queue import person_name

router = APIRouter()


def summarize_project(
    project: Project,
    *,
    tasks: list[Task],
    allocations: list[Allocation],
    engineer_names: dict[int, str],
    adrs: list[ArchitectureDecision],
    drift_events: list[DriftEvent],
    activity_events: list[ActivityEvent],
    today: date,
    availability: list[AvailabilitySpan] | None = None,
    open_risks: int = 0,
    pod_names: dict[int, str] | None = None,
) -> ProjectSummary:
    """Build a project's portfolio summary (risk + drift + progress) from loaded rows.

    Shared by the portfolio rollup and the initiative rollup so a project's headline numbers
    are computed in exactly one place. `open_risks` is the count of open register risks
    (the human RAID register) — separate from the computed risk score."""
    assert project.id is not None
    leaves = [t for t in tasks if t.type != TaskType.summary]
    total = len(leaves)
    completed = sum(1 for t in leaves if t.percent_complete >= 100)
    avg = sum(t.percent_complete for t in leaves) / total if total else 0.0
    ends = [t.end for t in tasks if t.end]
    drift = drift_score_from_events(drift_events)
    report = report_for(
        tasks=tasks,
        allocations=allocations,
        engineer_names=engineer_names,
        adrs=adrs,
        project_start=project.start_date,
        project_target=project.target_date,
        today=today,
        drift_score=drift,
        activity_events=activity_events,
        availability=availability,
    )
    return ProjectSummary(
        id=project.id,
        key=project.key,
        name=project.name,
        total_tasks=total,
        completed_tasks=completed,
        avg_percent_complete=round(avg, 1),
        critical_tasks=sum(1 for t in leaves if t.is_critical),
        project_end=max(ends) if ends else None,
        target_date=project.target_date,
        risk_score=report.score,
        risk_level=report.level,
        drift_score=drift,
        drift_level=drift_level(drift),
        tags=project.tags,
        health=project.health,
        status_note=project.status_note,
        open_risks=open_risks,
        pod_id=project.pod_id,
        pod_name=(pod_names or {}).get(project.pod_id) if project.pod_id is not None else None,
        owner_engineer_id=project.owner_engineer_id,
        owner_name=(
            engineer_names.get(project.owner_engineer_id)
            if project.owner_engineer_id is not None
            else None
        ),
    )


async def load_pod_names(session: AsyncSession) -> dict[int, str]:
    return {
        p.id: p.name
        for p in (await session.execute(select(Pod))).scalars().all()
        if p.id is not None
    }


_OPEN_RISK_STATUSES = {RiskStatus.open, RiskStatus.mitigating}


def open_project_risk_counts(risk_items: list[RiskItem]) -> dict[int, int]:
    """Count open/mitigating project-scoped register risks, keyed by project id."""
    counts: dict[int, int] = {}
    for r in risk_items:
        if r.scope_level == RiskScope.project and r.status in _OPEN_RISK_STATUSES:
            counts[r.scope_id] = counts.get(r.scope_id, 0) + 1
    return counts


@router.get("/portfolio", response_model=PortfolioResponse)
async def portfolio(session: SessionDep, _: CurrentUser) -> PortfolioResponse:
    projects = (await session.execute(select(Project).order_by(Project.name))).scalars().all()

    # Bulk-load the inputs risk scoring needs once, then group in Python (avoids N+1).
    all_allocations = (await session.execute(select(Allocation))).scalars().all()
    all_adrs = (await session.execute(select(ArchitectureDecision))).scalars().all()
    engineer_names = {
        e.id: e.name
        for e in (await session.execute(select(Engineer))).scalars().all()
        if e.id is not None
    }
    pod_names = await load_pod_names(session)
    allocs_by_project: dict[int, list[Allocation]] = {}
    for a in all_allocations:
        if a.project_id is not None:
            allocs_by_project.setdefault(a.project_id, []).append(a)
    adrs_by_project: dict[int, list[ArchitectureDecision]] = {}
    for adr in all_adrs:
        adrs_by_project.setdefault(adr.project_id, []).append(adr)
    all_drift = (await session.execute(select(DriftEvent))).scalars().all()
    drift_by_project: dict[int, list[DriftEvent]] = {}
    for ev in all_drift:
        drift_by_project.setdefault(ev.project_id, []).append(ev)
    all_activity = (await session.execute(select(ActivityEvent))).scalars().all()
    activity_by_project: dict[int, list[ActivityEvent]] = {}
    for ae in all_activity:
        activity_by_project.setdefault(ae.project_id, []).append(ae)
    open_risks_by_project = open_project_risk_counts(
        list((await session.execute(select(RiskItem))).scalars().all())
    )
    availability = [
        AvailabilitySpan(a.engineer_id, a.capacity_factor, a.start_date, a.end_date)
        for a in (await session.execute(select(EngineerAvailability))).scalars().all()
    ]
    today = date.today()

    summaries: list[ProjectSummary] = []
    for project in projects:
        assert project.id is not None
        tasks = list(
            (
                await session.execute(select(Task).where(Task.project_id == project.id))
            ).scalars().all()
        )
        summaries.append(
            summarize_project(
                project,
                tasks=tasks,
                allocations=allocs_by_project.get(project.id, []),
                engineer_names=engineer_names,
                adrs=adrs_by_project.get(project.id, []),
                drift_events=drift_by_project.get(project.id, []),
                activity_events=activity_by_project.get(project.id, []),
                today=today,
                availability=availability,
                open_risks=open_risks_by_project.get(project.id, 0),
                pod_names=pod_names,
            )
        )
    return PortfolioResponse(projects=summaries)


@router.get("", response_model=list[ProjectRead])
async def list_projects(session: SessionDep, _: CurrentUser) -> list[Project]:
    result = await session.execute(select(Project).order_by(Project.name))
    return list(result.scalars().all())


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
async def create_project(
    session: SessionDep, user: ArchitectWriter, payload: ProjectCreate
) -> Project:
    await ensure_initiative_editable(session, user, payload.initiative_id)
    await _validate_org_refs(session, payload.pod_id, payload.owner_engineer_id)
    existing = await session.execute(select(Project).where(Project.key == payload.key))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Project key exists")
    data = payload.model_dump()
    data["tags"] = normalize_tags(data.get("tags") or [])
    data["tracking_mode"] = payload.tracking_mode or default_tracking_mode()
    project = Project(**data)
    session.add(project)
    await session.commit()
    await session.refresh(project)
    return project


@router.get("/{project_id}", response_model=ProjectRead)
async def get_project(session: SessionDep, _: CurrentUser, project_id: int) -> Project:
    project = await session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    return project


@router.get("/{project_id}/summary", response_model=ProjectSummary)
async def project_summary(
    session: SessionDep, _: CurrentUser, project_id: int
) -> ProjectSummary:
    """One project's portfolio summary (risk + drift + progress), computed the same way as the
    portfolio rollup so the project cockpit's Overview matches the portfolio numbers exactly."""
    project = await session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    assert project.id is not None
    tasks = list(
        (await session.execute(select(Task).where(Task.project_id == project.id))).scalars().all()
    )
    allocations = list(
        (
            await session.execute(select(Allocation).where(Allocation.project_id == project.id))
        ).scalars().all()
    )
    adrs = list(
        (
            await session.execute(
                select(ArchitectureDecision).where(ArchitectureDecision.project_id == project.id)
            )
        ).scalars().all()
    )
    drift_events = list(
        (
            await session.execute(select(DriftEvent).where(DriftEvent.project_id == project.id))
        ).scalars().all()
    )
    activity_events = list(
        (
            await session.execute(
                select(ActivityEvent).where(ActivityEvent.project_id == project.id)
            )
        ).scalars().all()
    )
    engineer_names = {
        e.id: e.name
        for e in (await session.execute(select(Engineer))).scalars().all()
        if e.id is not None
    }
    pod_names = await load_pod_names(session)
    availability = [
        AvailabilitySpan(a.engineer_id, a.capacity_factor, a.start_date, a.end_date)
        for a in (await session.execute(select(EngineerAvailability))).scalars().all()
    ]
    open_risks = open_project_risk_counts(
        list((await session.execute(select(RiskItem))).scalars().all())
    ).get(project.id, 0)
    return summarize_project(
        project,
        tasks=tasks,
        allocations=allocations,
        engineer_names=engineer_names,
        adrs=adrs,
        drift_events=drift_events,
        activity_events=activity_events,
        today=date.today(),
        availability=availability,
        open_risks=open_risks,
        pod_names=pod_names,
    )


_KEY_PREFIX = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,15}$")


def _clean_key_prefix(value: object) -> str | None:
    """A task-key prefix: 1-16 letters/digits/underscores starting with a letter, stored upper
    case; blank clears it (native keys then use the project key)."""
    text = str(value or "").strip()
    if not text:
        return None
    if not _KEY_PREFIX.match(text):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="task_key_prefix must be 1-16 letters, digits or _, starting with a letter",
        )
    return text.upper()


async def _validate_org_refs(
    session: AsyncSession, pod_id: int | None, owner_engineer_id: int | None
) -> None:
    if pod_id is not None and await session.get(Pod, pod_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pod not found")
    if owner_engineer_id is not None and await session.get(Engineer, owner_engineer_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Owner not found")


async def _lead_reads(session: SessionDep, initiative_id: int) -> list[InitiativeLeadRead]:
    from app.api.v1.initiatives import lead_reads  # local: initiatives imports this module

    return await lead_reads(session, initiative_id)


def _shown(name: str, engineer_id: int | None) -> str:
    return person_name(name) or f"engineer {engineer_id}"


async def _planner_reads(
    session: AsyncSession, people: list[tuple[User, list[str]]]
) -> list[ProjectPlannerRead]:
    """Each person by their engineer record's name (as the page names owners), else their
    account's; the project's owner first, then as `planners_with_reasons` lists them."""
    names: dict[int | None, str] = {
        row[0]: row[1] for row in (await session.execute(
            select(Engineer.user_id, Engineer.name)
            .where(col(Engineer.user_id).in_([u.id for u, _ in people]))
            .order_by(col(Engineer.id).desc()))).all()
    }
    ordered = sorted(people, key=lambda row: PLANS_AS_PROJECT_OWNER not in row[1])
    return [
        ProjectPlannerRead(
            name=person_name(names.get(u.id), u.full_name) or f"user {u.id}", reasons=seats)
        for u, seats in ordered
    ]


@router.get("/{project_id}/access", response_model=ProjectAccess)
async def project_access(session: SessionDep, user: CurrentUser, project_id: int) -> ProjectAccess:
    """Ownership context (§R6): may the current user plan here, which lead team owns it, and who
    may plan it: each person by name (never an address) with the seats that let them. Admins may
    too and are not counted; where nobody governs the project (`any_planner`) every architect
    and engineering manager may, so they are counted and not named."""
    project = await session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    initiative = (
        await session.get(Initiative, project.initiative_id)
        if project.initiative_id is not None else None
    )
    can = await project_can_edit(session, user, project)
    governed, allowed = await planners_with_reasons(session, project)
    people = [(u, seats) for u, seats in allowed if u.role != UserRole.admin]
    owner = (
        await session.get(Engineer, project.owner_engineer_id)
        if project.owner_engineer_id is not None
        else None
    )
    account = (
        await session.get(User, owner.user_id)
        if owner is not None and owner.user_id is not None else None
    )
    pod = await session.get(Pod, project.pod_id) if project.pod_id is not None else None
    team = (
        await session.get(Team, initiative.team_id)
        if initiative is not None and initiative.team_id is not None
        else None
    )
    # The team that runs the project (its pod's team first) — what boards and sprints use.
    running = await project_team_id(session, project)
    running_team = await session.get(Team, running) if running is not None else None
    return ProjectAccess(
        project_id=project_id,
        initiative_id=project.initiative_id,
        initiative_name=initiative.name if initiative is not None else None,
        can_edit=can,
        can_govern=can and await project_can_govern(session, user, project),
        planners=await _planner_reads(session, people) if governed else [],
        planner_count=len(people),
        any_planner=not governed,
        leads=[
            lead.model_copy(update={"engineer_name": _shown(lead.engineer_name, lead.engineer_id)})
            for lead in await _lead_reads(session, project.initiative_id)
        ] if project.initiative_id else [],
        owner_name=_shown(owner.name, owner.id) if owner is not None else None,
        owner_has_login=(account is not None and account.is_active) if owner is not None else None,
        pod_name=pod.name if pod is not None else None,
        team_name=team.name if team is not None else None,
        team_id=running,
        running_team_name=running_team.name if running_team is not None else None,
    )


@router.patch("/{project_id}", response_model=ProjectRead)
async def update_project(
    session: SessionDep, user: ArchitectWriter, scope: TokenScopeDep, project_id: int,
    payload: ProjectUpdate,
) -> Project:
    """The project's own record. Its owner and its initiative say who may plan it, so changing
    either takes the right to plan it as it is now; a new owner is a person's to name."""
    project = await session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    await ensure_initiative_editable(session, user, project.initiative_id)
    data = payload.model_dump(exclude_unset=True)
    if data.get("initiative_id") not in (None, project.initiative_id):
        await ensure_initiative_editable(session, user, data["initiative_id"])
    new_owner = data.get("owner_engineer_id", project.owner_engineer_id)
    owner_changes = new_owner != project.owner_engineer_id
    if owner_changes or data.get("initiative_id", project.initiative_id) != project.initiative_id:
        await ensure_project_editable(session, user, project_id)
    if owner_changes and scope == TokenScope.agent:
        raise human_only_refusal(
            "Tell the user who should own the project and why; they set the owner in canopy, on "
            "the project's page.",
            "A project's owner may plan it, so naming one is a person's.")
    await _validate_org_refs(session, data.get("pod_id"), data.get("owner_engineer_id"))
    if "tags" in data and data["tags"] is not None:
        data["tags"] = normalize_tags(data["tags"])
    if "task_key_prefix" in data:
        data["task_key_prefix"] = _clean_key_prefix(data["task_key_prefix"])
    for field, value in data.items():
        setattr(project, field, value)
    if "health" in data or "status_note" in data:
        project.status_updated_at = utcnow()
    await session.commit()
    await session.refresh(project)
    return project


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(session: SessionDep, user: ArchitectWriter, project_id: int) -> None:
    await ensure_project_editable(session, user, project_id)
    # Clear the project's whole object graph (tasks, schedule, decisions, architecture,
    # governance, drafts, referencing scenario rows) in FK-safe order first — a bare delete
    # 500s on Postgres/MySQL for any non-empty project.
    await delete_project_cascade(session, project_id)
    await session.commit()


# --- Scheduling calendar: holidays ---
@router.get("/{project_id}/holidays", response_model=list[HolidayRead])
async def list_holidays(session: SessionDep, _: CurrentUser, project_id: int) -> list[Holiday]:
    result = await session.execute(select(Holiday).where(Holiday.project_id == project_id))
    return list(result.scalars().all())


@router.post(
    "/{project_id}/holidays", response_model=HolidayRead, status_code=status.HTTP_201_CREATED
)
async def create_holiday(
    session: SessionDep, _: ArchitectWriter, project_id: int, payload: HolidayCreate
) -> Holiday:
    holiday = Holiday(project_id=project_id, day=payload.day, name=payload.name)
    session.add(holiday)
    await session.commit()
    await session.refresh(holiday)
    return holiday


@router.delete("/{project_id}/holidays/{holiday_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_holiday(
    session: SessionDep, _: ArchitectWriter, project_id: int, holiday_id: int
) -> None:
    holiday = await session.get(Holiday, holiday_id)
    if holiday is not None:
        await session.delete(holiday)
        await session.commit()
