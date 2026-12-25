"""Stage policy, database side — docs/AGENT_EXECUTION.md §9, §12.

Resolves a project's **pipeline** (its board columns, each with its stage definition) and loads
the facts the pure `stage_policy.evaluate` reads for one task. The pipeline follows the
workflow's own resolution (project override → team → workspace template → built-in default,
§C9.1): stored policies at the scope the columns come from apply (`policy_store.py`); with
none, the built-in default does (the first in-progress column is the implementer's stage).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.models.base import ArtifactKind, ClaimOutcome, GateKind, GateStatus, WorkEventKind
from app.models.gate import Gate
from app.models.integration import PullRequest
from app.models.project import Blocker, Dependency, Project, Task
from app.models.spec import Spec
from app.models.team import Engineer
from app.models.work import TaskArtifact, WorkClaim, WorkEvent
from app.services import access, flow, specs, stage_policy
from app.services.stage_policy import (
    ActorFact,
    ArtifactFact,
    EvalContext,
    Pipeline,
    PullRequestFact,
)
from app.services.workflow import WorkflowView, category_of_task, resolve_workflow


async def stored_policies(
    session: AsyncSession, view: WorkflowView, project: Project
) -> dict[str, dict[str, Any]]:
    """The stored policy documents for the columns `view` describes, keyed by column name — the
    policies of the workflow the project's columns come from ({} for the built-in default)."""
    from app.services import policy_store

    return await policy_store.policies_of_view(session, view)


async def resolve_pipeline(session: AsyncSession, project: Project) -> Pipeline:
    view = await resolve_workflow(session, project)
    policies = await stored_policies(session, view, project)
    return stage_policy.pipeline_from_policies(view.columns, policies, strict=False)


def _started(task: Task) -> bool:
    return category_of_task(task) in (flow.IN_PROGRESS, flow.DONE)


async def waiting_on_predecessors(session: AsyncSession, task_ids: Sequence[int]) -> set[int]:
    """Which of these tasks still wait for a predecessor."""
    return set(await unfinished_predecessors(session, task_ids))


def _holds(dep: Dependency, pred: Task) -> bool:
    """Does this dependency still hold its successor back?"""
    kind = str(dep.type.value if hasattr(dep.type, "value") else dep.type)
    if kind == "FS":
        return category_of_task(pred) not in (flow.DONE, flow.CANCELLED)
    return kind == "SS" and not _started(pred)


async def unfinished_predecessors(
    session: AsyncSession, task_ids: Sequence[int]
) -> dict[int, list[Task]]:
    """The predecessors each of these tasks still waits for: a finish-to-start one not done, a
    start-to-start one not started."""
    out: dict[int, list[Task]] = {}
    if not task_ids:
        return out
    rows = (await session.execute(
        select(Dependency, Task).join(Task, col(Task.id) == col(Dependency.predecessor_id))
        .where(col(Dependency.successor_id).in_(list(task_ids))).order_by(col(Dependency.id))
    )).all()
    for dep, pred in rows:
        if _holds(dep, pred):
            out.setdefault(dep.successor_id, []).append(pred)
    return out


async def round_started_at(session: AsyncSession, task_id: int) -> Any:
    """When the current round of work began: the last return for rework (None = the first)."""
    return (
        await session.execute(
            select(WorkEvent.at)
            .where(WorkEvent.task_id == task_id, WorkEvent.kind == WorkEventKind.returned.value)
            .order_by(col(WorkEvent.at).desc())
        )
    ).scalars().first()


async def linked_pull_requests(session: AsyncSession, task_id: int) -> list[PullRequest]:
    """The pull requests linked to a task, the most recently changed first."""
    return list(
        (
            await session.execute(
                select(PullRequest)
                .where(PullRequest.task_id == task_id)
                .order_by(col(PullRequest.updated_at).desc(), col(PullRequest.id).desc())
            )
        ).scalars().all()
    )


def pick_pull_request(rows: Sequence[PullRequest]) -> PullRequest | None:
    """Of a task's pull requests (the most recently changed first): the first open or merged
    one, else the first. Pure."""
    for row in rows:
        if row.state == "open" or row.merged:
            return row
    return rows[0] if rows else None


def link_basis(pr: PullRequest) -> str:
    """Why a pull request is its task's: `keys` (the sync's match; None on older rows) or
    `named` (a hand-off's word)."""
    return pr.link_basis or stage_policy.LINK_KEYS


