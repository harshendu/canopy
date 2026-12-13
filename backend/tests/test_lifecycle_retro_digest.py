"""The feature lifecycle in the retro and the digest — docs/LEARNING_SUITE.md §8: the retro's
"Feature lifecycle" section from the project's measures (gate `planning.lifecycle`), and the
initiative digest's features waiting on a person and stalled ones, worded as the project
alerts word them (`alerts.feature_alerts`)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import pytest
from sqlmodel import col, select

from app.models.base import utcnow
from app.models.lifecycle import FeatureStageEvent, ProductFeature
from app.services import digest as digest_service
from app.services import lifecycle_metrics, lifecycle_service
from app.services.lifecycle_metrics import FeatureNow, MetricMove, MetricsInputs
from app.services.retro import RetroInputs, generate_project_retro, lifecycle_lines
from tests.test_digest import _inputs
from tests.test_lifecycle_api import API, _idea, _setup

NOW = datetime(2026, 6, 30, 12, 0)


def _metrics() -> dict[str, Any]:
    moves: list[MetricMove] = []
    features = []
    for i in range(1, 6):
        moves += [MetricMove(i, NOW - timedelta(days=20), "created", None, "idea"),
                  MetricMove(i, NOW - timedelta(days=20 - i), "advanced", "idea",
                             "requirements", "active", "active",
                             waived=[{"check": "outcome_named", "stage": "idea",
                                      "kind": "waiver", "by_user_id": 3}] if i == 1 else [])]
        features.append(FeatureNow(i, "requirements", "active", NOW - timedelta(days=20)))
    moves.append(MetricMove(1, NOW - timedelta(days=2), "reopened", "requirements", "idea",
                            "active", "active"))
    return lifecycle_metrics.compute(MetricsInputs(features=features, moves=moves), NOW,
                                     weeks=8)


def test_the_retros_lifecycle_lines() -> None:
    lines = lifecycle_lines(_metrics(), closed=["PAY-F7 Gift wrap"], abandoned=[])
    text = "\n".join(lines)
    assert lines[0] == "5 feature(s): 5 active, 0 paused, 0 closed, 0 abandoned."
    assert "Closed in the last 8 weeks: PAY-F7 Gift wrap." in text
    assert "Abandoned" not in text
    assert "Days in a stage (median / 85th percentile): idea 3 d / 5 d" in text
    assert "Reopened: 1 feature(s) (requirements → idea: 1)." in text
    assert "Checks waived or gone on past: " in text and "(1)" in text
    assert "by_user_id" not in text and "_Thin data" not in text
    body = generate_project_retro(RetroInputs(project_name="Payments",
                                              generated_on=date(2026, 6, 30),
                                              lifecycle=lines))
    assert "## Feature lifecycle" in body
    assert body.index("## Feature lifecycle") < body.index("## Schedule variance")
    # No features: no section.
    empty = lifecycle_metrics.compute(MetricsInputs(), NOW)
    assert lifecycle_lines(empty) == []
    assert "## Feature lifecycle" not in generate_project_retro(
        RetroInputs(project_name="P", generated_on=date(2026, 1, 1)))
    thin = lifecycle_metrics.compute(MetricsInputs(
        features=[FeatureNow(1, "idea", "active", NOW)]), NOW)
    assert lifecycle_lines(thin)[-1].startswith("_Thin data:")


def test_the_digest_flags_waiting_and_stalled_features() -> None:
    inputs = _inputs(
        features_waiting=["PAY-F3 'Faster refunds' has waited 80 h on a person (the PRD's "
                          "approval), past the project's 72 h"],
        features_stalled=["PAY-F4 'Gift wrap' has been in design for 30 days; the team's "
                          "features usually leave it within 12"])
    attention = digest_service.attention_items(inputs)
    assert attention[-2].startswith("PAY-F3") and attention[-1].startswith("PAY-F4")
    assert digest_service.headline(attention) == "2 item(s) need attention."
    assert "PAY-F4 'Gift wrap'" in digest_service.render_markdown(inputs, attention)


@pytest.mark.asyncio
async def test_the_retro_and_the_digest_read_the_features(client: Any, db_session: Any) -> None:
    s = await _setup(client, db_session)
    keys = []
    for i in range(5):
        keys.append((await _idea(client, s, title=f"Idea {i}", no_outcome=True))["key"])
        moved = await client.post(f"{API}/lifecycle/features/{keys[-1]}/advance", json={},
                                  headers=s["arch"])
        assert moved.status_code == 200, moved.text
    stuck = (await _idea(client, s, title="Stuck idea", no_outcome=True))["key"]
    dropped = (await _idea(client, s, title="Dropped idea"))["key"]
    gone = await client.post(f"{API}/lifecycle/features/{dropped}/state",
                             json={"action": "abandon", "reason": "Not now"}, headers=s["arch"])
    assert gone.status_code == 200, gone.text

    now = utcnow()
    features = {f.key: f for f in (await db_session.execute(select(ProductFeature))).scalars()}
    for i, key in enumerate(keys):
        rows = (await db_session.execute(
            select(FeatureStageEvent).where(FeatureStageEvent.feature_id == features[key].id)
            .order_by(col(FeatureStageEvent.id)))).scalars().all()
        rows[0].at = now - timedelta(days=20)
        rows[1].at = now - timedelta(days=20 - (i + 1))
    stuck_events = (await db_session.execute(
        select(FeatureStageEvent).where(FeatureStageEvent.feature_id == features[stuck].id)
    )).scalars().all()
    lifecycle_service.retime(features[stuck], stuck_events, [now - timedelta(days=30)])
    await db_session.commit()

    digest = await client.get(f"{API}/initiatives/{s['initiative']}/digest", headers=s["arch"])
    assert digest.status_code == 200, digest.text
    body = digest.json()
    assert len(body["features_stalled"]) == 1 and stuck in body["features_stalled"][0]
    assert "within 5" in body["features_stalled"][0]
    assert any(stuck in a for a in body["attention"]) and body["features_waiting"] == []

    retro = await client.post(f"{API}/projects/{s['pay']}/retrospectives", json={},
                              headers=s["admin"])
    assert retro.status_code == 201, retro.text
    text = retro.json()["body"]
    assert "## Feature lifecycle" in text
    assert "7 feature(s): 6 active, 0 paused, 0 closed, 1 abandoned." in text
    assert f"Abandoned in the last 8 weeks: {dropped} Dropped idea." in text
    assert "idea 3 d / 5 d" in text

    off = await client.patch(f"{API}/admin/features/planning.lifecycle",
                             json={"enabled": False}, headers=s["admin"])
    assert off.status_code == 200
    quiet = (await client.get(f"{API}/initiatives/{s['initiative']}/digest",
                              headers=s["arch"])).json()
    assert quiet["features_stalled"] == [] and not any(stuck in a for a in quiet["attention"])
    retro = await client.post(f"{API}/projects/{s['pay']}/retrospectives", json={},
                              headers=s["admin"])
    assert "## Feature lifecycle" not in retro.json()["body"]
