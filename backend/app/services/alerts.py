"""Project alerts / digest (pure, unit-testable).

Turns the current project state into a list of actionable alerts: deadline misses,
overdue milestones, over-allocations, and unscheduled work. The endpoint adapts ORM
rows into these lightweight dataclasses; delivery (Slack/email) is a future hook.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass
class AlertTask:
    id: int
    name: str
    is_summary: bool
    end: date | None
    deadline: date | None


@dataclass
class AlertMilestone:
    id: int
    name: str
    target_date: date | None
    status: str


@dataclass
class OverAllocation:
    engineer_name: str
    week: str
    percent: float


@dataclass
class AlertBlocker:
    task_id: int
    task_name: str
    reason: str
    severity: str | None = None  # low | medium | high | critical
    needed_by: date | None = None


@dataclass
class AlertRiskItem:
    """An open register risk (RAID), for the overdue-resolution alert. Kept out of the
    computed risk score — this only surfaces in the actionable digest."""

    id: int
    title: str
    exposure: int  # 1..9
    target_resolution_date: date | None


@dataclass
class AlertSprintTask:
    """An open task in an active sprint, with the sprint's end — for the overrun alert."""

    task_id: int
    name: str
    end: date | None  # the task's computed (CPM) end
    sprint_name: str
    sprint_end: date | None


@dataclass
class AlertGate:
    """An open gate — agent work waiting on a person (docs/AGENT_EXECUTION.md §9.4, §19)."""

    id: int
    task_id: int
    task_name: str
    kind: str
    title: str
    age_hours: float
    parked: bool = False  # canopy stopped offering the task (attempts used up, rework loop)
    remind_after_hours: float | None = None
    escalate_after_hours: float | None = None


@dataclass
class AlertClaim:
    """An active work claim — a session working a task (docs/AGENT_EXECUTION.md §6.3, §19)."""

    id: int
    task_id: int
    task_name: str
    role: str
    lease_minutes: int
    heartbeat_age_minutes: float
    active_hours: float


@dataclass
class AlertMerge:
    """A PR merged while its task was upstream: the stages it skipped, and what the done column
    it moved to asks for that was not met."""

    task_id: int
    task_name: str
    skipped: list[str] = field(default_factory=list)
    column: str = "Done"
    unmet: list[str] = field(default_factory=list)


@dataclass
class AgentWorkFacts:
    """The rest of the agent-work alert inputs (docs/AGENT_EXECUTION.md §19)."""

    # (task id, name, role, hours ready) for work nobody has claimed
    unclaimed: list[tuple[int, str, str, float]] = field(default_factory=list)
    unclaimed_hours: float = 24
    # (task id, name, stage, rounds so far, max rework) for review loops
    rework: list[tuple[int, str, str, int, int]] = field(default_factory=list)
    # (column, open cards, WIP limit, ready tasks waiting upstream)
    saturated: list[tuple[str, int, int, int]] = field(default_factory=list)
    # PRs merged while the task was upstream (recent)
    merged_ahead: list[AlertMerge] = field(default_factory=list)
    # (task id, name, decision columns) for cards a hand-off's author moved past them (recent)
    own_moves: list[tuple[int, str, list[str]]] = field(default_factory=list)
    # (rule key, title, why) for rules whose source decision moved on
    stale_rules: list[tuple[str, str, str]] = field(default_factory=list)
    # Mirrored projects (§17): (task id, name, from, to, tracker) for tickets the tracker moved
    # without canopy clearing it (recent) …
    uncleared_moves: list[tuple[int, str, str | None, str | None, str]] = field(
        default_factory=list
    )
    # … and (task id, ticket, to status, tracker, hours) for clearances the tracker hasn't shown
    clearances_waiting: list[tuple[int, str, str, str, float]] = field(default_factory=list)
    clearance_hours: float = 24


@dataclass
class AlertDocFlag:
    """A design-doc attention flag (computed in `app/services/doc_health.py`) — changed after
    approval, a basis link behind the doc, a gate close to its date, a shared doc made private,
    a doc that could not be opened."""

    doc_id: int
    flag: str
    severity: str
    message: str


@dataclass
class AlertFeature:
    """A live feature of the lifecycle (docs/LEARNING_SUITE.md §4.7): how long it has waited
    on a person, how long it has been in its stage against the team's usual, and the criteria
    still unmet once it is released."""

    id: int
    key: str
    title: str
    stage: str
    waiting_hours: float | None = None  # its oldest wait on a person
    waiting_check: str | None = None  # what it waits for, in canopy's words
    days_in_stage: float = 0.0
    stall_days: float | None = None  # the team's 85th percentile for the stage, if known
    unmet_criteria: int = 0  # criteria neither met nor waived while in release or learn
    sla_hours: float = 72.0  # the project's decision_sla_hours


