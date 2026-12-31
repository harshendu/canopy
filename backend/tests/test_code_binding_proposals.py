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
from app.models.base import Provider, UserRole
from app.models.integration import Connection
from app.models.project import Project, Task
from app.models.team import Engineer
from app.models.user import User

API = "/api/v1"


async def _world(client: Any, session: Any) -> dict[str, Any]:
    arch = User(email="arch@e.com", hashed_password=hash_password("secret123"),
                role=UserRole.architect)
    opsarch = User(email="opsarch@e.com", hashed_password=hash_password("secret123"),
                   role=UserRole.architect)
    session.add_all([arch, opsarch])
    await session.flush()
    owner, ops_owner = Engineer(name="Arch", user_id=arch.id), Engineer(name="Ops",
                                                                       user_id=opsarch.id)
    session.add_all([owner, ops_owner])
    await session.flush()
    pay = Project(key="PAY", name="Payments", owner_engineer_id=owner.id)
    ops = Project(key="OPS", name="Operations", owner_engineer_id=ops_owner.id)
    session.add_all([pay, ops])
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
    login = await client.post(f"{API}/auth/login",
                              data={"username": "opsarch@e.com", "password": "secret123"})
    ops_human = {"Authorization": f"Bearer {login.json()['access_token']}"}
    return {"human": human, "agent": agent, "ops_human": ops_human, "pay": pay.id,
            "refunds": refunds.id, "pager": pager.id, "task": task.id}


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
    assert again.status_code == 422 and again.json()["detail"]["code"] == "binding_exists"
    assert "already bound" in again.text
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


@pytest.mark.asyncio
async def test_only_a_planner_of_the_scope_applies_a_proposal(client: Any, db_session: Any) -> None:
    """Applying writes the proposal's project: OPS's owner, who may not plan PAY, is refused
    as on any other planning write there (a task item and a binding item alike)."""
    w = await _world(client, db_session)
    task_item = {"entity_type": "task", "action": "create",
                 "payload": {"name": "Refund report", "duration": 2}}
    for item in (task_item, _item(component_id=w["refunds"], repo="acme/pay",
                                  path_glob="services/refunds/**")):
        staged = await _stage(client, w, item)
        assert staged.status_code == 201, staged.text
        url = f"{API}/proposals/{staged.json()['id']}/apply"
        direct = await client.post(f"{API}/tasks", headers=w["ops_human"],
                                   json={"project_id": w["pay"], "name": "x", "duration": 1})
        assert direct.status_code == 403
        refused = await client.post(url, headers=w["ops_human"])
        assert refused.status_code == 403, refused.text
        assert refused.json()["detail"]["code"] == "not_initiative_lead"
        applied = await client.post(url, headers=w["human"])
        assert applied.status_code == 200, applied.text
    bindings = (await db_session.execute(select(ComponentCodeBinding))).scalars().all()
    assert len(bindings) == 1


@pytest.mark.asyncio
async def test_a_proposal_binds_the_same_code_once(client: Any, db_session: Any) -> None:
    """Two items naming one binding once normalised are refused at stage (422
    `duplicate_binding`); one an override makes the same is refused at apply alike, and the
    preview, which counts only the valid items, says it cannot be applied."""
    w = await _world(client, db_session)
    first = _item(component_id=w["refunds"], repo="acme/pay", path_glob="services/refunds/**")
    same = _item(component_id=w["refunds"], repo="https://github.com/Acme/Pay",
                 path_glob="./services//refunds/**")
    twice = await _stage(client, w, first, same)
    assert twice.status_code == 422, twice.text
    detail = twice.json()["detail"]
    assert detail["code"] == "duplicate_binding"
    assert [(e["index"], e.get("code")) for e in detail["errors"]] == [(1, "duplicate_binding")]

    other = _item(component_id=w["refunds"], repo="acme/pay", path_glob="services/ledger/**")
    staged = await _stage(client, w, first, other)
    assert staged.status_code == 201, staged.text
    proposal = staged.json()
    second = proposal["items"][1]["id"]
    patched = await client.patch(f"{API}/proposals/{proposal['id']}/items/{second}",
                                 headers=w["human"],
                                 json={"overrides": {"path_glob": "./services/refunds/**"}})
    assert patched.status_code == 200, patched.text
    preview = (await client.get(f"{API}/proposals/{proposal['id']}/preview",
                                headers=w["human"])).json()
    assert preview["counts"]["code_bindings_added"] == 1 and not preview["can_apply"]
    applied = await client.post(f"{API}/proposals/{proposal['id']}/apply", headers=w["human"])
    assert applied.status_code == 422 and applied.json()["detail"]["code"] == "duplicate_binding"
    assert (await db_session.execute(select(ComponentCodeBinding))).scalars().all() == []


