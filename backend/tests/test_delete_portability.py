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
from app.models.project import Dependency, Initiative, Milestone, Project, Task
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


# --- Live rows a scenario copied --------------------------------------------------------------

_PLAN = (Task, Dependency, Milestone, Allocation, EngineerAvailability)
_COPIES = (
    (ScenarioTask, "live_task_id"),
    (ScenarioDependency, "live_dep_id"),
    (ScenarioMilestone, "live_milestone_id"),
    (ScenarioAllocation, "live_allocation_id"),
    (ScenarioAvailability, "live_availability_id"),
)


async def _scenario(client: Any, session: AsyncSession, admin: dict[str, str]) -> tuple[int, int]:
    """A fresh scenario of the demo's first initiative with dependencies, and its id."""
    initiative_id = (await session.execute(
        select(Project.initiative_id)
        .join(Task, col(Task.project_id) == col(Project.id))
        .join(Dependency, col(Dependency.predecessor_id) == col(Task.id))
        .where(col(Project.initiative_id).is_not(None))
        .order_by(col(Project.initiative_id)).limit(1)
    )).scalar_one()
    await session.commit()
    made = await client.post(f"{API}/initiatives/{initiative_id}/scenarios",
                             json={"title": "What if"}, headers=admin)
    assert made.status_code == 201, made.text
    return initiative_id, int(made.json()["id"])


async def _copied(session: AsyncSession, scenario_id: int) -> dict[str, int]:
    """One live row of each kind that the scenario copied, by the column that names it."""
    found: dict[str, int] = {}
    for model, link in _COPIES:
        column = getattr(model, link)
        stmt = select(column).where(col(model.scenario_id) == scenario_id, column.is_not(None))
        if model is ScenarioTask:  # a phase with children, so its subtasks move up
            stmt = stmt.where(col(ScenarioTask.id).in_(
                select(col(ScenarioTask.parent_id)).where(col(ScenarioTask.parent_id).is_not(None))
            ))
        live_id = (await session.execute(stmt.order_by(column).limit(1))).scalar_one_or_none()
        assert live_id is not None, f"the scenario copied no {model.__name__}"
        found[link] = live_id
    return found


_LIVE_PATHS = {
    "live_dep_id": "dependencies/{}",
    "live_milestone_id": "milestones/{}",
    "live_allocation_id": "team/allocations/{}",
    "live_availability_id": "team/availability/{}",
    "live_task_id": "tasks/{}",
}


async def _plan_counts(session: AsyncSession) -> dict[str, int]:
    counts = {model.__name__: await _count(session, model) for model in _PLAN}
    await session.commit()
    return counts


@pytest.mark.asyncio
async def test_deleting_a_live_row_a_scenario_copied_neither_fails_nor_returns_with_apply(
    client: Any, db_session: AsyncSession, foreign_keys: None, self_reading: list[str]
) -> None:
    await seed.load_seed_data(db_session, set())
    admin = await _admin(client, db_session)
    _, sid = await _scenario(client, db_session, admin)
    live = await _copied(db_session, sid)
    await db_session.commit()

    # The dependency first: the phase's own delete would take it with it.
    for link, path in _LIVE_PATHS.items():
        gone = await client.delete(f"{API}/{path.format(live[link])}", headers=admin)
        assert gone.status_code == 204, f"{path}: {gone.text}"

    for model, link in _COPIES:
        column = getattr(model, link)
        assert await _count(db_session, model, column == live[link]) == 0, link
    await db_session.commit()

    # Nothing of the deleted rows is left to apply, and the views show what apply would do.
    diff = (await client.get(f"{API}/scenarios/{sid}/compare", headers=admin)).json()
    counts_of = diff["diff"]
    assert [counts_of[k] for k in ("tasks_added", "tasks_removed", "tasks_changed", "deps_added",
                                   "deps_removed", "milestones_changed", "allocations_changed",
                                   "availability_changed")] == [0] * 8, counts_of
    assert diff["conflicts"] == []
    before = await _plan_counts(db_session)
    applied = await client.post(f"{API}/scenarios/{sid}/apply", headers=admin)
    assert applied.status_code == 200, applied.text
    assert (applied.json()["created"], applied.json()["deleted"]) == (0, 0), applied.json()
    assert await _plan_counts(db_session) == before
    assert self_reading == []


