"""Acts that stay a person's when a session (an agent token) calls canopy, the C3 follow-ups
(docs/LEARNING_SUITE.md §14.2 and §16.5): a decision's formal review, an outcome's verdict, a
criterion's waiver and removing a draft task that carries a person's floor. Every refusal is
403 `human_only`, as a draft task's floor already was. Also: the same fitness rule sent twice
is one rule."""

from __future__ import annotations

from typing import Any

import pytest
from sqlmodel import col, select

from app.core.security import hash_password
from app.models.architecture import ADRFitnessFunction
from app.models.base import SuiteMode, UserRole
from app.models.team import Engineer
from app.models.user import User
from app.services import learning_suite

pytestmark = pytest.mark.asyncio

API = "/api/v1"
FLOOR = {"minimum": "heavy", "required": ["security"]}


async def _user(session: Any, email: str, role: UserRole, *, engineer: bool = True) -> User:
    user = User(email=email, hashed_password=hash_password("secret123"), role=role,
                full_name=email.split("@")[0].title())
    session.add(user)
    await session.flush()
    if engineer:
        session.add(Engineer(name=user.full_name or email, user_id=user.id))
    await session.commit()
    return user


async def _login(client: Any, email: str) -> dict[str, str]:
    resp = await client.post(f"{API}/auth/login",
                             data={"username": email, "password": "secret123"})
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _agent(client: Any, person: dict[str, str], label: str = "laptop") -> dict[str, str]:
    token = (await client.post(f"{API}/auth/agent-token", json={"label": label},
                               headers=person)).json()
    return {"Authorization": f"Bearer {token['access_token']}"}


async def _engineer_of(session: Any, user: User) -> int:
    found = (await session.execute(
        select(Engineer.id).where(col(Engineer.user_id) == user.id))).scalars().one()
    return int(found)


async def _setup(client: Any, db_session: Any) -> dict[str, Any]:
    arch = await _user(db_session, "arch@e.com", UserRole.architect)
    ann = await _user(db_session, "ann@e.com", UserRole.architect)
    arch_headers = await _login(client, "arch@e.com")
    project = (await client.post(f"{API}/projects", json={"key": "PAY", "name": "Payments"},
                                 headers=arch_headers)).json()["id"]
    return {"arch": arch_headers, "agent": await _agent(client, arch_headers),
            "project": project, "arch_engineer": await _engineer_of(db_session, arch),
            "ann_engineer": await _engineer_of(db_session, ann)}


def _refused(resp: Any, field: str) -> dict[str, Any]:
    assert resp.status_code == 403, resp.text
    detail: dict[str, Any] = resp.json()["detail"]
    assert (detail["code"], detail["field"]) == ("human_only", field)
    return detail


# --------------------------------------------------------------------------- #
# A decision's formal review
# --------------------------------------------------------------------------- #


async def test_a_decisions_review_is_a_persons(client: Any, db_session: Any) -> None:
    """An approve, request_changes or reject counts toward accepting the decision, so a session
    posts plain comments only, and as its issuer: never as another engineer or under another
    name. A person's posts stay as they send them."""
    s = await _setup(client, db_session)
    adr = (await client.post(f"{API}/architecture/adrs", json={
        "project_id": s["project"], "title": "Queue the refund export",
        "stakeholder_ids": [s["arch_engineer"], s["ann_engineer"]]},
        headers=s["arch"])).json()["id"]
    comments = f"{API}/architecture/adrs/{adr}/comments"

    for kind in ("approve", "request_changes", "reject"):
        detail = _refused(await client.post(comments, json={"body": "LGTM", "kind": kind},
                                            headers=s["agent"]), "kind")
        assert "plain comment" in detail["what_to_do"]
    _refused(await client.post(comments, json={"body": "As Ann", "engineer_id":
                                               s["ann_engineer"]}, headers=s["agent"]),
             "engineer_id")
    _refused(await client.post(comments, json={"body": "As Ann", "author_name": "Ann"},
                               headers=s["agent"]), "author_name")

    plain = await client.post(comments, json={"body": "The export needs a retry."},
                              headers=s["agent"])
    own = await client.post(comments, json={"body": "And a dead-letter queue.",
                                            "engineer_id": s["arch_engineer"]},
                            headers=s["agent"])
    for posted in (plain, own):
        assert posted.status_code == 201, posted.text
        body = posted.json()
        assert (body["kind"], body["engineer_id"], body["author_name"]) == (
            "comment", s["arch_engineer"], None)

    # A person reviews, for another engineer too, as before.
    review = await client.post(comments, json={"body": "LGTM", "kind": "approve",
                                               "engineer_id": s["ann_engineer"]},
                               headers=s["arch"])
    assert review.status_code == 201, review.text
    named = await client.post(comments, json={"body": "From the meeting", "author_name": "Bo"},
                              headers=s["arch"])
    assert (named.status_code, named.json()["author_name"]) == (201, "Bo")
    # Only the person's review counts: the session's issuer is still to review.
    review_summary = (await client.get(f"{API}/architecture/adrs/{adr}",
                                       headers=s["arch"])).json()["review"]
    assert (review_summary["approved"], review_summary["pending"]) == (1, 1)


