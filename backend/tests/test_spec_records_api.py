"""The spec routes as records (docs/LEARNING_SUITE.md §5 and §11): stories, criteria with their
story, reference, kind, priority and design reference, a verdict's evidence and history, who
may set what, and client references on every create."""

from __future__ import annotations

from typing import Any

import pytest

from app.core.security import hash_password
from app.models.base import UserRole
from app.models.team import Engineer
from app.models.user import User

pytestmark = pytest.mark.asyncio

API = "/api/v1"


async def _user(session: Any, email: str, role: UserRole) -> None:
    user = User(email=email, hashed_password=hash_password("secret123"), role=role,
                full_name=email.split("@")[0].title())
    session.add(user)
    await session.flush()
    session.add(Engineer(name=user.full_name or email, user_id=user.id))
    await session.commit()


async def _login(client: Any, email: str) -> dict[str, str]:
    resp = await client.post(f"{API}/auth/login",
                             data={"username": email, "password": "secret123"})
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _setup(client: Any, db_session: Any) -> dict[str, Any]:
    await _user(db_session, "arch@e.com", UserRole.architect)
    await _user(db_session, "ann@e.com", UserRole.architect)
    await _user(db_session, "dev@e.com", UserRole.engineer)
    await _user(db_session, "viewer@e.com", UserRole.viewer)
    arch = await _login(client, "arch@e.com")
    token = (await client.post(f"{API}/auth/agent-token", json={}, headers=arch)).json()
    project = (await client.post(f"{API}/projects", json={"key": "PAY", "name": "Payments"},
                                 headers=arch)).json()["id"]
    return {"arch": arch, "ann": await _login(client, "ann@e.com"),
            "dev": await _login(client, "dev@e.com"),
            "viewer": await _login(client, "viewer@e.com"),
            "agent": {"Authorization": f"Bearer {token['access_token']}"}, "project": project}


async def _spec(client: Any, s: dict[str, Any], **fields: Any) -> Any:
    return await client.post(f"{API}/specs", json={
        "project_id": s["project"], "title": "Refund export", "problem": "Refunds take a week",
        **fields}, headers=s["arch"])


async def test_stories_and_criteria_as_records(client: Any, db_session: Any) -> None:
    s = await _setup(client, db_session)
    spec = (await _spec(client, s)).json()
    sid = spec["id"]

    story = await client.post(f"{API}/specs/{sid}/stories", json={
        "title": "Export refunds", "as_a": "finance lead", "i_want": "a daily refund export",
        "so_that": "I reconcile in a day"}, headers=s["arch"])
    assert story.status_code == 201, story.text
    s1 = story.json()
    assert (s1["ref"], s1["priority"]) == ("S-1", "must")
    assert s1["narrative"] == ("As a finance lead, I want a daily refund export, so that I "
                               "reconcile in a day.")
    s5 = (await client.post(f"{API}/specs/{sid}/stories", json={
        "title": "Email it", "ref": "S-5", "priority": "should"}, headers=s["arch"])).json()
    s6 = (await client.post(f"{API}/specs/{sid}/stories", json={"title": "Archive it"},
                            headers=s["arch"])).json()
    assert (s5["ref"], s6["ref"]) == ("S-5", "S-6")
    taken = await client.post(f"{API}/specs/{sid}/stories", json={"title": "x", "ref": "S-5"},
                              headers=s["arch"])
    assert (taken.status_code, taken.json()["detail"]["code"]) == (409, "ref_taken")
    # Stories and their criteria are a planner's.
    refused = await client.post(f"{API}/specs/{sid}/stories", json={"title": "x"},
                                headers=s["dev"])
    assert refused.status_code == 403

    c1 = (await client.post(f"{API}/specs/{sid}/criteria", json={
        "text": "The export lists every refund", "story_id": s1["id"], "design_ref": "D-1"},
        headers=s["arch"])).json()
    c2 = (await client.post(f"{API}/specs/{sid}/criteria", json={
        "text": "It runs in under a minute", "kind": "non_functional", "priority": "could"},
        headers=s["arch"])).json()
    c3 = (await client.post(f"{API}/specs/{sid}/criteria", json={
        "text": "The email has the file", "story_id": s5["id"]}, headers=s["arch"])).json()
    assert (c1["ref"], c2["ref"], c3["ref"]) == ("AC-1.1", "AC-0.1", "AC-5.1")
    assert (c1["effective_priority"], c2["effective_priority"], c3["effective_priority"]) == (
        "must", "could", "should")
    assert (c1["status"], c1["design_ref"], c2["kind"]) == ("open", "D-1", "non_functional")
    bad = await client.post(f"{API}/specs/{sid}/criteria", json={"text": "x", "kind": "fuzzy"},
                            headers=s["arch"])
    assert (bad.status_code, bad.json()["detail"]["code"]) == (422, "invalid_field")

    # A story's task: one of the project's leaf tasks, which then implements the spec.
    task = (await client.post(f"{API}/tasks", json={
        "project_id": s["project"], "name": "Export job", "duration": 2}, headers=s["arch"])).json()
    linked = await client.patch(f"{API}/spec-stories/{s1['id']}", json={"task_id": task["id"]},
                                headers=s["arch"])
    assert linked.status_code == 200, linked.text
    assert linked.json()["task_key"] == task["key"]
    # An update's narrative parts make the narrative, as on a create.
    reworded = await client.patch(f"{API}/spec-stories/{s6['id']}", json={
        "as_a": "auditor", "i_want": "last year's refunds kept"}, headers=s["arch"])
    assert reworded.json()["narrative"] == "As an auditor, I want last year's refunds kept."
    kept = await client.patch(f"{API}/spec-stories/{s6['id']}", json={"priority": "could"},
                              headers=s["arch"])
    assert (kept.json()["narrative"], kept.json()["priority"]) == (
        "As an auditor, I want last year's refunds kept.", "could")
    detail = (await client.get(f"{API}/specs/{sid}", headers=s["viewer"])).json()
    assert [st["ref"] for st in detail["stories"]] == ["S-1", "S-5", "S-6"]
    assert detail["stories"][0]["task_key"] == task["key"]
    assert [t["id"] for t in detail["linked_tasks"]] == [task["id"]]
    assert [c["ref"] for c in detail["criteria"]] == ["AC-1.1", "AC-0.1", "AC-5.1"]

    # Deleting a story deletes its criteria; its task stays.
    assert (await client.delete(f"{API}/spec-stories/{s5['id']}",
                                headers=s["arch"])).status_code == 204
    detail = (await client.get(f"{API}/specs/{sid}", headers=s["arch"])).json()
    assert [c["ref"] for c in detail["criteria"]] == ["AC-1.1", "AC-0.1"]


