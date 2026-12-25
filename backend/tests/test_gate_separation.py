"""Sign-off separation (the high-gaps design, 2.1 D7-D8 and 2.5): the gates that judge the work
exclude everyone who handed off work on the task, a ladder keeps someone able to decide, the set
is fixed when the gate opens, and GitHub and reassignment follow it."""

from __future__ import annotations

from typing import Any

import pytest
from sqlmodel import col, select

from app.connectors.github import GitHubConnector
from app.core.security import hash_password
from app.models.base import Provider, UserRole, WorkEventKind
from app.models.gate import Gate
from app.models.integration import Connection
from app.models.org import Team
from app.models.project import Project, Task
from app.models.team import Engineer
from app.models.user import User
from app.models.work import WorkEvent
from app.services import gates as gate_service
from app.services import notify

API = "/api/v1"

HANDED_OFF = "You handed off work on this task, so someone else decides it"
REQUESTER = "The person whose token produced this work can't approve it"
MERGED_BY_AUTHOR = "The pull request was merged by someone who worked on this task"
ONLY_AUTHORS = "Everyone named here built part of this task: name someone who did not."
ONLY_REQUESTER = "Everyone named here made this request themselves: name someone else."
AUTHORS_AND_REQUESTER = (
    "Everyone named here built part of this task or made this request: name someone else.")
NO_ACCOUNT = "No one named here has an account that could decide this: name someone else."

COLUMNS = [
    ("To Do", "todo"), ("In Progress", "in_progress"), ("In Review", "in_progress"),
    ("Sign-off", "in_progress"), ("Done", "done"), ("Cancelled", "cancelled"),
]


class World:
    """Named architects (every one a planner) with an engineer record, a GitHub login and an
    agent token, on a project whose Sign-off column a person decides."""

    project_id: int
    connection_id: int
    task_id: int
    person: dict[str, dict[str, str]]
    agent: dict[str, dict[str, str]]
    user_id: dict[str, int]
    engineer_id: dict[str, int]


async def _login(client: Any, email: str) -> dict[str, str]:
    resp = await client.post(f"{API}/auth/login",
                             data={"username": email, "password": "secret123"})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _mint(client: Any, headers: dict[str, str], label: str) -> dict[str, str]:
    resp = await client.post(f"{API}/auth/agent-token", json={"label": label}, headers=headers)
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _world(
    client: Any, db: Any, *names: str, admins: tuple[str, ...] = (),
    engineers: tuple[str, ...] = (),
    signoff: dict[str, Any] | None = None, build: dict[str, Any] | None = None,
    columns: list[tuple[str, str]] | None = None,
) -> World:
    w = World()
    w.person, w.agent, w.user_id, w.engineer_id = {}, {}, {}, {}
    for name in (*names, *admins, *engineers):
        role = (UserRole.admin if name in admins
                else UserRole.engineer if name in engineers else UserRole.architect)
        user = User(email=f"{name}@e.com", full_name=name.title(), role=role,
                    hashed_password=hash_password("secret123"))
        db.add(user)
        await db.flush()
        engineer = Engineer(name=name.title(), email=f"{name}@e.com", user_id=user.id,
                            github_login=f"{name}-gh")
        db.add(engineer)
        await db.flush()
        assert user.id is not None and engineer.id is not None
        w.user_id[name], w.engineer_id[name] = user.id, engineer.id
    project = Project(key="PAY", name="Payments")
    connection = Connection(provider=Provider.github, name="gh",
                            config={"owner": "acme", "repo": "payments"})
    db.add_all([project, connection])
    await db.commit()
    assert project.id is not None and connection.id is not None
    w.project_id, w.connection_id = project.id, connection.id
    for name in (*names, *admins, *engineers):
        w.person[name] = await _login(client, f"{name}@e.com")
        w.agent[name] = await _mint(client, w.person[name], name)
    boss = w.person[names[0]]
    cols = columns or COLUMNS
    base = f"{API}/projects/{w.project_id}/workflow"
    put = await client.put(base, json={"columns": [{"name": n, "category": c} for n, c in cols]},
                           headers=boss)
    assert put.status_code == 200, put.text
    policies: dict[str, Any] = {
        "In Progress": {"worked_by": "implementer", "artifact": "handoff", **(build or {})},
        "Sign-off": {"worked_by": "human", "decision": {
            "satisfied_by": ["canopy", "pr_approval", "pr_merge"], "on_approve": "Done",
            "on_changes": "In Progress", "on_reject": "Cancelled", **(signoff or {})}},
    }
    if any(n == "In Review" for n, _ in cols):
        policies["In Review"] = {"worked_by": "reviewer", "artifact": "review",
                                 "on_changes": "In Progress"}
    saved = await client.put(f"{base}/policy", json={"policies": policies}, headers=boss)
    assert saved.status_code == 200, saved.text
    created = await client.post(f"{API}/tasks", json={
        "project_id": w.project_id, "name": "Card vault", "status": "To Do",
        "description": "Store cards in the vault"}, headers=boss)
    assert created.status_code == 201, created.text
    w.task_id = created.json()["id"]
    assert created.json()["key"] == "PAY-1"
    delegated = await client.post(f"{API}/tasks/{w.task_id}/delegation",
                                  json={"delegation": "agent"}, headers=boss)
    assert delegated.status_code == 200, delegated.text
    intake = await client.post(f"{API}/projects/{w.project_id}/agent-intake",
                               json={"state": "on"}, headers=boss)
    assert intake.status_code == 200, intake.text
    return w


async def _claim(client: Any, w: World, who: str, role: str) -> dict[str, Any]:
    resp = await client.post(f"{API}/work/claims",
                             json={"role": role, "task_id": w.task_id}, headers=w.agent[who])
    assert resp.status_code == 200, resp.text
    assert resp.json()["claim"] is not None, resp.text
    return dict(resp.json()["claim"])


async def _submit(client: Any, w: World, who: str, claim: dict[str, Any],
                  body: dict[str, Any]) -> dict[str, Any]:
    resp = await client.post(f"{API}/work/claims/{claim['id']}/submit", json=body,
                             headers=w.agent[who])
    assert resp.status_code == 200, resp.text
    return dict(resp.json())


async def _build(client: Any, w: World, who: str) -> dict[str, Any]:
    claim = await _claim(client, w, who, "implementer")
    return await _submit(client, w, who, claim,
                         {"handoff": {"summary": f"{who} built it"}})


