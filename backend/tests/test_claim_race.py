"""Many sessions claiming at once (docs/AGENT_EXECUTION.md §6.3, §22): exactly one wins each
task, losers leave nothing behind, and no task ever holds two live claims.

The compare-and-swap must hold on every supported dialect, so this test is written for real
concurrency — separate connections racing — and CI runs it against PostgreSQL, MySQL and
MariaDB (`CANOPY_TEST_DATABASE_URL`, see `conftest.py`). Without that variable it races on a
file-backed SQLite database, where the losers mostly fail on the database lock instead.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlmodel import SQLModel, col, select

import app.models  # noqa: F401 — register every table
from app.models.agent_token import AgentTokenRecord
from app.models.base import UserRole, utcnow
from app.models.gate import Gate
from app.models.project import Project, Task
from app.models.team import Engineer
from app.models.user import User
from app.models.work import WorkClaim, WorkEvent
from app.services import work_service
from app.services.workflow import initialise_native_task
from tests.conftest import IS_SQLITE, test_engine

CONTENDERS = 6


@pytest_asyncio.fixture
async def race_engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    """Separate connections per session: the suite's engine on a server database (its schema
    is created per test by conftest), else a SQLite file with a busy timeout."""
    if not IS_SQLITE:
        yield test_engine
        return
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'race.db'}",
                                 connect_args={"timeout": 15})
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
    yield engine
    await engine.dispose()


async def _setup(maker: async_sessionmaker[AsyncSession], tasks: int) -> tuple[
    int, int, list[int], list[int]
]:
    async with maker() as session:
        user = User(email="racer@example.com", hashed_password="x", role=UserRole.architect)
        project = Project(key="RACE", name="Race", agent_intake="on")
        session.add_all([user, project])
        await session.flush()
        assert user.id is not None and project.id is not None
        engineer = Engineer(name="Racer", user_id=user.id)
        session.add(engineer)
        tokens = [
            AgentTokenRecord(user_id=user.id, jti=f"race-{i}", label=f"racer {i}",
                             expires_at=utcnow().replace(year=utcnow().year + 1))
            for i in range(CONTENDERS)
        ]
        session.add_all(tokens)
        task_ids: list[int] = []
        for n in range(tasks):
            task = Task(project_id=project.id, name=f"task {n}", delegation="agent")
            session.add(task)
            await session.flush()
            await initialise_native_task(session, task, status="To Do", native_enabled=True,
                                         author="setup")
            assert task.id is not None
            task_ids.append(task.id)
        await session.flush()
        assert engineer.id is not None
        token_ids = [t.id for t in tokens if t.id is not None]
        await session.commit()
        return user.id, engineer.id, token_ids, task_ids


async def _contend(
    maker: async_sessionmaker[AsyncSession], user_id: int, engineer_id: int, token_id: int,
    start: asyncio.Event, task_id: int | None,
) -> int | None:
    async with maker() as session:
        user = await session.get(User, user_id)
        token = await session.get(AgentTokenRecord, token_id)
        assert user is not None and token is not None
        caller = work_service.Caller(user=user, token=token, is_agent=True,
                                     engineer_id=engineer_id)
        await start.wait()
        try:
            claim = await work_service.claim_work(session, caller, "implementer",
                                                  task_id=task_id)
            await session.commit()
        except work_service.WorkError as exc:
            await session.rollback()
            assert exc.code == "already_claimed", exc.detail()
            return None
        except DBAPIError:
            # Lost at the database (a lock it gave up waiting for): nothing was kept.
            await session.rollback()
            return None
        return claim.id if claim is not None else None


async def _race(maker: async_sessionmaker[AsyncSession], task_id: int | None,
                user_id: int, engineer_id: int, token_ids: list[int]) -> list[int]:
    start = asyncio.Event()
    racers = [
        asyncio.create_task(_contend(maker, user_id, engineer_id, token_id, start, task_id))
        for token_id in token_ids
    ]
    await asyncio.sleep(0.05)
    start.set()
    return [r for r in await asyncio.gather(*racers) if r is not None]


@pytest.mark.asyncio
async def test_concurrent_claims_on_one_task_have_one_winner(race_engine: AsyncEngine) -> None:
    maker = async_sessionmaker(race_engine, class_=AsyncSession, expire_on_commit=False)
    user_id, engineer_id, token_ids, (task_id,) = await _setup(maker, tasks=1)

    winners = await _race(maker, task_id, user_id, engineer_id, token_ids)

    assert len(winners) == 1, winners
    async with maker() as session:
        task = await session.get(Task, task_id)
        assert task is not None and task.active_claim_id == winners[0]
        rows = (await session.execute(
            select(WorkClaim).where(WorkClaim.task_id == task_id)
        )).scalars().all()
        # Losers reserved nothing and inserted nothing.
        assert [(r.id, r.state) for r in rows] == [(winners[0], "active")]
        assert task.status == "In Progress"  # pulled exactly once


@pytest.mark.asyncio
async def test_concurrent_next_ready_claims_never_double_book(
    race_engine: AsyncEngine,
) -> None:
    maker = async_sessionmaker(race_engine, class_=AsyncSession, expire_on_commit=False)
    user_id, engineer_id, token_ids, task_ids = await _setup(maker, tasks=3)

    winners = await _race(maker, None, user_id, engineer_id, token_ids)

    async with maker() as session:
        claims = (await session.execute(
            select(WorkClaim).where(col(WorkClaim.task_id).in_(task_ids))
        )).scalars().all()
        assert sorted(c.id for c in claims if c.id is not None) == sorted(winners)
        claimed = [c.task_id for c in claims]
        assert len(claimed) == len(set(claimed)), "a task was claimed twice"
        for task_id in task_ids:
            task = await session.get(Task, task_id)
            assert task is not None
            mine = [c.id for c in claims if c.task_id == task_id]
            assert task.active_claim_id == (mine[0] if mine else None)
    if not IS_SQLITE:
        # A server database serialises the losers instead of failing them: every task is
        # taken, by a different session.
        assert len(winners) == len(task_ids)
    else:
        assert winners


# --------------------------------------------------------------------------- #
# Reading as committed now (the review of contract 2.3, C23-4 and C23-6)
# --------------------------------------------------------------------------- #
# A request reads before it claims (the caller's user and token, as the API's dependency
# does). On MySQL and MariaDB, at their default REPEATABLE READ, that first read fixes the
# transaction's snapshot: a plain SELECT afterwards cannot see what another session committed
# since. What a claim decides on — its numbers, whether the task is parked — is read with
# locking reads after the reservation, so every dialect decides on the latest committed rows.


async def _caller(session: AsyncSession, user_id: int, engineer_id: int,
                  token_id: int) -> work_service.Caller:
    user = await session.get(User, user_id)
    token = await session.get(AgentTokenRecord, token_id)
    assert user is not None and token is not None
    return work_service.Caller(user=user, token=token, is_agent=True, engineer_id=engineer_id)


async def _attempt(session: AsyncSession, caller: work_service.Caller, task_id: int) -> None:
    """One attempt that ends unfinished: claimed, then given back."""
    claim = await work_service.claim_work(session, caller, "implementer", task_id=task_id)
    await session.commit()
    assert claim is not None
    await work_service.release_work(session, claim, caller, reason="out of time")
    await session.commit()


@pytest.mark.asyncio
async def test_a_claim_counts_the_claims_committed_before_it_reserves(
    race_engine: AsyncEngine,
) -> None:
    """C23-4: B's request reads first; A then claims the task and gives it back, both
    committed; then B claims it. B's claim is the task's second and the second at its column,
    on every dialect (its repro asserted a stored `stage_attempt`; the attempt at the column is
    now computed per read, and the claimed event keeps the one counted at claim time)."""
    maker = async_sessionmaker(race_engine, class_=AsyncSession, expire_on_commit=False)
    user_id, engineer_id, token_ids, (task_id,) = await _setup(maker, tasks=1)
    async with maker() as b:
        caller_b = await _caller(b, user_id, engineer_id, token_ids[1])  # B's first read
        async with maker() as a:
            await _attempt(a, await _caller(a, user_id, engineer_id, token_ids[0]), task_id)
        second = await work_service.claim_work(b, caller_b, "implementer", task_id=task_id)
        await b.commit()
        assert second is not None
    async with maker() as check:
        rows = (await check.execute(
            select(WorkClaim).where(WorkClaim.task_id == task_id).order_by(col(WorkClaim.id))
        )).scalars().all()
        assert [(c.attempt, c.stage) for c in rows] == [(1, "In Progress"), (2, "In Progress")]
        column = await work_service.column_attempts_of(check, rows)
        assert [column[c.id] for c in rows if c.id is not None] == [1, 2]
        events = (await check.execute(
            select(WorkEvent).where(WorkEvent.task_id == task_id, WorkEvent.kind == "claimed")
            .order_by(col(WorkEvent.id))
        )).scalars().all()
        assert [(e.data["attempt"], e.data["column_attempt"]) for e in events] == [
            (1, 1), (2, 2)]


@pytest.mark.asyncio
async def test_a_task_parked_after_a_requests_first_read_is_not_claimed(
    race_engine: AsyncEngine,
) -> None:
    """C23-6: three unfinished attempts park a task (an escalation gate holds it). B's request
    reads first; A's third attempt then ends unfinished and parks the task; then B claims. B's
    readiness read its snapshot (two attempts, no gate), but the reads after its reservation
    see the gate: refused `not_ready`, and nothing kept."""
    maker = async_sessionmaker(race_engine, class_=AsyncSession, expire_on_commit=False)
    user_id, engineer_id, token_ids, (task_id,) = await _setup(maker, tasks=1)
    async with maker() as a:
        caller_a = await _caller(a, user_id, engineer_id, token_ids[0])
        await _attempt(a, caller_a, task_id)
        await _attempt(a, caller_a, task_id)
    async with maker() as b:
        caller_b = await _caller(b, user_id, engineer_id, token_ids[1])  # B's first read
        async with maker() as a:
            await _attempt(a, await _caller(a, user_id, engineer_id, token_ids[0]),
                           task_id)  # parks it
        with pytest.raises(work_service.WorkError) as refused:
            await work_service.claim_work(b, caller_b, "implementer", task_id=task_id)
        await b.rollback()
    assert refused.value.code == "not_ready", refused.value.detail()
    async with maker() as check:
        task = await check.get(Task, task_id)
        assert task is not None and task.active_claim_id is None
        rows = (await check.execute(
            select(WorkClaim).where(WorkClaim.task_id == task_id)
        )).scalars().all()
        assert len(rows) == 3
        gates = (await check.execute(
            select(Gate).where(Gate.task_id == task_id, Gate.status == "open")
        )).scalars().all()
        assert [g.kind for g in gates] == ["escalation"]
