"""The deletes hold on every database (MySQL 8.4 error 1093).

MySQL refuses an UPDATE or DELETE whose WHERE is a subquery over the table it changes; SQLite,
PostgreSQL and MariaDB 11.4 take it, so these tests also read every statement sent. The deletes of
an initiative and an engineer, through the API, leave no row naming them: every server refuses
that, and SQLite only with `foreign_keys` on. CI runs the file against real MySQL and MariaDB
(`CANOPY_TEST_DATABASE_URL`, tests/conftest.py).
"""

import re
from collections.abc import AsyncIterator, Iterator
from datetime import date
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Column, Table, event, func, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import SQLModel, col, select

from app.core.security import hash_password
from app.main import app
from app.models.agent_token import AgentTokenRecord
from app.models.architecture import (
    ADRComment,
    ADRComponentLink,
    ADRFitnessFunction,
    ArchitectureDecision,
    ComponentCodeBinding,
    ComponentLink,
    DriftEvent,
    DriftSuppression,
)
from app.models.base import ProposalScope, Provider, UserRole
from app.models.doc import DocLink, DocReference
from app.models.draft import DraftDependency, DraftTask
from app.models.integration import (
    Connection,
    EngineerIdentity,
    TrackerBinding,
    UserConnection,
)
from app.models.leadership import LeadershipNote
from app.models.learning import DevProfile, KnowledgeShare, ProjectRepository
from app.models.lifecycle import ProductFeature
from app.models.notify import OutboundWebhook
from app.models.policy import DeliveryRule
from app.models.project import (
    Blocker,
    Dependency,
    Holiday,
    Initiative,
    Milestone,
    Project,
    RiskMitigation,
    Task,
)
from app.models.proposal import Proposal, ProposalItem
from app.models.risk_register import RiskItem
from app.models.scenario import (
    Scenario,
    ScenarioAllocation,
    ScenarioAvailability,
    ScenarioDependency,
    ScenarioMilestone,
    ScenarioProject,
    ScenarioTask,
)
from app.models.spec import CriterionEvent
from app.models.sprint import Sprint
from app.models.team import Allocation, Engineer, EngineerAvailability
from app.models.user import User
from app.models.workflow import Workflow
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
    _, sid = await _scenario(client, db_session, admin)
    handed_over: list[tuple[Any, int]] = []
    for live, copy, link in (
        (Allocation, ScenarioAllocation, "live_allocation_id"),
        (EngineerAvailability, ScenarioAvailability, "live_availability_id"),
    ):
        live_id = (await db_session.execute(
            select(live.id).where(live.engineer_id == engineer_id).limit(1)
        )).scalar_one()
        moved = (await db_session.execute(
            select(copy).where(copy.scenario_id == sid, copy.engineer_id != engineer_id).limit(1)
        )).scalar_one()
        setattr(moved, link, live_id)
        handed_over.append((copy, moved.id))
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
    # What was handed over in a scenario is removed there, so apply does not create it.
    for copy, copy_id in handed_over:
        row = await db_session.get(copy, copy_id)
        assert row is not None and row.removed is True, copy.__name__
    await _applies_nothing(client, db_session, admin, sid)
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


async def _applies_nothing(
    client: Any, session: AsyncSession, admin: dict[str, str], scenario_id: int
) -> None:
    """Applying the scenario creates and deletes no row of the live plan."""
    before = await _plan_counts(session)
    applied = await client.post(f"{API}/scenarios/{scenario_id}/apply", json={"force": True},
                                headers=admin)
    assert applied.status_code == 200, applied.text
    assert (applied.json()["created"], applied.json()["deleted"]) == (0, 0), applied.json()
    assert await _plan_counts(session) == before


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
    # The removed task is one a dependency and an allocation added in the scenario name.
    phase = (await db_session.execute(select(ScenarioTask).where(
        ScenarioTask.scenario_id == sid, ScenarioTask.live_task_id == live["live_task_id"]
    ))).scalar_one()
    phase_id, project_id = phase.id, phase.project_id
    await db_session.commit()
    engineer_id = (await db_session.execute(select(Engineer.id).limit(1))).scalar_one()
    await db_session.commit()
    added = await client.post(f"{API}/scenarios/{sid}/tasks", headers=admin,
                              json={"project_id": project_id, "name": "After"})
    for path, body in (
        ("dependencies", {"predecessor_id": phase_id, "successor_id": added.json()["id"]}),
        ("allocations", {"engineer_id": engineer_id, "project_id": project_id,
                         "task_id": phase_id}),
    ):
        made = await client.post(f"{API}/scenarios/{sid}/{path}", json=body, headers=admin)
        assert made.status_code == 201, made.text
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


# --- What other projects and plans hold of what is deleted ------------------------------------


