"""Initiatives: the program layer above projects. CRUD plus a rollup that aggregates
health (risk / drift / progress / decision backlog) across an initiative's sub-projects."""

from datetime import date

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import delete as sa_delete
from sqlmodel import col, select

from app.api.deps import ArchitectWriter, CurrentUser, FeatureGate, SessionDep
from app.api.v1.gantt import outcome_alert_facts
from app.api.v1.projects import open_project_risk_counts, summarize_project
from app.models.activity import ActivityEvent
from app.models.architecture import ArchitectureDecision, DriftEvent
from app.models.base import (
    ADRStatus,
    DocLinkEntity,
    DocScope,
    ProjectHealth,
    StatusCategory,
    TaskType,
    utcnow,
)
from app.models.integration import TrackerBinding
from app.models.leadership import InitiativeLead
from app.models.org import Pod, Team
from app.models.outcome import Outcome
from app.models.project import (
    Blocker,
    Dependency,
    Initiative,
    Project,
    Task,
)
from app.models.risk_register import RiskItem
from app.models.team import Allocation, Engineer, EngineerAvailability
from app.schemas.entities import (
    CriticalPathHandoff,
    CriticalPathNode,
    ForecastResponse,
    InitiativeCreate,
    InitiativeCriticalPath,
    InitiativeDigest,
    InitiativeRead,
    InitiativeRollup,
    InitiativeUpdate,
    ProjectSummary,
)
from app.schemas.leadership import InitiativeAccess, InitiativeLeadIn, InitiativeLeadRead
from app.services import design_docs, doc_graph
from app.services import digest as digest_service
from app.services.access import (
    directed_team_ids,
    ensure_initiative_editable,
    initiative_can_edit,
    led_initiative_ids,
    owned_project_ids,
)
from app.services.alerts import outcome_alerts
from app.services.board import completion_dates, history_points, leaves_of
from app.services.capacity import AvailabilitySpan
from app.services.cross_project import CPDep, CPTask, cross_project_critical_path
from app.services.drift import level as drift_level
from app.services.forecast import monte_carlo_forecast, weekly_throughput
from app.services.metadata import normalize_tags
from app.services.scheduling import CycleError
from app.services.workflow import category_of_task

router = APIRouter()

_OPEN_DECISION_STATUSES = {ADRStatus.proposed, ADRStatus.under_discussion}


@router.get("", response_model=list[InitiativeRead])
async def list_initiatives(session: SessionDep, _: CurrentUser) -> list[Initiative]:
    result = await session.execute(select(Initiative).order_by(col(Initiative.name)))
    return list(result.scalars().all())


async def lead_reads(
    session: SessionDep, initiative_id: int | None = None
) -> list[InitiativeLeadRead]:
    """Lead-team rows (with engineer names) for one initiative, or for all when `None`."""
    stmt = (
        select(InitiativeLead, Engineer)
        .join(Engineer, col(Engineer.id) == col(InitiativeLead.engineer_id))
        .order_by(col(InitiativeLead.initiative_id), col(InitiativeLead.lead_role))
    )
    if initiative_id is not None:
        stmt = stmt.where(InitiativeLead.initiative_id == initiative_id)
    rows = (await session.execute(stmt)).all()
    return [
        InitiativeLeadRead(
            initiative_id=lead.initiative_id,
            engineer_id=lead.engineer_id,
            engineer_name=eng.name,
            lead_role=lead.lead_role,
            user_id=eng.user_id,
        )
        for lead, eng in rows
    ]


