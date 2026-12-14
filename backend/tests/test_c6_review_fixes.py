"""C6's review, fixed (docs/LEARNING_SUITE.md §16.16): the reviewers' repros, each named for its
finding, and the tests the fixes added. A repro adapted from the reviewer's says how and why."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from app.models.base import GateStatus, SuiteMode, utcnow
from app.models.gate import Gate
from app.models.learning import DevProfile
from app.models.project import Task
from app.models.spec import Spec
from app.services import (
    design_docs,
    gates,
    learning_suite,
    lifecycle,
    lifecycle_metrics,
    lifecycle_metrics_service,
    lifecycle_service,
)
from app.services.lifecycle_metrics import Approval, FeatureNow, MetricMove, MetricsInputs
from tests.test_lifecycle_service import _at, _feature, _prd_in_review, _world


async def _feature_task(session: Any, w: dict[str, Any]) -> tuple[Any, Task]:
    feature = await _feature(session, w, no_outcome=True)
    spec = Spec(project_id=w["project"].id or 0, title="Refunds", problem="Slow",
                feature_id=feature.id)
    session.add(spec)
    await session.flush()
    task = Task(project_id=w["project"].id or 0, name="Refund API", spec_id=spec.id)
    session.add(task)
    await session.flush()
    return feature, task



# --------------------------------------------------------------------------- #
# A1: a gate withdrawn or closed by canopy counts as a person's answer
# --------------------------------------------------------------------------- #


async def test_a1_a_withdrawn_gate_is_not_a_wait_answered(db_session: Any) -> None:
    """Plan approvals a person answered after 8, 10 and 12 hours, and one canopy closed a
    minute after it opened (the task was undelegated). Only the first three are waits on a
    person answered; counting the fourth moves the median from 10 to 9. Adapted from the
    reviewer's repro, which had one answer: a median now needs three (A6)."""
    w = await _world(db_session)
    _feature_row, task = await _feature_task(db_session, w)
    now = utcnow()
    for hours in (8, 10, 12):
        answered = Gate(task_id=task.id or 0, project_id=w["project"].id or 0,
                        kind="plan_approval", origin="checkpoint", title="Plan",
                        status=GateStatus.approved.value, decision="approve",
                        decided_at=now - timedelta(hours=1))
        answered.created_at = now - timedelta(hours=1 + hours)
        db_session.add(answered)
    withdrawn = Gate(task_id=task.id or 0, project_id=w["project"].id or 0,
                     kind="plan_approval", origin="checkpoint", title="Plan again")
    db_session.add(withdrawn)
    await db_session.flush()
    withdrawn.created_at = utcnow() - timedelta(minutes=1)
    # canopy closes the open gate: the task left the queue (no person answered it).
    assert await gates.close_open_gates(db_session, task, reason="undelegated") == 1
    await db_session.flush()
    assert withdrawn.status == GateStatus.cancelled.value

    out = await lifecycle_metrics_service.metrics_for(db_session, "project",
                                                      w["project"].id or 0, 12)
    [row] = [r for r in out["waits"]["by_kind"] if r["kind"] == "plan_approval"]
    assert (row["answered"], row["median_hours"]) == (3, 10.0), row
    assert (out["waits"]["answered"], out["waits"]["median_hours"]) == (3, 10.0)


# --------------------------------------------------------------------------- #
# A2: connected, the measures' waits ignore the feature's development profile
# --------------------------------------------------------------------------- #