@pytest.mark.asyncio
async def test_the_direct_route_compares_bindings_in_python(client: Any, db_session: Any) -> None:
    """An older row stored with another case and a `./` is the same binding on every dialect;
    the same binding with another module prefix is 409 `binding_exists` naming the row there
    (the prefix is never dropped); a bare repository name binds as before C5."""
    w = await _world(client, db_session)
    old = ComponentCodeBinding(component_id=w["refunds"], repo="Acme/Pay",
                               path_glob="./services/refunds/**")
    db_session.add(old)
    await db_session.commit()
    url = f"{API}/architecture/code-bindings"
    body = {"component_id": w["refunds"], "repo": "acme/pay", "path_glob": "services/refunds/**"}
    again = await client.post(url, headers=w["human"], json=body)
    assert again.status_code == 201 and again.json()["id"] == old.id
    prefixed = await client.post(url, headers=w["human"],
                                 json={**body, "module_prefix": "app.refunds"})
    assert prefixed.status_code == 409, prefixed.text
    detail = prefixed.json()["detail"]
    assert detail["code"] == "binding_exists" and detail["binding"]["id"] == old.id
    bare = await client.post(url, headers=w["human"], json={
        "component_id": w["refunds"], "repo": "Pay", "path_glob": "refunds/**"})
    assert bare.status_code == 201 and bare.json()["repo"] == "pay"
    rows = (await db_session.execute(select(ComponentCodeBinding))).scalars().all()
    assert len(rows) == 2 and {r.module_prefix for r in rows} == {None}


@pytest.mark.asyncio
async def test_a_binding_names_a_code_connection(client: Any, db_session: Any) -> None:
    """The readers take a binding's repository from its connection: a tracker's will not do
    (422 `not_a_code_connection`, staged or direct); a GitHub one does."""
    w = await _world(client, db_session)
    jira = Connection(provider=Provider.jira, name="Jira", config={"base_url": "https://x"})
    github = Connection(provider=Provider.github, name="GitHub",
                        config={"owner": "acme", "repo": "pay"})
    db_session.add_all([jira, github])
    await db_session.commit()
    staged = await _stage(client, w, _item(component_id=w["refunds"], connection_id=jira.id,
                                           path_glob="services/refunds/**"))
    assert staged.status_code == 422, staged.text
    assert staged.json()["detail"]["code"] == "not_a_code_connection"
    direct = await client.post(f"{API}/architecture/code-bindings", headers=w["human"], json={
        "component_id": w["refunds"], "connection_id": jira.id, "path_glob": "x/**"})
    assert direct.status_code == 422
    assert direct.json()["detail"]["code"] == "not_a_code_connection"
    ok = await _stage(client, w, _item(component_id=w["refunds"], connection_id=github.id,
                                       path_glob="services/refunds/**"))
    assert ok.status_code == 201, ok.text


@pytest.mark.asyncio
async def test_a_binding_on_a_dot_folder_takes_a_plans_path_there(
    client: Any, db_session: Any
) -> None:
    """A plan's path lost every leading dot and slash and the binding's glob none, so one on
    `.github/**` never matched `.github/workflows/ci.yml`, and one on `github/**` did
    (docs/LEARNING_SUITE.md §16.25). Both are read as a rule's paths are, `rules.relative`."""
    from app.services import work_service

    w = await _world(client, db_session)
    actions = ArchitectureComponent(project_id=w["pay"], name="Release checks")
    lookalike = ArchitectureComponent(project_id=w["pay"], name="GitHub client")
    db_session.add_all([actions, lookalike])
    await db_session.flush()
    for component_id, glob in ((actions.id, ".github/**"), (lookalike.id, "github/**"),
                               (w["refunds"], "services/refunds/**")):
        db_session.add(ComponentCodeBinding(component_id=component_id, path_glob=glob))
    await db_session.commit()

    async def touched(*paths: str) -> list[int]:
        return sorted(await work_service.components_for_paths(db_session, w["pay"], paths))

    assert await touched(".github/workflows/ci.yml") == [actions.id]
    assert await touched("./.github/workflows/ci.yml") == [actions.id]
    assert await touched("github/client.py") == [lookalike.id]
    assert await touched("./services/refunds/export.py") == [w["refunds"]]
    assert await touched("/services/refunds/export.py") == [w["refunds"]]
