"""The deletes hold on every database (MySQL 8.4 error 1093).

MySQL refuses an UPDATE or DELETE whose WHERE is a subquery over the table it changes; SQLite,
PostgreSQL and MariaDB 11.4 take it, so these tests also read every statement sent. The deletes of
an initiative and an engineer, through the API, leave no row naming them: every server refuses
that, and SQLite only with `foreign_keys` on. CI runs the file against real MySQL and MariaDB
(`CANOPY_TEST_DATABASE_URL`, tests/conftest.py).
"""

import re
from collections.abc import AsyncIterator, Iterator
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import Column, event, func, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import SQLModel, col, select

from app.core.security import hash_password
from app.models.architecture import ADRComment, ArchitectureDecision
from app.models.base import ProposalScope, Provider, UserRole
from app.models.doc import DocReference
from app.models.integration import EngineerIdentity
from app.models.project import Dependency, Initiative, Project, Task
from app.models.proposal import Proposal, ProposalItem
from app.models.scenario import (
    Scenario,
    ScenarioAllocation,
    ScenarioAvailability,
    ScenarioDependency,
    ScenarioMilestone,
    ScenarioProject,
    ScenarioTask,
)
from app.models.team import Allocation, Engineer, EngineerAvailability
from app.models.user import User
from app.services import seed
from app.services.cascade import delete_project_cascade, delete_task_cascade
from app.services.seed.loader import clear_all_data
from tests.conftest import IS_SQLITE, test_engine

API = "/api/v1"

_CHANGE = re.compile(r"\s*(?:UPDATE|DELETE\s+FROM)\s+[`\"]?(\w+)[`\"]?", re.IGNORECASE)


def _reads_its_own_table(statement: str) -> bool:
    """Whether an UPDATE or DELETE has a subquery that selects from the table it changes."""
    change = _CHANGE.match(statement)
    if change is None:
        return False
    rest = statement[change.end():]
    select_at = rest.upper().find("SELECT ")
    if select_at < 0:
        return False
    # A source of the subquery (after FROM, JOIN or a comma), not a column such as `task.id`.
    source = rf"(?:\bFROM|\bJOIN|,)\s+[`\"]?{change.group(1)}[`\"]?(?![\w.`\"])"
    return re.search(source, rest[select_at:], re.IGNORECASE) is not None


@pytest.fixture
def self_reading() -> Iterator[list[str]]:
    """Every statement sent meanwhile that MySQL would refuse with error 1093."""
    found: list[str] = []

    def _check(
        _conn: Any, _cursor: Any, statement: str, _params: Any, _context: Any, _many: bool
    ) -> None:
        if _reads_its_own_table(statement):
            found.append(statement)

    event.listen(test_engine.sync_engine, "before_cursor_execute", _check)
    yield found
    event.remove(test_engine.sync_engine, "before_cursor_execute", _check)


@pytest_asyncio.fixture
async def foreign_keys() -> AsyncIterator[None]:
    """Enforce foreign keys on SQLite too, as every server does."""
    async def _pragma(value: str) -> None:
        if IS_SQLITE:
            async with test_engine.connect() as conn:
                await conn.exec_driver_sql(f"PRAGMA foreign_keys={value}")

    await _pragma("ON")
    yield
    await _pragma("OFF")


async def _count(session: AsyncSession, model: Any, *where: Any) -> int:
    stmt = select(func.count()).select_from(model).where(*where)
    return (await session.execute(stmt)).scalar_one()


async def _admin(client: Any, session: AsyncSession) -> dict[str, str]:
    session.add(User(email="root@e.com", hashed_password=hash_password("secret123"),
                     role=UserRole.admin))
    await session.commit()
    resp = await client.post(f"{API}/auth/login",
                             data={"username": "root@e.com", "password": "secret123"})
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


