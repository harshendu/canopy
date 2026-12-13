"""The feature lifecycle's measures — docs/LEARNING_SUITE.md §8, pure.

What a team's features did in a window, from their moves and the approvals they waited for:

* **stages** — the days a feature spent in each stage it left in the window (P50, P85), time
  paused there left out (`lifecycle.stays`), and the live features in each stage now;
* **waits** — the approvals a person answered in the window, from asked to answered: a feature's
  documents (`review_requested_at` to `approved_at`, the latest request) by lifecycle stage,
  and the gates on its stories' tasks by kind; and the live features waiting on a person now.
  A one-way decision keeps no time of its decision, so it counts only as a wait open now;
* **rework** — the features reopened in the window (by the stages they went from and to), and
  the stories sent back: a failed review (review to build) or a failed QA report (verify to
  build) on a story's task;
* **waivers** — the exit checks waived (or gone on past, at medium) when a feature moved, by
  check;
* **trend** — the live features (active or paused) in each stage at the end of each week.

Team-level only: the answer counts features and their stays, never names a person (a project,
an initiative or a team asks for it). Thin data says so (`sufficient` false, with the reason)
rather than fake a percentile. The database side is `lifecycle_metrics_service`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from statistics import median
from typing import Any

from app.models.base import FeatureMove, FeatureState, Verdict
from app.services import lifecycle
from app.services.agent_flow import p85

# The stays a stage needs before it reports a median, and an 85th percentile (the stalled
# alert's minimum, `lifecycle.STALL_MIN_FEATURES`).
P50_MIN = 3
P85_MIN = lifecycle.STALL_MIN_FEATURES
WEEKS_DEFAULT = 12
WEEKS_MAX = 52
_LIVE = (FeatureState.active.value, FeatureState.paused.value)


@dataclass
class MetricMove:
    """A feature's move, as its stage event records it."""

    feature_id: int
    at: datetime
    move: str  # FeatureMove
    from_stage: str | None
    to_stage: str
    from_state: str | None = None
    to_state: str | None = None
    waived: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class Approval:
    """One approval a feature asked a person for: a document's (by the lifecycle stage its kind
    belongs to) or a gate's (by its kind), with when it was asked and answered."""

    kind: str  # doc_approval | a gate kind
    stage: str | None  # the lifecycle stage a document approval belongs to
    asked_at: datetime
    answered_at: datetime | None


@dataclass
class StoryVerdict:
    """A review or QA report on a story's task, as the rework count reads it."""

    task_id: int
    kind: str  # review | qa_report
    verdict: str | None
    at: datetime


@dataclass
class FeatureNow:
    id: int
    stage: str
    state: str
    created_at: datetime
    waiting_hours: float | None = None  # its oldest wait on a person now, if it waits


@dataclass
class MetricsInputs:
    features: Sequence[FeatureNow] = ()
    moves: Sequence[MetricMove] = ()
    approvals: Sequence[Approval] = ()
    verdicts: Sequence[StoryVerdict] = ()
    story_task_ids: Sequence[int] = ()


def _hours(start: datetime, end: datetime) -> float:
    return max(0.0, (end - start).total_seconds() / 3600)


def _round(value: float | None, places: int = 1) -> float | None:
    return round(value, places) if value is not None else None


def _stages(inputs: MetricsInputs, since: datetime) -> list[dict[str, Any]]:
    moves = [lifecycle.StageMove(m.feature_id, m.at, m.from_stage, m.to_stage, m.from_state,
                                 m.to_state) for m in inputs.moves]
    by_stage: dict[str, list[float]] = {}
    for stay in lifecycle.stays(moves):
        if stay.left >= since:
            by_stage.setdefault(stay.stage, []).append(stay.days)
    now_counts: dict[str, int] = {}
    for f in inputs.features:
        if f.state in _LIVE:
            now_counts[f.stage] = now_counts.get(f.stage, 0) + 1
    out = []
    for stage in lifecycle.STAGES:
        days = by_stage.get(stage, [])
        out.append({
            "stage": stage, "left": len(days),
            "p50_days": _round(median(days)) if len(days) >= P50_MIN else None,
            "p85_days": p85(days) if len(days) >= P85_MIN else None,
            "now": now_counts.get(stage, 0),
        })
    return out


def _waits(inputs: MetricsInputs, since: datetime) -> dict[str, Any]:
    groups: dict[tuple[str, str | None], list[float]] = {}
    for a in inputs.approvals:
        if a.answered_at is None or a.answered_at < since or a.answered_at < a.asked_at:
            continue
        groups.setdefault((a.kind, a.stage), []).append(_hours(a.asked_at, a.answered_at))
    order = {stage: i for i, stage in enumerate(lifecycle.STAGES)}
    rows: list[dict[str, Any]] = [
        {"kind": kind, "stage": stage, "answered": len(hours),
         "median_hours": _round(median(hours)), "p85_hours": p85(hours)}
        for (kind, stage), hours in groups.items()
    ]
    rows.sort(key=lambda r: (r["kind"] != "doc_approval", order.get(r["stage"] or "", 99),
                             r["kind"]))
    open_waits = [f.waiting_hours for f in inputs.features
                  if f.state == FeatureState.active.value and f.waiting_hours is not None]
    return {
        "by_kind": rows,
        "answered": sum(r["answered"] for r in rows),
        "open_now": len(open_waits),
        "oldest_open_hours": _round(max(open_waits)) if open_waits else None,
    }


