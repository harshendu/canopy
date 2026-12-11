"""The spec routes as records (docs/LEARNING_SUITE.md §5 and §11): stories, criteria with their
story, reference, kind, priority and design reference, a verdict's evidence and history, who
may set what, and client references on every create. Evidence and its history stay bounded,
and a story's task takes the right a task's spec does (the C3 review). Every structural spec
write is a planning write on the spec's project, and a spec's bundle carries evidence in
short (its second round)."""

from __future__ import annotations

from typing import Any

import pytest
from sqlmodel import select

from app.core.security import hash_password
from app.models.base import UserRole
from app.models.project import Project, Task
from app.models.team import Engineer
from app.models.user import User
from app.services import specs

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
    assert [(h["from_status"], h["to_status"], h["source"]) for h in history["events"]] == [
        ("open", "met", "update"), ("met", "unmet", "evidence"), ("unmet", "waived", "evidence")]
    assert history["next_cursor"] is None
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
    assert [(h["criterion_id"], h["to_status"], h["actor_kind"]) for h in whole["events"]] == [
        (cid, "met", "human"), (cid, "unmet", "agent"), (cid, "waived", "human"),
        (wide["id"], "met", "agent")]
    # The spec's bundle carries each criterion's latest changes.
    bundle = (await client.get(f"{API}/specs/{sid}", headers=s["viewer"])).json()
    assert [(c["id"], len(c["history"]), c["history_omitted"]) for c in bundle["criteria"]] == [
        (cid, 3, 0), (wide["id"], 1, 0)]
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


async def test_a_storys_task_takes_the_right_a_tasks_spec_does(
    client: Any, db_session: Any
) -> None:
    """Giving a story its task makes the task implement the spec: the same right as `PATCH
    /tasks/{id} {spec_id}`, a planner who may edit the task's project. A task of another project
    than the spec's is refused, whoever asks."""
    s = await _setup(client, db_session)
    owner = (await db_session.execute(
        select(Engineer).where(Engineer.name == "Arch"))).scalars().one()
    project = await db_session.get(Project, s["project"])
    assert project is not None
    project.owner_engineer_id = owner.id  # the project has an owner: they plan it, Ann does not
    await db_session.commit()
    task = (await client.post(f"{API}/tasks", json={
        "project_id": s["project"], "name": "Refunds", "duration": 2}, headers=s["arch"])).json()
    sid = (await _spec(client, s)).json()["id"]
    story = (await client.post(f"{API}/specs/{sid}/stories", json={"title": "Export"},
                               headers=s["arch"])).json()

    direct = await client.patch(f"{API}/tasks/{task['id']}", json={"spec_id": sid},
                                headers=s["ann"])
    assert direct.status_code == 403
    through_story = await client.patch(f"{API}/spec-stories/{story['id']}",
                                       json={"task_id": task["id"]}, headers=s["ann"])
    assert through_story.status_code == 403
    assert through_story.json()["detail"]["code"] == "not_initiative_lead"
    new_story = await client.post(f"{API}/specs/{sid}/stories", json={
        "title": "Email", "task_id": task["id"]}, headers=s["ann"])
    assert new_story.status_code == 403
    db_session.expire_all()
    stored = await db_session.get(Task, task["id"])
    assert stored is not None and stored.spec_id is None

    other = (await client.post(f"{API}/projects", json={"key": "OPS", "name": "Operations"},
                               headers=s["arch"])).json()["id"]
    elsewhere = (await client.post(f"{API}/tasks", json={
        "project_id": other, "name": "Pager rota", "duration": 1}, headers=s["arch"])).json()
    refused = await client.patch(f"{API}/spec-stories/{story['id']}",
                                 json={"task_id": elsewhere["id"]}, headers=s["arch"])
    assert refused.status_code == 422
    assert refused.json()["detail"]["code"] == "invalid_task"
    owned = await client.patch(f"{API}/spec-stories/{story['id']}",
                               json={"task_id": task["id"]}, headers=s["arch"])
    assert owned.status_code == 200 and owned.json()["task_id"] == task["id"]