async def _review(client: Any, w: World, who: str, verdict: str = "pass") -> dict[str, Any]:
    claim = await _claim(client, w, who, "reviewer")
    return await _submit(client, w, who, claim,
                         {"review": {"kind": "review", "verdict": verdict, "body": verdict}})


async def _gate(db: Any, gate_id: int) -> Gate:
    await db.commit()  # the API wrote it in another session
    gate = await db.get(Gate, gate_id)
    assert gate is not None
    await db.refresh(gate)
    return gate


async def _decide(client: Any, w: World, who: str, gate_id: int,
                  decision: str = "approve") -> Any:
    body: dict[str, Any] = {"decision": decision}
    if decision in ("request_changes", "reject"):
        body["note"] = "because"
    return await client.post(f"{API}/gates/{gate_id}/decide", json=body, headers=w.person[who])


async def _mine(client: Any, w: World, who: str) -> list[int]:
    rows = (await client.get(f"{API}/gates", params={"mine": "true"},
                             headers=w.person[who])).json()
    return [int(g["id"]) for g in rows]


async def _deciders(db: Any, w: World, gate: Gate) -> set[str]:
    by_id = {v: k for k, v in w.user_id.items()}
    return {by_id[int(u.id or 0)] for u in await notify.deciders(db, gate)}


def _set(w: World, *names: str) -> list[int]:
    return sorted(w.user_id[n] for n in names)


def _separation(gate: Gate) -> tuple[str | None, list[int], list[int]]:
    ev = gate.evidence
    return (ev.get("separation"), ev.get("excluded_user_ids") or [],
            ev.get("handed_off_user_ids") or [])


def _refusal(resp: Any) -> tuple[int, str, str]:
    detail = resp.json()["detail"]
    return resp.status_code, detail["code"], detail["message"]


# --------------------------------------------------------------------------- #
# The excluded set
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_builder_cannot_sign_off_after_another_person_reviewed(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session, "bea", "rob", "tess")
    await _build(client, w, "bea")
    out = await _review(client, w, "rob")
    assert out["moved_to"] == "Sign-off"
    gate_id = out["gate"]["id"]
    gate = await _gate(db_session, gate_id)
    assert _separation(gate) == ("all", _set(w, "bea", "rob"), _set(w, "bea"))
    assert gate.exclude_requester is True  # rob asked, and rob is excluded

    for decision in ("approve", "request_changes", "reject", "take_over"):
        refused = await _decide(client, w, "bea", gate_id, decision)
        assert _refusal(refused) == (403, "self_approval_blocked", HANDED_OFF), decision
    reviewer = await _decide(client, w, "rob", gate_id)
    assert _refusal(reviewer) == (403, "self_approval_blocked", REQUESTER)

    assert await _mine(client, w, "bea") == [] and await _mine(client, w, "rob") == []
    assert await _mine(client, w, "tess") == [gate_id]
    for who, ids in (("bea", []), ("rob", []), ("tess", [gate_id])):
        workspace = (await client.get(f"{API}/me/workspace", headers=w.person[who])).json()
        assert [g["id"] for g in workspace["gates"]] == ids, who
        today = (await client.get(f"{API}/me/today", headers=w.person[who])).json()
        assert [g["id"] for g in today["gates"]] == ids, who
    assert await _deciders(db_session, w, gate) == {"tess"}

    approved = await _decide(client, w, "tess", gate_id)
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"


@pytest.mark.asyncio
async def test_a_builder_who_is_no_approver_hears_why_too(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session, "rob", "tess", engineers=("eli",))
    await _build(client, w, "eli")
    gate_id = (await _review(client, w, "rob"))["gate"]["id"]
    assert _refusal(await _decide(client, w, "eli", gate_id)) == (
        403, "self_approval_blocked", HANDED_OFF)


@pytest.mark.asyncio
async def test_earlier_implementer_is_excluded_after_a_second_took_over(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session, "bea", "ben", "rob", "tess")
    await _build(client, w, "bea")
    await _review(client, w, "rob", "fail")
    await _build(client, w, "ben")
    gate_id = (await _review(client, w, "rob"))["gate"]["id"]
    gate = await _gate(db_session, gate_id)
    assert _separation(gate) == ("all", _set(w, "bea", "ben", "rob"), _set(w, "bea", "ben"))
    for who in ("bea", "ben"):
        assert _refusal(await _decide(client, w, who, gate_id)) == (
            403, "self_approval_blocked", HANDED_OFF), who
    assert await _deciders(db_session, w, gate) == {"tess"}
    assert (await _decide(client, w, "tess", gate_id)).status_code == 200


@pytest.mark.asyncio
async def test_a_hand_off_approval_excludes_every_author(client: Any, db_session: Any) -> None:
    build = {"checkpoints": {"handoff": {"approval_when": "always"}}}
    w = await _world(client, db_session, "bea", "ben", "tess", build=build)
    first = await _build(client, w, "bea")
    first_gate = await _gate(db_session, first["gate"]["id"])
    assert first_gate.kind == "handoff_approval"
    assert _separation(first_gate) == ("all", _set(w, "bea"), _set(w, "bea"))
    assert (await _decide(client, w, "tess", first["gate"]["id"],
                          "request_changes")).status_code == 200
    second = await _build(client, w, "ben")
    gate = await _gate(db_session, second["gate"]["id"])
    assert _separation(gate) == ("all", _set(w, "bea", "ben"), _set(w, "bea", "ben"))
    assert gate.exclude_requester is True
    assert _refusal(await _decide(client, w, "bea", gate.id or 0)) == (
        403, "self_approval_blocked", HANDED_OFF)
    assert (await _decide(client, w, "tess", gate.id or 0)).status_code == 200


@pytest.mark.asyncio
async def test_a_sign_off_opened_by_an_approval_still_excludes_the_authors(
    client: Any, db_session: Any
) -> None:
    """The decision column a gate approval routes into has no requester: the authors are still
    excluded."""
    build = {"checkpoints": {"handoff": {"approval_when": "always"}}}
    columns = [c for c in COLUMNS if c[0] != "In Review"]
    w = await _world(client, db_session, "bea", "tess", build=build, columns=columns)
    out = await _build(client, w, "bea")
    assert (await _decide(client, w, "tess", out["gate"]["id"])).status_code == 200
    await db_session.commit()
    signoff = (await db_session.execute(
        select(Gate).where(Gate.task_id == w.task_id, Gate.status == "open")
    )).scalar_one()
    assert signoff.origin == "column" and signoff.requested_by_user_id is None
    assert _separation(signoff) == ("all", _set(w, "bea"), _set(w, "bea"))
    assert signoff.exclude_requester is False
    assert _refusal(await _decide(client, w, "bea", signoff.id or 0)) == (
        403, "self_approval_blocked", HANDED_OFF)
    assert await _mine(client, w, "bea") == []
    assert await _deciders(db_session, w, signoff) == {"tess"}