@router.get("/access", response_model=InitiativeAccess)
async def initiative_access(session: SessionDep, user: CurrentUser) -> InitiativeAccess:
    """Which initiatives the current user leads (and may edit), plus every lead team — one call
    for the Initiatives page to split "led by me" from the read-only rest (§R6)."""
    led = await led_initiative_ids(session, user)
    directed = await directed_team_ids(session, user)
    in_directed = set()
    if directed:
        in_directed = {
            i.id
            for i in (
                await session.execute(
                    select(Initiative).where(col(Initiative.team_id).in_(directed))
                )
            ).scalars().all()
            if i.id is not None
        }
    return InitiativeAccess(
        led_initiative_ids=sorted(led),
        editable_initiative_ids=sorted(led | in_directed),
        owned_project_ids=sorted(await owned_project_ids(session, user)),
        leads=await lead_reads(session),
    )


@router.get("/{initiative_id}/leads", response_model=list[InitiativeLeadRead])
async def get_initiative_leads(
    session: SessionDep, _: CurrentUser, initiative_id: int
) -> list[InitiativeLeadRead]:
    if await session.get(Initiative, initiative_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Initiative not found")
    return await lead_reads(session, initiative_id)


@router.put("/{initiative_id}/leads", response_model=list[InitiativeLeadRead])
async def set_initiative_leads(
    session: SessionDep,
    user: ArchitectWriter,
    initiative_id: int,
    payload: list[InitiativeLeadIn],
) -> list[InitiativeLeadRead]:
    """Replace the initiative's core team. An admin, or a current lead, may change it; once an
    initiative has leads, planning writes inside it are scoped to them (§R6)."""
    if await session.get(Initiative, initiative_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Initiative not found")
    await ensure_initiative_editable(session, user, initiative_id)
    for item in payload:
        if await session.get(Engineer, item.engineer_id) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Engineer {item.engineer_id} not found",
            )
    for lead in (
        await session.execute(
            select(InitiativeLead).where(InitiativeLead.initiative_id == initiative_id)
        )
    ).scalars().all():
        await session.delete(lead)
    await session.flush()
    for item in payload:
        session.add(
            InitiativeLead(
                initiative_id=initiative_id,
                engineer_id=item.engineer_id,
                lead_role=item.lead_role,
            )
        )
    await session.commit()
    return await lead_reads(session, initiative_id)


@router.post("", response_model=InitiativeRead, status_code=status.HTTP_201_CREATED)
async def create_initiative(
    session: SessionDep, _: ArchitectWriter, payload: InitiativeCreate
) -> Initiative:
    existing = await session.execute(select(Initiative).where(Initiative.key == payload.key))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Initiative key exists")
    data = payload.model_dump()
    data["tags"] = normalize_tags(data.get("tags") or [])
    if payload.team_id is not None and await session.get(Team, payload.team_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found")
    initiative = Initiative(**data)
    session.add(initiative)
    await session.commit()
    await session.refresh(initiative)
    return initiative


@router.get("/{initiative_id}", response_model=InitiativeRead)
async def get_initiative(
    session: SessionDep, _: CurrentUser, initiative_id: int
) -> Initiative:
    initiative = await session.get(Initiative, initiative_id)
    if initiative is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Initiative not found")
    return initiative


@router.patch("/{initiative_id}", response_model=InitiativeRead)
async def update_initiative(
    session: SessionDep, user: ArchitectWriter, initiative_id: int, payload: InitiativeUpdate
) -> Initiative:
    initiative = await session.get(Initiative, initiative_id)
    if initiative is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Initiative not found")
    await ensure_initiative_editable(session, user, initiative_id)
    data = payload.model_dump(exclude_unset=True)
    if data.get("team_id") is not None and await session.get(Team, data["team_id"]) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found")
    if "tags" in data and data["tags"] is not None:
        data["tags"] = normalize_tags(data["tags"])
    for field, value in data.items():
        setattr(initiative, field, value)
    if "health" in data or "status_note" in data:
        initiative.status_updated_at = utcnow()
    await session.commit()
    await session.refresh(initiative)
    return initiative


@router.delete("/{initiative_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_initiative(
    session: SessionDep, user: ArchitectWriter, initiative_id: int
) -> None:
    initiative = await session.get(Initiative, initiative_id)
    if initiative is None:
        return
    await ensure_initiative_editable(session, user, initiative_id)
    for lead in (
        await session.execute(
            select(InitiativeLead).where(InitiativeLead.initiative_id == initiative_id)
        )
    ).scalars().all():
        await session.delete(lead)
    # Unlink sub-projects rather than cascade-deleting them (projects outlive initiatives).
    projects = (
        await session.execute(select(Project).where(Project.initiative_id == initiative_id))
    ).scalars().all()
    for project in projects:
        project.initiative_id = None
    # Design docs: unlink the initiative; a doc homed here moves to another place it serves.
    await design_docs.drop_links_to(session, DocLinkEntity.initiative, [initiative_id])
    await design_docs.release_docs_homed_at(session, DocScope.initiative, [initiative_id])
    # Tracker bindings and links into it would sync into a missing initiative: they go too.
    await session.execute(
        sa_delete(TrackerBinding).where(
            col(TrackerBinding.target_type) == "initiative",
            col(TrackerBinding.target_id) == initiative_id,
        )
    )
    await session.delete(initiative)
    await session.commit()


@router.get("/{initiative_id}/rollup", response_model=InitiativeRollup)
async def initiative_rollup(
    session: SessionDep, user: CurrentUser, initiative_id: int
) -> InitiativeRollup:
    initiative = await session.get(Initiative, initiative_id)
    if initiative is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Initiative not found")

    projects = list(
        (
            await session.execute(
                select(Project)
                .where(Project.initiative_id == initiative_id)
                .order_by(col(Project.name))
            )
        ).scalars().all()
    )
    engineer_names = {
        e.id: e.name
        for e in (await session.execute(select(Engineer))).scalars().all()
        if e.id is not None
    }
    pod_names = {
        p.id: p.name for p in (await session.execute(select(Pod))).scalars().all() if p.id
    }
    availability = [
        AvailabilitySpan(a.engineer_id, a.capacity_factor, a.start_date, a.end_date)
        for a in (await session.execute(select(EngineerAvailability))).scalars().all()
    ]
    today = date.today()
    open_risks_by_project = open_project_risk_counts(
        list((await session.execute(select(RiskItem))).scalars().all())
    )

    summaries: list[ProjectSummary] = []
    open_decisions = 0
    for project in projects:
        assert project.id is not None
        tasks = list(
            (
                await session.execute(select(Task).where(Task.project_id == project.id))
            ).scalars().all()
        )
        allocations = list(
            (
                await session.execute(
                    select(Allocation).where(Allocation.project_id == project.id)
                )
            ).scalars().all()
        )
        adrs = list(
            (
                await session.execute(
                    select(ArchitectureDecision).where(
                        ArchitectureDecision.project_id == project.id
                    )
                )
            ).scalars().all()
        )
        drift_events = list(
            (
                await session.execute(
                    select(DriftEvent).where(DriftEvent.project_id == project.id)
                )
            ).scalars().all()
        )
        activity_events = list(
            (
                await session.execute(
                    select(ActivityEvent).where(ActivityEvent.project_id == project.id)
                )
            ).scalars().all()
        )
        open_decisions += sum(1 for a in adrs if a.status in _OPEN_DECISION_STATUSES)
        summaries.append(
            summarize_project(
                project,
                tasks=tasks,
                allocations=allocations,
                engineer_names=engineer_names,
                adrs=adrs,
                drift_events=drift_events,
                activity_events=activity_events,
                today=today,
                availability=availability,
                open_risks=open_risks_by_project.get(project.id, 0),
                pod_names=pod_names,
            )
        )

    total_tasks = sum(s.total_tasks for s in summaries)
    completed_tasks = sum(s.completed_tasks for s in summaries)
    avg = (
        sum(s.avg_percent_complete * s.total_tasks for s in summaries) / total_tasks
        if total_tasks
        else 0.0
    )
    ends = [s.project_end for s in summaries if s.project_end]
    project_end = max(ends) if ends else None
    # The riskiest / most-drifted sub-project drives the initiative's headline numbers.
    risk_score = max((s.risk_score for s in summaries), default=0)
    drift_score = max((s.drift_score for s in summaries), default=0)
    on_track: bool | None = None
    if initiative.target_date is not None and project_end is not None:
        on_track = project_end <= initiative.target_date

    team = await session.get(Team, initiative.team_id) if initiative.team_id else None
    span_pods = sorted({s.pod_name for s in summaries if s.pod_name})
    return InitiativeRollup(
        initiative=InitiativeRead.model_validate(initiative),
        can_edit=await initiative_can_edit(session, user, initiative_id),
        leads=await lead_reads(session, initiative_id),
        team_id=initiative.team_id,
        team_name=team.name if team is not None else None,
        pods=span_pods,
        projects=summaries,
        total_tasks=total_tasks,
        completed_tasks=completed_tasks,
        avg_percent_complete=round(avg, 1),
        project_end=project_end,
        risk_score=risk_score,
        risk_level=summaries_level(summaries, risk_score, "risk"),
        drift_score=drift_score,
        drift_level=drift_level(drift_score),
        open_decisions=open_decisions,
        on_track=on_track,
    )


async def _agent_work_waiting(session: SessionDep, project_ids: list[int]) -> tuple[int, int]:
    """(open gates past their reminder, parked tasks) across the projects — for the digest's
    exception list; (0, 0) with `ai.work_queue` off."""
    from app.models.base import GateKind, GateStatus, utcnow
    from app.models.gate import Gate
    from app.services.features import feature_enabled

    if not project_ids or not await feature_enabled(session, "ai.work_queue"):
        return 0, 0
    now = utcnow()
    gates = (await session.execute(
        select(Gate).where(col(Gate.project_id).in_(project_ids),
                           Gate.status == GateStatus.open.value)
    )).scalars().all()
    parked = [g for g in gates if g.kind == GateKind.escalation.value and g.origin == "system"]
    waiting = [g for g in gates if g not in parked and g.remind_at is not None
               and g.remind_at <= now]
    return len(waiting), len(parked)


async def _features_attention(
    session: SessionDep, project_ids: list[int]
) -> tuple[list[str], list[str]]:
    """The projects' features waiting on a person past the decision SLA and those stalled
    past the team's P85 — the `feature_waiting` / `feature_stalled` alerts themselves
    (`lifecycle_service.alert_facts` + `alerts.feature_alerts`), so the digest and the project
    alerts never disagree. Empty while `planning.lifecycle` is off."""
    from app.services import lifecycle_service
    from app.services.alerts import feature_alerts

    waiting: list[str] = []
    stalled: list[str] = []
    projects = (await session.execute(
        select(Project).where(col(Project.id).in_(project_ids)).order_by(col(Project.key))
    )).scalars().all() if project_ids else []
    for project in projects:
        for alert in feature_alerts(await lifecycle_service.alert_facts(session, project)):
            if alert.kind == "feature_waiting":
                waiting.append(alert.message)
            elif alert.kind == "feature_stalled":
                stalled.append(alert.message)
    return waiting, stalled


@router.get("/{initiative_id}/digest", response_model=InitiativeDigest)
async def initiative_digest(
    session: SessionDep, user: CurrentUser, initiative_id: int
) -> InitiativeDigest:
    """A manage-by-exception weekly health roll-up (leads with what needs attention). Reuses the
    rollup + forecast and adds open blockers + outcomes. Delivery (Slack/email) is a hook over
    this output, not built here (same posture as the alerts digest §I)."""
    rollup = await initiative_rollup(session, user, initiative_id)
    forecast = await initiative_forecast(session, user, initiative_id)

    pids = [p.id for p in rollup.projects]
    open_blockers = 0
    if pids:
        task_ids = [
            t
            for t in (
                await session.execute(select(col(Task.id)).where(col(Task.project_id).in_(pids)))
            ).scalars()
            if t is not None
        ]
        if task_ids:
            open_blockers = len(
                list(
                    (
                        await session.execute(
                            select(Blocker).where(
                                col(Blocker.task_id).in_(task_ids),
                                col(Blocker.resolved_at).is_(None),
                            )
                        )
                    ).scalars()
                )
            )

    outcomes = list(
        (
            await session.execute(
                select(Outcome).where(
                    Outcome.scope_level == "initiative", Outcome.scope_id == initiative_id
                )
            )
        ).scalars()
    )
    at_risk = [
        p.name
        for p in rollup.projects
        if (p.health in (ProjectHealth.at_risk, ProjectHealth.off_track))
        or p.risk_level in ("high", "critical")
    ]
    gates_waiting, parked_tasks = await _agent_work_waiting(
        session, [p.id for p in rollup.projects]
    )
    features_waiting, features_stalled = await _features_attention(session, pids)
    outcome_checks_due = [a.message for a in outcome_alerts(
        await outcome_alert_facts(session, project_ids=pids, initiative_ids=[initiative_id]),
        date.today())]
    inputs = digest_service.DigestInputs(
        name=rollup.initiative.name,
        generated_on=date.today(),
        on_track=rollup.on_track,
        target_date=rollup.initiative.target_date,
        project_end=rollup.project_end,
        p85_date=forecast.p85_date,
        forecast_sufficient=forecast.sufficient,
        risk_level=rollup.risk_level,
        drift_level=rollup.drift_level,
        avg_percent_complete=rollup.avg_percent_complete,
        completed_tasks=rollup.completed_tasks,
        total_tasks=rollup.total_tasks,
        open_decisions=rollup.open_decisions,
        open_blockers=open_blockers,
        at_risk_projects=at_risk,
        outcomes=[f"{o.statement} ({o.status})" for o in outcomes],
        gates_waiting=gates_waiting,
        parked_tasks=parked_tasks,
        doc_attention=await doc_graph.doc_attention_messages(
            session, DocScope.initiative, initiative_id
        ),
        features_waiting=features_waiting,
        features_stalled=features_stalled,
        outcome_checks_due=outcome_checks_due,
    )
    attention = digest_service.attention_items(inputs)
    return InitiativeDigest(
        initiative_id=initiative_id,
        name=inputs.name,
        generated_on=inputs.generated_on,
        headline=digest_service.headline(attention),
        on_track=rollup.on_track,
        risk_level=rollup.risk_level,
        drift_level=rollup.drift_level,
        p85_date=forecast.p85_date,
        open_blockers=open_blockers,
        open_decisions=rollup.open_decisions,
        attention=attention,
        outcomes=inputs.outcomes,
        features_waiting=features_waiting,
        features_stalled=features_stalled,
        outcome_checks_due=outcome_checks_due,
        markdown=digest_service.render_markdown(inputs, attention),
    )


@router.get("/{initiative_id}/critical-path", response_model=InitiativeCriticalPath)
async def initiative_critical_path(
    session: SessionDep, _: CurrentUser, initiative_id: int
) -> InitiativeCriticalPath:
    """The critical path across the initiative's sub-projects, including cross-project hand-offs.

    Built over the union of the initiative's tasks + dependencies (intra- and cross-project)
    with the same CPM as per-project scheduling — a structural critical path in working days."""
    initiative = await session.get(Initiative, initiative_id)
    if initiative is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Initiative not found")

    project_keys = {
        p.id: p.key
        for p in (
            await session.execute(
                select(Project).where(Project.initiative_id == initiative_id)
            )
        ).scalars().all()
        if p.id is not None
    }
    tasks = (
        list(
            (
                await session.execute(
                    select(Task).where(col(Task.project_id).in_(set(project_keys)))
                )
            ).scalars().all()
        )
        if project_keys
        else []
    )
    task_names = {t.id: t.name for t in tasks if t.id is not None}
    task_ids = set(task_names)
    deps = [
        d
        for d in (await session.execute(select(Dependency))).scalars().all()
        if d.predecessor_id in task_ids and d.successor_id in task_ids
    ]

    try:
        result = cross_project_critical_path(
            [
                CPTask(
                    id=t.id,
                    project_id=t.project_id,
                    duration=t.duration,
                    is_summary=t.type == TaskType.summary,
                )
                for t in tasks
                if t.id is not None
            ],
            [CPDep(d.predecessor_id, d.successor_id, d.type.value, d.lag) for d in deps],
        )
    except CycleError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    return InitiativeCriticalPath(
        initiative_id=initiative_id,
        total_working_days=result.total_working_days,
        spans_projects=result.spans_projects,
        tasks=[
            CriticalPathNode(
                task_id=n.task_id,
                name=task_names.get(n.task_id, f"#{n.task_id}"),
                project_id=n.project_id,
                project_key=project_keys.get(n.project_id, f"#{n.project_id}"),
                es=n.es,
                ef=n.ef,
                duration=n.duration,
            )
            for n in result.nodes
        ],
        handoffs=[
            CriticalPathHandoff(
                predecessor_id=h.predecessor_id,
                successor_id=h.successor_id,
                from_project_key=project_keys.get(h.from_project_id, f"#{h.from_project_id}"),
                to_project_key=project_keys.get(h.to_project_id, f"#{h.to_project_id}"),
            )
            for h in result.handoffs
        ],
    )


@router.get(
    "/{initiative_id}/forecast",
    response_model=ForecastResponse,
    dependencies=[FeatureGate("tracking.forecast")],
)
async def initiative_forecast(
    session: SessionDep, _: CurrentUser, initiative_id: int
) -> ForecastResponse:
    """Monte-Carlo completion forecast for the whole initiative — remaining items across all
    sub-projects, against the team's combined weekly throughput."""
    initiative = await session.get(Initiative, initiative_id)
    if initiative is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Initiative not found")
    project_ids = {
        p.id
        for p in (
            await session.execute(
                select(Project).where(Project.initiative_id == initiative_id)
            )
        ).scalars().all()
        if p.id is not None
    }
    tasks = (
        list(
            (
                await session.execute(select(Task).where(col(Task.project_id).in_(project_ids)))
            ).scalars().all()
        )
        if project_ids
        else []
    )
    leaves = leaves_of(tasks)
    remaining = sum(
        1
        for t in leaves
        if category_of_task(t) not in (StatusCategory.done, StatusCategory.cancelled)
        and t.percent_complete < 100
    )
    done_dates = completion_dates(
        await history_points(session, [t.id for t in leaves if t.id is not None])
    )
    today = date.today()
    result = monte_carlo_forecast(remaining, weekly_throughput(done_dates, today), today)
    return ForecastResponse(
        scope="initiative",
        id=initiative_id,
        sufficient=result.sufficient,
        reason=result.reason,
        remaining_items=result.remaining_items,
        history_weeks=result.history_weeks,
        trials=result.trials,
        p50_weeks=result.p50_weeks,
        p85_weeks=result.p85_weeks,
        p50_date=result.p50_date,
        p85_date=result.p85_date,
    )


def summaries_level(summaries: list[ProjectSummary], score: int, which: str) -> str:
    """The level string belonging to the sub-project that owns the max score (so the
    initiative's level matches its riskiest/most-drifted project rather than re-deriving)."""
    for s in summaries:
        value = s.risk_score if which == "risk" else s.drift_score
        level = s.risk_level if which == "risk" else s.drift_level
        if value == score:
            return level
    return "low"