async def test_evidence_and_its_history_stay_bounded(client: Any, db_session: Any) -> None:
    """Each piece of evidence has a bound, and a read of the history is bounded however much
    was recorded: the spec's bundle carries each criterion's last 5 events with a count of the
    rest, and the history reads in pages."""
    s = await _setup(client, db_session)
    sid = (await _spec(client, s)).json()["id"]
    cid = (await client.post(f"{API}/specs/{sid}/criteria", json={"text": "Lists every refund"},
                             headers=s["arch"])).json()["id"]

    async def evidence(body: dict[str, Any]) -> Any:
        return await client.post(f"{API}/criteria/{cid}/evidence",
                                 json={"verdict": "met", **body}, headers=s["agent"])

    huge = await evidence({"case_refs": ["V-" + "x" * 50_000]})
    assert huge.status_code == 422
    assert (huge.json()["detail"]["code"], huge.json()["detail"]["field"]) == (
        "invalid_field", "case_refs")
    assert (await evidence({"case_refs": [f"V-{n}" for n in range(101)]})).status_code == 422
    assert (await evidence({"case_refs": ["V-1", " "]})).status_code == 422
    assert (await evidence({"note": "n" * 4001})).status_code == 422
    assert (await evidence({"evidence_url": "https://ci.example.com/" + "r" * 2048})
            ).status_code == 422

    # The largest evidence there is, a dozen times over.
    widest = {"evidence_url": "https://ci.example.com/" + "r" * 2000,
              "case_refs": [f"V-{n}-" + "c" * 120 for n in range(100)]}
    for n in range(12):
        made = await client.post(f"{API}/criteria/{cid}/evidence", json={
            "verdict": "unmet" if n % 2 else "met", "note": f"{n}" + "n" * 3990, **widest},
            headers=s["agent"])
        assert made.status_code == 200, made.text[:300]
    bundle = await client.get(f"{API}/specs/{sid}", headers=s["viewer"])
    criterion = bundle.json()["criteria"][0]
    assert (len(criterion["history"]), criterion["history_omitted"]) == (5, 7)
    assert [e["evidence_note"][:2] for e in criterion["history"]] == [
        "7n", "8n", "9n", "10", "11"]
    # In short: the link once, five notes of 280 characters, the case references counted
    # (whole, the criterion and its last 5 events were ~115 KB).
    assert len(bundle.content) < 8_000
    lean = (await client.get(f"{API}/specs/{sid}", params={"history": "false"},
                             headers=s["viewer"])).json()
    assert lean["criteria"][0]["history"] is None

    pages, cursor = [], None
    while True:
        params: dict[str, Any] = {"limit": 5} | ({"cursor": cursor} if cursor else {})
        page = (await client.get(f"{API}/specs/{sid}/history", params=params,
                                 headers=s["viewer"])).json()
        pages.append([e["evidence_note"][:2] for e in page["events"]])
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert [len(p) for p in pages] == [5, 5, 2]
    assert pages[0][0] == "0n" and pages[-1][-1] == "11"
    for limit in (0, 1001):
        assert (await client.get(f"{API}/criteria/{cid}/history", params={"limit": limit},
                                 headers=s["viewer"])).status_code == 422


async def test_evidence_links_are_http_only(client: Any, db_session: Any) -> None:
    """An evidence link is shown as a link, so it is an http(s) one, as a feature's source is."""
    s = await _setup(client, db_session)
    sid = (await _spec(client, s)).json()["id"]
    cid = (await client.post(f"{API}/specs/{sid}/criteria", json={"text": "Lists every refund"},
                             headers=s["arch"])).json()["id"]
    for link in ("javascript:alert(document.cookie)", "data:text/html,<b>hi</b>",
                 "ftp://files.example.com/run-9", "https://ci.example.com/run 9"):
        refused = await client.post(f"{API}/criteria/{cid}/evidence", json={
            "verdict": "met", "evidence_url": link}, headers=s["agent"])
        assert refused.status_code == 422, link
        assert (refused.json()["detail"]["code"], refused.json()["detail"]["field"]) == (
            "invalid_field", "evidence_url")
    criterion = (await client.get(f"{API}/specs/{sid}", headers=s["viewer"])).json()["criteria"][0]
    assert (criterion["status"], criterion["evidence_url"]) == ("open", None)
    taken = await client.post(f"{API}/criteria/{cid}/evidence", json={
        "verdict": "met", "evidence_url": " https://ci.example.com/run/9 "}, headers=s["agent"])
    assert taken.status_code == 200, taken.text
    assert taken.json()["criterion"]["evidence_url"] == "https://ci.example.com/run/9"


