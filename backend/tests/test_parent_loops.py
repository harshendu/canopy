"""A tracker's parents may loop: the sync never fails for it and stores no loop. A loop a
database already holds hangs or crashes nothing that walks parent chains (USER_FLOWS §J0,
§C)."""

from __future__ import annotations

import logging
from typing import Any

import pytest
from sqlmodel import col, select, update

from app.core.crypto import encrypt_token
from app.models.base import Provider, TaskType
from app.models.integration import Connection
from app.models.project import Project, Task
from app.schemas.entities import IngestIssue
from app.services import ingest, wbs
from tests.helpers import bind_project
from tests.test_task_parent import _admin, _parents, _projects, _task

API = "/api/v1"


def test_without_loops_cuts_each_loop_once() -> None:
    parents: dict[int, int | None] = {1: 2, 2: 3, 3: 1, 4: 1, 5: 5, 6: 99, 7: None}
    assert wbs.without_loops(parents) == {
        1: None, 2: 3, 3: 1, 4: 1, 5: None, 6: None, 7: None}
    # The link a sync was told is kept, the stored one is cut.
    assert wbs.without_loops({1: 2, 2: 1}, asserted={1}) == {1: 2, 2: None}
    assert wbs.without_loops({1: 2, 2: 1}, asserted={1, 2}) == {1: None, 2: 1}


async def _bound(session: Any) -> Connection:
    project = Project(key="PLAT", name="Platform")
    session.add(project)
    await session.flush()
    conn = Connection(provider=Provider.jira, name="jira", config={},
                      encrypted_token=encrypt_token("t"))
    session.add(conn)
    await session.flush()
    assert project.id is not None
    await bind_project(session, conn, project.id, {"project_key": "PLAT"})
    await session.commit()
    return conn


def _issue(n: int, parent: int | None = None, hour: int = 1,
           issue_type: str = "Story") -> IngestIssue:
    return IngestIssue(
        external_id=str(n), external_key=f"PLAT-{n}", summary=f"T{n}", status="To Do",
        issue_type=issue_type, updated=f"2026-05-01T{hour:02d}:00:00.000+0000",
        parent_external_id=str(parent) if parent is not None else None,
    )


async def _chain_ends(session: Any) -> dict[str, str | None]:
    """Each synced task's parent by name, after checking that no chain loops."""
    await session.commit()
    session.expire_all()
    rows = (await session.execute(select(Task))).scalars().all()
    by_id = {t.id: t for t in rows}
    for task in rows:
        seen: set[int] = set()
        current = task.parent_id
        while current is not None:
            assert current != task.id and current not in seen, f"{task.name} loops"
            seen.add(current)
            current = by_id[current].parent_id
    return {t.name: by_id[t.parent_id].name if t.parent_id else None for t in rows}


@pytest.mark.asyncio
async def test_a_tracker_whose_parents_loop_syncs_without_storing_the_loop(
    db_session: Any, caplog: pytest.LogCaptureFixture
) -> None:
    conn = await _bound(db_session)
    conn_id = conn.id
    issues = [_issue(1, parent=2), _issue(2, parent=3), _issue(3, parent=1),
              _issue(4, parent=4), _issue(5, parent=1)]

    logger = logging.getLogger("app.services.ingest")
    logger.addHandler(caplog.handler)  # the app's loggers do not reach the root one
    try:
        first = await ingest.ingest_issues(db_session, conn, issues)
    finally:
        logger.removeHandler(caplog.handler)

    assert first.created == 5
    parents = await _chain_ends(db_session)
    # One link of the three is left out; the self-parent is dropped; the rest stand.
    assert parents == {"T1": None, "T2": "T3", "T3": "T1", "T4": None, "T5": "T1"}
    assert "loop" in caplog.text
    # The same sync again changes nothing and still succeeds.
    conn = await db_session.get(Connection, conn_id)
    await ingest.ingest_issues(db_session, conn, issues)
    assert await _chain_ends(db_session) == parents


@pytest.mark.asyncio
async def test_a_branch_the_tracker_turned_upside_down_follows_the_tracker(
    db_session: Any
) -> None:
    """T2 was under T1; the tracker now has T1 under T2 and T2 on its own. The stored link
    T2 → T1, which the tracker no longer says, is the one that goes."""
    conn = await _bound(db_session)
    conn_id = conn.id
    await ingest.ingest_issues(db_session, conn, [_issue(1), _issue(2, parent=1)])
    assert (await _chain_ends(db_session))["T2"] == "T1"

    conn = await db_session.get(Connection, conn_id)
    await ingest.ingest_issues(db_session, conn, [_issue(1, parent=2, hour=2),
                                                  _issue(2, hour=2)])

    assert await _chain_ends(db_session) == {"T1": "T2", "T2": None}


