"""Revision 50280755d5cd marks removed the scenario copies of rows deleted before deletes did so
(USER_FLOWS §T2), so no apply creates those rows again. Such a copy has no live id and is older
than a copy of its scenario that still has one; a row added in the scenario is newer than every
copy, and a scenario ever applied is left alone. A task's subtasks move up past it.

Runs the real migrations on a temp SQLite file, and — in CI's dialect runs, with
`CANOPY_TEST_DATABASE_URL` set — on that PostgreSQL, MySQL or MariaDB database, whose schema it
rebuilds from the migrations and leaves as the suite's fixture expects.
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from sqlmodel import SQLModel

from tests.conftest import IS_SQLITE, TEST_DATABASE_URL, test_engine

BACKEND = Path(__file__).resolve().parents[1]
BEFORE = "c9e53fbd6f42"  # knowledge index shares, the revision before
ORPHANS = "50280755d5cd"
CAPTURED = datetime(2026, 12, 1, 9, 0, 0)


def _alembic(url: str, *args: str) -> None:
    env = {**os.environ, "DATABASE_URL": url}
    done = subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND, env=env,
                          capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr[-3000:]


async def _empty_server() -> None:
    """The server's schema emptied, migration-made types included, so the migrations start
    from nothing (the suite's fixture made it from the models)."""
    async with test_engine.begin() as conn:
        if TEST_DATABASE_URL.startswith("postgresql"):
            await conn.execute(text("DROP SCHEMA public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))
        else:
            await conn.run_sync(SQLModel.metadata.drop_all)
            await conn.execute(text("DROP TABLE IF EXISTS alembic_version"))


async def _insert(conn: Any, table: str, row_id: int, after: float = 0, **values: Any) -> None:
    """A row made `after` seconds after the scenarios were captured."""
    at = CAPTURED + timedelta(seconds=after)
    row = {"id": row_id, "created_at": at, "updated_at": at, **values}
    # Through SQLAlchemy, which quotes `key` and `type` as each server needs.
    target = sa.table(table, *(sa.column(name) for name in row))
    await conn.execute(sa.insert(target).values(row))


async def _task(conn: Any, row_id: int, scenario_id: int, after: float, *,
                live: int | None = None, parent: int | None = None,
                removed: bool = False) -> None:
    await _insert(conn, "scenariotask", row_id, after, scenario_id=scenario_id, project_id=1,
                  live_task_id=live, parent_id=parent, name=f"t{row_id}", type="task",
                  duration=1, percent_complete=0, removed=removed)


async def _plan(conn: Any) -> None:
    await _insert(conn, "initiative", 1, key="I", name="I", archived=False)
    await _insert(conn, "project", 1, key="P", name="P", archived=False, skip_weekends=False,
                  initiative_id=1)
    await _insert(conn, "engineer", 1, name="Ada", active=True)
    for task_id in (1, 2):
        await _insert(conn, "task", task_id, project_id=1, name=f"live{task_id}", type="task",
                      duration=1, percent_complete=0, is_critical=False, total_float=0)
    await _insert(conn, "engineeravailability", 1, engineer_id=1, start_date=CAPTURED.date(),
                  end_date=CAPTURED.date(), capacity_factor=0)
    for scenario_id, status, applied in (
        (1, "draft", None), (2, "draft", CAPTURED), (3, "ready", None), (4, "archived", None),
    ):
        await _insert(conn, "scenario", scenario_id, initiative_id=1, title="S", status=status,
                      base_captured_at=CAPTURED, applied_at=applied)

    # Scenario 1: a phase under a live task, whose own live row is gone, with a live subtask
    # and a subtask that is gone too, itself over a live one.
    await _task(conn, 1, 1, 0.000001, live=1)
    await _task(conn, 2, 1, 0.000002, parent=1)
    await _task(conn, 3, 1, 0.000003, parent=2)
    await _task(conn, 4, 1, 0.000004, live=2, parent=3)
    await _insert(conn, "scenariodependency", 1, 0.000005, scenario_id=1, predecessor_id=1,
                  successor_id=2, type="FS", lag=0, removed=False)
    await _insert(conn, "scenariomilestone", 1, 0.000006, scenario_id=1, project_id=1,
                  name="M", status="planned", removed=False)
    await _insert(conn, "scenarioallocation", 1, 0.000007, scenario_id=1, engineer_id=1,
                  percent_allocation=50, capacity_hours_per_week=40, removed=False)
    for row_id, live, after in ((1, None, 0.000008), (2, 1, 0.000009)):
        await _insert(conn, "scenarioavailability", row_id, after, scenario_id=1,
                      live_availability_id=live, engineer_id=1, start_date=CAPTURED.date(),
                      end_date=CAPTURED.date(), capacity_factor=0, removed=False)
    # Added in scenario 1 a minute later.
    await _task(conn, 5, 1, 60, parent=1)
    await _insert(conn, "scenariomilestone", 2, 60, scenario_id=1, project_id=1, name="New",
                  status="planned", removed=False)
    # Scenario 2 was applied once; scenario 3 has no copy left to judge by; 4 is archived.
    await _task(conn, 6, 2, 0.000001)
    await _task(conn, 7, 2, 0.000002, live=1)
    await _task(conn, 8, 3, 0.000001)
    await _task(conn, 9, 4, 0.000001)
    await _task(conn, 10, 4, 0.000002, live=1)


async def _rows(engine: Any, sql: str) -> list[tuple[Any, ...]]:
    async with engine.connect() as conn:
        return [tuple(row) for row in (await conn.execute(text(sql))).all()]


def test_ci_runs_this_migration_on_each_server() -> None:
    workflow = (BACKEND.parent / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    dialect_runs = [line for line in workflow.splitlines()
                    if "run: pytest" in line and "tests/test_claim_race.py" in line]
    assert len(dialect_runs) == 4  # PostgreSQL, MySQL, MariaDB 11.4 and 11.8
    assert all(f"tests/{Path(__file__).name}" in line.split() for line in dialect_runs)


@pytest.mark.asyncio
async def test_old_copies_of_deleted_rows_are_marked_removed(tmp_path: Path) -> None:
    url = f"sqlite+aiosqlite:///{tmp_path / 'm.db'}" if IS_SQLITE else TEST_DATABASE_URL
    if not IS_SQLITE:
        await _empty_server()
    _alembic(url, "upgrade", BEFORE)
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            await _plan(conn)

        _alembic(url, "upgrade", "head")

        tasks = {row[0]: (bool(row[1]), row[2]) for row in await _rows(
            engine, "SELECT id, removed, parent_id FROM scenariotask ORDER BY id")}
        assert tasks == {
            1: (False, None), 2: (True, 1), 3: (True, 2),
            4: (False, 1),  # past both gone phases
            5: (False, 1),  # added later
            6: (False, None), 7: (False, None),  # applied once: left alone
            8: (False, None),  # nothing to judge by
            9: (True, None), 10: (False, None),
        }
        for table, expected in (
            ("scenariodependency", [True]),
            ("scenariomilestone", [True, False]),
            ("scenarioallocation", [True]),
            ("scenarioavailability", [True, False]),
        ):
            marked = [bool(row[0]) for row in await _rows(
                engine, f"SELECT removed FROM {table} ORDER BY id")]
            assert marked == expected, table

        _alembic(url, "downgrade", BEFORE)  # data only: the marks stay
        assert len(await _rows(engine, "SELECT id FROM scenariotask WHERE removed")) == 3
        _alembic(url, "upgrade", ORPHANS)
    finally:
        await engine.dispose()
        if not IS_SQLITE:
            # Back to what the suite's fixture made and will drop: the models' schema.
            await _empty_server()
            async with test_engine.begin() as conn:
                await conn.run_sync(SQLModel.metadata.create_all)