@dataclass
class Alert:
    kind: str
    severity: str  # info | warning | error
    message: str
    entity_type: str | None = None
    entity_id: int | None = None


@dataclass
class AlertOutcome:
    """An outcome with a check date (docs/LEARNING_SUITE.md §8): when to measure the bet and
    decide its verdict."""

    id: int
    statement: str
    status: str  # OutcomeStatus
    check_at: date | None = None


# The verdicts that settle a bet: no check is due once one of them is set.
SETTLED_OUTCOMES = frozenset({"validated", "invalidated"})


def outcome_alerts(outcomes: list[AlertOutcome], today: date) -> list[Alert]:
    """`outcome_check_due`: an outcome whose check date has come while its verdict is not
    settled — measure it (current_value) and let a person decide the verdict."""
    alerts: list[Alert] = []
    for o in outcomes:
        if o.check_at is None or o.check_at > today or o.status in SETTLED_OUTCOMES:
            continue
        statement = o.statement if len(o.statement) <= 120 else o.statement[:119] + "…"
        alerts.append(Alert(
            kind="outcome_check_due",
            severity="warning",
            message=(f"Outcome '{statement}' was due for a check on {o.check_at}: measure it "
                     "and decide the verdict"),
            entity_type="outcome",
            entity_id=o.id,
        ))
    return alerts


# Blocker severities that escalate the alert from a warning to an error.
_ERROR_BLOCKER_SEVERITIES = {"high", "critical"}


def compute_alerts(
    today: date,
    tasks: list[AlertTask],
    milestones: list[AlertMilestone],
    over_allocations: list[OverAllocation],
    blockers: list[AlertBlocker] | None = None,
    register_risks: list[AlertRiskItem] | None = None,
    sprint_tasks: list[AlertSprintTask] | None = None,
    gates: list[AlertGate] | None = None,
    claims: list[AlertClaim] | None = None,
    claim_overrun_hours: float = 8,
    agent_work: AgentWorkFacts | None = None,
    doc_flags: list[AlertDocFlag] | None = None,
    features: list[AlertFeature] | None = None,
    outcomes: list[AlertOutcome] | None = None,
    outcomes_on: date | None = None,
) -> list[Alert]:
    """The project's alerts as of `today`. An outcome's check comes due by `outcomes_on`
    (the UTC date, `outcomes_service.check_day`), `today` when not given."""
    alerts: list[Alert] = []
    alerts.extend(agent_work_alerts(gates or [], claims or [], claim_overrun_hours))
    alerts.extend(feature_alerts(features or []))
    alerts.extend(outcome_alerts(outcomes or [], outcomes_on or today))
    if agent_work is not None:
        alerts.extend(agent_flow_alerts(agent_work))

    for doc_flag in doc_flags or []:
        alerts.append(
            Alert(
                kind=f"doc_{doc_flag.flag}",
                severity=doc_flag.severity,
                message=doc_flag.message,
                entity_type="doc",
                entity_id=doc_flag.doc_id,
            )
        )

    # Sprints never pin the schedule (CPM dates stay computed): surface the conflict instead.
    for st in sprint_tasks or []:
        if st.end is not None and st.sprint_end is not None and st.end > st.sprint_end:
            alerts.append(
                Alert(
                    kind="sprint_overrun",
                    severity="warning",
                    message=(
                        f"'{st.name}' is scheduled to finish {st.end}, after "
                        f"{st.sprint_name} ends ({st.sprint_end})"
                    ),
                    entity_type="task",
                    entity_id=st.task_id,
                )
            )

    for blocker in blockers or []:
        severity = "error" if blocker.severity in _ERROR_BLOCKER_SEVERITIES else "warning"
        message = f"'{blocker.task_name}' is blocked: {blocker.reason}"
        if blocker.needed_by is not None:
            message += f" (needed by {blocker.needed_by})"
        alerts.append(
            Alert(
                kind="blocked",
                severity=severity,
                message=message,
                entity_type="task",
                entity_id=blocker.task_id,
            )
        )

    for task in tasks:
        if task.deadline and task.end and task.end > task.deadline:
            alerts.append(
                Alert(
                    kind="deadline_miss",
                    severity="error",
                    message=f"'{task.name}' ends {task.end} — past its deadline {task.deadline}",
                    entity_type="task",
                    entity_id=task.id,
                )
            )
        elif not task.is_summary and task.end is None:
            alerts.append(
                Alert(
                    kind="unscheduled",
                    severity="info",
                    message=f"'{task.name}' is unscheduled",
                    entity_type="task",
                    entity_id=task.id,
                )
            )

    for milestone in milestones:
        if (
            milestone.target_date
            and milestone.target_date < today
            and milestone.status.lower() not in {"hit", "done"}
        ):
            alerts.append(
                Alert(
                    kind="milestone_overdue",
                    severity="warning",
                    message=f"Milestone '{milestone.name}' was due {milestone.target_date}",
                    entity_type="milestone",
                    entity_id=milestone.id,
                )
            )

    for over in over_allocations:
        alerts.append(
            Alert(
                kind="over_allocation",
                severity="warning",
                message=(
                    f"{over.engineer_name} is allocated {over.percent:.0f}% "
                    f"in week of {over.week}"
                ),
            )
        )

    for risk in register_risks or []:
        if risk.target_resolution_date is not None and risk.target_resolution_date < today:
            alerts.append(
                Alert(
                    kind="risk_overdue",
                    # high-exposure (>=6 of 9) overdue risks are errors, the rest warnings
                    severity="error" if risk.exposure >= 6 else "warning",
                    message=(
                        f"Risk '{risk.title}' was due to be resolved by "
                        f"{risk.target_resolution_date}"
                    ),
                    entity_type="risk",
                    entity_id=risk.id,
                )
            )

    return alerts


