"""The draft plan routes as records (docs/LEARNING_SUITE.md §5.3, §5.4 and §11): a draft task's
story and profile, dependencies between draft tasks, a plan's detail with each story's task,
finalise and delegate behind the work queue's gate, and client references on the creates of a
plan, a draft task, a dependency, a feature and an ADR."""

from __future__ import annotations

from typing import Any

import pytest

from app.core.security import hash_password
from app.models.base import UserRole
from app.models.feature import FeatureFlag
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
    await _user(db_session, "admin@e.com", UserRole.admin)
    await _user(db_session, "arch@e.com", UserRole.architect)
    await _user(db_session, "ann@e.com", UserRole.architect)
    arch = await _login(client, "arch@e.com")
    token = (await client.post(f"{API}/auth/agent-token", json={}, headers=arch)).json()
    project = (await client.post(f"{API}/projects", json={"key": "PAY", "name": "Payments"},
                                 headers=arch)).json()["id"]
    spec = (await client.post(f"{API}/specs", json={
        "project_id": project, "title": "Refund export", "problem": "Slow"},
        headers=arch)).json()["id"]
    stories = [(await client.post(f"{API}/specs/{spec}/stories", json={"title": title},
                                  headers=arch)).json() for title in ("Export", "Email")]
    return {"arch": arch, "ann": await _login(client, "ann@e.com"),
            "admin": await _login(client, "admin@e.com"),
            "agent": {"Authorization": f"Bearer {token['access_token']}"},
            "project": project, "spec": spec, "stories": stories}


async def _plan(client: Any, s: dict[str, Any], who: str = "arch", **fields: Any) -> Any:
    return await client.post(f"{API}/projects/{s['project']}/draft-plans",
                             json={"title": "Refund plan", **fields}, headers=s[who])


async def _task(client: Any, s: dict[str, Any], plan: int, name: str, **fields: Any) -> Any:
    return await client.post(f"{API}/draft-plans/{plan}/tasks",
                             json={"name": name, "estimate_days": 2, **fields}, headers=s["arch"])


async def test_stories_and_dependencies_on_a_plan(client: Any, db_session: Any) -> None:
    s = await _setup(client, db_session)
    plan = (await _plan(client, s)).json()["id"]
    s1, s2 = s["stories"]
    export = (await _task(client, s, plan, "Export", story_id=s1["id"])).json()
    email = (await _task(client, s, plan, "Email", story_id=s2["id"])).json()
    runbook = (await _task(client, s, plan, "Runbook")).json()
    assert (export["story_id"], export["story_ref"]) == (s1["id"], "S-1")
    # One draft task per story; a story of another project's spec is refused.
    twice = await _task(client, s, plan, "Export again", story_id=s1["id"])
    assert (twice.status_code, twice.json()["detail"]["code"]) == (409, "story_in_plan")
    moved = await client.patch(f"{API}/draft-tasks/{runbook['id']}",
                               json={"story_id": s1["id"]}, headers=s["arch"])
    assert moved.status_code == 409
    missing = await _task(client, s, plan, "Ghost", story_id=99999)
    assert (missing.status_code, missing.json()["detail"]["code"]) == (422, "invalid_story")
    # Standalone, a profile is not kept.
    standalone = await _task(client, s, plan, "Profiled", profile={"effort": "heavy"})
    assert (standalone.status_code, standalone.json()["detail"]["code"]) == (
        409, "learning_suite_off")

    dep = await client.post(f"{API}/draft-plans/{plan}/dependencies", json={
        "predecessor_id": export["id"], "successor_id": email["id"], "type": "fs", "lag": 1},
        headers=s["arch"])
    assert dep.status_code == 201, dep.text
    assert (dep.json()["type"], dep.json()["lag"]) == ("FS", 1)
    for body, code in (
        ({"predecessor_id": export["id"], "successor_id": email["id"]}, "dependency_exists"),
        ({"predecessor_id": email["id"], "successor_id": export["id"]}, "dependency_cycle"),
        ({"predecessor_id": export["id"], "successor_id": export["id"]}, "invalid_dependency"),
        ({"predecessor_id": export["id"], "successor_id": runbook["id"], "type": "XX"},
         "invalid_dependency"),
    ):
        refused = await client.post(f"{API}/draft-plans/{plan}/dependencies", json=body,
                                    headers=s["arch"])
        assert refused.json()["detail"]["code"] == code, body
    second = await client.post(f"{API}/draft-plans/{plan}/dependencies", json={
        "predecessor_id": email["id"], "successor_id": runbook["id"]}, headers=s["arch"])
    assert second.status_code == 201

    detail = (await client.get(f"{API}/draft-plans/{plan}", headers=s["arch"])).json()
    assert [(d["predecessor_id"], d["successor_id"]) for d in detail["dependencies"]] == [
        (export["id"], email["id"]), (email["id"], runbook["id"])]
    assert [(st["ref"], st["draft_task_id"], st["task_id"]) for st in detail["stories"]] == [
        ("S-1", export["id"], None), ("S-2", email["id"], None)]

    # Deleting a draft task takes its dependencies.
    assert (await client.delete(f"{API}/draft-tasks/{runbook['id']}",
                                headers=s["arch"])).status_code == 204
    detail = (await client.get(f"{API}/draft-plans/{plan}", headers=s["arch"])).json()
    assert len(detail["dependencies"]) == 1
    removed = await client.delete(f"{API}/draft-dependencies/{dep.json()['id']}",
                                  headers=s["arch"])
    assert removed.status_code == 204
    detail = (await client.get(f"{API}/draft-plans/{plan}", headers=s["arch"])).json()
    assert detail["dependencies"] == []