@pytest.mark.asyncio
async def test_ladder_authors_drops_the_requester(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session, "bea", "rob")
    await _build(client, w, "bea")
    gate_id = (await _review(client, w, "rob"))["gate"]["id"]
    gate = await _gate(db_session, gate_id)
    assert _separation(gate) == ("authors", _set(w, "bea"), _set(w, "bea"))
    assert gate.exclude_requester is False  # rob, the requester, may decide
    assert "self_approval_allowed" not in gate.evidence
    assert await _deciders(db_session, w, gate) == {"rob"}
    assert await _mine(client, w, "bea") == [] and await _mine(client, w, "rob") == [gate_id]
    assert _refusal(await _decide(client, w, "bea", gate_id)) == (
        403, "self_approval_blocked", HANDED_OFF)
    assert (await _decide(client, w, "rob", gate_id)).status_code == 200


@pytest.mark.asyncio
async def test_ladder_latest_author_only(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session, "bea", "ben")
    await _build(client, w, "bea")
    await _review(client, w, "ben", "fail")
    await _build(client, w, "ben")
    gate_id = (await _review(client, w, "bea"))["gate"]["id"]
    gate = await _gate(db_session, gate_id)
    assert _separation(gate) == ("latest_author", _set(w, "ben"), _set(w, "bea", "ben"))
    assert gate.exclude_requester is False
    assert gate_service.blocked_for(gate, w.user_id["bea"]) is None
    assert gate_service.blocked_for(gate, w.user_id["ben"]) == "handed_off"
    assert _refusal(await _decide(client, w, "ben", gate_id)) == (
        403, "self_approval_blocked", HANDED_OFF)
    assert (await _decide(client, w, "bea", gate_id)).status_code == 200


@pytest.mark.asyncio
async def test_ladder_latest_author_is_the_latest_hand_off_not_the_newest_person(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session, "bea", "ben")
    await _build(client, w, "bea")
    await _review(client, w, "ben", "fail")
    await _build(client, w, "ben")
    await _review(client, w, "bea", "fail")
    await _build(client, w, "bea")  # bea again: the latest hand-off is hers
    gate_id = (await _review(client, w, "ben"))["gate"]["id"]
    gate = await _gate(db_session, gate_id)
    assert _separation(gate) == ("latest_author", _set(w, "bea"), _set(w, "bea", "ben"))
    assert (await _decide(client, w, "ben", gate_id)).status_code == 200


@pytest.mark.asyncio
async def test_ladder_nobody_is_left_out_when_nobody_else_can_decide(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session, "bea")
    await _build(client, w, "bea")
    gate_id = (await _review(client, w, "bea"))["gate"]["id"]
    gate = await _gate(db_session, gate_id)
    assert _separation(gate) == ("none", [], _set(w, "bea"))
    assert gate.exclude_requester is False
    assert gate.evidence["self_approval_allowed"] == "no one else may decide"
    assert gate_service.excluded_users(gate) == set()
    assert gate_service.blocked_for(gate, w.user_id["bea"]) is None
    assert (await _decide(client, w, "bea", gate_id)).status_code == 200


@pytest.mark.asyncio
async def test_an_admin_counts_as_someone_who_can_decide(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session, "bea", "rob", admins=("ann",))
    await _build(client, w, "bea")
    gate = await _gate(db_session, (await _review(client, w, "rob"))["gate"]["id"])
    assert _separation(gate) == ("all", _set(w, "bea", "rob"), _set(w, "bea"))
    assert await _deciders(db_session, w, gate) == {"ann"}


@pytest.mark.asyncio
async def test_plan_approval_keeps_requester_only(client: Any, db_session: Any) -> None:
    build = {"checkpoints": {"plan": {"required": False, "approval_when": "always"}}}
    w = await _world(client, db_session, "bea", "ben", "rob", build=build)
    await _build(client, w, "bea")
    await _review(client, w, "rob", "fail")
    claim = await _claim(client, w, "ben", "implementer")
    plan = await client.post(f"{API}/work/claims/{claim['id']}/artifacts",
                             json={"kind": "plan", "body": "Redo it",
                                   "data": {"approach": "Redo it"}}, headers=w.agent["ben"])
    assert plan.status_code == 200, plan.text
    gate_id = plan.json()["approval"]["gate_id"]
    gate = await _gate(db_session, gate_id)
    assert gate.kind == "plan_approval"
    assert gate_service.excluded_users(gate) == {w.user_id["ben"]}
    assert gate.evidence.get("handed_off_user_ids", []) == []
    assert gate_service.blocked_for(gate, w.user_id["bea"]) is None
    assert gate_service.blocked_for(gate, w.user_id["ben"]) == "requester"
    assert _refusal(await _decide(client, w, "ben", gate_id)) == (
        403, "self_approval_blocked", REQUESTER)
    assert (await _decide(client, w, "bea", gate_id)).status_code == 200


@pytest.mark.asyncio
async def test_a_question_excludes_nobody(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session, "bea", "rob")
    await _build(client, w, "bea")
    claim = await _claim(client, w, "rob", "reviewer")
    asked = await client.post(f"{API}/work/claims/{claim['id']}/gates",
                              json={"title": "Which?", "prompt": "?"}, headers=w.agent["rob"])
    assert asked.status_code == 200, asked.text
    gate = await _gate(db_session, asked.json()["id"])
    assert "separation" not in gate.evidence
    assert gate_service.excluded_users(gate) == set()


@pytest.mark.asyncio
async def test_a_policy_that_lets_the_requester_decide_excludes_nobody(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session, "bea", "rob", "tess",
                     signoff={"exclude_requester": False})
    await _build(client, w, "bea")
    gate = await _gate(db_session, (await _review(client, w, "rob"))["gate"]["id"])
    assert "separation" not in gate.evidence and gate.exclude_requester is False
    assert gate_service.excluded_users(gate) == set()
    assert (await _decide(client, w, "bea", gate.id or 0)).status_code == 200


