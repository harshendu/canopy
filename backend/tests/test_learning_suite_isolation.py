"""Isolation — docs/LEARNING_SUITE.md §2.4: with the link off (or the gate off), canopy behaves
exactly as it does without the link. Each later pull request of the learning-suite work adds
its own cases here.

- the profile routes answer 409 `learning_suite_off` (403 `feature_disabled` with the gate
  off); the handshake answers standalone and stores nothing;
- the work brief has no `learning` block;
- switching the link off keeps every profile, hidden;
- the repository map is core: it works in either mode;
- the suite's vocabulary and the profile's validator are imported only by the link's code and
  the brief's block.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest

from app.core.security import hash_password
from app.models.base import UserRole
from app.models.user import User

API = "/api/v1"
APP = Path(__file__).resolve().parent.parent / "app"


async def _setup(client, db_session) -> dict[str, Any]:
    db_session.add(User(email="admin@e.com", hashed_password=hash_password("secret123"),
                        role=UserRole.admin))
    await db_session.commit()
    resp = await client.post(f"{API}/auth/login",
                             data={"username": "admin@e.com", "password": "secret123"})
    admin = {"Authorization": f"Bearer {resp.json()['access_token']}"}
    project = (await client.post(f"{API}/projects", json={"key": "PAY", "name": "Payments"},
                                 headers=admin)).json()
    task = (await client.post(f"{API}/tasks", json={"project_id": project["id"],
                                                    "name": "Refund export", "duration": 2},
                              headers=admin)).json()
    return {"admin": admin, "pid": project["id"], "tid": task["id"]}


def _profile_calls(pid: int, tid: int) -> list[tuple[str, str, dict[str, Any] | None]]:
    return [
        ("get", f"/projects/{pid}/dev-profile", None),
        ("put", f"/projects/{pid}/dev-profile", {"effort": "medium"}),
        ("delete", f"/projects/{pid}/dev-profile", None),
        ("get", f"/tasks/{tid}/dev-profile", None),
        ("put", f"/tasks/{tid}/dev-profile", {"effort": "heavy"}),
        ("delete", f"/tasks/{tid}/dev-profile", None),
        ("get", f"/tasks/{tid}/dev-profile/effective", None),
        ("post", f"/tasks/{tid}/dev-profile/waivers", {"reason": "a copy fix"}),
    ]


async def _call(client, method: str, path: str, body: dict[str, Any] | None,
                headers: dict[str, str]) -> Any:
    kwargs: dict[str, Any] = {"headers": headers}
    if body is not None:
        kwargs["json"] = body
    return await getattr(client, method)(f"{API}{path}", **kwargs)


@pytest.mark.asyncio
async def test_with_the_link_off_profiles_answer_learning_suite_off(client, db_session) -> None:
    s = await _setup(client, db_session)
    for method, path, body in _profile_calls(s["pid"], s["tid"]):
        resp = await _call(client, method, path, body, s["admin"])
        assert resp.status_code == 409, (method, path, resp.text)
        assert resp.json()["detail"]["code"] == "learning_suite_off"
    view = (await client.get(f"{API}/integrations/learning-suite", headers=s["admin"])).json()
    assert view["mode"] == "standalone"
    brief = (await client.get(f"{API}/tasks/{s['tid']}/brief", headers=s["admin"])).json()
    assert "learning" not in brief


@pytest.mark.asyncio
async def test_with_the_gate_off_everything_of_the_link_is_feature_disabled(
    client, db_session
) -> None:
    s = await _setup(client, db_session)
    await client.put(f"{API}/admin/learning-suite", json={"mode": "connected"},
                     headers=s["admin"])
    await client.put(f"{API}/tasks/{s['tid']}/dev-profile", json={"effort": "heavy"},
                     headers=s["admin"])
    off = await client.patch(f"{API}/admin/features/integrations.learning_suite",
                           json={"enabled": False}, headers=s["admin"])
    assert off.status_code == 200, off.text
    calls = [*_profile_calls(s["pid"], s["tid"]),
             ("get", "/integrations/learning-suite", None),
             ("put", "/admin/learning-suite", {"mode": "standalone"}),
             ("post", "/integrations/learning-suite/handshake",
              {"suite": {"name": "review-context", "version": "0.19.0"}, "contract": "2.0"})]
    for method, path, body in calls:
        resp = await _call(client, method, path, body, s["admin"])
        assert resp.status_code == 403, (method, path, resp.text)
        assert resp.json()["detail"]["code"] == "feature_disabled"
    # Standalone whatever the link says: no learning block in the brief.
    brief = (await client.get(f"{API}/tasks/{s['tid']}/brief", headers=s["admin"])).json()
    assert "learning" not in brief
    # The repository map is core.
    added = await client.post(f"{API}/projects/{s['pid']}/repositories",
                              json={"repo": "acme/pay"}, headers=s["admin"])
    assert added.status_code == 201
    found = await client.get(f"{API}/repositories/projects", params={"repo": "acme/pay"},
                             headers=s["admin"])
    assert [p["key"] for p in found.json()] == ["PAY"]


@pytest.mark.asyncio
async def test_connected_the_brief_carries_the_learning_block(client, db_session) -> None:
    s = await _setup(client, db_session)
    await client.put(f"{API}/admin/learning-suite", json={"mode": "connected"},
                     headers=s["admin"])
    await client.put(f"{API}/projects/{s['pid']}/dev-profile",
                     json={"effort": "medium", "minimum": "medium", "required": ["security"]},
                     headers=s["admin"])
    await client.put(f"{API}/tasks/{s['tid']}/dev-profile",
                     json={"kits": ["frontend", "ux"], "stages": {"review": "heavy"}},
                     headers=s["admin"])
    brief = (await client.get(f"{API}/tasks/{s['tid']}/brief",
                              params={"role": "implementer"}, headers=s["admin"])).json()
    block = brief["learning"]
    assert block["trust"] == "policy"
    assert block["profile"]["effective"] == {
        "effort": "medium", "stages": {"review": "heavy"}, "kits": ["frontend", "ux"],
        "minimum": "medium", "required": ["security"]}
    key = brief["task"]["key"]
    assert block["profile"]["from"]["effort"] == "project PAY"
    assert block["profile"]["from"]["kits"] == f"task {key}"
    assert block["run"].startswith("/review-context:brief")
    import json

    assert len(json.dumps(block)) < 1024

    # Off again: the block goes, and the profiles stay (hidden), back when it is on again.
    await client.put(f"{API}/admin/learning-suite", json={"mode": "standalone"},
                     headers=s["admin"])
    assert "learning" not in (await client.get(f"{API}/tasks/{s['tid']}/brief",
                                               headers=s["admin"])).json()
    await client.put(f"{API}/admin/learning-suite", json={"mode": "connected"},
                     headers=s["admin"])
    kept = (await client.get(f"{API}/tasks/{s['tid']}/dev-profile",
                             headers=s["admin"])).json()
    assert kept["profile"]["kits"] == ["frontend", "ux"]


# The modules that may import the suite's vocabulary or the profile's validator directly: the
# link's own code, the profile service, and the brief's block (lazily).
_ALLOWED = {
    "app.services.dev_profile": {
        "services/suite_vocabulary.py", "services/learning_suite.py",
        "services/dev_profile_service.py",
    },
    "app.services.suite_vocabulary": {
        "services/learning_suite.py", "services/work_brief.py",
    },
}


def _imports(tree: ast.AST) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
            found.update(f"{node.module}.{alias.name}" for alias in node.names)
    return found


def test_the_vocabulary_and_the_validator_stay_with_the_link() -> None:
    offenders: list[str] = []
    for path in APP.rglob("*.py"):
        where = str(path.relative_to(APP))
        imported = _imports(ast.parse(path.read_text()))
        for module, allowed in _ALLOWED.items():
            if module in imported and where not in allowed and where != module.replace(
                    "app.", "").replace(".", "/") + ".py":
                offenders.append(f"{where} imports {module}")
    assert offenders == []