async def test_verdicts_evidence_and_history(client: Any, db_session: Any) -> None:
    s = await _setup(client, db_session)
    sid = (await _spec(client, s)).json()["id"]
    story = (await client.post(f"{API}/specs/{sid}/stories", json={"title": "Export"},
                               headers=s["arch"])).json()
    crit = (await client.post(f"{API}/specs/{sid}/criteria", json={
        "text": "Lists every refund", "story_id": story["id"]}, headers=s["arch"])).json()
    cid = crit["id"]

    # The engineer records a verdict and edits the text; the structure is a planner's.
    met = await client.patch(f"{API}/criteria/{cid}", json={"status": "met"}, headers=s["dev"])
    assert met.status_code == 200, met.text
    assert (met.json()["status"], met.json()["verified_by_kind"]) == ("met", "human")
    structural = await client.patch(f"{API}/criteria/{cid}", json={"ref": "AC-9"},
                                    headers=s["dev"])
    assert structural.status_code == 403
    assert structural.json()["detail"]["code"] == "planner_only"

    # The agent records evidence; a resend with its client reference is the same record.
    body = {"verdict": "unmet", "evidence_url": "https://ci.example.com/run/9",
            "note": "2 of 12 cases fail", "case_refs": ["V-1", "V-2"], "client_ref": "ev-1"}
    first = await client.post(f"{API}/criteria/{cid}/evidence", json=body, headers=s["agent"])
    assert first.status_code == 200, first.text
    event = first.json()["event"]
    assert (event["from_status"], event["to_status"], event["actor_kind"], event["source"]) == (
        "met", "unmet", "agent", "evidence")
    assert event["agent_token_id"] is not None and event["case_refs"] == ["V-1", "V-2"]
    assert first.json()["criterion"]["evidence_url"] == "https://ci.example.com/run/9"
    again = await client.post(f"{API}/criteria/{cid}/evidence", json=body, headers=s["agent"])
    assert again.json()["existing"] is True and again.json()["event"]["id"] == event["id"]
    # The same evidence without a reference changes nothing, and records nothing.
    plain = {k: v for k, v in body.items() if k != "client_ref"}
    same = await client.post(f"{API}/criteria/{cid}/evidence", json=plain, headers=s["agent"])
    assert same.json()["event"] is None and same.json()["existing"] is False
    # Leaving evidence out keeps it; a viewer records nothing.
    waived = await client.post(f"{API}/criteria/{cid}/evidence", json={"verdict": "waived"},
                               headers=s["arch"])
    assert waived.json()["criterion"]["evidence_note"] == "2 of 12 cases fail"
    viewer = await client.post(f"{API}/criteria/{cid}/evidence", json={"verdict": "met"},
                               headers=s["viewer"])
    assert viewer.status_code == 403

    history = (await client.get(f"{API}/criteria/{cid}/history", headers=s["viewer"])).json()
    assert [(h["from_status"], h["to_status"], h["source"]) for h in history] == [
        ("open", "met", "update"), ("met", "unmet", "evidence"), ("unmet", "waived", "evidence")]
    missing = await client.post(f"{API}/criteria/99999/evidence", json={"verdict": "met"},
                                headers=s["arch"])
    assert missing.status_code == 404

    # The spec's history: every criterion's changes in one read, oldest first, each naming
    # its criterion; another spec's stay out.
    wide = (await client.post(f"{API}/specs/{sid}/criteria", json={
        "text": "Pages load in 2s", "kind": "non_functional"}, headers=s["arch"])).json()
    await client.post(f"{API}/criteria/{wide['id']}/evidence", json={"verdict": "met"},
                      headers=s["agent"])
    other = (await _spec(client, s, title="Other")).json()["id"]
    elsewhere = (await client.post(f"{API}/specs/{other}/criteria", json={"text": "x"},
                                   headers=s["arch"])).json()
    await client.post(f"{API}/criteria/{elsewhere['id']}/evidence", json={"verdict": "met"},
                      headers=s["arch"])
    whole = (await client.get(f"{API}/specs/{sid}/history", headers=s["viewer"])).json()
    assert [(h["criterion_id"], h["to_status"], h["actor_kind"]) for h in whole] == [
        (cid, "met", "human"), (cid, "unmet", "agent"), (cid, "waived", "human"),
        (wide["id"], "met", "agent")]
    assert (await client.get(f"{API}/specs/99999/history", headers=s["viewer"])).status_code == 404