@pytest.mark.asyncio
@pytest.mark.parametrize("new_parent", [None, 99])  # nothing, or an item canopy never saw
async def test_a_sync_of_the_changed_items_keeps_the_link_it_did_not_carry(
    db_session: Any, new_parent: int | None
) -> None:
    """T1 under T2 under T3. The tracker now has T3 under T1 and T2 elsewhere, so it sends
    those two: T1 → T2, which still holds, stays, and T2's old link goes."""
    conn = await _bound(db_session)
    conn_id = conn.id
    await ingest.ingest_issues(db_session, conn,
                               [_issue(1, parent=2), _issue(2, parent=3), _issue(3)])

    conn = await db_session.get(Connection, conn_id)
    await ingest.ingest_issues(db_session, conn, [
        _issue(3, parent=1, hour=2), _issue(2, parent=new_parent, hour=2)])

    assert await _chain_ends(db_session) == {"T1": "T2", "T2": None, "T3": "T1"}


@pytest.mark.asyncio
async def test_one_item_at_a_time_never_builds_a_loop(db_session: Any) -> None:
    """A webhook carries one item: each link is checked against what is stored."""
    conn = await _bound(db_session)
    conn_id = conn.id
    await ingest.ingest_issues(db_session, conn, [_issue(1), _issue(2), _issue(3)])
    for n, (child, parent) in enumerate(((1, 2), (2, 3), (3, 1), (1, 3)), start=2):
        conn = await db_session.get(Connection, conn_id)
        result = await ingest.ingest_issues(db_session, conn,
                                            [_issue(child, parent=parent, hour=n)])
        assert result.updated == 1
        await _chain_ends(db_session)
    assert (await _chain_ends(db_session))["T1"] == "T3"


# --- A loop a database already holds -----------------------------------------------------------


async def _looped(client: Any, session: Any) -> tuple[dict[str, str], int, int, list[int]]:
    """An initiative project with a phase (A) and a sub-phase (B) nested in each other, work
    under B (C), and a task that is its own parent (D)."""
    headers = await _admin(client, session)
    initiative, one, _two = await _projects(session)
    a = await _task(client, headers, one, "A", type=TaskType.summary.value)
    b = await _task(client, headers, one, "B", type=TaskType.summary.value, parent_id=a)
    c = await _task(client, headers, one, "C", parent_id=b, duration=3)
    d = await _task(client, headers, one, "D", type=TaskType.summary.value)
    for task_id, parent in ((a, b), (d, d)):
        await session.execute(update(Task).where(col(Task.id) == task_id)
                              .values(parent_id=parent))
    await session.commit()
    return headers, initiative, one, [a, b, c, d]


@pytest.mark.asyncio
async def test_every_view_of_a_stored_loop_answers(client: Any, db_session: Any) -> None:
    headers, initiative, project, (a, _b, c, _d) = await _looped(client, db_session)
    feature = await client.post(f"{API}/projects/{project}/features", headers=headers,
                                json={"title": "Looped epic", "epic_task_id": a})
    assert feature.status_code == 201, feature.text
    key = feature.json()["key"]

    for method, path, body in (
        ("post", f"/projects/{project}/replan", None),
        ("post", f"/projects/{project}/whatif", {"overrides": []}),
        ("post", f"/projects/{project}/baseline", {"reason": "as it is"}),
        ("get", f"/projects/{project}/gantt", None),
        ("get", f"/projects/{project}/board", None),
        ("get", f"/projects/{project}/alerts", None),
        ("get", f"/projects/{project}/burndown", None),
        ("get", f"/projects/{project}/export?fmt=csv", None),
        ("get", f"/projects/{project}/export?fmt=pdf", None),
        ("get", f"/initiatives/{initiative}/export?fmt=pdf", None),
        ("get", "/portfolio/export?fmt=pdf", None),
        ("get", f"/initiatives/{initiative}/critical-path", None),
        ("get", f"/initiatives/{initiative}/rollup", None),
        ("get", f"/tasks/{c}/brief", None),
        ("get", f"/tasks/{a}/links", None),
        ("get", f"/projects/{project}/features", None),
        ("get", f"/lifecycle/features/{key}", None),
        ("get", f"/lifecycle/features/{key}/traceability", None),
        ("get", f"/projects/{project}/lifecycle/metrics", None),
    ):
        kwargs: dict[str, Any] = {"headers": headers}
        if body is not None:
            kwargs["json"] = body
        resp = await getattr(client, method)(f"{API}{path}", **kwargs)
        assert resp.status_code in (200, 201), f"{path}: {resp.status_code} {resp.text[:300]}"


@pytest.mark.asyncio
async def test_a_proposal_over_a_stored_loop_previews_and_applies(
    client: Any, db_session: Any
) -> None:
    headers, _initiative, project, (a, b, c, d) = await _looped(client, db_session)
    staged = await client.post(f"{API}/proposals", headers=headers, json={
        "scope_level": "project", "scope_id": project, "title": "Longer",
        "items": [{"entity_type": "task", "action": "update", "entity_id": c,
                   "payload": {"duration": 8}}]})
    assert staged.status_code == 201, staged.text
    pid = staged.json()["id"]

    preview = await client.get(f"{API}/proposals/{pid}/preview", headers=headers)
    assert preview.status_code == 200, preview.text
    shown = preview.json()["projects"][0]["proposed"]["tasks"]
    assert {t["id"] for t in shown} == {a, b, c, d}
    applied = await client.post(f"{API}/proposals/{pid}/apply", headers=headers)

    assert applied.status_code == 200, applied.text
    assert await _parents(db_session) == {"A": b, "B": a, "C": b, "D": d}