async def test_an_issuer_without_an_engineer_is_named(client: Any, db_session: Any) -> None:
    """A session whose issuer has no engineer record posts under the issuer's name and the
    token's label, so the thread still says who spoke."""
    s = await _setup(client, db_session)
    await _user(db_session, "solo@e.com", UserRole.architect, engineer=False)
    solo = await _agent(client, await _login(client, "solo@e.com"), label="laptop")
    adr = (await client.post(f"{API}/architecture/adrs", json={
        "project_id": s["project"], "title": "Queue the refund export"},
        headers=s["arch"])).json()["id"]
    posted = await client.post(f"{API}/architecture/adrs/{adr}/comments",
                               json={"body": "Worth a spike."}, headers=solo)
    assert posted.status_code == 201, posted.text
    assert (posted.json()["engineer_id"], posted.json()["author_name"]) == (
        None, "Solo (agent: laptop)")


# --------------------------------------------------------------------------- #
# The same fitness rule twice
# --------------------------------------------------------------------------- #


async def test_the_same_fitness_rule_is_one_rule(client: Any, db_session: Any) -> None:
    """A rule with the same decision, kind, source and target is not added again: the answer
    is the rule already there, `existing: true` with a 200, as it was first written."""
    s = await _setup(client, db_session)
    adr = (await client.post(f"{API}/architecture/adrs", json={
        "project_id": s["project"], "title": "Checkout never calls payments directly"},
        headers=s["arch"])).json()["id"]
    checkout, payments = [
        (await client.post(f"{API}/architecture/components", json={
            "project_id": s["project"], "name": name}, headers=s["arch"])).json()["id"]
        for name in ("checkout", "payments")]
    url = f"{API}/architecture/adrs/{adr}/fitness"
    rule = {"kind": "forbid", "source_component_id": checkout,
            "target_component_id": payments}

    first = await client.post(url, json={**rule, "description": "Through the queue"},
                              headers=s["agent"])
    assert first.status_code == 201, first.text
    assert first.json()["existing"] is False
    again = await client.post(url, json={**rule, "description": "Said again"},
                              headers=s["agent"])
    assert again.status_code == 200, again.text
    assert again.json()["existing"] is True
    assert (again.json()["id"], again.json()["description"]) == (
        first.json()["id"], "Through the queue")
    # Another kind, or the other direction, is another rule.
    other = await client.post(url, json={**rule, "kind": "require"}, headers=s["agent"])
    back = await client.post(url, json={**rule, "source_component_id": payments,
                                        "target_component_id": checkout}, headers=s["agent"])
    assert (other.status_code, back.status_code) == (201, 201)
    rows = (await db_session.execute(
        select(ADRFitnessFunction).where(col(ADRFitnessFunction.adr_id) == adr))).scalars()
    assert len(list(rows)) == 3
    listed = (await client.get(url, headers=s["arch"])).json()
    assert len(listed) == 3


# --------------------------------------------------------------------------- #
# An outcome's verdict
# --------------------------------------------------------------------------- #


