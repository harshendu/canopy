"""The reviews and checks a person can take (`GET /work/available`, USER_FLOWS §AE3): only what a
column's "Who may claim" admits them to, only what a claim would get, and never one query per
task."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import event
from sqlmodel import col, select

from app.models.base import DependencyType
from app.models.project import Dependency, Project, Task, TaskStatusHistory
from app.models.spec import Spec
from app.services import policy_service
from tests.conftest import test_engine
from tests.test_work_claimants import (
    API,
    PASS,
    POLICIES,
    REVIEW,
    World,
    _built,
    _claim,
    _mint,
    _policies,
    _submit,
    _widen,
    _world,
)

ANYONE = {"also": "contributors"}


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


async def _available(client: Any, headers: dict[str, str], **params: Any) -> dict[str, Any]:
    resp = await client.get(f"{API}/work/available", headers=headers, params=params)
    assert resp.status_code == 200, resp.text
    return dict(resp.json())


async def _ids(client: Any, headers: dict[str, str]) -> list[int]:
    return [i["task_id"] for i in (await _available(client, headers))["items"]]


@pytest.mark.asyncio
async def test_only_whom_the_column_admits_sees_a_review(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    tid = await _built(client, w)
    for who in w.hdr:  # nobody widened it: a planner may claim it, and is not offered it here
        assert (await _available(client, w.hdr[who])) == {
            "total": 0, "items": [], "at_claim_limit": False}

    await _widen(client, w, ANYONE)
    found = await _available(client, w.hdr["rae"])
    assert found["total"] == 1
    row = found["items"][0]
    assert row.pop("waiting_since")
    assert row == {
        "task_id": tid, "key": "PAY-1", "name": "Refunds", "project_id": w.project_id,
        "project_key": "PAY", "project_name": "Payments", "status": "In Review",
        "stage": "In Review", "role": "reviewer", "hands_off": "review",
        "built_by": "Eli Eng", "named": False,
    }
    # The assignee has it under their own tasks; a viewer and someone with no engineer record
    # could not claim it.
    for who in ("eli", "vee", "nel"):
        assert await _ids(client, w.hdr[who]) == []
    # An architect with an engineer record is a contributor too.
    assert await _ids(client, w.hdr["arch"]) == [tid]

    await _widen(client, w, {"also": "engineers", "engineer_ids": [w.engineer["arch"]]})
    assert await _ids(client, w.hdr["rae"]) == []
    named = (await _available(client, w.hdr["arch"]))["items"]
    assert [(r["task_id"], r["named"]) for r in named] == [(tid, True)]


@pytest.mark.asyncio
async def test_whoever_handed_it_off_is_not_offered_it(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    await _widen(client, w, ANYONE)
    tid = await _built(client, w)
    moved = await client.patch(f"{API}/tasks/{tid}", headers=w.hdr["arch"],
                               json={"assignee_engineer_id": w.engineer["rae"]})
    assert moved.status_code == 200, moved.text
    assert await _ids(client, w.hdr["eli"]) == []  # built it
    assert await _ids(client, w.hdr["rae"]) == []  # it is theirs now
    assert await _ids(client, w.hdr["arch"]) == [tid]


@pytest.mark.asyncio
async def test_what_is_listed_can_be_claimed_and_nothing_else_is(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    await _widen(client, w, ANYONE)
    ready, held, blocked = [await _built(client, w, n) for n in ("Ready", "Held", "Blocked")]
    assert (await _claim(client, w.agent["arch"], task_id=held)).status_code == 200
    raised = await client.post(f"{API}/tasks/{blocked}/blockers", headers=w.hdr["eli"],
                               json={"reason": "No access"})
    assert raised.status_code == 201, raised.text
    assert await _ids(client, w.hdr["rae"]) == [ready]

    # A token's own narrowing applies: no reviewer role, or another project.
    other = Project(key="INV", name="Inventory")
    db_session.add(other)
    await db_session.commit()
    for scope in ({"roles": ["qa"]}, {"project_ids": [other.id]}):
        token = await _mint(client, w.hdr["rae"], label="narrow", **scope)
        assert await _ids(client, token) == []
    assert await _ids(client, w.agent["rae"]) == [ready]

    # Paused intake offers nothing.
    url = f"{API}/projects/{w.project_id}/agent-intake"
    await client.post(url, headers=w.hdr["arch"], json={"state": "paused"})
    assert await _ids(client, w.hdr["rae"]) == []
    await client.post(url, headers=w.hdr["arch"], json={"state": "on"})

    claim = await _claim(client, w.agent["rae"], task_id=ready)
    assert claim.status_code == 200, claim.text
    assert await _ids(client, w.hdr["rae"]) == []
    done = await _submit(client, w.agent["rae"], claim.json()["claim"]["id"], **PASS)
    assert done.status_code == 200, done.text
    assert await _ids(client, w.hdr["rae"]) == []


@pytest.mark.asyncio
async def test_a_pull_is_offered_only_when_its_entry_checks_pass(
    client: Any, db_session: Any
) -> None:
    w = await _world(client, db_session)
    # Reviews are pulled from In Progress here, not handed on into In Review.
    pulls = {**REVIEW, "claimants": ANYONE, "pulls_from": ["In Progress"]}
    await _policies(client, w, {**POLICIES, "In Review": pulls})
    tid = await _built(client, w)
    back = await client.post(f"{API}/tasks/{tid}/move", headers=w.hdr["arch"],
                             json={"to_status": "In Progress"})
    assert back.status_code == 200, back.text
    assert await _ids(client, w.hdr["rae"]) == [tid]  # its hand-off is this round's
    pulls["enter"] = {"checks": [{"check": "verdict", "params": {"kind": "qa_report"},
                                  "enforcement": "block"}]}
    await _policies(client, w, {**POLICIES, "In Review": pulls})
    assert await _ids(client, w.hdr["rae"]) == []


@pytest.mark.asyncio
async def test_named_then_familiar_projects_then_the_oldest(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    await _widen(client, w, ANYONE)
    newer, older = await _built(client, w, "Newer"), await _built(client, w, "Older")
    assert await db_session.get(Task, older) is not None
    last = (await db_session.execute(
        select(TaskStatusHistory).where(TaskStatusHistory.task_id == older)
        .order_by(col(TaskStatusHistory.id)))).scalars().all()
    for row in last:
        row.changed_at -= timedelta(days=2)
    await db_session.commit()
    assert await _ids(client, w.hdr["rae"]) == [older, newer]

    # A second project, where the column names Rae.
    other = Project(key="INV", name="Inventory")
    db_session.add(other)
    await db_session.commit()
    second = World()
    second.hdr, second.agent, second.engineer = w.hdr, w.agent, w.engineer
    assert other.id is not None
    second.project_id = other.id
    columns = (await client.get(f"{API}/projects/{w.project_id}/workflow",
                                headers=w.hdr["arch"])).json()["columns"]
    saved = await client.put(f"{API}/projects/{other.id}/workflow", headers=w.hdr["arch"], json={
        "columns": [{"name": c["name"], "category": c["category"]} for c in columns]})
    assert saved.status_code == 200, saved.text
    await _widen(client, second, ANYONE)
    await client.post(f"{API}/projects/{other.id}/agent-intake", headers=w.hdr["arch"],
                      json={"state": "on"})
    there = await _built(client, second, "Holds")
    assert await _ids(client, w.hdr["rae"]) == [older, newer, there]
    # A project where they have a task of their own comes before the older rest.
    mine = await client.post(f"{API}/tasks", headers=w.hdr["arch"], json={
        "project_id": other.id, "name": "Rae's", "assignee_engineer_id": w.engineer["rae"]})
    assert mine.status_code == 201, mine.text
    assert await _ids(client, w.hdr["rae"]) == [there, older, newer]
    # And a column that names them comes before both.
    await _widen(client, w, {"also": "engineers", "engineer_ids": [w.engineer["rae"]]})
    assert await _ids(client, w.hdr["rae"]) == [older, newer, there]
    cut = await _available(client, w.hdr["rae"], limit=1)
    assert cut["total"] == 3 and [i["task_id"] for i in cut["items"]] == [older]


@pytest.mark.asyncio
async def test_the_queries_do_not_grow_with_the_tasks(client: Any, db_session: Any) -> None:
    w = await _world(client, db_session)
    await _widen(client, w, ANYONE)
    await _built(client, w, "One")
    with _statements() as one:
        assert len(await _ids(client, w.hdr["rae"])) == 1
    for n in range(5):
        await _built(client, w, f"More {n}")
    with _statements() as six:
        assert len(await _ids(client, w.hdr["rae"])) == 6
    assert len(six) == len(one)


@pytest.mark.asyncio
async def test_contexts_read_together_are_the_ones_read_apart(
    client: Any, db_session: Any
) -> None:
    """The list judges many tasks at once with what a claim reads for one."""
    from app.services import seed

    await seed.load_seed_data(db_session, set())
    checked = 0
    for project in (await db_session.execute(select(Project))).scalars().all():
        tasks = (await db_session.execute(
            select(Task).where(Task.project_id == project.id))).scalars().all()
        pipeline = await policy_service.resolve_pipeline(db_session, project)
        together = await policy_service.evaluation_contexts(
            db_session, tasks, pipeline, actor="agent")
        for task in tasks:
            assert together[task.id] == await policy_service.evaluation_context(
                db_session, task, pipeline, actor="agent"), task.key
            checked += 1
    assert checked > 50


@pytest.mark.asyncio
async def test_contexts_keep_each_tasks_own_facts(db_session: Any) -> None:
    project = Project(key="PAY", name="Payments")
    db_session.add(project)
    await db_session.flush()
    spec = Spec(project_id=project.id, title="Refunds", problem="Slow")
    db_session.add(spec)
    await db_session.flush()
    first, second, third = (Task(project_id=project.id, name=n, status="To Do")
                            for n in ("a", "b", "c"))
    second.spec_id = spec.id
    db_session.add_all([first, second, third])
    await db_session.flush()
    db_session.add(Dependency(predecessor_id=first.id, successor_id=second.id,
                              type=DependencyType.FS))
    await db_session.flush()
    pipeline = await policy_service.resolve_pipeline(db_session, project)
    found = await policy_service.evaluation_contexts(
        db_session, [first, second, third], pipeline, actor="agent")
    assert [found[t.id].dependencies_done for t in (first, second, third)] == [True, False, True]
    assert [found[t.id].spec_status for t in (first, second, third)] == [None, "draft", None]
    assert await policy_service.evaluation_contexts(db_session, [], pipeline, actor="agent") == {}


@pytest.mark.asyncio
async def test_at_the_claim_limit_nothing_is_listed_and_it_says_why(
    client: Any, db_session: Any
) -> None:
    """The claim's own count: this token's live claims, against what it allows."""
    w = await _world(client, db_session)
    await _widen(client, w, ANYONE)
    first, second = [await _built(client, w, name) for name in ("Refunds", "Receipts")]
    claimed = await _claim(client, w.agent["rae"], task_id=first)
    assert claimed.status_code == 200, claimed.text

    full = {"total": 0, "items": [], "at_claim_limit": True}
    assert await _available(client, w.agent["rae"]) == full
    refused = await _claim(client, w.agent["rae"], task_id=second)
    assert refused.json()["detail"]["code"] == "claim_limit"
    # Another token of theirs has its own count, and takes the second.
    two = await _mint(client, w.hdr["rae"], max_active_claims=2)
    assert await _ids(client, two) == [second]
    assert (await _claim(client, two, task_id=second)).status_code == 200
    # Holding one of two is not the limit; with nothing left to take there is nothing to say.
    assert await _available(client, two) == {
        "total": 0, "items": [], "at_claim_limit": False}
    assert (await _available(client, w.agent["rae"]))["at_claim_limit"] is False
