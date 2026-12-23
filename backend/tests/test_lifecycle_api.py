"""The feature lifecycle's routes — docs/LEARNING_SUITE.md §4 and §11: the board and an idea,
the cockpit, editing, moving past the exit checks, the people's decisions, the history, the
gate, a feature named by specs, plans and decisions, a feature's profile and an initiative's
strip."""

from __future__ import annotations

from typing import Any

import pytest

from app.core.security import hash_password
from app.models.base import UserRole
from app.models.team import Engineer
from app.models.user import User
from app.services import client_refs

pytestmark = pytest.mark.asyncio

API = "/api/v1"


async def _user(session: Any, email: str, role: UserRole, engineer: bool = True) -> None:
    user = User(email=email, hashed_password=hash_password("secret123"), role=role,
                full_name=email.split("@")[0].title())
    session.add(user)
    await session.flush()
    if engineer:
        session.add(Engineer(name=user.full_name or email, user_id=user.id))
    await session.commit()


async def _login(client: Any, email: str) -> dict[str, str]:
    resp = await client.post(f"{API}/auth/login",
                             data={"username": email, "password": "secret123"})
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _agent(client: Any, headers: dict[str, str]) -> dict[str, str]:
    token = (await client.post(f"{API}/auth/agent-token", json={}, headers=headers)).json()
    return {"Authorization": f"Bearer {token['access_token']}"}


async def _setup(client: Any, db_session: Any) -> dict[str, Any]:
    await _user(db_session, "admin@e.com", UserRole.admin)
    await _user(db_session, "arch@e.com", UserRole.architect)
    await _user(db_session, "dev@e.com", UserRole.engineer)
    await _user(db_session, "ann@e.com", UserRole.engineer)
    await _user(db_session, "viewer@e.com", UserRole.viewer, engineer=False)
    admin = await _login(client, "admin@e.com")
    initiative = (await client.post(f"{API}/initiatives", json={"key": "CHK", "name": "Checkout"},
                                    headers=admin)).json()["id"]
    pay = (await client.post(f"{API}/projects", json={"key": "PAY", "name": "Payments",
                                                      "initiative_id": initiative},
                             headers=admin)).json()["id"]
    web = (await client.post(f"{API}/projects", json={"key": "WEB", "name": "Storefront",
                                                      "initiative_id": initiative},
                             headers=admin)).json()["id"]
    arch = await _login(client, "arch@e.com")
    return {"admin": admin, "arch": arch, "arch_agent": await _agent(client, arch),
            "dev": await _login(client, "dev@e.com"), "ann": await _login(client, "ann@e.com"),
            "viewer": await _login(client, "viewer@e.com"), "pay": pay, "web": web,
            "initiative": initiative}


async def _idea(client: Any, s: dict[str, Any], who: str = "arch", **fields: Any) -> dict:
    body = {"title": "Faster refunds", "idea": "Refunds take five days.",
            "for_whom": "Shoppers who return items", **fields}
    resp = await client.post(f"{API}/projects/{s['pay']}/features", json=body, headers=s[who])
    assert resp.status_code == 201, resp.text
    return resp.json()


