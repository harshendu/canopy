"""A task's parent names a task, and no task is its own ancestor (USER_FLOWS §C).

The task routes refuse both with 422 `invalid_parent`; a parent in another project stays
allowed (the tracker sync and initiative proposals use it)."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from sqlmodel import col, select, update

from app.core.security import hash_password
from app.models.base import UserRole
from app.models.draft import DraftTask
from app.models.project import Initiative, Project, Task
from app.models.user import User

API = "/api/v1"
# Past what an id column holds: PostgreSQL's driver raises on the first, SQLite's on the second.
TOO_BIG = (3_000_000_000, 2**70)


async def _admin(client: Any, session: Any) -> dict[str, str]:
    session.add(User(email="root@e.com", hashed_password=hash_password("secret123"),
                     role=UserRole.admin))
    await session.commit()
    resp = await client.post(f"{API}/auth/login",
                             data={"username": "root@e.com", "password": "secret123"})
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _projects(session: Any) -> tuple[int, int, int]:
    """An initiative with two projects."""
    initiative = Initiative(key="I", name="I")
    session.add(initiative)
    await session.flush()
    one = Project(key="ONE", name="One", initiative_id=initiative.id,
                  start_date=date(2026, 1, 1))
    two = Project(key="TWO", name="Two", initiative_id=initiative.id,
                  start_date=date(2026, 1, 1))
    session.add_all([one, two])
    await session.commit()
    assert initiative.id and one.id and two.id
    return initiative.id, one.id, two.id


async def _task(client: Any, headers: dict[str, str], project: int, name: str,
                **more: Any) -> int:
    resp = await client.post(f"{API}/tasks", headers=headers,
                             json={"project_id": project, "name": name, **more})
    assert resp.status_code == 201, resp.text
    return int(resp.json()["id"])


def _refusal(resp: Any) -> tuple[int, str]:
    return resp.status_code, resp.json()["detail"]["code"]


async def _parents(session: Any) -> dict[str, int | None]:
    await session.commit()  # a fresh snapshot: MySQL and MariaDB keep the first read's
    session.expire_all()
    rows = (await session.execute(select(Task).order_by(col(Task.id)))).scalars().all()
    return {row.name: row.parent_id for row in rows}


# --- A parent that names no task ------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_task_cannot_be_made_under_a_task_that_does_not_exist(
    client: Any, db_session: Any
) -> None:
    headers = await _admin(client, db_session)
    _, one, two = await _projects(db_session)

    resp = await client.post(f"{API}/tasks", headers=headers,
                             json={"project_id": one, "name": "Sub", "parent_id": 9999})

    assert _refusal(resp) == (422, "invalid_parent")
    assert await _parents(db_session) == {}
    # A parent in another project stays allowed.
    phase = await _task(client, headers, two, "Phase")
    await _task(client, headers, one, "Sub", parent_id=phase)
    assert (await _parents(db_session))["Sub"] == phase


@pytest.mark.asyncio
async def test_a_task_cannot_be_moved_under_a_task_that_does_not_exist(
    client: Any, db_session: Any
) -> None:
    headers = await _admin(client, db_session)
    _, one, two = await _projects(db_session)
    phase = await _task(client, headers, two, "Phase")
    sub = await _task(client, headers, one, "Sub", parent_id=phase)

    resp = await client.patch(f"{API}/tasks/{sub}", headers=headers,
                              json={"parent_id": 9999, "name": "Renamed"})

    assert _refusal(resp) == (422, "invalid_parent")
    assert await _parents(db_session) == {"Phase": None, "Sub": phase}
    cleared = await client.patch(f"{API}/tasks/{sub}", headers=headers,
                                 json={"parent_id": None})
    assert cleared.status_code == 200, cleared.text
    assert (await _parents(db_session))["Sub"] is None


@pytest.mark.asyncio
async def test_an_id_no_column_can_hold_names_no_parent(client: Any, db_session: Any) -> None:
    headers = await _admin(client, db_session)
    _, one, _two = await _projects(db_session)
    a, b, _c = await _chain(client, headers, one)
    _plan_id, (draft,) = await _plan(client, headers, one, "D")
    kept = await _stage(client, headers, one, [_move(a, None)])
    item = f"{API}/proposals/{kept.json()['id']}/items/{kept.json()['items'][0]['id']}"

    for huge in TOO_BIG:
        made = await client.post(f"{API}/tasks", headers=headers,
                                 json={"project_id": one, "name": "N", "parent_id": huge})
        assert _refusal(made) == (422, "invalid_parent")
        moved = await client.patch(f"{API}/tasks/{a}", headers=headers,
                                   json={"parent_id": huge})
        assert _refusal(moved) == (422, "invalid_parent")
        for items in (
            [{"entity_type": "task", "action": "create",
              "payload": {"name": "N", "parent_id": huge}}],
            [_move(a, huge)],
            [_move(a, b), _move(b, huge)],  # the first one's loop walk passes through it
        ):
            staged = await _stage(client, headers, one, items)
            assert _refusal(staged) == (422, "invalid_parent"), (items, staged.text)
        assert _refusal(await _nest(client, headers, draft, huge)) == (422, "invalid_parent")
        edit = await client.patch(item, json={"overrides": {"parent_id": huge}},
                                  headers=headers)
        assert _refusal(edit) == (422, "invalid_parent"), edit.text


# --- No task is its own ancestor ------------------------------------------------------------


async def _store_parent(session: Any, task_id: int, parent_id: int | None) -> None:
    """A parent as a database may already hold it: written past the routes' checks."""
    await session.execute(update(Task).where(col(Task.id) == task_id)
                          .values(parent_id=parent_id))
    await session.commit()


