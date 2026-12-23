"""A scenario's rows name only what is the scenario's (USER_FLOWS §T2): its own tasks, its
initiative's projects, engineers that exist. What a database holds from before reads the same
in the views as apply writes it."""

from __future__ import annotations

from typing import Any

import pytest
from sqlmodel import col, select, update

from app.models.base import DependencyType
from app.models.project import Dependency, Milestone, Project, Task
from app.models.scenario import (
    ScenarioAllocation,
    ScenarioDependency,
    ScenarioMilestone,
    ScenarioTask,
)
from app.models.team import Allocation, Engineer
from tests.test_task_parent import _admin, _parents, _projects, _task

API = "/api/v1"
NOBODY = 999999
TOO_BIG = 3_000_000_000  # past what an id column holds: PostgreSQL's driver raises on it


async def _world(client: Any, session: Any) -> dict[str, Any]:
    """Two scenarios of one initiative over A, B (under A) and C; an engineer."""
    headers = await _admin(client, session)
    initiative, one, two = await _projects(session)
    a = await _task(client, headers, one, "A")
    await _task(client, headers, one, "B", parent_id=a)
    await _task(client, headers, one, "C")
    engineer = Engineer(name="Ada")
    outside = Project(key="OUT", name="Outside")
    session.add_all([engineer, outside])
    await session.commit()
    world: dict[str, Any] = {"headers": headers, "initiative": initiative, "one": one,
                             "two": two, "outside": outside.id, "engineer": engineer.id}
    for key in ("mine", "theirs"):
        made = await client.post(f"{API}/initiatives/{initiative}/scenarios",
                                 headers=headers, json={"title": key})
        assert made.status_code == 201, made.text
        world[key] = made.json()["id"]
        await session.commit()  # a fresh snapshot (MySQL, MariaDB) sees the API's rows
        rows = (await session.execute(select(ScenarioTask.name, ScenarioTask.id).where(
            ScenarioTask.scenario_id == world[key]))).all()
        world[f"{key}_tasks"] = dict(rows)
    await session.commit()
    return world


async def _send(client: Any, world: dict[str, Any], method: str, path: str,
                body: dict[str, Any] | None = None) -> Any:
    kwargs: dict[str, Any] = {"headers": world["headers"]}
    if body is not None:
        kwargs["json"] = body
    return await getattr(client, method)(f"{API}{path}", **kwargs)


async def _refused(client: Any, world: dict[str, Any], method: str, path: str,
                   body: dict[str, Any], code: str) -> None:
    resp = await _send(client, world, method, path, body)
    assert resp.status_code == 422, f"{method} {path} {body}: {resp.status_code} {resp.text}"
    assert resp.json()["detail"]["code"] == code, resp.text


async def _removed_task(client: Any, world: dict[str, Any]) -> int:
    """A cloned task removed from the scenario (kept, marked removed)."""
    task_id = world["mine_tasks"]["C"]
    resp = await _send(client, world, "delete", f"/scenario-tasks/{task_id}")
    assert resp.status_code == 204, resp.text
    return task_id


@pytest.mark.asyncio
async def test_a_scenario_tasks_parent_is_a_task_of_that_scenario(
    client: Any, db_session: Any
) -> None:
    world = await _world(client, db_session)
    sid, mine, theirs = world["mine"], world["mine_tasks"], world["theirs_tasks"]
    removed = await _removed_task(client, world)

    for parent in (theirs["A"], NOBODY, TOO_BIG, removed, 0):
        await _refused(client, world, "post", f"/scenarios/{sid}/tasks",
                       {"project_id": world["one"], "name": "New", "parent_id": parent},
                       "invalid_parent")
        await _refused(client, world, "patch", f"/scenario-tasks/{mine['A']}",
                       {"parent_id": parent}, "invalid_parent")
    for task, parent in ((mine["A"], mine["A"]), (mine["A"], mine["B"])):
        await _refused(client, world, "patch", f"/scenario-tasks/{task}",
                       {"parent_id": parent}, "invalid_parent")
    under = await _send(client, world, "post", f"/scenarios/{sid}/tasks",
                        {"project_id": world["two"], "name": "New", "parent_id": mine["A"]})
    assert under.status_code == 201, under.text  # a parent in another project stays allowed
    moved = await _send(client, world, "patch", f"/scenario-tasks/{mine['B']}",
                        {"parent_id": None, "duration": 4})
    assert moved.status_code == 200, moved.text