async def latest_named_url(session: AsyncSession, task_id: int) -> str | None:
    """The pull request address the task's latest hand-off that named one gave."""
    handoffs = (
        await session.execute(
            select(TaskArtifact)
            .where(TaskArtifact.task_id == task_id,
                   TaskArtifact.kind == ArtifactKind.handoff.value)
            .order_by(col(TaskArtifact.id).desc())
        )
    ).scalars().all()
    return _named_url(handoffs)


def _named_url(handoffs: Iterable[TaskArtifact]) -> str | None:
    """The first pull request address among a task's hand-offs, the latest first. Pure."""
    for handoff in handoffs:
        url = str((handoff.data or {}).get("pr_url") or "").strip()
        if url:
            return url
    return None


def named_row(rows: Sequence[PullRequest], url: str | None) -> PullRequest | None:
    """The row among a task's pull requests that `url` names, if it is one of them. Pure."""
    from app.services.ingest import parse_pull_request_url

    address = parse_pull_request_url(url)
    if address is None:
        return None
    return next((r for r in rows if r.number == address.number
                 and r.repo.lower() == address.repo.lower()), None)


async def checked_pull_request(
    session: AsyncSession, task_id: int, *, pr_url: str | None = None
) -> PullRequest | None:
    """The pull request the stage checks read (docs/LEARNING_SUITE.md §6.4; the review of C4,
    §16.9): the one the latest hand-off naming a pull request named, when it is linked to this
    task — `pr_url`, for a hand-off being recorded or the dry run's — otherwise the task's latest
    `keys`-linked one (an open or merged one first). Never another `named` row: those are only
    the hand-off's word for which pull request it is."""
    rows = await linked_pull_requests(session, task_id)
    url = pr_url.strip() if pr_url and pr_url.strip() else await latest_named_url(session, task_id)
    return _checked_row(rows, url)


def _checked_row(rows: Sequence[PullRequest], url: str | None) -> PullRequest | None:
    """`checked_pull_request` among a task's rows, given the address its hand-off named. Pure."""
    named = named_row(rows, url)
    if named is not None:
        return named
    return pick_pull_request([r for r in rows if r.link_basis != stage_policy.LINK_NAMED])


def pr_fact(pr: PullRequest | None, *, basis: str | None = None) -> PullRequestFact | None:
    """What the checks read of a pull request; `basis` overrides the row's (the dry run's
    plan, before anything is written)."""
    if pr is None:
        return None
    lines = None
    if pr.additions is not None or pr.deletions is not None:
        lines = int(pr.additions or 0) + int(pr.deletions or 0)
    return PullRequestFact(
        state=pr.state,
        merged=bool(pr.merged),
        head_sha=pr.head_sha,
        checks_state=pr.checks_state,
        approved_by=list(pr.approved_by or []),
        changed_lines=lines,
        basis=basis or link_basis(pr),
        name=f"{pr.repo}#{pr.number}",
    )


def stage_actors(claims: Sequence[WorkClaim], started: Any) -> dict[str, ActorFact]:
    """Per role, the session that last finished that role's work on a task, from its claims in id
    order — with every session that worked any of that role's claims in the round that began at
    `started` (one that released its claim, or another session that was handed it), so
    `distinct_actor` by session counts each of them as the role's (docs/LEARNING_SUITE.md §6.2).
    Pure."""
    out: dict[str, ActorFact] = {}
    for claim in claims:  # the last advanced claim of each role: its token and its person
        if claim.outcome == ClaimOutcome.advanced.value:
            out[claim.role] = claim_actor(claim)
    for claim in claims:  # and every session of that role's claims in this round
        actor = out.get(claim.role)
        if actor is not None and (started is None or claim.claimed_at >= started):
            actor.session_refs = actor.session_refs | claim_refs(claim)
    return out