@pytest.mark.asyncio
async def test_gate_without_the_key_keeps_the_old_rule(client: Any, db_session: Any) -> None:
    """A gate opened before this rule: only its requester is excluded."""
    w = await _world(client, db_session, "bea", "rob", "tess")
    await _build(client, w, "bea")
    gate = await _gate(db_session, (await _review(client, w, "rob"))["gate"]["id"])
    gate.evidence = {k: v for k, v in gate.evidence.items()
                     if k not in ("separation", "excluded_user_ids", "handed_off_user_ids")}
    await db_session.commit()
    gate = await _gate(db_session, gate.id or 0)
    assert gate_service.excluded_users(gate) == {w.user_id["rob"]}
    assert gate_service.blocked_for(gate, w.user_id["rob"]) == "requester"
    assert gate_service.blocked_for(gate, w.user_id["bea"]) is None
    assert await _mine(client, w, "bea") == [gate.id]
    assert await _deciders(db_session, w, gate) == {"bea", "tess"}
    assert _refusal(await _decide(client, w, "rob", gate.id or 0)) == (
        403, "self_approval_blocked", REQUESTER)
    assert (await _decide(client, w, "bea", gate.id or 0)).status_code == 200


# --------------------------------------------------------------------------- #
# GitHub evidence
# --------------------------------------------------------------------------- #


async def _pr(client: Any, w: World, **fields: Any) -> None:
    pr = {"number": 7, "title": "PAY-1 Card vault", "state": "open", "head_sha": "abc",
          "checks_state": "passing", **fields}
    resp = await client.post(
        f"{API}/connectors/connections/{w.connection_id}/ingest/pull-requests",
        json={"pull_requests": [pr]}, headers=w.person[next(iter(w.person))])
    assert resp.status_code == 200, resp.text


async def _change_request(db: Any, w: World, login: str, at: str) -> None:
    connection = await db.get(Connection, w.connection_id)
    await GitHubConnector(connection, db).handle_webhook({
        "_github_event": "pull_request_review",
        "repository": {"full_name": "acme/payments"},
        "pull_request": {"number": 7, "title": "PAY-1 Card vault", "state": "open",
                         "head": {"ref": "pay-1-card-vault", "sha": "abc"}},
        "review": {"user": {"login": login}, "state": "changes_requested",
                   "commit_id": "abc", "submitted_at": at, "body": f"{login} wants changes"},
    })


async def _signoff_after_two_builders(client: Any, db: Any) -> tuple[World, int]:
    """bea and ben each handed off, rob passed the review: tess alone may decide."""
    w = await _world(client, db, "bea", "ben", "rob", "tess")
    await _build(client, w, "bea")
    await _review(client, w, "rob", "fail")
    await _build(client, w, "ben")
    return w, int((await _review(client, w, "rob"))["gate"]["id"])


@pytest.mark.asyncio
async def test_authors_github_approval_does_not_satisfy_the_gate(
    client: Any, db_session: Any
) -> None:
    w, gate_id = await _signoff_after_two_builders(client, db_session)
    for login in ("bea-gh", "BEA-GH", "ben-gh", "rob-gh"):
        await _pr(client, w, approved_by=[login], review_decision="approved")
        assert (await _gate(db_session, gate_id)).status == "open", login
    await _pr(client, w, approved_by=["ben-gh", "tess-gh"], review_decision="approved")
    gate = await _gate(db_session, gate_id)
    assert (gate.status, gate.decided_via, gate.decided_by_label) == (
        "approved", "pr_review", "tess-gh")
    assert gate.response_note == "Approved on GitHub by tess-gh"


@pytest.mark.asyncio
async def test_a_requester_the_ladder_let_in_may_approve_on_github(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session, "bea", "rob")
    await _build(client, w, "bea")
    gate_id = (await _review(client, w, "rob"))["gate"]["id"]
    await _pr(client, w, approved_by=["rob-gh"], review_decision="approved")
    gate = await _gate(db_session, gate_id)
    assert (gate.status, gate.decided_via) == ("approved", "pr_review")


@pytest.mark.asyncio
async def test_a_gate_without_the_key_keeps_the_old_rule_on_github(
    client: Any, db_session: Any
) -> None:
    w, gate_id = await _signoff_after_two_builders(client, db_session)
    gate = await _gate(db_session, gate_id)
    gate.evidence = {k: v for k, v in gate.evidence.items() if k != "separation"}
    gate.exclude_requester = True
    await db_session.commit()
    await _pr(client, w, approved_by=["ROB-gh"], review_decision="approved")  # the requester
    assert (await _gate(db_session, gate_id)).status == "open"
    await _pr(client, w, approved_by=["bea-gh"], review_decision="approved")
    assert (await _gate(db_session, gate_id)).status == "approved"


@pytest.mark.asyncio
async def test_their_change_request_does_not_decide_it(client: Any, db_session: Any) -> None:
    w, gate_id = await _signoff_after_two_builders(client, db_session)
    await _pr(client, w)
    await _change_request(db_session, w, "Bea-GH", "2026-12-22T12:00:00Z")
    assert (await _gate(db_session, gate_id)).status == "open"
    # Someone who may decide still can, though an author asked for changes later.
    await _change_request(db_session, w, "tess-gh", "2026-12-22T11:00:00Z")
    gate = await _gate(db_session, gate_id)
    assert (gate.status, gate.decided_via, gate.decided_by_label) == (
        "changes_requested", "pr_review", "tess-gh")
    assert gate.response_note == "tess-gh wants changes"
    task = await db_session.get(Task, w.task_id)
    await db_session.refresh(task)
    assert task.status == "In Progress"


@pytest.mark.asyncio
async def test_a_merge_by_an_author_is_noted(client: Any, db_session: Any) -> None:
    w, gate_id = await _signoff_after_two_builders(client, db_session)
    await _pr(client, w, merged=True, state="closed", merged_by="Bea-GH")
    gate = await _gate(db_session, gate_id)
    assert (gate.status, gate.decided_via) == ("approved", "pr_merge")
    assert gate.response_note == MERGED_BY_AUTHOR


@pytest.mark.asyncio
async def test_a_merge_by_someone_else_keeps_the_plain_note(
    client: Any, db_session: Any
) -> None:
    w, gate_id = await _signoff_after_two_builders(client, db_session)
    await _pr(client, w, merged=True, state="closed", merged_by="tess-gh")
    assert (await _gate(db_session, gate_id)).response_note == "The pull request was merged"


