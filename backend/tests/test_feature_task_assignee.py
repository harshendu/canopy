"""A feature's tasks carry their assignee's name: what a session says when it cannot take a
story over ("assigned to <name>"). Named as the queue names an engineer, never by an email."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from itertools import count
from typing import Any

import pytest
from sqlalchemy import event

from app.core.security import hash_password
from app.models.base import UserRole
from app.models.project import Task
from app.models.spec import Spec, SpecStory
from app.models.team import Engineer
from app.models.user import User
from tests.conftest import test_engine
from tests.test_lifecycle_api import API, _idea, _setup

pytestmark = pytest.mark.asyncio

_logins = count(1)


@contextmanager
def _statements() -> Iterator[list[str]]:
    seen: list[str] = []

    def record(*args: Any) -> None:
        seen.append(args[2])

    event.listen(test_engine.sync_engine, "before_cursor_execute", record)
    try:
        yield seen
    finally:
        event.remove(test_engine.sync_engine, "before_cursor_execute", record)


async def _engineer(session: Any, name: str, full_name: str | None = None) -> int:
    """An engineer, with a login named `full_name` when one is given."""
    user_id = None
    if full_name is not None:
        user = User(email=f"login{next(_logins)}@e.com",
                    hashed_password=hash_password("secret123"), role=UserRole.engineer,
                    full_name=full_name)
        session.add(user)
        await session.flush()
        user_id = user.id
    engineer = Engineer(name=name, user_id=user_id)
    session.add(engineer)
    await session.flush()
    return int(engineer.id or 0)


async def _feature_with_stories(
    client: Any, session: Any, assignees: dict[str, int | None]
) -> tuple[dict[str, Any], str]:
    """A feature whose spec has one story per entry, its task assigned to that engineer."""
    s = await _setup(client, session)
    feature = await _idea(client, s)
    spec = Spec(project_id=s["pay"], feature_id=feature["id"], title="Refunds",
                problem="Refunds are slow.")
    session.add(spec)
    await session.flush()
    for index, (title, engineer_id) in enumerate(assignees.items(), start=1):
        task = Task(project_id=s["pay"], name=title, assignee_engineer_id=engineer_id)
        session.add(task)
        await session.flush()
        session.add(SpecStory(spec_id=spec.id, ref=f"S-{index}", title=title, task_id=task.id))
    await session.commit()
    return s, feature["key"]


async def _names(client: Any, headers: dict[str, str], key: str) -> dict[str, str | None]:
    resp = await client.get(f"{API}/lifecycle/features/{key}", headers=headers)
    assert resp.status_code == 200, resp.text
    return {t["name"]: t["assignee_name"] for t in resp.json()["tasks"]}


async def test_a_task_carries_its_assignees_name_never_an_email(
    client: Any, db_session: Any
) -> None:
    assignees = {
        "assigned": await _engineer(db_session, "Priya Patel"),
        "unassigned": None,
        "tracker record": await _engineer(db_session, "sam@vendor.example"),
        "blank": await _engineer(db_session, "  "),
        "login names them": await _engineer(db_session, "kim@vendor.example", "Kim Lee"),
        "login is an address too": await _engineer(
            db_session, "lou@vendor.example", "Lou <lou@vendor.example>"),
        "untidy": await _engineer(db_session, "Ana\n  Silva"),
    }
    s, key = await _feature_with_stories(client, db_session, assignees)
    expected = {
        "assigned": "Priya Patel",
        "unassigned": None,
        "tracker record": None,
        "blank": None,
        "login names them": "Kim Lee",
        "login is an address too": None,
        "untidy": "Ana Silva",
    }
    for who in ("admin", "arch", "arch_agent", "dev", "viewer"):
        assert await _names(client, s[who], key) == expected, who


async def test_the_names_are_read_in_a_fixed_number_of_queries(
    client: Any, db_session: Any
) -> None:
    first = await _engineer(db_session, "Priya Patel")
    s, key = await _feature_with_stories(client, db_session, {"one": first})
    with _statements() as one:
        await _names(client, s["arch"], key)
    spec_id = (await client.get(f"{API}/lifecycle/features/{key}",
                                headers=s["arch"])).json()["specs"][0]["id"]
    for index in range(2, 7):
        engineer_id = await _engineer(db_session, f"Engineer {index}", f"Person {index}")
        task = Task(project_id=s["pay"], name=f"t{index}", assignee_engineer_id=engineer_id)
        db_session.add(task)
        await db_session.flush()
        db_session.add(SpecStory(spec_id=spec_id, ref=f"S-{index}", title=f"t{index}",
                                 task_id=task.id))
    await db_session.commit()
    with _statements() as six:
        names = await _names(client, s["arch"], key)
    assert len(names) == 6 and None not in names.values()
    for table in ("FROM engineer", "FROM app_user"):
        reads = [q for q in six if table in q]
        assert len(reads) == len([q for q in one if table in q]), reads