async def test_structural_spec_writes_are_the_projects_planners(
    client: Any, db_session: Any
) -> None:
    """Every structural spec write is a planning write on the spec's project, and on the
    project of a task it links or unlinks: a planner who does not plan the project cannot take
    a story's task away, move or delete a criterion, or delete the story or the spec — each
    would change what the task's sign-off asks. Verdicts, evidence and a criterion's text stay
    any contributor's, and a project with no owners and no team keeps the plain role rules
    (the C3 review's second round)."""
    s = await _setup(client, db_session)
    owner = (await db_session.execute(
        select(Engineer).where(Engineer.name == "Arch"))).scalars().one()
    project = await db_session.get(Project, s["project"])
    assert project is not None
    project.owner_engineer_id = owner.id  # Arch plans PAY; Ann, an architect too, does not
    await db_session.commit()
    task = (await client.post(f"{API}/tasks", json={
        "project_id": s["project"], "name": "Refunds", "duration": 2}, headers=s["arch"])).json()
    sid = (await _spec(client, s)).json()["id"]
    story = (await client.post(f"{API}/specs/{sid}/stories", json={
        "title": "Export", "task_id": task["id"]}, headers=s["arch"])).json()
    other = (await client.post(f"{API}/specs/{sid}/stories", json={"title": "Email"},
                               headers=s["arch"])).json()
    crit = (await client.post(f"{API}/specs/{sid}/criteria", json={
        "text": "Lists every refund", "story_id": story["id"]}, headers=s["arch"])).json()

    async def sign_off() -> list[int | None]:
        db_session.expire_all()
        stored = await db_session.get(Task, task["id"])
        assert stored is not None
        return [c.id for c in await specs.criteria_for_task(db_session, stored)]

    assert await sign_off() == [crit["id"]]
    writes: list[tuple[str, str, dict[str, Any] | None]] = [
        ("POST", "/specs", {"project_id": s["project"], "title": "T", "problem": "p"}),
        ("PATCH", f"/specs/{sid}", {"title": "Renamed"}),
        ("POST", f"/specs/{sid}/stories", {"title": "Archive"}),
        ("PATCH", f"/spec-stories/{story['id']}", {"task_id": None}),
        ("PATCH", f"/spec-stories/{other['id']}", {"task_id": task["id"]}),
        ("PATCH", f"/spec-stories/{story['id']}", {"title": "Renamed"}),
        ("POST", f"/specs/{sid}/criteria", {"text": "Emails it", "story_id": story["id"]}),
        ("PATCH", f"/criteria/{crit['id']}", {"story_id": other["id"]}),
        ("PATCH", f"/criteria/{crit['id']}", {"ref": "AC-9"}),
        ("DELETE", f"/criteria/{crit['id']}", None),
        ("DELETE", f"/spec-stories/{story['id']}", None),
        ("DELETE", f"/specs/{sid}", None),
    ]
    for method, path, body in writes:
        resp = await client.request(method, f"{API}{path}", json=body, headers=s["ann"])
        assert resp.status_code == 403, (method, path, resp.text)
        assert resp.json()["detail"]["code"] == "not_initiative_lead", (method, path)
    assert await sign_off() == [crit["id"]]
    bundle = (await client.get(f"{API}/specs/{sid}", headers=s["viewer"])).json()
    assert [(st["title"], st["task_id"]) for st in bundle["stories"]] == [
        ("Export", task["id"]), ("Email", None)]

    # A contributor's writes stay open: the criterion's text, its verdict and evidence.
    text = await client.patch(f"{API}/criteria/{crit['id']}",
                              json={"text": "Lists every refund, daily"}, headers=s["ann"])
    assert text.status_code == 200, text.text
    for who in ("ann", "dev"):
        verdict = await client.post(f"{API}/criteria/{crit['id']}/evidence",
                                    json={"verdict": "met", "note": f"checked by {who}"},
                                    headers=s[who])
        assert verdict.status_code == 200, verdict.text
    moved = await client.patch(f"{API}/criteria/{crit['id']}", json={"story_id": other["id"]},
                               headers=s["dev"])
    assert (moved.status_code, moved.json()["detail"]["code"]) == (403, "planner_only")
    # The project's planner may.
    cleared = await client.patch(f"{API}/spec-stories/{story['id']}", json={"task_id": None},
                                 headers=s["arch"])
    assert cleared.status_code == 200 and cleared.json()["task_id"] is None
    assert await sign_off() == []

    # No owners and no team: the plain role rules, so Ann plans a project nobody owns.
    ops = (await client.post(f"{API}/projects", json={"key": "OPS", "name": "Operations"},
                             headers=s["arch"])).json()["id"]
    rota = (await client.post(f"{API}/tasks", json={
        "project_id": ops, "name": "Pager rota", "duration": 1}, headers=s["arch"])).json()
    ops_spec = await client.post(f"{API}/specs", json={
        "project_id": ops, "title": "Paging", "problem": "Nobody is paged"}, headers=s["ann"])
    assert ops_spec.status_code == 201, ops_spec.text
    ops_sid = ops_spec.json()["id"]
    ops_story = await client.post(f"{API}/specs/{ops_sid}/stories", json={
        "title": "Rota", "task_id": rota["id"]}, headers=s["ann"])
    assert ops_story.status_code == 201, ops_story.text
    unlinked = await client.patch(f"{API}/spec-stories/{ops_story.json()['id']}",
                                  json={"task_id": None}, headers=s["ann"])
    assert unlinked.status_code == 200
    assert (await client.delete(f"{API}/specs/{ops_sid}", headers=s["ann"])).status_code == 204

    # A task of another project implementing the spec: deleting the spec unlinks it, so it
    # takes the right to plan that project too.
    elsewhere = (await client.post(f"{API}/specs", json={
        "project_id": ops, "title": "Rota", "problem": "p"}, headers=s["ann"])).json()["id"]
    linked = await client.patch(f"{API}/tasks/{task['id']}", json={"spec_id": elsewhere},
                                headers=s["arch"])
    assert linked.status_code == 200, linked.text
    refused = await client.delete(f"{API}/specs/{elsewhere}", headers=s["ann"])
    assert (refused.status_code, refused.json()["detail"]["code"]) == (
        403, "not_initiative_lead")
    assert (await client.delete(f"{API}/specs/{elsewhere}", headers=s["arch"])).status_code == 204


