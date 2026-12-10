"""The repository map — docs/LEARNING_SUITE.md §2.3: case folding, path prefixes, who maps a
repository, and the order `projects_for_repo` finds projects in (the map, then the code
bindings)."""

from __future__ import annotations

from typing import Any

import pytest

from app.core.security import hash_password
from app.models.architecture import ArchitectureComponent, ComponentCodeBinding
from app.models.base import UserRole
from app.models.learning import ProjectRepository
from app.models.user import User
from app.services import repositories, work_service

API = "/api/v1"


def test_repositories_are_owner_name_case_folded() -> None:
    for raw in ("Acme/Pay", "https://github.com/acme/pay.git", "git@github.com:Acme/pay.git",
                "ssh://git@github.com/acme/pay", "github.com/acme/pay", " acme/pay/ "):
        assert repositories.normalize_repo(raw) == "acme/pay", raw
    assert repositories.normalize_repo("gitlab.example.com/group/sub/pay") == "group/sub/pay"
    for bad in ("", "pay", "acme pay/x", None):
        assert repositories.normalize_repo(bad) is None


def test_path_prefixes_and_what_covers_a_change() -> None:
    assert repositories.normalize_prefixes(["./services/refunds", "/web//", "services/refunds/"]
                                           ) == ["services/refunds/", "web/"]
    with pytest.raises(repositories.RepositoryError):
        repositories.normalize_prefixes(["services/../secrets"])
    assert repositories.under("services/refunds/api.py", "services/refunds/")
    assert repositories.under("services/refunds", "services/refunds/")
    assert not repositories.under("services/refundsX/a.py", "services/refunds/")
    whole = ProjectRepository(id=1, project_id=1, repo="acme/mono", paths=[])
    refunds = ProjectRepository(id=2, project_id=2, repo="acme/mono", paths=["services/refunds/"])
    web = ProjectRepository(id=3, project_id=3, repo="acme/mono", paths=["web/"], is_primary=True)
    rows = [whole, refunds, web]
    # Covering every path wins; without paths every row, primary first.
    assert repositories.pick_rows(rows, ["services/refunds/a.py"]) == [refunds]
    assert repositories.pick_rows(rows, []) == [web, whole, refunds]
    # A change across two prefixes: the whole-repository row and the rows it touches.
    assert repositories.pick_rows(rows, ["services/refunds/a.py", "web/b.ts"]) == [
        web, whole, refunds]
    assert repositories.pick_rows(rows, ["docs/readme.md"]) == [whole]


async def _user(session, email: str, role: UserRole) -> None:
    session.add(User(email=email, hashed_password=hash_password("secret123"), role=role))
    await session.commit()


async def _login(client, email: str) -> dict[str, str]:
    resp = await client.post(f"{API}/auth/login",
                             data={"username": email, "password": "secret123"})
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _setup(client, db_session) -> dict[str, Any]:
    await _user(db_session, "admin@e.com", UserRole.admin)
    await _user(db_session, "dev@e.com", UserRole.engineer)
    admin = await _login(client, "admin@e.com")
    projects = {}
    for key, name in (("PAY", "Payments"), ("WEB", "Storefront"), ("OPS", "Platform")):
        projects[key] = (await client.post(f"{API}/projects", json={"key": key, "name": name},
                                           headers=admin)).json()["id"]
    return {"admin": admin, "dev": await _login(client, "dev@e.com"), "projects": projects}


@pytest.mark.asyncio
async def test_the_map_routes_and_who_may_write_them(client, db_session) -> None:
    s = await _setup(client, db_session)
    pay = s["projects"]["PAY"]
    added = await client.post(f"{API}/projects/{pay}/repositories",
                              json={"repo": "https://github.com/Acme/Mono.git",
                                    "paths": ["services/refunds"], "is_primary": True},
                              headers=s["admin"])
    assert added.status_code == 201, added.text
    row = added.json()
    assert row["repo"] == "acme/mono" and row["paths"] == ["services/refunds/"]
    # Mapped again: the new prefix is added, nothing duplicated.
    again = await client.post(f"{API}/projects/{pay}/repositories",
                              json={"repo": "acme/mono", "paths": ["services/ledger/"]},
                              headers=s["admin"])
    assert again.status_code == 200
    assert again.json()["paths"] == ["services/refunds/", "services/ledger/"]
    assert again.json()["is_primary"] is True
    # An engineer reads the map, and may not change it.
    listed = await client.get(f"{API}/projects/{pay}/repositories", headers=s["dev"])
    assert [r["repo"] for r in listed.json()] == ["acme/mono"]
    denied = await client.post(f"{API}/projects/{pay}/repositories", json={"repo": "acme/x"},
                               headers=s["dev"])
    assert denied.status_code == 403
    assert denied.json()["detail"]["code"] == "not_project_planner"
    bad = await client.post(f"{API}/projects/{pay}/repositories", json={"repo": "not a repo"},
                            headers=s["admin"])
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "invalid_repository"
    # One primary repository per project.
    await client.post(f"{API}/projects/{pay}/repositories",
                      json={"repo": "acme/pay-infra", "is_primary": True}, headers=s["admin"])
    rows = (await client.get(f"{API}/projects/{pay}/repositories", headers=s["admin"])).json()
    assert [(r["repo"], r["is_primary"]) for r in rows] == [
        ("acme/pay-infra", True), ("acme/mono", False)]
    gone = await client.delete(f"{API}/projects/{pay}/repositories/{row['id']}",
                               headers=s["admin"])
    assert gone.status_code == 204
    assert (await client.delete(f"{API}/projects/{pay}/repositories/{row['id']}",
                                headers=s["admin"])).status_code == 404


@pytest.mark.asyncio
async def test_projects_for_a_repo_read_the_map_then_the_code_bindings(
    client, db_session
) -> None:
    s = await _setup(client, db_session)
    p = s["projects"]
    await client.post(f"{API}/projects/{p['PAY']}/repositories",
                      json={"repo": "acme/mono", "paths": ["services/refunds/"]},
                      headers=s["admin"])
    await client.post(f"{API}/projects/{p['WEB']}/repositories",
                      json={"repo": "acme/mono", "paths": ["web/"], "is_primary": True},
                      headers=s["admin"])
    # OPS reaches the repository only through a component's code binding.
    component = ArchitectureComponent(project_id=p["OPS"], name="Deploy pipeline")
    db_session.add(component)
    await db_session.commit()
    await db_session.refresh(component)
    db_session.add(ComponentCodeBinding(component_id=component.id, repo="Acme/Mono",
                                        path_glob="infra/**"))
    await db_session.commit()

    def keys(resp: Any) -> list[tuple[str, str]]:
        return [(r["key"], r["found_by"]) for r in resp.json()]

    every = await client.get(f"{API}/repositories/projects", params={"repo": "ACME/mono"},
                             headers=s["dev"])
    assert keys(every) == [("WEB", "repository"), ("PAY", "repository"),
                           ("OPS", "code_binding")]
    refunds = await client.get(f"{API}/repositories/projects",
                               params={"repo": "acme/mono", "path": "services/refunds/api.py"},
                               headers=s["dev"])
    assert keys(refunds) == [("PAY", "repository"), ("OPS", "code_binding")]
    nothing = await client.get(f"{API}/repositories/projects", params={"repo": "acme/other"},
                               headers=s["dev"])
    assert nothing.json() == []
    # The work queue's rule is the same union, so a mapped repository finds its work.
    assert await work_service.projects_for_repo(db_session, "acme/mono") == {
        p["PAY"], p["WEB"], p["OPS"]}
