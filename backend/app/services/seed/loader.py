"""Turns the declarative demo catalog into a coherent set of rows, and resets it.

Everything routes through the ORM session so the data is identical across SQLite / Postgres /
MySQL. Projects are scheduled with the real CPM planner so the Gantt, critical path, baselines
and variance are genuine; status history / activity / risk snapshots are back-dated so the
time-series views (burndown, forecast, delivery metrics, risk timeline) have real trends.

Builders are generic — they read the per-project spec fields — so every project is fully
populated (architecture, ADRs, specs, risks, outcomes, docs, blockers, retros, activity).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from itertools import pairwise
from typing import Any, TypeVar

from sqlalchemy import and_, delete, func, or_, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import SQLModel, col, select

from app.connectors.demo import DEMO_JIRA_STATUSES
from app.connectors.tracker import tracker_enabled
from app.core.crypto import encrypt_token
from app.core.security import hash_password
from app.models.activity import ActivityEvent
from app.models.agent_token import AgentTokenRecord
from app.models.architecture import (
    ADRComment,
    ADRComponentLink,
    ADRFitnessFunction,
    ADRStakeholder,
    ArchitectureComponent,
    ArchitectureDecision,
    ComponentCodeBinding,
    ComponentLink,
    DriftEvent,
    DriftScan,
)
from app.models.base import (
    ActorKind,
    ADRCommentKind,
    ADRStatus,
    AgentIntake,
    ArtifactKind,
    BlockerCategory,
    BlockerSeverity,
    ClientRefEntity,
    CriterionSource,
    CriterionStatus,
    Delegation,
    DeliveryMethod,
    DocLinkEntity,
    DocLinkHealth,
    DocRelation,
    DocReviewStatus,
    DocScope,
    DocSource,
    DocStage,
    DocVisibility,
    GateKind,
    LeadershipNoteKind,
    LeadershipNoteStatus,
    LeadershipScope,
    LeadershipTargetKind,
    LeadRole,
    OutcomeScope,
    OutcomeStatus,
    ProjectHealth,
    ProposalAction,
    ProposalEntity,
    ProposalScope,
    Provider,
    RetrospectiveKind,
    Reversibility,
    RiskCategory,
    RiskGrade,
    RiskScope,
    RiskStatus,
    RuleScope,
    SpecStatus,
    SprintState,
    StatusCategory,
    StatusSource,
    SuiteMode,
    TaskType,
    TeamRole,
    TrackingMode,
    utcnow,
)
from app.models.doc import DocLink, DocReference, DocRevision
from app.models.draft import DraftPlan, DraftTask
from app.models.gate import Gate
from app.models.integration import (
    Connection,
    ExternalRef,
    PullRequest,
    TrackerBinding,
)
from app.models.leadership import InitiativeLead, LeadershipNote
from app.models.learning import DevProfile, ProjectRepository, SuiteLink
from app.models.lifecycle import FeatureStageEvent, ProductFeature
from app.models.notify import OutboundWebhook
from app.models.org import Pod, Team, TeamMember
from app.models.outcome import Outcome
from app.models.policy import DeliveryRule, StagePolicy
from app.models.project import (
    Baseline,
    Blocker,
    Dependency,
    Holiday,
    Initiative,
    Milestone,
    Project,
    RiskMitigation,
    RiskSnapshot,
    Task,
    TaskStatusHistory,
)
from app.models.proposal import Proposal, ProposalItem
from app.models.retro import Retrospective, RetrospectiveComment
from app.models.risk_register import RiskItem
from app.models.scenario import (
    Scenario,
    ScenarioAllocation,
    ScenarioAvailability,
    ScenarioDependency,
    ScenarioMilestone,
    ScenarioProject,
    ScenarioTask,
)
from app.models.spec import Spec, SpecCriterion
from app.models.sprint import Sprint
from app.models.team import Allocation, Engineer, EngineerAvailability, Role
from app.models.user import User
from app.models.work import TaskArtifact, WorkClaim, WorkEvent
from app.services import (
    client_refs,
    doc_kinds,
    drafts,
    lifecycle,
    sprint_service,
    tracker_links,
    tracker_sync,
    work_service,
    workflow,
)
from app.services import proposals as proposal_svc
from app.services import specs as spec_service
from app.services import sprints as sprint_metrics
from app.services.access import project_can_edit
from app.services.doc_urls import classify_doc_url
from app.services.org import team_project_ids
from app.services.planner import reschedule_project
from app.services.scenario_engine import snapshot_live_into_scenario
from app.services.seed import catalog
from app.services.seed.catalog import (
    Dataset,
    DocSpec,
    FeatureMoveSpec,
    FeatureSpec,
    ProjectSpec,
    ProposalItemSpec,
    ProposalSpec,
)
from app.services.seed.ecommerce import ECOMMERCE

M = TypeVar("M", bound=SQLModel)

_DONE = "Done"
_PERCENT = {"To Do": 0.0, "In Progress": 40.0, "In Review": 75.0, "Done": 100.0}


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
async def _add(session: AsyncSession, obj: M) -> M:
    session.add(obj)
    await session.flush()
    return obj


def _req(value: int | None) -> int:
    assert value is not None
    return value


def _today() -> date:
    return date.today()


def _weeks(base: date, n: int) -> date:
    return base + timedelta(weeks=n)


def _check_at(base: date, days: int | None) -> date | None:
    return None if days is None else base + timedelta(days=days)


def _clone_of(
    refs: _Refs, project_key: str, by_live: dict[int, ScenarioTask], name: str
) -> ScenarioTask | None:
    """The scenario task cloned from the live task `name` in `project_key` (None if not found)."""
    live = refs.tasks[project_key].get(name)
    if live is None or live.id is None:
        return None
    return by_live.get(live.id)


def _risk_level(score: int) -> str:
    if score >= 75:
        return "critical"
    if score >= 50:
        return "high"
    if score >= 30:
        return "moderate"
    return "low"


def _lifecycle(status: str, entered_days_ago: int) -> tuple[int, list[tuple[str | None, str, int]]]:
    """(created_days_ago, status transitions as (from, to, days_ago)) for a leaf's history."""
    if status == "In Progress":
        return entered_days_ago + 8, [("To Do", "In Progress", entered_days_ago)]
    if status == "In Review":
        return entered_days_ago + 12, [
            ("To Do", "In Progress", entered_days_ago + 6),
            ("In Progress", "In Review", entered_days_ago),
        ]
    if status == _DONE:
        return entered_days_ago + 16, [
            ("To Do", "In Progress", entered_days_ago + 12),
            ("In Progress", "In Review", entered_days_ago + 4),
            ("In Review", _DONE, entered_days_ago),
        ]
    return 5, []  # To Do: created recently, no history yet


# --------------------------------------------------------------------------- #
# Reset
# --------------------------------------------------------------------------- #
async def clear_all_data(session: AsyncSession, keep_user_ids: set[int]) -> None:
    """Wipe every domain table. Users are removed too (full reset) except `keep_user_ids`
    (the acting admin + the configured superuser) so the operator stays logged in."""
    # Self-references first: MySQL and MariaDB check a table's own foreign keys row by row.
    for table in SQLModel.metadata.sorted_tables:
        for fk in table.foreign_keys:
            if fk.column.table is table:
                await session.execute(update(table).values({fk.parent.name: None}))
    await session.flush()

    for table in reversed(SQLModel.metadata.sorted_tables):
        if table.name == User.__tablename__ and keep_user_ids:
            await session.execute(delete(table).where(table.c.id.notin_(keep_user_ids)))
        else:
            await session.execute(delete(table))
    await session.commit()


# --------------------------------------------------------------------------- #
# References threaded through the build
# --------------------------------------------------------------------------- #
@dataclass
class _Refs:
    ds: Dataset = ECOMMERCE
    users: dict[str, User] = field(default_factory=dict)
    engineers: dict[str, Engineer] = field(default_factory=dict)
    roles: dict[str, Role] = field(default_factory=dict)
    initiatives: dict[str, Initiative] = field(default_factory=dict)
    projects: dict[str, Project] = field(default_factory=dict)
    tasks: dict[str, dict[str, Task]] = field(default_factory=dict)  # project_key -> name -> Task
    leaf_order: dict[str, list[Task]] = field(default_factory=dict)  # project_key -> leaves

    teams: dict[str, Team] = field(default_factory=dict)
    pods: dict[str, Pod] = field(default_factory=dict)  # pod name -> Pod (unique per dataset)

    def eng(self, name: str | None) -> int | None:
        if name is None:
            return None
        engineer = self.engineers.get(name)
        return engineer.id if engineer else None


# --------------------------------------------------------------------------- #
# People + initiatives
# --------------------------------------------------------------------------- #
async def _build_users(session: AsyncSession, refs: _Refs) -> None:
    existing = {u.email: u for u in (await session.execute(select(User))).scalars().all()}
    for spec in refs.ds.users:
        if spec.email in existing:
            refs.users[spec.email] = existing[spec.email]
            continue
        refs.users[spec.email] = await _add(session, User(
            email=spec.email, hashed_password=hash_password(catalog.DEMO_PASSWORD),
            full_name=spec.full_name, role=spec.role, function=spec.function,
        ))


async def _build_team(session: AsyncSession, refs: _Refs) -> None:
    for name in refs.ds.team_roles:
        refs.roles[name] = await _add(session, Role(name=name))
    for spec in refs.ds.engineers:
        user = refs.users.get(spec.user_email) if spec.user_email else None
        refs.engineers[spec.name] = await _add(session, Engineer(
            name=spec.name, email=spec.user_email, title=spec.title,
            role_id=refs.roles[spec.role_name].id, user_id=user.id if user else None,
            skill_tags=list(spec.skill_tags), github_login=spec.github_login,
            timezone=spec.timezone, committed_hours_per_week=spec.committed_hours_per_week,
        ))
    today = _today()
    for av in refs.ds.availability:
        eng_id = refs.eng(av.engineer)
        if eng_id is None:
            continue
        await _add(session, EngineerAvailability(
            engineer_id=eng_id, start_date=_weeks(today, av.start_weeks),
            end_date=_weeks(today, av.end_weeks), capacity_factor=av.capacity_factor,
            note=av.note,
        ))


async def _build_teams(session: AsyncSession, refs: _Refs) -> None:
    """Teams → pods → director/manager seats (USER_FLOWS §R6)."""
    for spec in refs.ds.teams:
        team = await _add(session, Team(key=spec.key, name=spec.name,
                                        description=spec.description))
        refs.teams[spec.key] = team
        for pod_name in spec.pods:
            refs.pods[pod_name] = await _add(session, Pod(team_id=_req(team.id), name=pod_name))
        for role, names in ((TeamRole.director, spec.directors),
                            (TeamRole.manager, spec.managers)):
            for name in names:
                eng_id = refs.eng(name)
                if eng_id is not None:
                    await _add(session, TeamMember(team_id=_req(team.id), engineer_id=eng_id,
                                                   role=role))


_POINT_SCALE = ((1, 1.0), (2, 2.0), (3, 3.0), (5, 5.0), (8, 8.0))


def _points_for(duration: int) -> float:
    for limit, points in _POINT_SCALE:
        if duration <= limit:
            return points
    return 13.0