async def test_the_board_and_an_idea(client: Any, db_session: Any) -> None:
    s = await _setup(client, db_session)
    first = await _idea(client, s)
    assert (first["key"], first["stage"], first["state"]) == ("PAY-F1", "idea", "active")
    assert first["owner_name"] == "Arch"  # the caller's engineer record
    assert [st["stage"] for st in first["stages"]][:3] == ["idea", "requirements", "design"]
    assert first["can"]["edit"] and first["can"]["delete"] and not first["can"]["close"]
    # Any contributor adds an idea, a session too; a viewer does not.
    second = await _idea(client, s, who="dev", title="Gift wrap")
    assert second["key"] == "PAY-F2" and second["owner_name"] == "Dev"
    assert (await _idea(client, s, who="arch_agent", title="Saved cards"))["key"] == "PAY-F3"
    refused = await client.post(f"{API}/projects/{s['pay']}/features", json={"title": "No"},
                                headers=s["viewer"])
    assert refused.status_code == 403 and refused.json()["detail"]["code"] == "not_permitted"
    # The stage and the state are never written by a create or an edit.
    bad = await client.post(f"{API}/projects/{s['pay']}/features",
                            json={"title": "Sneaky", "stage": "build"}, headers=s["arch"])
    assert bad.status_code == 422

    board = (await client.get(f"{API}/projects/{s['pay']}/features", headers=s["viewer"])).json()
    assert [c["stage"] for c in board["columns"]] == [
        "idea", "requirements", "design", "plan", "build", "review", "verify", "release",
        "learn"]
    assert [f["key"] for f in board["features"]] == ["PAY-F1", "PAY-F2", "PAY-F3"]
    card = board["features"][0]
    assert {c["key"] for c in card["checks"]} == {"owner_set", "problem_stated", "outcome_named"}
    assert card["next_step"]["text"]
    by_key = (await client.get(f"{API}/lifecycle/features/pay-f1", headers=s["viewer"])).json()
    by_id = (await client.get(f"{API}/lifecycle/features/{first['id']}",
                              headers=s["viewer"])).json()
    assert by_key["id"] == by_id["id"] == first["id"]
    assert by_key["can"]["edit"] is False  # a viewer
    missing = await client.get(f"{API}/lifecycle/features/PAY-F99", headers=s["arch"])
    assert missing.status_code == 404


async def test_editing_is_the_owners_or_a_planners(client: Any, db_session: Any) -> None:
    s = await _setup(client, db_session)
    feature = await _idea(client, s, who="dev")
    ref = feature["key"]
    mine = await client.patch(f"{API}/lifecycle/features/{ref}", json={"size": "m"},
                              headers=s["dev"])
    assert mine.status_code == 200 and mine.json()["size"] == "m"
    other = await client.patch(f"{API}/lifecycle/features/{ref}", json={"size": "l"},
                               headers=s["ann"])
    assert other.status_code == 403 and other.json()["detail"]["code"] == "not_permitted"
    planner = await client.patch(f"{API}/lifecycle/features/{ref}",
                                 json={"no_outcome": True, "why_now": "Peak season"},
                                 headers=s["arch"])
    assert planner.status_code == 200 and planner.json()["no_outcome"] is True
    for bad in ({"stage": "build"}, {"state": "closed"}, {"size": "huge"}):
        resp = await client.patch(f"{API}/lifecycle/features/{ref}", json=bad, headers=s["arch"])
        assert resp.status_code == 422, bad


async def test_advancing_past_the_checks(client: Any, db_session: Any) -> None:
    """At medium (standalone), a failing record check is recorded and does not block; an
    approval waits for the approval or a "go on", which a session may send."""
    s = await _setup(client, db_session)
    ref = (await _idea(client, s, outcome_id=None))["key"]
    moved = await client.post(f"{API}/lifecycle/features/{ref}/advance", json={},
                              headers=s["arch"])
    assert moved.status_code == 200, moved.text
    body = moved.json()
    assert body["feature"]["stage"] == "requirements"
    assert body["event"]["move"] == "advanced" and body["event"]["actor"] == "Arch"
    assert [c["key"] for c in body["recorded"]] == ["outcome_named"]

    held = await client.post(f"{API}/lifecycle/features/{ref}/advance", json={},
                             headers=s["arch_agent"])
    assert held.status_code == 409
    detail = held.json()["detail"]
    assert detail["code"] == "exit_checks_failing" and detail["target"] == "design"
    assert "prd_approved" in {c["key"] for c in detail["checks"]}
    go_on = await client.post(f"{API}/lifecycle/features/{ref}/advance",
                              json={"go_on": True, "note": "The PM said go on in the chat"},
                              headers=s["arch_agent"])
    assert go_on.status_code == 200, go_on.text
    event = go_on.json()["event"]
    assert event["actor"] == "Arch (agent)" and event["to_stage"] == "design"
    assert {w["check"] for w in event["waived"]} >= {"prd_approved"}
    assert {w["kind"] for w in event["waived"] if w["check"] == "prd_approved"} == {"go_on"}

    # A waiver for a check that is not there, and a target that is behind.
    wrong = await client.post(f"{API}/lifecycle/features/{ref}/advance",
                              json={"waive": [{"check": "nope", "reason": "x"}]},
                              headers=s["arch"])
    assert wrong.status_code == 422 and wrong.json()["detail"]["code"] == "invalid_waiver"
    behind = await client.post(f"{API}/lifecycle/features/{ref}/advance",
                               json={"target": "idea"}, headers=s["arch"])
    assert behind.status_code == 422