@pytest.mark.asyncio
@pytest.mark.parametrize(("merger", "note"), [
    ("bea-gh", MERGED_BY_AUTHOR), ("tess-gh", "merged_ahead")])
async def test_a_merge_that_closes_a_gate_notes_an_author_too(
    client: Any, db_session: Any, merger: str, note: str
) -> None:
    """A column that takes no GitHub evidence: the merge closes its gate as it moves on."""
    w = await _world(client, db_session, "bea", "rob", "tess",
                     signoff={"satisfied_by": ["canopy"]})
    await _build(client, w, "bea")
    gate_id = (await _review(client, w, "rob"))["gate"]["id"]
    await _pr(client, w, merged=True, state="closed", merged_by=merger)
    gate = await _gate(db_session, gate_id)
    assert (gate.status, gate.decided_via, gate.response_note) == (
        "cancelled", "pr_merge", note)
    task = await db_session.get(Task, w.task_id)
    await db_session.refresh(task)
    assert task.status == "Done"


@pytest.mark.asyncio
async def test_a_merge_by_an_author_is_noted_when_an_approval_decides_the_gate(
    client: Any, db_session: Any
) -> None:
    """A column that takes PR approvals but not the merge: one event carries both."""
    w = await _world(client, db_session, "bea", "rob", "tess",
                     signoff={"satisfied_by": ["canopy", "pr_approval"]})
    await _build(client, w, "bea")
    gate_id = (await _review(client, w, "rob"))["gate"]["id"]
    await _pr(client, w, merged=True, state="closed", merged_by="bea-gh",
              approved_by=["tess-gh"], review_decision="approved")
    gate = await _gate(db_session, gate_id)
    assert (gate.status, gate.decided_via, gate.decided_by_label) == (
        "approved", "pr_review", "tess-gh")
    assert gate.response_note == MERGED_BY_AUTHOR


async def _mirrored_signoff(client: Any, db: Any) -> tuple[World, int]:
    """An open sign-off that takes no GitHub evidence, on a task whose status its tracker owns:
    a merge neither decides nor closes it."""
    w = await _world(client, db, "bea", "rob", "tess", signoff={"satisfied_by": ["canopy"]})
    await _build(client, w, "bea")
    gate_id = int((await _review(client, w, "rob"))["gate"]["id"])
    await db.commit()
    task = await db.get(Task, w.task_id)
    await db.refresh(task)
    task.status_owner = "jira"
    await db.commit()
    return w, gate_id


@pytest.mark.asyncio
@pytest.mark.parametrize(("decision", "own_note", "kept"), [
    ("approve", None, MERGED_BY_AUTHOR), ("request_changes", "because", "because")])
async def test_a_merge_by_an_author_is_noted_on_a_gate_that_stays_open(
    client: Any, db_session: Any, decision: str, own_note: str | None, kept: str
) -> None:
    w, gate_id = await _mirrored_signoff(client, db_session)
    await _pr(client, w, merged=True, state="closed", merged_by="Bea-GH")
    gate = await _gate(db_session, gate_id)
    assert (gate.status, gate.response_note) == ("open", MERGED_BY_AUTHOR)
    shown = (await client.get(f"{API}/gates/{gate_id}", headers=w.person["tess"])).json()
    assert shown["gate"]["response_note"] == MERGED_BY_AUTHOR

    # The decider's own note is the gate's note; without one the merge stays noted.
    decided = await _decide(client, w, "tess", gate_id, decision)
    assert decided.status_code == 200, decided.text
    gate = await _gate(db_session, gate_id)
    assert gate.response_note == kept and own_note in (None, gate.response_note)
    assert gate.evidence["merge_note"] == MERGED_BY_AUTHOR


@pytest.mark.asyncio
async def test_a_merge_by_someone_else_notes_nothing_on_an_open_gate(
    client: Any, db_session: Any
) -> None:
    w, gate_id = await _mirrored_signoff(client, db_session)
    await _pr(client, w, merged=True, state="closed", merged_by="tess-gh")
    gate = await _gate(db_session, gate_id)
    assert (gate.status, gate.response_note) == ("open", None)
    assert "merge_note" not in gate.evidence


# --------------------------------------------------------------------------- #
# Reassignment
# --------------------------------------------------------------------------- #


async def _reassign(client: Any, w: World, who: str, gate_id: int, *names: str) -> Any:
    return await client.post(
        f"{API}/gates/{gate_id}/reassign",
        json={"approver_engineer_ids": [w.engineer_id[n] for n in names]},
        headers=w.person[who])


@pytest.mark.asyncio
async def test_reassign_never_shrinks_the_excluded_set(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session, "bea", "rob", "tess")
    await _build(client, w, "bea")
    gate_id = (await _review(client, w, "rob"))["gate"]["id"]
    before = _separation(await _gate(db_session, gate_id))
    moved = await _reassign(client, w, "bea", gate_id, "bea", "tess")
    assert moved.status_code == 200, moved.text
    gate = await _gate(db_session, gate_id)
    assert gate.approvers == "engineers" and _separation(gate) == before
    assert _refusal(await _decide(client, w, "bea", gate_id)) == (
        403, "self_approval_blocked", HANDED_OFF)
    assert await _mine(client, w, "bea") == [] and await _deciders(db_session, w, gate) == {
        "tess"}
    assert (await _decide(client, w, "tess", gate_id)).status_code == 200


@pytest.mark.asyncio
async def test_an_admin_keeps_a_reassignment_to_authors_decidable(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session, "bea", "rob", "tess", admins=("ann",))
    await _build(client, w, "bea")
    gate_id = (await _review(client, w, "rob"))["gate"]["id"]
    moved = await _reassign(client, w, "bea", gate_id, "bea")
    assert moved.status_code == 200, moved.text
    assert _refusal(await _decide(client, w, "bea", gate_id))[1] == "self_approval_blocked"
    assert await _deciders(db_session, w, await _gate(db_session, gate_id)) == {"ann"}