async def _two_projects(
    client: Any, session: AsyncSession, admin: dict[str, str]
) -> tuple[int, int]:
    """Two projects of one initiative, made through the API."""
    initiative = await client.post(f"{API}/initiatives", json={"name": "Both", "key": "BOTH"},
                                   headers=admin)
    assert initiative.status_code == 201, initiative.text
    ids = []
    for key in ("DOOMED", "KEPT"):
        made = await client.post(f"{API}/projects", headers=admin, json={
            "name": key, "key": key, "initiative_id": initiative.json()["id"]})
        assert made.status_code == 201, made.text
        ids.append(int(made.json()["id"]))
    return ids[0], ids[1]


async def _made(client: Any, path: str, body: dict[str, Any], admin: dict[str, str],
                status: int = 201) -> int:
    resp = await client.post(f"{API}{path}", json=body, headers=admin)
    assert resp.status_code == status, f"{path}: {resp.text}"
    return int(resp.json()["id"])


@pytest.mark.asyncio
async def test_a_project_delete_lets_go_of_what_other_projects_hold_of_it(
    client: Any, db_session: AsyncSession, foreign_keys: None, self_reading: list[str]
) -> None:
    session = db_session
    admin = await _admin(client, session)
    doomed, kept = await _two_projects(client, session, admin)
    engineer = await _add(session, Engineer(name="Ada"))
    parent = await _made(client, "/tasks", {"project_id": doomed, "name": "Phase"}, admin)
    child = await _made(client, "/tasks", {
        "project_id": kept, "name": "Sub", "parent_id": parent}, admin)
    theirs = await _made(client, "/team/allocations", {
        "engineer_id": engineer.id, "project_id": kept, "task_id": parent}, admin)
    own = await _made(client, "/team/allocations", {
        "engineer_id": engineer.id, "project_id": doomed, "task_id": parent}, admin)
    loose = await _made(client, "/team/allocations", {
        "engineer_id": engineer.id, "task_id": parent}, admin)

    resp = await client.delete(f"{API}/projects/{doomed}", headers=admin)

    assert resp.status_code == 204, resp.text
    session.expire_all()
    survivor = await session.get(Task, child)
    assert survivor is not None and survivor.parent_id is None
    allocation = await session.get(Allocation, theirs)
    assert allocation is not None and allocation.task_id is None
    assert await session.get(Allocation, own) is None
    assert await session.get(Allocation, loose) is None
    assert self_reading == []


@pytest.mark.asyncio
async def test_a_decision_names_only_its_own_projects_components(
    client: Any, db_session: AsyncSession, foreign_keys: None, self_reading: list[str]
) -> None:
    """A retrospective's follow-up and an accepted drift event take component ids nobody
    checked: another project's, or none at all."""
    session = db_session
    admin = await _admin(client, session)
    doomed, kept = await _two_projects(client, session, admin)
    foreign = await _made(client, "/architecture/components",
                          {"project_id": doomed, "name": "Theirs", "kind": "service"}, admin)
    own = await _made(client, "/architecture/components",
                      {"project_id": kept, "name": "Ours", "kind": "service"}, admin)

    retro = await _made(client, f"/projects/{kept}/retrospectives",
                        {"affected_component_ids": [own, foreign, 9999]}, admin)
    follow = await client.post(
        f"{API}/projects/{kept}/retrospectives/{retro}/follow-up",
        json={"action": "adr", "title": "Split it"}, headers=admin)
    assert follow.status_code == 200, follow.text
    event = await _add(session, DriftEvent(
        project_id=kept, kind="undocumented_dependency", rule_key="x", summary="Edge",
        affected_component_ids=[own, foreign, 9999]))
    reconciled = await client.post(f"{API}/projects/{kept}/drift/{event.id}/reconcile",
                                   json={"action": "accepted"}, headers=admin)
    assert reconciled.status_code == 200, reconciled.text

    decisions = [follow.json()["created_adr_id"], reconciled.json()["created_adr_id"]]
    for adr_id in decisions:
        linked = (await session.execute(select(ADRComponentLink.component_id).where(
            ADRComponentLink.adr_id == adr_id))).scalars().all()
        assert list(linked) == [own], adr_id
    await session.commit()
    # A link and a rule written before that, on a database that already holds them.
    await _add(session, ADRComponentLink(adr_id=decisions[0], component_id=foreign))
    await _add(session, ADRFitnessFunction(
        adr_id=decisions[0], kind="forbid", source_component_id=own,
        target_component_id=foreign))

    resp = await client.delete(f"{API}/projects/{doomed}", headers=admin)

    assert resp.status_code == 204, resp.text
    session.expire_all()
    for adr_id in decisions:
        linked = (await session.execute(select(ADRComponentLink.component_id).where(
            ADRComponentLink.adr_id == adr_id))).scalars().all()
        assert list(linked) == [own], adr_id
    assert await _count(session, ADRFitnessFunction) == 0
    assert self_reading == []


