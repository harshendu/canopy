"""The deletes hold on every database (MySQL 8.4 error 1093).

MySQL refuses an UPDATE or DELETE whose WHERE is a subquery over the table it changes; SQLite,
PostgreSQL and MariaDB 11.4 take it, so these tests also read every statement sent. CI runs the
file against real MySQL and MariaDB (`CANOPY_TEST_DATABASE_URL`, tests/conftest.py).
"""

import re
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import event, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.models.architecture import ArchitectureDecision
from app.models.base import ProposalScope
from app.models.project import Dependency, Project, Task
from app.models.proposal import Proposal, ProposalItem
from app.services import seed
from app.services.cascade import delete_project_cascade, delete_task_cascade
from app.services.seed.loader import clear_all_data
from tests.conftest import test_engine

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


async def _count(session: AsyncSession, model: type) -> int:
    return (await session.execute(select(func.count()).select_from(model))).scalar_one()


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

    await clear_all_data(db_session, set())
    assert await _count(db_session, Project) == 0
    assert self_reading == []