def stage_builders(
    artifacts: Sequence[TaskArtifact], claims: Sequence[WorkClaim]
) -> dict[str, list[ActorFact]]:
    """Per role, everyone whose hand-off is among a task's `artifacts`, oldest first, from the
    task's claims: a task sent back and handed off again by someone else still holds the first
    one's work, and a hand-off a person had to approve is one too, though its claim ended
    `gated`. A review isn't one: a later review replaces it. Pure."""
    by_id = {c.id: c for c in claims}
    claim_ids = [int(a.work_claim_id) for a in sorted(artifacts, key=lambda a: int(a.id or 0))
                 if a.kind == ArtifactKind.handoff.value and a.work_claim_id is not None]
    out: dict[str, list[ActorFact]] = {}
    for claim in (by_id.get(cid) for cid in dict.fromkeys(claim_ids)):
        if claim is not None:
            out.setdefault(claim.role, []).append(claim_actor(claim))
    return out


def claim_refs(claim: WorkClaim) -> frozenset[str]:
    """The references of every session that worked under a claim: the one that made it and
    those it was handed to. Pure."""
    refs = {str(r).strip() for r in (claim.session_refs or []) if str(r or "").strip()}
    if claim.session_ref and claim.session_ref.strip():
        refs.add(claim.session_ref.strip())
    return frozenset(refs)


def claim_actor(claim: WorkClaim) -> ActorFact:
    """Who worked under a claim: its token, the token's issuer, the session that made it and
    every session it passed through."""
    return ActorFact(agent_token_id=claim.agent_token_id, user_id=claim.user_id,
                     session_ref=claim.session_ref, session_refs=claim_refs(claim))


async def logins_by_user(session: AsyncSession, user_ids: set[int]) -> dict[int, set[str]]:
    """Each person's GitHub logins, as their engineer records name them."""
    if not user_ids:
        return {}
    rows = (
        await session.execute(
            select(Engineer.user_id, Engineer.github_login)
            .where(col(Engineer.user_id).in_(user_ids))
        )
    ).all()
    out: dict[int, set[str]] = {}
    for user_id, login in rows:
        if user_id is not None and login:
            out.setdefault(user_id, set()).add(login)
    return out


async def github_logins(session: AsyncSession, user_ids: set[int]) -> frozenset[str]:
    return frozenset().union(*(await logins_by_user(session, user_ids)).values())


async def evaluation_context(
    session: AsyncSession,
    task: Task,
    pipeline: Pipeline,
    *,
    actor: str,
    current: ActorFact | None = None,
    extra_rules: tuple[list[str], dict[str, str], dict[str, str]] | None = None,
) -> EvalContext:
    """Everything `stage_policy.evaluate` reads about `task` right now."""
    assert task.id is not None
    found = await evaluation_contexts(session, [task], pipeline, actor=actor, current=current,
                                      extra_rules=extra_rules)
    return found[task.id]