@pytest.mark.asyncio
@pytest.mark.parametrize("what", ["plan", "project"])
async def test_a_draft_task_is_parented_in_its_own_plan(
    client: Any, db_session: AsyncSession, foreign_keys: None, self_reading: list[str],
    what: str,
) -> None:
    session = db_session
    admin = await _admin(client, session)
    doomed, kept = await _two_projects(client, session, admin)
    mine = await _made(client, f"/projects/{doomed}/draft-plans", {"title": "One"}, admin)
    theirs = await _made(client, f"/projects/{kept}/draft-plans", {"title": "Two"}, admin)
    phase = await _made(client, f"/draft-plans/{mine}/tasks", {"name": "Phase"}, admin)
    other = await _made(client, f"/draft-plans/{theirs}/tasks", {"name": "Story"}, admin)

    for parent in (phase, 9999):
        resp = await client.post(f"{API}/draft-plans/{theirs}/tasks", headers=admin,
                                 json={"name": "Sub", "parent_id": parent})
        assert (resp.status_code, resp.json()["detail"]["code"]) == (422, "invalid_parent")
    for parent in (phase, other, 9999):  # another plan's, itself, nobody's
        resp = await client.patch(f"{API}/draft-tasks/{other}", json={"parent_id": parent},
                                  headers=admin)
        assert resp.status_code == 422, f"{parent}: {resp.text}"
    sub = await _made(client, f"/draft-plans/{theirs}/tasks",
                      {"name": "Sub", "parent_id": other}, admin)
    # Written before the check, on a database that already holds it.
    await session.execute(update(DraftTask).where(col(DraftTask.id) == sub)
                          .values(parent_id=phase))
    await session.commit()

    path = f"/draft-plans/{mine}" if what == "plan" else f"/projects/{doomed}"
    resp = await client.delete(f"{API}{path}", headers=admin)

    assert resp.status_code == 204, resp.text
    session.expire_all()
    survivor = await session.get(DraftTask, sub)
    assert survivor is not None and survivor.parent_id is None
    assert self_reading == []


async def _as_stored(
    session: AsyncSession, model: Any, pairs: tuple[tuple[int, int], ...]
) -> None:
    """Parents as a database may hold them from before the routes checked them."""
    for task, parent in pairs:
        await session.execute(update(model).where(col(model.id) == task)
                              .values(parent_id=parent))
    await session.commit()


async def _own_parents(session: AsyncSession, model: Any) -> int:
    return await _count(session, model, model.parent_id == model.id)


@pytest.mark.asyncio
async def test_a_row_that_is_its_own_ancestor_still_deletes(
    client: Any, db_session: AsyncSession, foreign_keys: None, self_reading: list[str]
) -> None:
    """A database may hold a parent loop from before the routes refused one. MySQL and MariaDB
    refuse to delete a row that names itself, so moving children up must never make one."""
    session = db_session
    admin = await _admin(client, session)
    project, _ = await _two_projects(client, session, admin)
    alone, a, b = [await _made(client, "/tasks", {"project_id": project, "name": n}, admin)
                   for n in ("alone", "a", "b")]
    await _as_stored(session, Task, ((alone, alone), (a, b), (b, a)))
    for task in (alone, a):
        resp = await client.delete(f"{API}/tasks/{task}", headers=admin)
        assert resp.status_code == 204, resp.text
    assert await _own_parents(session, Task) == 0
    await session.commit()
    resp = await client.delete(f"{API}/tasks/{b}", headers=admin)
    assert resp.status_code == 204, resp.text

    plan = await _made(client, f"/projects/{project}/draft-plans", {"title": "P"}, admin)
    alone, a, b = [await _made(client, f"/draft-plans/{plan}/tasks", {"name": n}, admin)
                   for n in ("alone", "a", "b")]
    await _as_stored(session, DraftTask, ((alone, alone), (a, b), (b, a)))
    for task in (alone, a):
        resp = await client.delete(f"{API}/draft-tasks/{task}", headers=admin)
        assert resp.status_code == 204, resp.text
    assert await _own_parents(session, DraftTask) == 0
    await session.commit()
    resp = await client.delete(f"{API}/draft-tasks/{b}", headers=admin)
    assert resp.status_code == 204, resp.text

    initiative = (await session.execute(
        select(Project.initiative_id).where(Project.id == project))).scalar_one()
    await session.commit()
    sid = await _made(client, f"/initiatives/{initiative}/scenarios", {"title": "S"}, admin)
    alone, a, b = [await _made(client, f"/scenarios/{sid}/tasks",
                               {"project_id": project, "name": n}, admin)
                   for n in ("alone", "a", "b")]
    await _as_stored(session, ScenarioTask, ((alone, alone), (a, b), (b, a)))
    for task in (alone, a):
        resp = await client.delete(f"{API}/scenario-tasks/{task}", headers=admin)
        assert resp.status_code == 204, resp.text
    assert await _own_parents(session, ScenarioTask) == 0
    await session.commit()
    resp = await client.delete(f"{API}/scenario-tasks/{b}", headers=admin)
    assert resp.status_code == 204, resp.text
    assert self_reading == []