async def _build_sprints(session: AsyncSession, refs: _Refs) -> None:
    """Delivery methods (USER_FLOWS §C11): each team gets its method; a sprint team gets story
    points on its tasks and five two-week sprints — three completed (with commitment, carry-over
    and a velocity trend), one active, one planned — whose membership history is back-dated so
    the sprint report, velocity and forecast have data."""
    today = _today()
    for spec in refs.ds.teams:
        team = refs.teams[spec.key]
        team.delivery_method = spec.delivery_method
        if spec.delivery_method == DeliveryMethod.kanban.value:
            continue
        team_id = _req(team.id)
        project_ids = set(await team_project_ids(session, team_id))
        leaves = [
            t
            for key, tasks in refs.tasks.items()
            if refs.projects[key].id in project_ids
            for t in tasks.values()
            if t.type == TaskType.task
        ]
        for task in leaves:
            task.story_points = _points_for(task.duration)
        length = team.sprint_length_days
        first = today - timedelta(days=length * 3 + 7)
        sprints: list[Sprint] = []
        for i in range(5):
            start = first + timedelta(days=length * i)
            end = start + timedelta(days=length - 1)
            state = (
                SprintState.completed if end < today
                else SprintState.active if start <= today
                else SprintState.planned
            )
            sprints.append(await _add(session, Sprint(
                team_id=team_id, name=f"{spec.key} Sprint {i + 1}", start_date=start,
                end_date=end, state=state.value,
                goal=("Ship the next delivery-promise slice" if i % 2 else
                      "Burn down operational risk before peak"),
            )))
        completed = [s for s in sprints if s.state == SprintState.completed.value]
        active = next((s for s in sprints if s.state == SprintState.active.value), None)
        planned = next((s for s in sprints if s.state == SprintState.planned.value), None)

        done_on: dict[int, date] = {}
        for row in (
            await session.execute(
                select(TaskStatusHistory).where(
                    col(TaskStatusHistory.task_id).in_([t.id for t in leaves]),
                    TaskStatusHistory.to_category == StatusCategory.done.value,
                )
            )
        ).scalars().all():
            done_on[row.task_id] = max(done_on.get(row.task_id, date.min),
                                       row.changed_at.date())

        def at(day: date) -> datetime:
            return datetime.combine(day, datetime.min.time())

        for task in leaves:
            assert task.id is not None and active is not None
            finished = done_on.get(task.id)
            home = next(
                (s for s in completed
                 if finished is not None and s.start_date is not None and s.end_date is not None
                 and s.start_date <= finished <= s.end_date),
                None,
            )
            if home is not None and home.start_date is not None:
                index = sprints.index(home)
                if task.id % 4 == 0 and index > 0:  # carried over from the sprint before
                    prev = sprints[index - 1]
                    assert prev.start_date is not None and prev.end_date is not None
                    sprint_service.record_membership(
                        session, task, prev, source=StatusSource.canopy, author="canopy",
                        at=at(prev.start_date - timedelta(days=1)))
                    sprint_service.record_membership(
                        session, task, home, source=StatusSource.canopy, author="canopy",
                        at=at(prev.end_date))
                else:
                    sprint_service.record_membership(
                        session, task, home, source=StatusSource.canopy, author="canopy",
                        at=at(home.start_date - timedelta(days=1)))
            elif finished is None and active.start_date is not None:
                category = workflow.category_of_task(task)
                if category == StatusCategory.in_progress or task.id % 3 == 0:
                    joined = (active.start_date - timedelta(days=1)
                              if category == StatusCategory.in_progress
                              else active.start_date + timedelta(days=2))  # scope added
                    sprint_service.record_membership(
                        session, task, active, source=StatusSource.canopy, author="canopy",
                        at=at(joined))
                elif planned is not None and task.id % 3 == 1:
                    sprint_service.record_membership(
                        session, task, planned, source=StatusSource.canopy, author="canopy",
                        at=at(today))
        await session.flush()

        for sprint in [*completed, active]:
            if sprint is None or sprint.start_date is None or sprint.end_date is None:
                continue
            items, _ = await sprint_service.sprint_items(session, sprint, "points")
            totals = sprint_metrics.sprint_totals(sprint.start_date, sprint.end_date, items)
            sprint.estimate_unit = "points"
            sprint.committed = totals.committed
            sprint.started_at = at(sprint.start_date)
            if sprint.state == SprintState.completed.value:
                sprint.completed = totals.completed
                sprint.completed_at = at(sprint.end_date)
        await session.flush()


async def _build_initiatives(session: AsyncSession, refs: _Refs) -> None:
    today = _today()
    for spec in refs.ds.initiatives:
        init = await _add(session, Initiative(
            key=spec.key, name=spec.name, outcome_statement=spec.outcome_statement,
            start_date=_weeks(today, -10), target_date=_weeks(today, spec.target_weeks_ahead),
            owner_engineer_id=refs.eng(spec.owner_engineer), tags=list(spec.tags),
            health=ProjectHealth(spec.health) if spec.health else None,
            status_note=spec.status_note, status_updated_at=utcnow(),
            team_id=refs.teams[spec.team_key].id if spec.team_key in refs.teams else None,
        ))
        refs.initiatives[spec.key] = init
        for eng_name, lead_role in spec.leads:
            eng_id = refs.eng(eng_name)
            if eng_id is not None:
                await _add(session, InitiativeLead(
                    initiative_id=_req(init.id), engineer_id=eng_id,
                    lead_role=LeadRole(lead_role)))
    await _build_initiative_extras(session, refs)


async def _build_initiative_extras(session: AsyncSession, refs: _Refs) -> None:
    today = _today()
    for spec in refs.ds.initiatives:
        init = refs.initiatives[spec.key]
        iid = _req(init.id)
        for o in spec.outcomes:
            await _add(session, Outcome(
                scope_level=OutcomeScope.initiative, scope_id=iid, statement=o.statement,
                metric=o.metric, unit=o.unit, baseline_value=o.baseline, target_value=o.target,
                current_value=o.current, status=OutcomeStatus(o.status),
                target_date=_weeks(today, o.target_weeks), owner_engineer_id=refs.eng(o.owner),
                check_at=_check_at(today, o.check_days),
            ))
        for r in spec.risks:
            await _add(session, RiskItem(
                scope_level=RiskScope.initiative, scope_id=iid, title=r.title,
                category=RiskCategory(r.category), probability=RiskGrade(r.probability),
                impact=RiskGrade(r.impact), status=RiskStatus(r.status),
                owner_engineer_id=refs.eng(r.owner), mitigation=r.mitigation,
                contingency=r.contingency,
                target_resolution_date=_weeks(today, r.target_weeks) if r.target_weeks else None,
            ))
        for d in spec.docs:
            await _add_doc(session, refs, d, DocScope.initiative, iid)


# --------------------------------------------------------------------------- #
# Projects — schedule + per-project rich content
# --------------------------------------------------------------------------- #
async def _build_projects(session: AsyncSession, refs: _Refs) -> None:
    for spec in refs.ds.projects:
        await _build_one_project(session, refs, spec)

    # Cross-project hand-offs within an initiative (drive the cross-project critical path).
    for (pk_pred, t_pred), (pk_succ, t_succ) in refs.ds.cross_project_handoffs:
        pred = refs.tasks[pk_pred].get(t_pred)
        succ = refs.tasks[pk_succ].get(t_succ)
        if pred is not None and succ is not None:
            await _add(session, Dependency(
                predecessor_id=_req(pred.id), successor_id=_req(succ.id)))

    await _baseline_flagship(session, refs)


async def _build_one_project(session: AsyncSession, refs: _Refs, spec: ProjectSpec) -> None:
    today = _today()
    init = refs.initiatives.get(spec.initiative_key) if spec.initiative_key else None
    project = await _add(session, Project(
        key=spec.key, name=spec.name, description=spec.description,
        initiative_id=init.id if init else None,
        pod_id=refs.pods[spec.pod].id if spec.pod in refs.pods else None,
        owner_engineer_id=refs.eng(spec.owner),
        start_date=_weeks(today, -spec.start_weeks_ago),
        target_date=_weeks(today, spec.target_weeks_ahead), skip_weekends=spec.skip_weekends,
        tags=list(spec.tags), health=ProjectHealth(spec.health) if spec.health else None,
        status_note=spec.status_note, status_updated_at=utcnow(),
    ))
    pid = _req(project.id)
    refs.projects[spec.key] = project
    refs.tasks[spec.key] = {}
    leaves: list[Task] = []

    for phase in spec.phases:
        summary = await _add(session, Task(
            project_id=pid, name=phase.name, type=TaskType.summary, duration=0))
        await workflow.assign_native_key(session, summary)
        for ts in phase.tasks:
            task = await _add(session, Task(
                project_id=pid, parent_id=summary.id, name=ts.name,
                type=TaskType.milestone if ts.milestone else TaskType.task, duration=ts.duration,
                tags=list(ts.tags), assignee_engineer_id=refs.eng(ts.assignee),
                estimate_optimistic=ts.estimate[0] if ts.estimate else None,
                estimate_likely=ts.estimate[1] if ts.estimate else None,
                estimate_pessimistic=ts.estimate[2] if ts.estimate else None,
                deadline=_weeks(today, ts.deadline_weeks) if ts.deadline_weeks else None,
            ))
            await workflow.assign_native_key(session, task)
            refs.tasks[spec.key][ts.name] = task
            leaves.append(task)

    for prev, nxt in pairwise(leaves):
        await _add(session, Dependency(
            predecessor_id=_req(prev.id), successor_id=_req(nxt.id)))
    refs.leaf_order[spec.key] = leaves

    for ms in spec.milestones:
        await _add(session, Milestone(
            project_id=pid, name=ms.name, target_date=_weeks(today, ms.target_weeks),
            status=ms.status))
    if spec.skip_weekends:
        await _add(session, Holiday(project_id=pid, day=_weeks(today, 3), name="Company holiday"))

    await reschedule_project(session, pid)
    await _apply_lifecycle(session, refs, spec)

    comps = await _build_project_arch(session, refs, spec, pid)
    adrs = await _build_project_adrs(session, refs, spec, pid, comps)
    for phase in spec.phases:  # decision → work traceability (the ledger follows these)
        for ts in phase.tasks:
            if ts.implements and ts.implements in adrs:
                refs.tasks[spec.key][ts.name].implements_adr_id = adrs[ts.implements].id
    await _build_project_drift(session, spec, pid, comps, adrs)
    specs = await _build_project_specs(session, refs, spec, pid, adrs)
    await _build_project_risk(session, refs, spec, pid)
    await _build_project_outcomes(session, refs, spec, pid)
    await _build_project_docs(session, refs, spec, pid, adrs, specs)
    await _build_project_blockers(session, refs, spec)
    await _build_project_retro(session, refs, spec, pid, comps)
    await _build_project_draft(session, refs, spec, pid, specs)
    await _build_project_activity(session, spec, pid, comps)


