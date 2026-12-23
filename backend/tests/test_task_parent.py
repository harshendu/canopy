"""A task's parent names a task, and no task is its own ancestor (USER_FLOWS §C).

The task routes refuse both with 422 `invalid_parent`; a parent in another project stays
allowed (the tracker sync and initiative proposals use it)."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from sqlmodel import col, select

from app.core.security import hash_password
from app.models.base import UserRole
from app.models.project import Initiative, Project, Task
from app.models.user import User

API = "/api/v1"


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