@pytest.mark.asyncio
async def test_reassign_to_only_excluded_people_is_refused(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session, "bea", "rob", "tess")
    await _build(client, w, "bea")
    gate_id = (await _review(client, w, "rob"))["gate"]["id"]
    # bea built it; rob only reviewed, so he is excluded as the requester alone
    assert _separation(await _gate(db_session, gate_id)) == (
        "all", _set(w, "bea", "rob"), _set(w, "bea"))
    for names, message in (
        (("bea",), ONLY_AUTHORS), (("rob",), ONLY_REQUESTER),
        (("bea", "rob"), AUTHORS_AND_REQUESTER),
    ):
        refused = await _reassign(client, w, "tess", gate_id, *names)
        assert _refusal(refused) == (422, "no_eligible_decider", message), names
    gate = await _gate(db_session, gate_id)
    assert (gate.approvers, gate.approver_engineer_ids) == ("project_planners", [])
    events = (await db_session.execute(select(WorkEvent).where(
        col(WorkEvent.kind) == WorkEventKind.gate_reassigned.value))).scalars().all()
    assert events == []
    assert await _mine(client, w, "tess") == [gate_id]


@pytest.mark.asyncio
async def test_reassigning_to_only_the_requester_does_not_say_they_built_it(
    client: Any, db_session: Any
) -> None:
    """A plan approval excludes its requester alone: nobody excluded handed anything off."""
    build = {"checkpoints": {"plan": {"required": False, "approval_when": "always"}}}
    w = await _world(client, db_session, "bea", "ben", build=build)
    claim = await _claim(client, w, "ben", "implementer")
    plan = await client.post(f"{API}/work/claims/{claim['id']}/artifacts",
                             json={"kind": "plan", "body": "Do it",
                                   "data": {"approach": "Do it"}}, headers=w.agent["ben"])
    assert plan.status_code == 200, plan.text
    gate_id = plan.json()["approval"]["gate_id"]
    gate = await _gate(db_session, gate_id)
    assert _separation(gate) == ("all", _set(w, "ben"), [])
    refused = await _reassign(client, w, "bea", gate_id, "ben")
    assert _refusal(refused) == (422, "no_eligible_decider", ONLY_REQUESTER)
    assert (await _reassign(client, w, "bea", gate_id, "bea")).status_code == 200


@pytest.mark.asyncio
async def test_reassigning_to_people_with_no_account_to_decide_with_says_so(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session, "bea", "rob", "tess", "gus")
    await _build(client, w, "bea")
    gate_id = (await _review(client, w, "rob"))["gate"]["id"]
    loose = Engineer(name="Ed", email="ed@e.com")
    db_session.add(loose)
    gone = await db_session.get(User, w.user_id["gus"])
    assert gone is not None
    gone.is_active = False
    await db_session.commit()
    assert loose.id is not None
    w.engineer_id["ed"] = loose.id
    # ed never touched the task, so beside an author or the requester nothing may be said of
    # "everyone named here"
    for names in (("ed",), ("gus",), ("ed", "gus"), ("ed", "bea"), ("ed", "rob"),
                  ("gus", "rob"), ("ed", "bea", "rob")):
        refused = await _reassign(client, w, "tess", gate_id, *names)
        assert _refusal(refused) == (422, "no_eligible_decider", NO_ACCOUNT), names
    # two engineer records of one account: both have an account that could decide
    second = Engineer(name="Bea again", email="bea2@e.com", user_id=w.user_id["bea"])
    db_session.add(second)
    await db_session.commit()
    assert second.id is not None
    w.engineer_id["bea2"] = second.id
    refused = await _reassign(client, w, "tess", gate_id, "bea", "bea2")
    assert _refusal(refused) == (422, "no_eligible_decider", ONLY_AUTHORS)


@pytest.mark.asyncio
async def test_reassigning_a_gate_that_excludes_nobody_is_not_refused(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session, "bea")
    await _build(client, w, "bea")
    gate_id = (await _review(client, w, "bea"))["gate"]["id"]
    assert (await _reassign(client, w, "bea", gate_id, "bea")).status_code == 200
    assert (await _decide(client, w, "bea", gate_id)).status_code == 200


# --------------------------------------------------------------------------- #
# Viewers are read-only
# --------------------------------------------------------------------------- #


async def _make_viewer(db: Any, w: World, name: str) -> None:
    user = await db.get(User, w.user_id[name])
    assert user is not None
    user.role = UserRole.viewer
    await db.commit()


@pytest.mark.asyncio
async def test_a_viewer_named_to_decide_cannot_decide(client: Any, db_session: Any) -> None:
    """Sam is named on the gate while he may decide it, and is then made a viewer."""
    w = await _world(client, db_session, "bea", "rob", "tess", "sam")
    await _build(client, w, "bea")
    gate_id = (await _review(client, w, "rob"))["gate"]["id"]
    assert (await _reassign(client, w, "tess", gate_id, "sam", "tess")).status_code == 200
    assert await _mine(client, w, "sam") == [gate_id]
    await _make_viewer(db_session, w, "sam")

    assert await _mine(client, w, "sam") == []
    read = (await client.get(f"{API}/gates/{gate_id}", headers=w.person["sam"])).json()
    assert read["gate"]["may_decide"] is False
    for decision in ("approve", "request_changes", "reject", "take_over"):
        refused = await _decide(client, w, "sam", gate_id, decision)
        assert _refusal(refused) == (403, "not_an_approver", "You can't decide this gate"), decision
    assert await _deciders(db_session, w, await _gate(db_session, gate_id)) == {"tess"}
    task = await db_session.get(Task, w.task_id)
    await db_session.refresh(task)
    assert task.status == "Sign-off"


@pytest.mark.asyncio
async def test_a_reassignment_that_names_a_viewer_is_refused(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session, "bea", "rob", "tess", "sam")
    await _make_viewer(db_session, w, "sam")
    await _build(client, w, "bea")
    gate_id = (await _review(client, w, "rob"))["gate"]["id"]
    for names in (("sam",), ("sam", "tess")):
        refused = await _reassign(client, w, "tess", gate_id, *names)
        assert _refusal(refused) == (
            422, "viewer_cannot_decide", "A viewer can't decide: Sam. Name someone else."), names
    gate = await _gate(db_session, gate_id)
    assert (gate.approvers, gate.approver_engineer_ids) == ("project_planners", [])


@pytest.mark.asyncio
async def test_a_viewer_is_refused_on_a_gate_that_excludes_nobody_too(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session, "bea", "rob", "sam")
    await _make_viewer(db_session, w, "sam")
    await _build(client, w, "bea")
    claim = await _claim(client, w, "rob", "reviewer")
    asked = await client.post(f"{API}/work/claims/{claim['id']}/gates",
                              json={"title": "Which?", "prompt": "?"}, headers=w.agent["rob"])
    assert asked.status_code == 200, asked.text
    refused = await _reassign(client, w, "bea", asked.json()["id"], "sam")
    assert _refusal(refused)[:2] == (422, "viewer_cannot_decide")