@pytest.mark.asyncio
async def test_a_scenario_dependency_joins_two_tasks_of_that_scenario(
    client: Any, db_session: Any
) -> None:
    world = await _world(client, db_session)
    sid, mine, theirs = world["mine"], world["mine_tasks"], world["theirs_tasks"]
    removed = await _removed_task(client, world)

    for other in (theirs["B"], NOBODY, TOO_BIG, removed):
        for ends in ((mine["A"], other), (other, mine["A"])):
            await _refused(client, world, "post", f"/scenarios/{sid}/dependencies",
                           {"predecessor_id": ends[0], "successor_id": ends[1]},
                           "not_in_scenario")
    made = await _send(client, world, "post", f"/scenarios/{sid}/dependencies",
                       {"predecessor_id": mine["A"], "successor_id": mine["B"]})
    assert made.status_code == 201, made.text


@pytest.mark.asyncio
async def test_scenario_rows_name_only_what_is_the_scenarios(
    client: Any, db_session: Any
) -> None:
    world = await _world(client, db_session)
    sid, mine, theirs = world["mine"], world["mine_tasks"], world["theirs_tasks"]
    removed = await _removed_task(client, world)
    engineer = world["engineer"]
    made = await _send(client, world, "post", f"/scenarios/{sid}/allocations",
                       {"engineer_id": engineer, "project_id": world["one"],
                        "task_id": mine["A"]})
    assert made.status_code == 201, made.text
    allocation = f"/scenario-allocations/{made.json()['id']}"

    for task in (theirs["A"], NOBODY, TOO_BIG, removed):
        await _refused(client, world, "post", f"/scenarios/{sid}/allocations",
                       {"engineer_id": engineer, "task_id": task}, "not_in_scenario")
        await _refused(client, world, "patch", allocation, {"task_id": task},
                       "not_in_scenario")
    for project in (world["outside"], NOBODY, TOO_BIG):
        await _refused(client, world, "post", f"/scenarios/{sid}/tasks",
                       {"project_id": project, "name": "N"}, "not_in_scenario")
        await _refused(client, world, "post", f"/scenarios/{sid}/milestones",
                       {"project_id": project, "name": "N"}, "not_in_scenario")
        await _refused(client, world, "post", f"/scenarios/{sid}/allocations",
                       {"engineer_id": engineer, "project_id": project}, "not_in_scenario")
        await _refused(client, world, "patch", allocation, {"project_id": project},
                       "not_in_scenario")
    await _refused(client, world, "post", f"/scenarios/{sid}/allocations",
                   {"engineer_id": NOBODY}, "unknown_engineer")
    await _refused(client, world, "post", f"/scenarios/{sid}/allocations",
                   {"engineer_id": TOO_BIG}, "unknown_engineer")
    await _refused(client, world, "patch", allocation, {"engineer_id": NOBODY},
                   "unknown_engineer")
    await _refused(client, world, "post", f"/scenarios/{sid}/availability",
                   {"engineer_id": NOBODY, "start_date": "2027-01-04",
                    "end_date": "2027-01-08"}, "unknown_engineer")
    await _refused(client, world, "post", f"/scenarios/{sid}/tasks",
                   {"project_id": world["one"], "name": "N", "assignee_engineer_id": NOBODY},
                   "unknown_engineer")
    await _refused(client, world, "patch", f"/scenario-tasks/{mine['A']}",
                   {"assignee_engineer_id": NOBODY}, "unknown_engineer")
    cleared = await _send(client, world, "patch", allocation,
                          {"task_id": None, "project_id": None})
    assert cleared.status_code == 200, cleared.text