async def test_a_specs_bundle_carries_evidence_in_short(client: Any, db_session: Any) -> None:
    """A criterion at the maximum evidence sizes adds under 4 KB to its spec's bundle (REST,
    so `get_spec`): notes cut to 280 characters, case references as a count, links kept — an
    event's own when it is not the criterion's current one. The history routes keep the
    whole events (the C3 review's second round)."""
    s = await _setup(client, db_session)
    sid = (await _spec(client, s)).json()["id"]
    before = len((await client.get(f"{API}/specs/{sid}", headers=s["viewer"])).content)
    cid = (await client.post(f"{API}/specs/{sid}/criteria", json={"text": "Lists every refund"},
                             headers=s["arch"])).json()["id"]
    link = "https://ci.example.com/" + "r" * 2025  # 2048 characters
    refs = [f"V-{n:03d}-" + "c" * 122 for n in range(100)]  # 128 characters each
    made = await client.post(f"{API}/criteria/{cid}/evidence", json={
        "verdict": "met", "evidence_url": link, "note": "n" * 4000, "case_refs": refs},
        headers=s["agent"])
    assert made.status_code == 200, made.text[:300]
    assert made.json()["criterion"]["case_refs"] == refs  # the write answers it whole
    bundle = await client.get(f"{API}/specs/{sid}", headers=s["viewer"])
    assert len(bundle.content) - before < 4096
    criterion = bundle.json()["criteria"][0]
    assert (criterion["evidence_url"], criterion["evidence_note"],
            criterion["evidence_note_cut"]) == (link, "n" * 280, True)
    assert (criterion["case_refs"], criterion["case_refs_count"]) == (None, 100)
    [event] = criterion["history"]
    assert (event["evidence_url"], event["evidence_url_current"]) == (None, True)
    assert (event["evidence_note"], event["evidence_note_cut"], event["case_refs_count"]) == (
        "n" * 280, True, 100)
    assert "case_refs" not in event

    # A new link: the older event keeps its own, and the case references stay counted.
    other = "https://ci.example.com/run/2"
    await client.post(f"{API}/criteria/{cid}/evidence", json={
        "verdict": "unmet", "evidence_url": other, "note": "Two refunds missing"},
        headers=s["agent"])
    criterion = (await client.get(f"{API}/specs/{sid}", headers=s["viewer"])).json()[
        "criteria"][0]
    assert [(e["evidence_url"], e["evidence_url_current"]) for e in criterion["history"]] == [
        (link, False), (None, True)]
    assert (criterion["evidence_url"], criterion["evidence_note"],
            criterion["evidence_note_cut"], criterion["case_refs_count"]) == (
        other, "Two refunds missing", False, 100)

    # The whole events: both history routes.
    for path in (f"/criteria/{cid}/history", f"/specs/{sid}/history"):
        first = (await client.get(f"{API}{path}", headers=s["viewer"])).json()["events"][0]
        assert (first["evidence_url"], len(first["evidence_note"]), first["case_refs"]) == (
            link, 4000, refs)