async def test_a2_connected_the_open_waits_read_the_features_profile(db_session: Any) -> None:
    """Connected, the feature's profile runs requirements at light: its PRD's approval is not
    asked, so the board, the alerts and the workspace context say it waits on no one. The
    measures load the feature without its profile (`with_profiles=False`) and count it as a
    feature waiting on a person now."""
    w = await _world(db_session)
    await learning_suite.set_mode(db_session, SuiteMode.connected, w["admin"])
    feature = await _feature(db_session, w, no_outcome=True)
    await _at(db_session, feature, "requirements")
    await _prd_in_review(db_session, w, feature, asked_days_ago=5)
    db_session.add(DevProfile(scope_level="feature", scope_id=feature.id or 0,
                              stages={"requirements": "light"}))
    await db_session.flush()
    pid = w["project"].id or 0

    [card] = await lifecycle_service.list_cards(db_session, [pid])
    assert card["waiting"] is None  # canopy: nobody is asked
    counts = await lifecycle_service.stage_counts(db_session, [pid])
    assert counts[pid]["waiting_on_person"] == 0

    out = await lifecycle_metrics_service.metrics_for(db_session, "project", pid, 12)
    assert (out["waits"]["open_now"], out["waits"]["oldest_open_hours"]) == (0, None), \
        out["waits"]


# --------------------------------------------------------------------------- #
# A5: a document approved again without a new request reads as a wait from the old request
# --------------------------------------------------------------------------- #


async def test_a5_an_approval_with_no_request_is_not_a_wait(db_session: Any) -> None:
    """The PRD's review was asked 40 days ago and approved a day later (a 24 h wait). Today a
    planner approves its next version straight away, with no review asked (`approve` works
    from any status). canopy still holds the 40-day-old request, so the measures report one
    approval answered after 40 days (960 h) — a wait on a person that never happened — and the
    real 24 h wait is gone."""
    w = await _world(db_session)
    feature = await _feature(db_session, w, no_outcome=True)
    await _at(db_session, feature, "requirements")
    doc = await _prd_in_review(db_session, w, feature, asked_days_ago=40)
    await design_docs.approve(db_session, w["architect"], doc)
    doc.approved_at = utcnow() - timedelta(days=39)  # dated, as the tests date moves
    await db_session.flush()
    # Today: the next version, approved directly — nobody was asked to review it.
    await design_docs.approve(db_session, w["architect"], doc, version="v2")
    await db_session.flush()
    assert doc.review_requested_at is not None
    assert doc.approved_at - doc.review_requested_at > timedelta(days=39)

    out = await lifecycle_metrics_service.metrics_for(db_session, "project",
                                                      w["project"].id or 0, 12)
    rows = [r for r in out["waits"]["by_kind"] if r["kind"] == "doc_approval"]
    assert not rows or rows[0]["median_hours"] <= 24.0, rows


# --------------------------------------------------------------------------- #
# A6: the waits' percentiles come from one answer (a faked percentile)
# --------------------------------------------------------------------------- #


def test_a6_the_waits_need_enough_answers_for_a_percentile() -> None:
    """The stages report a median from 3 stays and an 85th percentile from 5, and the module
    says thin data is said rather than faked. The waits report an 85th percentile from a
    single answer."""
    now = datetime(2026, 6, 30, 12, 0)
    out = lifecycle_metrics.compute(MetricsInputs(approvals=[
        Approval("signoff", None, now - timedelta(hours=30), now - timedelta(hours=1))]), now)
    [row] = out["waits"]["by_kind"]
    assert row["answered"] == 1
    assert row["p85_hours"] is None, row


# --------------------------------------------------------------------------- #
# A7: the measures read every review and QA report ever written, twice
# --------------------------------------------------------------------------- #