def _rework(inputs: MetricsInputs, since: datetime) -> dict[str, Any]:
    pairs: dict[tuple[str, str], int] = {}
    reopened: set[int] = set()
    for m in inputs.moves:
        if m.move != FeatureMove.reopened.value or m.at < since or m.from_stage is None:
            continue
        pairs[(m.from_stage, m.to_stage)] = pairs.get((m.from_stage, m.to_stage), 0) + 1
        reopened.add(m.feature_id)
    touched = {f.id for f in inputs.features}
    stories = set(inputs.story_task_ids)
    failed_reviews = [v for v in inputs.verdicts if v.at >= since and v.kind == "review"
                      and v.verdict == Verdict.failed.value and v.task_id in stories]
    failed_qa = [v for v in inputs.verdicts if v.at >= since and v.kind == "qa_report"
                 and v.verdict == Verdict.failed.value and v.task_id in stories]
    sent_back = {v.task_id for v in failed_reviews} | {v.task_id for v in failed_qa}
    worked = {v.task_id for v in inputs.verdicts if v.at >= since and v.task_id in stories}
    return {
        "features_reopened": len(reopened),
        "features_reopened_share": _round(len(reopened) / len(touched), 2) if touched else None,
        "reopens": [{"from_stage": a, "to_stage": b, "count": n}
                    for (a, b), n in sorted(pairs.items(), key=lambda kv: (-kv[1], kv[0]))],
        "reviews_failed": len(failed_reviews),
        "qa_failed": len(failed_qa),
        "stories_sent_back": len(sent_back),
        "stories_sent_back_share": _round(len(sent_back) / len(worked), 2) if worked else None,
    }


def _waivers(inputs: MetricsInputs, since: datetime) -> dict[str, Any]:
    counts: dict[tuple[str, str | None], dict[str, int]] = {}
    for m in inputs.moves:
        if m.at < since:
            continue
        for item in m.waived or []:
            if not isinstance(item, dict) or not item.get("check"):
                continue
            key = (str(item["check"]), str(item.get("stage")) if item.get("stage") else None)
            kind = "go_on" if item.get("kind") == "go_on" else "waiver"
            row = counts.setdefault(key, {"waiver": 0, "go_on": 0})
            row[kind] += 1
    rows: list[dict[str, Any]] = [{"check": check, "label": lifecycle.CHECKS_BY_KEY[check].label
             if check in lifecycle.CHECKS_BY_KEY else check,
             "stage": stage, "waived": n["waiver"], "went_on": n["go_on"]}
            for (check, stage), n in counts.items()]
    rows.sort(key=lambda r: (-(r["waived"] + r["went_on"]), r["check"]))
    return {"total": sum(r["waived"] + r["went_on"] for r in rows), "by_check": rows}


def _trend(inputs: MetricsInputs, now: datetime, weeks: int) -> list[dict[str, Any]]:
    """The live features by stage at the end of each of the last `weeks` weeks (the last one
    ending now)."""
    by_feature: dict[int, list[MetricMove]] = {}
    for m in inputs.moves:
        by_feature.setdefault(m.feature_id, []).append(m)
    for rows in by_feature.values():
        rows.sort(key=lambda m: m.at)
    created = {f.id: f.created_at for f in inputs.features}
    out = []
    for back in range(weeks - 1, -1, -1):
        end = now - timedelta(weeks=back)
        counts = dict.fromkeys(lifecycle.STAGES, 0)
        for fid in created.keys() | by_feature.keys():
            stage: str | None = None
            state: str | None = None
            for m in by_feature.get(fid, []):
                if m.at > end:
                    break
                stage, state = m.to_stage, m.to_state or state
            if stage is None:
                born = created.get(fid)
                if born is None or born > end:
                    continue
                stage, state = lifecycle.STAGES[0], FeatureState.active.value
            if (state or FeatureState.active.value) in _LIVE and stage in counts:
                counts[stage] += 1
        out.append({"week_ending": end.date().isoformat(), "by_stage": counts})
    return out


def compute(inputs: MetricsInputs, now: datetime, weeks: int = WEEKS_DEFAULT) -> dict[str, Any]:
    """The measures of the features in `inputs` over the last `weeks` weeks."""
    weeks = max(1, min(int(weeks), WEEKS_MAX))
    since = now - timedelta(weeks=weeks)
    stages = _stages(inputs, since)
    states = {s.value: 0 for s in FeatureState}
    for f in inputs.features:
        states[f.state] = states.get(f.state, 0) + 1
    sufficient = any(s["left"] >= P85_MIN for s in stages)
    reason = None
    if not inputs.features:
        reason = "No features in this scope yet."
    elif not sufficient:
        reason = (f"No stage has had {P85_MIN} features leave it in the last {weeks} weeks: "
                  "the times per stage are thin.")
    return {
        "weeks": weeks,
        "since": since,
        "features": {"total": len(inputs.features), **states},
        "stages": stages,
        "waits": _waits(inputs, since),
        "rework": _rework(inputs, since),
        "waivers": _waivers(inputs, since),
        "trend": _trend(inputs, now, weeks),
        "sufficient": sufficient,
        "reason": reason,
    }