@pytest.mark.asyncio
async def test_apply_writes_what_the_views_show_of_rows_stored_before(
    client: Any, db_session: Any
) -> None:
    """A parent in another scenario, a parent loop with a task hung under it, and a
    dependency and an allocation naming another scenario's task, as a database may hold them."""
    world = await _world(client, db_session)
    sid, mine, theirs = world["mine"], world["mine_tasks"], world["theirs_tasks"]
    added = {}
    for name in ("Loop1", "Loop2", "Stray"):
        made = await _send(client, world, "post", f"/scenarios/{sid}/tasks",
                           {"project_id": world["one"], "name": name})
        assert made.status_code == 201, made.text
        added[name] = made.json()["id"]
    # A, which only hangs under the loop, has a lower id than its members: it keeps its parent.
    for task, parent in ((mine["A"], added["Loop1"]), (added["Loop1"], added["Loop2"]),
                         (added["Loop2"], added["Loop1"]), (added["Stray"], theirs["A"])):
        await db_session.execute(update(ScenarioTask).where(col(ScenarioTask.id) == task)
                                 .values(parent_id=parent))
    db_session.add(ScenarioDependency(scenario_id=sid, predecessor_id=theirs["B"],
                                      successor_id=mine["C"], type=DependencyType.FS))
    allocation = ScenarioAllocation(scenario_id=sid, engineer_id=world["engineer"],
                                    project_id=world["one"], task_id=theirs["A"])
    db_session.add(allocation)
    await db_session.commit()

    gantt = await _send(client, world, "get",
                        f"/scenarios/{sid}/gantt?project_id={world['one']}")
    assert gantt.status_code == 200, gantt.text
    names = {t["id"]: t["text"] for t in gantt.json()["tasks"]}
    shown = {t["text"]: names.get(t["parent"]) for t in gantt.json()["tasks"]}
    assert shown == {"A": "Loop1", "B": "A", "C": None, "Loop1": None, "Loop2": "Loop1",
                     "Stray": None}
    assert gantt.json()["links"] == []
    for view in ("alerts", "burndown", "board"):
        resp = await _send(client, world, "get",
                           f"/scenarios/{sid}/{view}?project_id={world['one']}")
        assert resp.status_code == 200, f"{view}: {resp.text}"
    compare = await _send(client, world, "get", f"/scenarios/{sid}/compare")
    assert compare.status_code == 200, compare.text
    assert compare.json()["diff"]["deps_added"] == 0  # apply makes none

    applied = await _send(client, world, "post", f"/scenarios/{sid}/apply", {})

    assert applied.status_code == 200, applied.text
    await db_session.commit()
    db_session.expire_all()
    rows = (await db_session.execute(select(Task))).scalars().all()
    by_id = {t.id: t.name for t in rows}
    assert {t.name: by_id.get(t.parent_id) for t in rows} == shown
    assert (await db_session.execute(select(Dependency))).scalars().all() == []
    live = (await db_session.execute(select(Allocation))).scalars().all()
    assert [a.task_id for a in live] == [None]