async def test_the_peoples_decisions(client: Any, db_session: Any) -> None:
    """Abandoning and deleting are a person's; a session reopens, pauses and resumes."""
    s = await _setup(client, db_session)
    ref = (await _idea(client, s))["key"]
    await client.post(f"{API}/lifecycle/features/{ref}/advance", json={}, headers=s["arch"])
    back = await client.post(f"{API}/lifecycle/features/{ref}/reopen",
                             json={"target": "idea", "reason": "The problem changed"},
                             headers=s["arch_agent"])
    assert back.status_code == 200 and back.json()["feature"]["stage"] == "idea"
    no_reason = await client.post(f"{API}/lifecycle/features/{ref}/reopen",
                                  json={"target": "idea", "reason": ""}, headers=s["arch"])
    assert no_reason.status_code == 422
    paused = await client.post(f"{API}/lifecycle/features/{ref}/state",
                               json={"action": "pause", "reason": "After peak"},
                               headers=s["arch_agent"])
    assert paused.json()["feature"]["state"] == "paused"
    assert paused.json()["feature"]["next_step"]["action"] == "resume"
    resumed = await client.post(f"{API}/lifecycle/features/{ref}/state",
                                json={"action": "resume"}, headers=s["arch_agent"])
    assert resumed.json()["feature"]["state"] == "active"
    early = await client.post(f"{API}/lifecycle/features/{ref}/state", json={"action": "close"},
                              headers=s["arch"])
    assert early.status_code == 409 and early.json()["detail"]["code"] == "not_in_learn"

    for path, method, body in (
        (f"/lifecycle/features/{ref}/state", "post", {"action": "abandon", "reason": "Dropped"}),
        (f"/lifecycle/features/{ref}", "delete", None),
    ):
        call = getattr(client, method)
        kwargs: dict[str, Any] = {"headers": s["arch_agent"]}
        if body is not None:
            kwargs["json"] = body
        refused = await call(f"{API}{path}", **kwargs)
        assert refused.status_code == 403 and refused.json()["detail"]["code"] == "human_only"
    abandoned = await client.post(f"{API}/lifecycle/features/{ref}/state",
                                  json={"action": "abandon", "reason": "Dropped"},
                                  headers=s["arch"])
    assert abandoned.json()["feature"]["state"] == "abandoned"
    assert abandoned.json()["feature"]["can"]["delete"] is True
    final = await client.post(f"{API}/lifecycle/features/{ref}/state",
                              json={"action": "resume"}, headers=s["arch"])
    assert final.status_code == 409 and final.json()["detail"]["code"] == "feature_closed"

    history = (await client.get(f"{API}/lifecycle/features/{ref}/history",
                                headers=s["viewer"])).json()
    assert [h["move"] for h in history] == ["created", "advanced", "reopened", "paused",
                                            "resumed", "abandoned"]
    assert [h["actor"] for h in history][2:5] == ["Arch (agent)"] * 3
    gone = await client.delete(f"{API}/lifecycle/features/{ref}", headers=s["arch"])
    assert gone.status_code == 204
    assert (await client.get(f"{API}/lifecycle/features/{ref}",
                             headers=s["arch"])).status_code == 404