async def evaluation_contexts(
    session: AsyncSession,
    tasks: Sequence[Task],
    pipeline: Pipeline,
    *,
    actor: str,
    current: ActorFact | None = None,
    extra_rules: tuple[list[str], dict[str, str], dict[str, str]] | None = None,
) -> dict[int, EvalContext]:
    """`evaluation_context` for many tasks at once, by task id, in a number of queries that does
    not grow with them."""
    ids = [t.id for t in tasks if t.id is not None]
    if not ids:
        return {}

    async def rows_of(model: Any, *where: Any) -> dict[int, list[Any]]:
        """The model's rows of these tasks, by task, in id order."""
        rows = (
            await session.execute(
                select(model).where(col(model.task_id).in_(ids), *where).order_by(col(model.id)))
        ).scalars().all()
        out: dict[int, list[Any]] = {}
        for row in rows:
            out.setdefault(row.task_id, []).append(row)
        return out

    blockers = await rows_of(Blocker, col(Blocker.resolved_at).is_(None))
    spec_ids = {t.spec_id for t in tasks if t.spec_id is not None}
    spec_rows = {
        s.id: s for s in (
            await session.execute(select(Spec).where(col(Spec.id).in_(spec_ids)))
        ).scalars().all()
    } if spec_ids else {}
    # A story's task reads its story's criteria; a spec without stories, every one
    # (docs/LEARNING_SUITE.md §5.2).
    criteria = await specs.criteria_for_tasks(session, tasks)
    artifacts = await rows_of(TaskArtifact)
    returns = await rows_of(WorkEvent, WorkEvent.kind == WorkEventKind.returned.value)
    gates = await rows_of(Gate)
    claims = await rows_of(WorkClaim)
    pulls = await rows_of(PullRequest)
    waiting = await waiting_on_predecessors(session, ids)
    # When each task's current round of work began: its last return for rework.
    started = {tid: max(e.at for e in rows) for tid, rows in returns.items()}
    actors = {tid: stage_actors(claims.get(tid, []), started.get(tid)) for tid in ids}
    builders = {tid: stage_builders(artifacts.get(tid, []), claims.get(tid, [])) for tid in ids}
    requester_ids = {tid: {a.user_id for a in by_role.values() if a.user_id is not None}
                     for tid, by_role in actors.items()}
    builder_ids = {tid: {a.user_id for group in by_role.values() for a in group
                         if a.user_id is not None} for tid, by_role in builders.items()}
    logins = await logins_by_user(
        session, set().union(*requester_ids.values(), *builder_ids.values()))
    reads_approvals = any(c.check == "pr_approved"
                          for stage in pipeline.stages for c in stage.enter_checks)
    viewers = await access.viewer_logins(session) if reads_approvals else frozenset()
    rules_required, attested, rule_enforcement = (
        extra_rules if extra_rules is not None else ([], {}, {})
    )
    out: dict[int, EvalContext] = {}
    for task in tasks:
        if task.id is None:
            continue
        mine = artifacts.get(task.id, [])
        round_start = started.get(task.id)
        spec = spec_rows.get(task.spec_id) if task.spec_id is not None else None
        approved_plan, plan_needed, approved_kinds = _approvals(
            mine, gates.get(task.id, []), round_start)
        # The most recently changed first, as `linked_pull_requests` reads them.
        linked = sorted(pulls.get(task.id, []), key=lambda p: (p.updated_at, p.id), reverse=True)
        named = _named_url(a for a in reversed(mine) if a.kind == ArtifactKind.handoff.value)
        out[task.id] = EvalContext(
            actor=actor,
            dependencies_done=task.id not in waiting,
            open_blockers=len(blockers.get(task.id, [])),
            spec_status=None if spec is None else str(
                spec.status.value if hasattr(spec.status, "value") else spec.status),
            criteria=[] if spec is None else [
                str(c.status.value if hasattr(c.status, "value") else c.status)
                for c in criteria.get(task.id, [])
            ],
            artifacts=[
                ArtifactFact(
                    kind=a.kind, revision=a.revision, created_at=a.created_at, verdict=a.verdict,
                    head_sha=a.head_sha, data=a.data or {},
                )
                for a in mine
            ],
            round_started_at=round_start,
            approved_plan_revision=approved_plan,
            plan_approval_required=plan_needed,
            approved_gate_kinds=frozenset(approved_kinds),
            pull_request=pr_fact(_checked_row(linked, named)),
            requester_logins=frozenset().union(
                *(logins.get(u, set()) for u in requester_ids[task.id])),
            builder_logins=frozenset().union(
                *(logins.get(u, set()) for u in builder_ids[task.id])),
            viewer_logins=viewers,
            rules_required=rules_required,
            attested=attested,
            rule_enforcement=rule_enforcement,
            current=current,
            stage_actors=actors[task.id],
            builders=builders[task.id],
        )
    return out


def _approvals(
    artifacts: Sequence[TaskArtifact], gates: Sequence[Gate], started: Any
) -> tuple[int | None, bool, set[str]]:
    """Of one task's gates: the plan revision a person approved, whether its latest plan needs an
    approval, and the kinds approved since the round began at `started`. Pure."""
    approved_plan: int | None = None
    plan_needed = False
    latest_plan = max(
        (a for a in artifacts if a.kind == ArtifactKind.plan.value),
        key=lambda a: a.revision,
        default=None,
    )
    approved_kinds: set[str] = set()
    for gate in gates:
        approved = gate.status == GateStatus.approved.value
        in_round = started is None or (gate.decided_at is not None and gate.decided_at >= started)
        if approved and in_round:
            approved_kinds.add(gate.kind)
        if gate.kind == GateKind.plan_approval.value and gate.subject_artifact_id is not None:
            subject = next((a for a in artifacts if a.id == gate.subject_artifact_id), None)
            if subject is not None and latest_plan is not None and subject.id == latest_plan.id:
                plan_needed = True
                if approved:
                    approved_plan = subject.revision
    if latest_plan is not None and (latest_plan.data or {}).get("approval_required"):
        plan_needed = True
    return approved_plan, plan_needed, approved_kinds
