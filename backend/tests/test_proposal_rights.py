"""Applying a proposal needs what the direct route needs, for every change a proposal can carry.

The table asks both ways for each entity, action and field: the item applied from a proposal, and
the same write sent to its own route. Whoever one of them refuses (403), the other refuses. A new
entity, action or field has no row here and fails the first test, so it can't slip past the check.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from sqlmodel import select

from app.models.architecture import ArchitectureComponent
from app.models.base import DocScope, OutcomeScope, ProposalScope, RiskScope
from app.models.doc import DocReference
from app.models.outcome import Outcome
from app.models.project import Blocker, Initiative, Project, Task
from app.models.proposal import Proposal, ProposalItem
from app.models.risk_register import RiskItem
from app.models.spec import Spec
from app.models.sprint import Sprint
from app.services import proposal_rights
from app.services import proposals as svc
from tests.test_project_owner_plans import API, World
from tests.test_project_owner_plans import w as w

Payload = dict[str, Any]
Direct = Callable[[World, Payload], tuple[str, str, Any]]


class Row:
    """One entity x action: the payload every probe starts from, a value for each other field it
    may carry, its target (an update's), and the route that makes the same write."""

    def __init__(self, base: Callable[[World, int], Payload], fields: Payload, direct: Direct,
                 target: str | None = None, routes: dict[str, Direct] | None = None) -> None:
        self.base, self.fields, self.direct = base, fields, direct
        self.target, self.routes = target, routes or {}


def _post(path: str) -> Direct:
    return lambda w, p: ("post", path, p)


def _patch(path: str, target: str) -> Direct:
    return lambda w, p: ("patch", f"{path}/{w[target]}", p)


def _milestone_patch(w: World, p: Payload) -> tuple[str, str, Any]:
    """No route edits a milestone: who may make or delete one is who may change one."""
    return "post", "/milestones", {"project_id": w["project"], "name": "M", **p}


ESTIMATES = {"estimate_optimistic": 1, "estimate_likely": 2, "estimate_pessimistic": 3}
TASK = {"description": "D", "start": "2026-01-05", "duration": 2,
        "constraint_start": "2026-01-05", "deadline": "2026-02-02", "tags": ["x"],
        "story_points": 3, "assignee_engineer_id": "@engineer", "parent_id": "@b",
        "spec_id": "@spec", **ESTIMATES}
RISK = {"description": "D", "category": "technical", "probability": "high", "impact": "high",
        "status": "mitigating", "owner_engineer_id": "@engineer", "mitigation": "M",
        "contingency": "C", "target_resolution_date": "2026-02-02"}
OUTCOME = {"metric": "M", "unit": "%", "baseline_value": 1, "target_value": 2,
           "current_value": 1, "status": "validated", "target_date": "2026-02-02",
           "owner_engineer_id": "@engineer", "check_at": "2026-02-02"}
FEATURE = {"idea": "I", "for_whom": "F", "why_now": "W", "size": "s",
           "owner_engineer_id": "@engineer", "outcome_id": "@outcome", "no_outcome": True,
           "source_kind": "slack", "source_label": "L", "source_url": "https://example.com/t"}
PROFILE = {"stages": {"build": "heavy"}, "kits": [], "skip": [], "lead": None,
           "minimum": "light", "required": [], "verify_on": None, "note": "N"}


ROWS: dict[tuple[str, str], Row] = {
    ("task", "create"): Row(
        lambda w, n: {"project_id": w["project"], "name": f"T{n}"},
        {"type": "task", "status": "To Do", **TASK}, _post("/tasks")),
    ("task", "update"): Row(
        lambda w, n: {"name": f"T{n}"}, {"percent_complete": 10, "status": "Done",
                                          "sprint_id": "@sprint", **TASK},
        _patch("/tasks", "a"), "a", {
            "status": lambda w, p: ("post", f"/tasks/{w['a']}/move",
                                    {"to_status": p["status"]}),
            "sprint_id": lambda w, p: ("post", f"/sprints/{p['sprint_id']}/tasks",
                                       {"task_ids": [w["a"]]}),
        }),
    ("dependency", "create"): Row(
        lambda w, n: {"predecessor_id": w["c"], "successor_id": w["a"]},
        {"type": "SS", "lag": 1}, _post("/dependencies")),
    ("milestone", "create"): Row(
        lambda w, n: {"project_id": w["project"], "name": f"M{n}"},
        {"description": "D", "target_date": "2026-02-02", "status": "planned"},
        _post("/milestones")),
    ("milestone", "update"): Row(
        lambda w, n: {"name": f"M{n}"},
        {"description": "D", "target_date": "2026-02-02", "status": "hit"}, _milestone_patch,
        "milestone"),
    ("blocker", "create"): Row(
        lambda w, n: {"task_id": w["a"], "reason": f"R{n}"},
        {"category": "external", "severity": "high", "owner_engineer_id": "@engineer",
         "needed_by": "2026-02-02", "blocking_task_id": "@b",
         "raised_by_engineer_id": "@engineer"},
        lambda w, p: ("post", f"/tasks/{p['task_id']}/blockers", p)),
    ("blocker", "resolve"): Row(
        lambda w, n: {}, {},
        lambda w, p: ("patch", f"/blockers/{w['blocker']}", {"resolved": True}), "blocker"),
    ("risk", "create"): Row(
        lambda w, n: {"scope_level": "project", "scope_id": w["project"], "title": f"R{n}"},
        RISK, _post("/risks")),
    ("risk", "update"): Row(lambda w, n: {"title": f"R{n}"}, RISK, _patch("/risks", "risk"),
                            "risk"),
    ("outcome", "create"): Row(
        lambda w, n: {"scope_level": "project", "scope_id": w["project"], "statement": f"O{n}"},
        OUTCOME, _post("/outcomes")),
    ("outcome", "update"): Row(lambda w, n: {"statement": f"O{n}"}, OUTCOME,
                               _patch("/outcomes", "outcome"), "outcome"),
    ("decision", "create"): Row(
        lambda w, n: {"project_id": w["project"], "title": f"D{n}"},
        {"context": "C", "decision": "D", "consequences": "C", "alternatives": ["A"],
         "reversibility": "one_way", "decide_by": "2026-02-02",
         "rfc_url": "https://example.com/r", "decision_owner_id": "@engineer",
         "proposed_by_id": "@engineer"}, _post("/architecture/adrs")),
    ("doc_reference", "create"): Row(
        lambda w, n: {"scope_level": "project", "scope_id": w["project"], "kind": "design",
                      "url": f"https://example.com/doc-{n}"},
        {"title": "T", "owner_engineer_id": "@engineer", "visibility": "org"}, _post("/docs")),
    ("doc_link", "create"): Row(
        lambda w, n: {"doc_id": w["project_doc"], "entity_type": "spec", "entity_id": w["spec"]},
        {"relation": "reference"},
        lambda w, p: ("post", f"/docs/{p['doc_id']}/links",
                      {k: v for k, v in p.items() if k != "doc_id"})),
    ("rule", "create"): Row(
        lambda w, n: {"scope_level": "project", "scope_id": w["project"], "key": f"k{n}",
                      "title": "T"},
        {"body": "B", "kind": "attestation", "enforcement": "block", "roles": ["reviewer"],
         "tags": ["x"], "paths": ["src/**"]},
        lambda w, p: ("post", "/rules", {
            **{k: v for k, v in p.items() if k not in ("tags", "paths")},
            "selector": {"tags": p.get("tags", []), "paths": p.get("paths", [])}})),
    ("dev_profile", "update"): Row(
        lambda w, n: {"scope_level": "project", "scope_id": w["project"], "effort": "medium"},
        PROFILE, lambda w, p: ("put", f"/projects/{w['project']}/dev-profile", {
            k: v for k, v in p.items() if not k.startswith("scope_")}), "project"),
    ("feature", "create"): Row(
        lambda w, n: {"project_id": w["project"], "title": f"F{n}"}, FEATURE,
        lambda w, p: ("post", f"/projects/{w['project']}/features",
                      {k: v for k, v in p.items() if k != "project_id"})),
    ("feature", "update"): Row(
        lambda w, n: {"title": f"F{n}"}, FEATURE,
        lambda w, p: ("patch", "/lifecycle/features/P-F1", p), "feature"),
    ("code_binding", "create"): Row(
        lambda w, n: {"component_id": w["component"], "path_glob": f"src/{n}/**",
                      "repo": "acme/shop"},
        {"connection_id": None, "module_prefix": "app"}, _post("/architecture/code-bindings")),
}


@pytest.fixture
async def world(w: World, db_session: Any) -> World:
    """The owner's world, with one of each record an update names."""
    for key, row in (
        ("c", Task(project_id=w["project"], name="c", status="To Do", status_category="todo")),
        ("blocker", Blocker(task_id=w["a"], reason="B")),
        ("risk", RiskItem(scope_level=RiskScope.project, scope_id=w["project"], title="R")),
        ("outcome", Outcome(scope_level=OutcomeScope.project, scope_id=w["project"],
                            statement="O")),
        ("foreign_doc", DocReference(scope_level=DocScope.project, scope_id=w["other"],
                                     kind="design", title="Theirs",
                                     url="https://example.com/theirs")),
    ):
        db_session.add(row)
        await db_session.flush()
        w.ids[key] = int(row.id)
    await db_session.commit()
    return w


def test_every_change_a_proposal_can_carry_has_a_row_and_a_need() -> None:
    allowed = {(e.value, a.value): fields for (e, a), fields in svc._ALLOWED_FIELDS.items()}
    assert allowed.keys() == ROWS.keys()
    assert svc._ALLOWED_FIELDS.keys() == proposal_rights.NEEDS.keys()
    w = World()
    w.ids = dict.fromkeys(("project", "a", "b", "c", "project_doc", "spec", "component"), 1)
    for key, row in ROWS.items():
        assert set(row.base(w, 0)) | set(row.fields) == set(allowed[key]), key


async def _apply(client: Any, db: Any, w: World, who: str, item: Payload,
                 scope: tuple[ProposalScope, int] | None = None) -> Any:
    level, scope_id = scope or (ProposalScope.project, w["project"])
    proposal = Proposal(title="P", scope_level=level, scope_id=scope_id)
    db.add(proposal)
    await db.flush()
    made = proposal.id
    db.add(ProposalItem(proposal_id=made, **item))
    await db.commit()
    return await client.post(f"{API}/proposals/{made}/apply", headers=w.h(who))


async def _both(client: Any, db: Any, w: World, who: str, key: tuple[str, str],
                payload: Payload, field: str | None = None,
                scope: tuple[ProposalScope, int] | None = None) -> tuple[Any, Any]:
    row = ROWS[key]
    applied = await _apply(client, db, w, who, {
        "entity_type": key[0], "action": key[1], "payload": payload,
        "entity_id": w[row.target] if row.target else None}, scope)
    method, path, body = row.routes.get(field or "", row.direct)(w, payload)
    direct = await getattr(client, method)(API + path, json=body, headers=w.h(who))
    return applied, direct


@pytest.mark.asyncio
@pytest.mark.parametrize("key", ROWS, ids=lambda k: ".".join(k))
async def test_applying_a_change_needs_what_its_own_route_needs(
    client: Any, world: World, db_session: Any, key: tuple[str, str]
) -> None:
    row, n = ROWS[key], 0
    for field in (None, *row.fields):
        for who in ("owner", "lead"):
            n += 1
            payload = row.base(world, n)
            if field is not None:
                value = row.fields[field]
                payload[field] = value if not str(value).startswith("@") else (
                    world.engineer["engineer"] if value == "@engineer" else world[value[1:]])
            applied, direct = await _both(client, db_session, world, who, key, payload, field)
            said = (field, who, applied.status_code, applied.text[:300], direct.status_code,
                    direct.text[:300])
            assert applied.status_code in (200, 403), said
            assert direct.status_code < 300 or direct.status_code in (403, 409), said
            assert (applied.status_code == 403) == (direct.status_code == 403), said


@pytest.mark.asyncio
@pytest.mark.parametrize("key", ROWS, ids=lambda k: ".".join(k))
async def test_an_initiatives_proposal_reaches_no_project_the_planner_may_not_plan(
    client: Any, world: World, db_session: Any, key: tuple[str, str]
) -> None:
    """An initiative nobody governs is any planner's to edit; a project in it that has an owner
    is not."""
    opened = Initiative(key="OPEN", name="Open")
    db_session.add(opened)
    await db_session.flush()
    scope = (ProposalScope.initiative, int(opened.id or 0))
    project = await db_session.get(Project, world["project"])
    project.initiative_id = opened.id
    await db_session.commit()
    applied, direct = await _both(client, db_session, world, "architect", key,
                                  ROWS[key].base(world, 1), scope=scope)
    assert (applied.status_code == 403) == (direct.status_code == 403), (
        applied.status_code, applied.text, direct.status_code, direct.text)


@pytest.mark.asyncio
async def test_the_refusal_names_each_change_that_takes_the_role(
    client: Any, world: World, db_session: Any
) -> None:
    proposal = await db_session.get(Proposal, world["proposal"])
    items = [
        ("risk", "create", None, {"title": "R", "scope_level": "project",
                                  "scope_id": world["project"]}),
        ("outcome", "update", world["outcome"], {"status": "validated"}),
        ("code_binding", "create", None, {"component_id": world["component"],
                                          "path_glob": "src/**", "repo": "acme/shop"}),
        ("blocker", "resolve", world["blocker"], {}),
    ]
    for order, (entity, action, entity_id, payload) in enumerate(items, start=1):
        db_session.add(ProposalItem(proposal_id=proposal.id, sort_order=order, entity_type=entity,
                                    action=action, entity_id=entity_id, payload=payload,
                                    before={"statement": "O"} if entity == "outcome" else None))
    await db_session.commit()
    url = f"{API}/proposals/{proposal.id}"
    held = (await client.get(url, headers=world.h("owner"))).json()["held_items"]
    assert [(h["title"], h["what"]) for h in held] == [
        ("R", "a risk"), ("O", "an outcome"), ("src/**", "where a component lives in code")]
    assert (await client.get(url, headers=world.h("lead"))).json()["held_items"] == []
    refused = await client.post(f"{url}/apply", headers=world.h("owner"))
    assert refused.status_code == 403
    assert refused.json()["detail"]["code"] == "planner_role_needed"
    for h in held:
        assert f"“{h['title']}” ({h['what']})" in refused.json()["detail"]["message"]
    await client.patch(f"{url}/items", json={"excluded": True,
                                             "item_ids": [h["item_id"] for h in held]},
                       headers=world.h("owner"))
    assert (await client.post(f"{url}/apply", headers=world.h("owner"))).status_code == 200


@pytest.mark.asyncio
async def test_a_doc_filed_under_another_project_is_linked_by_who_may_change_it(
    client: Any, world: World, db_session: Any
) -> None:
    base = {"entity_type": "spec", "entity_id": world["spec"]}
    for who, code in (("owner", 403), ("lead", 200)):
        applied, direct = await _both(client, db_session, world, who, ("doc_link", "create"),
                                      {**base, "doc_id": world["foreign_doc"]})
        assert applied.status_code == code, applied.text
        assert (direct.status_code == 403) == (code == 403)
    # staging the same document first and linking the handle is the same link
    proposal = Proposal(title="P", scope_level=ProposalScope.project, scope_id=world["project"])
    db_session.add(proposal)
    await db_session.flush()
    db_session.add_all([
        ProposalItem(proposal_id=proposal.id, sort_order=0, entity_type="doc_reference",
                     action="create", ref="d", payload={
                         "scope_level": "project", "scope_id": world["project"],
                         "kind": "design", "url": "https://example.com/theirs"}),
        ProposalItem(proposal_id=proposal.id, sort_order=1, entity_type="doc_link",
                     action="create", payload={**base, "doc_ref": "d"}),
    ])
    await db_session.commit()
    refused = await client.post(f"{API}/proposals/{proposal.id}/apply",
                                headers=world.h("owner"))
    assert refused.status_code == 403
    assert refused.json()["detail"]["message"].startswith("Item 2: ")


@pytest.mark.asyncio
async def test_a_sprint_is_changed_by_who_may_plan_it(
    client: Any, world: World, db_session: Any
) -> None:
    """Taking a task out of its sprint is that sprint's planners' too."""
    sprint = await db_session.get(Sprint, world["sprint"])
    task = await db_session.get(Task, world["a"])
    task.sprint_id = sprint.id
    project = await db_session.get(Project, world["project"])
    project.initiative_id, project.owner_engineer_id = None, world.engineer["architect"]
    await db_session.commit()
    item = {"entity_type": "task", "action": "update", "entity_id": world["a"],
            "payload": {"sprint_id": None}}
    refused = await _apply(client, db_session, world, "architect", item)
    assert refused.status_code == 403, refused.text
    assert refused.json()["detail"]["code"] == "not_team_planner"


# --- ids of other projects ----------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("who", ["owner", "lead"])
@pytest.mark.parametrize("action", ["create", "update"])
async def test_a_task_change_names_no_other_projects_spec(
    client: Any, world: World, db_session: Any, who: str, action: str
) -> None:
    make = action == "create"
    base = {"project_id": world["project"], "name": "T"} if make else {}
    item = {"entity_type": "task", "action": action,
            "entity_id": None if make else world["a"]}
    for spec_id, words in ((world["foreign_spec"], "outside this proposal's scope"),
                           (99999, "not found")):
        payload = {**base, "spec_id": spec_id}
        staged = await client.post(f"{API}/proposals", headers=world.h("engineer", "agent"), json={
            "title": "T", "scope_level": "project", "scope_id": world["project"],
            "items": [{**item, "payload": payload}]})
        assert staged.status_code == 422, staged.text
        assert staged.json()["detail"]["code"] == "invalid_spec"
        assert words in staged.json()["detail"]["message"]
        # one stored before this check is refused at apply, and nothing is written
        applied = await _apply(client, db_session, world, who, {**item, "payload": payload})
        assert applied.status_code == 422, applied.text
    named = (await db_session.execute(select(Task.id).where(
        Task.spec_id == world["foreign_spec"]))).scalars().all()
    assert named == []


@pytest.mark.asyncio
async def test_a_spec_a_task_has_already_is_not_judged_again(
    client: Any, world: World, db_session: Any
) -> None:
    task = await db_session.get(Task, world["a"])
    task.spec_id = world["foreign_spec"]
    await db_session.commit()
    applied = await _apply(client, db_session, world, "lead", {
        "entity_type": "task", "action": "update", "entity_id": world["a"],
        "payload": {"spec_id": world["foreign_spec"], "name": "New"}})
    assert applied.status_code == 200, applied.text


@pytest.mark.asyncio
async def test_revising_a_proposal_names_no_other_projects_spec(client: Any, world: World
                                                                ) -> None:
    resp = await client.post(
        f"{API}/proposals/{world['proposal']}/revise", headers=world.h("lead"), json={
            "update_items": [{"item_id": world["proposal_item"],
                              "payload": {"spec_id": world["foreign_spec"]}}]})
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "invalid_spec"


@pytest.mark.asyncio
async def test_no_change_reaches_another_projects_records(
    client: Any, world: World, db_session: Any
) -> None:
    """Every other id a change may name: its scope, its target or its links."""
    db = db_session
    milestone_of = {"project_id": world["other"], "name": "M"}
    component = ArchitectureComponent(project_id=world["other"], name="Theirs")
    foreign_outcome = Outcome(scope_level=OutcomeScope.project, scope_id=world["other"],
                              statement="Theirs")
    db.add_all([component, foreign_outcome])
    await db.commit()
    assert await db.get(Spec, world["foreign_spec"]) is not None
    cases: list[tuple[str, str, int | None, Payload]] = [
        ("task", "create", None, {"project_id": world["other"], "name": "T"}),
        ("task", "update", world["foreign"], {"name": "T"}),
        ("task", "update", world["a"], {"parent_id": world["foreign"]}),
        ("dependency", "create", None, {"predecessor_id": world["foreign"],
                                        "successor_id": world["a"]}),
        ("milestone", "create", None, milestone_of),
        ("blocker", "create", None, {"task_id": world["foreign"], "reason": "R"}),
        ("blocker", "create", None, {"task_id": world["a"], "reason": "R",
                                     "blocking_task_id": 99999}),
        ("risk", "create", None, {"scope_level": "project", "scope_id": world["other"],
                                  "title": "R"}),
        ("decision", "create", None, {"project_id": world["other"], "title": "D"}),
        ("feature", "update", world["feature"], {"outcome_id": foreign_outcome.id}),
        ("doc_link", "create", None, {"doc_id": world["project_doc"], "entity_type": "spec",
                                      "entity_id": world["foreign_spec"]}),
        ("code_binding", "create", None, {"component_id": component.id, "path_glob": "src/**",
                                          "repo": "acme/shop"}),
    ]
    for entity, action, entity_id, payload in cases:
        applied = await _apply(client, db, world, "lead", {
            "entity_type": entity, "action": action, "entity_id": entity_id,
            "payload": payload})
        assert applied.status_code in (400, 422), (entity, action, payload, applied.text)
