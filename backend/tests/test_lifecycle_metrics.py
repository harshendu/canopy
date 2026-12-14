"""The feature lifecycle's measures — docs/LEARNING_SUITE.md §8: days per stage with paused
time left out, waits on people, rework, waivers by check and the stages over time, for a
project, an initiative or a team. Pure first (`lifecycle_metrics`), then the routes, which read
the features' own moves. Team-level only: nothing in an answer names a person."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest
from sqlmodel import col, select

from app.models.base import utcnow
from app.models.lifecycle import FeatureStageEvent
from app.models.org import Team
from app.models.project import Initiative
from app.services import lifecycle, lifecycle_metrics
from app.services.lifecycle_metrics import (
    Approval,
    FeatureNow,
    MetricMove,
    MetricsInputs,
    StoryVerdict,
)
from tests.test_lifecycle_api import API, _idea, _setup

NOW = datetime(2026, 6, 30, 12, 0)


def _at(days_ago: float) -> datetime:
    return NOW - timedelta(days=days_ago)


def _created(fid: int, days_ago: float) -> MetricMove:
    return MetricMove(fid, _at(days_ago), "created", None, "idea", None, "active")


def _advanced(fid: int, days_ago: float, frm: str, to: str, **kw: Any) -> MetricMove:
    return MetricMove(fid, _at(days_ago), "advanced", frm, to, "active", "active", **kw)


def _five_left_idea(days: list[float]) -> MetricsInputs:
    """Five features made 30 days ago, each leaving its idea after `days[i]` days."""
    moves: list[MetricMove] = []
    features: list[FeatureNow] = []
    for i, d in enumerate(days, start=1):
        moves += [_created(i, 30), _advanced(i, 30 - d, "idea", "requirements")]
        features.append(FeatureNow(i, "requirements", "active", _at(30)))
    return MetricsInputs(features=features, moves=moves)


# --------------------------------------------------------------------------- #
# Pure
# --------------------------------------------------------------------------- #


def test_days_per_stage_need_five_stays_for_a_p85() -> None:
    out = lifecycle_metrics.compute(_five_left_idea([1, 2, 3, 4, 10]), NOW)
    idea = next(s for s in out["stages"] if s["stage"] == "idea")
    assert (idea["left"], idea["p50_days"], idea["p85_days"], idea["now"]) == (5, 3.0, 10.0, 0)
    assert next(s for s in out["stages"] if s["stage"] == "requirements")["now"] == 5
    assert out["sufficient"] is True and out["reason"] is None
    assert [s["stage"] for s in out["stages"]] == list(lifecycle.STAGES)

    thin = lifecycle_metrics.compute(_five_left_idea([1, 2, 3, 4]), NOW)
    idea = next(s for s in thin["stages"] if s["stage"] == "idea")
    assert (idea["left"], idea["p50_days"], idea["p85_days"]) == (4, 2.5, None)
    assert thin["sufficient"] is False and "thin" in thin["reason"]
    two = lifecycle_metrics.compute(_five_left_idea([1, 2]), NOW)
    assert next(s for s in two["stages"] if s["stage"] == "idea")["p50_days"] is None
    empty = lifecycle_metrics.compute(MetricsInputs(), NOW)
    assert empty["sufficient"] is False and empty["reason"] == "No features in this scope yet."


def test_time_paused_is_not_time_in_a_stage_and_only_stays_in_the_window_count() -> None:
    moves = [
        _created(1, 40),
        MetricMove(1, _at(37), "paused", "idea", "idea", "active", "paused"),
        MetricMove(1, _at(27), "resumed", "idea", "idea", "paused", "active"),
        _advanced(1, 25, "idea", "requirements"),
        # Left long before the window: not counted.
        _created(2, 400), _advanced(2, 390, "idea", "requirements"),
    ]
    out = lifecycle_metrics.compute(MetricsInputs(
        features=[FeatureNow(1, "requirements", "active", _at(40)),
                  FeatureNow(2, "requirements", "active", _at(400))], moves=moves), NOW)
    idea = next(s for s in out["stages"] if s["stage"] == "idea")
    assert idea["left"] == 1  # 15 days less 10 paused
    stays = lifecycle.stays([lifecycle.StageMove(m.feature_id, m.at, m.from_stage, m.to_stage,
                                                 m.from_state, m.to_state) for m in moves])
    assert [round(s.days, 1) for s in stays if s.feature_id == 1] == [5.0]
    # stage_durations is built on stays and reads the same.
    assert lifecycle.stage_durations(
        [lifecycle.StageMove(m.feature_id, m.at, m.from_stage, m.to_stage, m.from_state,
                             m.to_state) for m in moves])["idea"] == [s.days for s in stays]


def test_waits_on_people_from_asked_to_answered() -> None:
    approvals = [
        Approval("doc_approval", "requirements", _at(10), _at(8)),  # 48 h
        Approval("doc_approval", "requirements", _at(6), _at(5)),  # 24 h
        Approval("doc_approval", "design", _at(4), None),  # not answered
        Approval("doc_approval", "design", _at(200), _at(199)),  # before the window
        Approval("signoff", None, _at(3), _at(3) + timedelta(hours=6)),
    ]
    features = [FeatureNow(1, "design", "active", _at(20), waiting_hours=96.0),
                FeatureNow(2, "build", "paused", _at(20), waiting_hours=500.0),
                FeatureNow(3, "plan", "active", _at(20))]
    out = lifecycle_metrics.compute(MetricsInputs(features=features, approvals=approvals), NOW)
    waits = out["waits"]
    # A kind's median needs three answers (thin data says so); over all three, it shows.
    assert [(r["kind"], r["stage"], r["answered"], r["median_hours"]) for r in waits["by_kind"]] \
        == [("doc_approval", "requirements", 2, None), ("signoff", None, 1, None)]
    assert (waits["answered"], waits["median_hours"], waits["p85_hours"]) == (3, 24.0, None)
    # A paused feature waits on no one.
    assert (waits["open_now"], waits["oldest_open_hours"]) == (1, 96.0)


def test_rework_reads_reopens_and_the_stories_sent_back() -> None:
    moves = [
        _created(1, 30), _advanced(1, 20, "idea", "requirements"),
        MetricMove(1, _at(10), "reopened", "requirements", "idea", "active", "active"),
        _created(2, 30),
        MetricMove(2, _at(5), "reopened", "requirements", "idea", "active", "active"),
        MetricMove(2, _at(300), "reopened", "design", "idea", "active", "active"),  # old
    ]
    verdicts = [
        StoryVerdict(11, "review", "fail", _at(4)),
        StoryVerdict(11, "review", "pass", _at(3)),
        StoryVerdict(12, "qa_report", "fail", _at(2)),
        StoryVerdict(13, "review", "pass", _at(2)),
        StoryVerdict(99, "review", "fail", _at(2)),  # not one of the features' tasks
        StoryVerdict(13, "review", "fail", _at(300)),  # before the window
    ]
    features = [FeatureNow(i, "idea", "active", _at(30)) for i in (1, 2, 3, 4)]
    out = lifecycle_metrics.compute(MetricsInputs(
        features=features, moves=moves, verdicts=verdicts, story_task_ids=[11, 12, 13]), NOW)
    rework = out["rework"]
    assert rework["features_reopened"] == 2 and rework["features_reopened_share"] == 0.5
    assert rework["reopens"] == [{"from_stage": "requirements", "to_stage": "idea", "count": 2}]
    assert (rework["reviews_failed"], rework["qa_failed"]) == (1, 1)
    assert rework["stories_sent_back"] == 2 and rework["stories_sent_back_share"] == 0.67


def test_waivers_by_check_and_never_who() -> None:
    moves = [
        _created(1, 30),
        _advanced(1, 20, "idea", "requirements", waived=[
            {"check": "outcome_named", "stage": "idea", "reason": "Later", "kind": "waiver",
             "by_user_id": 7}]),
        _advanced(1, 10, "requirements", "design", waived=[
            {"check": "prd_approved", "stage": "requirements", "reason": "PM said",
             "kind": "go_on", "by_user_id": 7},
            {"check": "outcome_named", "stage": "idea", "reason": "x", "kind": "waiver",
             "by_user_id": 8},
            "not a waiver"]),
    ]
    out = lifecycle_metrics.compute(MetricsInputs(
        features=[FeatureNow(1, "design", "active", _at(30))], moves=moves), NOW)
    rows = out["waivers"]["by_check"]
    assert out["waivers"]["total"] == 3
    assert [(r["check"], r["waived"], r["went_on"]) for r in rows] == [
        ("outcome_named", 2, 0), ("prd_approved", 0, 1)]
    assert rows[0]["label"] == lifecycle.CHECKS_BY_KEY["outcome_named"].label
    assert "by_user_id" not in repr(out) and "reason" not in repr(out["waivers"])


def test_the_stages_week_by_week() -> None:
    moves = [_created(1, 20), _advanced(1, 10, "idea", "requirements"),
             _created(2, 9),
             MetricMove(2, _at(2), "closed", "idea", "idea", "active", "closed")]
    out = lifecycle_metrics.compute(MetricsInputs(
        features=[FeatureNow(1, "requirements", "active", _at(20)),
                  FeatureNow(2, "idea", "closed", _at(9))], moves=moves), NOW, weeks=3)
    # ISO weeks (Sunday, UTC); the current one, ending 2026-07-05, is counted up to now.
    assert [w["week_ending"] for w in out["trend"]] == ["2026-06-21", "2026-06-28",
                                                         "2026-07-05"]
    assert [w["partial"] for w in out["trend"]] == [False, False, True]
    assert [(w["by_stage"]["idea"], w["by_stage"]["requirements"]) for w in out["trend"]] == [
        (1, 1), (0, 1), (0, 1)]
    assert out["features"] == {"total": 2, "active": 1, "paused": 0, "closed": 1,
                               "abandoned": 0}
    assert lifecycle_metrics.compute(MetricsInputs(), NOW, weeks=999)["weeks"] == 52


# --------------------------------------------------------------------------- #
# The routes
# --------------------------------------------------------------------------- #

_PERSON_KEYS = {"user_id", "by_user_id", "owner_name", "owner_engineer_id", "actor",
                "engineer_id", "assignee"}


def _keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in _keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in _keys(v)}
    return set()


@pytest.mark.asyncio
async def test_the_routes_read_the_features_moves(client: Any, db_session: Any) -> None:
    s = await _setup(client, db_session)
    keys = []
    for i in range(5):
        keys.append((await _idea(client, s, title=f"Idea {i}", no_outcome=True))["key"])
        moved = await client.post(f"{API}/lifecycle/features/{keys[-1]}/advance", json={},
                                  headers=s["arch"])
        assert moved.status_code == 200, moved.text
    await client.post(f"{API}/projects/{s['web']}/features", json={"title": "Wish lists"},
                      headers=s["arch"])
    # Date the moves back: each idea lasted i + 1 days.
    events = (await db_session.execute(
        select(FeatureStageEvent).order_by(col(FeatureStageEvent.feature_id),
                                           col(FeatureStageEvent.id)))).scalars().all()
    now = utcnow()
    by_feature: dict[int, list[FeatureStageEvent]] = {}
    for e in events:
        by_feature.setdefault(e.feature_id, []).append(e)
    for i, rows in enumerate(sorted(by_feature.items())[:5]):
        rows[1][0].at = now - timedelta(days=20)
        rows[1][1].at = now - timedelta(days=20 - (i + 1))
    await db_session.commit()

    project = await client.get(f"{API}/projects/{s['pay']}/lifecycle/metrics",
                               headers=s["viewer"])
    assert project.status_code == 200, project.text
    body = project.json()
    idea = next(st for st in body["stages"] if st["stage"] == "idea")
    assert (idea["left"], idea["p50_days"], idea["p85_days"]) == (5, 3.0, 5.0)
    assert body["sufficient"] is True and body["features"]["total"] == 5
    assert body["scope"] == "project" and body["project_ids"] == [s["pay"]]
    assert not _keys(body) & _PERSON_KEYS

    initiative = (await client.get(f"{API}/initiatives/{s['initiative']}/lifecycle/metrics",
                                   params={"weeks": 4}, headers=s["arch"])).json()
    assert initiative["features"]["total"] == 6 and initiative["weeks"] == 4
    assert len(initiative["trend"]) == 4

    team = Team(key="COM", name="Commerce")
    db_session.add(team)
    await db_session.flush()
    chk = await db_session.get(Initiative, s["initiative"])
    chk.team_id = team.id
    await db_session.commit()
    by_team = (await client.get(f"{API}/teams/{team.id}/lifecycle/metrics",
                                headers=s["arch_agent"])).json()
    assert by_team["features"]["total"] == 6 and by_team["scope"] == "team"

    for path in ("/projects/999/lifecycle/metrics", "/initiatives/999/lifecycle/metrics",
                 "/teams/999/lifecycle/metrics"):
        missing = await client.get(f"{API}{path}", headers=s["arch"])
        assert missing.status_code == 404 and missing.json()["detail"]["code"] == "not_found"
    bad = await client.get(f"{API}/projects/{s['pay']}/lifecycle/metrics",
                           params={"weeks": 53}, headers=s["arch"])
    assert bad.status_code == 422

    off = await client.patch(f"{API}/admin/features/planning.lifecycle",
                             json={"enabled": False}, headers=s["admin"])
    assert off.status_code == 200
    gated = await client.get(f"{API}/projects/{s['pay']}/lifecycle/metrics", headers=s["arch"])
    assert gated.status_code == 403 and gated.json()["detail"]["code"] == "feature_disabled"


@pytest.mark.asyncio
async def test_the_routes_read_waits_and_waivers(client: Any, db_session: Any) -> None:
    """A go-on past an approval at medium shows as `went_on`, by check; an outcome left
    unnamed is a record check, recorded but not waived."""
    s = await _setup(client, db_session)
    ref = (await _idea(client, s, no_outcome=True))["key"]
    await client.post(f"{API}/lifecycle/features/{ref}/advance", json={}, headers=s["arch"])
    went = await client.post(f"{API}/lifecycle/features/{ref}/advance",
                             json={"go_on": True, "note": "The PM said go on"},
                             headers=s["arch_agent"])
    assert went.status_code == 200, went.text
    body = (await client.get(f"{API}/projects/{s['pay']}/lifecycle/metrics",
                             headers=s["arch"])).json()
    went_on = {r["check"]: r["went_on"] for r in body["waivers"]["by_check"]}
    assert went_on.get("prd_approved") == 1
    assert body["sufficient"] is False and body["reason"]
    assert not _keys(body) & _PERSON_KEYS
