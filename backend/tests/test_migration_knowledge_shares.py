"""Revision c9e53fbd6f42 adds what sharing a person's own knowledge index needs (USER_FLOWS
§LS5b): `knowledgeentry.index_key`, one value for one pusher's index of one repository, backfilled
for the entries homed at a person (`user:<id>`) and left empty for those homed at a document; and
the `knowledgeshare` table. The downgrade drops both and an upgrade adds them again.

Runs the real migrations on a temp SQLite file, and — in CI's dialect runs, with
`CANOPY_TEST_DATABASE_URL` set — on that PostgreSQL, MySQL or MariaDB database, whose schema it
rebuilds from the migrations and leaves as the suite's fixture expects.
"""

from __future__ import annotations

import hashlib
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
BEFORE = "a7c31e9b4d20"  # stage policy claimants, the revision before
SHARES = "c9e53fbd6f42"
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


async def _schema(engine: Any) -> tuple[set[str], set[str], set[str]]:
    """The tables, the entry's columns and the entry's indexed columns."""
    def read(sync: Any) -> tuple[set[str], set[str], set[str]]:
        insp = inspect(sync)
        return (
            set(insp.get_table_names()),
            {c["name"] for c in insp.get_columns("knowledgeentry")},
            {col for index in insp.get_indexes("knowledgeentry") for col in index["column_names"]},
        )

    async with engine.connect() as conn:
        return await conn.run_sync(read)


def _index_key(source: str, scope_key: str, home_key: str) -> str:
    """Spec 6.2: sha256 of source, scope_key and home_key joined with the unit separator."""
    return hashlib.sha256("\x1f".join((source, scope_key, home_key)).encode("utf-8")).hexdigest()


async def _insert(conn: Any, ref: str, scope_level: str, scope_key: str, home_key: str) -> None:
    await conn.execute(text(
        "INSERT INTO knowledgeentry (created_at, updated_at, source, ref, kind, title, state, "
        "scope_level, scope_id, scope_key, home_key, entry_key, counts) VALUES (:at, :at, "
        "'learning-suite', :ref, 'house_rule', 'T', 'active', :level, :scope_id, :scope_key, "
        ":home_key, :entry_key, '{}')"),
        {"at": RECORDED, "ref": ref, "level": scope_level,
         "scope_id": None if scope_level == "workspace" else 1, "scope_key": scope_key,
         "home_key": home_key, "entry_key": hashlib.sha256(ref.encode()).hexdigest()})


def test_ci_runs_this_migration_on_each_server() -> None:
    """CI's dialect steps name their test files one by one: a file left out runs on SQLite
    alone, and no server ever runs the downgrade."""
    workflow = (BACKEND.parent / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    dialect_runs = [line for line in workflow.splitlines()
                    if "run: pytest" in line and "tests/test_claim_race.py" in line]
    assert len(dialect_runs) == 4  # PostgreSQL, MySQL, MariaDB 11.4 and 11.8
    assert all(f"tests/{Path(__file__).name}" in line.split() for line in dialect_runs)


@pytest.mark.asyncio
async def test_migration_backfills_user_homed_rows(tmp_path: Path) -> None:
    url = f"sqlite+aiosqlite:///{tmp_path / 'm.db'}" if IS_SQLITE else TEST_DATABASE_URL
    if not IS_SQLITE:
        await _empty_server()
    _alembic(url, "upgrade", BEFORE)
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        tables, columns, _ = await _schema(engine)
        assert "knowledgeshare" not in tables and "index_key" not in columns
        async with engine.begin() as conn:
            await _insert(conn, "mine", "project", "project:1:acme/pay", "user:7")
            await _insert(conn, "global", "workspace", "workspace", "user:7")
            await _insert(conn, "homed", "project", "project:1:acme/pay", "doc:3")

        _alembic(url, "upgrade", "head")
        tables, columns, indexed = await _schema(engine)
        assert "knowledgeshare" in tables and "index_key" in columns and "index_key" in indexed
        async with engine.connect() as conn:
            got = dict((await conn.execute(text(
                "SELECT ref, index_key FROM knowledgeentry"))).all())
        assert got == {
            "mine": _index_key("learning-suite", "project:1:acme/pay", "user:7"),
            "global": _index_key("learning-suite", "workspace", "user:7"),
            "homed": None,
        }

        _alembic(url, "downgrade", BEFORE)
        tables, columns, _ = await _schema(engine)
        assert "knowledgeshare" not in tables and "index_key" not in columns
        async with engine.connect() as conn:
            count = (await conn.execute(text("SELECT COUNT(*) FROM knowledgeentry"))).scalar_one()
        assert count == 3  # the column goes, the rows stay
        _alembic(url, "upgrade", SHARES)
        assert "knowledgeshare" in (await _schema(engine))[0]
    finally:
        await engine.dispose()
        if not IS_SQLITE:
            # Back to what the suite's fixture made and will drop: the models' schema.
            await _empty_server()
            async with test_engine.begin() as conn:
                await conn.run_sync(SQLModel.metadata.create_all)
