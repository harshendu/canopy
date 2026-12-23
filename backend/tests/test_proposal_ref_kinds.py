"""A `*_ref` in a proposal names an item of the right kind (USER_FLOWS §AA1).

`predecessor_ref`, `successor_ref`, `task_ref` and `blocking_task_ref` name a task created in
the proposal; anything else is 422 `invalid_ref` at staging, revising and apply, and the
preview says the same, as `parent_ref` is refused with `invalid_parent`."""

from __future__ import annotations

from typing import Any

import pytest
from sqlmodel import col, select

from app.models.project import Blocker, Dependency, Milestone, Task
from app.models.proposal import ProposalItem
from tests.test_proposal_revise import _setup, _stage, _task

API = "/api/v1"

MILESTONE = {"entity_type": "milestone", "action": "create", "ref": "x",
             "payload": {"name": "Beta"}}


def _others(task: int) -> dict[str, list[dict[str, Any]]]:
    """Items that declare the ref `x` and are not a task, each after what it needs."""
    return {
        "milestone": [MILESTONE],
        "dependency": [
            {"entity_type": "task", "action": "create", "ref": "y", "payload": {"name": "Y"}},
            {"entity_type": "dependency", "action": "create", "ref": "x",
             "payload": {"predecessor_ref": "y", "successor_id": task}},
        ],
        "blocker": [{"entity_type": "blocker", "action": "create", "ref": "x",
                     "payload": {"task_id": task, "reason": "No access"}}],
    }


def _pointing(ref_key: str, task: int) -> dict[str, Any]:
    """An item whose `ref_key` names `x`."""
    if ref_key == "predecessor_ref":
        payload, entity = {"predecessor_ref": "x", "successor_id": task}, "dependency"
    elif ref_key == "successor_ref":
        payload, entity = {"predecessor_id": task, "successor_ref": "x"}, "dependency"
    elif ref_key == "task_ref":
        payload, entity = {"task_ref": "x", "reason": "Waiting"}, "blocker"
    else:
        payload = {"task_id": task, "blocking_task_ref": "x", "reason": "Waiting"}
        entity = "blocker"
    return {"entity_type": entity, "action": "create", "payload": payload}


REF_KEYS = ("predecessor_ref", "successor_ref", "task_ref", "blocking_task_ref")


async def _written(session: Any) -> tuple[int, int, int, int]:
    await session.commit()  # a fresh snapshot: MySQL and MariaDB keep the first read's
    session.expire_all()
    counts = []
    for model in (Task, Milestone, Dependency, Blocker):
        counts.append(len((await session.execute(select(model))).scalars().all()))
    return counts[0], counts[1], counts[2], counts[3]


def _refused(resp: Any, ref_key: str) -> None:
    assert resp.status_code == 422, resp.text
    detail = resp.json()["detail"]
    assert detail["code"] == "invalid_ref", resp.text
    assert f"{ref_key} 'x' does not name a task" in detail["message"], resp.text


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["milestone", "dependency", "blocker"])
@pytest.mark.parametrize("ref_key", REF_KEYS)
async def test_a_ref_to_something_that_is_not_a_task_is_refused_at_staging(
    client: Any, db_session: Any, ref_key: str, kind: str
) -> None:
    full, project = await _setup(client, db_session)
    task = await _task(client, full, project, "Build")

    resp = await client.post(f"{API}/proposals", headers=full, json={
        "scope_level": "project", "scope_id": project, "title": "T",
        "items": [*_others(task)[kind], _pointing(ref_key, task)]})

    _refused(resp, ref_key)
    assert (await client.get(f"{API}/proposals", headers=full)).json() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("ref_key", REF_KEYS)
async def test_a_ref_to_a_task_of_the_proposal_is_applied_as_previewed(
    client: Any, db_session: Any, ref_key: str
) -> None:
    full, project = await _setup(client, db_session)
    task = await _task(client, full, project, "Build")
    made = {"entity_type": "task", "action": "create", "ref": "x",
            "payload": {"name": "Design", "duration": 2}}
    staged = await _stage(client, full, project, [made, _pointing(ref_key, task)])

    preview = (await client.get(f"{API}/proposals/{staged['id']}/preview", headers=full)).json()
    assert preview["can_apply"], preview["issues"]
    resp = await client.post(f"{API}/proposals/{staged['id']}/apply", headers=full)
    assert resp.status_code == 200, resp.text
    assert resp.json()["applied"] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("ref_key", REF_KEYS)
async def test_a_revision_may_not_add_a_ref_to_something_that_is_not_a_task(
    client: Any, db_session: Any, ref_key: str
) -> None:
    full, project = await _setup(client, db_session)
    task = await _task(client, full, project, "Build")
    staged = await _stage(client, full, project, [MILESTONE])

    resp = await client.post(f"{API}/proposals/{staged['id']}/revise", headers=full,
                             json={"add_items": [_pointing(ref_key, task)]})

    _refused_revision(resp, ref_key)
    after = (await client.get(f"{API}/proposals/{staged['id']}", headers=full)).json()
    assert (after["revision"], len(after["items"])) == (1, 1)


def _refused_revision(resp: Any, ref_key: str) -> None:
    assert resp.status_code == 422, resp.text
    detail = resp.json()["detail"]
    assert detail["code"] == "invalid_ref", resp.text
    assert f"{ref_key} 'x' does not name a task" in detail["message"], resp.text


@pytest.mark.asyncio
async def test_a_revision_may_not_put_another_kind_behind_a_ref_in_use(
    client: Any, db_session: Any
) -> None:
    full, project = await _setup(client, db_session)
    task = await _task(client, full, project, "Build")
    made = {"entity_type": "task", "action": "create", "ref": "x", "payload": {"name": "Design"}}
    staged = await _stage(client, full, project, [made, _pointing("task_ref", task)])

    resp = await client.post(f"{API}/proposals/{staged['id']}/revise", headers=full, json={
        "remove_item_ids": [staged["items"][0]["id"]], "add_items": [MILESTONE]})

    _refused_revision(resp, "task_ref")


@pytest.mark.asyncio
@pytest.mark.parametrize("ref_key", REF_KEYS)
async def test_a_wrong_ref_stored_before_is_refused_by_preview_and_apply(
    client: Any, db_session: Any, ref_key: str
) -> None:
    """A proposal staged before the check: it previews as not applicable and applies nothing."""
    full, project = await _setup(client, db_session)
    task = await _task(client, full, project, "Build")
    made = {"entity_type": "task", "action": "create", "ref": "x", "payload": {"name": "Design"}}
    staged = await _stage(client, full, project, [made, _pointing(ref_key, task)])
    # What an earlier canopy took: the ref names a milestone.
    first = (await db_session.execute(select(ProposalItem).order_by(col(ProposalItem.id)))
             ).scalars().first()
    first.entity_type = "milestone"
    first.payload = {"name": "Beta", "project_id": project}
    await db_session.commit()
    before = await _written(db_session)

    preview = (await client.get(f"{API}/proposals/{staged['id']}/preview", headers=full)).json()
    assert not preview["can_apply"]
    assert [i["error"] for i in preview["issues"]] == [f"{ref_key} 'x' does not name a task"]
    resp = await client.post(f"{API}/proposals/{staged['id']}/apply", headers=full)

    _refused(resp, ref_key)
    assert await _written(db_session) == before