async def _scenario_rows(session: AsyncSession, model: Any, scenario_id: int) -> list[Any]:
    rows = (await session.execute(
        select(model).where(col(model.scenario_id) == scenario_id).order_by(col(model.id))
    )).scalars().all()
    await session.commit()
    return list(rows)


@pytest.mark.asyncio
async def test_applying_a_scenario_that_removes_rows_another_scenario_copied(
    client: Any, db_session: AsyncSession, foreign_keys: None, self_reading: list[str]
) -> None:
    await seed.load_seed_data(db_session, set())
    admin = await _admin(client, db_session)
    _, sid = await _scenario(client, db_session, admin)
    _, other = await _scenario(client, db_session, admin)
    live = await _copied(db_session, sid)
    removed_paths = {
        "live_dep_id": "scenario-dependencies/{}",
        "live_milestone_id": "scenario-milestones/{}",
        "live_allocation_id": "scenario-allocations/{}",
        "live_availability_id": "scenario-availability/{}",
        "live_task_id": "scenario-tasks/{}",
    }
    models = {link: model for model, link in _COPIES}
    for link, path in removed_paths.items():
        model = models[link]
        column = getattr(model, link)
        row_id = (await db_session.execute(
            select(model.id).where(model.scenario_id == sid, column == live[link])
        )).scalar_one()
        await db_session.commit()
        gone = await client.delete(f"{API}/{path.format(row_id)}", headers=admin)
        assert gone.status_code == 204, gone.text

    applied = await client.post(f"{API}/scenarios/{sid}/apply", headers=admin)
    assert applied.status_code == 200, applied.text
    assert applied.json()["deleted"] >= 5, applied.json()

    for link, live_model in (
        ("live_dep_id", Dependency),
        ("live_milestone_id", Milestone),
        ("live_allocation_id", Allocation),
        ("live_availability_id", EngineerAvailability),
        ("live_task_id", Task),
    ):
        assert await _count(db_session, live_model, col(live_model.id) == live[link]) == 0, link
    for model, link in _COPIES:
        assert await _count(db_session, model, getattr(model, link) == live[link]) == 0, link
    await db_session.commit()

    # The other scenario does not bring any of them back.
    before = await _plan_counts(db_session)
    again = await client.post(f"{API}/scenarios/{other}/apply", json={"force": True},
                              headers=admin)
    assert again.status_code == 200, again.text
    assert (again.json()["created"], again.json()["deleted"]) == (0, 0), again.json()
    assert await _plan_counts(db_session) == before
    assert self_reading == []


@pytest.mark.asyncio
async def test_removing_a_phase_moves_its_subtasks_up_in_the_scenario_as_apply_does(
    client: Any, db_session: AsyncSession, foreign_keys: None, self_reading: list[str]
) -> None:
    await seed.load_seed_data(db_session, set())
    admin = await _admin(client, db_session)
    _, sid = await _scenario(client, db_session, admin)
    tasks = await _scenario_rows(db_session, ScenarioTask, sid)
    by_id = {t.id: t for t in tasks}
    phase = next(t for t in tasks if any(c.parent_id == t.id for c in tasks))
    children = [t for t in tasks if t.parent_id == phase.id]
    child_live = [c.live_task_id for c in children]

    gone = await client.delete(f"{API}/scenario-tasks/{phase.id}", headers=admin)
    assert gone.status_code == 204, gone.text

    gantt = (await client.get(f"{API}/scenarios/{sid}/gantt",
                              params={"project_id": phase.project_id}, headers=admin)).json()
    shown = {t["id"]: t["parent"] for t in gantt["tasks"]}
    assert phase.id not in shown
    assert {shown[c.id] for c in children} == {phase.parent_id or 0}

    expected = by_id[phase.parent_id].live_task_id if phase.parent_id else None
    applied = await client.post(f"{API}/scenarios/{sid}/apply", headers=admin)
    assert applied.status_code == 200, applied.text
    db_session.expire_all()
    for live_id in child_live:
        task = await db_session.get(Task, live_id)
        assert task is not None and task.parent_id == expected
    assert self_reading == []