def agent_work_alerts(
    gates: list[AlertGate], claims: list[AlertClaim], claim_overrun_hours: float = 8
) -> list[Alert]:
    """Agent work that needs a person (§19): a parked task, a gate waiting past its reminder
    (warning) or escalation threshold (error), a session that stopped checking in, a claim
    that has run for too long."""
    alerts: list[Alert] = []
    for gate in gates:
        if gate.parked:
            alerts.append(
                Alert(
                    kind="task_parked",
                    severity="error",
                    message=(
                        f"'{gate.task_name}' is parked — {gate.title}. Retry it with guidance, "
                        "take it over, or cancel it."
                    ),
                    entity_type="task",
                    entity_id=gate.task_id,
                )
            )
            continue
        past_escalation = (
            gate.escalate_after_hours is not None and gate.age_hours >= gate.escalate_after_hours
        )
        past_reminder = (
            gate.remind_after_hours is not None and gate.age_hours >= gate.remind_after_hours
        )
        if past_escalation or past_reminder:
            alerts.append(
                Alert(
                    kind="gate_waiting",
                    severity="error" if past_escalation else "warning",
                    message=(
                        f"'{gate.task_name}' has waited {gate.age_hours:.0f} h for a person "
                        f"({gate.kind.replace('_', ' ')}): {gate.title}"
                    ),
                    entity_type="gate",
                    entity_id=gate.id,
                )
            )
    for claim in claims:
        if claim.heartbeat_age_minutes > claim.lease_minutes / 2:
            alerts.append(
                Alert(
                    kind="claim_stale",
                    severity="warning",
                    message=(
                        f"The {claim.role} session on '{claim.task_name}' last checked in "
                        f"{claim.heartbeat_age_minutes:.0f} min ago (lease {claim.lease_minutes} "
                        "min) — it may have stopped"
                    ),
                    entity_type="task",
                    entity_id=claim.task_id,
                )
            )
        if claim.active_hours > claim_overrun_hours:
            alerts.append(
                Alert(
                    kind="claim_overrun",
                    severity="warning",
                    message=(
                        f"The {claim.role} session on '{claim.task_name}' has held it for "
                        f"{claim.active_hours:.0f} h — check it is still making progress"
                    ),
                    entity_type="task",
                    entity_id=claim.task_id,
                )
            )
    return alerts