async def _apply_lifecycle(session: AsyncSession, refs: _Refs, spec: ProjectSpec) -> None:
    base = utcnow()
    columns = workflow.default_view().columns
    for phase in spec.phases:
        for ts in phase.tasks:
            # Milestones are leaves too: they get a status (and history) so they sit on the
            # board like any card instead of in the "(no status)" inbox.
            task = refs.tasks[spec.key][ts.name]
            created_days, transitions = _lifecycle(ts.status, ts.entered_days_ago)
            task.created_at = base - timedelta(days=created_days)
            author = ts.assignee or "canopy"
            # Through the one status write path, back-dated: the task enters To Do when it is
            # created, then walks its lifecycle — each step stamped with its category.
            steps = [("To Do", created_days), *[(to, days) for _, to, days in transitions]]
            for to_status, days_ago in steps:
                workflow.record_transition(
                    session, task, to_status,
                    category=workflow.resolve_category(to_status, columns=columns),
                    source=StatusSource.canopy, author=author,
                    at=base - timedelta(days=days_ago),
                )
            task.percent_complete = _PERCENT.get(ts.status, 0.0)
            await session.flush()
    # The seed places its features at their stages itself; nothing follows these back-dated
    # moves.
    lifecycle.take_story_events(session.info)


async def _build_project_arch(
    session: AsyncSession, refs: _Refs, spec: ProjectSpec, pid: int
) -> dict[str, ArchitectureComponent]:
    comps: dict[str, ArchitectureComponent] = {}
    for c in spec.components:
        comps[c.name] = await _add(session, ArchitectureComponent(
            project_id=pid, name=c.name, kind=c.kind, tier=c.tier, criticality=c.criticality,
            owner_engineer_id=refs.eng(c.owner),
            description=f"The {c.name} component.",
        ))
    for link in spec.component_links:
        if link.source in comps and link.target in comps:
            await _add(session, ComponentLink(
                source_id=_req(comps[link.source].id), target_id=_req(comps[link.target].id),
                kind=link.kind))
    for b in spec.bindings:
        if b.component in comps:
            await _add(session, ComponentCodeBinding(
                component_id=_req(comps[b.component].id), path_glob=b.path_glob,
                module_prefix=b.module_prefix))
    return comps


async def _build_project_adrs(
    session: AsyncSession, refs: _Refs, spec: ProjectSpec, pid: int,
    comps: dict[str, ArchitectureComponent],
) -> dict[str, ArchitectureDecision]:
    base = utcnow()
    today = _today()
    adrs: dict[str, ArchitectureDecision] = {}
    for i, a in enumerate(spec.adrs, start=1):
        adr = await _add(session, ArchitectureDecision(
            project_id=pid, number=i, title=a.title, status=ADRStatus(a.status),
            reversibility=Reversibility(a.reversibility) if a.reversibility else None,
            context=a.context, decision=a.decision, consequences=a.consequences,
            alternatives=list(a.alternatives), decision_owner_id=refs.eng(a.owner),
            proposed_by_id=refs.eng(a.proposer),
            decide_by=_weeks(today, a.decide_by_weeks) if a.decide_by_weeks is not None else None,
            created_at=base - timedelta(days=a.created_days_ago),
        ))
        adrs[a.title] = adr
        for comp_name in a.components:
            if comp_name in comps:
                await _add(session, ADRComponentLink(
                    adr_id=_req(adr.id), component_id=_req(comps[comp_name].id)))
        for sh in a.stakeholders:
            eng_id = refs.eng(sh)
            if eng_id is not None:
                await _add(session, ADRStakeholder(adr_id=_req(adr.id), engineer_id=eng_id))
        for c in a.comments:
            await _add(session, ADRComment(
                adr_id=_req(adr.id), engineer_id=refs.eng(c.author), author_name=c.author,
                body=c.body, kind=ADRCommentKind(c.kind)))
        if a.fitness and a.fitness.source in comps and a.fitness.target in comps:
            await _add(session, ADRFitnessFunction(
                adr_id=_req(adr.id), kind=a.fitness.kind,
                source_component_id=_req(comps[a.fitness.source].id),
                target_component_id=_req(comps[a.fitness.target].id),
                description=a.fitness.description))
    return adrs


async def _build_project_drift(
    session: AsyncSession, spec: ProjectSpec, pid: int, comps: dict[str, ArchitectureComponent],
    adrs: dict[str, ArchitectureDecision],
) -> None:
    if not spec.drift:
        return
    for n, d in enumerate(spec.drift):
        ids = [_req(comps[c].id) for c in d.components if c in comps]
        rule_key = f"{spec.key.lower()}:{d.kind}:{n}"
        if d.adr in adrs:  # the drift scan's own keys, which the traceability ledger reads
            if d.kind == "unimplemented_adr":
                rule_key = f"adr_unimplemented:{adrs[d.adr].number}"
            elif d.kind == "fitness_violation":
                rule = (await session.execute(select(ADRFitnessFunction).where(
                    ADRFitnessFunction.adr_id == adrs[d.adr].id))).scalars().first()
                if rule is not None:
                    rule_key = f"fitness:{rule.id}"
        await _add(session, DriftEvent(
            project_id=pid, kind=d.kind, rule_key=rule_key,
            summary=d.summary, detail=d.detail, suspected_cause=d.suspected_cause,
            affected_component_ids=ids, status=d.status))
    await _add(session, DriftScan(project_id=pid, finding_count=len(spec.drift)))


async def _build_project_specs(
    session: AsyncSession, refs: _Refs, spec: ProjectSpec, pid: int,
    adrs: dict[str, ArchitectureDecision],
) -> dict[str, Spec]:
    built: dict[str, Spec] = {}
    for s in spec.specs:
        adr = adrs.get(s.adr_title) if s.adr_title else None
        spec_row = await _add(session, Spec(
            project_id=pid, title=s.title, problem=s.problem, context=s.context,
            out_of_scope=s.out_of_scope, status=SpecStatus(s.status),
            owner_engineer_id=refs.eng(s.owner), adr_id=adr.id if adr else None,
            source_url=s.source_url))
        built[s.title] = spec_row
        for tname in s.task_names:
            task = refs.tasks[spec.key].get(tname)
            if task is not None:
                task.spec_id = spec_row.id
        # Stories then criteria, through the services the API calls (C3): each takes its
        # reference there (S-1; AC-1.1 under a story, AC-0.1 feature-wide, AC-1 without stories).
        stories: dict[str, int] = {}
        for st in s.stories:
            task = refs.tasks[spec.key].get(st.task) if st.task else None
            story = await spec_service.add_story(
                session, spec_row, title=st.title, priority=st.priority,
                narrative_text=spec_service.narrative(st.as_a, st.i_want, st.so_that),
                task_id=task.id if task is not None else None)
            stories[st.title] = _req(story.id)
        for i, c in enumerate(s.criteria):
            if c.story is not None and c.story not in stories:
                continue  # tests/test_demo_seed.py pins that every criterion's story exists
            criterion = await spec_service.add_criterion(
                session, spec_row, text=c.text, verification=c.verification, sort_order=i,
                story_id=stories[c.story] if c.story is not None else None, kind=c.kind,
                priority=c.priority, design_ref=c.design_ref)
            # A verdict and its evidence go through their one writer, which keeps the history.
            evidence: dict[str, Any] = {}
            if c.evidence_url is not None:
                evidence["evidence_url"] = c.evidence_url
            if c.evidence_note is not None:
                evidence["evidence_note"] = c.evidence_note
            if c.case_refs:
                evidence["case_refs"] = list(c.case_refs)
            await spec_service.set_criterion_status(
                session, criterion, CriterionStatus(c.status),
                by=spec_service.Verdictor(kind=ActorKind.system.value),
                source=CriterionSource.seed, **evidence)
        await session.flush()
    return built


async def _build_project_risk(
    session: AsyncSession, refs: _Refs, spec: ProjectSpec, pid: int
) -> None:
    today = _today()
    for r in spec.risks:
        await _add(session, RiskItem(
            scope_level=RiskScope.project, scope_id=pid, title=r.title,
            category=RiskCategory(r.category), probability=RiskGrade(r.probability),
            impact=RiskGrade(r.impact), status=RiskStatus(r.status),
            owner_engineer_id=refs.eng(r.owner), mitigation=r.mitigation,
            contingency=r.contingency,
            target_resolution_date=_weeks(today, r.target_weeks) if r.target_weeks else None,
        ))
    for m in spec.mitigations:
        await _add(session, RiskMitigation(
            project_id=pid, indicator_key=m.indicator_key, note=m.note,
            owner_engineer_id=refs.eng(m.owner), resolved=m.resolved,
            check_in=_weeks(today, m.check_in_weeks) if m.check_in_weeks is not None else None,
        ))
    # Weekly risk snapshots so the timeline trends (higher band for at-risk projects).
    base = utcnow()
    high = spec.health == "at_risk"
    scores = [70, 66, 62, 59, 56, 53] if high else [52, 49, 46, 44, 41, 38]
    for weeks_ago, score in enumerate(reversed(scores)):
        await _add(session, RiskSnapshot(
            project_id=pid, score=score, level=_risk_level(score),
            created_at=base - timedelta(weeks=weeks_ago)))


async def _build_project_outcomes(
    session: AsyncSession, refs: _Refs, spec: ProjectSpec, pid: int
) -> None:
    today = _today()
    for o in spec.outcomes:
        await _add(session, Outcome(
            scope_level=OutcomeScope.project, scope_id=pid, statement=o.statement,
            metric=o.metric, unit=o.unit, baseline_value=o.baseline, target_value=o.target,
            current_value=o.current, status=OutcomeStatus(o.status),
            target_date=_weeks(today, o.target_weeks), owner_engineer_id=refs.eng(o.owner),
            check_at=_check_at(today, o.check_days)))


async def _add_doc(
    session: AsyncSession, refs: _Refs, d: DocSpec, scope_level: DocScope, scope_id: int
) -> DocReference:
    """One seeded document: classified from its URL like a registration, with its review
    state, version log and (for a personal doc) its owner."""
    info = classify_doc_url(d.url, strict=False)
    kind = await doc_kinds.ensure_kind(session, d.kind)
    if d.kind_stage:
        await doc_kinds.update_kind(session, kind, stage=DocStage(d.kind_stage))
    owner = refs.users.get(d.personal_for) if d.personal_for else None
    approved = d.review_status == DocReviewStatus.approved.value
    doc = await _add(session, DocReference(
        scope_level=scope_level, scope_id=scope_id, kind=kind, title=d.title, url=info.url,
        source=DocSource(d.source).value, provider=info.provider.value,
        external_id=info.external_id,
        format=d.format or (info.format_hint.value if info.format_hint else "other"),
        private_to_user_id=owner.id if owner is not None else None,
        visibility=d.visibility or DocVisibility.unknown.value,
        review_status=DocReviewStatus(d.review_status).value if d.review_status else None,
        current_version=d.version,
        approved_version=d.approved_version if approved else None,
        approved_at=utcnow() - timedelta(days=12) if approved else None,
        summary=d.summary,
        link_health=DocLinkHealth.ok if d.version else DocLinkHealth.unchecked,
        last_checked_at=utcnow() - timedelta(days=2) if d.version else None,
        # When its review was asked (a feature waiting on it counts from it).
        review_requested_at=(
            utcnow() - timedelta(days=d.review_asked_days_ago or 0)
            if d.review_status == DocReviewStatus.in_review.value else None
        ),
    ))
    versions = [v for v in (d.approved_version, d.version) if v]
    for i, version in enumerate(dict.fromkeys(versions)):
        await _add(session, DocRevision(
            doc_id=_req(doc.id), version=version, source="session",
            change_summary="Approved for build" if version == d.approved_version else
            ("Revised after review feedback" if i else None),
        ))
    return doc