@pytest.mark.asyncio
async def test_an_empty_project_deletes(
    db_session: AsyncSession, self_reading: list[str]
) -> None:
    project = Project(name="Empty", key="EMPTY")
    db_session.add(project)
    await db_session.commit()
    assert project.id is not None

    await delete_project_cascade(db_session, project.id)
    await db_session.commit()

    assert await _count(db_session, Project) == 0
    assert self_reading == []


@pytest.mark.asyncio
async def test_every_demo_project_deletes(
    db_session: AsyncSession, self_reading: list[str]
) -> None:
    await seed.load_seed_data(db_session, set())
    ids = list((await db_session.execute(select(Project.id).order_by(col(Project.id))))
               .scalars().all())
    doomed, kept = ids[0], ids[-1]
    # A decision elsewhere that supersedes one of the first project's forgets it, and a
    # proposal of another scope with the same id number is not the project's.
    old = ArchitectureDecision(project_id=doomed, number=901, title="Old")
    db_session.add(old)
    await db_session.flush()
    newer = ArchitectureDecision(project_id=kept, number=902, title="New", supersedes_id=old.id)
    own = Proposal(scope_level=ProposalScope.project, scope_id=doomed, title="Own")
    other = Proposal(scope_level=ProposalScope.initiative, scope_id=doomed, title="Other")
    db_session.add_all([newer, own, other])
    await db_session.flush()
    assert own.id is not None and other.id is not None
    db_session.add(ProposalItem(proposal_id=own.id, entity_type="risk", action="create"))
    await db_session.commit()
    newer_id, own_id, other_id = newer.id, own.id, other.id

    await delete_project_cascade(db_session, doomed)
    await db_session.commit()
    db_session.expire_all()
    survivor = await db_session.get(ArchitectureDecision, newer_id)
    assert survivor is not None and survivor.supersedes_id is None
    assert await db_session.get(Proposal, own_id) is None
    assert await db_session.get(Proposal, other_id) is not None

    for project_id in ids[1:]:
        await delete_project_cascade(db_session, project_id)
        await db_session.commit()
    assert await _count(db_session, Project) == 0
    assert await _count(db_session, Task) == 0
    assert self_reading == []


@pytest.mark.asyncio
async def test_a_task_delete_and_the_demo_clear(
    db_session: AsyncSession, self_reading: list[str]
) -> None:
    await seed.load_seed_data(db_session, set())
    task_id = (await db_session.execute(
        select(Dependency.predecessor_id).order_by(col(Dependency.id)).limit(1)
    )).scalar_one()

    await delete_task_cascade(db_session, task_id)
    await db_session.commit()
    assert await db_session.get(Task, task_id) is None

    # A document that replaces another: MySQL and MariaDB check the reference row by row.
    old = DocReference(url="https://example.com/old")
    db_session.add(old)
    await db_session.flush()
    db_session.add(DocReference(url="https://example.com/new", supersedes_id=old.id))
    await db_session.commit()

    await clear_all_data(db_session, set())
    assert await _count(db_session, Project) == 0
    assert self_reading == []


@pytest.mark.asyncio
async def test_every_initiative_deletes_with_its_scenarios(
    client: Any, db_session: AsyncSession, foreign_keys: None, self_reading: list[str]
) -> None:
    await seed.load_seed_data(db_session, set())
    admin = await _admin(client, db_session)
    ids = list((await db_session.execute(select(Initiative.id))).scalars().all())
    for initiative_id in ids:
        made = await client.post(f"{API}/initiatives/{initiative_id}/scenarios",
                                 json={"title": "What if"}, headers=admin)
        assert made.status_code == 201, made.text
    projects = await _count(db_session, Project)

    # One scenario on its own, with its parented tasks and their dependencies.
    one = (await db_session.execute(
        select(ScenarioDependency.scenario_id).order_by(col(ScenarioDependency.id)).limit(1)
    )).scalar_one()
    # End the read transaction: MySQL's REPEATABLE READ would keep showing what was there.
    await db_session.commit()
    gone = await client.delete(f"{API}/scenarios/{one}", headers=admin)
    assert gone.status_code == 204, gone.text
    assert await _count(db_session, ScenarioTask, col(ScenarioTask.scenario_id) == one) == 0
    await db_session.commit()

    for initiative_id in ids:
        resp = await client.delete(f"{API}/initiatives/{initiative_id}", headers=admin)
        assert resp.status_code == 204, resp.text
    for model in (Initiative, Scenario, ScenarioProject, ScenarioTask, ScenarioDependency,
                  ScenarioMilestone, ScenarioAllocation, ScenarioAvailability):
        assert await _count(db_session, model) == 0, model.__name__
    assert await _count(db_session, Project) == projects
    assert self_reading == []