@pytest.mark.asyncio
@pytest.mark.parametrize(("path", "body"), [
    ("/gates/{gate}/cancel", None),
    ("/work/claims/{claim}/heartbeat", {"note": "still here"}),
    ("/work/claims/{claim}/artifacts", {"kind": "note", "body": "A note"}),
    ("/work/claims/{claim}/gates", {"title": "And?", "prompt": "?"}),
    ("/work/claims/{claim}/submit", {"review": {"verdict": "pass", "body": "pass"}}),
    ("/work/claims/{claim}/release", {"reason": "blocked"}),
    ("/work/claims/{claim}/usage", {"turns": 3}),
])
async def test_a_viewer_writes_nothing_on_a_claim_or_its_gates(
    client: Any, db_session: Any, path: str, body: dict[str, Any] | None
) -> None:
    """rob claimed the review while an architect (and, for the gate, asked a question, which
    ends the claim); he is a viewer now."""
    w = await _world(client, db_session, "bea", "rob")
    await _build(client, w, "bea")
    claim = await _claim(client, w, "rob", "reviewer")
    gate_id = None
    if "{gate}" in path:
        asked = await client.post(f"{API}/work/claims/{claim['id']}/gates",
                                  json={"title": "Which?", "prompt": "?"},
                                  headers=w.agent["rob"])
        assert asked.status_code == 200, asked.text
        gate_id = asked.json()["id"]
    await _make_viewer(db_session, w, "rob")
    url = API + path.format(gate=gate_id, claim=claim["id"])
    # His session holds the claim; he may also withdraw a gate by hand.
    callers = [w.agent["rob"]] + ([w.person["rob"]] if "cancel" in path else [])
    for headers in callers:
        refused = await client.post(url, json=body, headers=headers)
        assert refused.status_code == 403, refused.text
        assert str(refused.json()["detail"]).startswith("Requires one of:"), refused.text


_SAM_CANT = "A viewer can't decide: Sam. Name someone else."


def _naming(*ids: int, rule: str = "engineers") -> dict[str, Any]:
    return {"approvers": rule, "approver_engineer_ids": list(ids)}


@pytest.mark.asyncio
async def test_a_policy_write_may_not_add_a_viewer_as_an_approver(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session, "bea", "tess", "sam")
    await _make_viewer(db_session, w, "sam")
    url = f"{API}/projects/{w.project_id}/workflow/policy"
    before = (await client.get(url, headers=w.person["bea"])).json()["columns"]
    sam, tess = w.engineer_id["sam"], w.engineer_id["tess"]
    for column, doc in (
        ("Sign-off", {"worked_by": "human", "decision": _naming(tess, sam)}),
        # Named under another rule, so not yet asked to decide: still a name added.
        ("Sign-off", {"worked_by": "human",
                      "decision": _naming(sam, rule="project_planners")}),
        ("In Progress", {"worked_by": "implementer",
                         "checkpoints": {"plan": {"decision": _naming(sam)}}}),
        ("In Progress", {"worked_by": "implementer",
                         "checkpoints": {"handoff": {"decision": _naming(sam)}}}),
    ):
        refused = await client.put(url, json={"policies": {column: doc}},
                                   headers=w.person["bea"])
        assert refused.status_code == 422, (column, doc, refused.text)
        assert refused.json()["detail"] == {
            "code": "viewer_cannot_decide", "message": _SAM_CANT, "column": column}, doc
    assert (await client.get(url, headers=w.person["bea"])).json()["columns"] == before


@pytest.mark.asyncio
async def test_a_viewer_already_named_does_not_block_another_save(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session, "bea", "tess", "sam")
    url = f"{API}/projects/{w.project_id}/workflow/policy"
    sam, tess = w.engineer_id["sam"], w.engineer_id["tess"]

    async def save(signoff: dict[str, Any], plan: dict[str, Any], note: str = "") -> Any:
        return await client.put(url, headers=w.person["bea"], json={"policies": {
            "In Progress": {"worked_by": "implementer", "instructions": note,
                            "checkpoints": {"plan": {"decision": plan}}},
            "Sign-off": {"worked_by": "human", "decision": signoff}}})

    stored = _naming(sam), _naming(sam, rule="project_planners")
    assert (await save(*stored)).status_code == 200  # named while he may decide
    await _make_viewer(db_session, w, "sam")
    for signoff, plan, note in (
        (*stored, "Keep it small."),
        (_naming(sam, tess), stored[1], ""),
    ):
        saved = await save(signoff, plan, note)
        assert saved.status_code == 200, saved.text
    relaxed = await client.post(f"{API}/projects/{w.project_id}/autonomy", headers=w.person["bea"],
                                json={"checkpoint": "plan", "change_class": "tag:docs",
                                      "action": "add"})
    assert relaxed.status_code == 200, relaxed.text
    # Turning his stored name into an approver is adding him.
    refused = await save(_naming(sam, tess), _naming(sam))
    assert _refusal(refused)[:2] == (422, "viewer_cannot_decide")
    # Taken off, he can't be put back.
    assert (await save(_naming(tess), stored[1])).status_code == 200
    refused = await save(_naming(tess, sam), stored[1])
    assert _refusal(refused) == (422, "viewer_cannot_decide", _SAM_CANT)


@pytest.mark.asyncio
async def test_team_and_template_policies_refuse_a_viewer_too(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session, "bea", "sam", admins=("ada",))
    await _make_viewer(db_session, w, "sam")
    team = Team(key="core", name="Core")
    db_session.add(team)
    await db_session.commit()
    columns = [{"name": n, "category": c} for n, c in COLUMNS]
    doc = {"worked_by": "human", "decision": _naming(w.engineer_id["sam"])}
    for scope in ("/workflows/template", f"/teams/{team.id}/workflow"):
        put = await client.put(f"{API}{scope}", json={"columns": columns},
                               headers=w.person["ada"])
        assert put.status_code == 200, (scope, put.text)
        refused = await client.put(f"{API}{scope}/policy", headers=w.person["ada"],
                                   json={"policies": {"Sign-off": doc}})
        assert _refusal(refused) == (422, "viewer_cannot_decide", _SAM_CANT), scope


