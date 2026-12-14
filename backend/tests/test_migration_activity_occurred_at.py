"""Revision cdf74999618e adds `activityevent.occurred_at` (the M4 trials' finding 4,
docs/LEARNING_SUITE.md §16.17): nullable, so every event recorded before it keeps its row and
reads its `created_at`; the downgrade drops the column and an upgrade adds it again.

Runs the real migrations on a temp SQLite file, and — in CI's dialect runs, with
`CANOPY_TEST_DATABASE_URL` set — on that PostgreSQL, MySQL or MariaDB database, whose schema it
rebuilds from the migrations and leaves as the suite's fixture expects.
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import insert, inspect, text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from sqlmodel import SQLModel

from app.models.project import Project
from tests.conftest import IS_SQLITE, TEST_DATABASE_URL, test_engine

BACKEND = Path(__file__).resolve().parents[1]
BEFORE = "be7256021832"  # docreference answered_request_at, the revision before
OCCURRED_AT = "cdf74999618e"
RECORDED = datetime(2026, 12, 14, 10, 12, 48)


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


def _dt(value: Any) -> datetime:
    """A datetime as the driver reads it from raw SQL (SQLite's is text)."""
    return datetime.fromisoformat(value) if isinstance(value, str) else value


async def _columns(engine: Any) -> set[str]:
    async with engine.connect() as conn:
        return await conn.run_sync(
            lambda sync: {c["name"] for c in inspect(sync).get_columns("activityevent")})


@pytest.mark.asyncio
async def test_occurred_at_is_added_nullable_and_every_row_kept(tmp_path: Path) -> None:
    url = f"sqlite+aiosqlite:///{tmp_path / 'm.db'}" if IS_SQLITE else TEST_DATABASE_URL
    if not IS_SQLITE:
        await _empty_server()
    _alembic(url, "upgrade", BEFORE)
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        assert "occurred_at" not in await _columns(engine)
        async with engine.begin() as conn:
            # The project table is the same on both sides of the revision.
            made = await conn.execute(insert(Project.__table__).values(
                key="PAY", name="Payments", created_at=RECORDED, updated_at=RECORDED))
            pid = int(made.inserted_primary_key[0])
            await conn.execute(text(
                "INSERT INTO activityevent (created_at, updated_at, project_id, kind, summary, "
                "source) VALUES (:at, :at, :pid, 'deploy', 'v1 to production', 'ci')"),
                {"at": RECORDED, "pid": pid})

        _alembic(url, "upgrade", OCCURRED_AT)
        assert "occurred_at" in await _columns(engine)
        async with engine.begin() as conn:
            [row] = (await conn.execute(text(
                "SELECT created_at, occurred_at FROM activityevent"))).all()
            # Recorded before the column: no stated time, so `created_at` stands.
            assert row[1] is None
            assert _dt(row[0]).replace(microsecond=0) == RECORDED
            await conn.execute(text(
                "INSERT INTO activityevent (created_at, updated_at, project_id, kind, summary, "
                "source, occurred_at) VALUES (:at, :at, :pid, 'deploy', 'v2', 'agent', :when)"),
                {"at": RECORDED, "pid": pid, "when": datetime(2026, 12, 14, 10, 8)})
            stated = (await conn.execute(text(
                "SELECT occurred_at FROM activityevent WHERE summary = 'v2'"))).scalar_one()
            assert _dt(stated) == datetime(2026, 12, 14, 10, 8)

        _alembic(url, "downgrade", BEFORE)
        assert "occurred_at" not in await _columns(engine)
        async with engine.connect() as conn:
            count = (await conn.execute(text("SELECT COUNT(*) FROM activityevent"))).scalar_one()
            assert count == 2  # the column goes, the rows stay
        _alembic(url, "upgrade", "head")
        assert "occurred_at" in await _columns(engine)
    finally:
        await engine.dispose()
        if not IS_SQLITE:
            # Back to what the suite's fixture made and will drop: the models' schema.
            await _empty_server()
            async with test_engine.begin() as conn:
                await conn.run_sync(SQLModel.metadata.create_all)
