"""Who may claim a review or a QA report (docs/superpowers/specs/2026-12-22-high-gaps-design.md
§2.1 to §2.3): the per-column setting and who writes it, what it admits, what a refusal says, and
what a claim admitted by it may not do."""

from __future__ import annotations

from typing import Any

import pytest
from sqlmodel import col, select

from app.core.security import hash_password
from app.models.base import UserRole
from app.models.policy import StagePolicy
from app.models.project import Project
from app.models.team import Engineer
from app.models.user import User

API = "/api/v1"

COLUMNS = [
    ("To Do", "todo"), ("In Progress", "in_progress"), ("In Review", "in_progress"),
    ("Sign-off", "in_progress"), ("Done", "done"), ("Cancelled", "cancelled"),
]
REVIEW: dict[str, Any] = {
    "worked_by": "reviewer",
    "enter": {"checks": [{"check": "artifact", "params": {"kind": "handoff"},
                          "enforcement": "block"}]},
}
POLICIES: dict[str, Any] = {
    "In Progress": {"worked_by": "implementer", "pulls_from": ["To Do"]},
    "In Review": REVIEW,
    "Sign-off": {"worked_by": "human"},
}


async def _login(client: Any, email: str) -> dict[str, str]:
    resp = await client.post(f"{API}/auth/login", data={"username": email,
                                                        "password": "secret123"})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _mint(client: Any, headers: dict[str, str], **body: Any) -> dict[str, str]:
    resp = await client.post(f"{API}/auth/agent-token", json=body, headers=headers)
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


class World:
    """An architect (planner), a builder, a second engineer, a viewer with an engineer record
    and an engineer without one, over a project whose own board has a review column."""

    hdr: dict[str, dict[str, str]]
    agent: dict[str, dict[str, str]]
    engineer: dict[str, int]
    project_id: int


PEOPLE = {
    "arch": ("Ari Arch", UserRole.architect, True),
    "eli": ("Eli Eng", UserRole.engineer, True),
    "rae": ("Rae Reviewer", UserRole.engineer, True),
    "vee": ("Vee Viewer", UserRole.viewer, True),
    "nel": ("Nel Nobody", UserRole.engineer, False),
}


async def _world(client: Any, db: Any) -> World:
    users: dict[str, User] = {}
    for key, (name, role, _) in PEOPLE.items():
        users[key] = User(email=f"{key}@e.com", full_name=name, role=role,
                          hashed_password=hash_password("secret123"))
    db.add_all(list(users.values()))
    await db.flush()
    engineers = {
        key: Engineer(name=name, user_id=users[key].id)
        for key, (name, _, has_record) in PEOPLE.items() if has_record
    }
    project = Project(key="PAY", name="Payments")
    db.add_all([*engineers.values(), project])
    await db.commit()
    w = World()
    assert project.id is not None
    w.project_id = project.id
    w.engineer = {key: int(e.id or 0) for key, e in engineers.items()}
    w.hdr = {key: await _login(client, f"{key}@e.com") for key in PEOPLE}
    w.agent = {key: await _mint(client, w.hdr[key], label=f"{key}-session")
               for key in PEOPLE if PEOPLE[key][1] != UserRole.viewer}
    columns = await client.put(f"{API}/projects/{w.project_id}/workflow", headers=w.hdr["arch"],
                               json={"columns": [{"name": n, "category": c} for n, c in COLUMNS]})
    assert columns.status_code == 200, columns.text
    await _policies(client, w, POLICIES)
    intake = await client.post(f"{API}/projects/{w.project_id}/agent-intake",
                               headers=w.hdr["arch"], json={"state": "on"})
    assert intake.status_code == 200, intake.text
    return w


def _url(w: World) -> str:
    return f"{API}/projects/{w.project_id}/workflow/policy"


async def _policies(client: Any, w: World, policies: dict[str, Any]) -> Any:
    resp = await client.put(_url(w), json={"policies": policies}, headers=w.hdr["arch"])
    assert resp.status_code == 200, resp.text
    return resp


async def _widen(client: Any, w: World, claimants: dict[str, Any] | None,
                 column: str = "In Review") -> None:
    doc = {**POLICIES[column], **({"claimants": claimants} if claimants is not None else {})}
    await _policies(client, w, {**POLICIES, column: doc})


async def _stored(client: Any, w: World) -> dict[str, Any]:
    read = await client.get(_url(w), headers=w.hdr["arch"])
    assert read.status_code == 200, read.text
    return {c["status"]: (c["policy"] or {}).get("claimants") for c in read.json()["columns"]}