async def _build_project_docs(
    session: AsyncSession, refs: _Refs, spec: ProjectSpec, pid: int,
    adrs: dict[str, ArchitectureDecision], specs: dict[str, Spec],
) -> None:
    milestones = {
        m.name: m for m in (
            await session.execute(select(Milestone).where(Milestone.project_id == pid))
        ).scalars().all()
    }
    for d in spec.docs:
        scope_level = DocScope.project
        scope_id = pid
        if d.task_name:
            task = refs.tasks[spec.key].get(d.task_name)
            if task is not None:
                scope_level, scope_id = DocScope.task, _req(task.id)
        doc = await _add_doc(session, refs, d, scope_level, scope_id)
        for link in d.links:
            target_id: int | None = None
            if link.entity_type == DocLinkEntity.task:
                linked_task = refs.tasks[spec.key].get(link.name)
                target_id = linked_task.id if linked_task is not None else None
            elif link.entity_type == DocLinkEntity.decision:
                adr = adrs.get(link.name)
                target_id = adr.id if adr is not None else None
            elif link.entity_type == DocLinkEntity.spec:
                spec_row = specs.get(link.name)
                target_id = spec_row.id if spec_row is not None else None
            elif link.entity_type == DocLinkEntity.milestone:
                milestone = milestones.get(link.name)
                target_id = milestone.id if milestone is not None else None
            if target_id is None:
                continue
            basis = link.relation == DocRelation.basis.value
            pin = (d.approved_version or d.version) if basis else None
            await _add(session, DocLink(
                doc_id=_req(doc.id), entity_type=link.entity_type, entity_id=target_id,
                relation=DocRelation(link.relation).value, pinned_version=pin,
                pinned_at=utcnow() - timedelta(days=12) if pin else None,
            ))


async def _build_project_blockers(
    session: AsyncSession, refs: _Refs, spec: ProjectSpec
) -> None:
    base = utcnow()
    today = _today()
    for b in spec.blockers:
        task = refs.tasks[spec.key].get(b.task_name)
        if task is None:
            continue
        await _add(session, Blocker(
            task_id=_req(task.id), reason=b.reason, category=BlockerCategory(b.category),
            severity=BlockerSeverity(b.severity), owner_engineer_id=refs.eng(b.owner),
            raised_by_engineer_id=refs.eng(b.raised_by),
            needed_by=_weeks(today, b.needed_weeks) if b.needed_weeks is not None else None,
            created_at=base - timedelta(days=b.created_days_ago),
            resolved_at=(base - timedelta(days=max(b.created_days_ago - 6, 1)))
            if b.resolved else None,
        ))


async def _build_project_retro(
    session: AsyncSession, refs: _Refs, spec: ProjectSpec, pid: int,
    comps: dict[str, ArchitectureComponent],
) -> None:
    if spec.retro is None:
        return
    r = spec.retro
    ids = [_req(comps[c].id) for c in r.components if c in comps]
    retro = await _add(session, Retrospective(
        project_id=pid, title=r.title, kind=RetrospectiveKind(r.kind), body=r.body,
        status="open", affected_component_ids=ids))
    for c in r.comments:
        await _add(session, RetrospectiveComment(
            retrospective_id=_req(retro.id), engineer_id=refs.eng(c.author), author_name=c.author,
            body=c.body))


async def _build_project_draft(
    session: AsyncSession, refs: _Refs, spec: ProjectSpec, pid: int, specs: dict[str, Spec],
) -> None:
    """The project's draft plan: an epic over its draft tasks, each with the spec story it
    delivers, the dependencies between them, and the client reference the session that
    drafted it gave (C3) — stories and dependencies checked by the services the API calls."""
    if spec.draft is None:
        return
    d = spec.draft
    plan = await _add(session, DraftPlan(
        project_id=pid, title=d.title, description=d.description, status="draft",
        source="Planning doc / PRD"))
    epic = await _add(session, DraftTask(
        plan_id=_req(plan.id), name=d.epic, type=TaskType.summary, estimate_days=0, sort_order=0))
    stories = {
        story.title: story for story in await spec_service.stories_of(
            session, [_req(s.id) for s in specs.values()])
    }
    made: dict[str, int] = {}
    for i, t in enumerate(d.tasks, start=1):
        story = stories.get(t.story) if t.story else None
        if story is not None:
            await drafts.check_story(session, plan, story.id)  # one draft task per story
        task = await _add(session, DraftTask(
            plan_id=_req(plan.id), parent_id=epic.id, name=t.name, type=TaskType(t.type),
            estimate_days=t.estimate_days, story_points=t.story_points, sort_order=i,
            story_id=story.id if story is not None else None))
        made[t.name] = _req(task.id)
    for dep in d.dependencies:
        if dep.predecessor in made and dep.successor in made:
            await drafts.add_dependency(
                session, plan, predecessor_id=made[dep.predecessor],
                successor_id=made[dep.successor], type_=dep.type, lag=dep.lag)
    maker = refs.users.get(d.made_by) if d.made_by else None
    if d.client_ref and maker is not None:
        client_refs.remember(
            session, client_refs.key(ClientRefEntity.draft_plan, d.client_ref,
                                     d.client_namespace),
            plan.id, _req(maker.id), None)
        await session.flush()


async def _build_project_activity(
    session: AsyncSession, spec: ProjectSpec, pid: int, comps: dict[str, ArchitectureComponent]
) -> None:
    base = utcnow()
    component_id = next((_req(c.id) for c in comps.values()), None)
    for w in range(spec.deploy_weeks):
        await _add(session, ActivityEvent(
            project_id=pid, kind="deploy", summary=f"Deployed {spec.key.lower()} build #{120 + w}",
            source="ci", component_id=component_id, reference=f"deploy-{spec.key}-{120 + w}",
            created_at=base - timedelta(weeks=w, hours=2)))
    for inc in spec.incidents:
        comp_id = (
            _req(comps[inc.component].id) if inc.component and inc.component in comps else None
        )
        await _add(session, ActivityEvent(
            project_id=pid, kind="incident_open", summary=inc.summary, source="ci",
            component_id=comp_id, created_at=base - timedelta(days=inc.opened_days_ago)))
        await _add(session, ActivityEvent(
            project_id=pid, kind="incident_close", summary=f"Resolved: {inc.summary}",
            source="ci", component_id=comp_id,
            created_at=base - timedelta(days=inc.opened_days_ago, hours=-inc.recovered_hours)))
    if spec.incidents:
        await _add(session, ActivityEvent(
            project_id=pid, kind="build_failure", summary="CI failed on a flaky integration test",
            source="ci", created_at=base - timedelta(days=8)))


async def _baseline_flagship(session: AsyncSession, refs: _Refs) -> None:
    project = refs.projects[refs.ds.flagship_key]
    pid = _req(project.id)
    tasks = refs.leaf_order[refs.ds.flagship_key]
    for t in tasks:
        t.baseline_start = t.start
        t.baseline_end = t.end
    await session.flush()
    await _add(session, Baseline(
        project_id=pid, note="Plan-of-record committed at architecture sign-off.",
        task_count=len(tasks), project_end=max((t.end for t in tasks if t.end), default=None)))
    in_flight = refs.tasks[refs.ds.flagship_key].get(refs.ds.baseline_inflight_task)
    if in_flight is not None:
        in_flight.duration += 4
        await session.flush()
        await reschedule_project(session, pid)


async def _build_allocations(session: AsyncSession, refs: _Refs) -> None:
    for eng_name, project_key, pct in refs.ds.allocations:
        eng_id = refs.eng(eng_name)
        project = refs.projects.get(project_key)
        if eng_id is None or project is None:
            continue
        await _add(session, Allocation(
            engineer_id=eng_id, project_id=project.id, percent_allocation=pct,
            start_date=project.start_date, end_date=project.target_date))


# --------------------------------------------------------------------------- #
# Connectors (demo HTTP mock) + caches + scenarios
# --------------------------------------------------------------------------- #
async def _build_connections(session: AsyncSession, refs: _Refs) -> None:
    flagship = refs.projects[refs.ds.flagship_key]
    fid = _req(flagship.id)
    conns: dict[str, Connection] = {}
    for dc in refs.ds.connections(fid):
        conns[dc.provider] = await _add(session, Connection(
            provider=Provider(dc.provider), name=dc.name, config=dict(dc.config),
            encrypted_token=encrypt_token("demo-token")))

    if tracker_enabled(Provider.linear):
        # An unbound Linear workspace (served by the demo mock): bind a native project to it
        # from its Tracking tab to try switching trackers offline.
        await _add(session, Connection(
            provider=Provider.linear, name="Linear — example workspace",
            config={"demo": True, "workspace_url_key": "example", "team_key": "ENG"},
            encrypted_token=encrypt_token("demo-token")))

    # GitHub PRs, each tied to the task it implements (a webhook would match by branch/Jira key).
    repo = refs.ds.github_repo
    for pr in refs.ds.pull_requests:
        pr_task = refs.tasks[refs.ds.flagship_key].get(pr.task_name)
        await _add(session, PullRequest(
            repo=repo, number=pr.number, title=pr.title, state=pr.state, merged=pr.merged,
            url=f"https://github.com/{repo}/pull/{pr.number}", author=pr.author,
            task_id=pr_task.id if pr_task is not None else None))

    jira = conns["jira"]
    jira_id = _req(jira.id)
    # The flagship is bound to the Jira project (what "Sync now" pulls), with the tracker's
    # statuses as its board columns — what a full sync stores from Jira.
    await _add(session, TrackerBinding(
        connection_id=jira_id, provider=Provider.jira, target_type="project", target_id=fid,
        scope_kind="project", scope=tracker_sync.config_scope(jira.config),
        mapping=tracker_sync.config_mapping(jira.config),
        status_map=[{"name": n, "category": c, "position": i}
                    for i, (n, c) in enumerate(DEMO_JIRA_STATUSES)],
        sync_iterations=bool(jira.config.get("board_id"))))
    # A tracker link: the epic and its subtree, linked into the flagship (§J9).
    epic_id, epic_key = refs.ds.jira_epic
    await tracker_links.upsert_subtree_binding(
        session, connection_id=jira_id, provider=Provider.jira, root_id=epic_id,
        root_key=epic_key, root_type="Epic", target_type="project", target_id=fid)
    # The flagship is mirrored from Jira: the tasks Jira knows are Jira-owned (status locked to
    # the tracker on the board, each with its clickable <KEY>-… link); the rest of its tasks —
    # canopy-only work such as milestones and spikes — stay canopy-owned.
    flagship = refs.projects[refs.ds.flagship_key]
    flagship.tracking_mode = TrackingMode.mirrored.value
    for ext_id, key, name in refs.ds.jira_task_keys:
        task = refs.tasks[refs.ds.flagship_key].get(name)
        if task is not None and task.id is not None:
            task.status_owner = Provider.jira.value
            task.key = key
            await _add(session, ExternalRef(
                provider=Provider.jira, external_id=ext_id, external_key=key,
                entity_type="task", entity_id=task.id, connection_id=jira_id))
            # Its history came from Jira, observed by sync.
            await session.execute(
                update(TaskStatusHistory)
                .where(col(TaskStatusHistory.task_id) == task.id)
                .values(source=StatusSource.sync.value, author="Jira")
            )