@pytest.mark.asyncio
async def test_a_task_cannot_be_moved_under_itself_or_its_own_subtask(
    client: Any, db_session: Any
) -> None:
    headers = await _admin(client, db_session)
    _, one, two = await _projects(db_session)
    a = await _task(client, headers, one, "A")
    b = await _task(client, headers, two, "B", parent_id=a)  # a parent in another project
    c = await _task(client, headers, one, "C", parent_id=b)

    for task, parent in ((a, a), (a, b), (a, c), (b, c)):
        resp = await client.patch(f"{API}/tasks/{task}", headers=headers,
                                  json={"parent_id": parent})
        assert _refusal(resp) == (422, "invalid_parent"), (task, parent)
    assert await _parents(db_session) == {"A": None, "B": a, "C": b}
    # A move that loops nothing is allowed: up, and back under a former sibling line.
    for task, parent in ((c, a), (c, b)):
        resp = await client.patch(f"{API}/tasks/{task}", headers=headers,
                                  json={"parent_id": parent})
        assert resp.status_code == 200, resp.text


@pytest.mark.asyncio
async def test_a_loop_already_stored_can_be_edited_and_undone(
    client: Any, db_session: Any
) -> None:
    headers = await _admin(client, db_session)
    _, one, _two = await _projects(db_session)
    a = await _task(client, headers, one, "A")
    b = await _task(client, headers, one, "B", parent_id=a)
    c = await _task(client, headers, one, "C")
    await _store_parent(db_session, a, b)

    # Other fields, and the parent sent back as it is, are not held up by the loop.
    renamed = await client.patch(f"{API}/tasks/{a}", headers=headers,
                                 json={"name": "A2", "parent_id": b})
    assert renamed.status_code == 200, renamed.text
    # A task hung under the loop is not itself part of one, so it stays allowed.
    under = await client.patch(f"{API}/tasks/{c}", headers=headers, json={"parent_id": a})
    assert under.status_code == 200, under.text
    broken = await client.patch(f"{API}/tasks/{a}", headers=headers, json={"parent_id": None})
    assert broken.status_code == 200, broken.text
    assert await _parents(db_session) == {"A2": None, "B": a, "C": a}


# --- Proposals ------------------------------------------------------------------------------


def _move(task: int, parent: int | None) -> dict[str, Any]:
    return {"entity_type": "task", "action": "update", "entity_id": task,
            "payload": {"parent_id": parent}}


async def _stage(client: Any, headers: dict[str, str], project: int,
                 items: list[dict[str, Any]]) -> Any:
    return await client.post(f"{API}/proposals", headers=headers, json={
        "scope_level": "project", "scope_id": project, "title": "Restructure", "items": items})


async def _chain(client: Any, headers: dict[str, str], project: int) -> tuple[int, int, int]:
    """A, B under it, and C on its own."""
    a = await _task(client, headers, project, "A")
    b = await _task(client, headers, project, "B", parent_id=a)
    c = await _task(client, headers, project, "C")
    return a, b, c