async def test_the_gate_turns_the_routes_off(client: Any, db_session: Any) -> None:
    s = await _setup(client, db_session)
    feature = await _idea(client, s)
    off = await client.patch(f"{API}/admin/features/planning.lifecycle", json={"enabled": False},
                             headers=s["admin"])
    assert off.status_code == 200, off.text
    for path in (f"/projects/{s['pay']}/features", f"/lifecycle/features/{feature['key']}",
                 f"/initiatives/{s['initiative']}/features"):
        resp = await client.get(f"{API}{path}", headers=s["arch"])
        assert resp.status_code == 403 and resp.json()["detail"]["code"] == "feature_disabled"
    spec = await client.post(f"{API}/specs", json={
        "project_id": s["pay"], "title": "Refunds", "problem": "Slow",
        "feature_id": feature["id"]}, headers=s["arch"])
    assert spec.status_code == 403 and spec.json()["detail"]["code"] == "feature_disabled"
    # Without a feature the spec is made as before.
    plain = await client.post(f"{API}/specs", json={
        "project_id": s["pay"], "title": "Refunds", "problem": "Slow"}, headers=s["arch"])
    assert plain.status_code == 201 and plain.json()["feature_id"] is None


async def test_specs_plans_and_decisions_name_a_feature_of_their_project(
    client: Any, db_session: Any
) -> None:
    s = await _setup(client, db_session)
    feature = await _idea(client, s)
    fid = feature["id"]
    spec = await client.post(f"{API}/specs", json={
        "project_id": s["pay"], "title": "Refunds", "problem": "Slow", "feature_id": fid},
        headers=s["arch"])
    assert spec.status_code == 201 and spec.json()["feature_id"] == fid
    elsewhere = await client.post(f"{API}/specs", json={
        "project_id": s["web"], "title": "Refunds", "problem": "Slow", "feature_id": fid},
        headers=s["arch"])
    assert elsewhere.status_code == 422 and elsewhere.json()["detail"]["field"] == "feature_id"
    plan = await client.post(f"{API}/projects/{s['pay']}/draft-plans",
                             json={"title": "Refund plan", "feature_id": fid}, headers=s["arch"])
    assert plan.status_code == 201 and plan.json()["feature_id"] == fid
    adr = await client.post(f"{API}/architecture/adrs", json={
        "project_id": s["pay"], "title": "Refunds through the ledger", "feature_id": fid},
        headers=s["arch"])
    assert adr.status_code == 201 and adr.json()["feature_id"] == fid
    cleared = await client.patch(f"{API}/architecture/adrs/{adr.json()['id']}",
                                 json={"feature_id": None}, headers=s["arch"])
    assert cleared.status_code == 200 and cleared.json()["feature_id"] is None
    moved = await client.patch(f"{API}/draft-plans/{plan.json()['id']}",
                               json={"feature_id": 999}, headers=s["arch"])
    assert moved.status_code == 422

    cockpit = (await client.get(f"{API}/lifecycle/features/{fid}", headers=s["arch"])).json()
    assert [x["title"] for x in cockpit["specs"]] == ["Refunds"]
    assert [x["title"] for x in cockpit["plans"]] == ["Refund plan"]
    assert cockpit["decisions"] == []


async def test_a_features_profile(client: Any, db_session: Any) -> None:
    """With the link: the owner sets the feature's profile above the floor; its stages'
    efforts decide which checks block. Without it: 409 `learning_suite_off`."""
    s = await _setup(client, db_session)
    ref = (await _idea(client, s, who="dev"))["key"]
    path = f"{API}/lifecycle/features/{ref}/dev-profile"
    off = await client.put(path, json={"effort": "heavy"}, headers=s["dev"])
    assert off.status_code == 409 and off.json()["detail"]["code"] == "learning_suite_off"
    await client.put(f"{API}/admin/learning-suite", json={"mode": "connected"},
                     headers=s["admin"])
    put = await client.put(path, json={"effort": "medium", "stages": {"idea": "heavy"}},
                           headers=s["dev"])
    assert put.status_code == 200, put.text
    assert put.json()["profile"] == {"effort": "medium", "stages": {"idea": "heavy"}}
    assert put.json()["key"] == ref
    floor = await client.put(path, json={"minimum": "medium"}, headers=s["dev"])
    assert floor.status_code == 403
    cockpit = (await client.get(f"{API}/lifecycle/features/{ref}", headers=s["dev"])).json()
    assert cockpit["connected"] is True and cockpit["efforts"]["idea"] == "heavy"
    assert cockpit["profile"]["effective"]["effort"] == "medium"
    # At heavy, the idea's record checks block until a person waives them.
    held = await client.post(f"{API}/lifecycle/features/{ref}/advance", json={},
                             headers=s["dev"])
    assert held.status_code == 409 and held.json()["detail"]["code"] == "exit_checks_failing"
    assert (await client.delete(path, headers=s["ann"])).status_code == 403
    assert (await client.delete(path, headers=s["dev"])).status_code == 204
    gate_off = await client.patch(f"{API}/admin/features/planning.lifecycle",
                                  json={"enabled": False}, headers=s["admin"])
    assert gate_off.status_code == 200
    assert (await client.get(path, headers=s["dev"])).status_code == 403