async def _build_scenarios(session: AsyncSession, refs: _Refs) -> None:
    """Each scenario is a faithful clone of its initiative's live plan (via the same snapshot the
    create-scenario endpoint uses) with a coherent set of edits layered on, so Compare / Capacity /
    Gantt / Milestones all show a real delta. Status is set last (snapshot assumes a draft)."""
    today = _today()
    for sc in refs.ds.scenarios:
        init = refs.initiatives.get(sc.initiative_key)
        project = refs.projects.get(sc.project_key)
        if init is None or project is None:
            continue
        scenario = await _add(session, Scenario(
            initiative_id=_req(init.id), title=sc.title, description=sc.description,
            status="draft"))
        await snapshot_live_into_scenario(session, scenario)

        clones = (await session.execute(
            select(ScenarioTask).where(ScenarioTask.scenario_id == scenario.id))).scalars().all()
        by_live_task = {c.live_task_id: c for c in clones if c.live_task_id is not None}

        for name in sc.removed_tasks:  # defer scope: tombstone (apply would delete the live task)
            clone = _clone_of(refs, sc.project_key, by_live_task, name)
            if clone is not None:
                clone.removed = True

        for name, duration in sc.duration_overrides:
            clone = _clone_of(refs, sc.project_key, by_live_task, name)
            if clone is not None:
                clone.duration = duration

        for added in sc.added_tasks:
            new_task = await _add(session, ScenarioTask(
                scenario_id=_req(scenario.id), project_id=_req(project.id), name=added.name,
                type=TaskType.task, duration=added.duration,
                assignee_engineer_id=refs.eng(added.assignee)))
            pred = (_clone_of(refs, sc.project_key, by_live_task, added.after_task)
                    if added.after_task is not None else None)
            if pred is not None:
                await _add(session, ScenarioDependency(
                    scenario_id=_req(scenario.id), predecessor_id=_req(pred.id),
                    successor_id=_req(new_task.id)))

        if sc.milestone_pulls:
            ms_by_name = {
                m.name: m for m in (await session.execute(select(ScenarioMilestone).where(
                    ScenarioMilestone.scenario_id == scenario.id,
                    ScenarioMilestone.project_id == project.id))).scalars().all()
            }
            for pull in sc.milestone_pulls:
                ms = ms_by_name.get(pull.name)
                if ms is not None and ms.target_date is not None:
                    ms.target_date = _weeks(ms.target_date, pull.weeks_delta)

        if sc.target_weeks_delta:
            sp = (await session.execute(select(ScenarioProject).where(
                ScenarioProject.scenario_id == scenario.id,
                ScenarioProject.project_id == project.id))).scalar_one_or_none()
            if sp is not None and sp.target_date is not None:
                sp.target_date = _weeks(sp.target_date, sc.target_weeks_delta)

        for alloc in sc.allocations:
            eng_id = refs.eng(alloc.engineer)
            alloc_project = refs.projects.get(alloc.project_key)
            if eng_id is not None and alloc_project is not None:
                await _add(session, ScenarioAllocation(
                    scenario_id=_req(scenario.id), engineer_id=eng_id, project_id=alloc_project.id,
                    percent_allocation=alloc.percent_allocation,
                    start_date=_weeks(today, alloc.start_weeks),
                    end_date=_weeks(today, alloc.end_weeks)))

        for av in sc.availability:
            eng_id = refs.eng(av.engineer)
            if eng_id is not None:
                await _add(session, ScenarioAvailability(
                    scenario_id=_req(scenario.id), engineer_id=eng_id,
                    start_date=_weeks(today, av.start_weeks),
                    end_date=_weeks(today, av.end_weeks),
                    capacity_factor=av.capacity_factor, note=av.note))

        scenario.status = sc.status


async def _build_leadership_notes(session: AsyncSession, refs: _Refs) -> None:
    """Executive notes on initiative/project views (open ones feed the business review)."""
    base = utcnow()
    for spec in refs.ds.leadership_notes:
        author = refs.users.get(spec.author_email)
        if author is None or author.id is None:
            continue
        if spec.scope_level == "initiative":
            init = refs.initiatives.get(spec.scope_key)
            scope_id = init.id if init is not None else None
        else:
            project = refs.projects.get(spec.scope_key)
            scope_id = project.id if project is not None else None
        if scope_id is None:
            continue
        target_id: int | None = None
        label = spec.target_title
        if spec.target_kind == "decision" and spec.target_title:
            adr = (await session.execute(select(ArchitectureDecision).where(
                ArchitectureDecision.title == spec.target_title))).scalars().first()
            if adr is not None:
                target_id = adr.id
                label = f"ADR-{adr.number:04d} {adr.title}"
        elif spec.target_kind == "risk" and spec.target_title:
            risk = (await session.execute(select(RiskItem).where(
                RiskItem.title == spec.target_title))).scalars().first()
            target_id = risk.id if risk is not None else None
        elif spec.target_kind == "outcome" and spec.target_title:
            outcome = (await session.execute(select(Outcome).where(
                Outcome.statement == spec.target_title))).scalars().first()
            target_id = outcome.id if outcome is not None else None
        elif spec.target_kind == "milestone" and spec.target_title:
            ms = (await session.execute(select(Milestone).where(
                Milestone.name == spec.target_title))).scalars().first()
            target_id = ms.id if ms is not None else None
        responder = refs.users.get(spec.responder_email) if spec.responder_email else None
        note = LeadershipNote(
            scope_level=LeadershipScope(spec.scope_level), scope_id=scope_id,
            target_kind=LeadershipTargetKind(spec.target_kind) if spec.target_kind else None,
            target_id=target_id, target_label=label if spec.target_kind else None,
            kind=LeadershipNoteKind(spec.kind), priority=spec.priority, body=spec.body,
            author_user_id=author.id, status=LeadershipNoteStatus(spec.status),
            response=spec.response,
            responded_by_user_id=responder.id if responder is not None else None,
            responded_at=base - timedelta(days=max(spec.created_days_ago - 1, 0))
            if spec.response else None,
        )
        note.created_at = base - timedelta(days=spec.created_days_ago)
        await _add(session, note)


# --------------------------------------------------------------------------- #
# Orchestration + summary
# --------------------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
# Review queue: open change proposals
# --------------------------------------------------------------------------- #
# Shorthand payload keys (names) → the id field they resolve to.
_PROPOSAL_PEOPLE = {"assignee": "assignee_engineer_id", "owner": "owner_engineer_id"}
_PROPOSAL_TASKS = {
    "task": "task_id",
    "parent": "parent_id",
    "predecessor": "predecessor_id",
    "successor": "successor_id",
}


def _proposal_payload(
    refs: _Refs, project_key: str, item: ProposalItemSpec
) -> dict[str, object] | None:
    """Turn a spec's readable payload into the staged one (names → ids, `*_weeks` → dates).
    None when a name doesn't resolve — the proposal is then skipped, like every other
    unresolvable reference in the loader."""
    today = _today()
    tasks = refs.tasks.get(project_key, {})
    payload: dict[str, object] = {}
    for key, value in item.payload.items():
        if key in _PROPOSAL_PEOPLE:
            engineer_id = refs.eng(str(value))
            if engineer_id is None:
                return None
            payload[_PROPOSAL_PEOPLE[key]] = engineer_id
        elif key in _PROPOSAL_TASKS:
            task = tasks.get(str(value))
            if task is None:
                return None
            payload[_PROPOSAL_TASKS[key]] = _req(task.id)
        elif key.endswith("_weeks") and isinstance(value, int):
            payload[key.removesuffix("_weeks")] = _weeks(today, value).isoformat()
        else:
            payload[key] = value
    return payload


async def _proposal_target(
    session: AsyncSession, refs: _Refs, project_key: str, item: ProposalItemSpec
) -> int | None:
    """The live row an update/resolve item edits, found by its name within the project."""
    pid = _req(refs.projects[project_key].id)
    task = refs.tasks.get(project_key, {}).get(item.target or "")
    if item.entity == "task":
        return task.id if task else None
    if item.entity == "blocker":  # found by the task it sits on (the open one)
        if task is None:
            return None
        return (await session.execute(
            select(Blocker.id).where(
                Blocker.task_id == task.id, col(Blocker.resolved_at).is_(None))
        )).scalars().first()
    if item.entity == "milestone":
        return (await session.execute(
            select(Milestone.id).where(Milestone.project_id == pid, Milestone.name == item.target)
        )).scalars().first()
    if item.entity == "risk":
        return (await session.execute(
            select(RiskItem.id).where(
                RiskItem.scope_level == RiskScope.project, RiskItem.scope_id == pid,
                RiskItem.title == item.target)
        )).scalars().first()
    if item.entity == "outcome":
        return (await session.execute(
            select(Outcome.id).where(
                Outcome.scope_level == OutcomeScope.project, Outcome.scope_id == pid,
                Outcome.statement == item.target)
        )).scalars().first()
    return None


async def _build_one_proposal(session: AsyncSession, refs: _Refs, spec: ProposalSpec) -> None:
    project = refs.projects.get(spec.project_key)
    author = refs.users.get(spec.author_email)
    if project is None or author is None:
        return
    items: list[ProposalItem] = []
    for index, item in enumerate(spec.items):
        payload = _proposal_payload(refs, spec.project_key, item)
        if payload is None:
            return
        if "component" in payload:  # a component's name in the project → its id
            payload["component_id"] = (await session.execute(
                select(ArchitectureComponent.id).where(
                    ArchitectureComponent.project_id == project.id,
                    ArchitectureComponent.name == str(payload.pop("component")))
            )).scalars().first()
            if payload["component_id"] is None:
                return
        entity_id: int | None = None
        if item.action != "create":
            entity_id = await _proposal_target(session, refs, spec.project_key, item)
            if entity_id is None:
                return
        items.append(ProposalItem(
            proposal_id=0, sort_order=index, entity_type=ProposalEntity(item.entity),
            action=ProposalAction(item.action), entity_id=entity_id, ref=item.ref,
            payload=payload, reason=item.reason, source_kind=item.source_kind,
            source_label=item.source_label, source_url=item.source_url))
    # Stage through the same validation an agent's `propose_changes` goes through, so the
    # demo never ships a proposal the review page couldn't apply.
    pid = _req(project.id)
    if await proposal_svc.check_items(session, ProposalScope.project, pid, items):
        return
    proposal = await _add(session, Proposal(
        scope_level=ProposalScope.project, scope_id=pid, title=spec.title,
        summary=spec.summary, origin=spec.origin, created_by_user_id=author.id))
    for staged in items:
        staged.proposal_id = _req(proposal.id)
        staged.before = await proposal_svc.snapshot_target(session, staged)
        session.add(staged)
    await session.flush()


async def _build_proposals(session: AsyncSession, refs: _Refs) -> None:
    for spec in refs.ds.proposals:
        await _build_one_proposal(session, refs, spec)


_Tokens = dict[tuple[int, str], AgentTokenRecord]  # (issuer's user id, label)


