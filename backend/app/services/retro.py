"""Retrospective generation (pure, unit-testable).

Seeds a project retrospective's body from already-aggregated project state — completed
milestones, schedule variance, open drift, and ADR churn — as markdown. The endpoint
gathers the numbers from the DB; this module just renders them, so it stays pure.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass
class RetroInputs:
    project_name: str
    generated_on: date
    completed_milestones: list[str] = field(default_factory=list)  # "Name (date)"
    total_tasks: int = 0
    completed_tasks: int = 0
    drifted_tasks: int = 0  # tasks whose end moved off baseline (schedule variance)
    open_drift_events: int = 0
    adr_total: int = 0
    adr_accepted: int = 0
    adr_superseded: int = 0
    outcomes: list[str] = field(default_factory=list)  # "statement — current/target unit (status)"
    # Agent work in the retro's window (Phase 4: gate latency, rework, parking — see
    # `agent_work_lines`); empty when no agent worked on the project.
    agent_work: list[str] = field(default_factory=list)
    # The feature lifecycle in the retro's window (docs/LEARNING_SUITE.md §8, see
    # `lifecycle_lines`); empty when the project has no features or the lifecycle is off.
    lifecycle: list[str] = field(default_factory=list)
    # design docs that moved on after they were approved: "Title (approved r12, now r14)" (§V9)
    docs_changed_after_approval: list[str] = field(default_factory=list)


_GATE_WORDS = {
    "plan_approval": "plan approvals", "handoff_approval": "hand-off approvals",
    "signoff": "sign-offs", "question": "questions", "escalation": "escalations",
}


def _pct(value: object) -> str:
    return f"{round(float(value) * 100)}%" if isinstance(value, int | float) else "—"


def _hours(value: object) -> str:
    if not isinstance(value, int | float):
        return "—"
    return f"{round(value / 24)} d" if value >= 48 else f"{round(float(value), 1)} h"


def agent_work_lines(
    flow: dict[str, object], uncleared_moves: int = 0, profile_waivers: int = 0
) -> list[str]:
    """The retro's agent-work section from the project's agent-flow numbers (pure): how long
    people took to decide, what came back, what parked, which gates look like they aren't
    protecting anything, and the runs waived below a development profile's floor. Empty when
    no session worked on the project."""
    claims = flow.get("claims") if isinstance(flow.get("claims"), dict) else {}
    wait = flow.get("human_wait") if isinstance(flow.get("human_wait"), dict) else {}
    assert isinstance(claims, dict) and isinstance(wait, dict)
    finished = int(claims.get("finished") or 0)
    by_kind = wait.get("by_kind") if isinstance(wait.get("by_kind"), dict) else {}
    assert isinstance(by_kind, dict)
    waived = (
        [f"Runs below a development profile's floor, waived in the session: {profile_waivers}."]
        if profile_waivers else []
    )
    if not finished and not by_kind:
        return waived
    lines = [f"{finished} agent session(s) finished; {flow.get('agent_tasks_done', 0)} "
             f"agent-worked task(s) reached done ({_pct(flow.get('unassisted_share'))} needed "
             "no person but the sign-off)."]
    if by_kind:
        waits = ", ".join(
            f"{_GATE_WORDS.get(str(k), str(k))} {_hours(v.get('median_hours'))}"
            for k, v in sorted(by_kind.items()) if isinstance(v, dict))
        lines.append(f"Median time for a person to decide: {waits}.")
    first = flow.get("first_pass") if isinstance(flow.get("first_pass"), dict) else {}
    assert isinstance(first, dict)
    lines.append(f"First-pass acceptance: reviews {_pct(first.get('reviews'))}, plans and "
                 f"sign-offs {_pct(first.get('approvals'))}.")
    rework = flow.get("rework") if isinstance(flow.get("rework"), dict) else {}
    assert isinstance(rework, dict)
    lines.append(f"Rework: {_pct(rework.get('tasks_returned_share'))} of worked tasks went back "
                 "at least once.")
    queue = flow.get("queue") if isinstance(flow.get("queue"), dict) else {}
    assert isinstance(queue, dict)
    if queue.get("parked"):
        lines.append(f"Parked: {queue.get('parked')} task(s) used up their attempts.")
    if uncleared_moves:
        lines.append(f"Moved in the tracker without canopy's clearance: {uncleared_moves}.")
    lines += waived
    if isinstance(flow.get("cost_per_task_usd"), int | float):
        lines.append(f"Cost per completed task: ${flow.get('cost_per_task_usd')}.")
    for exp in flow.get("gates_as_experiments") or []:  # type: ignore[attr-defined]
        if not isinstance(exp, dict):
            continue
        rate, decided = exp.get("approval_rate"), int(exp.get("decided") or 0)
        if isinstance(rate, int | float) and rate >= 0.9 and decided >= 5:
            lines.append(
                f"{_GATE_WORDS.get(str(exp.get('kind')), str(exp.get('kind'))).capitalize()} "
                f"were approved {_pct(rate)} of the time in a median "
                f"{_hours(exp.get('median_hours'))} — a candidate to relax (Agents view → "
                "Graduated autonomy).")
    if not flow.get("sufficient") and flow.get("reason"):
        lines.append(f"_Thin data: {flow.get('reason')}._")
    return lines


_WAIT_WORDS = {"doc_approval": "document approvals", **_GATE_WORDS}


def _days(value: object) -> str:
    return f"{float(value):g} d" if isinstance(value, int | float) else "—"


def lifecycle_lines(
    metrics: dict[str, object], closed: list[str] | None = None,
    abandoned: list[str] | None = None,
) -> list[str]:
    """The retro's feature-lifecycle section from the project's lifecycle measures (pure,
    `lifecycle_metrics.compute`): the features closed and abandoned in the window, the days
    per stage, the waits on people, the rework and the checks waived. Team-level: it names
    features and checks, never a person. Empty when the project has no features."""
    counts = metrics.get("features") if isinstance(metrics.get("features"), dict) else {}
    assert isinstance(counts, dict)
    if not counts.get("total"):
        return []
    weeks = metrics.get("weeks")
    lines = [f"{counts.get('total')} feature(s): {counts.get('active', 0)} active, "
             f"{counts.get('paused', 0)} paused, {counts.get('closed', 0)} closed, "
             f"{counts.get('abandoned', 0)} abandoned."]
    if closed:
        lines.append(f"Closed in the last {weeks} weeks: {'; '.join(closed)}.")
    if abandoned:
        lines.append(f"Abandoned in the last {weeks} weeks: {'; '.join(abandoned)}.")
    raw = metrics.get("stages")
    stages = [s for s in raw if isinstance(s, dict)] if isinstance(raw, list) else []
    timed = [s for s in stages if s.get("p50_days") is not None]
    if timed:
        lines.append("Days in a stage (median / 85th percentile): " + ", ".join(
            f"{s['stage']} {_days(s['p50_days'])} / {_days(s.get('p85_days'))}"
            for s in timed) + ".")
    waits = metrics.get("waits") if isinstance(metrics.get("waits"), dict) else {}
    assert isinstance(waits, dict)
    rows = [r for r in waits.get("by_kind") or [] if isinstance(r, dict)]
    if rows:
        lines.append("Waits on people, asked to answered (median): " + ", ".join(
            f"{_WAIT_WORDS.get(str(r['kind']), str(r['kind']))}"
            f"{' (' + str(r['stage']) + ')' if r.get('stage') else ''} "
            f"{_hours(r.get('median_hours'))} ({r.get('answered')} answered)" for r in rows) + ".")
    if waits.get("open_now"):
        lines.append(f"Waiting on a person now: {waits.get('open_now')} feature(s), the oldest "
                     f"{_hours(waits.get('oldest_open_hours'))}.")
    rework = metrics.get("rework") if isinstance(metrics.get("rework"), dict) else {}
    assert isinstance(rework, dict)
    reopens = [r for r in rework.get("reopens") or [] if isinstance(r, dict)]
    if reopens:
        lines.append(f"Reopened: {rework.get('features_reopened')} feature(s) (" + ", ".join(
            f"{r['from_stage']} → {r['to_stage']}: {r['count']}" for r in reopens) + ").")
    if rework.get("stories_sent_back"):
        lines.append(f"Stories sent back: {rework.get('stories_sent_back')} "
                     f"({rework.get('reviews_failed', 0)} failed review(s), "
                     f"{rework.get('qa_failed', 0)} failed QA report(s)).")
    waivers = metrics.get("waivers") if isinstance(metrics.get("waivers"), dict) else {}
    assert isinstance(waivers, dict)
    checks = [r for r in waivers.get("by_check") or [] if isinstance(r, dict)][:5]
    if checks:
        lines.append("Checks waived or gone on past: " + ", ".join(
            f"{r['label']} ({int(r.get('waived') or 0) + int(r.get('went_on') or 0)})"
            for r in checks) + ".")
    if not metrics.get("sufficient") and metrics.get("reason"):
        lines.append(f"_Thin data: {metrics.get('reason')}_")
    return lines


def _churn_pct(superseded: int, total: int) -> int:
    return round(100 * superseded / total) if total else 0


def generate_project_retro(inputs: RetroInputs) -> str:
    pct_done = round(100 * inputs.completed_tasks / inputs.total_tasks) if inputs.total_tasks else 0
    milestones = (
        "\n".join(f"- {m}" for m in inputs.completed_milestones)
        if inputs.completed_milestones
        else "- _No milestones marked complete._"
    )
    churn = _churn_pct(inputs.adr_superseded, inputs.adr_total)
    outcomes = (
        "\n".join(f"- {o}" for o in inputs.outcomes)
        if inputs.outcomes
        else "- _No outcomes defined — what bet was this project? (outcomes over output)_"
    )
    lines = [
        f"# Retrospective — {inputs.project_name}",
        f"_Generated {inputs.generated_on.isoformat()}._",
        "",
        "## Outcomes — did the bet pay off?",
        outcomes,
        "",
        "## Summary",
        f"{inputs.completed_tasks}/{inputs.total_tasks} tasks complete ({pct_done}%). "
        f"{inputs.open_drift_events} open drift event(s); ADR churn {churn}% "
        f"({inputs.adr_superseded}/{inputs.adr_total} superseded).",
        "",
        "## What shipped",
        milestones,
        "",
        *(
            ["## Agent work", *(f"- {line}" for line in inputs.agent_work),
             "- _Which gate or rule should change? Decide it here, change it in canopy._", ""]
            if inputs.agent_work else []
        ),
        *(
            ["## Feature lifecycle", *(f"- {line}" for line in inputs.lifecycle),
             "- _Which stage held features longest, and which check do we keep waiving? "
             "Decide it here._", ""]
            if inputs.lifecycle else []
        ),
        "## Schedule variance",
        f"- {inputs.drifted_tasks} task(s) ended off their baseline.",
        "",
        "## Architecture health",
        f"- Open drift events: {inputs.open_drift_events}.",
        f"- Decisions: {inputs.adr_accepted} accepted, {inputs.adr_superseded} superseded "
        f"of {inputs.adr_total} total (churn {churn}%).",
        "",
        "## Design docs that changed after approval",
        *(
            [f"- {d}" for d in inputs.docs_changed_after_approval]
            if inputs.docs_changed_after_approval
            else ["- _None — every approved design doc still matches what was signed off._"]
        ),
        "",
        "## What went well",
        "- _Add notes…_",
        "",
        "## What to improve",
        "- _Add notes…_",
        "",
        "## Action items",
        "- _Use the follow-up actions to mint tasks or propose ADRs._",
    ]
    return "\n".join(lines)
