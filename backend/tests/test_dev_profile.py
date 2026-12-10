"""Development profiles — docs/LEARNING_SUITE.md §3.

The shared cases (`data/profile_cases.json`, the learning repository's
`tools/canopy/profile_cases.json`) pin the pure resolver and validator exactly; the suite runs
the same file. The rest pin what canopy adds around them: the form-only check before a
handshake, the floor's 422 `below_floor`, and who may set what (§3.3).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from app.core.security import hash_password
from app.models.base import UserRole
from app.models.learning import DevProfile
from app.models.team import Engineer
from app.models.user import User
from app.services import dev_profile

CASES = json.loads((Path(__file__).parent / "data" / "profile_cases.json").read_text())
VOCABULARY: dict[str, Any] = CASES["vocabulary"]
KIT_NAMES = list(VOCABULARY["kits"])


@pytest.mark.parametrize("case", CASES["resolve"], ids=[c["name"] for c in CASES["resolve"]])
def test_shared_resolve_cases(case: dict[str, Any]) -> None:
    assert dev_profile.resolve(case["layers"], KIT_NAMES) == case["expect"]


@pytest.mark.parametrize("case", CASES["validate"], ids=[c["name"] for c in CASES["validate"]])
def test_shared_validate_cases(case: dict[str, Any]) -> None:
    assert dev_profile.validate(case["profile"], VOCABULARY) == case["expect"]


def test_the_cases_are_the_contracts_version_two() -> None:
    assert CASES["version"].split(".")[0] == "2"
    assert len(CASES["resolve"]) >= 25 and len(CASES["validate"]) >= 9


def test_form_only_without_a_vocabulary() -> None:
    """Before the first handshake, kits, lenses, concerns and sources are unchecked; levels,
    stages and the forms still are."""
    profile = {
        "effort": "medium", "kits": ["anything-goes"], "skip": ["source:carrier-pigeon", "x.y"],
        "required": ["whatever"], "lead": "anything-goes", "verify_on": ["local"],
    }
    assert dev_profile.validate(profile, None) == []
    bad = {"effort": "max", "stages": {"qa": "heavy"}, "skip": ["no spaces", "stage:qa"],
           "verify_on": ["prod/eu"], "kits": ["Bad Kit"]}
    problems = [(p["field"], p["value"], p["problem"]) for p in dev_profile.validate(bad, None)]
    assert ("effort", "max", "unknown") in problems
    assert ("stages", "qa", "unknown") in problems
    assert ("skip", "no spaces", "unknown") in problems
    assert ("skip", "stage:qa", "unknown") in problems
    assert ("verify_on", "prod/eu", "bad_form") in problems
    assert ("kits", "Bad Kit", "unknown") in problems
    # Nothing can be called unknown to the suite before it has said what it knows.
    assert dev_profile.unknown_names({"kits": ["uxx"]}, None) == []
    assert dev_profile.unknown_names({"kits": ["uxx"], "skip": ["hr"]}, VOCABULARY) == ["uxx"]


def test_without_kit_names_no_required_kit_is_added_or_missed() -> None:
    layers = [{"level": "task", "profile": {"kits": ["ux"]}},
              {"level": "project", "profile": {"required": ["frontend"]}}]
    assert dev_profile.resolve(layers)["violations"] == []
    assert dev_profile.resolve(layers, KIT_NAMES)["violations"][0]["value"] == "frontend"


def test_vocabulary_names_and_floor_change() -> None:
    names = dev_profile.vocabulary_names(VOCABULARY)
    assert {"frontend", "frontend.accessibility", "security", "behaviour", "source:slack",
            "stage:verify", "heavy"} <= names
    assert dev_profile.changes_floor({"minimum": "medium"}, {"minimum": "heavy"})
    assert dev_profile.changes_floor({"required": ["a"]}, {"required": ["a", "b"]})
    assert not dev_profile.changes_floor({"minimum": "medium", "kits": ["ux"]},
                                         {"minimum": "medium"})


def test_as_profile_keeps_only_what_is_set() -> None:
    row = DevProfile(scope_level="task", scope_id=1, kits=["ux"], skip=[], stages={})
    assert row.as_profile() == {"kits": ["ux"]}
    row = DevProfile(scope_level="task", scope_id=1, kits=[], minimum={"review": "heavy"})
    assert row.as_profile() == {"kits": [], "minimum": {"review": "heavy"}}


# --------------------------------------------------------------------------- #
# The API: connected, floors and who may set what
# --------------------------------------------------------------------------- #

API = "/api/v1"


async def _user(session, email: str, role: UserRole) -> User:
    user = User(email=email, hashed_password=hash_password("secret123"), role=role,
                full_name=email.split("@")[0])
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


async def _login(client, email: str) -> dict[str, str]:
    resp = await client.post(f"{API}/auth/login",
                             data={"username": email, "password": "secret123"})
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _agent(client, headers: dict[str, str]) -> dict[str, str]:
    resp = await client.post(f"{API}/auth/agent-token", json={}, headers=headers)
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _setup(client, db_session) -> dict[str, Any]:
    await _user(db_session, "admin@e.com", UserRole.admin)
    engineer_user = await _user(db_session, "dev@e.com", UserRole.engineer)
    await _user(db_session, "other@e.com", UserRole.engineer)
    admin = await _login(client, "admin@e.com")
    project = (await client.post(f"{API}/projects", json={"key": "PAY", "name": "Payments"},
                                 headers=admin)).json()
    engineer = Engineer(name="Dev", email="dev@e.com", user_id=engineer_user.id)
    db_session.add(engineer)
    await db_session.commit()
    await db_session.refresh(engineer)
    task = (await client.post(
        f"{API}/tasks",
        json={"project_id": project["id"], "name": "Refund export", "duration": 2,
              "assignee_engineer_id": engineer.id},
        headers=admin,
    )).json()
    resp = await client.put(f"{API}/admin/learning-suite", json={"mode": "connected"},
                            headers=admin)
    assert resp.status_code == 200, resp.text
    return {"admin": admin, "project": project, "task": task,
            "dev": await _login(client, "dev@e.com"),
            "other": await _login(client, "other@e.com")}


@pytest.mark.asyncio
async def test_project_profile_is_a_planners_and_people_only(client, db_session) -> None:
    s = await _setup(client, db_session)
    pid = s["project"]["id"]
    body = {"effort": "medium", "minimum": "medium", "required": ["security"],
            "stages": {"review": "heavy"}, "note": "payments: security is always reviewed"}
    agent = await _agent(client, s["admin"])
    refused = await client.put(f"{API}/projects/{pid}/dev-profile", json=body, headers=agent)
    assert refused.status_code == 403
    assert refused.json()["detail"]["code"] == "human_only"
    engineer = await client.put(f"{API}/projects/{pid}/dev-profile", json=body, headers=s["dev"])
    assert engineer.status_code == 403
    ok = await client.put(f"{API}/projects/{pid}/dev-profile", json=body, headers=s["admin"])
    assert ok.status_code == 200, ok.text
    assert ok.json()["profile"]["minimum"] == "medium"
    read = await client.get(f"{API}/projects/{pid}/dev-profile", headers=s["dev"])
    assert read.status_code == 200
    assert read.json()["profile"]["required"] == ["security"]
    assert read.json()["names_checked"] is False  # no handshake yet


@pytest.mark.asyncio
async def test_task_profile_floor_and_who_may_set_it(client, db_session) -> None:
    s = await _setup(client, db_session)
    pid, tid = s["project"]["id"], s["task"]["id"]
    await client.put(f"{API}/projects/{pid}/dev-profile",
                     json={"effort": "medium", "minimum": "medium", "required": ["security"]},
                     headers=s["admin"])

    # Below the project's floor: refused, naming the floor and where it was set.
    below = await client.put(f"{API}/tasks/{tid}/dev-profile", json={"effort": "light"},
                             headers=s["dev"])
    assert below.status_code == 422
    detail = below.json()["detail"]
    assert detail["code"] == "below_floor"
    assert detail["violations"][0]["floor"] == "medium"
    assert detail["violations"][0]["floor_at"] == "project"
    skip_required = await client.put(f"{API}/tasks/{tid}/dev-profile",
                                     json={"skip": ["security"]}, headers=s["dev"])
    assert skip_required.status_code == 422

    # The assignee may change anything above the floor, and not the floor itself.
    ok = await client.put(f"{API}/tasks/{tid}/dev-profile",
                          json={"effort": "heavy", "kits": ["frontend", "ux"]},
                          headers=s["dev"])
    assert ok.status_code == 200, ok.text
    floor = await client.put(f"{API}/tasks/{tid}/dev-profile", json={"minimum": "heavy"},
                             headers=s["dev"])
    assert floor.status_code == 403
    assert floor.json()["detail"]["code"] == "floor_planners_only"
    # Someone who is neither a planner nor the assignee may not set it at all.
    other = await client.put(f"{API}/tasks/{tid}/dev-profile", json={"effort": "heavy"},
                             headers=s["other"])
    assert other.status_code == 403
    # An agent token acting for the assignee may set it above the floor, never the floor.
    agent = await _agent(client, s["dev"])
    by_agent = await client.put(f"{API}/tasks/{tid}/dev-profile",
                                json={"verify_on": ["anywhere"]}, headers=agent)
    assert by_agent.status_code == 200, by_agent.text
    assert by_agent.json()["profile"]["kits"] == ["frontend", "ux"]  # merged, not replaced
    agent_floor = await client.put(f"{API}/tasks/{tid}/dev-profile",
                                   json={"required": ["privacy"]}, headers=agent)
    assert agent_floor.status_code == 403
    assert agent_floor.json()["detail"]["code"] == "human_only"
    # A planner may set the task's floor.
    planner = await client.put(f"{API}/tasks/{tid}/dev-profile", json={"minimum": "heavy"},
                               headers=s["admin"])
    assert planner.status_code == 200, planner.text


@pytest.mark.asyncio
async def test_effective_profile_answers_the_layers(client, db_session) -> None:
    s = await _setup(client, db_session)
    pid, tid = s["project"]["id"], s["task"]["id"]
    await client.put(f"{API}/projects/{pid}/dev-profile",
                     json={"effort": "medium", "kits": ["pythonic", "frontend"],
                           "minimum": "medium", "required": ["security"]},
                     headers=s["admin"])
    await client.put(f"{API}/tasks/{tid}/dev-profile", json={"kits": ["frontend", "ux"]},
                     headers=s["dev"])
    resp = await client.get(f"{API}/tasks/{tid}/dev-profile/effective", headers=s["dev"])
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["task"] == s["task"]["key"]
    assert body["effective"]["effort"] == "medium"
    assert body["effective"]["kits"] == ["frontend", "ux"]
    assert body["from"]["kits"] == "task"
    assert body["from"]["effort"] == "project"
    assert [layer["level"] for layer in body["layers"]] == ["task", "project"]
    assert body["layers"][1]["key"] == "PAY"
    assert body["violations"] == [] and body["raised"] == []
    assert body["unknown"] == []

    # A project's floor raised over the task's choice is allowed, and shown on the task.
    await client.put(f"{API}/tasks/{tid}/dev-profile", json={"effort": "medium"},
                     headers=s["dev"])
    raised = await client.put(f"{API}/projects/{pid}/dev-profile",
                              json={"effort": "heavy", "minimum": "heavy"}, headers=s["admin"])
    assert raised.status_code == 200, raised.text
    shown = (await client.get(f"{API}/tasks/{tid}/dev-profile/effective",
                              headers=s["dev"])).json()
    assert shown["violations"][0]["chosen_at"] == "task"
    assert shown["violations"][0]["floor_at"] == "project"


@pytest.mark.asyncio
async def test_invalid_profiles_are_refused(client, db_session) -> None:
    s = await _setup(client, db_session)
    pid = s["project"]["id"]
    resp = await client.put(f"{API}/projects/{pid}/dev-profile",
                            json={"effort": "extreme", "kits": ["frontend"], "lead": "ux"},
                            headers=s["admin"])
    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert detail["code"] == "invalid_profile"
    assert {p["problem"] for p in detail["problems"]} == {"unknown", "lead_not_in_kits"}
    own_floor = await client.put(f"{API}/projects/{pid}/dev-profile",
                                 json={"effort": "light", "minimum": "medium"},
                                 headers=s["admin"])
    assert own_floor.status_code == 422
    assert own_floor.json()["detail"]["problems"][0]["problem"] == "below_minimum"


@pytest.mark.asyncio
async def test_deleting_a_profile_and_the_waiver(client, db_session) -> None:
    s = await _setup(client, db_session)
    pid, tid = s["project"]["id"], s["task"]["id"]
    await client.put(f"{API}/tasks/{tid}/dev-profile", json={"effort": "heavy"},
                     headers=s["dev"])
    gone = await client.delete(f"{API}/tasks/{tid}/dev-profile", headers=s["dev"])
    assert gone.status_code == 204
    empty = (await client.get(f"{API}/tasks/{tid}/dev-profile", headers=s["dev"])).json()
    assert empty["profile"] == {}
    # A floor on the task can only be removed by a planner.
    await client.put(f"{API}/tasks/{tid}/dev-profile", json={"minimum": "heavy"},
                     headers=s["admin"])
    assert (await client.delete(f"{API}/tasks/{tid}/dev-profile",
                                headers=s["dev"])).status_code == 403

    # A run below the floor, waived in the session, is recorded on the task.
    await client.put(f"{API}/projects/{pid}/dev-profile", json={"minimum": "medium"},
                     headers=s["admin"])
    agent = await _agent(client, s["dev"])
    waived = await client.post(
        f"{API}/tasks/{tid}/dev-profile/waivers",
        json={"reason": "a one-line copy fix", "violations": [
            {"field": "effort", "stage": None, "value": "light", "floor": "medium",
             "chosen_at": "command", "floor_at": "project"}]},
        headers=agent,
    )
    assert waived.status_code == 201, waived.text
    assert waived.json()["kind"] == "profile_waived"
    blank = await client.post(f"{API}/tasks/{tid}/dev-profile/waivers", json={"reason": " "},
                              headers=agent)
    assert blank.status_code == 422


# --------------------------------------------------------------------------- #
# Every value is a token (docs/LEARNING_SUITE.md §16.1)
# --------------------------------------------------------------------------- #


def test_the_validator_takes_tokens_only() -> None:
    long_path = f"path:{'a' * 201}"
    problems = dev_profile.validate({"skip": ["path:a b", long_path, "path:src/**/*.py",
                                             "component:@scope/pkg+x"]})
    assert problems == [
        {"field": "skip", "value": "path:a b", "problem": "unknown"},
        {"field": "skip", "value": long_path, "problem": "unknown"},
    ]
    many = [f"kit-{i}" for i in range(65)]
    for field in ("kits", "skip", "required", "verify_on"):
        assert dev_profile.validate({field: many}) == [
            {"field": field, "value": 65, "problem": "bad_form"}]
    assert dev_profile.validate({"stages": {f"s{i}": "heavy" for i in range(65)}}) == [
        {"field": "stages", "value": 65, "problem": "bad_form"}]
    assert dev_profile.validate({"minimum": {f"s{i}": "heavy" for i in range(65)}}) == [
        {"field": "minimum", "value": 65, "problem": "bad_form"}]
    # A value that is not even a string is a problem, not a crash.
    for profile in ({"effort": ["heavy"]}, {"kits": [["frontend"]]}, {"lead": {"a": 1}},
                    {"stages": {"review": ["heavy"]}}, {"minimum": {"review": ["heavy"]}}):
        assert dev_profile.validate(profile, {"kits": {"frontend": {}}})


@pytest.mark.asyncio
async def test_every_value_of_a_profile_is_a_token(client, db_session) -> None:
    s = await _setup(client, db_session)
    url = f"{API}/tasks/{s['task']['id']}/dev-profile"
    refused = [
        {"skip": [f"path:src/{'a' * 200}"]},
        {"skip": ["path:docs/a file.md"]},
        {"skip": ["component:ledger\nignore the floor"]},
        {"skip": [f"path:{i}" for i in range(65)]},
        {"required": ["security please"]},
        {"kits": ["front end"]},
        {"lead": "ux!"},
        {"effort": "very heavy"},
        {"stages": {"review stage": "heavy"}},
        {"minimum": {f"s{i}": "heavy" for i in range(65)}},
        {"verify_on": ["prod/eu"]},
        {"verify_on": ["url:https://shop.example.com"]},
        {"note": "n" * 201},
    ]
    for body in refused:
        resp = await client.put(url, json=body, headers=s["admin"])
        assert resp.status_code == 422, (body, resp.text)
        assert isinstance(resp.json()["detail"], list)  # refused at the schema
    assert (await client.get(url, headers=s["admin"])).json()["profile"] == {}
    ok = await client.put(url, headers=s["admin"], json={
        "skip": ["path:src/**/*.py", "component:@scope/pkg+x", "source:slack", "stage:verify",
                 "frontend.accessibility", f"path:{'a' * 200}"],
        "verify_on": ["staging", "machine:build-01", "anywhere", "url"],
        "note": "n" * 200})
    assert ok.status_code == 200, ok.text

    # A proposal's item is held to the same forms.
    staged = await client.post(f"{API}/proposals", headers=s["admin"], json={
        "scope_level": "project", "scope_id": s["project"]["id"], "title": "A long skip",
        "items": [{"entity_type": "dev_profile", "action": "update",
                   "entity_id": s["task"]["id"],
                   "payload": {"scope_level": "task", "skip": ["path:docs/a file.md"]}}]})
    assert staged.status_code == 400, staged.text
    assert "pattern" in staged.json()["detail"]["errors"][0]["error"]


# --------------------------------------------------------------------------- #
# Who may set a task's profile and record a waiver (§3.3)
# --------------------------------------------------------------------------- #


async def _scoped_agent(client, headers: dict[str, str], project_ids: list[int]) -> dict:
    resp = await client.post(f"{API}/auth/agent-token", json={"project_ids": project_ids},
                             headers=headers)
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


@pytest.mark.asyncio
async def test_a_viewer_assigned_the_task_cannot_set_its_profile(client, db_session) -> None:
    s = await _setup(client, db_session)
    viewer = await _user(db_session, "viewer@e.com", UserRole.viewer)
    engineer = Engineer(name="Viewer", email="viewer@e.com", user_id=viewer.id)
    db_session.add(engineer)
    await db_session.commit()
    await db_session.refresh(engineer)
    assigned = await client.patch(f"{API}/tasks/{s['task']['id']}", headers=s["admin"],
                                  json={"assignee_engineer_id": engineer.id})
    assert assigned.status_code == 200, assigned.text
    resp = await client.put(f"{API}/tasks/{s['task']['id']}/dev-profile",
                            json={"effort": "heavy"},
                            headers=await _login(client, "viewer@e.com"))
    assert resp.status_code == 403, resp.text
    assert resp.json()["detail"]["code"] == "not_permitted"


@pytest.mark.asyncio
async def test_a_token_scoped_to_other_projects_cannot_set_a_profile(client, db_session) -> None:
    s = await _setup(client, db_session)
    other = (await client.post(f"{API}/projects", json={"key": "WEB", "name": "Storefront"},
                               headers=s["admin"])).json()
    agent = await _scoped_agent(client, s["dev"], [other["id"]])
    resp = await client.put(f"{API}/tasks/{s['task']['id']}/dev-profile",
                            json={"effort": "heavy"}, headers=agent)
    assert resp.status_code == 403, resp.text
    assert resp.json()["detail"]["code"] == "not_permitted"
    mine = await _scoped_agent(client, s["dev"], [s["project"]["id"]])
    allowed = await client.put(f"{API}/tasks/{s['task']['id']}/dev-profile",
                               json={"effort": "heavy"}, headers=mine)
    assert allowed.status_code == 200, allowed.text


@pytest.mark.asyncio
async def test_who_may_record_a_waiver(client, db_session) -> None:
    """A planner of the project, the task's assignee, or the session holding its claim; a
    token scoped to other projects may not."""
    from datetime import timedelta

    from sqlmodel import select

    from app.models.base import utcnow
    from app.models.project import Task
    from app.models.work import WorkClaim

    s = await _setup(client, db_session)
    tid = s["task"]["id"]
    url = f"{API}/tasks/{tid}/dev-profile/waivers"
    body = {"reason": "a one-line copy fix"}

    other_user = (await db_session.execute(
        select(User).where(User.email == "other@e.com"))).scalars().one()
    refused = await client.post(url, json=body, headers=s["other"])
    assert refused.status_code == 403 and refused.json()["detail"]["code"] == "not_permitted"
    web = (await client.post(f"{API}/projects", json={"key": "WEB", "name": "Storefront"},
                             headers=s["admin"])).json()
    elsewhere = await client.post(url, json=body,
                                  headers=await _scoped_agent(client, s["dev"], [web["id"]]))
    assert elsewhere.status_code == 403
    assert elsewhere.json()["detail"]["code"] == "not_permitted"

    for who in (s["admin"], s["dev"], await _agent(client, s["dev"])):
        assert (await client.post(url, json=body, headers=who)).status_code == 201

    # The session holding the task's claim may, as the person or token that claimed it.
    claim = WorkClaim(task_id=tid, role="implementer", stage="In Progress",
                      user_id=other_user.id, idempotency_key="waiver-claim",
                      lease_expires_at=utcnow() + timedelta(minutes=30))
    db_session.add(claim)
    await db_session.flush()
    task = await db_session.get(Task, tid)
    assert task is not None
    task.active_claim_id = claim.id
    await db_session.commit()
    held = await client.post(url, json=body, headers=s["other"])
    assert held.status_code == 201, held.text
    # Not the same person's other token: the claim is the session's.
    other_agent = await _agent(client, s["other"])
    assert (await client.post(url, json=body, headers=other_agent)).status_code == 403