async def _agent_caller(
    session: AsyncSession, owner: User, label: str, tokens: _Tokens
) -> work_service.Caller:
    """The agent session `label` runs as: a token the owner issued (one per owner and label)."""
    key = (_req(owner.id), label)
    token = tokens.get(key)
    if token is None:
        token = await _add(session, AgentTokenRecord(
            user_id=key[0], jti=f"demo-agent-{key[0]}-{label}", label=label,
            expires_at=utcnow() + timedelta(days=30), max_active_claims=5))
        tokens[key] = token
    return await work_service.caller_for(session, owner, token, is_agent=True)


async def _build_one_agent_work(
    session: AsyncSession, refs: _Refs, spec: ProjectSpec, work: catalog.AgentWorkSpec,
    person: work_service.Caller, tokens: _Tokens,
) -> None:
    task = refs.tasks.get(spec.key, {}).get(work.task)
    project = refs.projects.get(spec.key)
    if task is None or task.id is None or project is None:
        return
    await work_service.set_delegation(session, task, person, Delegation.agent.value)
    if work.components:
        names = (await session.execute(
            select(ArchitectureComponent).where(ArchitectureComponent.project_id == project.id)
        )).scalars().all()
        ids = [c.id for c in names if c.name in work.components and c.id is not None]
        await work_service.set_components(session, task, ids, person)
    if work.state == "ready":
        return
    agent = await _agent_caller(session, person.user, work.agent, tokens)
    info = work_service.AgentInfo(label=work.agent, runner=work.runner)
    if work.state == "parked":
        for note in work.attempt_notes:
            claim = await work_service.claim_work(session, agent, "implementer",
                                                  task_id=task.id, agent=info)
            if claim is None:
                return
            await work_service.release_work(session, claim, agent, reason="could not finish",
                                            note=note)
        return
    claim = await work_service.claim_work(session, agent, "implementer", task_id=task.id,
                                          agent=info)
    if claim is None:
        return
    await work_service.submit_plan(session, claim, agent, body=work.plan, data={
        "approach": work.plan, "affected_paths": list(work.affected_paths),
        "steps": [{"content": step, "status": "pending"} for step in work.steps],
        "confidence": "medium",
    })
    if work.state == "working":
        steps = [{"content": step, "status": "completed" if i < 2 else "pending"}
                 for i, step in enumerate(work.steps)]
        await work_service.heartbeat(session, claim, agent, note=work.note, steps=steps)
    elif work.state == "question":
        gate = await work_service.ask_human(
            session, claim, agent, kind=GateKind.question,
            title=f"Question on {task.key or task.name}", prompt=work.question or "",
            options=[{"value": o, "label": o} for o in work.options], allow_text=True)
        # It has waited a while: past its reminder, so the inbox and the alerts show it.
        waited = timedelta(hours=5)
        gate.created_at -= waited
        if gate.remind_at is not None:
            gate.remind_at -= waited
        if gate.escalate_at is not None:
            gate.escalate_at -= waited
    elif work.state == "handed_off":
        await work_service.submit_work(
            session, claim, agent, kind=ArtifactKind.handoff, body=work.note or "",
            data={"summary": work.note or "", "verification": [
                {"command": "pytest -q services/checkout", "result": "passed"}]})


async def _build_agent_work(session: AsyncSession, refs: _Refs) -> None:
    """Delegate the dataset's agent work and run it through the work queue (as the dataset's
    agent owner, who must be able to plan the project), then set each project's intake."""
    owner = refs.users.get(refs.ds.agent_owner_email or "")
    if owner is None:
        return
    person = await work_service.caller_for(session, owner, None, is_agent=False)
    tokens: _Tokens = {}
    for spec in refs.ds.projects:
        project = refs.projects.get(spec.key)
        if project is None or (not spec.agent_work and spec.agent_intake == "off"):
            continue
        if not await project_can_edit(session, owner, project):
            continue
        await work_service.set_intake(session, project, person, AgentIntake.on.value)
        for work in spec.agent_work:
            await _build_one_agent_work(session, refs, spec, work, person, tokens)
        if spec.agent_intake != AgentIntake.on.value:
            await work_service.set_intake(session, project, person, spec.agent_intake)
        await session.flush()


async def _build_stage_policies(session: AsyncSession, refs: _Refs) -> None:
    """Projects that adopted the agentic-delivery template (Appendix A): its columns and
    policies become the project's own, through the same service the policy API uses — applied
    after the agent work, like a team adopting it mid-flight. A project's ``open_columns``
    then let anyone with an engineer record claim their reviews."""
    from app.services import policy_template

    owner = refs.users.get(refs.ds.agent_owner_email or "")
    if owner is None:
        return
    for spec in refs.ds.projects:
        project = refs.projects.get(spec.key)
        if spec.stage_policy != "agentic-delivery" or project is None or project.id is None:
            continue
        if not await project_can_edit(session, owner, project):
            continue
        view, pipeline = await policy_template.apply_template(
            session, owner, actor=owner.full_name or owner.email, team_id=None,
            project_id=project.id)
        if spec.open_columns:
            policies = {s.status_name: s.policy_doc() for s in pipeline.stages if s.has_policy}
            for column in spec.open_columns:
                policies[column]["claimants"] = {"also": "contributors"}
            await policy_template.save_policies(
                session, owner, view, policies, team_id=None, project_id=project.id)
        await session.flush()


def _rule_scope(refs: _Refs, scope: str) -> tuple[RuleScope, int] | None:
    if scope == RuleScope.workspace.value:
        return RuleScope.workspace, 0
    level, _, key = scope.partition(":")
    if level == RuleScope.team.value:
        team = refs.teams.get(key)
        return (RuleScope.team, team.id) if team is not None and team.id is not None else None
    if level == RuleScope.project.value:
        project = refs.projects.get(key)
        return ((RuleScope.project, project.id)
                if project is not None and project.id is not None else None)
    return None


async def _build_rules(session: AsyncSession, refs: _Refs) -> None:
    """Working agreements and the Definition of Done at each scope (§10)."""
    owner = refs.users.get(refs.ds.agent_owner_email or "")
    for spec in refs.ds.rules:
        where = _rule_scope(refs, spec.scope)
        if where is None:
            continue
        level, scope_id = where
        adr_id: int | None = None
        if spec.source_adr is not None and level == RuleScope.project:
            adr_id = (await session.execute(
                select(ArchitectureDecision.id).where(
                    ArchitectureDecision.project_id == scope_id,
                    ArchitectureDecision.title == spec.source_adr)
            )).scalars().first()
        await _add(session, DeliveryRule(
            scope_level=level.value, scope_id=scope_id, key=spec.key, title=spec.title,
            body=spec.body, kind=spec.kind, roles=list(spec.roles),
            selector={"tags": list(spec.tags), "components": [], "paths": list(spec.paths)},
            enforcement=spec.enforcement, locked=spec.locked, disabled=spec.disabled,
            source_adr_id=adr_id, source_url=spec.source_url,
            created_by_user_id=owner.id if owner is not None else None))


async def _build_webhooks(session: AsyncSession, refs: _Refs) -> None:
    """Example outbound webhooks (§AE10), switched off — the Notifications pages show the
    setup without sending anything to placeholder URLs."""
    owner = refs.users.get(refs.ds.agent_owner_email or "")
    for spec in refs.ds.webhooks:
        where = _rule_scope(refs, spec.scope)
        if where is None:
            continue
        level, scope_id = where
        await _add(session, OutboundWebhook(
            scope_level=level.value, scope_id=scope_id, name=spec.name, url=spec.url,
            format=spec.format, events=list(spec.events), enabled=spec.enabled,
            created_by_user_id=owner.id if owner is not None else None))


async def _build_repositories(session: AsyncSession, refs: _Refs) -> None:
    """The repository map (docs/LEARNING_SUITE.md §2.3): where each project's code lives."""
    from app.services import repositories

    owner = refs.users.get(refs.ds.agent_owner_email or "")
    for spec in refs.ds.projects:
        project = refs.projects.get(spec.key)
        if project is None or project.id is None:
            continue
        for row in spec.repositories:
            await repositories.add(session, project.id, row.repo, paths=list(row.paths),
                                   is_primary=row.primary,
                                   user_id=owner.id if owner is not None else None)


async def _build_learning_suite(session: AsyncSession, refs: _Refs) -> None:
    """The learning-suite link, connected by an admin, with the last handshake a session made
    (docs/LEARNING_SUITE.md §2), then the development profiles a planner set while it was
    connected (§3) — through the services the API uses, so the vocabulary checks every name
    and the floor holds."""
    from app.services import dev_profile_service, learning_suite

    spec = refs.ds.learning_suite
    admin = refs.users.get(spec.enabled_by_email) if spec is not None else None
    if spec is None or admin is None:
        return
    link = await learning_suite.set_mode(session, SuiteMode.connected, admin)
    by = refs.users.get(spec.handshake_by_email or "")
    await learning_suite.seed_handshake(
        session, link, suite_name=spec.suite_name, suite_version=spec.suite_version,
        vocabulary=spec.vocabulary, rulebook_url=spec.rulebook_url,
        user_id=by.id if by is not None else None, session_ref=spec.session_ref)
    owner = refs.users.get(refs.ds.agent_owner_email or "")
    if owner is None:
        return
    planner = await work_service.caller_for(session, owner, None, is_agent=False)
    for profile in spec.profiles:
        project = refs.projects.get(profile.project_key)
        task = refs.tasks.get(profile.project_key, {}).get(profile.task or "")
        if project is None or project.id is None or (profile.task and task is None):
            continue
        level, scope_id = ("task", task.id) if task is not None else ("project", project.id)
        if scope_id is None:
            continue
        target = await dev_profile_service.target_for(session, level, scope_id)
        try:
            await dev_profile_service.write(session, target, dict(profile.profile), planner)
        except learning_suite.SuiteError:
            continue  # tests/test_demo_seed.py pins that every profile is written


async def _build_knowledge(session: AsyncSession, refs: _Refs) -> None:
    """The learning suite's knowledge index (docs/LEARNING_SUITE.md §7), pushed in order by the
    people whose sessions pushed it, through `knowledge_index.apply_push` — the index's only
    writer — so every check the API makes holds (tests/test_demo_seed.py pins that each push
    is taken)."""
    from app.services import knowledge_index

    for spec in refs.ds.knowledge:
        project = refs.projects.get(spec.project_key)
        user = refs.users.get(spec.by)
        if project is None or project.id is None or user is None:
            continue
        home_doc_id: int | None = None
        if spec.home_doc is not None:
            doc = (await session.execute(select(DocReference).where(
                DocReference.title == spec.home_doc,
                col(DocReference.scope_level) == DocScope.project.value,
                col(DocReference.scope_id) == project.id))).scalars().first()
            if doc is None:
                continue
            home_doc_id = doc.id
        # a decision is pushed by its key (ADR-<nnnn>), as the suite sends it (suite 0.34.2)
        adrs = {a.title: f"ADR-{a.number:04d}" for a in (await session.execute(
            select(ArchitectureDecision).where(
                ArchitectureDecision.project_id == project.id))).scalars().all()}
        entries = [knowledge_index.EntryIn(
            ref=e.ref, kind=e.kind, title=e.title, level=e.level, state=e.state,
            home_url=e.home_url, adr=adrs.get(e.adr) if e.adr else None,
            components=list(e.components), counts=dict(e.counts),
            targets=[dict(t) for t in e.targets]) for e in spec.entries]
        try:
            await knowledge_index.apply_push(session, user=user, impersonator=None,
                                             push=knowledge_index.PushIn(
                project_id=project.id, entries=entries, scope_level=spec.scope_level,
                scope_label=spec.scope_label, source_version=spec.source_version,
                complete=spec.complete, home_doc_id=home_doc_id))
        except knowledge_index.KnowledgeError:
            continue