async def test_finalise_and_delegate(client: Any, db_session: Any) -> None:
    s = await _setup(client, db_session)
    plan = (await _plan(client, s)).json()["id"]
    s1, _ = s["stories"]
    export = (await _task(client, s, plan, "Export", story_id=s1["id"])).json()
    email = (await _task(client, s, plan, "Email")).json()
    await client.post(f"{API}/draft-plans/{plan}/dependencies", json={
        "predecessor_id": export["id"], "successor_id": email["id"]}, headers=s["arch"])

    # An agent never finalises; delegating needs the work queue's gate.
    refused = await client.post(f"{API}/draft-plans/{plan}/finalize", json={},
                                headers=s["agent"])
    assert refused.status_code == 403
    flag = FeatureFlag(key="ai.work_queue", enabled=False)
    db_session.add(flag)
    await db_session.commit()
    gated = await client.post(f"{API}/draft-plans/{plan}/finalize", json={"delegate": True},
                              headers=s["arch"])
    assert (gated.status_code, gated.json()["detail"]["code"]) == (403, "feature_disabled")
    await db_session.delete(flag)
    await db_session.commit()

    done = await client.post(f"{API}/draft-plans/{plan}/finalize",
                             json={"delegate": True, "open_intake": True}, headers=s["arch"])
    assert done.status_code == 200, done.text
    links = done.json()["links"]
    assert (links["dependencies"], links["delegated"], links["intake"]) == (1, 2, "on")
    assert links["stories"] == ["S-1 → PAY-1"]
    detail = (await client.get(f"{API}/draft-plans/{plan}", headers=s["arch"])).json()
    assert [(st["ref"], st["task_key"]) for st in detail["stories"]] == [("S-1", "PAY-1")]
    assert [t["task_key"] for t in detail["tasks"]] == ["PAY-1", "PAY-2"]
    spec = (await client.get(f"{API}/specs/{s['spec']}", headers=s["arch"])).json()
    assert spec["stories"][0]["task_key"] == "PAY-1"
    assert {t["name"] for t in spec["linked_tasks"]} == {"Export"}


