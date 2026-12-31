"""The work queue, database side — docs/AGENT_EXECUTION.md §6, §8, §9, §12.

**The only writer** of `WorkClaim.state` and of `Task.active_claim_id`
(`tests/test_work_invariants.py` pins it). A claim is made with a compare-and-swap that behaves
the same on PostgreSQL, MySQL/MariaDB and SQLite — no `SKIP LOCKED`, no `RETURNING`, no
savepoints: insert the claim, then `UPDATE task SET active_claim_id = :new WHERE id = :task AND
active_claim_id IS NULL`; one row changed means the claim is ours, zero means another session
won, and the inserted row is removed before trying the next candidate. Every claim-bound write
first renews the lease with `UPDATE workclaim … WHERE id = :id AND state = 'active'`; zero rows
is `409 claim_lost`, so a session whose lease was taken over changes nothing (fencing).

Status changes still go through `workflow.move_task` → `record_transition`, the single status
writer. Nothing here commits unless a function says so; the API layer commits.
"""

from __future__ import annotations

import fnmatch
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.core.config import settings
from app.core.events import publish
from app.models.agent_token import AgentTokenRecord
from app.models.architecture import (
    ADRComponentLink,
    ADRFitnessFunction,
    ArchitectureComponent,
    ArchitectureDecision,
    ComponentCodeBinding,
    TaskComponentLink,
)
from app.models.base import (
    CANOPY_OWNER,
    ActorKind,
    AgentIntake,
    ArtifactKind,
    ClaimOutcome,
    ClaimState,
    CriterionSource,
    CriterionStatus,
    Delegation,
    GateDecision,
    GateKind,
    GateStatus,
    TaskType,
    UserRole,
    WorkEventKind,
    utcnow,
)
from app.models.gate import Gate
from app.models.project import Blocker, Project, Task
from app.models.spec import CASE_REFS_LIMIT, EVIDENCE_NOTE_LIMIT, CriterionEvent, SpecCriterion
from app.models.team import Engineer
from app.models.user import User
from app.models.work import TaskArtifact, WorkClaim, WorkEvent
from app.services import flow, policy_service, review_criteria, specs, stage_policy, work_queue
from app.services.access import engineer_ids_for_user, planners_of, project_can_edit
from app.services.sprint_service import active_sprints, project_delivery
from app.services.stage_policy import ActorFact, Pipeline, PullRequestFact, StageDef
from app.services.work_queue import CallerFacts, ClaimFact, Readiness, TaskFacts
from app.services.workflow import (
    TrackingError,
    category_of_task,
    move_task,
    resolve_workflow,
    wip_counts,
    wip_scope_project_ids,
)

# --------------------------------------------------------------------------- #
# Errors + the caller
# --------------------------------------------------------------------------- #