@pytest.mark.asyncio
async def test_a_project_delete_keeps_a_scenario_from_recreating_what_it_moved(
    client: Any, db_session: AsyncSession, foreign_keys: None, self_reading: list[str]
) -> None:
    """A scenario gave a copy of one project's allocation to another project: the live row goes
    with its project, so the copy is removed, not left to be created in the other."""
    session = db_session
    admin = await _admin(client, session)
    doomed, kept = await _two_projects(client, session, admin)
    engineer = await _add(session, Engineer(name="Ada"))
    live = await _made(client, "/team/allocations",
                       {"engineer_id": engineer.id, "project_id": doomed}, admin)
    initiative = (await session.execute(
        select(Project.initiative_id).where(Project.id == kept))).scalar_one()
    await session.commit()
    sid = await _made(client, f"/initiatives/{initiative}/scenarios", {"title": "S"}, admin)
    copy_id = (await session.execute(select(ScenarioAllocation.id).where(
        ScenarioAllocation.scenario_id == sid,
        ScenarioAllocation.live_allocation_id == live))).scalar_one()
    await session.commit()
    moved = await client.patch(f"{API}/scenario-allocations/{copy_id}",
                               json={"project_id": kept}, headers=admin)
    assert moved.status_code == 200, moved.text

    resp = await client.delete(f"{API}/projects/{doomed}", headers=admin)

    assert resp.status_code == 204, resp.text
    session.expire_all()
    row = await session.get(ScenarioAllocation, copy_id)
    assert row is not None and row.removed is True and row.project_id == kept
    await _applies_nothing(client, session, admin, sid)
    assert self_reading == []


@pytest.fixture
def bound() -> Iterator[list[tuple[int, str]]]:
    """How many parameters each statement sent meanwhile binds. PostgreSQL (asyncpg) refuses
    more than 32767, so no statement may bind one for each of a delete's many rows."""
    sent: list[tuple[int, str]] = []

    def _check(
        _conn: Any, _cursor: Any, statement: str, params: Any, _context: Any, many: bool
    ) -> None:
        if not many and not statement.lstrip().upper().startswith("INSERT"):
            sent.append((len(params or ()), statement))

    event.listen(test_engine.sync_engine, "before_cursor_execute", _check)
    yield sent
    event.remove(test_engine.sync_engine, "before_cursor_execute", _check)


@pytest.mark.asyncio
@pytest.mark.parametrize("what", ["scenarios", "initiatives", "projects"])
async def test_a_large_delete_binds_no_list_of_scenario_tasks(
    client: Any, db_session: AsyncSession, foreign_keys: None, self_reading: list[str],
    bound: list[tuple[int, str]], what: str,
) -> None:
    session = db_session
    admin = await _admin(client, session)
    doomed, kept = await _two_projects(client, session, admin)
    initiative = (await session.execute(
        select(Project.initiative_id).where(Project.id == doomed))).scalar_one()
    scenario = await _add(session, Scenario(initiative_id=initiative, title="Big"))
    other = await _add(session, Scenario(initiative_id=initiative, title="Other"))
    rows = [ScenarioTask(scenario_id=scenario.id, project_id=doomed, name=str(i))
            for i in range(300)]
    session.add_all(rows)
    await session.flush()
    for row in rows[1:]:
        row.parent_id = rows[0].id
    # A row of another scenario and project that names one of them.
    stray = ScenarioTask(scenario_id=other.id, project_id=kept, name="stray",
                         parent_id=rows[0].id)
    session.add(stray)
    await session.commit()
    stray_id = stray.id
    target = {"scenarios": scenario.id, "initiatives": initiative, "projects": doomed}[what]
    bound.clear()

    resp = await client.delete(f"{API}/{what}/{target}", headers=admin)

    assert resp.status_code == 204, resp.text
    most, statement = max(bound)
    assert most < len(rows), statement[:200]
    session.expire_all()
    if what == "initiatives":
        assert await _count(session, ScenarioTask) == 0
    else:
        survivor = await session.get(ScenarioTask, stray_id)
        assert survivor is not None and survivor.parent_id is None
        assert await _count(session, ScenarioTask) == 1
    assert self_reading == []


# --- Every DELETE route, against rows other rows refer to -------------------------------------

#: Tables no application path deletes a row of (an agent token is revoked, not deleted), so a
#: foreign key to one can never break. The test below fails if a delete ever removes one.
_NEVER_DELETED = frozenset({"agent_token", "app_user", "pod", "role", "team"})


def _foreign_keys() -> list[tuple[Table, Column[Any], str]]:
    """Every foreign key of the model: (referring table, its column, the table referred to)."""
    return [(table, fk.parent, fk.column.table.name)
            for table in SQLModel.metadata.sorted_tables for fk in table.foreign_keys]


