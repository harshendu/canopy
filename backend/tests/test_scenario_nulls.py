"""A scenario edit that sends null for a value a row must have is 422 `null_not_allowed`, not a
database error (USER_FLOWS §T2). A null on a value that may be empty still clears it."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import inspect
from sqlmodel import col, select

from app.models.scenario import (
    Scenario,
    ScenarioAllocation,
    ScenarioAvailability,
    ScenarioMilestone,
    ScenarioProject,
    ScenarioTask,
)
from app.schemas.scenarios import (
    ScenarioAllocationUpdate,
    ScenarioAvailabilityUpdate,
    ScenarioMilestoneUpdate,
    ScenarioProjectUpdate,
    ScenarioTaskUpdate,
    ScenarioUpdate,
)
from tests.test_scenario_refs import API, _world

# Each PATCH route's body, the row it edits, and what that row may not be left without.
ROUTES: dict[str, tuple[Any, Any, set[str]]] = {
    "scenario": (ScenarioUpdate, Scenario, {"title", "status"}),
    "project": (ScenarioProjectUpdate, ScenarioProject, {"skip_weekends"}),
    "task": (ScenarioTaskUpdate, ScenarioTask, {"name", "type", "duration", "percent_complete"}),
    "milestone": (ScenarioMilestoneUpdate, ScenarioMilestone, {"name", "status"}),
    "allocation": (ScenarioAllocationUpdate, ScenarioAllocation,
                   {"engineer_id", "percent_allocation", "capacity_hours_per_week"}),
    "availability": (ScenarioAvailabilityUpdate, ScenarioAvailability,
                     {"start_date", "end_date", "capacity_factor"}),
}


@pytest.mark.parametrize("route", ROUTES)
def test_the_refused_fields_are_the_rows_required_columns(route: str) -> None:
    body, row, required = ROUTES[route]
    columns = inspect(row).columns
    assert {f for f in body.model_fields if not columns[f].nullable} == required


async def _rows(client: Any, session: Any) -> tuple[dict[str, str], dict[str, tuple[str, Any]]]:
    """One row per PATCH route: its path and its model."""
    world = await _world(client, session)
    headers, scenario = world["headers"], world["mine"]

    async def made(kind: str, body: dict[str, Any]) -> int:
        resp = await client.post(f"{API}/scenarios/{scenario}/{kind}", headers=headers, json=body)
        assert resp.status_code == 201, resp.text
        return int(resp.json()["id"])

    milestone = await made("milestones", {"project_id": world["one"], "name": "Beta",
                                          "description": "d", "target_date": "2026-03-01"})
    allocation = await made("allocations", {
        "engineer_id": world["engineer"], "project_id": world["one"],
        "start_date": "2026-03-01", "end_date": "2026-03-31"})
    availability = await made("availability", {
        "engineer_id": world["engineer"], "start_date": "2026-03-01", "end_date": "2026-03-05",
        "note": "off"})
    task = world["mine_tasks"]["B"]
    paths = {
        "scenario": f"{API}/scenarios/{scenario}",
        "project": f"{API}/scenarios/{scenario}/projects/{world['one']}",
        "task": f"{API}/scenario-tasks/{task}",
        "milestone": f"{API}/scenario-milestones/{milestone}",
        "allocation": f"{API}/scenario-allocations/{allocation}",
        "availability": f"{API}/scenario-availability/{availability}",
    }
    return headers, {route: (path, ROUTES[route][1]) for route, path in paths.items()}


async def _stored(session: Any, rows: dict[str, tuple[str, Any]]) -> dict[str, list[Any]]:
    await session.commit()  # a fresh snapshot: MySQL and MariaDB keep the first read's
    session.expire_all()
    out: dict[str, list[Any]] = {}
    for route, (_, model) in rows.items():
        found = (await session.execute(select(model).order_by(col(model.id)))).scalars().all()
        out[route] = [row.model_dump(exclude={"updated_at"}) for row in found]
    return out


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "route,field", [(route, field) for route, (_, _, fields) in ROUTES.items()
                    for field in sorted(fields)])
async def test_a_null_on_a_required_value_is_refused_and_nothing_is_written(
    client: Any, db_session: Any, route: str, field: str
) -> None:
    headers, rows = await _rows(client, db_session)
    before = await _stored(db_session, rows)

    resp = await client.patch(rows[route][0], headers=headers, json={field: None})

    assert resp.status_code == 422, f"{resp.status_code} {resp.text}"
    detail = resp.json()["detail"]
    assert (detail["code"], detail["field"]) == ("null_not_allowed", field), resp.text
    assert await _stored(db_session, rows) == before


@pytest.mark.asyncio
async def test_a_null_on_a_value_that_may_be_empty_clears_it(
    client: Any, db_session: Any
) -> None:
    headers, rows = await _rows(client, db_session)

    for route, (path, _) in rows.items():
        body, _row, required = ROUTES[route]
        cleared = {field: None for field in body.model_fields if field not in required}
        resp = await client.patch(path, headers=headers, json=cleared)
        assert resp.status_code == 200, f"{route}: {resp.status_code} {resp.text}"
        assert {f: resp.json()[f] for f in cleared} == cleared