async def _share_knowledge(session: AsyncSession, refs: _Refs) -> None:
    """The pushes marked ``share``: their pusher shares that index on the project, as a person
    does in the UI (`knowledge_index.share_index`, over the list they were shown). After the
    suite runs, whose review claim can be what gives the pusher a part in the project."""
    from app.services import knowledge_index

    for spec in refs.ds.knowledge:
        project = refs.projects.get(spec.project_key)
        user = refs.users.get(spec.by)
        if not spec.share or project is None or project.id is None or user is None:
            continue
        for view in await knowledge_index.list_indexes(session, user, None, project.id):
            if not (view.yours and view.digest and view.scope_label == spec.scope_label):
                continue
            try:
                await knowledge_index.share_index(
                    session, user=user, impersonator=None, project_id=project.id,
                    index_key=view.index_key, digest=view.digest)
            except knowledge_index.KnowledgeError:
                continue  # tests/test_demo_seed.py pins that the share is made


async def _user_of(session: AsyncSession, refs: _Refs, name: str) -> User | None:
    """The user an engineer's name signs in as."""
    engineer_id = refs.eng(name)
    engineer = await session.get(Engineer, engineer_id) if engineer_id is not None else None
    if engineer is None or engineer.user_id is None:
        return None
    return await session.get(User, engineer.user_id)


def _suite_provenance(
    link: SuiteLink, claim: WorkClaim, *, distinct: str | None = None,
    reasoning: dict[str, str] | None = None, verified: int | None = None,
) -> dict[str, Any]:
    """What a connected session's artifact says of itself (docs/LEARNING_SUITE.md §6.3): the
    suite and contract of the last handshake, and the profile its claim was made under."""
    profile = claim.profile or {}
    effective = profile.get("effective") or {}
    used: dict[str, Any] = {"kits": list(effective.get("kits") or []),
                            "skipped": list(effective.get("skip") or []), "waived": []}
    if profile.get("effort"):
        used["effort"] = profile["effort"]
    out: dict[str, Any] = {"suite": link.suite_version, "contract": link.contract_version,
                           "profile": used, "distinct": distinct, "reasoning": reasoning}
    if verified is not None:
        out["cross_validation"] = {"blind_second_review": True, "verified": verified,
                                   "refuted": 0}
    return {key: value for key, value in out.items() if value is not None}


async def _build_one_suite_run(
    session: AsyncSession, refs: _Refs, spec: ProjectSpec, run: catalog.SuiteRunSpec,
    person: work_service.Caller, tokens: _Tokens, link: SuiteLink,
) -> None:
    from app.services import gates, ingest

    task = refs.tasks.get(spec.key, {}).get(run.task)
    project = refs.projects.get(spec.key)
    approver = await _user_of(session, refs, run.approver)
    if task is None or task.id is None or task.spec_id is None or project is None or (
        approver is None
    ):
        return
    began = utcnow()
    await work_service.set_delegation(session, task, person, Delegation.agent.value)
    comps = (await session.execute(
        select(ArchitectureComponent).where(ArchitectureComponent.project_id == project.id)
    )).scalars().all()
    await work_service.set_components(
        session, task, [c.id for c in comps if c.name in run.components and c.id is not None],
        person)
    # The pull request as the GitHub sync cached it: its branch starts with the task's key, so
    # the sync matched it to the task (`link_basis` keys) and the hand-off that names it reads
    # its state and checks (§6.4).
    repo = refs.ds.github_repo
    url = f"https://github.com/{repo}/pull/{run.pr_number}"
    branch = f"{(task.key or '').lower()}-{run.pr_branch}".lstrip("-")
    head = hashlib.sha1(f"{repo}#{run.pr_number}".encode()).hexdigest()  # a fake head
    additions, deletions, files = run.pr_size
    await ingest.upsert_pull_request(
        session, repo=repo, number=run.pr_number, title=run.pr_title, state="open", url=url,
        author=run.pr_author, branch=branch, signals=ingest.PullRequestSignals(
            head_sha=head, additions=additions, deletions=deletions, changed_files=files,
            checks_state="passing"))
    adr = (await session.execute(select(ArchitectureDecision).where(
        ArchitectureDecision.project_id == project.id,
        ArchitectureDecision.title == (run.decision or ""),
    ))).scalars().first()
    cited = [f"ADR-{adr.number:04d}"] if adr is not None and adr.number is not None else []

    def info(label: str) -> work_service.AgentInfo:
        return work_service.AgentInfo(label=label, runner="interactive",
                                      session_ref=f"demo-session-{label}")

    build = await _agent_caller(session, person.user, run.implementer, tokens)
    claim = await work_service.claim_work(session, build, "implementer", task_id=task.id,
                                          agent=info(run.implementer))
    if claim is None:
        return
    planned = await work_service.submit_plan(session, claim, build, body=run.plan, data={
        "approach": run.plan, "affected_paths": list(run.affected_paths),
        "steps": [{"content": step, "status": "pending"} for step in run.steps],
        "confidence": "high",
        "provenance": _suite_provenance(link, claim),
        "citations": [*cited, *run.cites],
    })
    if planned.gate is not None:
        # The plan waited three hours for the approver (the lifecycle's and the agent flow's
        # time to answer read it): the run so far moves back with its gate, so the claim still
        # comes before the plan and the plan before the gate it opened.
        await _backdate_run(session, task, since=began, by=timedelta(hours=3))
        signer = await work_service.caller_for(session, approver, None, is_agent=False)
        await gates.decide(session, planned.gate, signer, decision="approve",
                           note="Tokens only, behind the flag: go ahead.")
        claim = await work_service.claim_work(session, build, "implementer", task_id=task.id,
                                              agent=info(run.implementer))
        if claim is None:
            return
    handed = await work_service.submit_work(
        session, claim, build, kind=ArtifactKind.handoff, body=run.handoff, data={
            "summary": run.handoff, "pr_url": url, "branch": branch, "head_sha": head,
            "verification": [{"command": c, "result": r} for c, r in run.verification],
            "attestations": [{"rule_key": k, "status": state, "evidence": evidence}
                             for k, state, evidence in run.attestations],
            "provenance": _suite_provenance(link, claim),
            "citations": [*cited, *run.cites],
        })
    if handed.moved_to is None:
        return

    reviewer = refs.users.get(run.reviewer_by or "", person.user)
    review = await _agent_caller(session, reviewer, run.reviewer, tokens)
    claim = await work_service.claim_work(session, review, "reviewer", task_id=task.id,
                                          agent=info(run.reviewer))
    if claim is None:
        return
    reviewed = await work_service.submit_work(
        session, claim, review, kind=ArtifactKind.review, body=run.review, verdict="pass",
        data={
            "kind": "review", "verdict": "pass", "body": run.review,
            "criteria": [
                {"criterion_ref": v.criterion, "verdict": v.verdict, "note": v.note,
                 "deferred_reason": v.deferred_reason} for v in run.verdicts],
            "findings": [{"severity": severity, "path": path, "note": note}
                         for severity, path, note in run.findings],
            "checked": list(run.affected_paths), "head_sha": head,
            "provenance": _suite_provenance(
                link, claim, distinct="token", verified=len(run.findings),
                reasoning={"change-reviewer": "high", "finding-verifier": "high"}),
            "citations": [*cited, *run.cites],
        })
    if reviewed.moved_to is None:
        return

    qa = await _agent_caller(session, person.user, run.qa, tokens)
    claim = await work_service.claim_work(session, qa, "qa", task_id=task.id,
                                          agent=info(run.qa))
    if claim is None:
        return
    criteria = {c.ref: c for c in (await session.execute(
        select(SpecCriterion).where(SpecCriterion.spec_id == task.spec_id)
    )).scalars().all() if c.ref}
    cases = [
        {"criterion_id": criteria[case.criterion].id, "ref": case.ref, "steps": case.steps,
         "expected": case.expected, "actual": case.actual, "result": case.result}
        for case in run.cases if case.criterion in criteria
    ]
    await work_service.submit_work(
        session, claim, qa, kind=ArtifactKind.qa_report, body=run.qa_report, verdict="pass",
        data={
            "kind": "qa_report", "verdict": "pass", "body": run.qa_report, "cases": cases,
            "checked": [case.ref for case in run.cases], "head_sha": head,
            "provenance": _suite_provenance(link, claim, distinct="token"),
            "citations": [*cited, *run.cites],
        })


async def _backdate_run(
    session: AsyncSession, task: Task, *, since: datetime, by: timedelta
) -> None:
    """Move back by `by` what the queue recorded for `task` from `since` on — its delegation,
    its claims, their artifacts and events, the card's moves and the gates — all together, so
    their order stays the order they happened in."""
    assert task.id is not None

    def back(value: datetime | None) -> datetime | None:
        return value - by if value is not None else None

    if task.delegated_at is not None and task.delegated_at >= since:
        task.delegated_at -= by
    for claim in (await session.execute(select(WorkClaim).where(
        WorkClaim.task_id == task.id, col(WorkClaim.claimed_at) >= since,
    ))).scalars().all():
        claim.claimed_at -= by
        claim.heartbeat_at -= by
        claim.lease_expires_at -= by
        claim.finished_at = back(claim.finished_at)
    for artifact in (await session.execute(select(TaskArtifact).where(
        TaskArtifact.task_id == task.id, col(TaskArtifact.created_at) >= since,
    ))).scalars().all():
        artifact.created_at -= by
        artifact.updated_at -= by
    for event in (await session.execute(select(WorkEvent).where(
        WorkEvent.task_id == task.id, col(WorkEvent.at) >= since,
    ))).scalars().all():
        event.at -= by
        event.created_at -= by
        event.updated_at -= by
    for moved in (await session.execute(select(TaskStatusHistory).where(
        TaskStatusHistory.task_id == task.id, col(TaskStatusHistory.changed_at) >= since,
    ))).scalars().all():
        moved.changed_at -= by
        moved.created_at -= by
        moved.updated_at -= by
    for gate in (await session.execute(select(Gate).where(
        Gate.task_id == task.id, col(Gate.created_at) >= since,
    ))).scalars().all():
        gate.created_at -= by
        gate.updated_at -= by
        gate.remind_at = back(gate.remind_at)
        gate.escalate_at = back(gate.escalate_at)
        gate.routed_at = back(gate.routed_at)
    await session.flush()