class _DeleteRun:
    """Calls DELETE routes on rows that other rows refer to, keeping what went wrong and which
    foreign keys had a row referring to something a call removed (or refused to)."""

    def __init__(self, session: AsyncSession, admin: dict[str, str]) -> None:
        self.session, self.admin = session, admin
        # A 500 is an answer to record, so the run names every failing route at once.
        self.client = AsyncClient(
            transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test")
        self.covered: set[str] = set()
        self.called: set[str] = set()
        self.problems: list[str] = []

    async def ids(self, table: str) -> set[int]:
        column = SQLModel.metadata.tables[table].c.id
        return set((await self.session.execute(select(column))).scalars().all())

    async def _references(self) -> dict[str, tuple[str, set[int]]]:
        found = {}
        for table, column, parent in _foreign_keys():
            rows = await self.session.execute(select(column).where(column.is_not(None)).distinct())
            found[f"{table.name}.{column.name}"] = (parent, set(rows.scalars().all()))
        return found

    async def busiest(self, table: str, *where: Any) -> int:
        """The row of `table` that the most foreign keys already refer to."""
        counts: dict[int, int] = {}
        for _, column, parent in _foreign_keys():
            if parent != table:
                continue
            rows = await self.session.execute(
                select(column).where(column.is_not(None)).distinct())
            for value in rows.scalars().all():
                counts[value] = counts.get(value, 0) + 1
        model = SQLModel.metadata.tables[table]
        rows = await self.session.execute(select(model.c.id).where(*where).order_by(model.c.id))
        ids = rows.scalars().all()
        assert ids, f"add a {table} row to this test"
        return max(ids, key=lambda i: counts.get(i, 0))

    async def refer(self, table: str, target: int, *, only: tuple[str, ...] = ()) -> None:
        """Every foreign key into `table` (or those of `only`'s tables) has a row referring to
        `target`: one is re-pointed where none does."""
        for child, column, parent in _foreign_keys():
            if parent != table or (only and child.name not in only):
                continue
            if await _count(self.session, child, column == target):
                continue
            keys = list(child.primary_key.columns)
            stmt = select(*keys).where((column.is_(None)) | (column != target))
            if child.name == table:  # a self-reference: a leaf, so no cycle forms
                taken = set((await self.session.execute(
                    select(column).where(column.is_not(None)))).scalars().all())
                stmt = stmt.where(keys[0] != target, keys[0].notin_(taken))
            rows = (await self.session.execute(
                stmt.order_by(column.is_not(None), *keys).limit(20))).all()
            for row in rows:
                try:
                    async with self.session.begin_nested():
                        await self.session.execute(
                            update(child)
                            .where(*[k == v for k, v in zip(keys, row, strict=True)])
                            .values({column.name: target}))
                    break
                except IntegrityError:  # a unique pair: try the next row
                    continue
            else:
                self.problems.append(f"add a {child.name} row that can name {table} {target}")
        await self.session.commit()

    async def delete(
        self, route: str, target: int | None = None, *, path: str | None = None,
        expect: int = 204, refer: bool = True, only: tuple[str, ...] = (),
        headers: dict[str, str] | None = None, **params: Any,
    ) -> None:
        """Call `route` (its template, filled from `params`) to delete `target` of the table
        `params["table"]`."""
        table = params.pop("table", None)
        self.called.add(route)
        if table and target is not None and refer:
            await self.refer(table, target, only=only)
        if path is None:
            path = re.sub(r"\{\w+\}", lambda _: str(target), route, count=1)
        before = await self._references()
        ids_before = {p: await self.ids(p) for p in {p for _, _, p in _foreign_keys()}}
        await self.session.commit()
        resp = await self.client.delete(f"{API}{path}", headers=headers or self.admin)
        if resp.status_code != expect:
            self.problems.append(f"DELETE {path}: {resp.status_code} {resp.text[:300]}")
        self.session.expire_all()
        ids_after = {p: await self.ids(p) for p in ids_before}
        gone = {p: ids_before[p] - ids_after[p] for p in ids_before}
        if table and target is not None and table in gone:
            gone[table] = gone[table] | {target}
        for label, (parent, values) in before.items():
            if values & gone.get(parent, set()):
                self.covered.add(label)
        for label, (parent, values) in (await self._references()).items():
            dangling = values - ids_after[parent]
            if dangling:
                self.problems.append(f"DELETE {path}: {label} still names {parent} {dangling}")
        for name in _NEVER_DELETED:
            if gone.get(name):
                self.problems.append(f"DELETE {path}: removed a {name} row")
        await self.session.commit()


async def _add(session: AsyncSession, row: Any) -> Any:
    session.add(row)
    await session.commit()
    return row


@pytest.mark.asyncio
async def test_every_delete_route_answers_and_leaves_no_reference(
    client: Any, db_session: AsyncSession, foreign_keys: None, self_reading: list[str]
) -> None:
    await seed.load_seed_data(db_session, set())
    admin = await _admin(client, db_session)
    run = _DeleteRun(db_session, admin)
    session = db_session

    async def first(column: Any, *where: Any) -> Any:
        value = (await session.execute(
            select(column).where(*where).order_by(column).limit(1))).scalar_one_or_none()
        assert value is not None, f"add a {column} row to this test"
        return value

    async def post(path: str, body: dict[str, Any], status: int = 201) -> dict[str, Any]:
        resp = await client.post(f"{API}{path}", json=body, headers=admin)
        assert resp.status_code == status, f"{path}: {resp.text}"
        return dict(resp.json())

    # -- Rows the demo has none of.
    admin_id = await first(User.id, User.email == "root@e.com")
    engineer_id = await first(Engineer.id)
    connection_id = await first(Connection.id)
    project_id = await run.busiest("project")
    await _add(session, UserConnection(connection_id=connection_id, user_id=admin_id,
                                       encrypted_token="x"))
    await _add(session, EngineerIdentity(engineer_id=engineer_id, provider=Provider.jira,
                                         external_account_id="acc-1"))
    await _add(session, DriftSuppression(project_id=project_id, rule_key="x"))

    # -- Plan rows.
    for table, route in (
        ("dependency", "/dependencies/{dependency_id}"),
        ("milestone", "/milestones/{milestone_id}"),
        ("allocation", "/team/allocations/{allocation_id}"),
        ("engineeravailability", "/team/availability/{availability_id}"),
    ):
        await run.delete(route, await run.busiest(table), table=table)
    await run.delete("/tasks/{task_id}", await run.busiest("task"), table="task")
    await run.delete("/blockers/{blocker_id}", await first(Blocker.id), table="blocker")
    await run.delete("/risks/{risk_id}", await first(RiskItem.id), table="riskitem")
    await run.delete("/outcomes/{outcome_id}", await run.busiest("outcome"), table="outcome")
    holiday = (await session.execute(select(Holiday).limit(1))).scalar_one()
    await run.delete("/projects/{project_id}/holidays/{holiday_id}", holiday.id,
                     path=f"/projects/{holiday.project_id}/holidays/{holiday.id}")
    mitigation = (await session.execute(select(RiskMitigation).limit(1))).scalar_one()
    await run.delete(
        "/projects/{project_id}/risk/mitigations/{mitigation_id}", mitigation.id,
        path=f"/projects/{mitigation.project_id}/risk/mitigations/{mitigation.id}")

    # -- Architecture.
    await run.delete("/architecture/component-links/{link_id}", await first(ComponentLink.id))
    await run.delete("/architecture/code-bindings/{binding_id}",
                     await first(ComponentCodeBinding.id))
    await run.delete("/architecture/fitness/{fitness_id}", await first(ADRFitnessFunction.id))

    # -- Sprints: a planned one that a task and its history name; a task out of an active one.
    team_id = await first(Sprint.team_id)
    planned = await _add(session, Sprint(team_id=team_id, name="Next", state="planned",
                                         owner="canopy", start_date=date(2027, 1, 4),
                                         end_date=date(2027, 1, 15)))
    await run.delete("/sprints/{sprint_id}", planned.id, table="sprint")
    active = await first(Sprint.id, Sprint.state == "active")
    member = await first(Task.id, Task.sprint_id == active)
    await run.delete("/sprints/{sprint_id}/tasks/{task_id}", active,
                     path=f"/sprints/{active}/tasks/{member}", expect=200, refer=False)

    # -- Workflow override.
    native = await first(Project.id, Project.tracking_mode == "native")
    put = await client.put(f"{API}/projects/{native}/workflow", headers=admin, json={
        "move_tasks_to": {"Ready": "Todo", "In Progress": "Doing", "In Review": "Doing"},
        "columns": [{"name": "Todo", "category": "todo"},
                     {"name": "Doing", "category": "in_progress"},
                     {"name": "Done", "category": "done"}]})
    assert put.status_code == 200, put.text
    workflow_id = await first(Workflow.id, Workflow.project_id == native)
    await run.delete("/projects/{project_id}/workflow", workflow_id, table="workflow",
                     path=f"/projects/{native}/workflow")

    # -- Connections: one that feeds a project is refused, one that only code bindings and
    # documents name is kept (deactivated), one nothing names goes.
    feeding = await first(TrackerBinding.connection_id, col(TrackerBinding.active).is_(True),
                          TrackerBinding.scope_kind != "subtree")
    await run.delete("/connectors/connections/{connection_id}", feeding, table="connection",
                     expect=409, only=("componentcodebinding", "docreference"))
    named = (await _add(session, Connection(provider=Provider.github, name="named"))).id
    await run.delete("/connectors/connections/{connection_id}", named, table="connection",
                     only=("componentcodebinding", "docreference"))
    kept = await session.get(Connection, named)
    if kept is None or kept.active:
        run.problems.append("a connection only code bindings and documents name is not "
                            "deactivated")
    await session.commit()
    past = await _add(session, Connection(provider=Provider.jira, name="past"))
    await run.refer("connection", past.id)
    for binding in (await session.execute(select(TrackerBinding).where(
            TrackerBinding.connection_id == past.id))).scalars().all():
        binding.active = False
    await session.commit()
    await run.delete("/connectors/connections/{connection_id}", past.id, table="connection",
                     refer=False)
    unused = await _add(session, Connection(provider=Provider.github, name="unused"))
    await run.delete("/connectors/connections/{connection_id}", unused.id, table="connection",
                     refer=False)
    link = await _add(session, TrackerBinding(
        connection_id=connection_id, provider=Provider.jira, target_type="project",
        target_id=project_id, scope_kind="subtree", scope={}))
    await run.delete("/tracker-links/{link_id}", link.id, table="trackerbinding", refer=False)

    # -- Documents.
    await run.delete("/docs/links/{link_id}", await first(DocLink.id))
    doc_id = await run.busiest(
        "docreference", col(DocReference.private_to_user_id).is_(None))
    await run.delete("/docs/{doc_id}", doc_id, table="docreference")

    # -- Specs.
    criterion_id = await first(CriterionEvent.criterion_id)
    await run.delete("/criteria/{criterion_id}", criterion_id, table="speccriterion")
    await run.delete("/spec-stories/{story_id}", await run.busiest("specstory"),
                     table="specstory")
    await run.delete("/specs/{spec_id}", await run.busiest("spec"), table="spec")

    # -- Draft plans.
    dependency = (await session.execute(select(DraftDependency).limit(1))).scalar_one()
    await run.delete("/draft-dependencies/{dependency_id}", dependency.id,
                     table="draftdependency")
    drafted = await run.busiest("drafttask")
    plan_id = await first(DraftTask.plan_id, DraftTask.id == drafted)
    a, b = [(await _add(session, DraftTask(plan_id=plan_id, name=title))).id
            for title in ("Before", "After")]
    await _add(session, DraftDependency(plan_id=plan_id, predecessor_id=a, successor_id=drafted))
    await _add(session, DraftDependency(plan_id=plan_id, predecessor_id=drafted, successor_id=b))
    await run.delete("/draft-tasks/{task_id}", drafted, table="drafttask")
    await _add(session, DraftDependency(plan_id=plan_id, predecessor_id=a, successor_id=b))
    await run.delete("/draft-plans/{plan_id}", await run.busiest("draftplan"), table="draftplan")

    # -- A feature that is only an idea.
    feature_id = await run.busiest("productfeature")
    feature = await session.get(ProductFeature, feature_id)
    assert feature is not None
    feature.stage, feature.state = "idea", "active"
    await session.commit()
    ref = feature.key
    await _ensure_profile(session, "feature", feature_id)
    await run.delete("/lifecycle/features/{ref}/dev-profile", None,
                     path=f"/lifecycle/features/{ref}/dev-profile")
    await run.delete("/lifecycle/features/{ref}", feature_id, path=f"/lifecycle/features/{ref}",
                     table="productfeature")
    task_id = await first(Task.id, Task.project_id == project_id)
    await _ensure_profile(session, "task", task_id)
    await run.delete("/tasks/{task_id}/dev-profile", None,
                     path=f"/tasks/{task_id}/dev-profile")
    await _ensure_profile(session, "project", project_id)
    await run.delete("/projects/{project_id}/dev-profile", None,
                     path=f"/projects/{project_id}/dev-profile")

    # -- The rest of the small ones.
    repository = (await session.execute(select(ProjectRepository).limit(1))).scalar_one()
    await run.delete("/projects/{project_id}/repositories/{row_id}", repository.id,
                     path=f"/projects/{repository.project_id}/repositories/{repository.id}")
    await run.delete("/knowledge/shares/{share_id}", await first(KnowledgeShare.id), expect=200)
    await run.delete("/leadership/notes/{note_id}", await first(LeadershipNote.id))
    await run.delete("/rules/{rule_id}", await first(DeliveryRule.id))
    await run.delete("/outbound-webhooks/{hook_id}", await first(OutboundWebhook.id))
    token = await post("/auth/agent-token", {"label": "t"}, 200)
    record = await first(AgentTokenRecord.id, AgentTokenRecord.user_id == admin_id)
    assert token["access_token"]
    await run.delete("/auth/agent-tokens/{token_id}", record)

    # -- Scenarios: a fresh one, with rows added in it that name each other.
    _, sid = await _scenario(client, session, admin)
    task = await first(ScenarioTask.id, ScenarioTask.scenario_id == sid,
                       col(ScenarioTask.live_task_id).is_not(None))
    project_of = (await session.get(ScenarioTask, task)).project_id  # type: ignore[union-attr]
    await session.commit()
    added = await post(f"/scenarios/{sid}/tasks", {"project_id": project_of, "name": "New"})
    await post(f"/scenarios/{sid}/tasks",
               {"project_id": project_of, "name": "Sub", "parent_id": added["id"]})
    await post(f"/scenarios/{sid}/dependencies",
                     {"predecessor_id": task, "successor_id": added["id"]})
    alloc = await post(f"/scenarios/{sid}/allocations",
                       {"engineer_id": engineer_id, "project_id": project_of,
                        "task_id": added["id"]})
    milestone = await post(f"/scenarios/{sid}/milestones",
                           {"project_id": project_of, "name": "New"})
    time_off = await post(f"/scenarios/{sid}/availability", {
        "engineer_id": engineer_id, "start_date": "2027-01-04", "end_date": "2027-01-08"})
    await run.delete("/scenario-tasks/{task_id}", added["id"], table="scenariotask")
    await run.delete("/scenario-tasks/{task_id}", task, table="scenariotask")
    cloned: dict[str, int] = {}
    for model, link_column in _COPIES[1:]:
        cloned[link_column] = await first(
            model.id, model.scenario_id == sid, col(getattr(model, link_column)).is_not(None))
    for route, ids in (
        ("/scenario-dependencies/{dep_id}", (cloned["live_dep_id"],)),
        ("/scenario-milestones/{milestone_id}",
         (cloned["live_milestone_id"], milestone["id"])),
        ("/scenario-allocations/{allocation_id}",
         (cloned["live_allocation_id"], alloc["id"])),
        ("/scenario-availability/{availability_id}",
         (cloned["live_availability_id"], time_off["id"])),
    ):
        for row_id in ids:
            await run.delete(route, row_id)
    await run.delete("/scenarios/{scenario_id}", sid, table="scenario")

    # -- Scenario rows naming another scenario's tasks, as a database may hold them from before
    # the routes refused them.
    _, one = await _scenario(client, session, admin)
    _, two = await _scenario(client, session, admin)
    mine = await first(ScenarioTask.id, ScenarioTask.scenario_id == one)
    theirs = await first(ScenarioTask.id, ScenarioTask.scenario_id == two)
    await _add(session, ScenarioDependency(scenario_id=two, predecessor_id=mine,
                                           successor_id=theirs))
    await _add(session, ScenarioAllocation(scenario_id=two, engineer_id=engineer_id,
                                           task_id=mine))
    await _add(session, ScenarioTask(scenario_id=two, project_id=project_of, name="Stray",
                                     parent_id=mine))
    await run.delete("/scenarios/{scenario_id}", one, table="scenario")

    # -- An engineer, an initiative and a project, which the most rows name.
    await run.delete("/team/engineers/{engineer_id}", await run.busiest("engineer"),
                     table="engineer")
    await run.delete("/initiatives/{initiative_id}", await run.busiest("initiative"),
                     table="initiative")
    # Scenario rows of another project naming this one's: its project's delete lets go of them.
    project_id = await run.busiest("project")
    _, sid = await _scenario(client, session, admin)
    theirs = await first(ScenarioTask.id, ScenarioTask.scenario_id == sid,
                         ScenarioTask.project_id != project_id)
    mine = await _add(session, ScenarioTask(scenario_id=sid, project_id=project_id, name="Mine"))
    other_project = await first(Project.id, Project.id != project_id)
    await _add(session, ScenarioAllocation(scenario_id=sid, engineer_id=await first(Engineer.id),
                                           project_id=other_project, task_id=mine.id))
    stray = await session.get(ScenarioTask, theirs)
    assert stray is not None
    stray.parent_id = mine.id
    await session.commit()
    await _add(session, Workflow(project_id=project_id, name="Own"))
    decision = await first(ArchitectureDecision.id, ArchitectureDecision.project_id == project_id)
    await _add(session, ArchitectureDecision(project_id=other_project, number=901,
                                             title="Newer", supersedes_id=decision))
    await run.delete("/projects/{project_id}", project_id, table="project")
    # Then every other project, as it is: between them they hold what only a project's delete
    # reaches.
    for other in sorted(await run.ids("project")):
        await run.delete("/projects/{project_id}", other, table="project", refer=False)

    # Every DELETE route of the API was called, and every foreign key to a row some delete
    # removes had a referring row when it did.
    paths = app.openapi()["paths"]
    assert run.called == {p.removeprefix(API) for p, ops in paths.items() if "delete" in ops}
    assert run.problems == []
    missing = sorted(f"{t.name}.{c.name}" for t, c, parent in _foreign_keys()
                     if parent not in _NEVER_DELETED and f"{t.name}.{c.name}" not in run.covered)
    assert missing == [], "no delete here reaches these foreign keys: add one"
    assert self_reading == []


async def _ensure_profile(session: AsyncSession, level: str, scope_id: int) -> None:
    found = (await session.execute(select(DevProfile).where(
        DevProfile.scope_level == level, DevProfile.scope_id == scope_id))).scalar_one_or_none()
    if found is None:
        session.add(DevProfile(scope_level=level, scope_id=scope_id, effort="light"))
    await session.commit()