async def _signoff_with_a_viewer(client: Any, db: Any) -> tuple[World, int]:
    """bea built, rob reviewed; sam (a viewer now) and tess had no part: a sign-off is open."""
    w = await _world(client, db, "bea", "rob", "tess", "sam")
    await _build(client, w, "bea")
    gate_id = int((await _review(client, w, "rob"))["gate"]["id"])
    await _make_viewer(db, w, "sam")
    return w, gate_id


@pytest.mark.asyncio
async def test_a_viewers_github_approval_does_not_satisfy_the_gate(
    client: Any, db_session: Any
) -> None:
    w, gate_id = await _signoff_with_a_viewer(client, db_session)
    for login in ("sam-gh", "SAM-GH"):
        await _pr(client, w, approved_by=[login], review_decision="approved")
        assert (await _gate(db_session, gate_id)).status == "open", login
    await _pr(client, w, approved_by=["sam-gh", "tess-gh"], review_decision="approved")
    gate = await _gate(db_session, gate_id)
    assert (gate.status, gate.decided_via, gate.decided_by_label) == (
        "approved", "pr_review", "tess-gh")
    assert gate.response_note == "Approved on GitHub by tess-gh"


@pytest.mark.asyncio
async def test_a_viewers_change_request_does_not_decide_it(
    client: Any, db_session: Any
) -> None:
    w, gate_id = await _signoff_with_a_viewer(client, db_session)
    await _pr(client, w)
    await _change_request(db_session, w, "Sam-GH", "2026-12-22T12:00:00Z")
    assert (await _gate(db_session, gate_id)).status == "open"
    # Someone who may decide still can, though the viewer asked for changes later.
    await _change_request(db_session, w, "tess-gh", "2026-12-22T11:00:00Z")
    gate = await _gate(db_session, gate_id)
    assert (gate.status, gate.decided_via, gate.decided_by_label) == (
        "changes_requested", "pr_review", "tess-gh")
    assert gate.response_note == "tess-gh wants changes"


@pytest.mark.asyncio
async def test_a_merge_by_a_viewer_still_counts(client: Any, db_session: Any) -> None:
    """A merge is a fact about the code, whoever merged it; only a review is a decision."""
    w, gate_id = await _signoff_with_a_viewer(client, db_session)
    await _pr(client, w, merged=True, state="closed", merged_by="sam-gh")
    gate = await _gate(db_session, gate_id)
    assert (gate.status, gate.decided_via, gate.response_note) == (
        "approved", "pr_merge", "The pull request was merged")


@pytest.mark.asyncio
async def test_a_viewers_approval_does_not_satisfy_a_pr_approved_check(
    client: Any, db_session: Any
) -> None:
    """The sign-off is given in canopy and waits for Done's `pr_approved`."""
    w, gate_id = await _signoff_with_a_viewer(client, db_session)
    url = f"{API}/projects/{w.project_id}/workflow/policy"
    columns = (await client.get(url, headers=w.person["bea"])).json()["columns"]
    policies = {c["status"]: c["policy"] for c in columns if c["policy"]}
    policies["Done"] = {"enter": {"checks": [{"check": "pr_approved"}]}}
    saved = await client.put(url, json={"policies": policies}, headers=w.person["bea"])
    assert saved.status_code == 200, saved.text
    await _pr(client, w)
    given = await _decide(client, w, "tess", gate_id)
    assert given.status_code == 200, given.text

    async def task_status() -> str:
        task = await db_session.get(Task, w.task_id)
        assert task is not None
        await db_session.refresh(task)
        return str(task.status)

    built = "bea-gh handed off work on this task, so that approval doesn't count; "
    for logins, why in ((["SAM-GH"], ""), (["sam-gh", "bea-gh"], built)):  # a viewer; a builder
        await _pr(client, w, approved_by=logins, review_decision="approved")
        gate = await _gate(db_session, gate_id)
        assert (gate.routed_at, await task_status()) == (None, "Sign-off"), logins
        [failure] = gate.evidence["waiting_for"]["failures"]
        assert failure["message"] == ("No approval from someone other than the requester "
                                      f"({why}a viewer's doesn't count)")
    await _pr(client, w, approved_by=["sam-gh", "tess-gh"], review_decision="approved")
    gate = await _gate(db_session, gate_id)
    assert gate.routed_at is not None and await task_status() == "Done"


@pytest.mark.asyncio
@pytest.mark.parametrize("held", [False, True])
async def test_an_earlier_builders_approval_does_not_satisfy_a_pr_approved_check(
    client: Any, db_session: Any, held: bool
) -> None:
    """Bea's code is still in the pull request after Tess hands it off again, whether or not a
    person had to approve Bea's hand-off (its claim then ended `gated`); nor does the column's
    `exclude_requester` change a check, which is about the pull request, not who may decide."""
    w = await _world(client, db_session, "bea", "rob", "tess", "lee",
                     signoff={"exclude_requester": False})
    url = f"{API}/projects/{w.project_id}/workflow/policy"
    columns = (await client.get(url, headers=w.person["lee"])).json()["columns"]
    policies = {c["status"]: c["policy"] for c in columns if c["policy"]}
    policies["Done"] = {"enter": {"checks": [{"check": "pr_approved"}]}}

    async def save(checkpoints: dict[str, Any]) -> None:
        policies["In Progress"] = {**policies["In Progress"], "checkpoints": checkpoints}
        saved = await client.put(url, json={"policies": policies}, headers=w.person["lee"])
        assert saved.status_code == 200, saved.text

    await save({"handoff": {"approval_when": ["always"]}} if held else {})
    first = await _build(client, w, "bea")
    if held:
        assert (await _decide(client, w, "lee", first["gate"]["id"])).status_code == 200
        await save({})
    await _review(client, w, "rob", "fail")
    await _build(client, w, "tess")
    out = await _review(client, w, "rob")
    gate_id = out["gate"]["id"]
    await _pr(client, w)
    assert (await _decide(client, w, "lee", gate_id)).status_code == 200

    await _pr(client, w, approved_by=["BEA-GH"], review_decision="approved")
    gate = await _gate(db_session, gate_id)
    assert gate.routed_at is None
    [failure] = gate.evidence["waiting_for"]["failures"]
    assert failure["message"] == (
        "No approval from someone other than the requester "
        "(BEA-GH handed off work on this task, so that approval doesn't count)")
    await _pr(client, w, approved_by=["bea-gh", "lee-gh"], review_decision="approved")
    assert (await _gate(db_session, gate_id)).routed_at is not None