async def test_an_initiatives_strip(client: Any, db_session: Any) -> None:
    s = await _setup(client, db_session)
    ref = (await _idea(client, s))["key"]
    await client.post(f"{API}/projects/{s['web']}/features", json={"title": "Wish lists"},
                      headers=s["arch"])
    await client.post(f"{API}/lifecycle/features/{ref}/advance", json={}, headers=s["arch"])
    strip = (await client.get(f"{API}/initiatives/{s['initiative']}/features",
                              headers=s["viewer"])).json()
    assert strip["by_stage"]["idea"] == 1 and strip["by_stage"]["requirements"] == 1
    assert sorted(f["key"] for f in strip["features"]) == ["PAY-F1", "WEB-F1"]
    assert strip["waiting_on_person"] == 0
    missing = await client.get(f"{API}/initiatives/999/features", headers=s["arch"])
    assert missing.status_code == 404


async def test_the_summary_a_session_starts_from(client: Any, db_session: Any) -> None:
    s = await _setup(client, db_session)
    ref = (await _idea(client, s))["key"]
    await _idea(client, s, title="Gift wrap")
    await client.post(f"{API}/lifecycle/features/{ref}/advance", json={}, headers=s["arch"])
    summary = (await client.get(f"{API}/lifecycle/summary", headers=s["arch_agent"])).json()
    assert summary["projects"] == [{"project_id": s["pay"], "project_key": "PAY",
                                    "by_stage": {"idea": 1, "requirements": 1},
                                    "waiting_on_person": 0}]
    assert summary["waiting_for_you"] == []


# --------------------------------------------------------------------------- #
# Found by the review of C2 (docs/LEARNING_SUITE.md §16.3)
# --------------------------------------------------------------------------- #


async def test_verify_on_reaches_the_cockpit_from_either_profile(
    client: Any, db_session: Any
) -> None:
    """A profile's `verify_on` is a list of places. The cockpit once declared it a string and
    answered 500 once any profile named a place: for a project's profile, after a move had
    already committed."""
    s = await _setup(client, db_session)
    await client.put(f"{API}/admin/learning-suite", json={"mode": "connected"},
                     headers=s["admin"])
    ref = (await _idea(client, s, who="dev"))["key"]
    put = await client.put(f"{API}/lifecycle/features/{ref}/dev-profile",
                           json={"verify_on": ["workstation"]}, headers=s["dev"])
    assert put.status_code == 200, put.text
    got = await client.get(f"{API}/lifecycle/features/{ref}", headers=s["dev"])
    assert got.status_code == 200, got.text
    assert got.json()["verify_on"] == ["workstation"]

    # A project's profile reaches every feature of the project: made, read and moved.
    put = await client.put(f"{API}/projects/{s['pay']}/dev-profile",
                           json={"verify_on": ["ci", "workstation"]}, headers=s["arch"])
    assert put.status_code == 200, put.text
    made = await client.post(f"{API}/projects/{s['pay']}/features",
                             json={"title": "Gift cards", "no_outcome": True}, headers=s["arch"])
    assert made.status_code == 201, made.text
    assert made.json()["verify_on"] == ["ci", "workstation"]
    moved = await client.post(f"{API}/lifecycle/features/{made.json()['key']}/advance",
                              json={}, headers=s["arch"])
    assert moved.status_code == 200, moved.text
    assert moved.json()["feature"]["stage"] == "requirements"
    assert moved.json()["feature"]["verify_on"] == ["ci", "workstation"]
    # The feature's own profile still wins over the project's.
    got = await client.get(f"{API}/lifecycle/features/{ref}", headers=s["dev"])
    assert got.json()["verify_on"] == ["workstation"]


