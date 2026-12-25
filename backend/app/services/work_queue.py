"""The work queue (pure, unit-tested) — docs/AGENT_EXECUTION.md §6.2.

"The queue" for a role is computed, never stored: a task is **ready for role R** when its
project takes agent work, it is a delegated, open leaf, it sits in R's stage with no live claim
(a resume, a rework or a hand-over) or in a column that feeds R's stage, nothing holds it (an
open gate, an open blocker), a pull would pass the stage's blocking entry checks and its WIP
limit, it isn't parked, it is in the active sprint of a sprint team, and the caller may work it.
`readiness` answers that for one task with the first reason it fails; `order_key` sorts ready
work — finish before starting, then the board's rank (the team's priority; no hidden score).
The database side (`app/services/work_service.py`) gathers the facts.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.models.base import AgentIntake, ClaimOutcome, ClaimState
from app.services import flow
from app.services.stage_policy import CLAIMANT_ARTIFACTS, Claimants, Pipeline, StageDef

# Why delegated work is not ready (the counts `GET /work/queue` reports).
REASON_INTAKE_OFF = "intake_off"
REASON_INTAKE_PAUSED = "intake_paused"
REASON_NOT_DELEGATED = "not_delegated"
REASON_CLOSED = "closed"
REASON_NOT_IN_STAGE = "not_in_stage"
REASON_CLAIMED = "claimed"
REASON_GATE_OPEN = "gate_open"
REASON_BLOCKED = "blocked"
REASON_WAITING_ON_DEPENDENCIES = "waiting_on_dependencies"
REASON_CHECKS = "checks_failed"
REASON_WIP_LIMIT = "wip_limit"
REASON_PARKED = "parked"
REASON_NOT_IN_SPRINT = "not_in_sprint"
REASON_NOT_PERMITTED = "not_permitted"
REASON_ROLE_NOT_ALLOWED = "role_not_allowed"
REASON_NO_OWNER = "no_accountable_owner"
REASON_SAME_ACTOR = "same_actor"
# A mirrored task canopy cleared to move: nothing is offered until its tracker shows the move.
REASON_AWAITING_TRACKER = "awaiting_tracker_move"

# Attempts that count toward parking: the session didn't finish the stage's work.
UNFINISHED_OUTCOMES = frozenset(
    {ClaimOutcome.expired.value, ClaimOutcome.failed.value, ClaimOutcome.released.value}
)


@dataclass
class ClaimFact:
    id: int
    task_id: int
    role: str
    stage: str
    state: str
    outcome: str | None
    claimed_at: datetime
    lease_expires_at: datetime
    agent_token_id: int | None = None
    user_id: int | None = None
    progress_note: str | None = None


@dataclass
class TaskFacts:
    task_id: int
    project_id: int
    status: str | None
    category: str | None
    is_summary: bool
    delegated: bool
    assignee_engineer_id: int | None
    rank: int
    active_claim: ClaimFact | None = None
    open_gates: int = 0
    open_blockers: int = 0
    in_active_sprint: bool | None = None  # None = no sprint constraint applies
    # Unfinished attempts per stage (casefolded name) since the last reset.
    stage_attempts: dict[str, int] = field(default_factory=dict)
    # A mirrored task canopy cleared to move but whose tracker doesn't show it yet (§17).
    awaiting_move: str | None = None


@dataclass
class CallerFacts:
    """Who is asking: may they plan the project, which engineer they are (all their records in
    `engineer_ids`), whether they contribute (not a viewer), and the token's narrowing (empty
    lists = whatever the issuer may do)."""

    may_plan: bool = False
    engineer_id: int | None = None
    roles_allowed: Sequence[str] = ()
    project_ids_allowed: Sequence[int] = ()
    contributor: bool = False
    engineer_ids: Collection[int] = ()


@dataclass
class Readiness:
    ready: bool
    reason: str | None = None
    stage: str | None = None  # the stage the task would be worked in
    pull: bool = False  # it would move from a feeder column into the stage
    detail: str | None = None

    @classmethod
    def no(cls, reason: str, *, stage: str | None = None, detail: str | None = None) -> Readiness:
        return cls(ready=False, reason=reason, stage=stage, detail=detail)


def claim_is_live(claim: ClaimFact | None, now: datetime) -> bool:
    """A claim holds its task while it is active and its lease hasn't run out. A lapsed but
    not-yet-reaped claim does not: the next claim (or the reaper) expires it."""
    return (
        claim is not None
        and claim.state == ClaimState.active.value
        and claim.lease_expires_at > now
    )


# The longest a refusal's detail runs, and each name or column in it (spec 2.3).
DETAIL_LIMIT = 200
NAME_LIMIT = 20
OTHER_PROJECTS_ONLY = "This agent token is limited to other projects."


_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")


def one_line(text: str, limit: int) -> str:
    """A name as canopy prints it in a sentence: one line of printable characters, at most
    `limit` of them (an ellipsis marks a cut)."""
    line = " ".join("".join(c for c in text if c.isprintable() or c.isspace()).split())
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "\u2026"


def person_name(*candidates: str | None) -> str | None:
    """The first of `candidates` that can be shown as a person's name: not blank, and no email
    address (a record a tracker made from an address alone is named by it)."""
    for text in candidates:
        if text and one_line(text, NAME_LIMIT) and not _EMAIL.search(text):
            return text
    return None


def not_permitted_detail(
    *, assignee: str, planner: str | None, others: int, column: str, hands_off: str,
    claimants: Claimants | None, columns_from: str, viewer: bool = False,
) -> str:
    """Who may claim another person's task (spec 2.3): the assignee by name, one planner with
    `+N` for the rest (none: an admin), and — for a review or QA column nobody widened — who can
    widen it, by where the columns come from (`columns_from`: project | tracker | team |
    template). A `viewer` reading it is told instead that no setting lets a viewer claim."""
    a, c = one_line(assignee, NAME_LIMIT), one_line(column, NAME_LIMIT)
    p = f"({one_line(planner, NAME_LIMIT)}{f' +{others}' if others else ''})" if planner else ""
    someone = f"a planner {p}" if planner else "an admin"
    if hands_off not in CLAIMANT_ARTIFACTS:
        owner = f"a project planner {p}" if planner else "an admin"
        text = f"Assigned to {a}: only they or {owner} can claim it."
        if viewer:
            text += " Viewers can't claim work."
    elif claimants is None:
        widen = "Viewers can't claim work." if viewer else {
            "team": f"A director or manager of the team can widen it on {c}.",
            "template": f"An admin can widen it on {c}.",
        }.get(columns_from,
              f"A planner can widen this: Agents > Pipeline > {c} > Who may claim.")
        text = f"Assigned to {a}: only they or {someone} can claim it. {widen}"
    elif claimants.also == "engineers":
        text = (f"Assigned to {a}: only they, {someone} or the engineers named for {c} can "
                "claim it.")
        if viewer:
            text += " Viewers can't claim work, named or not."
    else:
        text = (f"Assigned to {a}: they, a planner or anyone with an engineer record (not a "
                "viewer) can claim it.")
    return one_line(text, DETAIL_LIMIT)


def claimant_admits(claimants: Claimants | None, caller: CallerFacts) -> bool:
    """A column's claimants setting lets this caller claim another person's task: a contributor
    with an engineer record — any such, or one of the engineers named."""
    if claimants is None or not caller.contributor or not caller.engineer_ids:
        return False
    if claimants.also == "contributors":
        return True
    return not set(claimants.engineer_ids).isdisjoint(caller.engineer_ids)


def locate(task: TaskFacts, pipeline: Pipeline, role: str) -> tuple[StageDef | None, bool]:
    """The stage of `role` this task can be worked in, and whether it would be pulled into it
    from a feeder column. (None, False) when it is in neither."""
    column = pipeline.stage(task.status)
    for stage in pipeline.stages_for(role):
        if column is not None and column.key == stage.key:
            return stage, False
    for stage in pipeline.stages_for(role):
        if column is not None and any(f.key == column.key for f in pipeline.feeders(stage)):
            return stage, True
    return None, False


def readiness(
    task: TaskFacts,
    pipeline: Pipeline,
    role: str,
    *,
    intake: str,
    caller: CallerFacts,
    now: datetime,
    entry_failures: Sequence[str] = (),
    claim_failures: Sequence[str] = (),
    wip_full: Iterable[str] = (),
) -> Readiness:
    """Is `task` ready for `role` for this caller? `entry_failures` are the blocking entry checks
    a pull into the stage would fail; `claim_failures` the claim-time checks this caller fails
    (a different session must review, …); `wip_full` the stage keys at their WIP limit under
    `block` enforcement."""
    if intake == AgentIntake.paused.value:
        return Readiness.no(REASON_INTAKE_PAUSED)
    if intake != AgentIntake.on.value:
        return Readiness.no(REASON_INTAKE_OFF)
    if not task.delegated or task.is_summary:
        return Readiness.no(REASON_NOT_DELEGATED)
    if task.category in (flow.DONE, flow.CANCELLED):
        return Readiness.no(REASON_CLOSED)
    stage, pull = locate(task, pipeline, role)
    if stage is None:
        return Readiness.no(REASON_NOT_IN_STAGE)
    name = stage.status_name
    if claim_is_live(task.active_claim, now):
        return Readiness.no(REASON_CLAIMED, stage=name)
    if task.open_gates:
        return Readiness.no(REASON_GATE_OPEN, stage=name)
    if task.awaiting_move:
        return Readiness.no(REASON_AWAITING_TRACKER, stage=name, detail=task.awaiting_move)
    if task.open_blockers:
        return Readiness.no(REASON_BLOCKED, stage=name)
    if pull and entry_failures:
        if "dependencies_done" in entry_failures:
            return Readiness.no(REASON_WAITING_ON_DEPENDENCIES, stage=name)
        if "no_open_blockers" in entry_failures:
            return Readiness.no(REASON_BLOCKED, stage=name)
        return Readiness.no(REASON_CHECKS, stage=name, detail=", ".join(entry_failures))
    if pull and stage.key in set(wip_full):
        return Readiness.no(REASON_WIP_LIMIT, stage=name)
    if task.stage_attempts.get(stage.key, 0) >= stage.max_attempts:
        return Readiness.no(REASON_PARKED, stage=name)
    if task.in_active_sprint is False:
        return Readiness.no(REASON_NOT_IN_SPRINT, stage=name)
    if caller.roles_allowed and role not in caller.roles_allowed:
        return Readiness.no(REASON_ROLE_NOT_ALLOWED, stage=name)
    if caller.project_ids_allowed and task.project_id not in caller.project_ids_allowed:
        return Readiness.no(REASON_NOT_PERMITTED, stage=name)
    if not caller.may_plan:
        mine = caller.engineer_id is not None and task.assignee_engineer_id == caller.engineer_id
        if (task.assignee_engineer_id is not None and not mine
                and not claimant_admits(stage.claimants, caller)):
            return Readiness.no(REASON_NOT_PERMITTED, stage=name)
    if task.assignee_engineer_id is None and caller.engineer_id is None:
        return Readiness.no(REASON_NO_OWNER, stage=name)
    if claim_failures:
        return Readiness.no(REASON_SAME_ACTOR, stage=name, detail=", ".join(claim_failures))
    return Readiness(ready=True, stage=name, pull=pull)


@dataclass
class CardWait:
    """One thing a delegated card waits for before a session can claim it, and whose it is
    (None: it clears by itself)."""

    code: str
    what: str
    who: str | None = None


PLANNER = "a planner of the project"


def card_waits(
    task: TaskFacts,
    pipeline: Pipeline,
    *,
    intake: str,
    now: datetime,
    tracker: str | None = None,
    sprint: str | None = None,
    sprint_tracker: str | None = None,
    depends_on: Sequence[str] = (),
) -> list[CardWait]:
    """Everything between a delegated card and its next claim, at once, where `readiness` gives
    one role's first reason. `tracker` owns the card's status (None: canopy); `sprint` is the
    team's active sprint and `sprint_tracker` who owns its membership; `depends_on` the tasks not
    done yet that the next stage's check blocks on. A card already claimed, closed or past the
    last agent stage waits for nothing here."""
    if (not task.delegated or task.is_summary or task.category in (flow.DONE, flow.CANCELLED)
            or claim_is_live(task.active_claim, now)):
        return []
    if task.open_gates:
        return [CardWait(REASON_GATE_OPEN, "Decide what it asks", "whoever the gate names, in "
                         "Reviews > Decisions")]
    if task.awaiting_move:
        return [CardWait(REASON_AWAITING_TRACKER, f"Move it to {task.awaiting_move} in "
                         f"{tracker or 'its tracker'}", "whoever may move it there")]
    stage, pull = next_agent_stage(task, pipeline)
    if stage is None:
        return []
    out: list[CardWait] = []
    if intake != AgentIntake.on.value:
        out.append(CardWait(
            REASON_INTAKE_PAUSED if intake == AgentIntake.paused.value else REASON_INTAKE_OFF,
            "Switch the project's agent intake on", PLANNER))
    if not any(locate(task, pipeline, role)[0] for role in pipeline.roles()):
        feeders = [f.status_name for f in pipeline.feeders(stage)]
        to = " or ".join(feeders or [stage.status_name])
        what = (f"Move it to {to}, where the {stage.worked_by} "
                f"{'pulls from' if feeders else 'works'}")
        if tracker is not None:
            what += f", in {tracker}"
        out.append(CardWait(REASON_NOT_IN_STAGE, what,
                            "whoever may move it there" if tracker is not None
                            else f"{PLANNER} or its assignee"
                            if task.assignee_engineer_id is not None
                            else f"{PLANNER}, or a contributor who takes it"))
    if task.in_active_sprint is False:
        what = f"Add it to the active sprint ({sprint})" if sprint else \
            "Start a sprint with it: the team has none active"
        out.append(CardWait(
            REASON_NOT_IN_SPRINT, f"{what}, in {sprint_tracker}" if sprint_tracker else what,
            "whoever plans the sprint there" if sprint_tracker
            else "the team's director or manager, or a planner of its projects"))
    if task.open_blockers:
        out.append(CardWait(REASON_BLOCKED, "Resolve its open "
                            + ("blocker" if task.open_blockers == 1 else "blockers"),
                            "whoever can clear it"))
    if depends_on and pull:
        more = f" and {len(depends_on) - 3} more" if len(depends_on) > 3 else ""
        out.append(CardWait(REASON_WAITING_ON_DEPENDENCIES,
                            f"Waits for {', '.join(depends_on[:3])}{more} first"))
    return out


def next_agent_stage(task: TaskFacts, pipeline: Pipeline) -> tuple[StageDef | None, bool]:
    """The stage a session works the card in next, and whether it is still to be pulled into it:
    where it is or what its column feeds, else the first agent stage after its column. None in a
    decision column (a person's) and past the last agent stage."""
    for role in pipeline.roles():
        stage, pull = locate(task, pipeline, role)
        if stage is not None:
            return stage, pull
    column = pipeline.stage(task.status)
    if column is not None and column.is_decision_column:
        return None, False
    after = column.position if column is not None else -1
    later = [s for s in pipeline.stages if s.is_agent_stage and s.position > after]
    return (min(later, key=lambda s: s.position), True) if later else (None, False)


def order_key(task: TaskFacts, verdict: Readiness) -> tuple[int, int, int]:
    """Finish before starting: work already in the stage first, then by board rank."""
    return (1 if verdict.pull else 0, task.rank, task.task_id)


# --------------------------------------------------------------------------- #
# Leases, attempts, rework
# --------------------------------------------------------------------------- #


def lease_expiry(now: datetime, minutes: int) -> datetime:
    return now + timedelta(minutes=minutes)


def heartbeat_interval_s(lease_minutes: int) -> int:
    """How often a session should renew: a sixth of the lease, at least a minute — several
    missed heartbeats fit inside one lease (the Kubernetes / Solid Queue ratio)."""
    return max(60, lease_minutes * 60 // 6)


def unfinished_attempts(
    claims: Iterable[ClaimFact], stage_key: str, since: datetime | None
) -> int:
    """Claims in `stage_key` that ended without finishing (expired, failed, released) since
    `since` (the last reset: a person's "retry with guidance", or the return into the stage)."""
    return sum(
        1
        for c in claims
        if c.stage.casefold() == stage_key
        and c.outcome in UNFINISHED_OUTCOMES
        and (since is None or c.claimed_at >= since)
    )


@dataclass
class EventFact:
    kind: str
    at: datetime
    stage: str | None = None  # for `returned`: the stage the task was sent back to


def rework_count(events: Iterable[EventFact], stage_key: str, since: datetime | None) -> int:
    """How many times the task was sent back to `stage_key` since the last reset."""
    return sum(
        1
        for e in events
        if e.kind == "returned"
        and (e.stage or "").casefold() == stage_key
        and (since is None or e.at >= since)
    )


def next_attempt(previous: Iterable[int]) -> int:
    return max(previous, default=0) + 1


def column_attempts(claims: Iterable[tuple[int, int, str]]) -> dict[int, int]:
    """Each claim's attempt at its column, from `(id, task_id, stage)` of every claim of the
    tasks concerned: the claims of the same task at the same column (the column name each claim
    stored, case-folded), up to and including this one, by id — "attempt 1 at Verify" (the M3
    trials' finding 17). Computed per read, never stored; the stage's limit counts unfinished
    attempts, not this. Pure."""
    seen: dict[tuple[int, str], int] = {}
    out: dict[int, int] = {}
    for claim_id, task_id, stage in sorted(claims, key=lambda c: c[0]):
        key = (task_id, stage.casefold())
        seen[key] = seen.get(key, 0) + 1
        out[claim_id] = seen[key]
    return out