@pytest.mark.asyncio
async def test_staging_refuses_a_parent_that_loops_or_names_nothing(
    client: Any, db_session: Any
) -> None:
    headers = await _admin(client, db_session)
    _, one, two = await _projects(db_session)
    a, b, c = await _chain(client, headers, one)
    other = await _task(client, headers, two, "Outside")
    milestone = {"entity_type": "milestone", "action": "create", "ref": "ms",
                 "payload": {"name": "GA"}}
    refused = [
        [_move(a, a)],
        [_move(a, b)],
        [_move(a, c), _move(c, b)],  # each alone is fine; together they loop
        [_move(c, 9999)],
        [_move(c, other)],  # outside the proposal's scope, as for a new task
        [{"entity_type": "task", "action": "create", "payload": {"name": "N",
                                                                "parent_id": 9999}}],
        [milestone, {"entity_type": "task", "action": "create",
                     "payload": {"name": "N", "parent_ref": "ms"}}],
    ]
    for items in refused:
        resp = await _stage(client, headers, one, items)
        assert _refusal(resp) == (422, "invalid_parent"), (items, resp.text)
    assert (await client.get(f"{API}/proposals", headers=headers)).json() == []


@pytest.mark.asyncio
async def test_a_proposal_may_turn_a_branch_upside_down(client: Any, db_session: Any) -> None:
    """B under A becomes A under B. The first change alone would loop; the two together do
    not, whatever their order, and the preview shows what apply makes."""
    headers = await _admin(client, db_session)
    _, one, _two = await _projects(db_session)
    a, b, _c = await _chain(client, headers, one)

    staged = await _stage(client, headers, one, [_move(a, b), _move(b, None)])
    assert staged.status_code == 201, staged.text
    pid = staged.json()["id"]
    preview = (await client.get(f"{API}/proposals/{pid}/preview", headers=headers)).json()
    assert preview["can_apply"] is True, preview["issues"]
    shown = {t["id"]: t["parent"] for t in preview["projects"][0]["proposed"]["tasks"]}
    assert (shown[a], shown[b]) == (b, 0)

    applied = await client.post(f"{API}/proposals/{pid}/apply", headers=headers)

    assert applied.status_code == 200, applied.text
    assert await _parents(db_session) == {"A": b, "B": None, "C": None}


@pytest.mark.asyncio
async def test_a_revision_or_override_cannot_introduce_a_loop(
    client: Any, db_session: Any
) -> None:
    headers = await _admin(client, db_session)
    _, one, _two = await _projects(db_session)
    a, b, c = await _chain(client, headers, one)
    staged = await _stage(client, headers, one, [_move(c, a)])
    assert staged.status_code == 201, staged.text
    pid, item = staged.json()["id"], staged.json()["items"][0]["id"]

    for body in (
        {"add_items": [_move(a, c)]},
        {"update_items": [{"item_id": item, "payload": {"parent_id": c}}]},
    ):
        resp = await client.post(f"{API}/proposals/{pid}/revise", json=body, headers=headers)
        assert _refusal(resp) == (422, "invalid_parent"), resp.text
    override = await client.patch(f"{API}/proposals/{pid}/items/{item}",
                                  json={"overrides": {"parent_id": c}}, headers=headers)
    assert _refusal(override) == (422, "invalid_parent"), override.text
    detail = (await client.get(f"{API}/proposals/{pid}", headers=headers)).json()
    assert detail["revision"] == 1
    assert [(i["payload"], i["overrides"]) for i in detail["items"]] == [({"parent_id": a}, None)]

    fine = await client.patch(f"{API}/proposals/{pid}/items/{item}",
                              json={"overrides": {"parent_id": b}}, headers=headers)
    assert fine.status_code == 200, fine.text


@pytest.mark.asyncio
async def test_an_override_that_closes_a_loop_on_another_change_is_refused(
    client: Any, db_session: Any
) -> None:
    """B is under A. The plan takes B out and puts A under it: an override that puts B back
    restates B's parent, so the loop is the other change's."""
    headers = await _admin(client, db_session)
    _, one, _two = await _projects(db_session)
    a, b, c = await _chain(client, headers, one)
    staged = await _stage(client, headers, one, [_move(b, None), _move(a, b)])
    assert staged.status_code == 201, staged.text
    pid = staged.json()["id"]
    item = f"{API}/proposals/{pid}/items/{staged.json()['items'][0]['id']}"

    back = await client.patch(item, json={"overrides": {"parent_id": a}}, headers=headers)

    assert _refusal(back) == (422, "invalid_parent"), back.text
    detail = (await client.get(f"{API}/proposals/{pid}", headers=headers)).json()
    assert [i["overrides"] for i in detail["items"]] == [None, None]
    # One that leaves no loop is kept, and may be cleared again.
    fine = await client.patch(item, json={"overrides": {"parent_id": c}}, headers=headers)
    assert fine.status_code == 200, fine.text
    cleared = await client.patch(item, json={"overrides": {}}, headers=headers)
    assert cleared.status_code == 200, cleared.text