async def test_a_key_opens_its_own_feature_whatever_the_case_of_others(
    client: Any, db_session: Any
) -> None:
    """A key is matched exactly first; another case finds a feature only when one alone
    answers to it (the review found `PAY-F1` opening project `pay`'s feature)."""
    s = await _setup(client, db_session)
    low = await client.post(f"{API}/projects", json={"key": "pay", "name": "Pay (lower)"},
                            headers=s["admin"])
    assert low.status_code == 201, low.text
    lower = (await client.post(f"{API}/projects/{low.json()['id']}/features",
                               json={"title": "Lower"}, headers=s["arch"])).json()
    upper = await _idea(client, s, title="Upper")
    assert (lower["key"], upper["key"]) == ("pay-F1", "PAY-F1")
    for ref, wanted in ((upper["key"], upper["id"]), (lower["key"], lower["id"])):
        got = await client.get(f"{API}/lifecycle/features/{ref}", headers=s["arch"])
        assert got.status_code == 200 and got.json()["id"] == wanted, ref
    # Two features answer to `Pay-f1`: neither is guessed.
    assert (await client.get(f"{API}/lifecycle/features/Pay-f1",
                             headers=s["arch"])).status_code == 404
    # One alone answers to `pay-f2`: it is found.
    gift = await _idea(client, s, title="Gift cards")
    got = await client.get(f"{API}/lifecycle/features/pay-f2", headers=s["arch"])
    assert got.status_code == 200 and got.json()["id"] == gift["id"]


async def test_coverage_does_not_expect_the_lifecycle_kinds(
    client: Any, db_session: Any
) -> None:
    """A validation report and a feature record are asked for per feature, by the verify and
    learn exit checks; the coverage of a project with no feature does not list them as
    missing, with the lifecycle on or off (§4.6 marked them expected)."""
    s = await _setup(client, db_session)
    for enabled in (True, False):
        resp = await client.patch(f"{API}/admin/features/planning.lifecycle",
                                  json={"enabled": enabled}, headers=s["admin"])
        assert resp.status_code == 200, resp.text
        cov = (await client.get(
            f"{API}/docs/coverage?scope_level=project&scope_id={s['pay']}", headers=s["arch"]
        )).json()
        assert "prd" in cov["missing"]
        assert "validation_report" not in cov["missing"]
        assert "feature_record" not in cov["missing"]


async def test_the_cockpit_says_who_may_plan_the_features_own_project(
    client: Any, db_session: Any
) -> None:
    """`can.plan` is the caller's planning right on the feature's own project, which the
    cockpit's links to specs, decisions and plans and its profile floors follow (they once
    read the project in the page's address)."""
    from sqlalchemy import select

    from app.models.project import Project

    s = await _setup(client, db_session)
    ref = (await _idea(client, s))["key"]
    by_arch = (await client.get(f"{API}/lifecycle/features/{ref}", headers=s["arch"])).json()
    by_dev = (await client.get(f"{API}/lifecycle/features/{ref}", headers=s["dev"])).json()
    assert by_arch["can"]["plan"] is True and by_dev["can"]["plan"] is False
    # The project gains an owner who is not the architect: the architect still owns the
    # feature (edits it) and no longer plans the project.
    ann = (await db_session.execute(
        select(Engineer).join(User, User.id == Engineer.user_id).where(User.email == "ann@e.com")
    )).scalars().one()
    project = await db_session.get(Project, s["pay"])
    project.owner_engineer_id = ann.id
    await db_session.commit()
    by_arch = (await client.get(f"{API}/lifecycle/features/{ref}", headers=s["arch"])).json()
    assert by_arch["can"]["edit"] is True and by_arch["can"]["plan"] is False