async def test_an_outcomes_verdict_is_a_persons(client: Any, db_session: Any) -> None:
    """A session records what it measured; whether the bet is on track, at risk, validated or
    invalidated is a person's to say. Its other fields stay a planner's, a session's too."""
    s = await _setup(client, db_session)
    bet = {"scope_level": "project", "scope_id": s["project"],
           "statement": "A daily export cuts reconciliation to a day",
           "metric": "days to reconcile", "baseline_value": 7, "target_value": 1}
    detail = _refused(await client.post(f"{API}/outcomes", json={**bet, "status": "validated"},
                                        headers=s["agent"]), "status")
    assert "current_value" in detail["what_to_do"]
    made = await client.post(f"{API}/outcomes", json=bet, headers=s["agent"])
    assert (made.status_code, made.json()["status"]) == (201, "pending")
    oid = made.json()["id"]
    url = f"{API}/outcomes/{oid}"

    _refused(await client.patch(url, json={"status": "on_track"}, headers=s["agent"]),
             "status")
    measured = await client.patch(url, json={
        "current_value": 3, "target_value": 2, "statement": "Reconcile within two days",
        "metric": "days", "status": "pending"}, headers=s["agent"])
    assert measured.status_code == 200, measured.text
    assert (measured.json()["current_value"], measured.json()["target_value"],
            measured.json()["status"]) == (3, 2, "pending")

    # The person says what it shows; the session may resend it, not change it.
    assert (await client.patch(url, json={"status": "on_track"},
                               headers=s["arch"])).status_code == 200
    assert (await client.patch(url, json={"status": "on_track", "current_value": 2},
                               headers=s["agent"])).status_code == 200
    _refused(await client.patch(url, json={"status": "validated"}, headers=s["agent"]),
             "status")
    shown = (await client.get(url, headers=s["arch"])).json()
    assert (shown["status"], shown["current_value"]) == ("on_track", 2)


# --------------------------------------------------------------------------- #
# A criterion's waiver
# --------------------------------------------------------------------------- #


async def test_a_criterions_waiver_is_a_persons(client: Any, db_session: Any) -> None:
    """A session records met or unmet. Waiving a criterion, and changing one a person waived
    (its verdict, the evidence behind the waiver, or what it covers: its text and fields), is a
    person's, on every path: the criterion's update and its evidence. A resend that changes
    nothing passes."""
    s = await _setup(client, db_session)
    sid = (await client.post(f"{API}/specs", json={
        "project_id": s["project"], "title": "Refund export", "problem": "Refunds take a week"},
        headers=s["arch"])).json()["id"]
    cid = (await client.post(f"{API}/specs/{sid}/criteria", json={
        "text": "Works in every storefront language"}, headers=s["arch"])).json()["id"]
    patch, evidence = f"{API}/criteria/{cid}", f"{API}/criteria/{cid}/evidence"

    detail = _refused(await client.patch(patch, json={"status": "waived"},
                                         headers=s["agent"]), "status")
    assert "met or unmet" in detail["what_to_do"]
    _refused(await client.post(evidence, json={"verdict": "waived", "note": "Out of scope"},
                               headers=s["agent"]), "status")
    # A refused verdict saves nothing sent with it.
    _refused(await client.patch(patch, json={"text": "English only", "status": "waived"},
                                headers=s["agent"]), "status")
    bundle = (await client.get(f"{API}/specs/{sid}", headers=s["arch"])).json()
    [criterion] = bundle["criteria"]
    assert (criterion["status"], criterion["text"], criterion["evidence_note"]) == (
        "open", "Works in every storefront language", None)

    met = await client.patch(patch, json={"status": "met"}, headers=s["agent"])
    assert met.status_code == 200, met.text
    waived = await client.post(evidence, json={"verdict": "waived",
                                               "note": "Deferred with its ADR"},
                               headers=s["arch"])
    assert waived.status_code == 200, waived.text

    for refused in (
        await client.patch(patch, json={"status": "met"}, headers=s["agent"]),
        await client.post(evidence, json={"verdict": "unmet"}, headers=s["agent"]),
        await client.post(evidence, json={"verdict": "waived",
                                          "note": "Not deferred after all"},
                          headers=s["agent"]),
    ):
        _refused(refused, "status")
    # Nor what the waiver covers: its text, verification or structure.
    _refused(await client.patch(patch, json={"text": "English only"}, headers=s["agent"]),
             "text")
    _refused(await client.patch(patch, json={"verification": "Checked by hand"},
                                headers=s["agent"]), "verification")
    same = await client.post(evidence, json={"verdict": "waived",
                                             "note": "Deferred with its ADR"},
                             headers=s["agent"])
    assert (same.status_code, same.json()["event"]) == (200, None)
    for unchanged in ({"status": "waived"}, {"text": "Works in every storefront language"}):
        assert (await client.patch(patch, json=unchanged,
                                   headers=s["agent"])).status_code == 200
    bundle = (await client.get(f"{API}/specs/{sid}", headers=s["arch"])).json()
    [criterion] = bundle["criteria"]
    assert (criterion["status"], criterion["text"], criterion["verification"],
            criterion["evidence_note"]) == (
        "waived", "Works in every storefront language", None, "Deferred with its ADR")

    # The person takes the waiver back; the session records from there.
    assert (await client.patch(patch, json={"status": "unmet"},
                               headers=s["arch"])).status_code == 200
    assert (await client.patch(patch, json={"status": "met"},
                               headers=s["agent"])).status_code == 200
    history = (await client.get(f"{API}/criteria/{cid}/history", headers=s["arch"])).json()
    assert [(h["from_status"], h["to_status"], h["actor_kind"]) for h in history["events"]] == [
        ("open", "met", "agent"), ("met", "waived", "human"), ("waived", "unmet", "human"),
        ("unmet", "met", "agent")]


