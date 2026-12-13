"""An outcome's check date — docs/LEARNING_SUITE.md §8, for the suite's release-and-learn step:
when to measure the bet and decide its verdict. A planner or a session sets it (a two-way
door; the verdict stays a person's); past it with no settled verdict, `outcome_check_due` shows
in the project alerts and in the initiative digest's attention list."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest

from app.models.base import ProposalAction, ProposalEntity
from app.services.alerts import AlertOutcome, compute_alerts, outcome_alerts
from app.services.proposals import _ALLOWED_FIELDS
from tests.test_lifecycle_api import API, _setup

TODAY = date(2026, 6, 30)


def test_a_check_is_due_from_its_date_until_a_verdict_settles_the_bet() -> None:
    outcomes = [
        AlertOutcome(1, "Refunds in a day", "pending", TODAY),  # due today
        AlertOutcome(2, "Fewer chargebacks", "on_track", TODAY - timedelta(days=9)),
        AlertOutcome(3, "Wallet adoption", "at_risk", TODAY + timedelta(days=1)),  # not yet
        AlertOutcome(4, "Checkout speed", "validated", TODAY - timedelta(days=9)),  # settled
        AlertOutcome(5, "Basket size", "invalidated", TODAY - timedelta(days=9)),  # settled
        AlertOutcome(6, "No date", "pending", None),
        AlertOutcome(7, "x" * 200, "pending", TODAY),
    ]
    alerts = outcome_alerts(outcomes, TODAY)
    assert [(a.kind, a.entity_type, a.entity_id) for a in alerts] == [
        ("outcome_check_due", "outcome", 1), ("outcome_check_due", "outcome", 2),
        ("outcome_check_due", "outcome", 7)]
    assert alerts[0].message == ("Outcome 'Refunds in a day' was due for a check on "
                                 "2026-06-30: measure it and decide the verdict")
    assert len(alerts[2].message) < 200 and "…" in alerts[2].message
    assert [a.entity_id for a in compute_alerts(TODAY, [], [], [], outcomes=outcomes)] == [
        1, 2, 7]


def test_a_proposal_may_stage_a_check_date() -> None:
    assert "check_at" in _ALLOWED_FIELDS[(ProposalEntity.outcome, ProposalAction.create)]
    assert "check_at" in _ALLOWED_FIELDS[(ProposalEntity.outcome, ProposalAction.update)]


@pytest.mark.asyncio
async def test_the_check_date_is_set_cleared_and_alerted(client: Any, db_session: Any) -> None:
    s = await _setup(client, db_session)
    past = (date.today() - timedelta(days=3)).isoformat()
    later = (date.today() + timedelta(days=30)).isoformat()
    made = await client.post(f"{API}/outcomes", json={
        "scope_level": "project", "scope_id": s["pay"], "statement": "Refunds in a day",
        "check_at": later}, headers=s["arch"])
    assert made.status_code == 201, made.text
    oid = made.json()["id"]
    assert made.json()["check_at"] == later

    # A session sets it: a two-way door. The verdict stays a person's.
    moved = await client.patch(f"{API}/outcomes/{oid}", json={"check_at": past},
                               headers=s["arch_agent"])
    assert moved.status_code == 200 and moved.json()["check_at"] == past
    verdict = await client.patch(f"{API}/outcomes/{oid}", json={"status": "validated"},
                                 headers=s["arch_agent"])
    assert verdict.status_code == 403 and verdict.json()["detail"]["code"] == "human_only"
    viewer = await client.patch(f"{API}/outcomes/{oid}", json={"check_at": later},
                                headers=s["viewer"])
    assert viewer.status_code == 403

    alerts = (await client.get(f"{API}/projects/{s['pay']}/alerts",
                               headers=s["arch"])).json()["alerts"]
    due = [a for a in alerts if a["kind"] == "outcome_check_due"]
    assert [(a["entity_type"], a["entity_id"]) for a in due] == [("outcome", oid)]

    bet = await client.post(f"{API}/outcomes", json={
        "scope_level": "initiative", "scope_id": s["initiative"], "statement": "Checkout grows",
        "check_at": past}, headers=s["admin"])
    assert bet.status_code == 201, bet.text
    digest = (await client.get(f"{API}/initiatives/{s['initiative']}/digest",
                               headers=s["arch"])).json()
    assert len(digest["outcome_checks_due"]) == 2
    assert any("Checkout grows" in a for a in digest["attention"])
    assert any("Refunds in a day" in a for a in digest["attention"])

    # A person settles the bet: no check is due. Null clears the date.
    settled = await client.patch(f"{API}/outcomes/{oid}", json={"status": "validated"},
                                 headers=s["arch"])
    assert settled.status_code == 200
    cleared = await client.patch(f"{API}/outcomes/{bet.json()['id']}", json={"check_at": None},
                                 headers=s["admin"])
    assert cleared.json()["check_at"] is None
    alerts = (await client.get(f"{API}/projects/{s['pay']}/alerts",
                               headers=s["arch"])).json()["alerts"]
    assert not [a for a in alerts if a["kind"] == "outcome_check_due"]
    digest = (await client.get(f"{API}/initiatives/{s['initiative']}/digest",
                               headers=s["arch"])).json()
    assert digest["outcome_checks_due"] == []
