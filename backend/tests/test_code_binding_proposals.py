"""A `code_binding` proposal item (docs/LEARNING_SUITE.md §7, §10.3; C5): the paths the suite
learns for a component reach canopy for a person to apply. Staged by a session, checked like a
direct binding, counted in the preview (no schedule effect), applied by a person only, through
`code_bindings.add_binding` — the path behind `POST /architecture/code-bindings`, which now
checks a binding and answers the same binding twice with the one already there."""

from __future__ import annotations

from typing import Any

import pytest
from sqlmodel import select

from app.core.security import hash_password
from app.models.architecture import ArchitectureComponent, ComponentCodeBinding
from app.models.base import UserRole
from app.models.project import Project, Task
from app.models.user import User

API = "/api/v1"


async def _world(client: Any, session: Any) -> dict[str, Any]:
    arch = User(email="arch@e.com", hashed_password=hash_password("secret123"),
                role=UserRole.architect)
    pay, ops = Project(key="PAY", name="Payments"), Project(key="OPS", name="Operations")
    session.add_all([arch, pay, ops])
    await session.flush()
    refunds = ArchitectureComponent(project_id=pay.id or 0, name="Refunds")
    pager = ArchitectureComponent(project_id=ops.id or 0, name="Pager")
    task = Task(project_id=pay.id or 0, name="Refund export", duration=2)
    session.add_all([refunds, pager, task])
    await session.commit()
    login = await client.post(f"{API}/auth/login",
                              data={"username": "arch@e.com", "password": "secret123"})
    human = {"Authorization": f"Bearer {login.json()['access_token']}"}
    token = (await client.post(f"{API}/auth/agent-token", json={}, headers=human)).json()
    agent = {"Authorization": f"Bearer {token['access_token']}"}
    return {"human": human, "agent": agent, "pay": pay.id, "refunds": refunds.id,
            "pager": pager.id, "task": task.id}


def _item(**payload: Any) -> dict[str, Any]:
    return {"entity_type": "code_binding", "action": "create", "payload": payload,
            "reason": "The suite's context file maps these paths to the component",
            "source_kind": "other", "source_label": "the suite's knowledge"}


async def _stage(client: Any, w: dict[str, Any], *items: dict[str, Any]) -> Any:
    return await client.post(f"{API}/proposals", headers=w["agent"], json={
        "scope_level": "project", "scope_id": w["pay"], "title": "Where Refunds lives",
        "items": list(items)})


@pytest.mark.asyncio
async def test_a_session_stages_a_binding_and_a_person_applies_it(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    staged = await _stage(client, w, _item(
        component_id=w["refunds"], repo="https://github.com/Acme/Pay.git",
        path_glob="./services/refunds/**", module_prefix="app.refunds"))
    assert staged.status_code == 201, staged.text
    proposal = staged.json()
    assert proposal["lookups"]["component"] == {str(w["refunds"]): "Refunds"}

    preview = (await client.get(f"{API}/proposals/{proposal['id']}/preview",
                                headers=w["human"])).json()
    assert preview["counts"]["code_bindings_added"] == 1 and preview["can_apply"]
    assert preview["counts"]["tasks_shifted"] == 0  # where a component lives: no schedule effect

    refused = await client.post(f"{API}/proposals/{proposal['id']}/apply", headers=w["agent"])
    assert refused.status_code == 403  # a person applies
    applied = await client.post(f"{API}/proposals/{proposal['id']}/apply", headers=w["human"])
    assert applied.status_code == 200, applied.text
    [binding] = (await db_session.execute(select(ComponentCodeBinding))).scalars().all()
    assert (binding.component_id, binding.repo, binding.path_glob, binding.module_prefix) == (
        w["refunds"], "acme/pay", "services/refunds/**", "app.refunds")

    # Bound now: staging it again is refused, and the direct route answers the same binding.
    again = await _stage(client, w, _item(component_id=w["refunds"], repo="acme/pay",
                                          path_glob="services/refunds/**"))
    assert again.status_code == 400 and "already bound" in again.text
    direct = await client.post(f"{API}/architecture/code-bindings", headers=w["human"], json={
        "component_id": w["refunds"], "repo": "Acme/Pay", "path_glob": "services/refunds/**"})
    assert direct.status_code == 201 and direct.json()["id"] == binding.id


@pytest.mark.asyncio
@pytest.mark.parametrize(("payload", "said"), [
    ({"path_glob": "services/**"}, "repository"),  # no repository, no connection
    ({"repo": "acme/pay", "path_glob": "../elsewhere/**"}, "climb out"),
    ({"repo": "not a repo", "path_glob": "services/**"}, "owner/name"),
    ({"repo": "acme/pay", "path_glob": "services/**", "connection_id": 999}, "connection"),
    ({"repo": "acme/pay", "path_glob": "services/**", "lines": 3}, "unknown field"),
])
async def test_a_staged_binding_is_checked(
    client: Any, db_session: Any, payload: dict[str, Any], said: str
) -> None:
    w = await _world(client, db_session)
    resp = await _stage(client, w, _item(component_id=w["refunds"], **payload))
    assert resp.status_code == 400, resp.text
    assert said in resp.text


@pytest.mark.asyncio
async def test_a_binding_stays_in_the_proposals_scope(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    other = await _stage(client, w, _item(component_id=w["pager"], repo="acme/ops",
                                          path_glob="pager/**"))
    assert other.status_code == 400 and "outside this proposal's scope" in other.text
    missing = await _stage(client, w, _item(component_id=999999, repo="acme/pay",
                                            path_glob="x/**"))
    assert missing.status_code == 400 and "not found" in missing.text


@pytest.mark.asyncio
async def test_the_direct_route_checks_a_binding(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    url = f"{API}/architecture/code-bindings"
    bad = await client.post(url, headers=w["human"], json={
        "component_id": w["refunds"], "path_glob": "/../x"})
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "invalid_binding"
    gone = await client.post(url, headers=w["human"], json={
        "component_id": 999999, "path_glob": "x/**"})
    assert gone.status_code == 404
    # Without a repository or a connection the route still binds (the connection's default
    # repository is read at scan time, as before).
    plain = await client.post(url, headers=w["human"], json={
        "component_id": w["refunds"], "path_glob": "backend/app/refunds/**"})
    assert plain.status_code == 201 and plain.json()["repo"] is None