async def test_a7_the_measures_read_the_artifacts_once(db_session: Any) -> None:
    """`lifecycle_service.load_many` already reads the features' hand-offs, reviews and QA
    reports for the checks; the measures read them again. Adapted from the reviewer's repro:
    it also asked for a `created_at` window in that read, which cannot hold — the one read is
    the checks' read, and the checks need a story's latest review whatever its age (§16.16)."""
    from sqlalchemy import event

    w = await _world(db_session)
    await _feature_task(db_session, w)
    engine = db_session.sync_session.get_bind()
    seen: list[str] = []

    def spy(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        if statement.lstrip().upper().startswith("SELECT") and "FROM taskartifact" in statement:
            seen.append(statement)

    event.listen(engine, "before_cursor_execute", spy)
    try:
        await lifecycle_metrics_service.metrics_for(db_session, "project",
                                                    w["project"].id or 0, 12)
    finally:
        event.remove(engine, "before_cursor_execute", spy)
    assert len(seen) == 1, f"{len(seen)} reads of taskartifact"


# --------------------------------------------------------------------------- #
# A8: "five features left it" is five stays — one feature going back and forth suffices
# --------------------------------------------------------------------------- #


def test_a8_one_feature_bouncing_is_not_five_features() -> None:
    """One feature leaves idea, is reopened to idea and leaves it again, five times. The
    answer reports a team P85 for idea and `sufficient` true, while its own reason (and
    `STALL_MIN_FEATURES`, "features that must have left a stage") speaks of five features. A
    team measure — and the stalled alert's threshold, read from the same stays — comes from a
    single feature."""
    now = datetime(2026, 6, 30, 12, 0)

    def at(days: float) -> datetime:
        return now - timedelta(days=days)

    moves = [MetricMove(1, at(30), "created", None, "idea", None, "active")]
    for i in range(5):
        moves.append(MetricMove(1, at(29 - 5 * i), "advanced", "idea", "requirements",
                                "active", "active"))
        if i < 4:
            moves.append(MetricMove(1, at(27 - 5 * i), "reopened", "requirements", "idea",
                                    "active", "active"))
    out = lifecycle_metrics.compute(MetricsInputs(
        features=[FeatureNow(1, "requirements", "active", at(30))], moves=moves), now)
    idea = next(s for s in out["stages"] if s["stage"] == "idea")
    assert idea["left"] == 5
    assert out["features"]["total"] == 1
    assert (out["sufficient"], idea["p85_days"]) == (False, None), (out["sufficient"], idea)


# --------------------------------------------------------------------------- #
# The fixes' own tests
# --------------------------------------------------------------------------- #


async def test_an_approval_that_answers_a_request_counts_its_wait(db_session: Any) -> None:
    """A5's other side: a document approved from review counts the wait from its request —
    `design_docs.approve` keeps the request it answered — and three of them give a median."""
    w = await _world(db_session)
    feature = await _feature(db_session, w, no_outcome=True)
    await _at(db_session, feature, "requirements")
    for n in range(3):
        doc = await _prd_in_review(db_session, w, feature, asked_days_ago=2,
                                   url=f"https://docs.example.com/refund-prd-{n}")
        asked = doc.review_requested_at
        await design_docs.approve(db_session, w["architect"], doc)
        assert doc.answered_request_at == asked
    await db_session.flush()
    out = await lifecycle_metrics_service.metrics_for(db_session, "project",
                                                      w["project"].id or 0, 12)
    [row] = [r for r in out["waits"]["by_kind"] if r["kind"] == "doc_approval"]
    assert row["answered"] == 3
    assert row["median_hours"] is not None and abs(row["median_hours"] - 48.0) < 0.2


async def test_an_approval_with_no_open_request_answers_none(db_session: Any) -> None:
    """Approving a document that was not in review keeps no answered request."""
    w = await _world(db_session)
    feature = await _feature(db_session, w, no_outcome=True)
    doc = await _prd_in_review(db_session, w, feature, asked_days_ago=3)
    await design_docs.approve(db_session, w["architect"], doc)
    assert doc.answered_request_at is not None
    await design_docs.approve(db_session, w["architect"], doc, version="v2")
    assert doc.answered_request_at is None


def test_the_waits_overall_need_their_minimums() -> None:
    """Over every answer, beside each kind's: a median from three, a P85 from five."""
    now = datetime(2026, 6, 30, 12, 0)

    def ask(kind: str, hours: float) -> Approval:
        return Approval(kind, None, now - timedelta(hours=hours + 1), now - timedelta(hours=1))

    two = lifecycle_metrics.compute(MetricsInputs(approvals=[ask("signoff", 2),
                                                             ask("plan_approval", 4)]), now)
    assert (two["waits"]["answered"], two["waits"]["median_hours"],
            two["waits"]["p85_hours"]) == (2, None, None)
    five = lifecycle_metrics.compute(MetricsInputs(approvals=[
        ask("signoff", 1), ask("signoff", 2), ask("plan_approval", 3), ask("plan_approval", 4),
        ask("handoff_approval", 5)]), now)
    assert five["waits"]["answered"] == 5
    assert five["waits"]["median_hours"] == 3.0
    assert five["waits"]["p85_hours"] is not None
    assert all(r["p85_hours"] is None for r in five["waits"]["by_kind"])


def test_the_stages_count_distinct_features() -> None:
    """`features_left` beside `left`; the P50 and P85 read it, as `sufficient` does."""
    now = datetime(2026, 6, 30, 12, 0)
    moves = []
    for fid in range(1, 6):
        moves += [MetricMove(fid, now - timedelta(days=20), "created", None, "idea", None,
                             "active"),
                  MetricMove(fid, now - timedelta(days=20 - fid), "advanced", "idea",
                             "requirements", "active", "active")]
    out = lifecycle_metrics.compute(MetricsInputs(
        features=[FeatureNow(fid, "requirements", "active", now - timedelta(days=20))
                  for fid in range(1, 6)], moves=moves), now)
    idea = next(s for s in out["stages"] if s["stage"] == "idea")
    assert (idea["left"], idea["features_left"]) == (5, 5)
    assert idea["p50_days"] is not None and idea["p85_days"] is not None
    assert out["sufficient"] is True


def test_the_stalled_threshold_needs_five_features() -> None:
    """C2's stalled alert reads the same rule: five distinct features, not five stays."""
    now = datetime(2026, 6, 30, 12, 0)
    one = [lifecycle.Stay(1, "idea", now - timedelta(days=d + 1), now - timedelta(days=d), 1.0)
           for d in range(5)]
    assert lifecycle.stall_thresholds(one) == {}
    five = [lifecycle.Stay(fid, "idea", now - timedelta(days=2), now, float(fid))
            for fid in range(1, 6)]
    assert lifecycle.stall_thresholds(five) == {"idea": 5.0}


def test_the_trend_ends_its_weeks_on_iso_sundays() -> None:
    """Each point is an ISO week's end (Sunday, UTC), the current week counted up to now."""
    now = datetime(2026, 6, 24, 15, 30)  # a Wednesday
    assert now.weekday() == 2
    out = lifecycle_metrics.compute(MetricsInputs(), now, weeks=3)
    assert [p["week_ending"] for p in out["trend"]] == ["2026-06-14", "2026-06-21",
                                                        "2026-06-28"]
    assert [p["partial"] for p in out["trend"]] == [False, False, True]
    assert all(date.fromisoformat(p["week_ending"]).weekday() == 6 for p in out["trend"])


def test_the_reopened_share_counts_the_features_live_in_the_window() -> None:
    """A feature closed long before the window does not dilute the share reopened."""
    now = datetime(2026, 6, 30, 12, 0)
    old = now - timedelta(weeks=30)
    moves = [
        MetricMove(1, old, "created", None, "idea", None, "active"),
        MetricMove(1, old + timedelta(days=1), "closed", "idea", "idea", "active", "closed"),
        MetricMove(2, now - timedelta(days=20), "created", None, "idea", None, "active"),
        MetricMove(2, now - timedelta(days=10), "advanced", "idea", "requirements", "active",
                   "active"),
        MetricMove(2, now - timedelta(days=5), "reopened", "requirements", "idea", "active",
                   "active"),
    ]
    out = lifecycle_metrics.compute(MetricsInputs(features=[
        FeatureNow(1, "idea", "closed", old), FeatureNow(2, "idea", "active",
                                                         now - timedelta(days=20))],
        moves=moves), now)
    assert out["rework"]["features_reopened"] == 1
    assert out["rework"]["features_reopened_share"] == 1.0