async def test_feature_keys_keep_the_whole_project_key(client: Any, db_session: Any) -> None:
    """A feature key is `<PROJECT>-F<n>` with the whole project key, so two projects whose
    keys share a long beginning keep apart; a project key too long for the column is refused
    in words, never a 500."""
    s = await _setup(client, db_session)
    stem = "CHECKOUT-PLATFORM-REWRITE"
    keys = []
    for suffix in ("ONE", "TWO"):
        project = (await client.post(f"{API}/projects", json={"key": f"{stem}-{suffix}",
                                                              "name": suffix},
                                     headers=s["admin"])).json()["id"]
        made = await client.post(f"{API}/projects/{project}/features", json={"title": "First"},
                                 headers=s["arch"])
        assert made.status_code == 201, made.text
        keys.append(made.json()["key"])
    assert keys == [f"{stem}-ONE-F1", f"{stem}-TWO-F1"]
    long_key = (await client.post(f"{API}/projects", json={"key": "K" * 256, "name": "Long"},
                                  headers=s["admin"])).json()["id"]
    refused = await client.post(f"{API}/projects/{long_key}/features", json={"title": "No"},
                                headers=s["arch"])
    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"]["code"] == "project_key_too_long"


async def test_the_local_runs_session(client: Any, db_session: Any) -> None:
    """The local run (§16.4), as its session made it: an agent token adds an idea with no
    outcome, moves it to requirements waiving the outcome check, and reads it back. The move
    and its waiver are the session's; the next step registers the PRD before asking for its
    approval."""
    s = await _setup(client, db_session)
    created = await client.post(f"{API}/projects/{s['pay']}/features", json={
        "title": "Saved carts for guests", "idea": "Guests lose their cart when it expires.",
        "for_whom": "Shoppers who are not signed in", "size": "s"}, headers=s["arch_agent"])
    assert created.status_code == 201, created.text
    ref = created.json()["key"]
    moved = await client.post(f"{API}/lifecycle/features/{ref}/advance", json={
        "waive": [{"check": "outcome_named", "reason": "No bet chosen yet."}]},
        headers=s["arch_agent"])
    assert moved.status_code == 200, moved.text
    assert moved.json()["recorded"] == []
    history = (await client.get(f"{API}/lifecycle/features/{ref}/history",
                                headers=s["arch"])).json()
    move = history[-1]
    assert (move["move"], move["actor_kind"], move["actor"]) == (
        "advanced", "agent", "Arch (agent)")
    assert [(w["check"], w["kind"]) for w in move["waived"]] == [("outcome_named", "waiver")]
    cockpit = (await client.get(f"{API}/lifecycle/features/{ref}", headers=s["arch"])).json()
    assert cockpit["stage"] == "requirements"
    assert cockpit["next_step"]["action"] == "fix"
    assert cockpit["next_step"]["text"].startswith(
        "Register the PRD and link it to the feature, then ask for the PRD's approval")
    board = (await client.get(f"{API}/projects/{s['pay']}/features", headers=s["arch"])).json()
    card = next(f for f in board["features"] if f["key"] == ref)
    assert card["next_step"] == cockpit["next_step"]


@pytest.mark.parametrize("who", ["arch", "arch_agent"])
async def test_a_create_that_loses_its_reference_race_answers_the_first(
    client: Any, db_session: Any, monkeypatch: pytest.MonkeyPatch, who: str
) -> None:
    """Two creates with one `client_ref` at once: the loser is rolled back, which expires the
    caller's rows, and then answers the winner's feature, not a 500."""
    s = await _setup(client, db_session)
    body = {"title": "Faster refunds", "idea": "Refunds take five days.",
            "for_whom": "Shoppers who return items", "client_ref": "refunds-1"}
    url = f"{API}/projects/{s['pay']}/features"
    first = await client.post(url, json=body, headers=s[who])
    assert first.status_code == 201, first.text

    real = client_refs.find
    looks: list[int] = []

    async def missed_once(*args: Any, **kwargs: Any) -> Any:
        looks.append(1)
        return None if len(looks) == 1 else await real(*args, **kwargs)

    monkeypatch.setattr(client_refs, "find", missed_once)
    lost = await client.post(url, json=body, headers=s[who])

    assert lost.status_code == 200, lost.text
    assert lost.json()["existing"] is True and lost.json()["id"] == first.json()["id"]
    assert len(looks) == 2