async def test_client_references_on_plans_features_and_decisions(
    client: Any, db_session: Any
) -> None:
    s = await _setup(client, db_session)
    first = await _plan(client, s, client_ref="acme/pay:PAY-F1:plan")
    again = await _plan(client, s, client_ref="acme/pay:PAY-F1:plan")
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.json()["existing"] is True and again.json()["id"] == first.json()["id"]
    taken = await _plan(client, s, "ann", client_ref="acme/pay:PAY-F1:plan")
    assert (taken.status_code, taken.json()["detail"]["code"]) == (409, "client_ref_taken")
    plan = first.json()["id"]

    a = (await _task(client, s, plan, "Export", client_ref="T-1")).json()
    b = await _task(client, s, plan, "Export", client_ref="T-1")
    assert b.status_code == 200 and b.json()["id"] == a["id"] and b.json()["existing"]
    c = (await _task(client, s, plan, "Email", client_ref="T-2")).json()
    body = {"predecessor_id": a["id"], "successor_id": c["id"], "client_ref": "D-1"}
    d1 = await client.post(f"{API}/draft-plans/{plan}/dependencies", json=body,
                           headers=s["arch"])
    d2 = await client.post(f"{API}/draft-plans/{plan}/dependencies", json=body,
                           headers=s["arch"])
    assert (d1.status_code, d2.status_code) == (201, 200)
    assert d2.json()["existing"] is True and d2.json()["id"] == d1.json()["id"]

    # Deleting the plan forgets its references.
    assert (await client.delete(f"{API}/draft-plans/{plan}", headers=s["arch"])).status_code \
        == 204
    fresh = await _plan(client, s, client_ref="acme/pay:PAY-F1:plan")
    assert fresh.status_code == 201

    idea = {"title": "Faster refunds", "idea": "Refunds take five days.",
            "client_ref": "acme/pay:PAY-F1", "client_namespace": "learning-suite"}
    f1 = await client.post(f"{API}/projects/{s['project']}/features", json=idea,
                           headers=s["agent"])
    f2 = await client.post(f"{API}/projects/{s['project']}/features", json=idea,
                           headers=s["agent"])
    assert (f1.status_code, f2.status_code) == (201, 200), f1.text
    assert f2.json()["existing"] is True and f2.json()["key"] == f1.json()["key"]

    adr = {"project_id": s["project"], "title": "Queue the exports", "client_ref": "D-1@PAY-F1"}
    r1 = await client.post(f"{API}/architecture/adrs", json=adr, headers=s["arch"])
    r2 = await client.post(f"{API}/architecture/adrs", json=adr, headers=s["arch"])
    assert (r1.status_code, r2.status_code) == (201, 200), r1.text
    assert r2.json()["existing"] is True and r2.json()["number"] == r1.json()["number"]


_VOCABULARY: dict[str, Any] = {
    "levels": ["light", "medium", "heavy"],
    "kits": {"pythonic": {"lenses": ["typing"], "modes": ["review"]},
             "shell": {"lenses": ["quoting"], "modes": ["review"]}},
}


async def _handshake(client: Any, s: dict[str, Any], vocabulary: dict[str, Any]) -> None:
    resp = await client.post(f"{API}/integrations/learning-suite/handshake", json={
        "suite": {"name": "review-context", "version": "0.34.1"}, "contract": "2.3",
        "vocabulary": vocabulary, "repo": "acme/pay"}, headers=s["arch"])
    assert resp.status_code == 200 and resp.json()["mode"] == "connected", resp.text


async def test_a_draft_profile_is_refused_only_for_what_a_write_adds(
    client: Any, db_session: Any,
) -> None:
    """A draft task's profile is checked as a scope's own is: only the problems a write adds
    over the draft task's current profile are refused. Re-sending a profile unchanged after
    the suite's vocabulary lost a name it uses saves; a create, or a new unknown name, does
    not. A kit bound in another session (left out of the last handshake) is still known."""
    s = await _setup(client, db_session)
    on = await client.put(f"{API}/admin/learning-suite", json={"mode": "connected"},
                          headers=s["admin"])
    assert on.status_code == 200, on.text
    await _handshake(client, s, _VOCABULARY)
    plan = (await _plan(client, s)).json()["id"]
    profile = {"kits": ["pythonic"], "skip": ["pythonic.typing"]}
    created = await _task(client, s, plan, "Export", profile=profile)
    assert created.status_code == 201, created.text
    draft = created.json()["id"]

    # A session whose `pythonic` lists no lens, and without the bound `shell` kit.
    await _handshake(client, s, {**_VOCABULARY, "kits": {
        "pythonic": {"lenses": [], "modes": ["review"]}}})
    resent = await client.patch(f"{API}/draft-tasks/{draft}",
                                json={"name": "Export v2", "profile": profile},
                                headers=s["arch"])
    assert resent.status_code == 200, resent.text
    assert resent.json()["profile"] == profile
    worse = await client.patch(f"{API}/draft-tasks/{draft}", json={"profile": {
        **profile, "skip": ["pythonic.typing", "pythonic.nope"]}}, headers=s["arch"])
    assert worse.status_code == 422
    assert worse.json()["detail"]["problems"] == [
        {"field": "skip", "value": "pythonic.nope", "problem": "unknown"}]
    fresh = await _task(client, s, plan, "Email", profile=profile)
    assert fresh.status_code == 422
    assert fresh.json()["detail"]["problems"] == [
        {"field": "skip", "value": "pythonic.typing", "problem": "unknown"}]
    bound = await _task(client, s, plan, "Deploy script",
                        profile={"kits": ["pythonic", "shell"], "skip": ["shell.quoting"]})
    assert bound.status_code == 201, bound.text