# --------------------------------------------------------------------------- #
# A draft task with a person's floor
# --------------------------------------------------------------------------- #


async def test_a_floored_draft_task_is_removed_by_a_person(
    client: Any, db_session: Any
) -> None:
    """Removing a draft task takes its floor away, as clearing the floor would: a session may
    not remove one whose profile carries a floor, nor a plan that holds one. Other draft tasks
    and plans stay a session's to remove."""
    admin = await _user(db_session, "admin@e.com", UserRole.admin)
    s = await _setup(client, db_session)
    await learning_suite.set_mode(db_session, SuiteMode.connected, admin)
    await db_session.commit()
    plans = f"{API}/projects/{s['project']}/draft-plans"
    plan = (await client.post(plans, json={"title": "Refunds"}, headers=s["arch"])).json()["id"]
    tasks = f"{API}/draft-plans/{plan}/tasks"
    floored = (await client.post(tasks, json={
        "name": "Export", "profile": {"effort": "heavy", **FLOOR}},
        headers=s["arch"])).json()["id"]
    required = (await client.post(tasks, json={
        "name": "Audit", "profile": {"required": ["security"]}},
        headers=s["arch"])).json()["id"]
    plain = (await client.post(tasks, json={"name": "Docs", "profile": {"effort": "heavy"}},
                               headers=s["agent"])).json()["id"]
    bare = (await client.post(tasks, json={"name": "Notes"}, headers=s["agent"])).json()["id"]

    for task in (floored, required):
        detail = _refused(await client.delete(f"{API}/draft-tasks/{task}",
                                              headers=s["agent"]), "profile")
        assert "remove it in canopy" in detail["what_to_do"]
    _refused(await client.delete(f"{API}/draft-plans/{plan}", headers=s["agent"]), "profile")
    for task in (plain, bare):
        assert (await client.delete(f"{API}/draft-tasks/{task}",
                                    headers=s["agent"])).status_code == 204
    shown = (await client.get(f"{API}/draft-plans/{plan}", headers=s["arch"])).json()
    assert sorted(t["id"] for t in shown["tasks"]) == sorted([floored, required])

    # A person removes them; then the plan is the session's to remove.
    for task in (floored, required):
        assert (await client.delete(f"{API}/draft-tasks/{task}",
                                    headers=s["arch"])).status_code == 204
    assert (await client.delete(f"{API}/draft-plans/{plan}",
                                headers=s["agent"])).status_code == 204
    assert (await client.get(f"{API}/draft-plans/{plan}", headers=s["arch"])).status_code == 404
