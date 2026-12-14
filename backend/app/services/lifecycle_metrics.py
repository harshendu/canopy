"""The feature lifecycle's measures — docs/LEARNING_SUITE.md §8, pure.

What a team's features did in a window, from their moves and the approvals they waited for:

* **stages** — the days a feature spent in each stage it left in the window (P50 once three
  distinct features left it, P85 once five), time paused there left out (`lifecycle.stays`),
  and the live features in each stage now;
* **waits** — the approvals a person answered in the window, from asked to answered: a feature's
  documents (from the request its approval answered, `answered_request_at`, to `approved_at`)
  by lifecycle stage, and the gates on its stories' tasks by kind (a gate withdrawn or taken
  over answered nothing); over all of them and by kind, a median from three answers and a P85
  from five; and the live features waiting on a person now, as their alert counts them. A
  one-way decision keeps no time of its decision, so it counts only as a wait open now;
* **rework** — the features reopened in the window (by the stages they went from and to), and
  the stories sent back: a failed review (review to build) or a failed QA report (verify to
  build) on a story's task;
* **waivers** — the exit checks waived (or gone on past, at medium) when a feature moved, by
  check;
* **trend** — the live features (active or paused) in each stage at the end of each ISO week
  (Sunday, UTC), the current week up to now.

Team-level only: the answer counts features and their stays, never names a person (a project,
an initiative or a team asks for it). Thin data says so (`sufficient` false, with the reason)
rather than fake a percentile. The database side is `lifecycle_metrics_service`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from statistics import median
from typing import Any

from app.models.base import FeatureMove, FeatureState, Verdict
from app.services import lifecycle
from app.services.agent_flow import p85

# The distinct features a stage needs to have left it before it reports a median, and an 85th
# percentile (the stalled alert's minimum, `lifecycle.STALL_MIN_FEATURES`); the waits need as
# many answers.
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


def _percentiles(values: list[float], enough_for_p50: bool, enough_for_p85: bool,
                 ) -> tuple[float | None, float | None]:
    """A median and an 85th percentile, each only with enough behind it (thin data says so)."""
    return (_round(median(values)) if values and enough_for_p50 else None,
            p85(values) if values and enough_for_p85 else None)


def _stages(inputs: MetricsInputs, since: datetime) -> list[dict[str, Any]]:
    moves = [lifecycle.StageMove(m.feature_id, m.at, m.from_stage, m.to_stage, m.from_state,
                                 m.to_state) for m in inputs.moves]
    by_stage: dict[str, list[lifecycle.Stay]] = {}
    for stay in lifecycle.stays(moves):
        if stay.left >= since:
            by_stage.setdefault(stay.stage, []).append(stay)
    now_counts: dict[str, int] = {}
    for f in inputs.features:
        if f.state in _LIVE:
            now_counts[f.stage] = now_counts.get(f.stage, 0) + 1
    out = []
    for stage in lifecycle.STAGES:
        left = by_stage.get(stage, [])
        features = lifecycle.features_among(left)
        p50_days, p85_days = _percentiles([stay.days for stay in left], features >= P50_MIN,
                                          features >= P85_MIN)
        out.append({
            "stage": stage, "left": len(left), "features_left": features,
            "p50_days": p50_days, "p85_days": p85_days, "now": now_counts.get(stage, 0),
        })
    return out


def _waits(inputs: MetricsInputs, since: datetime) -> dict[str, Any]:
    groups: dict[tuple[str, str | None], list[float]] = {}
    for a in inputs.approvals:
        if a.answered_at is None or a.answered_at < since or a.answered_at < a.asked_at:
            continue
        groups.setdefault((a.kind, a.stage), []).append(_hours(a.asked_at, a.answered_at))
    order = {stage: i for i, stage in enumerate(lifecycle.STAGES)}
    rows: list[dict[str, Any]] = []
    for (kind, stage), hours in groups.items():
        median_hours, p85_hours = _percentiles(hours, len(hours) >= P50_MIN,
                                               len(hours) >= P85_MIN)
        rows.append({"kind": kind, "stage": stage, "answered": len(hours),
                     "median_hours": median_hours, "p85_hours": p85_hours})
    rows.sort(key=lambda r: (r["kind"] != "doc_approval", order.get(r["stage"] or "", 99),
                             r["kind"]))
    open_waits = [f.waiting_hours for f in inputs.features
                  if f.state == FeatureState.active.value and f.waiting_hours is not None]
    every = [h for hours in groups.values() for h in hours]
    median_all, p85_all = _percentiles(every, len(every) >= P50_MIN, len(every) >= P85_MIN)
    return {
        "by_kind": rows,
        "answered": len(every),
        "median_hours": median_all,
        "p85_hours": p85_all,
        "open_now": len(open_waits),
        "oldest_open_hours": _round(max(open_waits)) if open_waits else None,
    }


def _live_in_window(inputs: MetricsInputs, since: datetime) -> set[int]:
    """The features that were live at some point in the window: they moved in it (a creation,
    a move, a close) or are active or paused now. A feature closed before the window is not."""
    out = {m.feature_id for m in inputs.moves if m.at >= since}
    out |= {f.id for f in inputs.features if f.state in _LIVE}
    return out


def _rework(inputs: MetricsInputs, since: datetime) -> dict[str, Any]:
    pairs: dict[tuple[str, str], int] = {}
    reopened: set[int] = set()
    for m in inputs.moves:
        if m.move != FeatureMove.reopened.value or m.at < since or m.from_stage is None:
            continue
        pairs[(m.from_stage, m.to_stage)] = pairs.get((m.from_stage, m.to_stage), 0) + 1
        reopened.add(m.feature_id)
    touched = _live_in_window(inputs, since) | reopened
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


def week_ends(now: datetime, weeks: int) -> list[tuple[date, datetime]]:
    """The last `weeks` ISO weeks (Monday to Sunday, UTC), oldest first: each week's Sunday and
    the moment its count is taken — the week's last instant, and now for the current week (as
    `forecast.weekly_throughput` and the burndown count weeks)."""
    monday = datetime.combine(now.date() - timedelta(days=now.weekday()), datetime.min.time())
    out: list[tuple[date, datetime]] = []
    for back in range(weeks - 1, -1, -1):
        start = monday - timedelta(weeks=back)
        sunday = (start + timedelta(days=6)).date()
        cut = now if back == 0 else start + timedelta(weeks=1) - timedelta(microseconds=1)
        out.append((sunday, cut))
    return out


def _trend(inputs: MetricsInputs, now: datetime, weeks: int) -> list[dict[str, Any]]:
    """The live features by stage at the end of each of the last `weeks` ISO weeks (the current
    one up to now)."""
    by_feature: dict[int, list[MetricMove]] = {}
    for m in inputs.moves:
        by_feature.setdefault(m.feature_id, []).append(m)
    for rows in by_feature.values():
        rows.sort(key=lambda m: m.at)
    created = {f.id: f.created_at for f in inputs.features}
    out = []
    for sunday, end in week_ends(now, weeks):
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
        out.append({"week_ending": sunday.isoformat(), "partial": end == now,
                    "by_stage": counts})
    return out


def compute(inputs: MetricsInputs, now: datetime, weeks: int = WEEKS_DEFAULT) -> dict[str, Any]:
    """The measures of the features in `inputs` over the last `weeks` weeks."""
    weeks = max(1, min(int(weeks), WEEKS_MAX))
    since = now - timedelta(weeks=weeks)
    stages = _stages(inputs, since)
    states = {s.value: 0 for s in FeatureState}
    for f in inputs.features:
        states[f.state] = states.get(f.state, 0) + 1
    sufficient = any(s["features_left"] >= P85_MIN for s in stages)
    reason = None
    if not inputs.features:
        reason = "No features in this scope yet."
    elif not sufficient:
        reason = (f"No stage has had {P85_MIN} different features leave it in the last {weeks} "
                  "weeks: the times per stage are thin.")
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