# --------------------------------------------------------------------------- #
# Stored: the policy routes (C1.2)
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_setting_survives_put_get_rename_and_mirrored_binding(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    named = {"also": "engineers", "engineer_ids": [w.engineer["rae"], w.engineer["eli"]]}
    await _widen(client, w, named)
    assert (await _stored(client, w))["In Review"] == named
    # Saving back what was read keeps it.
    read = (await client.get(_url(w), headers=w.hdr["arch"])).json()
    again = {c["status"]: c["policy"] for c in read["columns"] if c["policy"]}
    await _policies(client, w, again)
    assert (await _stored(client, w))["In Review"] == named

    renamed = [{"name": "Code Review" if n == "In Review" else n, "category": c,
                "previous_name": n} for n, c in COLUMNS]
    saved = await client.put(f"{API}/projects/{w.project_id}/workflow", headers=w.hdr["arch"],
                             json={"columns": renamed})
    assert saved.status_code == 200, saved.text
    assert (await _stored(client, w))["Code Review"] == named

    from app.models.base import Provider
    from app.models.integration import Connection, TrackerBinding
    from tests.test_work_mirrored import STATUSES, _Tracker

    mirrored = Project(key="SHOP", name="Shop", tracking_mode="mirrored")
    connection = Connection(provider=Provider.jira, name="jira", config={})
    db_session.add_all([mirrored, connection])
    await db_session.flush()
    assert mirrored.id is not None and connection.id is not None
    db_session.add(TrackerBinding(
        connection_id=connection.id, provider=Provider.jira, target_type="project",
        target_id=mirrored.id, scope={"project_key": "SHOP"}, status_map=STATUSES))
    await db_session.commit()
    await _Tracker(db_session, connection, mirrored.id).show("SHOP-1", "To Do")
    url = f"{API}/projects/{mirrored.id}/workflow/policy"
    put = await client.put(url, headers=w.hdr["arch"], json={"policies": {
        "In Review": {"worked_by": "reviewer", "claimants": {"also": "contributors"}}}})
    assert put.status_code == 200, put.text
    assert put.json()["scope"] == "tracker"
    stage = next(c for c in (await client.get(url, headers=w.hdr["arch"])).json()["columns"]
                 if c["status"] == "In Review")
    assert stage["policy"]["claimants"] == {"also": "contributors"}
    await db_session.commit()
    row = (await db_session.execute(select(StagePolicy).where(
        StagePolicy.owner_type == "binding"))).scalar_one()
    assert row.claimants == {"also": "contributors"}


@pytest.mark.asyncio
async def test_agent_token_cannot_write_it(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    doc = {**POLICIES, "In Review": {**REVIEW, "claimants": {"also": "contributors"}}}
    refused = await client.put(_url(w), json={"policies": doc}, headers=w.agent["arch"])
    assert refused.status_code == 403, refused.text
    assert refused.json()["detail"]["code"] == "human_only"
    assert (await _stored(client, w))["In Review"] is None


@pytest.mark.asyncio
async def test_unknown_engineer_422(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    await _widen(client, w, {"also": "contributors"})
    bad = await client.put(_url(w), headers=w.hdr["arch"], json={"policies": {
        **POLICIES, "In Review": {**REVIEW, "claimants": {
            "also": "engineers", "engineer_ids": [w.engineer["rae"], 99]}}}})
    assert bad.status_code == 422, bad.text
    assert bad.json()["detail"] == {"code": "policy_invalid", "message": "No such engineer: 99",
                                    "column": "In Review"}
    assert (await _stored(client, w))["In Review"] == {"also": "contributors"}  # nothing saved


@pytest.mark.asyncio
async def test_deleting_an_engineer_drops_it(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    extra = []
    for name in ("Uma", "Vic"):
        resp = await client.post(f"{API}/team/engineers", json={"name": name},
                                 headers=w.hdr["arch"])
        assert resp.status_code == 201, resp.text
        extra.append(resp.json()["id"])
    qa = {"worked_by": "qa", "claimants": {"also": "engineers", "engineer_ids": [extra[0]]}}
    await _policies(client, w, {
        **POLICIES, "In Review": {**REVIEW, "claimants": {
            "also": "engineers", "engineer_ids": extra}}, "Sign-off": qa})
    assert (await client.delete(f"{API}/team/engineers/{extra[0]}",
                                headers=w.hdr["arch"])).status_code == 204
    stored = await _stored(client, w)
    assert stored["In Review"] == {"also": "engineers", "engineer_ids": [extra[1]]}
    assert stored["Sign-off"] is None  # an empty list is the default again
    await db_session.commit()
    rows = (await db_session.execute(
        select(StagePolicy).order_by(col(StagePolicy.id)))).scalars().all()
    assert {r.status_name: r.claimants for r in rows}["Sign-off"] is None
    # A `contributors` setting names nobody, so deleting an engineer leaves it.
    await _widen(client, w, {"also": "contributors"})
    assert (await client.delete(f"{API}/team/engineers/{extra[1]}",
                                headers=w.hdr["arch"])).status_code == 204
    assert (await _stored(client, w))["In Review"] == {"also": "contributors"}


@pytest.mark.asyncio
async def test_applying_a_template_resets_it(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    await _widen(client, w, {"also": "contributors"})
    applied = await client.post(f"{API}/projects/{w.project_id}/workflow/apply-template",
                                headers=w.hdr["arch"], json={"dry_run": False})
    assert applied.status_code == 200, applied.text
    stored = await _stored(client, w)
    assert "In Review" in stored and set(stored.values()) == {None}