def _engineer_columns() -> list[Column[Any]]:
    """Every column that names an engineer, so a new one is not forgotten here."""
    return [fk.parent for table in SQLModel.metadata.sorted_tables
            for fk in table.foreign_keys if fk.column.table.name == "engineer"]


@pytest.mark.asyncio
async def test_an_engineer_deletes_and_nothing_still_names_them(
    client: Any, db_session: AsyncSession, foreign_keys: None, self_reading: list[str]
) -> None:
    await seed.load_seed_data(db_session, set())
    admin = await _admin(client, db_session)
    engineer_id, other_id = (await db_session.execute(
        select(Allocation.engineer_id).distinct().order_by(col(Allocation.engineer_id)).limit(2)
    )).scalars().all()
    engineer = await db_session.get(Engineer, engineer_id)
    assert engineer is not None
    db_session.add(EngineerIdentity(engineer_id=engineer_id, provider=Provider.jira,
                                    external_account_id="acc-1"))
    await db_session.flush()
    # The engineer is named by at least one row of every column that can name one.
    for column in _engineer_columns():
        table = column.table
        if await _count(db_session, table, column == engineer_id):
            continue
        keys = list(table.primary_key.columns)
        row = (await db_session.execute(select(*keys).limit(1))).first()
        assert row is not None, f"add a {table.name} row to this test"
        await db_session.execute(
            update(table).where(*[k == v for k, v in zip(keys, row, strict=True)])
            .values({column.name: engineer_id})
        )
    # A scenario's copy of their allocation and time off, now somebody else's there.
    for live, copy, link in (
        (Allocation, ScenarioAllocation, "live_allocation_id"),
        (EngineerAvailability, ScenarioAvailability, "live_availability_id"),
    ):
        live_id = (await db_session.execute(
            select(live.id).where(live.engineer_id == engineer_id).limit(1)
        )).scalar_one()
        moved = (await db_session.execute(
            select(copy).where(copy.engineer_id != engineer_id).limit(1)
        )).scalar_one()
        setattr(moved, link, live_id)
    comment = (await db_session.execute(
        select(ADRComment).where(ADRComment.engineer_id == engineer_id).limit(1)
    )).scalar_one()
    comment.author_name = None
    await db_session.commit()
    comment_id, name = comment.id, engineer.name
    kept = {model: await _count(db_session, model)
            for model in (Task, Project, Initiative, ADRComment, ArchitectureDecision)}
    await db_session.commit()

    resp = await client.delete(f"{API}/team/engineers/{engineer_id}", headers=admin)

    assert resp.status_code == 204, resp.text
    db_session.expire_all()
    for column in _engineer_columns():
        assert await _count(db_session, column.table, column == engineer_id) == 0, str(column)
    assert await db_session.get(Engineer, engineer_id) is None
    assert await db_session.get(Engineer, other_id) is not None
    for model, rows in kept.items():
        assert await _count(db_session, model) == rows, model.__name__
    # What they wrote still says who wrote it.
    survivor = await db_session.get(ADRComment, comment_id)
    assert survivor is not None and survivor.author_name == name
    assert self_reading == []