async def _build_suite_runs(session: AsyncSession, refs: _Refs) -> None:
    """Work taken through the queue while the learning suite is connected (docs/
    LEARNING_SUITE.md §6), through the services the API uses, so canopy keeps what a connected
    canopy keeps: each claim's profile, the plan and a person's approval of it, the hand-off
    that links the pull request the sync had cached, the review and the QA report whose cases
    set the spec's criteria — each artifact with the suite's provenance and citations."""
    from app.services import learning_suite

    owner = refs.users.get(refs.ds.agent_owner_email or "")
    link = await learning_suite.get_link(session)
    if owner is None or link is None or not await learning_suite.is_connected(session):
        return
    person = await work_service.caller_for(session, owner, None, is_agent=False)
    tokens = {  # the sessions the agent work already runs as
        (t.user_id, t.label): t
        for t in (await session.execute(select(AgentTokenRecord))).scalars().all()
    }
    for spec in refs.ds.projects:
        for run in spec.suite_runs:
            await _build_one_suite_run(session, refs, spec, run, person, tokens, link)
    await session.flush()


_Linked = Spec | ArchitectureDecision | DraftPlan


async def _feature_links(
    session: AsyncSession, refs: _Refs, spec: FeatureSpec, project: Project
) -> tuple[dict[str, object], list[_Linked], list[DocReference]]:
    """A seeded feature's fields, with the outcome it serves (by statement, in its project or
    the project's initiative), and the specs, decisions, plans and documents it links (by
    title). A name that does not resolve is left out; tests/test_demo_seed.py pins them all."""
    pid = _req(project.id)
    fields: dict[str, object] = {"title": spec.title, "idea": spec.idea}
    for name in ("for_whom", "why_now", "size", "source_kind", "source_label"):
        value = getattr(spec, name)
        if value is not None:
            fields[name] = value
    if spec.owner is not None:
        fields["owner_engineer_id"] = refs.eng(spec.owner)
    if spec.no_outcome:
        fields["no_outcome"] = True
    if spec.outcome is not None:
        scopes = [and_(col(Outcome.scope_level) == OutcomeScope.project.value,
                       col(Outcome.scope_id) == pid)]
        if project.initiative_id is not None:
            scopes.append(and_(col(Outcome.scope_level) == OutcomeScope.initiative.value,
                               col(Outcome.scope_id) == project.initiative_id))
        outcome = (await session.execute(
            select(Outcome).where(Outcome.statement == spec.outcome, or_(*scopes))
        )).scalars().first()
        fields["outcome_id"] = outcome.id if outcome is not None else None
    rows: list[_Linked] = []
    for title in spec.specs:
        rows.extend((await session.execute(
            select(Spec).where(Spec.project_id == pid, Spec.title == title))).scalars().all())
    for title in spec.decisions:
        rows.extend((await session.execute(
            select(ArchitectureDecision).where(ArchitectureDecision.project_id == pid,
                                               ArchitectureDecision.title == title)
        )).scalars().all())
    for title in spec.plans:
        rows.extend((await session.execute(
            select(DraftPlan).where(DraftPlan.project_id == pid, DraftPlan.title == title)
        )).scalars().all())
    task_ids = [_req(t.id) for t in refs.tasks.get(spec.project_key, {}).values()]
    docs: list[DocReference] = []
    for title in spec.docs:
        doc = (await session.execute(
            select(DocReference).where(
                DocReference.title == title,
                or_(and_(col(DocReference.scope_level) == DocScope.project.value,
                         col(DocReference.scope_id) == pid),
                    and_(col(DocReference.scope_level) == DocScope.task.value,
                         col(DocReference.scope_id).in_(task_ids))),
            )
        )).scalars().first()
        if doc is not None:
            docs.append(doc)
    return fields, rows, docs


async def _move_feature(
    session: AsyncSession, feature: ProductFeature, move: FeatureMoveSpec,
    caller: work_service.Caller,
) -> None:
    """One move through the service the API calls (its checks, waivers and "go on")."""
    from app.services import lifecycle_service

    if move.to in lifecycle_service.STATE_ACTIONS:
        await lifecycle_service.set_state(session, feature, caller, action=move.to,
                                          reason=move.note, waivers=dict(move.waivers))
    elif lifecycle.stage_index(move.to) < lifecycle.stage_index(feature.stage):
        await lifecycle_service.reopen(session, feature, caller, target=move.to,
                                       reason=move.note or "")
    else:
        await lifecycle_service.advance(session, feature, caller, target=move.to,
                                        waivers=dict(move.waivers), go_on=move.go_on,
                                        note=move.note)
    await session.flush()


async def _build_review_notes(session: AsyncSession, refs: _Refs) -> None:
    """A person's reviews of finished work that raised concerns, dated in the past: the notes
    that keep coming back are what the project's rule suggestions read (one theme for the
    code, one for the process, while the suite is connected)."""
    for spec in refs.ds.review_notes:
        task = refs.tasks.get(spec.project_key, {}).get(spec.task)
        user = refs.users.get(spec.by)
        if task is None or user is None:
            continue
        caller = await work_service.caller_for(session, user, None, is_agent=False)
        review = await work_service.add_artifact(
            session, task, ArtifactKind.review, caller=caller, verdict="concerns",
            body="\n".join(f"- {note}" for note, _ in spec.findings),
            data={"verdict": "concerns",
                  "findings": [{"note": note, "path": path} for note, path in spec.findings]})
        review.created_at = review.updated_at = utcnow() - timedelta(days=spec.days_ago)
    await session.flush()


async def _build_features(session: AsyncSession, refs: _Refs) -> None:
    """The feature lifecycle (docs/LEARNING_SUITE.md §4): each feature made and moved through
    `lifecycle_service` as the people who did it — its exit checks assessed, its waivers and
    "go on"s recorded, canopy following its stories — then each move dated back, so the board,
    the cockpits' history and the stalled and waiting alerts read like weeks of work."""
    from app.services import lifecycle_service

    base = utcnow()
    callers: dict[str, work_service.Caller] = {}

    async def caller_for(email: str) -> work_service.Caller | None:
        if email not in callers:
            user = refs.users.get(email)
            if user is None:
                return None
            callers[email] = await work_service.caller_for(session, user, None, is_agent=False)
        return callers[email]

    for spec in refs.ds.features:
        project = refs.projects.get(spec.project_key)
        creator = await caller_for(spec.by)
        if project is None or project.id is None or creator is None:
            continue
        fields, rows, docs = await _feature_links(session, refs, spec, project)
        try:
            feature = await lifecycle_service.create_feature(session, project, creator, fields)
        except lifecycle_service.LifecycleError:
            continue  # tests/test_demo_seed.py pins that every feature is made
        fid = _req(feature.id)
        for row in rows:
            await lifecycle_service.check_link(session, _req(project.id), fid)
            row.feature_id = fid
        for doc in docs:
            session.add(DocLink(doc_id=_req(doc.id), entity_type=DocLinkEntity.feature.value,
                                entity_id=fid, relation=DocRelation.reference.value))
        created = base - timedelta(days=spec.created_days_ago)
        feature.created_at = created
        seen: set[int] = set()
        await _retime_feature(session, feature, seen, created, ())
        for move in spec.moves:
            caller = await caller_for(move.by or spec.by)
            if caller is None:
                break
            try:
                await _move_feature(session, feature, move, caller)
            except lifecycle_service.LifecycleError:
                break  # tests/test_demo_seed.py pins where every feature ends
            at = base - timedelta(days=move.days_ago)
            followed = tuple(base - timedelta(days=d) for d in move.followed_days_ago)
            await _retime_feature(session, feature, seen, at, followed)
    lifecycle.take_story_events(session.info)


async def _retime_feature(
    session: AsyncSession, feature: ProductFeature, seen: set[int], at: datetime,
    followed: tuple[datetime, ...],
) -> None:
    """Date the events a move just made: the move at `at`, canopy's follow-ups after it at
    `followed` (a minute apart when not given)."""
    from app.services import lifecycle_service

    await session.flush()
    events = [e for e in (await session.execute(
        select(FeatureStageEvent).where(FeatureStageEvent.feature_id == feature.id)
        .order_by(col(FeatureStageEvent.id))
    )).scalars().all() if e.id not in seen]
    seen.update(_req(e.id) for e in events)
    times = [at, *[
        followed[i - 1] if i - 1 < len(followed) else at + timedelta(minutes=i)
        for i in range(1, len(events))
    ]]
    lifecycle_service.retime(feature, events, times)
    await session.flush()


async def load_seed_data(
    session: AsyncSession, keep_user_ids: set[int], dataset: Dataset | None = None
) -> dict[str, int]:
    """Build a full demo dataset on an (assumed) empty domain. Returns the summary counts.

    ``dataset`` picks the narrative (default: the e-commerce one); see ``DATASETS`` in the
    package init."""
    refs = _Refs(ds=dataset or ECOMMERCE)
    await doc_kinds.ensure_builtins(session)  # the kind catalog (a reset wipes it)
    await _build_users(session, refs)
    await _build_team(session, refs)
    await _build_teams(session, refs)
    await _build_initiatives(session, refs)
    await _build_projects(session, refs)
    await _build_allocations(session, refs)
    await _build_sprints(session, refs)
    await _build_connections(session, refs)
    await _build_scenarios(session, refs)
    await _build_leadership_notes(session, refs)
    await _build_proposals(session, refs)
    await _build_rules(session, refs)
    await _build_agent_work(session, refs)
    await _build_stage_policies(session, refs)
    await _build_webhooks(session, refs)
    await _build_repositories(session, refs)
    await _build_learning_suite(session, refs)
    await _build_knowledge(session, refs)
    await _build_suite_runs(session, refs)
    await _share_knowledge(session, refs)
    await _build_review_notes(session, refs)
    await _build_features(session, refs)
    await session.commit()
    return await seed_summary(session)


async def reseed(
    session: AsyncSession, keep_user_ids: set[int], dataset: Dataset | None = None
) -> dict[str, int]:
    """Wipe everything (keeping the operator) and rebuild a demo dataset from scratch."""
    await clear_all_data(session, keep_user_ids)
    return await load_seed_data(session, keep_user_ids, dataset)


async def _count(session: AsyncSession, model: type[SQLModel]) -> int:
    result = await session.execute(select(func.count()).select_from(model))
    return int(result.scalar() or 0)


async def seed_summary(session: AsyncSession) -> dict[str, int]:
    """Per-entity row counts — drives the admin panel + tells whether data is loaded."""
    models: dict[str, type[SQLModel]] = {
        "users": User, "engineers": Engineer, "initiatives": Initiative, "projects": Project,
        "tasks": Task, "milestones": Milestone, "dependencies": Dependency,
        "allocations": Allocation, "decisions": ArchitectureDecision,
        "components": ArchitectureComponent, "risks": RiskItem, "specs": Spec,
        "outcomes": Outcome, "blockers": Blocker, "retrospectives": Retrospective,
        "draft_plans": DraftPlan, "connections": Connection, "scenarios": Scenario,
        "activity_events": ActivityEvent, "status_history": TaskStatusHistory,
        "documents": DocReference, "doc_links": DocLink, "proposals": Proposal,
        "work_claims": WorkClaim, "gates": Gate, "stage_policies": StagePolicy,
        "rules": DeliveryRule, "webhooks": OutboundWebhook,
        "repositories": ProjectRepository, "dev_profiles": DevProfile,
        "features": ProductFeature, "feature_events": FeatureStageEvent,
    }
    return {name: await _count(session, model) for name, model in models.items()}
