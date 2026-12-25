"""An id a task body names must name something (USER_FLOWS §C1).

`POST /tasks` and `PATCH /tasks/{id}` answer 422 for a project, spec or engineer that does not
exist (`invalid_project`, `invalid_spec`, `invalid_engineer`), for an id no column can hold as
well, instead of a database error. What names something is accepted as before."""

from __future__ import annotations

from typing import Any

import pytest
from sqlmodel import col, select

from app.core.security import hash_password
from app.models.base import UserRole
from app.models.project import Project, Task
from app.models.spec import Spec
from app.models.team import Engineer
from app.models.user import User
from tests.test_task_parent import TOO_BIG, _admin, _projects, _task

API = "/api/v1"
NOTHING = (999999, 0, -1, *TOO_BIG)
NAMED = (("spec_id", "invalid_spec"), ("assignee_engineer_id", "invalid_engineer"))


async def _named(session: Any, project: int) -> dict[str, int]:
    """A spec of `project` and an engineer."""
    spec = Spec(project_id=project, title="Returns", problem="Buyers cannot return")
    engineer = Engineer(name="Ada")
    session.add_all([spec, engineer])
    await session.commit()
    assert spec.id and engineer.id
    return {"spec_id": spec.id, "assignee_engineer_id": engineer.id}


async def _stored(session: Any) -> list[tuple[str, int | None, int | None]]:
    await session.commit()  # a fresh snapshot: MySQL and MariaDB keep the first read's
    session.expire_all()
    rows = (await session.execute(select(Task).order_by(col(Task.id)))).scalars().all()
    return [(t.name, t.spec_id, t.assignee_engineer_id) for t in rows]


def _refused(resp: Any, code: str, field: str) -> None:
    assert resp.status_code == 422, resp.text
    detail = resp.json()["detail"]
    assert (detail["code"], detail["field"]) == (code, field), resp.text
    assert "does not exist" in detail["message"], resp.text


@pytest.mark.asyncio
@pytest.mark.parametrize("field,code", NAMED)
async def test_a_task_is_not_made_with_an_id_that_names_nothing(
    client: Any, db_session: Any, field: str, code: str
) -> None:
    headers = await _admin(client, db_session)
    _, one, _ = await _projects(db_session)

    for value in NOTHING:
        resp = await client.post(f"{API}/tasks", headers=headers,
                                 json={"project_id": one, "name": "T", field: value})
        _refused(resp, code, field)

    assert await _stored(db_session) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("field,code", NAMED)
async def test_a_task_is_not_edited_to_name_nothing(
    client: Any, db_session: Any, field: str, code: str
) -> None:
    headers = await _admin(client, db_session)
    _, one, _ = await _projects(db_session)
    task = await _task(client, headers, one, "T")

    for value in NOTHING:
        resp = await client.patch(f"{API}/tasks/{task}", headers=headers,
                                  json={"name": "Renamed", field: value})
        _refused(resp, code, field)

    assert await _stored(db_session) == [("T", None, None)]


@pytest.mark.asyncio
@pytest.mark.parametrize("who", [UserRole.admin, UserRole.architect])
async def test_a_task_is_not_made_in_a_project_that_does_not_exist(
    client: Any, db_session: Any, who: UserRole
) -> None:
    db_session.add(User(email="who@e.com", hashed_password=hash_password("secret123"), role=who))
    await db_session.commit()
    resp = await client.post(f"{API}/auth/login",
                             data={"username": "who@e.com", "password": "secret123"})
    headers = {"Authorization": f"Bearer {resp.json()['access_token']}"}

    for value in NOTHING:
        resp = await client.post(f"{API}/tasks", headers=headers,
                                 json={"project_id": value, "name": "T"})
        _refused(resp, "invalid_project", "project_id")

    assert await _stored(db_session) == []


@pytest.mark.asyncio
async def test_an_edit_takes_no_decision_id_no_column_can_hold(
    client: Any, db_session: Any
) -> None:
    headers = await _admin(client, db_session)
    _, one, _ = await _projects(db_session)
    task = await _task(client, headers, one, "T")

    for value in NOTHING:
        resp = await client.patch(f"{API}/tasks/{task}", headers=headers,
                                  json={"implements_adr_id": value})
        assert resp.status_code == 422, resp.text
        assert resp.json()["detail"]["code"] == "adr_not_in_project", resp.text


@pytest.mark.asyncio
async def test_ids_that_name_something_are_taken_as_before(client: Any, db_session: Any) -> None:
    headers = await _admin(client, db_session)
    _, one, two = await _projects(db_session)
    other = await _named(db_session, two)  # a spec of another project is accepted

    made = await _task(client, headers, one, "T", **other)
    resp = await client.patch(f"{API}/tasks/{made}", headers=headers,
                              json={"name": "Renamed", **other})
    assert resp.status_code == 200, resp.text
    resp = await client.patch(f"{API}/tasks/{made}", headers=headers,
                              json={"spec_id": None, "assignee_engineer_id": None})
    assert resp.status_code == 200, resp.text
    resp = await client.patch(f"{API}/tasks/{made}", headers=headers, json=other)
    assert resp.status_code == 200, resp.text

    assert await _stored(db_session) == [
        ("Renamed", other["spec_id"], other["assignee_engineer_id"])]
    assert (await db_session.get(Project, one)) is not None