class WorkError(Exception):
    """A refused work-queue operation, mapped to an HTTP status with a machine-readable code."""

    def __init__(self, code: str, message: str, status_code: int, **extra: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.extra = extra

    def detail(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, **self.extra}


# A branch a session names (a hand-off's or a heartbeat's `branch`): a git ref name, so the
# session's text can't carry anything else into what canopy shows (the review of C4, A3).
_BRANCH_FORM = re.compile(r"^[A-Za-z0-9._/-]{1,255}$")


def is_branch_name(value: str) -> bool:
    """A git branch name as canopy accepts one from a session: letters, digits and `._/-`, at
    most 255; no `..` or `//`, never starting with `-` or `/`, never ending with `/`, `.` or
    `.lock`. Pure."""
    return (bool(_BRANCH_FORM.match(value)) and ".." not in value and "//" not in value
            and not value.startswith(("-", "/")) and not value.endswith(("/", ".", ".lock")))


def check_branch(value: str | None) -> None:
    """Refuse a branch that isn't a git ref name (422 `invalid_branch`), before anything is
    saved."""
    if value is None or value == "":
        return
    if not is_branch_name(value):
        raise WorkError(
            "invalid_branch",
            "A branch is a git ref name: letters, digits and . _ / - only (at most 255), with no "
            "'..', not starting with '-' or '/', not ending with '/', '.' or '.lock'.",
            422,
        )


@dataclass
class Caller:
    """Who is calling: the person, the agent token they issued (None for their own session),
    and their engineer record (the accountable owner when they pull unassigned work)."""

    user: User
    token: AgentTokenRecord | None = None
    is_agent: bool = False
    engineer_id: int | None = None

    @property
    def user_id(self) -> int:
        assert self.user.id is not None
        return self.user.id

    @property
    def token_id(self) -> int | None:
        return self.token.id if self.token is not None else None

    @property
    def actor_kind(self) -> str:
        return ActorKind.agent.value if self.is_agent else ActorKind.human.value

    @property
    def name(self) -> str:
        base = self.user.full_name or self.user.email
        if self.is_agent and self.token is not None:
            return f"{base} (agent: {self.token.label})"
        return f"{base} (agent)" if self.is_agent else base

    def actor_fact(self, session_ref: str | None = None) -> ActorFact:
        """This caller as an actor; `session_ref` names the session asking (a claim's
        `agent.session_ref`, the queue's `session_ref`), for `distinct_actor` by session."""
        return ActorFact(agent_token_id=self.token_id, user_id=self.user_id,
                         session_ref=session_ref)


async def caller_for(
    session: AsyncSession, user: User, token: AgentTokenRecord | None, *, is_agent: bool
) -> Caller:
    engineer = (
        await session.execute(select(Engineer).where(Engineer.user_id == user.id))
    ).scalars().first()
    return Caller(
        user=user,
        token=token,
        is_agent=is_agent,
        engineer_id=engineer.id if engineer is not None else None,
    )


# --------------------------------------------------------------------------- #
# Events
# --------------------------------------------------------------------------- #


def record_event(
    session: AsyncSession,
    *,
    kind: WorkEventKind,
    project_id: int,
    task_id: int | None,
    caller: Caller | None = None,
    actor_kind: str | None = None,
    claim_id: int | None = None,
    gate_id: int | None = None,
    artifact_id: int | None = None,
    data: dict[str, Any] | None = None,
    at: datetime | None = None,
) -> WorkEvent:
    event = WorkEvent(
        task_id=task_id,
        project_id=project_id,
        at=at or utcnow(),
        kind=kind.value,
        actor_kind=actor_kind or (caller.actor_kind if caller else ActorKind.system.value),
        user_id=caller.user_id if caller else None,
        agent_token_id=caller.token_id if caller else None,
        work_claim_id=claim_id,
        gate_id=gate_id,
        artifact_id=artifact_id,
        data=data or {},
    )
    session.add(event)
    return event


async def notify(project_id: int, task_id: int | None = None, **extra: Any) -> None:
    """Live refresh for boards, task panels, the Agents view and the inbox (§K) — and, when the
    change queued outbound notifications, a nudge to the worker that delivers them."""
    await publish({"type": "work", "project_id": project_id, "task_id": task_id, **extra})
    from app.services import notify as outbound

    await outbound.kick()


# --------------------------------------------------------------------------- #
# Facts
# --------------------------------------------------------------------------- #


def claim_fact(claim: WorkClaim) -> ClaimFact:
    assert claim.id is not None
    return ClaimFact(
        id=claim.id, task_id=claim.task_id, role=claim.role, stage=claim.stage,
        state=claim.state, outcome=claim.outcome, claimed_at=claim.claimed_at,
        lease_expires_at=claim.lease_expires_at, agent_token_id=claim.agent_token_id,
        user_id=claim.user_id, progress_note=claim.progress_note,
    )


async def attempt_resets(session: AsyncSession, task_ids: Sequence[int]) -> dict[int, datetime]:
    """Per task, the last time a person said "retry with guidance" on a parking escalation."""
    if not task_ids:
        return {}
    rows = (
        await session.execute(
            select(Gate).where(
                col(Gate.task_id).in_(task_ids),
                Gate.decision == GateDecision.retry.value,
            )
        )
    ).scalars().all()
    out: dict[int, datetime] = {}
    for gate in rows:
        if gate.decided_at is not None:
            out[gate.task_id] = max(out.get(gate.task_id, gate.decided_at), gate.decided_at)
    return out


def unfinished_at(claims: Sequence[ClaimFact], reset: datetime | None, stage_key: str) -> int:
    """Unfinished attempts at one stage since the later of the last reset and the last time
    that stage's work was finished."""
    finished = [
        c.claimed_at for c in claims
        if c.stage.casefold() == stage_key and c.outcome in (
            ClaimOutcome.advanced.value, ClaimOutcome.returned.value
        )
    ]
    since_candidates = [d for d in (reset, max(finished, default=None)) if d is not None]
    since = max(since_candidates) if since_candidates else None
    return work_queue.unfinished_attempts(claims, stage_key, since)


def stage_attempts(
    claims: Sequence[ClaimFact], reset: datetime | None, pipeline: Pipeline
) -> dict[str, int]:
    """Unfinished attempts per agent stage (`unfinished_at`)."""
    return {stage.key: unfinished_at(claims, reset, stage.key)
            for stage in pipeline.stages if stage.is_agent_stage}


def last_reset(gates: Sequence[Gate]) -> datetime | None:
    """The last time a person said "retry with guidance" on one task's gates."""
    return max((g.decided_at for g in gates if g.decision == GateDecision.retry.value
                and g.decided_at is not None), default=None)


async def column_attempts_of(
    session: AsyncSession, claims: Sequence[WorkClaim]
) -> dict[int, int]:
    """Each claim's attempt at its column (`work_queue.column_attempts`), read from every claim
    of their tasks — as a claim is read, never stored."""
    task_ids = sorted({c.task_id for c in claims})
    if not task_ids:
        return {}
    rows = (
        await session.execute(
            select(WorkClaim.id, WorkClaim.task_id, WorkClaim.stage)
            .where(col(WorkClaim.task_id).in_(task_ids))
        )
    ).all()
    return work_queue.column_attempts((int(r[0]), int(r[1]), str(r[2])) for r in rows)


@dataclass
class ProjectWork:
    project: Project
    pipeline: Pipeline
    tasks: list[Task]
    facts: dict[int, TaskFacts]
    claims: dict[int, list[ClaimFact]]
    wip_full: set[str]
    sprint_names: list[str] = field(default_factory=list)  # the team's active sprints


async def load_project_work(
    session: AsyncSession, project: Project, *, task_ids: Sequence[int] | None = None
) -> ProjectWork:
    """The delegated leaf tasks of a project with everything readiness reads."""
    assert project.id is not None
    pipeline = await policy_service.resolve_pipeline(session, project)
    stmt = select(Task).where(
        Task.project_id == project.id,
        Task.type != TaskType.summary,
        Task.delegation == Delegation.agent.value,
    )
    if task_ids is not None:
        stmt = stmt.where(col(Task.id).in_(list(task_ids)))
    tasks = list((await session.execute(stmt.order_by(col(Task.id)))).scalars().all())
    ids = [t.id for t in tasks if t.id is not None]
    claims_by_task: dict[int, list[ClaimFact]] = {}
    gates_open: dict[int, int] = {}
    blockers_open: dict[int, int] = {}
    if ids:
        for claim in (
            await session.execute(select(WorkClaim).where(col(WorkClaim.task_id).in_(ids)))
        ).scalars().all():
            claims_by_task.setdefault(claim.task_id, []).append(claim_fact(claim))
        for gate in (
            await session.execute(
                select(Gate).where(
                    col(Gate.task_id).in_(ids), Gate.status == GateStatus.open.value
                )
            )
        ).scalars().all():
            gates_open[gate.task_id] = gates_open.get(gate.task_id, 0) + 1
        for blocker in (
            await session.execute(
                select(Blocker).where(
                    col(Blocker.task_id).in_(ids), col(Blocker.resolved_at).is_(None)
                )
            )
        ).scalars().all():
            blockers_open[blocker.task_id] = blockers_open.get(blocker.task_id, 0) + 1
    resets = await attempt_resets(session, ids)
    sprint_ids: set[int] | None = None
    sprint_names: list[str] = []
    delivery = await project_delivery(session, project)
    if delivery.uses_sprints:
        sprints = await active_sprints(session, delivery.team_id)
        sprint_ids = {s.id for s in sprints if s.id is not None}
        sprint_names = [s.name for s in sprints]
    facts: dict[int, TaskFacts] = {}
    for task in tasks:
        assert task.id is not None
        claims = claims_by_task.get(task.id, [])
        active = next((c for c in claims if c.id == task.active_claim_id), None)
        facts[task.id] = TaskFacts(
            task_id=task.id,
            project_id=task.project_id,
            status=task.status,
            category=category_of_task(task),
            is_summary=task.type == TaskType.summary,
            delegated=task.delegation == Delegation.agent.value,
            assignee_engineer_id=task.assignee_engineer_id,
            rank=flow.effective_rank(task.board_rank, task.id),
            active_claim=active,
            open_gates=gates_open.get(task.id, 0),
            open_blockers=blockers_open.get(task.id, 0),
            in_active_sprint=None if sprint_ids is None else task.sprint_id in sprint_ids,
            stage_attempts=stage_attempts(claims, resets.get(task.id), pipeline),
            awaiting_move=awaiting_move(task),
        )
    wip_full: set[str] = set()
    view = await resolve_workflow(session, project)
    if view.wip_enforcement == "block":
        counts = await wip_counts(session, await wip_scope_project_ids(session, project, view))
        for column in view.columns:
            if column.wip_limit is not None and counts.get(column.name.casefold(), 0) >= (
                column.wip_limit
            ):
                wip_full.add(column.name.casefold())
    return ProjectWork(project=project, pipeline=pipeline, tasks=tasks, facts=facts,
                       claims=claims_by_task, wip_full=wip_full, sprint_names=sprint_names)


async def card_waits(
    session: AsyncSession, project: Project, task_ids: Sequence[int]
) -> dict[int, list[work_queue.CardWait]]:
    """What each delegated card among `task_ids` still waits for before a session can claim it,
    and who does it (`work_queue.card_waits`), in a fixed number of queries. A card that waits
    for nothing has no entry; empty with `ai.work_queue` off."""
    from app.services.features import feature_enabled
    from app.services.sprint_service import tracker_syncing_sprints

    if not task_ids or not await feature_enabled(session, "ai.work_queue"):
        return {}
    work = await load_project_work(session, project, task_ids=task_ids)
    if not work.tasks:
        return {}
    stages = {tid: work_queue.next_agent_stage(facts, work.pipeline)[0]
              for tid, facts in work.facts.items()}
    held = [tid for tid, stage in stages.items() if stage is not None and any(
        c.check == "dependencies_done" and c.enforcement == "block" for c in stage.enter_checks)]
    depends = await policy_service.unfinished_predecessors(session, held)
    sprint_tracker = (await tracker_syncing_sprints(session, project.id or 0)
                      if any(is_mirrored(t) for t in work.tasks) else None)
    now = utcnow()
    out: dict[int, list[work_queue.CardWait]] = {}
    for task in work.tasks:
        assert task.id is not None
        mirrored = is_mirrored(task)
        found = work_queue.card_waits(
            work.facts[task.id], work.pipeline, intake=project.agent_intake, now=now,
            tracker=str(task.status_owner) if mirrored else None,
            sprint=" or ".join(work.sprint_names) or None,
            sprint_tracker=sprint_tracker if mirrored else None,
            depends_on=[p.key or p.name for p in depends.get(task.id, [])],
        )
        if found:
            out[task.id] = found
    return out


async def caller_facts(session: AsyncSession, caller: Caller, project: Project) -> CallerFacts:
    from app.services.dev_profile_service import CONTRIBUTOR_ROLES  # it imports this module

    token = caller.token
    return CallerFacts(
        may_plan=await project_can_edit(session, caller.user, project),
        engineer_id=caller.engineer_id,
        roles_allowed=list(token.roles or []) if token is not None else [],
        project_ids_allowed=list(token.project_ids or []) if token is not None else [],
        contributor=UserRole(caller.user.role) in CONTRIBUTOR_ROLES,
        engineer_ids=await engineer_ids_for_user(session, caller.user),
    )


async def who_may_claim(
    session: AsyncSession, project: Project, task: Task, stage: StageDef, *, viewer: bool = False
) -> str:
    """The `{detail}` of a `not_permitted` refusal of another person's task at `stage`: who may
    claim it, and who can widen it (spec 2.3; `work_queue.not_permitted_detail`). Names are never
    emails."""
    assignee = (await session.get(Engineer, task.assignee_engineer_id)
                if task.assignee_engineer_id is not None else None)
    planners = await planners_of(session, project)
    # An admin is never the planner named: with no other, the sentence says "an admin". The
    # assignee names themselves already, so another planner is named before them.
    named = [u for u in planners if u.role != UserRole.admin]
    theirs = assignee.user_id if assignee is not None else None
    named.sort(key=lambda u: u.id == theirs)
    account = await session.get(User, theirs) if theirs is not None else None
    who = work_queue.person_name(
        assignee.name if assignee is not None else None,
        account.full_name if account is not None else None,
    )
    view = await resolve_workflow(session, project)
    return work_queue.not_permitted_detail(
        assignee=who or "someone else",
        planner=(work_queue.person_name(named[0].full_name) or f"user {named[0].id}")
        if named else None,
        others=len(planners) - 1, column=stage.status_name, hands_off=stage.hands_off,
        claimants=stage.claimants, columns_from=view.scope, viewer=viewer,
    )


def judge(
    work: ProjectWork, task_id: int, role: str, caller: CallerFacts,
    ctx: stage_policy.EvalContext | None, now: datetime,
) -> Readiness:
    """Is the task ready for `role` for this caller, given what the stage checks read of it
    (`ctx`; None leaves the checks out)? Pure."""
    facts = work.facts[task_id]
    stage, pull = work_queue.locate(facts, work.pipeline, role)
    entry_failures: list[str] = []
    claim_failures: list[str] = []
    if stage is not None and ctx is not None:
        if pull:
            entry_failures = [r.check for r in stage_policy.evaluate(stage, ctx).failures]
        # Who may work it (a different session must review, …): the check's own words, so a
        # refusal says why — by session or, with no reference to compare, by token — and who can.
        refused = stage_policy.evaluate(stage, ctx, phase="claim").failures
        claim_failures = [stage_policy.claim_refusal(stage, refused)] if refused else []
    return work_queue.readiness(
        facts, work.pipeline, role, intake=work.project.agent_intake, caller=caller, now=now,
        entry_failures=entry_failures, claim_failures=claim_failures, wip_full=work.wip_full,
    )


async def readiness_of(
    session: AsyncSession,
    work: ProjectWork,
    task: Task,
    role: str,
    caller: CallerFacts,
    actor: ActorFact | None,
    now: datetime,
    *,
    explain: bool = False,
) -> Readiness:
    """`explain` fills a `not_permitted` verdict's detail with who may claim it (a few reads the
    queue's counts don't need)."""
    assert task.id is not None
    stage, _pull = work_queue.locate(work.facts[task.id], work.pipeline, role)
    ctx = await policy_service.evaluation_context(
        session, task, work.pipeline, actor="agent", current=actor
    ) if stage is not None else None
    verdict = judge(work, task.id, role, caller, ctx, now)
    if explain and verdict.reason == work_queue.REASON_NOT_PERMITTED:
        if caller.project_ids_allowed and task.project_id not in caller.project_ids_allowed:
            verdict.detail = work_queue.OTHER_PROJECTS_ONLY
        elif stage is not None:
            verdict.detail = await who_may_claim(session, work.project, task, stage,
                                                 viewer=not caller.contributor)
    return verdict


# --------------------------------------------------------------------------- #
# The queue
# --------------------------------------------------------------------------- #


@dataclass
class QueueItem:
    task: Task
    project: Project
    stage: str
    pull: bool
    order: tuple[int, int, int]


@dataclass
class QueueResult:
    ready: list[QueueItem] = field(default_factory=list)
    reasons: dict[str, int] = field(default_factory=dict)
    roles: list[str] = field(default_factory=list)


async def projects_for_repo(session: AsyncSession, repo: str) -> set[int]:
    """Projects whose code lives in `repo` (owner/name): the repository map first, then the
    components' code bindings (`repositories.find_projects`, docs/LEARNING_SUITE.md §2.3)."""
    from app.services import repositories

    return {found.project_id for found in await repositories.find_projects(session, repo)}


async def scoped_projects(
    session: AsyncSession,
    caller: Caller,
    *,
    project_id: int | None = None,
    team_id: int | None = None,
    repo: str | None = None,
) -> list[Project]:
    stmt = select(Project).where(col(Project.archived).is_(False))
    if project_id is not None:
        stmt = stmt.where(Project.id == project_id)
    projects = list((await session.execute(stmt.order_by(col(Project.id)))).scalars().all())
    if team_id is not None:
        from app.services.org import project_team_id

        projects = [p for p in projects if await project_team_id(session, p) == team_id]
    if repo:
        ids = await projects_for_repo(session, repo)
        projects = [p for p in projects if p.id in ids]
    token = caller.token
    if token is not None and token.project_ids:
        allowed = set(token.project_ids)
        projects = [p for p in projects if p.id in allowed]
    return projects


async def find_work(
    session: AsyncSession,
    caller: Caller,
    role: str,
    *,
    project_id: int | None = None,
    team_id: int | None = None,
    repo: str | None = None,
    now: datetime | None = None,
    session_ref: str | None = None,
) -> QueueResult:
    """The ready tasks for `role`, best first, and why the rest of the delegated work isn't.
    `session_ref` names the session asking, for the claim-time checks (`distinct_actor` by
    session); without one, those checks read the caller's token alone."""
    now = now or utcnow()
    result = QueueResult()
    for project in await scoped_projects(
        session, caller, project_id=project_id, team_id=team_id, repo=repo
    ):
        if project.agent_intake == AgentIntake.off.value:
            continue
        work = await load_project_work(session, project)
        for r in work.pipeline.roles():
            if r not in result.roles:
                result.roles.append(r)
        if not work.tasks:
            continue
        facts = await caller_facts(session, caller, project)
        for task in work.tasks:
            verdict = await readiness_of(
                session, work, task, role, facts, caller.actor_fact(session_ref), now
            )
            if verdict.ready and verdict.stage is not None:
                assert task.id is not None
                result.ready.append(
                    QueueItem(task=task, project=project, stage=verdict.stage, pull=verdict.pull,
                              order=work_queue.order_key(work.facts[task.id], verdict))
                )
            elif verdict.reason and verdict.reason != work_queue.REASON_NOT_IN_STAGE:
                result.reasons[verdict.reason] = result.reasons.get(verdict.reason, 0) + 1
    result.ready.sort(key=lambda item: item.order)
    return result


# --------------------------------------------------------------------------- #
# Claiming
# --------------------------------------------------------------------------- #


# `Task.active_claim_id` between reserving a task and inserting its claim — within one
# transaction, so no other session ever reads it.
RESERVED = -1


@dataclass
class AgentInfo:
    label: str | None = None
    runner: str | None = None
    session_ref: str | None = None


async def active_claims_of(session: AsyncSession, caller: Caller) -> list[WorkClaim]:
    """The live claims this caller's token holds (a person's own session: theirs without a
    token)."""
    stmt = select(WorkClaim).where(
        WorkClaim.state == ClaimState.active.value, WorkClaim.user_id == caller.user_id
    )
    if caller.token_id is not None:
        stmt = stmt.where(WorkClaim.agent_token_id == caller.token_id)
    else:
        stmt = stmt.where(col(WorkClaim.agent_token_id).is_(None))
    return list((await session.execute(stmt.order_by(col(WorkClaim.id)))).scalars().all())


def claim_limit(caller: Caller) -> int:
    return caller.token.max_active_claims if caller.token is not None else 1


async def _expire_if_lapsed(
    session: AsyncSession, task: Task, now: datetime
) -> bool:
    """When the task's claim has a lapsed lease, expire it (compare-and-swap) and clear the
    pointer. Returns True when the task is now free."""
    if task.active_claim_id is None:
        return True
    old = await session.get(WorkClaim, task.active_claim_id)
    if old is not None and old.state == ClaimState.active.value and old.lease_expires_at > now:
        return False
    if old is not None and old.state == ClaimState.active.value:
        changed = await session.execute(
            update(WorkClaim)
            .where(
                col(WorkClaim.id) == old.id,
                col(WorkClaim.state) == ClaimState.active.value,
                col(WorkClaim.lease_expires_at) < now,
            )
            .values(state=ClaimState.expired.value, outcome=ClaimOutcome.expired.value,
                    finished_at=now, end_reason="expired")
            .execution_options(synchronize_session=False)
        )
        if changed.rowcount == 1:  # type: ignore[attr-defined]
            await session.refresh(old)
            record_event(session, kind=WorkEventKind.claim_ended, project_id=task.project_id,
                         task_id=task.id, actor_kind=ActorKind.system.value, claim_id=old.id,
                         data={"outcome": ClaimOutcome.expired.value, "reason": "expired"})
    await session.execute(
        update(Task)
        .where(col(Task.id) == task.id, col(Task.active_claim_id) == task.active_claim_id)
        .values(active_claim_id=None)
        .execution_options(synchronize_session=False)
    )
    await session.refresh(task)
    if task.active_claim_id is not None:
        return False
    if old is not None and old.outcome == ClaimOutcome.expired.value:
        project = await session.get(Project, task.project_id)
        if project is not None:
            pipeline = await policy_service.resolve_pipeline(session, project)
            stage = pipeline.stage(old.stage)
            if stage is not None and await park_if_exhausted(session, task, stage):
                return False
    return True


async def _try_claim(
    session: AsyncSession,
    caller: Caller,
    task: Task,
    project: Project,
    stage: StageDef,
    pull: bool,
    *,
    role: str,
    agent: AgentInfo,
    idempotency_key: str,
    now: datetime,
) -> WorkClaim | None:
    """One compare-and-swap attempt on one task. None when another session got there first
    (or a pull would break a WIP limit).

    The task is reserved *before* the claim row is inserted: an INSERT's foreign-key check takes
    a shared lock on the task row, so inserting first lets two racing claims deadlock on MySQL
    (each holds the shared lock the other's UPDATE waits for). Reserving first, the loser's
    UPDATE simply waits for the winner's commit, then matches no row."""
    assert task.id is not None
    if not await _expire_if_lapsed(session, task, now):
        return None
    won = await session.execute(
        update(Task)
        .where(col(Task.id) == task.id, col(Task.active_claim_id).is_(None))
        .values(active_claim_id=RESERVED)
        .execution_options(synchronize_session=False)
    )
    if won.rowcount != 1:  # type: ignore[attr-defined]
        await session.refresh(task)
        return None
    # The profile the work is done under, while the learning suite is connected (§6.6). Only the
    # winner reads it, and with plain reads, which add no lock to the reservation's.
    from app.services.work_brief import claim_profile

    profile = await claim_profile(session, task, role)
    claim = WorkClaim(
        task_id=task.id,
        role=role,
        stage=stage.status_name,
        attempt=1,  # set below, from the claims as committed now
        state=ClaimState.active.value,
        user_id=caller.user_id,
        agent_token_id=caller.token_id,
        agent_label=(agent.label or (caller.token.label if caller.token else None)),
        runner=agent.runner,
        session_ref=agent.session_ref,
        idempotency_key=idempotency_key,
        claimed_at=now,
        heartbeat_at=now,
        lease_minutes=stage.lease_minutes,
        lease_expires_at=work_queue.lease_expiry(now, stage.lease_minutes),
        profile=profile,
    )
    session.add(claim)
    await session.flush()
    assert claim.id is not None
    # What the claim decides on, read as committed now, not as the request first read it. At
    # REPEATABLE READ (MySQL's and MariaDB's default) a plain SELECT reads the transaction's
    # snapshot, which may predate a claim another session made and ended, or the attempt that
    # parked the task; a locking read reads the latest committed rows, as PostgreSQL's READ
    # COMMITTED does (SQLite ignores the lock). The claim row goes in first: the locks these
    # reads take on the claims' index would otherwise stop another task's claim from going in
    # while this one's waits on its own, a deadlock.
    claims = list((await session.execute(
        select(WorkClaim).where(WorkClaim.task_id == task.id).with_for_update()
        .execution_options(populate_existing=True)
    )).scalars().all())
    gates = list((await session.execute(
        select(Gate).where(Gate.task_id == task.id).with_for_update()
        .execution_options(populate_existing=True)
    )).scalars().all())
    earlier = [claim_fact(c) for c in claims if c.id != claim.id]
    parked = (
        work_queue.REASON_GATE_OPEN if any(g.status == GateStatus.open.value for g in gates)
        else work_queue.REASON_PARKED
        if unfinished_at(earlier, last_reset(gates), stage.key) >= stage.max_attempts
        else None
    )
    if parked is not None:
        # Parked since the request first read it (the review's C23-6): give the task back.
        await session.execute(
            update(Task)
            .where(col(Task.id) == task.id, col(Task.active_claim_id) == RESERVED)
            .values(active_claim_id=None)
            .execution_options(synchronize_session=False)
        )
        await session.delete(claim)
        await session.flush()
        await session.refresh(task)
        raise WorkError("not_ready", f"Task isn't ready for {role}: {parked}", 409,
                        reasons=[parked])
    claim.attempt = work_queue.next_attempt(c.attempt for c in claims if c.id != claim.id)
    column_attempt = work_queue.column_attempts(
        (c.id, c.task_id, c.stage) for c in claims if c.id is not None
    )[claim.id]
    await session.flush()
    await session.execute(
        update(Task)
        .where(col(Task.id) == task.id, col(Task.active_claim_id) == RESERVED)
        .values(active_claim_id=claim.id)
        .execution_options(synchronize_session=False)
    )
    await session.refresh(task)
    if pull and is_mirrored(task):
        # canopy doesn't write a tracker's status: the claim is canopy's, and the session moves
        # the ticket into the stage itself (§17) — the expected move, not an unsanctioned one.
        clear_for_tracker(session, task, stage.status_name, caller=caller, claim=claim,
                          reason="claimed")
    elif pull:
        try:
            await move_task(
                session, task, to_status=stage.status_name, author=caller.name,
                actor_kind=caller.actor_kind, work_claim_id=claim.id,
            )
        except TrackingError:
            await session.execute(
                update(Task)
                .where(col(Task.id) == task.id, col(Task.active_claim_id) == claim.id)
                .values(active_claim_id=None)
                .execution_options(synchronize_session=False)
            )
            await session.delete(claim)
            await session.flush()
            await session.refresh(task)
            return None
    if task.assignee_engineer_id is None and caller.engineer_id is not None:
        task.assignee_engineer_id = caller.engineer_id
    record_event(session, kind=WorkEventKind.claimed, project_id=project.id or task.project_id,
                 task_id=task.id, caller=caller, claim_id=claim.id,
                 data={"role": role, "stage": stage.status_name, "attempt": claim.attempt,
                       "column_attempt": column_attempt, "pulled": pull,
                       "hands_off": stage.hands_off})  # read back by `still_worked`
    return claim


async def claim_work(
    session: AsyncSession,
    caller: Caller,
    role: str,
    *,
    task_id: int | None = None,
    project_id: int | None = None,
    team_id: int | None = None,
    repo: str | None = None,
    agent: AgentInfo | None = None,
    idempotency_key: str | None = None,
    now: datetime | None = None,
) -> WorkClaim | None:
    """Claim `task_id`, or the first ready task for `role`. Returns None when nothing is ready.
    A retried call (same idempotency key, or a token already at its claim limit asking for the
    same work) returns the claim it already holds. Raises WorkError."""
    now = now or utcnow()
    agent = agent or AgentInfo()
    role = role.strip().lower()
    if caller.token is not None and caller.token.roles and role not in caller.token.roles:
        raise WorkError("role_not_allowed", f"This token may not claim work as {role!r}", 403,
                        roles=list(caller.token.roles))
    if idempotency_key:
        existing = (
            await session.execute(
                select(WorkClaim).where(WorkClaim.idempotency_key == idempotency_key)
            )
        ).scalars().first()
        if existing is not None:
            if existing.user_id != caller.user_id:
                raise WorkError("idempotency_key_reused", "That key belongs to another claim",
                                409)
            return existing
    held = await active_claims_of(session, caller)
    # A retried claim gets back the claim the token already holds in this role: the one on the
    # task it names, whatever the limit (how a session resumes after a clear), or — at the
    # limit, naming no task — the role's. Another role's claim is another session's work under
    # the same token (one person's build and review sessions, docs/LEARNING_SUITE.md §6.2),
    # never this one's. Either goes back only once the stage's claim-time checks pass for the
    # session asking, as a fresh claim would (§16.9: a build session is never handed a review).
    mine = next((c for c in held if task_id is not None and c.task_id == task_id
                 and c.role == role), None)
    if mine is None and len(held) >= claim_limit(caller):
        mine = next((c for c in held if task_id is None and c.role == role), None)
        if mine is None:
            raise WorkError(
                "claim_limit",
                "This token already holds as many claims as it allows — hand off, ask or "
                "release first, or let the session that holds it finish",
                409,
                claim_ids=[c.id for c in held],
                held_roles=sorted({c.role for c in held}),
            )
    if mine is not None:
        await check_held_claim(session, mine, caller, agent.session_ref)
        note_session(mine, caller, agent.session_ref)
        return mine
    key = (idempotency_key or uuid.uuid4().hex)[:64]
    if task_id is not None:
        task = await session.get(Task, task_id)
        if task is None:
            raise WorkError("not_found", "Task not found", 404)
        project = await session.get(Project, task.project_id)
        if project is None:
            raise WorkError("not_found", "Project not found", 404)
        if task.delegation != Delegation.agent.value:
            raise WorkError("not_delegated", "Nobody has delegated this task to agents", 409)
        work = await load_project_work(session, project, task_ids=[task_id])
        verdict = await readiness_of(
            session, work, task, role, await caller_facts(session, caller, project),
            caller.actor_fact(agent.session_ref), now, explain=True,
        )
        if not verdict.ready:
            code = ("already_claimed" if verdict.reason == work_queue.REASON_CLAIMED
                    else "no_accountable_owner" if verdict.reason == work_queue.REASON_NO_OWNER
                    else "not_ready")
            why = (verdict.detail if verdict.reason == work_queue.REASON_NOT_PERMITTED
                   and verdict.detail else verdict.reason)
            raise WorkError(code, f"Task isn't ready for {role}: {why}", 409,
                            reasons=[verdict.reason], detail_text=verdict.detail)
        stage = work.pipeline.stage(verdict.stage)
        assert stage is not None
        claim = await _try_claim(session, caller, task, project, stage, verdict.pull, role=role,
                                 agent=agent, idempotency_key=key, now=now)
        if claim is None:
            raise WorkError("already_claimed", "Another session claimed this task first", 409)
        return claim
    queue = await find_work(session, caller, role, project_id=project_id, team_id=team_id,
                            repo=repo, now=now, session_ref=agent.session_ref)
    for item in queue.ready:
        pipeline = await policy_service.resolve_pipeline(session, item.project)
        stage = pipeline.stage(item.stage)
        if stage is None:
            continue
        try:
            claim = await _try_claim(session, caller, item.task, item.project, stage, item.pull,
                                     role=role, agent=agent, idempotency_key=key, now=now)
        except WorkError as refused:
            if refused.code != "not_ready":  # parked since the queue was read: the next one
                raise
            continue
        if claim is not None:
            return claim
    return None


# --------------------------------------------------------------------------- #
# Fencing, heartbeats, ending claims
# --------------------------------------------------------------------------- #


async def get_claim(session: AsyncSession, claim_id: int) -> WorkClaim:
    claim = await session.get(WorkClaim, claim_id)
    if claim is None:
        raise WorkError("not_found", "Claim not found", 404)
    return claim


USAGE_REPORT_WINDOW = timedelta(hours=24)


def record_usage(claim: WorkClaim, caller: Caller, usage: dict[str, Any],
                 now: datetime | None = None) -> None:
    """A runner reports what its session cost after the fact (the session may have ended the
    claim itself): merged into the claim's usage, by the claim's own token, within a day."""
    ensure_holder(claim, caller)
    now = now or utcnow()
    ended = claim.finished_at or now
    if now - ended > USAGE_REPORT_WINDOW:
        raise WorkError("usage_too_late", "Report a claim's usage within a day of it ending",
                        409)
    clean = {k: v for k, v in usage.items() if v is not None}
    claim.usage = {**(claim.usage or {}), **clean, "reported_by": "runner"}


def ensure_holder(claim: WorkClaim, caller: Caller) -> None:
    """Only the session that made a claim (same person, same token) may act under it."""
    if claim.user_id != caller.user_id or claim.agent_token_id != caller.token_id:
        raise WorkError("not_claim_holder", "This claim belongs to another session", 403)


# What a claim keeps of the sessions that worked under it (docs/LEARNING_SUITE.md §6.2).
SESSION_REFS_MAX = 20
SESSION_REF_LIMIT = 200


def note_session(claim: WorkClaim, caller: Caller, session_ref: str | None) -> None:
    """A session acting under a claim — handed it back, or calling under it — joins the claim's
    sessions, so `distinct_actor` by session counts it as the claim's role. Only the holder's
    token's sessions; a reference the claim has already changes nothing; at most 20."""
    ref = (session_ref or "").strip()[:SESSION_REF_LIMIT]
    if not ref or claim.user_id != caller.user_id or claim.agent_token_id != caller.token_id:
        return
    if ref == (claim.session_ref or "").strip()[:SESSION_REF_LIMIT]:
        return
    refs = [str(r) for r in (claim.session_refs or [])]
    if ref in refs or len(refs) >= SESSION_REFS_MAX:
        return
    claim.session_refs = [*refs, ref]


async def check_held_claim(
    session: AsyncSession, claim: WorkClaim, caller: Caller, session_ref: str | None
) -> None:
    """Before a held claim goes back to a session asking for it: the claim's stage's claim-time
    checks (`distinct_actor`, `distinct_issuer`) for that session, refused as a fresh claim
    would be (409 `not_ready`, `same_actor`)."""
    task = await session.get(Task, claim.task_id)
    project = await session.get(Project, task.project_id) if task is not None else None
    if task is None or project is None:
        return
    pipeline = await policy_service.resolve_pipeline(session, project)
    stage = pipeline.stage(claim.stage)
    if stage is None:
        return
    ctx = await policy_service.evaluation_context(
        session, task, pipeline, actor="agent", current=caller.actor_fact(session_ref)
    )
    failures = stage_policy.evaluate(stage, ctx, phase="claim").failures
    if failures:
        raise WorkError(
            "not_ready",
            f"Task isn't ready for {claim.role}: {work_queue.REASON_SAME_ACTOR}",
            409, reasons=[work_queue.REASON_SAME_ACTOR],
            detail_text=stage_policy.claim_refusal(stage, failures),
        )


async def renew(session: AsyncSession, claim: WorkClaim, now: datetime | None = None) -> None:
    """Fence a claim-bound write: renew the lease if — and only if — the claim is still
    active. Zero rows changed is `409 claim_lost` and nothing else in the request happens."""
    now = now or utcnow()
    changed = await session.execute(
        update(WorkClaim)
        .where(col(WorkClaim.id) == claim.id, col(WorkClaim.state) == ClaimState.active.value)
        .values(
            heartbeat_at=now,
            lease_expires_at=work_queue.lease_expiry(now, claim.lease_minutes),
        )
        .execution_options(synchronize_session=False)
    )
    if changed.rowcount != 1:  # type: ignore[attr-defined]
        await session.refresh(claim)
        raise WorkError("claim_lost", "This claim is no longer active — stop work on this task",
                        409, state=claim.state, reason=claim.end_reason)
    await session.refresh(claim)


async def end_claim(
    session: AsyncSession,
    claim: WorkClaim,
    *,
    state: ClaimState,
    outcome: ClaimOutcome,
    reason: str | None = None,
    caller: Caller | None = None,
    usage: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> None:
    """Close a claim and release its task (the pointer is cleared only if it still names it)."""
    now = now or utcnow()
    claim.state = state.value
    claim.outcome = outcome.value
    claim.finished_at = now
    claim.end_reason = reason
    if usage:
        claim.usage = usage
    await session.execute(
        update(Task)
        .where(col(Task.id) == claim.task_id, col(Task.active_claim_id) == claim.id)
        .values(active_claim_id=None)
        .execution_options(synchronize_session=False)
    )
    task = await session.get(Task, claim.task_id)
    if task is not None:
        await session.refresh(task)
        record_event(session, kind=WorkEventKind.claim_ended, project_id=task.project_id,
                     task_id=task.id, caller=caller,
                     actor_kind=None if caller else ActorKind.system.value, claim_id=claim.id,
                     data={"outcome": outcome.value, "reason": reason})


async def supersede_claims(
    session: AsyncSession, task: Task, reason: str, caller: Caller | None = None
) -> int:
    """End every active claim on a task (a person took over, the task left the queue)."""
    claims = (
        await session.execute(
            select(WorkClaim).where(
                WorkClaim.task_id == task.id, WorkClaim.state == ClaimState.active.value
            )
        )
    ).scalars().all()
    for claim in claims:
        await end_claim(session, claim, state=ClaimState.superseded,
                        outcome=ClaimOutcome.superseded, reason=reason, caller=caller)
    return len(claims)


@dataclass
class Directive:
    directive: str  # continue | stop
    reason: str | None = None
    lease_expires_at: datetime | None = None
    heartbeat_interval_s: int = 300


async def heartbeat(
    session: AsyncSession,
    claim: WorkClaim,
    caller: Caller,
    *,
    note: str | None = None,
    steps: list[dict[str, Any]] | None = None,
    now: datetime | None = None,
) -> Directive:
    """Renew the lease (and leave a progress note). A claim that is no longer active gets a
    `stop` directive with the reason rather than an error, so a runner can stop cleanly.
    `steps` rewrite the latest plan's, only for a holder who may write it
    (`may_write_plan`); anyone else's are dropped, the lease and the note kept."""
    ensure_holder(claim, caller)
    now = now or utcnow()
    interval = work_queue.heartbeat_interval_s(claim.lease_minutes)
    task = await session.get(Task, claim.task_id)
    project = await session.get(Project, task.project_id) if task is not None else None
    if claim.state != ClaimState.active.value:
        return Directive("stop", claim.end_reason or claim.state, None, interval)
    if task is None or task.delegation != Delegation.agent.value:
        return Directive("stop", "undelegated", claim.lease_expires_at, interval)
    if project is not None and project.agent_intake == AgentIntake.off.value:
        return Directive("stop", "intake_off", claim.lease_expires_at, interval)
    if category_of_task(task) == flow.CANCELLED:
        return Directive("stop", "cancelled", claim.lease_expires_at, interval)
    try:
        await renew(session, claim, now)
    except WorkError:
        await session.refresh(claim)
        return Directive("stop", claim.end_reason or claim.state, None, interval)
    if note:
        claim.progress_note = note[:2000]
    if steps is not None and await may_write_plan(session, claim, caller, task):
        plan = await latest_artifact(session, claim.task_id, ArtifactKind.plan)
        if plan is not None:
            plan.data = {**(plan.data or {}), "steps": _clean_steps(steps)}
    return Directive("continue", None, claim.lease_expires_at, interval)


def _clean_steps(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    allowed = {"pending", "in_progress", "completed", "canceled"}
    out: list[dict[str, Any]] = []
    for step in steps[:50]:
        content = str(step.get("content") or "").strip()[:300]
        if not content:
            continue
        status = str(step.get("status") or "pending")
        out.append({"content": content, "status": status if status in allowed else "pending"})
    return out


# --------------------------------------------------------------------------- #
# Artifacts
# --------------------------------------------------------------------------- #


async def latest_artifact(
    session: AsyncSession, task_id: int, kind: ArtifactKind
) -> TaskArtifact | None:
    return (
        await session.execute(
            select(TaskArtifact)
            .where(TaskArtifact.task_id == task_id, TaskArtifact.kind == kind.value)
            .order_by(col(TaskArtifact.revision).desc())
        )
    ).scalars().first()


async def add_artifact(
    session: AsyncSession,
    task: Task,
    kind: ArtifactKind,
    *,
    body: str,
    data: dict[str, Any] | None = None,
    title: str | None = None,
    caller: Caller | None = None,
    claim: WorkClaim | None = None,
    verdict: str | None = None,
    head_sha: str | None = None,
) -> TaskArtifact:
    """Append an artifact revision. Its `provenance` and `citations` are the learning suite's
    (docs/LEARNING_SUITE.md §6.3): kept, shape-checked, on a session's artifact (one made under
    a claim) while the suite is connected — 422 `invalid_provenance` before anything is saved —
    and never otherwise."""
    assert task.id is not None
    data = dict(data or {})
    from app.services import learning_suite

    suite_raw = {name: data.pop(name) for name in learning_suite.ARTIFACT_FIELDS if name in data}
    if claim is not None:
        session.info[_DROPPED] = []
        if suite_raw:
            data.update(await _suite_fields(session, suite_raw))
    previous = await latest_artifact(session, task.id, kind)
    artifact = TaskArtifact(
        task_id=task.id,
        kind=kind.value,
        revision=(previous.revision + 1) if previous is not None else 1,
        title=(title or "").strip()[:200] or None,
        body=body[:20000],
        data=data,
        verdict=verdict,
        head_sha=head_sha,
        author_kind=caller.actor_kind if caller else ActorKind.system.value,
        author_user_id=caller.user_id if caller else None,
        work_claim_id=claim.id if claim else None,
    )
    session.add(artifact)
    await session.flush()
    record_event(session, kind=WorkEventKind.artifact_added, project_id=task.project_id,
                 task_id=task.id, caller=caller, claim_id=claim.id if claim else None,
                 artifact_id=artifact.id,
                 data={"kind": kind.value, "revision": artifact.revision})
    # A hand-off or a review is half of a story being built or reviewed (§4.4 of
    # docs/LEARNING_SUITE.md): its feature may follow.
    from app.services import lifecycle_service

    await lifecycle_service.on_story_event(session, task)
    return artifact


# The artifacts whose session is compared with the hand-off's (docs/LEARNING_SUITE.md §6.2).
_JUDGED = (ArtifactKind.review.value, ArtifactKind.qa_report.value)


# Where `add_artifact` leaves the provenance's keys canopy dropped, for the answer to name.
_DROPPED = "provenance_dropped"


async def _suite_fields(session: AsyncSession, raw: dict[str, Any]) -> dict[str, Any]:
    """What a session's artifact keeps of the suite's `provenance` and `citations`: nothing
    standalone; connected, their checked shape. They stay in their own fields — the citations
    never join `checked`, which is the session's own list — so a read while standalone hides
    them whole and the traceability ledger reads them only while connected (§6.3). The keys
    canopy dropped are left for `provenance_dropped`."""
    from app.services import learning_suite

    try:
        kept, dropped = await learning_suite.artifact_fields(session, raw)
    except learning_suite.SuiteError as exc:
        raise WorkError(exc.code, exc.message, exc.status_code, **exc.extra) from exc
    session.info[_DROPPED] = dropped
    return kept


def provenance_dropped(session: AsyncSession) -> list[str]:
    """The provenance's keys canopy dropped from the artifact this request made under a claim
    (`profile.skip`, `mood`), so the session learns what canopy didn't keep; [] standalone."""
    return list(session.info.pop(_DROPPED, None) or [])


def distinctness_of(
    artifacts: Sequence[TaskArtifact], claims: dict[int, WorkClaim]
) -> dict[int, dict[str, Any]]:
    """For each review and QA report made under a claim: how distinct its session was from
    those of every hand-off of its own task before it — the weakest of them, since a task handed
    off again by another session still holds the first one's work (a different person, a
    different token, the same person in a separate session, or the same), keyed by the
    artifact's id. `handoff_id` and `role` are the latest of those hand-offs'.
    `artifacts` may hold several tasks' work, and must hold their hand-offs; `claims` the
    claims they name. Pure."""
    handoffs = sorted(
        (a for a in artifacts
         if a.kind == ArtifactKind.handoff.value and a.work_claim_id is not None
         and a.id is not None),
        key=lambda a: int(a.id or 0),
    )
    out: dict[int, dict[str, Any]] = {}
    for artifact in artifacts:
        if (artifact.kind not in _JUDGED or artifact.work_claim_id is None
                or artifact.id is None):
            continue
        before = [h for h in handoffs
                  if h.task_id == artifact.task_id and int(h.id or 0) < artifact.id]
        if not before:
            continue
        handoff = before[-1]
        built = claims.get(int(handoff.work_claim_id or 0))
        judged = claims.get(artifact.work_claim_id)
        if built is None or judged is None:
            continue
        builders = [claims.get(int(h.work_claim_id or 0)) for h in before]
        found = stage_policy.weakest_distinctness(
            [policy_service.claim_actor(b) for b in builders if b is not None],
            policy_service.claim_actor(judged),
        )
        assert found is not None  # `built` is one of them
        level, label = found
        out[artifact.id] = {"level": level, "label": label, "compared_with": "handoff",
                            "handoff_id": handoff.id, "role": built.role}
    return out


async def artifact_distinctness(
    session: AsyncSession, artifacts: Sequence[TaskArtifact]
) -> dict[int, dict[str, Any]]:
    """`distinctness_of` for any artifacts: loads their tasks' hand-offs and the claims."""
    task_ids = sorted({a.task_id for a in artifacts if a.kind in _JUDGED})
    if not task_ids:
        return {}
    handoffs = (
        await session.execute(
            select(TaskArtifact).where(
                col(TaskArtifact.task_id).in_(task_ids),
                TaskArtifact.kind == ArtifactKind.handoff.value,
                col(TaskArtifact.work_claim_id).is_not(None),
            )
        )
    ).scalars().all()
    rows = {a.id: a for a in [*handoffs, *artifacts] if a.id is not None}
    claim_ids = sorted({int(a.work_claim_id) for a in rows.values() if a.work_claim_id})
    claims = {
        int(c.id or 0): c for c in (
            await session.execute(select(WorkClaim).where(col(WorkClaim.id).in_(claim_ids)))
        ).scalars().all()
    } if claim_ids else {}
    return distinctness_of(list(rows.values()), claims)


async def gate_distinctness(session: AsyncSession, task_id: int) -> list[dict[str, Any]]:
    """What a gate shows of its task's work (§6.2): the latest review and QA report, each with
    how distinct its session was from the hand-offs' (`distinctness_of`)."""
    latest = [
        a for a in (await latest_artifact(session, task_id, ArtifactKind.review),
                    await latest_artifact(session, task_id, ArtifactKind.qa_report))
        if a is not None
    ]
    found = await artifact_distinctness(session, latest)
    return [{"kind": a.kind, "artifact_id": a.id, **found[a.id]}
            for a in latest if a.id is not None and a.id in found]


@dataclass
class GoverningDecision:
    adr_id: int
    number: int
    title: str
    status: str
    reversibility: str | None
    decision: str | None
    why: str
    fitness: list[dict[str, Any]]
    # Known through the task's feature alone: nothing says the task touches what it governs.
    # The checkpoints read this (`gates.checkpoint_decision`).
    feature_only: bool = False


FEATURE_DECISION = "a decision of its feature"


async def components_for_paths(
    session: AsyncSession, project_id: int, paths: Sequence[str]
) -> list[int]:
    """Components whose code bindings match any of `paths` (glob match on `path_glob`), a path
    and a glob read as a rule's are (`rules.relative`: a dot-folder keeps its dot)."""
    from app.services import rules

    if not paths:
        return []
    comp_ids = (
        await session.execute(
            select(ArchitectureComponent.id).where(
                ArchitectureComponent.project_id == project_id
            )
        )
    ).scalars().all()
    if not comp_ids:
        return []
    bindings = (
        await session.execute(
            select(ComponentCodeBinding).where(
                col(ComponentCodeBinding.component_id).in_(list(comp_ids))
            )
        )
    ).scalars().all()
    out: list[int] = []
    for binding in bindings:
        pattern = rules.relative(binding.path_glob)
        prefix = pattern.split("*", 1)[0]
        for path in paths:
            clean = rules.relative(path)
            if fnmatch.fnmatch(clean, pattern) or (prefix and clean.startswith(prefix)):
                if binding.component_id not in out:
                    out.append(binding.component_id)
                break
    return out


async def task_component_ids(session: AsyncSession, task_id: int) -> list[int]:
    return list(
        (
            await session.execute(
                select(TaskComponentLink.component_id).where(
                    TaskComponentLink.task_id == task_id
                )
            )
        ).scalars().all()
    )


async def decisions_for(
    session: AsyncSession, task: Task, component_ids: Sequence[int]
) -> tuple[list[GoverningDecision], list[GoverningDecision]]:
    """(binding, unsettled): accepted decisions that govern this work, and proposed /
    under-discussion ones: those the task implements, its spec's, those on the components, and
    last those of its feature (computed here, no link is written). Superseded decisions give way
    to their successor."""
    from app.models.spec import Spec
    from app.services import lifecycle_service

    reasons: dict[int, str] = {}
    if task.implements_adr_id is not None:
        reasons[task.implements_adr_id] = "the task implements it"
    if task.spec_id is not None:
        spec = await session.get(Spec, task.spec_id)
        if spec is not None and spec.adr_id is not None:
            reasons.setdefault(spec.adr_id, "the task's spec names it")
    if component_ids:
        links = (
            await session.execute(
                select(ADRComponentLink).where(
                    col(ADRComponentLink.component_id).in_(list(component_ids))
                )
            )
        ).scalars().all()
        names = {
            c.id: c.name
            for c in (
                await session.execute(
                    select(ArchitectureComponent).where(
                        col(ArchitectureComponent.id).in_(list(component_ids))
                    )
                )
            ).scalars().all()
        }
        for link in links:
            reasons.setdefault(link.adr_id, f"governs component {names.get(link.component_id)}")
    for adr_id in await lifecycle_service.decision_ids_for(session, task):
        reasons.setdefault(adr_id, FEATURE_DECISION)
    named = {
        a.id: a for a in (
            await session.execute(
                select(ArchitectureDecision).where(col(ArchitectureDecision.id).in_(list(reasons)))
            )
        ).scalars().all()
    } if reasons else {}
    binding: list[GoverningDecision] = []
    unsettled: list[GoverningDecision] = []
    seen: set[int] = set()
    for adr_id, why in reasons.items():
        adr = named.get(adr_id)
        hops = 0
        while adr is not None and _status(adr) == "superseded" and hops < 10:
            successor = (
                await session.execute(
                    select(ArchitectureDecision).where(
                        ArchitectureDecision.supersedes_id == adr.id
                    )
                )
            ).scalars().first()
            if successor is None:
                break
            adr, hops = successor, hops + 1
        if adr is None or adr.id is None or adr.id in seen:
            continue
        seen.add(adr.id)
        status = _status(adr)
        item = GoverningDecision(
            adr_id=adr.id, number=adr.number, title=adr.title, status=status,
            reversibility=(adr.reversibility.value if adr.reversibility is not None else None),
            decision=(adr.decision or "")[:600] or None, why=why, fitness=[],
            feature_only=why == FEATURE_DECISION,
        )
        if status == "accepted":
            binding.append(item)
        elif status in ("proposed", "under_discussion"):
            unsettled.append(item)
    items = {d.adr_id: d for d in (*binding, *unsettled)}
    if items:
        for f in (
            await session.execute(
                select(ADRFitnessFunction).where(col(ADRFitnessFunction.adr_id).in_(list(items)))
                .order_by(col(ADRFitnessFunction.id))
            )
        ).scalars().all():
            items[f.adr_id].fitness.append({
                "kind": f.kind, "source_component_id": f.source_component_id,
                "target_component_id": f.target_component_id, "description": f.description})
    return binding, unsettled


def _status(adr: ArchitectureDecision) -> str:
    return str(adr.status.value if hasattr(adr.status, "value") else adr.status)


# --------------------------------------------------------------------------- #
# Plans, hand-offs, asking, releasing
# --------------------------------------------------------------------------- #


@dataclass
class PlanResult:
    artifact: TaskArtifact
    binding: list[GoverningDecision]
    unsettled: list[GoverningDecision]
    approval_required: bool = False
    reasons: list[str] = field(default_factory=list)
    gate: Gate | None = None


async def submit_plan(
    session: AsyncSession,
    claim: WorkClaim,
    caller: Caller,
    *,
    body: str,
    data: dict[str, Any],
    title: str | None = None,
) -> PlanResult:
    """Record a plan revision; answer with the decisions that govern the paths it touches and
    whether a person must approve it (the plan checkpoint, §9.3). A required approval opens a
    gate and ends the claim (`gated`). 403 `not_permitted` for a holder who may not write the
    task's plan (`may_write_plan`)."""
    ensure_holder(claim, caller)
    await renew(session, claim)
    task = await session.get(Task, claim.task_id)
    assert task is not None and task.id is not None
    if not await may_write_plan(session, claim, caller, task):
        raise WorkError(
            "not_permitted",
            "You can claim this column's work, so you can't replace the task's plan; a planner "
            "or the assignee can.", 403)
    paths = [str(p) for p in data.get("affected_paths") or []][:200]
    from_paths = await components_for_paths(session, task.project_id, paths)
    declared = [int(c) for c in data.get("affected_component_ids") or []]
    component_ids = sorted({*await task_component_ids(session, task.id), *from_paths, *declared})
    binding, unsettled = await decisions_for(session, task, component_ids)
    data = {**data, "affected_paths": paths, "resolved_component_ids": component_ids}
    artifact = await add_artifact(session, task, ArtifactKind.plan, body=body, data=data,
                                  title=title, caller=caller, claim=claim)
    result = PlanResult(artifact=artifact, binding=binding, unsettled=unsettled)
    project = await session.get(Project, task.project_id)
    assert project is not None
    pipeline = await policy_service.resolve_pipeline(session, project)
    stage = pipeline.stage(claim.stage)
    checkpoint = stage.checkpoints.get("plan") if stage is not None else None
    if checkpoint is not None and stage is not None:
        from app.services import gates

        reasons, waived, cls = await gates.checkpoint_decision(
            session, task, checkpoint.approval_when, pre_approved=checkpoint.pre_approved,
            artifact=artifact, component_ids=component_ids, binding=binding,
            unsettled=unsettled,
        )
        if waived:
            record_pre_approval(session, task, caller=caller, claim=claim, checkpoint="plan",
                                change_class=cls, waived=waived, asked=bool(reasons))
        if reasons:
            artifact.data = {**artifact.data, "approval_required": True}
            result.approval_required = True
            result.reasons = reasons
            result.gate = await gates.open_gate(
                session, task, kind=GateKind.plan_approval, origin="checkpoint",
                stage=stage.status_name, title=f"Approve the plan for {task.key or task.name}",
                prompt=body[:4000], reasons=reasons, claim=claim, caller=caller,
                subject=artifact, decision=checkpoint.decision,
            )
            await end_claim(session, claim, state=ClaimState.completed,
                            outcome=ClaimOutcome.gated, reason="plan_approval", caller=caller)
    return result


def record_pre_approval(
    session: AsyncSession, task: Task, *, caller: Caller, claim: WorkClaim, checkpoint: str,
    change_class: str | None, waived: list[str], asked: bool,
) -> None:
    """A pre-approved change class skipped (part of) a checkpoint — on the trail, so a person can
    see what wasn't asked and why."""
    record_event(session, kind=WorkEventKind.pre_approved, project_id=task.project_id,
                 task_id=task.id, caller=caller, claim_id=claim.id,
                 data={"checkpoint": checkpoint, "class": change_class, "waived": waived,
                       "still_asked": asked})


async def must_criteria_open(session: AsyncSession, task: Task) -> list[str]:
    """The task's must criteria that canopy's own records show neither met nor waived (its
    story's criteria where the spec has stories, `specs.criteria_for_task`), never what an
    artifact claims — the warning of a hand-off and the brief after the build (the M3 trials'
    finding 2)."""
    if task.spec_id is None:
        return []
    criteria = await specs.criteria_for_task(session, task)
    if not criteria:
        return []
    stories = {s.id: s for s in await specs.stories_of(session, [task.spec_id])}
    facts = [
        stage_policy.CriterionFact(
            ref=c.ref or f"#{c.id}",
            status=str(c.status.value if hasattr(c.status, "value") else c.status),
            priority=specs.effective_priority(c, stories.get(c.story_id)),
        )
        for c in criteria
    ]
    return stage_policy.must_criteria_open(facts)


@dataclass
class SubmitResult:
    claim: WorkClaim
    task: Task
    evaluation: dict[str, Any]
    moved_to: str | None = None
    gate: Gate | None = None
    warnings: list[str] = field(default_factory=list)
    # A mirrored task: canopy cleared the move instead of making it (§17).
    cleared_to: str | None = None
    # What the hand-off's `pr_url` linked (docs/LEARNING_SUITE.md §6.4).
    pr_link: dict[str, Any] | None = None
    # What a QA report's cases did to the criteria they name (§6.5).
    criteria: dict[str, Any] | None = None
    # A review's criterion references the task does not have, as sent.
    criteria_dropped: list[str] = field(default_factory=list)


async def handoff_pull_request(
    session: AsyncSession, task: Task, url: str
) -> tuple[dict[str, Any], PullRequestFact | None]:
    """What a hand-off naming `url` would link, and what the stage checks would then read of the
    pull request — without writing (the dry run, `GET /tasks/{id}/advance-check?pr_url=`): the
    named one when it would be linked to this task, otherwise the task's latest keys-linked one,
    as `policy_service.checked_pull_request` reads once the hand-off is recorded."""
    from app.services import ingest

    assert task.id is not None
    link = await ingest.plan_pull_request_link(session, task, url)
    if link.row is not None:
        return link.answer, policy_service.pr_fact(link.row, basis=link.basis)
    rows = await policy_service.linked_pull_requests(session, task.id)
    keyed = [r for r in rows if r.link_basis != stage_policy.LINK_NAMED]
    return link.answer, policy_service.pr_fact(policy_service.pick_pull_request(keyed))


# --------------------------------------------------------------------------- #
# A QA report's cases set their criteria (docs/LEARNING_SUITE.md §6.5)
# --------------------------------------------------------------------------- #


async def qa_criteria(session: AsyncSession, task: Task) -> dict[int, SpecCriterion]:
    """The criteria a QA report on `task` may set. Where its spec has stories: the story's own
    and the spec's feature-wide ones (on no story). Where it has none: every criterion of the
    spec, each of them the task's own (the review of C4, Q5)."""
    if task.spec_id is None:
        return {}
    own = await specs.criteria_for_task(session, task)
    if not await specs.stories_of(session, [task.spec_id]):
        return {int(c.id): c for c in own if c.id is not None}
    feature_wide = [c for c in await specs.criteria_of(session, task.spec_id)
                    if c.story_id is None]
    return {int(c.id): c for c in (*own, *feature_wide) if c.id is not None}


def _criterion_cases(data: dict[str, Any]) -> list[dict[str, Any]]:
    return [c for c in data.get("cases") or []
            if isinstance(c, dict) and c.get("criterion_id") is not None]


async def check_qa_cases(session: AsyncSession, task: Task, data: dict[str, Any]) -> None:
    """A QA report's cases name criteria of its task — by `criterion_id`, or by
    `criterion_ref` (`AC-1.2`) within the task's spec, which canopy resolves into the case's
    `criterion_id` — or it is refused (422 `invalid_criterion`) before anything is saved: a
    criterion the task doesn't have, a reference its spec doesn't hold, or both named and
    not the same criterion. A case's `evidence_url` (the M4 trials' finding 1) is checked as the
    evidence route checks it (`specs.check_evidence_url`: 422 `invalid_field`, `field`
    `evidence_url`) and kept stripped, or dropped when empty."""
    cases = [c for c in data.get("cases") or [] if isinstance(c, dict)]
    for case in cases:
        if "evidence_url" not in case:
            continue
        try:
            url = specs.check_evidence_url(None if case["evidence_url"] is None
                                           else str(case["evidence_url"]))
        except specs.SpecError as exc:
            raise WorkError(exc.code, exc.message, exc.status_code, **exc.extra) from exc
        if url is None:
            del case["evidence_url"]
        else:
            case["evidence_url"] = url
    if not any(c.get("criterion_id") is not None or str(c.get("criterion_ref") or "").strip()
               for c in cases):
        return
    allowed = await qa_criteria(session, task)
    by_ref = {str(c.ref).upper(): c for c in allowed.values() if c.ref}
    unknown_refs: list[str] = []
    disagree: list[str] = []
    for case in cases:
        ref = str(case.get("criterion_ref") or "").strip()
        if not ref:
            continue
        found = by_ref.get(ref.upper())
        if found is None:
            unknown_refs.append(ref)
        elif case.get("criterion_id") is not None and int(case["criterion_id"]) != found.id:
            disagree.append(ref)
        else:
            case["criterion_id"] = found.id
            case["criterion_ref"] = found.ref
    if disagree:
        raise WorkError(
            "invalid_criterion",
            "A QA case named a criterion_id and a criterion_ref that are not the same criterion: "
            "name one of them.",
            422, criterion_refs=disagree,
        )
    if unknown_refs:
        raise WorkError(
            "invalid_criterion",
            "A QA case's criterion_ref names one of this task's criteria (the brief lists them, "
            "with their references).",
            422, criterion_refs=unknown_refs,
        )
    named = {int(c["criterion_id"]) for c in _criterion_cases(data)}
    unknown = sorted(named - set(allowed))
    if unknown:
        raise WorkError(
            "invalid_criterion",
            "A QA case names one of this task's criteria: its story's and the spec's "
            "feature-wide ones, or every criterion of a spec without stories (the brief lists "
            "them).",
            422, criterion_ids=unknown,
        )
    # A case that named only the id gets the reference too: whoever reads the report back (the
    # learning suite, by reference) finds the same criterion either way.
    for case in _criterion_cases(data):
        criterion = allowed[int(case["criterion_id"])]
        if criterion.ref:
            case["criterion_ref"] = criterion.ref


def _qa_note(revision: int, verdict: str, cases: list[dict[str, Any]],
             key: str | None = None) -> str:
    """The evidence a criterion keeps from the QA cases that decided it: the QA report (its
    task and revision) and the cases. Pure."""
    lines = [f"QA report r{revision}{f' on {key}' if key else ''}: {verdict}"]
    for case in cases:
        parts = [f"{label}: {str(case.get(key) or '').strip()}"
                 for key, label in (("ref", "Case"), ("steps", "Steps"),
                                    ("expected", "Expected"), ("actual", "Actual"))
                 if str(case.get(key) or "").strip()]
        if parts:
            lines.append(" · ".join(parts))
    note = "\n".join(lines)
    return note if len(note) <= EVIDENCE_NOTE_LIMIT else note[: EVIDENCE_NOTE_LIMIT - 1] + "…"


def _case_refs(cases: list[dict[str, Any]]) -> list[str]:
    refs: list[str] = []
    for case in cases:
        ref = str(case.get("ref") or "").strip()
        if ref and ref not in refs:
            refs.append(ref)
    return refs[:CASE_REFS_LIMIT]


async def _unmet_by_another_task(
    session: AsyncSession, criterion: SpecCriterion, task: Task
) -> Task | None:
    """The task whose QA report left `criterion` unmet, when that is another task than `task`
    (its last event: source `qa_report`, under a claim on another task)."""
    last = (
        await session.execute(
            select(CriterionEvent)
            .where(CriterionEvent.criterion_id == criterion.id)
            .order_by(col(CriterionEvent.id).desc())
            .limit(1)
        )
    ).scalars().first()
    if (last is None or last.source != CriterionSource.qa_report.value
            or last.to_status != CriterionStatus.unmet.value or last.claim_id is None):
        return None
    claim = await session.get(WorkClaim, last.claim_id)
    if claim is None or claim.task_id == task.id:
        return None
    return await session.get(Task, claim.task_id)


async def criteria_from_qa(
    session: AsyncSession, task: Task, artifact: TaskArtifact, *, claim: WorkClaim,
    caller: Caller,
) -> dict[str, Any]:
    """Set each criterion a QA report's cases name, through `specs.set_criterion_status` (the
    one writer): a failed case makes it unmet, else a passed one met; skipped cases leave it as
    it was. The QA report is the evidence: its note names the report (task and revision) and
    the cases, and the link is the first deciding case's `evidence_url` (`qa_evidence_url`),
    else an earlier link goes (the history keeps it). The claim goes into the
    history (source `qa_report`). A criterion a person waived stays as they waived it, and a
    pass never overturns an unmet another task's QA report found (`unmet_by_another_task`).
    Answers what was updated and skipped, `kept` true; a refused hand-off answers it with
    `kept` false (`criteria_not_kept`)."""
    cases = _criterion_cases(artifact.data or {})
    if not cases:
        return {"updated": [], "skipped": [], "kept": True}
    allowed = await qa_criteria(session, task)
    by = specs.Verdictor(kind=caller.actor_kind, user_id=caller.user_id,
                         agent_token_id=caller.token_id, claim_id=claim.id)
    grouped: dict[int, list[dict[str, Any]]] = {}
    for case in cases:
        grouped.setdefault(int(case["criterion_id"]), []).append(case)
    updated: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for criterion_id, its in grouped.items():
        criterion = allowed[criterion_id]
        before = str(criterion.status.value if hasattr(criterion.status, "value")
                     else criterion.status)
        results = [str(c.get("result") or "pass") for c in its]
        if "fail" in results:
            verdict = CriterionStatus.unmet
            deciding = [c for c, r in zip(its, results, strict=True) if r == "fail"]
        elif "pass" in results:
            verdict = CriterionStatus.met
            deciding = [c for c, r in zip(its, results, strict=True) if r == "pass"]
        else:
            skipped.append({"criterion_id": criterion_id, "ref": criterion.ref,
                            "reason": "skipped",
                            "message": "Its cases were skipped: it stays as it was."})
            continue
        if before == CriterionStatus.waived.value:
            skipped.append({"criterion_id": criterion_id, "ref": criterion.ref,
                            "reason": "waived",
                            "message": "A person waived it: it stays as they waived it."})
            continue
        if verdict == CriterionStatus.met and before == CriterionStatus.unmet.value:
            other = await _unmet_by_another_task(session, criterion, task)
            if other is not None:
                skipped.append({
                    "criterion_id": criterion_id, "ref": criterion.ref,
                    "reason": "unmet_by_another_task", "task_key": other.key,
                    "message": f"{other.key or 'Another task'}'s QA report found it unmet: a "
                               "pass here doesn't overturn it. That task's next QA report, "
                               "or a person, does."})
                continue
        # The QA report's evidence replaces the note, the cases and the link (the first deciding
        # case's, in the report's order, else none); the history keeps what they were.
        refs = _case_refs(deciding)
        try:
            event = await specs.set_criterion_status(
                session, criterion, verdict, by=by, source=CriterionSource.qa_report,
                evidence_url=qa_evidence_url(deciding),
                evidence_note=_qa_note(artifact.revision, verdict.value, deciding, task.key),
                case_refs=refs,
            )
        except specs.SpecError as exc:
            raise WorkError(exc.code, exc.message, exc.status_code, **exc.extra) from exc
        updated.append({"criterion_id": criterion_id, "ref": criterion.ref,
                        "from_status": before, "to_status": verdict.value,
                        "changed": event is not None, "kept": True})
    return {"updated": updated, "skipped": skipped, "kept": True}


def qa_evidence_url(cases: list[dict[str, Any]]) -> str | None:
    """The evidence link a criterion keeps from the QA cases that decided it: the first one's
    `evidence_url`, in the report's order (`check_qa_cases` has checked each), else none.
    Pure."""
    for case in cases:
        url = str(case.get("evidence_url") or "").strip()
        if url:
            return url
    return None


def criteria_not_kept(criteria: dict[str, Any]) -> dict[str, Any]:
    """What a refused QA report's cases would have set: nothing was kept, so each criterion
    stays as it was — the answer says so (`kept` false), as a hand-off's `pr_link` does.
    Pure."""
    return {
        **criteria, "kept": False,
        "updated": [{**u, "kept": False} for u in criteria.get("updated") or []],
        "message": "Nothing was kept: the hand-off was refused, so every criterion stays as it "
                   "was. `updated` is what a QA report that passes would set.",
    }


async def planner_or_assignee(session: AsyncSession, caller: Caller, task: Task) -> bool:
    """The caller may plan the task's project, or the task is theirs."""
    if caller.engineer_id is not None and task.assignee_engineer_id == caller.engineer_id:
        return True
    project = await session.get(Project, task.project_id)
    return project is not None and await project_can_edit(session, caller.user, project)


async def still_worked(session: AsyncSession, claim: WorkClaim, stage: StageDef) -> bool:
    """Whether `stage` is still worked as when the claim was made: by its role, and, for a claim
    made to review or QA, still handing off a review or a QA report. A planner may change either
    while the claim is held, and a role's name says nothing about what it hands off, so the
    claim's `claimed` event keeps that."""
    if stage.worked_by != claim.role:
        return False
    if stage.hands_off in stage_policy.CLAIMANT_ARTIFACTS:
        return True
    claimed = (await session.execute(
        select(WorkEvent).where(col(WorkEvent.work_claim_id) == claim.id,
                                col(WorkEvent.kind) == WorkEventKind.claimed.value)
    )).scalars().first()
    return claimed is None or claimed.data.get("hands_off") not in stage_policy.CLAIMANT_ARTIFACTS


async def may_write_plan(
    session: AsyncSession, claim: WorkClaim, caller: Caller, task: Task
) -> bool:
    """Whether the holder of `claim` may write the task's plan. The latest plan supplies the
    components that choose the governing decisions, the paths rules select on and what
    `plan_approved` judges, so on a review or QA column, where the column's claimants let more
    people in, and once the column is no longer worked as when the claim was made
    (`still_worked`), only a planner or the assignee writes it (spec 2.1, D6)."""
    if await planner_or_assignee(session, caller, task):
        return True
    project = await session.get(Project, task.project_id)
    if project is None:
        return False
    pipeline = await policy_service.resolve_pipeline(session, project)
    stage = pipeline.stage(claim.stage) or pipeline.stage(task.status)
    return (stage is not None and stage.hands_off not in stage_policy.CLAIMANT_ARTIFACTS
            and await still_worked(session, claim, stage))


async def check_still_worked(
    session: AsyncSession, claim: WorkClaim, caller: Caller, task: Task, stage: StageDef
) -> None:
    """A claim keeps the role it was made under, and a planner may change who works its column,
    or what it hands off, while it is held. Anyone but a planner or the assignee hands off only
    while the column is still worked as then (`still_worked`): an admitted reviewer must not
    turn into the builder. The dry run asks the same."""
    if (not await still_worked(session, claim, stage)
            and not await planner_or_assignee(session, caller, task)):
        raise WorkError("wrong_artifact",
                        f"{stage.status_name} is no longer worked as {claim.role}: release it",
                        409)


async def check_to_status(
    session: AsyncSession,
    caller: Caller,
    task: Task,
    pipeline: Pipeline,
    stage: StageDef,
    target: StageDef,
) -> None:
    """Who is neither a planner nor the assignee moves a card from `stage` only to the next
    column: whoever a column's claimants let in may not cancel it or skip a column (spec 2.3; a
    failed verdict sends it back whatever `to_status` says). The dry run asks the same."""
    if await planner_or_assignee(session, caller, task):
        return
    onward = pipeline.next_after(stage)
    if onward is None:
        raise WorkError("no_next_stage", "There is no column after this one", 409)
    if target.key != onward.key:
        raise WorkError(
            "to_status_not_allowed",
            f"You can claim this column's work, so the card moves only to {onward.status_name} or "
            "back for rework; a planner or the assignee can move it elsewhere.", 422)


async def submit_work(
    session: AsyncSession,
    claim: WorkClaim,
    caller: Caller,
    *,
    kind: ArtifactKind,
    body: str,
    data: dict[str, Any],
    verdict: str | None = None,
    to_status: str | None = None,
    usage: dict[str, Any] | None = None,
) -> SubmitResult:
    """Hand off: save the artifact, evaluate the target column's entry checks, then advance,
    return for rework or open a gate — or refuse (`checks_failed`, the claim stays active and
    nothing is saved). The one function the dry run (`advance_check`) mirrors."""
    task = await session.get(Task, claim.task_id)
    assert task is not None and task.id is not None
    if claim.state != ClaimState.active.value and claim.outcome in (
        ClaimOutcome.advanced.value, ClaimOutcome.returned.value,
    ):
        return SubmitResult(claim=claim, task=task, evaluation={"replayed": True})
    ensure_holder(claim, caller)
    if kind == ArtifactKind.handoff:
        check_branch(data.get("branch"))
    await renew(session, claim)
    project = await session.get(Project, task.project_id)
    assert project is not None
    pipeline = await policy_service.resolve_pipeline(session, project)
    stage = pipeline.stage(claim.stage) or pipeline.stage(task.status)
    if stage is None:
        raise WorkError("stage_missing", "The task's column no longer exists", 409)
    await check_still_worked(session, claim, caller, task, stage)
    # The claim's role decides what it may hand off (§18.2): a reviewer session submits a
    # review, never code; an implementer a hand-off, never its own verdict.
    if kind.value != stage.hands_off:
        verb = "submit_work" if stage.hands_off == "handoff" else "submit_review"
        raise WorkError(
            "wrong_artifact",
            f"{stage.status_name} is worked as {claim.role}: it hands off a "
            f"{stage.hands_off.replace('_', ' ')} ({verb})",
            409, expected=stage.hands_off,
        )
    plan_checkpoint = stage.checkpoints.get("plan")
    # Any plan on the task counts: a rework round revises it if it needs to, rather than
    # re-planning (and re-asking for approval) every round.
    if (
        kind == ArtifactKind.handoff and plan_checkpoint is not None and plan_checkpoint.required
        and await latest_artifact(session, task.id, ArtifactKind.plan) is None
    ):
        raise WorkError("plan_missing",
                        f"{stage.status_name} requires a plan before the hand-off — "
                        "submit_plan first", 409)
    criteria_dropped = await review_criteria.prepare(session, task, kind, data)
    if kind == ArtifactKind.qa_report:
        await check_qa_cases(session, task, data)
    from app.services import gates, ingest

    # The hand-off names its pull request (§6.4): linked before the checks read it, and undone
    # with everything else when they refuse.
    pr_link: dict[str, Any] | None = None
    named_url: str | None = None
    if kind == ArtifactKind.handoff:
        if str(data.get("pr_url") or "").strip():
            named_url = str(data["pr_url"])
            pr_link = await ingest.link_pull_request(session, task, named_url)
            claim.pr_url = str(pr_link["url"])
        if data.get("branch"):
            claim.branch = str(data["branch"])
    pr = await policy_service.checked_pull_request(session, task.id, pr_url=named_url)
    head = data.get("head_sha") or (pr.head_sha if pr is not None else None)
    artifact = await add_artifact(session, task, kind, body=body, data=data, caller=caller,
                                  claim=claim, verdict=verdict, head_sha=head)
    # QA's cases set their criteria before the checks read them (§6.5), whatever the verdict;
    # a refusal undoes them with everything else.
    criteria = (await criteria_from_qa(session, task, artifact, claim=claim, caller=caller)
                if kind == ArtifactKind.qa_report else None)
    returning = kind in (ArtifactKind.review, ArtifactKind.qa_report) and verdict == "fail"
    # canopy's advice on a review's criteria (never blocking), beside the column's checks.
    advice = (await review_criteria.advisories_for(
        session, task, verdict, data.get("criteria") or [], claim.profile)
        if kind == ArtifactKind.review else [])
    evaluation: dict[str, Any]
    if returning:
        target = pipeline.rework_target(stage)
        if target is None:
            raise WorkError("no_rework_target", "There is no earlier column to send this back to",
                            409, **({"criteria": criteria_not_kept(criteria)}
                                    if criteria is not None else {}))
        evaluation = {"target": target.status_name, "allowed": True, "failures": [],
                      "warnings": [], "results": [], "advisories": advice}
    else:
        if to_status is not None:
            target_or_none = pipeline.stage(to_status)
            if target_or_none is None:
                raise WorkError("unknown_status", f"{to_status!r} is not a column", 422)
            target = target_or_none
            await check_to_status(session, caller, task, pipeline, stage, target)
        else:
            next_stage = pipeline.next_after(stage)
            if next_stage is None:
                raise WorkError("no_next_stage", "There is no column after this one", 409)
            target = next_stage
        rules = await gates.attestation_facts(session, task, stage, data)
        ctx = await policy_service.evaluation_context(
            session, task, pipeline, actor="agent", current=caller.actor_fact(),
            extra_rules=rules,
        )
        result = stage_policy.evaluate(target, ctx)
        if kind == ArtifactKind.handoff:
            result = stage_policy.with_must_criteria_warning(
                result, await must_criteria_open(session, task))
        evaluation = result.to_dict()
        if not result.allowed:
            raise WorkError("checks_failed", "The hand-off doesn't meet the next column's checks",
                            409, evaluation=evaluation,
                            **({"pr_link": ingest.link_not_kept(pr_link)}
                               if pr_link is not None else {}),
                            **({"criteria": criteria_not_kept(criteria)}
                               if criteria is not None else {}))
        evaluation["advisories"] = [*evaluation["advisories"], *advice]
        checkpoint = stage.checkpoints.get("handoff")
        if checkpoint is not None:
            reasons, waived, cls = await gates.checkpoint_decision(
                session, task, checkpoint.approval_when, pre_approved=checkpoint.pre_approved,
                artifact=artifact,
            )
            if waived:
                record_pre_approval(session, task, caller=caller, claim=claim,
                                    checkpoint="handoff", change_class=cls, waived=waived,
                                    asked=bool(reasons))
            if reasons:
                gate = await gates.open_gate(
                    session, task, kind=GateKind.handoff_approval, origin="checkpoint",
                    stage=stage.status_name,
                    title=f"Approve the hand-off of {task.key or task.name}",
                    prompt=body[:4000], reasons=reasons, claim=claim, caller=caller,
                    subject=artifact, decision=checkpoint.decision, evidence=evaluation,
                    on_approve=target.status_name,
                )
                record_event(session, kind=WorkEventKind.checks_evaluated,
                             project_id=task.project_id, task_id=task.id, caller=caller,
                             claim_id=claim.id, data=evaluation)
                await end_claim(session, claim, state=ClaimState.completed,
                                outcome=ClaimOutcome.gated, reason="handoff_approval",
                                caller=caller, usage=usage)
                return SubmitResult(claim=claim, task=task, evaluation=evaluation, gate=gate,
                                    pr_link=pr_link, criteria=criteria,
                                    criteria_dropped=criteria_dropped)
    record_event(session, kind=WorkEventKind.checks_evaluated, project_id=task.project_id,
                 task_id=task.id, caller=caller, claim_id=claim.id, data=evaluation)
    rework_exhausted = False
    if returning:
        rework = await gates.rework_rounds(session, task, target.status_name)
        rework_exhausted = rework + 1 > target.max_rework
    mirrored = is_mirrored(task)
    if mirrored:
        # The tracker owns the status: canopy clears the move and the session (or the tracker's
        # automation) makes it; nothing is offered until the tracker shows it (§17).
        clear_for_tracker(session, task, target.status_name, caller=caller, claim=claim,
                          reason="returned" if returning else "handed_off")
    else:
        try:
            await move_task(session, task, to_status=target.status_name, author=caller.name,
                            actor_kind=caller.actor_kind, work_claim_id=claim.id)
        except TrackingError as exc:
            raise WorkError(exc.code, exc.message, exc.status_code, **exc.extra) from exc
    record_event(
        session,
        kind=WorkEventKind.returned if returning else WorkEventKind.advanced,
        project_id=task.project_id, task_id=task.id, caller=caller, claim_id=claim.id,
        artifact_id=artifact.id,
        data={"from": stage.status_name, "to": target.status_name, "stage": target.status_name,
              "verdict": verdict, **({"cleared": True} if mirrored else {})},
    )
    await end_claim(session, claim, state=ClaimState.completed,
                    outcome=ClaimOutcome.returned if returning else ClaimOutcome.advanced,
                    reason="handed_off", caller=caller, usage=usage)
    out = SubmitResult(claim=claim, task=task, evaluation=evaluation,
                       moved_to=None if mirrored else target.status_name,
                       cleared_to=target.status_name if mirrored else None,
                       warnings=[w["check"] for w in evaluation.get("warnings", [])],
                       pr_link=pr_link, criteria=criteria, criteria_dropped=criteria_dropped)
    if rework_exhausted:
        out.gate = await gates.open_gate(
            session, task, kind=GateKind.escalation, origin="system", stage=target.status_name,
            title=f"The review loop on {task.key or task.name} is not converging",
            prompt=(
                f"{task.key or task.name} has been sent back to {target.status_name} more than "
                f"{target.max_rework} times. Give guidance and retry, take it over, or cancel it."
            ),
            reasons=[f"Returned for rework more than {target.max_rework} times"],
        )
    elif target.is_decision_column:
        out.gate = await gates.open_column_gate(session, task, target, caller=caller,
                                                claim=claim, evidence=evaluation)
    from app.services import notify as outbound

    await outbound.queue_ready_for_task(session, task)
    return out


async def ask_human(
    session: AsyncSession,
    claim: WorkClaim,
    caller: Caller,
    *,
    kind: GateKind,
    title: str,
    prompt: str,
    options: list[dict[str, str]] | None = None,
    allow_text: bool = True,
) -> Gate:
    """The agent needs an answer (`question`) or says it should not proceed (`escalation`).
    The claim ends (`gated`); the task is held until a person responds."""
    ensure_holder(claim, caller)
    await renew(session, claim)
    task = await session.get(Task, claim.task_id)
    assert task is not None
    from app.services import gates

    gate = await gates.open_gate(
        session, task, kind=kind, origin="agent", stage=claim.stage, title=title, prompt=prompt,
        options=options or [], allow_text=allow_text, claim=claim, caller=caller,
    )
    await end_claim(session, claim, state=ClaimState.completed, outcome=ClaimOutcome.gated,
                    reason=kind.value, caller=caller)
    return gate


async def release_work(
    session: AsyncSession,
    claim: WorkClaim,
    caller: Caller,
    *,
    reason: str,
    note: str | None = None,
    needs_human: bool = False,
    as_planner: bool = False,
    usage: dict[str, Any] | None = None,
) -> Gate | None:
    """Give the task back (a note for the next session), or — with `needs_human` — say a person
    is needed: the attempt is `failed` and an escalation gate opens. A planner may release
    another session's claim (`as_planner`)."""
    if not as_planner:
        ensure_holder(claim, caller)
    if claim.state != ClaimState.active.value:
        raise WorkError("claim_lost", "This claim is no longer active", 409, state=claim.state)
    task = await session.get(Task, claim.task_id)
    assert task is not None
    if note:
        claim.progress_note = note[:2000]
    state, outcome = (
        (ClaimState.failed, ClaimOutcome.failed) if needs_human
        else (ClaimState.released, ClaimOutcome.released)
    )
    await end_claim(session, claim, state=state, outcome=outcome,
                    reason="released_by_planner" if as_planner else reason[:120], caller=caller,
                    usage=usage)
    from app.services import gates

    if needs_human:
        return await gates.open_gate(
            session, task, kind=GateKind.escalation, origin="agent", stage=claim.stage,
            title=f"A person is needed on {task.key or task.name}",
            prompt=(note or reason)[:4000], claim=claim, caller=caller,
        )
    project = await session.get(Project, task.project_id)
    if project is not None:
        pipeline = await policy_service.resolve_pipeline(session, project)
        stage = pipeline.stage(claim.stage)
        if stage is not None:
            await park_if_exhausted(session, task, stage)
    from app.services import notify as outbound

    await outbound.queue_ready_for_task(session, task)
    return None


async def park_if_exhausted(session: AsyncSession, task: Task, stage: StageDef) -> Gate | None:
    """After an unfinished attempt: when the stage's attempts are used up, open an escalation
    gate ("N sessions did not finish this") with each attempt's last progress note."""
    assert task.id is not None
    open_gate_exists = (
        await session.execute(
            select(Gate.id).where(Gate.task_id == task.id, Gate.status == GateStatus.open.value)
        )
    ).scalars().first()
    if open_gate_exists is not None:
        return None
    project = await session.get(Project, task.project_id)
    assert project is not None
    work = await load_project_work(session, project, task_ids=[task.id])
    facts = work.facts.get(task.id)
    if facts is None or facts.stage_attempts.get(stage.key, 0) < stage.max_attempts:
        return None
    attempts = [c for c in work.claims.get(task.id, []) if c.stage.casefold() == stage.key
                and c.outcome in work_queue.UNFINISHED_OUTCOMES]
    lines = [
        f"- Attempt {c.id} ({c.outcome}): {c.progress_note or 'no progress note'}"
        for c in sorted(attempts, key=lambda c: c.claimed_at)[-stage.max_attempts:]
    ]
    from app.services import gates

    return await gates.open_gate(
        session, task, kind=GateKind.escalation, origin="system", stage=stage.status_name,
        title=f"{stage.max_attempts} sessions did not finish {task.key or task.name}",
        prompt="The last attempts:\n" + "\n".join(lines)
        + "\n\nGive guidance and retry, take it over, or cancel it.",
        reasons=[f"{stage.max_attempts} attempts in {stage.status_name} ended unfinished"],
    )


async def reap_expired(session: AsyncSession, now: datetime | None = None) -> int:
    """Expire every lapsed claim (the cron job, every few minutes). Commits."""
    now = now or utcnow()
    lapsed = (
        await session.execute(
            select(WorkClaim).where(
                WorkClaim.state == ClaimState.active.value,
                col(WorkClaim.lease_expires_at) < now,
            )
        )
    ).scalars().all()
    count = 0
    projects: set[int] = set()
    for claim in lapsed:
        task = await session.get(Task, claim.task_id)
        if task is None:
            continue
        if task.active_claim_id != claim.id:
            # An orphan (its task already moved on): just close it.
            await end_claim(session, claim, state=ClaimState.expired,
                            outcome=ClaimOutcome.expired, reason="expired", now=now)
            count += 1
            continue
        if await _expire_if_lapsed(session, task, now) or task.active_claim_id is None:
            count += 1
            projects.add(task.project_id)
    await session.commit()
    for project_id in projects:
        await notify(project_id)
    return count


# --------------------------------------------------------------------------- #
# Delegation, intake, take-over, components
# --------------------------------------------------------------------------- #


def keep_for_people_tags() -> set[str]:
    return {t.strip().lower() for t in settings.WORK_KEEP_FOR_PEOPLE_TAGS.split(",") if t.strip()}


async def readiness_hints(session: AsyncSession, task: Task) -> list[str]:
    """Why a task may be a poor candidate for an agent (§6.1) — advice, not a block."""
    assert task.id is not None
    hints: list[str] = []
    if not (task.description or "").strip():
        hints.append("It has no description — say what done looks like.")
    if task.spec_id is None:
        hints.append("It implements no spec, so it has no acceptance criteria.")
    else:
        from app.services import specs

        if not await specs.criteria_for_task(session, task):
            if not await specs.stories_of(session, [task.spec_id]):
                hints.append("Its spec has no acceptance criteria.")
            elif await specs.story_of_task(session, task) is None:
                hints.append("It delivers none of its spec's stories, so no acceptance "
                             "criteria are its own.")
            else:
                hints.append("Its story has no acceptance criteria.")
    if task.duration > settings.WORK_SMALL_BATCH_DAYS:
        hints.append(
            f"It is sized at {task.duration} days — above the {settings.WORK_SMALL_BATCH_DAYS}-day "
            "small-batch threshold; consider splitting it."
        )
    if not await task_component_ids(session, task.id):
        hints.append("It names no architecture component, so the brief finds only the "
                     "decisions the task, its spec or its feature names.")
    flagged = sorted({t.lower() for t in (task.tags or [])} & keep_for_people_tags())
    if flagged:
        hints.append(f"It is tagged {', '.join(flagged)} — work a person usually keeps.")
    return hints


async def set_delegation(
    session: AsyncSession, task: Task, caller: Caller, delegation: str | None
) -> list[str]:
    """Delegate a task to agents (or take it back). Taking it back ends active claims and
    closes its open gates. Returns readiness hints when delegating."""
    assert task.id is not None
    if task.type == TaskType.summary:
        raise WorkError("not_a_leaf", "Phases (summary tasks) can't be delegated", 422)
    if delegation is not None and delegation != Delegation.agent.value:
        raise WorkError("bad_delegation", "delegation must be 'agent' or null", 422)
    previous = task.delegation
    task.delegation = delegation
    task.delegated_by_user_id = caller.user_id if delegation else None
    task.delegated_at = utcnow() if delegation else None
    hints: list[str] = []
    if delegation:
        hints = await readiness_hints(session, task)
    else:
        drop_clearance(task)
        await supersede_claims(session, task, "undelegated", caller)
        from app.services import gates

        await gates.close_open_gates(session, task, reason="undelegated", caller=caller)
    if previous != delegation:
        record_event(session, kind=WorkEventKind.delegated, project_id=task.project_id,
                     task_id=task.id, caller=caller, data={"delegation": delegation})
    if delegation:
        # After the delegation event, so the announcement is stamped with this readiness.
        from app.services import notify as outbound

        await outbound.queue_ready_for_task(session, task)
    return hints


async def set_intake(
    session: AsyncSession, project: Project, caller: Caller, state: str
) -> int:
    """Switch a project's intake. `off` is the kill switch: active claims are superseded and
    told to stop at their next heartbeat. Returns how many claims were stopped."""
    assert project.id is not None
    try:
        value = AgentIntake(state).value
    except ValueError as exc:
        raise WorkError("bad_intake", "intake must be off | on | paused", 422) from exc
    stopped = 0
    if value == AgentIntake.off.value:
        tasks = (
            await session.execute(
                select(Task).where(
                    Task.project_id == project.id, col(Task.active_claim_id).is_not(None)
                )
            )
        ).scalars().all()
        for task in tasks:
            stopped += await supersede_claims(session, task, "intake_off", caller)
    if project.agent_intake != value:
        record_event(session, kind=WorkEventKind.intake_changed, project_id=project.id,
                     task_id=None, caller=caller,
                     data={"from": project.agent_intake, "to": value, "stopped": stopped})
    project.agent_intake = value
    if value == AgentIntake.on.value:
        from app.services import notify as outbound

        await outbound.queue_ready(session, project)
    return stopped


async def take_over(session: AsyncSession, task: Task, caller: Caller) -> None:
    """A person takes the task back from the queue: undelegated, claims superseded, open gates
    closed. The task stays where it is."""
    assert task.id is not None
    await supersede_claims(session, task, "taken_over", caller)
    from app.services import gates

    await gates.close_open_gates(session, task, reason="taken_over", caller=caller)
    if task.delegation is not None:
        task.delegation = None
        task.delegated_by_user_id = None
        task.delegated_at = None
        record_event(session, kind=WorkEventKind.delegated, project_id=task.project_id,
                     task_id=task.id, caller=caller,
                     data={"delegation": None, "taken_over": True})


# --------------------------------------------------------------------------- #
# Mirrored projects (§17): canopy clears, the tracker moves
# --------------------------------------------------------------------------- #


def is_mirrored(task: Task) -> bool:
    """The task's status belongs to a tracker (canopy never writes it)."""
    return task.status_owner != CANOPY_OWNER


def awaiting_move(task: Task) -> str | None:
    """The status canopy cleared a mirrored task to, while its tracker doesn't show it yet."""
    target = task.clearance_status
    if target is None or (task.status or "").casefold() == target.casefold():
        return None
    return target


def tracker_transition(task: Task) -> dict[str, Any] | None:
    """What a session (or a person) should do in the tracker for a cleared task: move this
    ticket to this status. None when nothing is pending."""
    target = awaiting_move(task)
    if target is None:
        return None
    return {
        "key": task.key, "provider": task.status_owner, "from_status": task.status,
        "to_status": target, "cleared_at": task.clearance_at.isoformat() + "Z"
        if task.clearance_at is not None else None,
    }


def clear_for_tracker(
    session: AsyncSession,
    task: Task,
    to_status: str,
    *,
    caller: Caller | None = None,
    claim: WorkClaim | None = None,
    gate_id: int | None = None,
    reason: str,
) -> None:
    """Record that canopy cleared a mirrored task to move to `to_status` (its checks passed, or
    a person approved): the session or the tracker's automation makes the move, and the next
    inbound sync that shows it consumes the clearance."""
    task.clearance_status = to_status
    task.clearance_at = utcnow()
    record_event(
        session, kind=WorkEventKind.cleared, project_id=task.project_id, task_id=task.id,
        caller=caller, claim_id=claim.id if claim is not None else None, gate_id=gate_id,
        data={"from": task.status, "to": to_status, "reason": reason,
              "key": task.key, "provider": task.status_owner},
        actor_kind=None if caller is not None else ActorKind.system.value,
    )


def drop_clearance(task: Task) -> None:
    task.clearance_status = None
    task.clearance_at = None


async def on_tracker_move(
    session: AsyncSession, task: Task, previous: str | None, now_status: str | None
) -> None:
    """The tracker showed a mirrored task moving (an inbound sync or webhook). The move canopy
    cleared is expected; any other move of delegated work is `moved_without_clearance`: canopy
    can't stop a ticket moving in its tracker, so it records it (an alert), ends the running
    claim (the board follows reality) and closes gates that held the task in its old column."""
    expected = task.clearance_status
    drop_clearance(task)
    if task.delegation != Delegation.agent.value:
        return
    if expected is not None and (now_status or "").casefold() == expected.casefold():
        record_event(session, kind=WorkEventKind.tracker_moved, project_id=task.project_id,
                     task_id=task.id, actor_kind=ActorKind.system.value,
                     data={"from": previous, "to": now_status, "cleared": True})
        from app.services import notify as outbound

        await outbound.queue_ready_for_task(session, task)
        return
    project = await session.get(Project, task.project_id)
    if project is None or project.agent_intake == AgentIntake.off.value:
        return
    claim = await session.get(WorkClaim, task.active_claim_id) if task.active_claim_id else None
    record_event(
        session, kind=WorkEventKind.moved_without_clearance, project_id=task.project_id,
        task_id=task.id, actor_kind=ActorKind.system.value,
        claim_id=claim.id if claim is not None and claim.id is not None else None,
        data={"from": previous, "to": now_status, "expected": expected, "key": task.key,
              "provider": task.status_owner},
    )
    await supersede_claims(session, task, "moved_in_tracker")
    from app.services import gates

    await gates.close_open_gates(session, task, reason="moved_in_tracker",
                                 unless_stage=now_status)


async def check_person_move(
    session: AsyncSession,
    task: Task,
    caller: Caller,
    to_status: str,
    *,
    override_reason: str | None = None,
    may_override: bool = False,
) -> list[str]:
    """A person is about to move a delegated card (§9.2, D4): evaluate the target column's
    entry checks. People are warned, not stopped — the warnings join the move response — except
    by a check marked `everyone` + `block`, which refuses the move (`checks_failed`) unless a
    planner passes it with an `override_reason`, recorded as an `override` event. Projects with
    intake off, and tasks nobody delegated, are untouched."""
    if task.delegation != Delegation.agent.value:
        return []
    project = await session.get(Project, task.project_id)
    if project is None or project.agent_intake == AgentIntake.off.value:
        return []
    pipeline = await policy_service.resolve_pipeline(session, project)
    target = pipeline.stage(to_status)
    if target is None or (task.status or "").casefold() == target.key:
        return []
    ctx = await policy_service.evaluation_context(
        session, task, pipeline, actor="human", current=caller.actor_fact()
    )
    result = stage_policy.evaluate(target, ctx)
    warnings = [f"{w.label}: {w.message}" for w in result.warnings]
    if result.failures:
        reason = (override_reason or "").strip()
        if not (may_override and reason):
            raise WorkError(
                "checks_failed",
                f"{target.status_name} requires checks this card doesn't meet"
                + (" — a planner may override with a reason" if may_override else ""),
                409, evaluation=result.to_dict(), overridable=may_override,
            )
        record_event(session, kind=WorkEventKind.override, project_id=task.project_id,
                     task_id=task.id, caller=caller,
                     data={"to": target.status_name, "reason": reason[:500],
                           "failures": [f.check for f in result.failures]})
        warnings += [f"Overridden — {f.label}: {f.message}" for f in result.failures]
    return warnings


async def on_person_move(session: AsyncSession, task: Task, caller: Caller) -> None:
    """A person changed a delegated card's status: the board follows reality, so the running
    claim ends (its session is told to stop at its next call) and gates that held the task in
    its old column close."""
    await supersede_claims(session, task, "moved_by_person", caller)
    from app.services import gates

    await gates.close_open_gates(session, task, reason="moved_by_person", caller=caller,
                                 unless_stage=task.status)


async def set_components(
    session: AsyncSession, task: Task, component_ids: Sequence[int], caller: Caller
) -> list[int]:
    assert task.id is not None
    wanted = sorted({int(c) for c in component_ids})
    if wanted:
        found = set(
            (
                await session.execute(
                    select(ArchitectureComponent.id).where(
                        col(ArchitectureComponent.id).in_(wanted),
                        ArchitectureComponent.project_id == task.project_id,
                    )
                )
            ).scalars().all()
        )
        missing = [c for c in wanted if c not in found]
        if missing:
            raise WorkError("unknown_component",
                            f"Not components of this task's project: {missing}", 422)
    existing = (
        await session.execute(select(TaskComponentLink).where(TaskComponentLink.task_id == task.id))
    ).scalars().all()
    for link in existing:
        if link.component_id not in wanted:
            await session.delete(link)
    have = {link.component_id for link in existing}
    for cid in wanted:
        if cid not in have:
            session.add(TaskComponentLink(task_id=task.id, component_id=cid))
    record_event(session, kind=WorkEventKind.components_changed, project_id=task.project_id,
                 task_id=task.id, caller=caller, data={"component_ids": wanted})
    return wanted


def lease_window(claim: WorkClaim) -> timedelta:
    return timedelta(minutes=claim.lease_minutes)