@pytest.mark.asyncio
async def test_clearing_an_override_cannot_bring_a_loop_back(
    client: Any, db_session: Any
) -> None:
    """A goes under C in the plan. The reviewer keeps A where it is and puts C under A:
    clearing the first override would now loop."""
    headers = await _admin(client, db_session)
    _, one, _two = await _projects(db_session)
    a, _b, c = await _chain(client, headers, one)
    staged = await _stage(client, headers, one, [_move(a, c), _move(c, None)])
    assert staged.status_code == 201, staged.text
    pid = staged.json()["id"]
    first, second = (f"{API}/proposals/{pid}/items/{i['id']}" for i in staged.json()["items"])
    for url, parent in ((first, None), (second, a)):
        kept = await client.patch(url, json={"overrides": {"parent_id": parent}},
                                  headers=headers)
        assert kept.status_code == 200, kept.text

    cleared = await client.patch(first, json={"overrides": {}}, headers=headers)

    assert _refusal(cleared) == (422, "invalid_parent"), cleared.text
    detail = (await client.get(f"{API}/proposals/{pid}", headers=headers)).json()
    assert [i["overrides"] for i in detail["items"]] == [{"parent_id": None}, {"parent_id": a}]


@pytest.mark.asyncio
async def test_an_excluded_change_takes_no_part_in_the_loop_check(
    client: Any, db_session: Any
) -> None:
    """Leaving out one half of a turned branch leaves a loop; leaving out the change that
    loops lets the rest apply. A change left out untangles nothing for an edit."""
    headers = await _admin(client, db_session)
    _, one, _two = await _projects(db_session)
    a, b, c = await _chain(client, headers, one)
    turned = await _stage(client, headers, one, [_move(a, b), _move(b, None)])
    assert turned.status_code == 201, turned.text
    pid = turned.json()["id"]
    second = turned.json()["items"][1]["id"]
    left = await client.patch(f"{API}/proposals/{pid}/items/{second}",
                              json={"excluded": True}, headers=headers)
    assert left.status_code == 200, left.text

    resp = await client.post(f"{API}/proposals/{pid}/apply", headers=headers)

    assert _refusal(resp) == (422, "invalid_parent"), resp.text
    assert await _parents(db_session) == {"A": None, "B": a, "C": None}

    staged = await _stage(client, headers, one, [_move(c, a)])
    assert staged.status_code == 201, staged.text
    pid, first = staged.json()["id"], staged.json()["items"][0]["id"]
    added = await client.post(f"{API}/proposals/{pid}/revise", headers=headers,
                              json={"add_items": [_move(b, None)]})
    assert added.status_code == 200, added.text
    grown = await client.patch(f"{API}/tasks/{a}", json={"parent_id": c}, headers=headers)
    assert grown.status_code == 200, grown.text  # C → A now loops
    out = await client.patch(f"{API}/proposals/{pid}/items/{first}",
                             json={"excluded": True}, headers=headers)
    assert out.status_code == 200, out.text

    resp = await client.post(f"{API}/proposals/{pid}/apply", headers=headers)

    assert resp.status_code == 200, resp.text
    assert await _parents(db_session) == {"A": c, "B": None, "C": None}

    # B → nothing would let C go under B's subtree, but it is left out.
    moved = await client.patch(f"{API}/tasks/{b}", json={"parent_id": a}, headers=headers)
    assert moved.status_code == 200, moved.text  # C, then A, then B
    staged = await _stage(client, headers, one, [_move(a, None), _move(c, None)])
    assert staged.status_code == 201, staged.text
    pid = staged.json()["id"]
    first, second = (i["id"] for i in staged.json()["items"])
    left = await client.patch(f"{API}/proposals/{pid}/items/{first}",
                              json={"excluded": True}, headers=headers)
    assert left.status_code == 200, left.text
    edit = await client.patch(f"{API}/proposals/{pid}/items/{second}",
                              json={"overrides": {"parent_id": b}}, headers=headers)
    assert _refusal(edit) == (422, "invalid_parent"), edit.text


@pytest.mark.asyncio
async def test_only_the_last_value_a_task_is_given_is_judged(
    client: Any, db_session: Any
) -> None:
    headers = await _admin(client, db_session)
    _, one, _two = await _projects(db_session)
    a, b, c = await _chain(client, headers, one)

    staged = await _stage(client, headers, one, [_move(a, b), _move(a, c)])

    assert staged.status_code == 201, staged.text
    applied = await client.post(f"{API}/proposals/{staged.json()['id']}/apply",
                                headers=headers)
    assert applied.status_code == 200, applied.text
    assert await _parents(db_session) == {"A": c, "B": a, "C": None}