def agent_flow_alerts(facts: AgentWorkFacts) -> list[Alert]:
    """Where the agent work queue is stuck (§19): ready work nobody claims, review loops about
    to hit their cap, a review or decision column full while work waits upstream, PRs merged
    ahead of their stages, cards moved past a decision by who built them, and rules whose
    source decision moved on."""
    alerts: list[Alert] = []
    for task_id, name, role, hours in facts.unclaimed:
        if hours > facts.unclaimed_hours:
            alerts.append(Alert(
                kind="work_unclaimed", severity="warning",
                message=(f"'{name}' has been ready for {role} for {hours:.0f} h — is anything "
                         f"running {role} sessions?"),
                entity_type="task", entity_id=task_id,
            ))
    for task_id, name, stage, rounds, cap in facts.rework:
        alerts.append(Alert(
            kind="rework_loop", severity="warning",
            message=(f"'{name}' has gone back to {stage} {rounds} times — one more and canopy "
                     f"escalates it (cap {cap})"),
            entity_type="task", entity_id=task_id,
        ))
    for column, cards, limit, waiting in facts.saturated:
        alerts.append(Alert(
            kind="review_saturated", severity="warning",
            message=(f"{column} is full ({cards}/{limit}) while {waiting} task(s) wait "
                     "upstream — review capacity is the bottleneck"),
        ))
    for merge in facts.merged_ahead:
        said = []
        if merge.skipped:
            said.append(f"was merged before its {', '.join(merge.skipped)} "
                        f"stage{'s' if len(merge.skipped) > 1 else ''} ran")
        if merge.unmet:
            said.append(f"{'' if said else 'was merged '}and moved to {merge.column}, which "
                        f"asks for more: {'; '.join(merge.unmet)}")
        if said:  # else the merge skipped nothing and missed nothing
            alerts.append(Alert(
                kind="merged_ahead_of_stage", severity="warning",
                message=f"'{merge.task_name}' {', '.join(said)}",
                entity_type="task", entity_id=merge.task_id,
            ))
    for task_id, name, stages in facts.own_moves:
        alerts.append(Alert(
            kind="moved_past_decision", severity="warning",
            message=(f"'{name}' was moved past {', '.join(stages)} with no decision, by someone "
                     "who handed off work on it"),
            entity_type="task", entity_id=task_id,
        ))
    for key, title, why in facts.stale_rules:
        alerts.append(Alert(
            kind="rule_stale", severity="warning",
            message=f"Rule '{title}' ({key}) follows a decision that moved on: {why}",
            entity_type="rule",
        ))
    for task_id, name, before, after, tracker in facts.uncleared_moves:
        alerts.append(Alert(
            kind="moved_without_clearance", severity="warning",
            message=(f"'{name}' moved from {before or '(no status)'} to {after or '(no status)'} "
                     f"in {tracker} without canopy clearing it — its agent work stopped"),
            entity_type="task", entity_id=task_id,
        ))
    for task_id, ticket, to_status, tracker, hours in facts.clearances_waiting:
        if hours > facts.clearance_hours:
            alerts.append(Alert(
                kind="clearance_waiting", severity="warning",
                message=(f"canopy cleared {ticket} to move to {to_status} {hours:.0f} h ago, but "
                         f"{tracker} still doesn't show it — move it there"),
                entity_type="task", entity_id=task_id,
            ))
    return alerts


def feature_alerts(features: list[AlertFeature]) -> list[Alert]:
    """The lifecycle's three alerts (§4.7): a feature waiting on a person past the project's
    decision SLA, one in a stage beyond the team's 85th percentile for it (once five features
    have left that stage), and criteria still unmet at release."""
    alerts: list[Alert] = []
    for f in features:
        if f.waiting_hours is not None and f.waiting_hours >= f.sla_hours:
            alerts.append(Alert(
                kind="feature_waiting",
                severity="warning",
                message=(
                    f"{f.key} '{f.title}' has waited {f.waiting_hours:.0f} h on a person "
                    f"({f.waiting_check or 'a decision'}), past the project's "
                    f"{f.sla_hours:.0f} h"
                ),
                entity_type="feature",
                entity_id=f.id,
            ))
        if f.stall_days is not None and f.days_in_stage > f.stall_days:
            alerts.append(Alert(
                kind="feature_stalled",
                severity="warning",
                message=(
                    f"{f.key} '{f.title}' has been in {f.stage} for {f.days_in_stage:.0f} days; "
                    f"the team's features usually leave it within {f.stall_days:.0f}"
                ),
                entity_type="feature",
                entity_id=f.id,
            ))
        if f.unmet_criteria > 0:
            alerts.append(Alert(
                kind="criteria_unmet_at_release",
                severity="error",
                message=(
                    f"{f.key} '{f.title}' is in {f.stage} with {f.unmet_criteria} acceptance "
                    f"criteri{'on' if f.unmet_criteria == 1 else 'a'} neither met nor waived"
                ),
                entity_type="feature",
                entity_id=f.id,
            ))
    return alerts