async def test_client_references_on_creates(client: Any, db_session: Any) -> None:
    s = await _setup(client, db_session)
    first = await _spec(client, s, client_ref="acme/pay:PAY-F1:spec",
                        client_namespace="learning-suite")
    assert first.status_code == 201 and first.json()["existing"] is False
    again = await _spec(client, s, client_ref="acme/pay:PAY-F1:spec",
                        client_namespace="learning-suite")
    assert again.status_code == 200
    assert again.json()["existing"] is True and again.json()["id"] == first.json()["id"]
    # Another person's session may not reuse it; another namespace is another reference.
    other = await client.post(f"{API}/specs", json={
        "project_id": s["project"], "title": "x", "problem": "y",
        "client_ref": "acme/pay:PAY-F1:spec", "client_namespace": "learning-suite"},
        headers=s["ann"])
    assert (other.status_code, other.json()["detail"]["code"]) == (409, "client_ref_taken")
    elsewhere = await _spec(client, s, client_ref="acme/pay:PAY-F1:spec")
    assert elsewhere.status_code == 201
    sid, sid2 = first.json()["id"], elsewhere.json()["id"]

    story = {"title": "Export", "client_ref": "S-1@PAY-F1"}
    made = await client.post(f"{API}/specs/{sid}/stories", json=story, headers=s["arch"])
    repeat = await client.post(f"{API}/specs/{sid}/stories", json=story, headers=s["arch"])
    assert (made.status_code, repeat.status_code) == (201, 200)
    assert repeat.json()["id"] == made.json()["id"] and repeat.json()["existing"] is True
    # The same reference on another spec names a record elsewhere: refused.
    moved = await client.post(f"{API}/specs/{sid2}/stories", json=story, headers=s["arch"])
    assert (moved.status_code, moved.json()["detail"]["code"]) == (409, "client_ref_taken")

    crit = {"text": "Lists every refund", "client_ref": "AC-1.1@PAY-F1"}
    c_made = await client.post(f"{API}/specs/{sid}/criteria", json=crit, headers=s["arch"])
    c_again = await client.post(f"{API}/specs/{sid}/criteria", json=crit, headers=s["arch"])
    assert c_again.status_code == 200 and c_again.json()["id"] == c_made.json()["id"]
    detail = (await client.get(f"{API}/specs/{sid}", headers=s["arch"])).json()
    assert len(detail["stories"]) == 1 and len(detail["criteria"]) == 1

    # Deleting the spec forgets its references: the next create makes a new record.
    assert (await client.delete(f"{API}/specs/{sid}", headers=s["arch"])).status_code == 204
    fresh = await _spec(client, s, client_ref="acme/pay:PAY-F1:spec",
                        client_namespace="learning-suite")
    assert fresh.status_code == 201 and fresh.json()["id"] != sid
    bad = await _spec(client, s, client_ref="x", client_namespace="Not Valid")
    assert (bad.status_code, bad.json()["detail"]["code"]) == (422, "invalid_client_ref")
