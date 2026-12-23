"""Revision a7c31e9b4d20 adds `stagepolicy.claimants` (who may claim a column's work beyond the
assignee and the planners): nullable with no server default, so every stored policy keeps its
row and reads the default; the downgrade drops the column and an upgrade adds it again.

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
from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from sqlmodel import SQLModel

from tests.conftest import IS_SQLITE, TEST_DATABASE_URL, test_engine

BACKEND = Path(__file__).resolve().parents[1]
BEFORE = "df6176ba5f82"  # suitelink kits_seen, the revision before
CLAIMANTS = "a7c31e9b4d20"
RECORDED = datetime(2026, 12, 22, 9, 0, 0)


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


async def _columns(engine: Any) -> dict[str, dict[str, Any]]:
    async with engine.connect() as conn:
        return await conn.run_sync(
            lambda sync: {c["name"]: dict(c) for c in inspect(sync).get_columns("stagepolicy")})


def test_ci_runs_this_migration_on_each_server() -> None:
    """CI's dialect steps name their test files one by one: a file left out runs on SQLite
    alone, and no server ever runs the downgrade."""
    workflow = (BACKEND.parent / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    dialect_runs = [line for line in workflow.splitlines()
                    if "run: pytest" in line and "tests/test_claim_race.py" in line]
    assert len(dialect_runs) == 4  # PostgreSQL, MySQL, MariaDB 11.4 and 11.8
    assert all(f"tests/{Path(__file__).name}" in line.split() for line in dialect_runs)


@pytest.mark.asyncio
async def test_claimants_column_is_added_and_dropped(tmp_path: Path) -> None:
    url = f"sqlite+aiosqlite:///{tmp_path / 'm.db'}" if IS_SQLITE else TEST_DATABASE_URL
    if not IS_SQLITE:
        await _empty_server()
    _alembic(url, "upgrade", BEFORE)
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        assert "claimants" not in await _columns(engine)
        async with engine.begin() as conn:
            await conn.execute(text(
                "INSERT INTO stagepolicy (created_at, updated_at, owner_type, owner_id, "
                "status_name, worked_by, artifact, instructions, enter, checkpoints) VALUES "
                "(:at, :at, 'workflow', 1, 'In Review', 'reviewer', 'review', '', '{}', '{}')"),
                {"at": RECORDED})

        _alembic(url, "upgrade", "head")
        added = (await _columns(engine))["claimants"]
        assert added["nullable"] is True
        assert added["default"] is None
        async with engine.connect() as conn:
            [row] = (await conn.execute(text(
                "SELECT status_name, claimants FROM stagepolicy"))).all()
            assert (row[0], row[1]) == ("In Review", None)

        _alembic(url, "downgrade", BEFORE)
        assert "claimants" not in await _columns(engine)
        async with engine.connect() as conn:
            count = (await conn.execute(text("SELECT COUNT(*) FROM stagepolicy"))).scalar_one()
            assert count == 1  # the column goes, the rows stay
        _alembic(url, "upgrade", CLAIMANTS)
        assert "claimants" in await _columns(engine)
    finally:
        await engine.dispose()
        if not IS_SQLITE:
            # Back to what the suite's fixture made and will drop: the models' schema.
            await _empty_server()
            async with test_engine.begin() as conn:
                await conn.run_sync(SQLModel.metadata.create_all)