@pytest.mark.asyncio
async def test_a_row_stored_for_another_initiatives_project_is_never_written_there(
    client: Any, db_session: Any
) -> None:
    """Added rows naming a project that is not the initiative's, and a cloned allocation moved
    there, as a database may hold them: neither the views nor apply count them there."""
    world = await _world(client, db_session)
    sid, mine, outside = world["mine"], world["mine_tasks"], world["outside"]
    one, engineer = world["one"], world["engineer"]
    live_allocation = Allocation(engineer_id=engineer, project_id=one, percent_allocation=50)
    db_session.add(live_allocation)
    stray = ScenarioTask(scenario_id=sid, project_id=outside, name="Stray", duration=30)
    db_session.add(stray)
    await db_session.commit()
    stray_id, live_id = stray.id, live_allocation.id
    db_session.add_all([
        ScenarioMilestone(scenario_id=sid, project_id=outside, name="Stray GA"),
        ScenarioDependency(scenario_id=sid, predecessor_id=mine["A"], successor_id=stray_id),
        ScenarioAllocation(scenario_id=sid, engineer_id=engineer, project_id=outside),
        ScenarioAllocation(scenario_id=sid, engineer_id=engineer, project_id=None,
                           task_id=stray_id),
        ScenarioAllocation(scenario_id=sid, engineer_id=engineer, project_id=outside,
                           live_allocation_id=live_id, percent_allocation=50),
    ])
    await db_session.execute(update(ScenarioTask).where(col(ScenarioTask.id) == mine["C"])
                             .values(parent_id=stray_id))
    await db_session.commit()

    # A new row cannot be hung on one that is left out.
    for path, body, code in (
        ("tasks", {"project_id": one, "name": "N", "parent_id": stray_id}, "invalid_parent"),
        ("dependencies", {"predecessor_id": mine["A"], "successor_id": stray_id},
         "not_in_scenario"),
        ("allocations", {"engineer_id": engineer, "task_id": stray_id}, "not_in_scenario"),
    ):
        await _refused(client, world, "post", f"/scenarios/{sid}/{path}", body, code)
    path = await _send(client, world, "get", f"/scenarios/{sid}/critical-path")
    assert "Stray" not in [t["name"] for t in path.json()["tasks"]]
    compare = (await _send(client, world, "get", f"/scenarios/{sid}/compare")).json()["diff"]
    assert (compare["tasks_added"], compare["deps_added"], compare["milestones_changed"],
            compare["allocations_changed"]) == (0, 0, 0, 1)  # the one for no project

    applied = await _send(client, world, "post", f"/scenarios/{sid}/apply", {})

    assert applied.status_code == 200, applied.text
    await db_session.commit()
    db_session.expire_all()
    tasks = (await db_session.execute(select(Task))).scalars().all()
    assert sorted(t.name for t in tasks) == ["A", "B", "C"]
    assert next(t.parent_id for t in tasks if t.name == "C") is None
    assert (await db_session.execute(select(Milestone))).scalars().all() == []
    live = (await db_session.execute(select(Allocation))).scalars().all()
    assert sorted((a.project_id or 0, a.task_id or 0) for a in live) == [(0, 0), (one, 0)]


@pytest.mark.asyncio
async def test_a_snapshot_of_a_stored_live_loop_applies_as_it_reads(
    client: Any, db_session: Any
) -> None:
    headers = await _admin(client, db_session)
    initiative, one, _two = await _projects(db_session)
    a = await _task(client, headers, one, "A")
    b = await _task(client, headers, one, "B", parent_id=a)
    await db_session.execute(update(Task).where(col(Task.id) == a).values(parent_id=b))
    await db_session.commit()
    made = await client.post(f"{API}/initiatives/{initiative}/scenarios", headers=headers,
                             json={"title": "S"})
    assert made.status_code == 201, made.text
    sid = made.json()["id"]
    gantt = (await client.get(f"{API}/scenarios/{sid}/gantt?project_id={one}",
                              headers=headers)).json()
    names = {t["id"]: t["text"] for t in gantt["tasks"]}
    shown = {t["text"]: names.get(t["parent"]) for t in gantt["tasks"]}

    assert sorted(shown.values(), key=str) != ["A", "B"]  # one link of the two is left out

    applied = await client.post(f"{API}/scenarios/{sid}/apply", json={}, headers=headers)

    assert applied.status_code == 200, applied.text
    ids = {"A": a, "B": b, None: None}
    assert await _parents(db_session) == {name: ids[parent] for name, parent in shown.items()}