@pytest.mark.asyncio
async def test_apply_refuses_a_loop_the_plan_has_since_grown_into(
    client: Any, db_session: Any
) -> None:
    headers = await _admin(client, db_session)
    _, one, _two = await _projects(db_session)
    a, b, c = await _chain(client, headers, one)
    staged = await _stage(client, headers, one, [_move(c, b)])
    pid = staged.json()["id"]
    moved = await client.patch(f"{API}/tasks/{a}", json={"parent_id": c}, headers=headers)
    assert moved.status_code == 200, moved.text

    preview = (await client.get(f"{API}/proposals/{pid}/preview", headers=headers)).json()
    assert preview["can_apply"] is False
    shown = {t["id"]: t["parent"] for t in preview["projects"][0]["proposed"]["tasks"]}
    assert shown[c] == 0  # the refused change is not drawn

    resp = await client.post(f"{API}/proposals/{pid}/apply", headers=headers)

    assert _refusal(resp) == (422, "invalid_parent"), resp.text
    assert await _parents(db_session) == {"A": c, "B": a, "C": None}


# --- Draft plans ----------------------------------------------------------------------------


async def _plan(client: Any, headers: dict[str, str], project: int,
                *names: str) -> tuple[int, list[int]]:
    plan = await client.post(f"{API}/projects/{project}/draft-plans", headers=headers,
                             json={"title": "Plan"})
    assert plan.status_code == 201, plan.text
    ids = []
    for name in names:
        made = await client.post(f"{API}/draft-plans/{plan.json()['id']}/tasks",
                                 headers=headers, json={"name": name})
        assert made.status_code == 201, made.text
        ids.append(int(made.json()["id"]))
    return int(plan.json()["id"]), ids


async def _nest(client: Any, headers: dict[str, str], task: int, parent: int | None) -> Any:
    return await client.patch(f"{API}/draft-tasks/{task}", headers=headers,
                              json={"parent_id": parent})


@pytest.mark.asyncio
async def test_a_draft_task_cannot_be_nested_into_a_loop(
    client: Any, db_session: Any
) -> None:
    headers = await _admin(client, db_session)
    _, one, _two = await _projects(db_session)
    _plan_id, (a, b, c) = await _plan(client, headers, one, "A", "B", "C")
    assert (await _nest(client, headers, b, a)).status_code == 200
    assert (await _nest(client, headers, c, b)).status_code == 200

    for parent in (a, b, c):
        assert _refusal(await _nest(client, headers, a, parent)) == (422, "invalid_parent")


@pytest.mark.asyncio
async def test_a_plan_that_loops_is_not_finalised(client: Any, db_session: Any) -> None:
    headers = await _admin(client, db_session)
    _, one, _two = await _projects(db_session)
    plan, (a, b) = await _plan(client, headers, one, "A", "B")
    assert (await _nest(client, headers, b, a)).status_code == 200
    # As a database may hold it from before the check.
    await db_session.execute(update(DraftTask).where(col(DraftTask.id) == a)
                             .values(parent_id=b))
    await db_session.commit()

    resp = await client.post(f"{API}/draft-plans/{plan}/finalize", json={}, headers=headers)

    assert _refusal(resp) == (422, "invalid_parent"), resp.text
    assert await _parents(db_session) == {}


@pytest.mark.asyncio
async def test_a_second_finalise_cannot_loop_the_live_plan(
    client: Any, db_session: Any
) -> None:
    """The plan nests B under A. After it was made, a person turned the two round; finalising
    again would nest each under the other."""
    headers = await _admin(client, db_session)
    _, one, _two = await _projects(db_session)
    plan, (a, b) = await _plan(client, headers, one, "A", "B")
    assert (await _nest(client, headers, b, a)).status_code == 200
    first = await client.post(f"{API}/draft-plans/{plan}/finalize", json={}, headers=headers)
    assert first.status_code == 200, first.text
    made = {r["name"]: r["task_id"] for r in first.json()["results"]}
    for task, parent in ((made["B"], None), (made["A"], made["B"])):
        moved = await client.patch(f"{API}/tasks/{task}", json={"parent_id": parent},
                                   headers=headers)
        assert moved.status_code == 200, moved.text
    renamed = await client.patch(f"{API}/draft-tasks/{a}", json={"name": "A renamed"},
                                 headers=headers)
    assert renamed.status_code == 200, renamed.text

    resp = await client.post(f"{API}/draft-plans/{plan}/finalize", json={}, headers=headers)

    assert _refusal(resp) == (422, "invalid_parent"), resp.text
    assert await _parents(db_session) == {"A": made["B"], "B": None}
