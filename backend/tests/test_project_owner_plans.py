"""A project's owner plans their own project whatever their role, except a viewer (gap G-06).

The matrix asks every granted and every withheld route as each role x seat. A seat other than the
project's owner gives an engineer nothing, a viewer never plans, and what a planner's role alone
opens (policies, workflow, tracking, rules, decisions' status, the project itself and everything
above it) stays closed to an owner without that role. Then: who can make an owner, and that the
three ways of asking who plans agree."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from sqlmodel import col, select

from app.core.security import create_access_token
from app.models.architecture import ArchitectureComponent, ArchitectureDecision
from app.models.base import (
    ADRStatus,
    DocReviewStatus,
    DocScope,
    LeadRole,
    ProposalAction,
    ProposalEntity,
    ProposalScope,
    TeamRole,
    UserRole,
)
from app.models.doc import DocReference
from app.models.draft import DraftDependency, DraftPlan, DraftTask
from app.models.gate import Gate
from app.models.leadership import InitiativeLead
from app.models.learning import SuiteLink
from app.models.lifecycle import ProductFeature
from app.models.org import Team, TeamMember
from app.models.project import Dependency, Initiative, Milestone, Project, Task
from app.models.proposal import Proposal, ProposalItem
from app.models.spec import Spec, SpecCriterion, SpecStory
from app.models.sprint import Sprint
from app.models.team import Engineer
from app.models.user import User
from app.services import access

API = "/api/v1"

# name -> (role, seat on the project under test)
PEOPLE: dict[str, tuple[UserRole, str | None]] = {
    "admin": (UserRole.admin, None),
    "owner": (UserRole.engineer, "owner"),
    "lead": (UserRole.architect, "lead"),
    "director": (UserRole.engineering_manager, "director"),
    "manager": (UserRole.engineering_manager, "manager"),
    "architect": (UserRole.architect, None),
    "engineer": (UserRole.engineer, None),
    "engineer_lead": (UserRole.engineer, "lead"),
    "engineer_director": (UserRole.engineer, "director"),
    "other_owner": (UserRole.engineer, None),  # owns another project of the initiative
    "viewer": (UserRole.viewer, "lead"),
    "viewer_owner": (UserRole.viewer, None),  # owns a project of their own
}
PLAN = {"admin", "owner", "lead", "director"}
GOVERN = {"admin", "lead", "director"}


class World:
    def __init__(self) -> None:
        self.user: dict[str, User] = {}
        self.engineer: dict[str, int] = {}
        self.ids: dict[str, int] = {}

    def h(self, name: str, scope: str = "full") -> dict[str, str]:
        token = create_access_token(self.user[name].email, scope=scope)
        return {"Authorization": f"Bearer {token}"}

    def __getitem__(self, key: str) -> int:
        return self.ids[key]


@pytest.fixture
async def w(db_session: Any) -> World:
    db, world = db_session, World()

    async def add(key: str, row: Any) -> int:
        db.add(row)
        await db.flush()
        world.ids[key] = int(row.id)
        return int(row.id)

    for name, (role, _) in PEOPLE.items():
        user = User(email=f"{name}@example.com", full_name=name.replace("_", " ").title(),
                    role=role, hashed_password="x")
        db.add(user)
        await db.flush()
        world.user[name] = user
        engineer = Engineer(name=user.full_name or name, user_id=user.id)
        db.add(engineer)
        await db.flush()
        world.engineer[name] = int(engineer.id or 0)
    team = await add("team", Team(key="T", name="Team"))
    initiative = await add("initiative", Initiative(key="I", name="Initiative", team_id=team))
    for name, (_, seat) in PEOPLE.items():
        if seat == "lead":
            db.add(InitiativeLead(initiative_id=initiative, engineer_id=world.engineer[name],
                                  lead_role=LeadRole.technical))
        elif seat in ("director", "manager"):
            db.add(TeamMember(team_id=team, engineer_id=world.engineer[name],
                              role=TeamRole(seat)))
    p = await add("project", Project(key="P", name="Mine", initiative_id=initiative,
                                     owner_engineer_id=world.engineer["owner"]))
    q = await add("other", Project(key="Q", name="Theirs", initiative_id=initiative,
                                   owner_engineer_id=world.engineer["other_owner"]))
    await add("viewers", Project(key="V", name="Viewer's",
                                 owner_engineer_id=world.engineer["viewer_owner"]))
    await add("ungoverned", Project(key="U", name="Nobody's"))

    async def task(at: str, project: int, **fields: Any) -> int:
        return await add(at, Task(project_id=project, name=at, status="To Do",
                                   status_category="todo", **fields))

    a, b = await task("a", p, key="P-1"), await task("b", p, key="P-2")
    foreign = await task("foreign", q, key="Q-1")
    await add("milestone", Milestone(project_id=p, name="M"))
    await add("dependency", Dependency(predecessor_id=a, successor_id=b))
    await add("cross_dependency", Dependency(predecessor_id=b, successor_id=foreign))
    spec = await add("spec", Spec(project_id=p, title="S", problem="Why"))
    story = await add("story", SpecStory(spec_id=spec, ref="S-1", title="Story"))
    await add("criterion", SpecCriterion(spec_id=spec, story_id=story, text="C", ref="AC-1.1"))
    await add("foreign_spec", Spec(project_id=q, title="Theirs", problem="Why"))
    plan = await add("plan", DraftPlan(project_id=p, title="D"))
    d1 = await add("draft_task", DraftTask(plan_id=plan, name="One"))
    d2 = await add("draft_task2", DraftTask(plan_id=plan, name="Two"))
    d3 = await add("draft_task3", DraftTask(plan_id=plan, name="Three"))
    assert d3
    await add("draft_dependency", DraftDependency(plan_id=plan, predecessor_id=d1,
                                                  successor_id=d2))
    await add("feature", ProductFeature(project_id=p, key="P-F1", number=1, title="F",
                                        idea="An idea"))
    await add("adr", ArchitectureDecision(project_id=p, title="A", number=1,
                                          status=ADRStatus.proposed))
    await add("component", ArchitectureComponent(project_id=p, name="C"))
    await add("gate", Gate(task_id=a, project_id=p, kind="question", origin="agent", title="G",
                           allowed_decisions=["answered"], approvers="project_planners"))
    for key, level, scope in (("project_doc", DocScope.project, p), ("task_doc", DocScope.task, a),
                              ("initiative_doc", DocScope.initiative, initiative)):
        await add(key, DocReference(scope_level=level, scope_id=scope, kind="design", title=key,
                                    url=f"https://example.com/{key}",
                                    review_status=DocReviewStatus.in_review.value))
    await add("sprint", Sprint(team_id=team, name="Sprint"))

    async def proposal(key: str, level: ProposalScope, scope: int, **item: Any) -> int:
        made = await add(key, Proposal(title=key, scope_level=level, scope_id=scope))
        await add(f"{key}_item", ProposalItem(proposal_id=made, action="create", **item))
        return made

    await proposal("proposal", ProposalScope.project, p, entity_type="task",
                   payload={"project_id": p, "name": "Staged"})
    await proposal("rule_proposal", ProposalScope.project, p, entity_type="rule",
                   payload={"scope_level": "project", "scope_id": p, "key": "tests",
                            "title": "Run the tests"})
    await proposal("initiative_proposal", ProposalScope.initiative, initiative,
                   entity_type="task", payload={"project_id": p, "name": "Staged"})
    db.add(SuiteLink(mode="connected"))
    await db.commit()
    return world


Route = tuple[str, str, Callable[[World], str], Callable[[World], Any]]


def _none(_: World) -> None:
    return None


# What a person who may plan the project does there: the owner, whatever their role.
GRANTED: list[Route] = [
    ("task create", "post", lambda w: "/tasks",
     lambda w: {"project_id": w["project"], "name": "New"}),
    ("task edit", "patch", lambda w: f"/tasks/{w['a']}", lambda w: {"name": "Renamed"}),
    ("task delete", "delete", lambda w: f"/tasks/{w['a']}", _none),
    ("task move", "post", lambda w: f"/tasks/{w['a']}/move",
     lambda w: {"after_task_id": w["b"]}),
    ("milestone create", "post", lambda w: "/milestones",
     lambda w: {"project_id": w["project"], "name": "M2"}),
    ("milestone delete", "delete", lambda w: f"/milestones/{w['milestone']}", _none),
    ("replan", "post", lambda w: f"/projects/{w['project']}/replan", _none),
    ("baseline", "post", lambda w: f"/projects/{w['project']}/baseline", _none),
    ("dependency create", "post", lambda w: "/dependencies",
     lambda w: {"predecessor_id": w["b"], "successor_id": w["a"]}),
    ("dependency delete", "delete", lambda w: f"/dependencies/{w['dependency']}", _none),
    ("spec create", "post", lambda w: "/specs",
     lambda w: {"project_id": w["project"], "title": "S2", "problem": "Why"}),
    ("spec edit", "patch", lambda w: f"/specs/{w['spec']}", lambda w: {"title": "S1b"}),
    ("spec approve", "patch", lambda w: f"/specs/{w['spec']}", lambda w: {"status": "approved"}),
    ("spec delete", "delete", lambda w: f"/specs/{w['spec']}", _none),
    ("story create", "post", lambda w: f"/specs/{w['spec']}/stories",
     lambda w: {"title": "S", "task_id": w["a"]}),
    ("story edit", "patch", lambda w: f"/spec-stories/{w['story']}", lambda w: {"title": "S"}),
    ("story delete", "delete", lambda w: f"/spec-stories/{w['story']}", _none),
    ("criterion create", "post", lambda w: f"/specs/{w['spec']}/criteria",
     lambda w: {"text": "C2"}),
    ("criterion structure", "patch", lambda w: f"/criteria/{w['criterion']}",
     lambda w: {"priority": "should"}),
    ("criterion delete", "delete", lambda w: f"/criteria/{w['criterion']}", _none),
    ("draft plan create", "post", lambda w: f"/projects/{w['project']}/draft-plans",
     lambda w: {"title": "D2"}),
    ("draft plan edit", "patch", lambda w: f"/draft-plans/{w['plan']}",
     lambda w: {"title": "D"}),
    ("draft plan delete", "delete", lambda w: f"/draft-plans/{w['plan']}", _none),
    ("draft task create", "post", lambda w: f"/draft-plans/{w['plan']}/tasks",
     lambda w: {"name": "T"}),
    ("draft task edit", "patch", lambda w: f"/draft-tasks/{w['draft_task']}",
     lambda w: {"name": "T"}),
    ("draft task delete", "delete", lambda w: f"/draft-tasks/{w['draft_task']}", _none),
    ("draft dependency create", "post", lambda w: f"/draft-plans/{w['plan']}/dependencies",
     lambda w: {"predecessor_id": w["draft_task2"], "successor_id": w["draft_task3"]}),
    ("draft dependency delete", "delete",
     lambda w: f"/draft-dependencies/{w['draft_dependency']}", _none),
    ("finalise", "post", lambda w: f"/draft-plans/{w['plan']}/finalize", lambda w: {}),
    ("finalise with delegation", "post", lambda w: f"/draft-plans/{w['plan']}/finalize",
     lambda w: {"delegate": True, "open_intake": True}),
    ("delegate", "post", lambda w: f"/tasks/{w['a']}/delegation",
     lambda w: {"delegation": "agent"}),
    ("take over", "post", lambda w: f"/tasks/{w['a']}/take-over", _none),
    ("intake", "post", lambda w: f"/projects/{w['project']}/agent-intake",
     lambda w: {"state": "on"}),
    ("gate decide", "post", lambda w: f"/gates/{w['gate']}/decide",
     lambda w: {"decision": "answered", "note": "Yes"}),
    ("gate withdraw", "post", lambda w: f"/gates/{w['gate']}/cancel", _none),
    ("project profile and floor", "put", lambda w: f"/projects/{w['project']}/dev-profile",
     lambda w: {"effort": "medium", "minimum": "light"}),
    ("task profile and floor", "put", lambda w: f"/tasks/{w['a']}/dev-profile",
     lambda w: {"minimum": "light"}),
    ("repository map", "post", lambda w: f"/projects/{w['project']}/repositories",
     lambda w: {"repo": "acme/shop"}),
    ("feature edit", "patch", lambda w: "/lifecycle/features/P-F1", lambda w: {"title": "F2"}),
    ("feature abandon", "post", lambda w: "/lifecycle/features/P-F1/state",
     lambda w: {"action": "abandon", "reason": "No longer wanted"}),
    ("feature delete", "delete", lambda w: "/lifecycle/features/P-F1", _none),
    ("proposal item review", "patch",
     lambda w: f"/proposals/{w['proposal']}/items/{w['proposal_item']}",
     lambda w: {"excluded": False}),
    ("proposal bulk review", "patch", lambda w: f"/proposals/{w['proposal']}/items",
     lambda w: {"excluded": False}),
    ("proposal apply", "post", lambda w: f"/proposals/{w['proposal']}/apply", _none),
    ("proposal reject", "post", lambda w: f"/proposals/{w['proposal']}/reject", lambda w: {}),
    ("project doc approve", "post", lambda w: f"/docs/{w['project_doc']}/approve", lambda w: {}),
    ("task doc approve", "post", lambda w: f"/docs/{w['task_doc']}/approve", lambda w: {}),
    ("doc edit", "patch", lambda w: f"/docs/{w['project_doc']}", lambda w: {"title": "Doc"}),
    ("doc link", "post", lambda w: f"/docs/{w['project_doc']}/links",
     lambda w: {"entity_type": "spec", "entity_id": w["spec"]}),
]

# What takes a planner's role as well as the seat: an owner without it is refused. (Asked in this
# order as someone with both, so the project's delete is the last.)
WITHHELD: list[Route] = [
    ("gate reassign", "post", lambda w: f"/gates/{w['gate']}/reassign",
     lambda w: {"approver_engineer_ids": [w.engineer["owner"]]}),
    ("stage policy", "put", lambda w: f"/projects/{w['project']}/workflow/policy",
     lambda w: {"policies": {}}),
    ("template", "post", lambda w: f"/projects/{w['project']}/workflow/apply-template",
     lambda w: {"dry_run": True}),
    ("workflow", "put", lambda w: f"/projects/{w['project']}/workflow",
     lambda w: {"columns": [{"name": "To Do", "category": "todo"},
                            {"name": "Done", "category": "done"}]}),
    ("workflow reset", "delete", lambda w: f"/projects/{w['project']}/workflow", _none),
    ("project rule", "post", lambda w: "/rules",
     lambda w: {"scope_level": "project", "scope_id": w["project"], "key": "k", "title": "K"}),
    ("rule by proposal", "post", lambda w: f"/proposals/{w['rule_proposal']}/apply", _none),
    ("tracking", "put", lambda w: f"/projects/{w['project']}/tracking", lambda w: {}),
    ("tracking switch", "post", lambda w: f"/projects/{w['project']}/tracking/switch",
     lambda w: {"to_mode": "native"}),
    ("tracking publish", "post", lambda w: f"/projects/{w['project']}/tracking/publish", _none),
    ("tracker link", "post", lambda w: "/tracker-links",
     lambda w: {"target_type": "project", "target_id": w["project"], "connection_id": 1,
                "root_key": "X-1"}),
    ("decision status", "patch", lambda w: f"/architecture/adrs/{w['adr']}",
     lambda w: {"status": "accepted"}),
    ("project owner", "patch", lambda w: f"/projects/{w['project']}",
     lambda w: {"owner_engineer_id": w.engineer["lead"]}),
    ("project edit", "patch", lambda w: f"/projects/{w['project']}", lambda w: {"name": "N"}),
    ("initiative edit", "patch", lambda w: f"/initiatives/{w['initiative']}",
     lambda w: {"name": "N"}),
    ("initiative owners", "put", lambda w: f"/initiatives/{w['initiative']}/leads",
     lambda w: [{"engineer_id": w.engineer["lead"], "lead_role": "technical"}]),
    ("initiative proposal item", "patch",
     lambda w: f"/proposals/{w['initiative_proposal']}/items/{w['initiative_proposal_item']}",
     lambda w: {"excluded": True}),
    ("initiative proposal bulk", "patch", lambda w: f"/proposals/{w['initiative_proposal']}/items",
     lambda w: {"excluded": True}),
    ("initiative proposal apply", "post",
     lambda w: f"/proposals/{w['initiative_proposal']}/apply", _none),
    ("initiative proposal reject", "post",
     lambda w: f"/proposals/{w['initiative_proposal']}/reject", lambda w: {}),
    ("initiative doc approve", "post", lambda w: f"/docs/{w['initiative_doc']}/approve",
     lambda w: {}),
    ("scenario create", "post", lambda w: f"/initiatives/{w['initiative']}/scenarios",
     lambda w: {"title": "What if"}),
    ("project delete", "delete", lambda w: f"/projects/{w['project']}", _none),
]

# A planner's role opens these whatever the seat (as before), an engineer's never.
ROLE_ONLY: list[Route] = [
    ("component", "post", lambda w: "/architecture/components",
     lambda w: {"project_id": w["project"], "name": "C2"}),
    ("risk", "post", lambda w: "/risks",
     lambda w: {"scope_level": "project", "scope_id": w["project"], "title": "R"}),
    ("outcome", "post", lambda w: "/outcomes",
     lambda w: {"scope_level": "project", "scope_id": w["project"], "statement": "O"}),
    ("tracking sync", "post", lambda w: f"/projects/{w['project']}/tracking/sync", _none),
    ("retro", "post", lambda w: f"/projects/{w['project']}/retrospectives",
     lambda w: {"title": "R"}),
    ("activity", "post", lambda w: f"/projects/{w['project']}/activity",
     lambda w: {"kind": "deploy", "summary": "Deployed"}),
    ("sprint edit", "patch", lambda w: f"/sprints/{w['sprint']}", lambda w: {"name": "N"}),
    ("allocation", "post", lambda w: "/team/allocations",
     lambda w: {"engineer_id": w.engineer["owner"], "project_id": w["project"]}),
    ("engineer edit", "patch", lambda w: f"/team/engineers/{w.engineer['owner']}",
     lambda w: {"title": "T"}),
]


async def _ask(client: Any, w: World, route: Route, name: str) -> Any:
    _, method, path, body = route
    kwargs: dict[str, Any] = {"headers": w.h(name)}
    if body(w) is not None:
        kwargs["json"] = body(w)
    return await getattr(client, method)(API + path(w), **kwargs)


@pytest.mark.asyncio
@pytest.mark.parametrize("route", GRANTED, ids=[r[0] for r in GRANTED])
async def test_the_owner_plans_their_project(client: Any, w: World, route: Route) -> None:
    resp = await _ask(client, w, route, "owner")
    assert resp.status_code < 300, resp.text


async def _refused(client: Any, w: World, routes: list[Route], names: set[str]) -> None:
    """Every one of `routes` refuses every one of `names` (a refusal changes nothing, so one
    world serves them all)."""
    for route in routes:
        for name in names:
            resp = await _ask(client, w, route, name)
            assert resp.status_code == 403, (route[0], name, resp.status_code, resp.text)


async def _let_in(client: Any, w: World, routes: list[Route], name: str) -> None:
    """Not one of `routes` refuses `name`, whatever the ones before it left there."""
    for route in routes:
        resp = await _ask(client, w, route, name)
        assert resp.status_code not in (403, 405), (route[0], name, resp.text)
        assert '"detail":"Not Found"' not in resp.text, route[0]  # the route exists


@pytest.mark.asyncio
async def test_nobody_else_gains_a_thing(client: Any, w: World) -> None:
    await _refused(client, w, GRANTED, PEOPLE.keys() - PLAN)


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["lead", "director", "admin"])
async def test_a_planners_role_keeps_what_it_had(client: Any, w: World, name: str) -> None:
    await _let_in(client, w, GRANTED, name)


@pytest.mark.asyncio
async def test_an_owner_without_a_planners_role_cannot_change_their_own_controls(
    client: Any, w: World
) -> None:
    await _refused(client, w, WITHHELD, PEOPLE.keys() - GOVERN)
    await _let_in(client, w, WITHHELD, "lead")


@pytest.mark.asyncio
async def test_what_a_role_alone_opens_stays_the_roles(client: Any, w: World) -> None:
    await _refused(client, w, ROLE_ONLY, {
        name for name, (role, _) in PEOPLE.items()
        if role in (UserRole.engineer, UserRole.viewer)})
    await _let_in(client, w, ROLE_ONLY, "lead")


@pytest.mark.asyncio
async def test_autonomy_is_a_policy_change_not_a_planning_one(client: Any, w: World) -> None:
    await client.put(f"{API}/projects/{w['project']}/workflow", headers=w.h("lead"),
                     json={"columns": [{"name": "To Do", "category": "todo"},
                                       {"name": "Build", "category": "in_progress"},
                                       {"name": "Done", "category": "done"}]})
    url = f"{API}/projects/{w['project']}/autonomy"
    change = {"checkpoint": "plan", "change_class": "tag:docs", "action": "add"}
    assert (await client.post(url, json=change, headers=w.h("owner"))).status_code == 403
    assert (await client.post(url, json=change, headers=w.h("lead"))).status_code != 403
    for path in ("autonomy", "workflow/policy"):
        read = await client.get(f"{API}/projects/{w['project']}/{path}", headers=w.h("owner"))
        assert read.json()["can_edit"] is False


@pytest.mark.asyncio
async def test_an_owner_reaches_no_other_project(client: Any, w: World) -> None:
    h = w.h("owner")

    async def post(path: str, body: dict[str, Any]) -> int:
        return (await client.post(API + path, json=body, headers=h)).status_code

    assert await post("/tasks", {"project_id": w["other"], "name": "T"}) == 403
    assert await post("/tasks", {"project_id": w["ungoverned"], "name": "T"}) == 403
    # both ends of a dependency, and the project of a task, a parent or a spec named
    assert await post("/dependencies", {"predecessor_id": w["a"],
                                        "successor_id": w["foreign"]}) == 403
    assert await post("/dependencies", {"predecessor_id": w["foreign"],
                                        "successor_id": w["a"]}) == 403
    assert (await client.delete(f"{API}/dependencies/{w['cross_dependency']}",
                                headers=h)).status_code == 403
    assert await post(f"/specs/{w['spec']}/stories",
                      {"title": "S", "task_id": w["foreign"]}) == 403
    assert (await client.patch(f"{API}/spec-stories/{w['story']}", json={"task_id": w["foreign"]},
                               headers=h)).status_code == 403
    for named in ({"parent_id": w["foreign"]}, {"spec_id": w["foreign_spec"]}):
        assert await post("/tasks", {"project_id": w["project"], "name": "T", **named}) == 403
        assert (await client.patch(f"{API}/tasks/{w['a']}", json=named, headers=h)
                ).status_code == 403


@pytest.mark.asyncio
async def test_an_owner_finalises_into_their_own_tracker_only(client: Any, w: World) -> None:
    """A connection the project is not bound to is another project's: naming it is a push into
    someone else's tracker, which a planner's role opens and a seat does not."""
    resp = await client.post(f"{API}/draft-plans/{w['plan']}/finalize",
                             json={"connection_id": 7}, headers=w.h("owner"))
    assert resp.status_code == 403
    resp = await client.post(f"{API}/draft-plans/{w['plan']}/finalize",
                             json={"connection_id": 7}, headers=w.h("lead"))
    assert resp.status_code == 400  # no such connection


@pytest.mark.asyncio
async def test_a_sprint_change_in_a_proposal_needs_the_role(client: Any, w: World,
                                                           db_session: Any) -> None:
    item = await db_session.get(ProposalItem, w["proposal_item"])
    item.payload = {"project_id": w["project"], "name": "Staged", "sprint_id": w["sprint"]}
    await db_session.commit()
    url = f"{API}/proposals/{w['proposal']}"
    resp = await client.post(f"{url}/apply", headers=w.h("owner"))
    assert resp.status_code == 403
    detail = resp.json()["detail"]
    assert detail["code"] == "planner_role_needed"
    # by its title and in the page's own word, and the page can say so before the click
    assert "“Staged” (a task's sprint). Exclude it to apply the rest" in detail["message"]
    held = (await client.get(url, headers=w.h("owner"))).json()["held_items"]
    assert held == [{"item_id": item.id, "title": "Staged", "what": "a task's sprint"}]
    # skipped, the rest is theirs to apply
    await client.patch(f"{url}/items", json={"excluded": True}, headers=w.h("owner"))
    assert (await client.post(f"{url}/apply", headers=w.h("owner"))).status_code != 403


@pytest.mark.asyncio
async def test_a_refused_apply_names_each_held_change(client: Any, w: World, db_session: Any
                                                      ) -> None:
    db_session.add_all([
        ProposalItem(proposal_id=w["proposal"], sort_order=5, entity_type=ProposalEntity.rule,
                     action=ProposalAction.create,
                     payload={"title": "Tests first", "body": "Write the test first."}),
        ProposalItem(proposal_id=w["proposal"], sort_order=6, entity_type=ProposalEntity.task,
                     action=ProposalAction.update, entity_id=w["a"], before={"name": "Now"},
                     payload={"name": "Later", "sprint_id": w["sprint"]}),
    ])
    await db_session.commit()
    resp = await client.post(f"{API}/proposals/{w['proposal']}/apply", headers=w.h("owner"))
    assert resp.status_code == 403
    message = resp.json()["detail"]["message"]
    assert "“Tests first” (a delivery rule), “Now” (a task's sprint). Exclude them" in message
    for name, titles in (("owner", ["Tests first", "Now"]), ("lead", [])):
        read = await client.get(f"{API}/proposals/{w['proposal']}", headers=w.h(name))
        assert [h["title"] for h in read.json()["held_items"]] == titles


@pytest.mark.asyncio
async def test_my_proposals_are_those_i_may_review(client: Any, w: World, db_session: Any
                                                   ) -> None:
    """`mine` lists what the review routes let the caller act on: a project's by who plans it,
    an initiative's by a planner who may edit it."""
    above = Proposal(scope_level=ProposalScope.initiative, scope_id=w["initiative"], title="Up")
    db_session.add(above)
    await db_session.commit()
    for name in PEOPLE:
        rows = (await client.get(f"{API}/proposals?status=open&mine=true", headers=w.h(name))
                ).json()
        may = {r["id"] for r in rows}
        assert (w["proposal"] in may) is (name in PLAN), name
        assert (above.id in may) is (name in GOVERN), name
        everyone = (await client.get(f"{API}/proposals", headers=w.h(name))).json()
        assert {w["proposal"], above.id} <= {r["id"] for r in everyone}


@pytest.mark.asyncio
async def test_the_author_of_a_doc_does_not_approve_it(client: Any, w: World, db_session: Any
                                                      ) -> None:
    doc = await db_session.get(DocReference, w["project_doc"])
    doc.created_by_user_id = w.user["engineer"].id
    await db_session.commit()
    url = f"{API}/docs/{w['project_doc']}"
    assert (await client.patch(url, json={"title": "Mine"}, headers=w.h("engineer"))
            ).status_code == 200
    for name, may in (("engineer", False), ("owner", True), ("viewer", False), ("lead", True)):
        shown = (await client.get(url, headers=w.h(name))).json()["can_approve"]
        assert shown is may, name
    assert (await client.post(f"{url}/approve", json={}, headers=w.h("engineer"))
            ).status_code == 403


@pytest.mark.asyncio
async def test_the_three_ways_of_asking_who_plans_agree(w: World, db_session: Any) -> None:
    legacy = User(email="legacy@example.com", full_name="Legacy", role=UserRole.member,
                  hashed_password="x")
    gone = User(email="gone@example.com", full_name="Gone", role=UserRole.architect,
                hashed_password="x", is_active=False)
    db_session.add_all([legacy, gone])
    await db_session.commit()
    projects = list((await db_session.execute(select(Project).order_by(col(Project.id))))
                    .scalars().all())
    users = list((await db_session.execute(select(User))).scalars().all())
    plannable = {u.id: await access.plannable_project_ids(db_session, u, projects) for u in users}
    for project in projects:
        listed = {u.id for u in await access.planners_of(db_session, project)}
        for user in users:
            can = await access.project_can_edit(db_session, user, project)
            assert can == (project.id in plannable[user.id]), (user.email, project.key)
            assert (can and user.is_active) == (user.id in listed), (user.email, project.key)
            if await access.project_can_govern(db_session, user, project):
                assert can and user.role not in (UserRole.engineer, UserRole.viewer)

    async def names(key: str) -> set[str]:
        project = await db_session.get(Project, w[key])
        return {u.email.split("@")[0] for u in await access.planners_of(db_session, project)}

    assert await names("project") == PLAN
    assert await names("viewers") == {"admin"}
    assert await names("ungoverned") == {"admin", "lead", "director", "manager", "architect",
                                         "legacy"}


# --- who can make an owner --------------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_owner_is_changed_by_who_may_plan_the_project_now(client: Any, w: World,
                                                                  db_session: Any) -> None:
    """A project outside any initiative, owned by someone: another architect may not take it,
    directly or by moving it under an initiative of theirs."""
    solo = Project(key="SOLO", name="Solo", owner_engineer_id=w.engineer["director"])
    db_session.add(solo)
    await db_session.commit()
    url = f"{API}/projects/{solo.id}"
    theirs = {"owner_engineer_id": w.engineer["architect"]}
    assert (await client.patch(url, json=theirs, headers=w.h("architect"))).status_code == 403
    assert (await client.patch(url, json={"owner_engineer_id": None}, headers=w.h("architect"))
            ).status_code == 403
    assert (await client.patch(url, json={"initiative_id": w["initiative"]}, headers=w.h("lead"))
            ).status_code == 403
    # nor is anything else of a project someone else owns, in an initiative or not
    for change in ({"name": "Mine now"}, {"archived": True}, {"pod_id": None},
                   {"owner_engineer_id": w.engineer["director"], "status_note": "On track"}):
        refused = await client.patch(url, json=change, headers=w.h("architect"))
        assert refused.status_code == 403, change
        assert refused.json()["detail"]["code"] == "not_initiative_lead"
        assert (await client.patch(url, json=change, headers=w.h("admin"))).status_code == 200
    # it is its owner's, and one nobody owns stays any architect's
    own = Project(key="OWN", name="Own", owner_engineer_id=w.engineer["architect"])
    db_session.add(own)
    await db_session.commit()
    assert (await client.patch(f"{API}/projects/{own.id}", json={"archived": True},
                               headers=w.h("architect"))).status_code == 200
    free = f"{API}/projects/{w['ungoverned']}"
    assert (await client.patch(free, json={"name": "New"}, headers=w.h("architect"))
            ).status_code == 200
    assert (await client.patch(url, json=theirs, headers=w.h("admin"))).status_code == 200


@pytest.mark.asyncio
async def test_an_owner_is_changed_by_a_person(client: Any, w: World) -> None:
    url = f"{API}/projects/{w['project']}"
    body = {"owner_engineer_id": w.engineer["lead"]}
    resp = await client.patch(url, json=body, headers=w.h("lead", "agent"))
    assert resp.status_code == 403
    assert resp.json()["detail"]["code"] == "human_only"
    assert (await client.patch(url, json=body, headers=w.h("lead"))).status_code == 200


@pytest.mark.asyncio
async def test_a_login_is_linked_again_by_an_admin_in_person(client: Any, w: World) -> None:
    url = f"{API}/team/engineers/{w.engineer['owner']}"
    mine = {"user_id": w.user["architect"].id}
    for name in ("architect", "lead", "engineer", "owner"):
        assert (await client.patch(url, json=mine, headers=w.h(name))).status_code == 403
    assert (await client.patch(url, json={"user_id": None}, headers=w.h("lead"))
            ).status_code == 403
    resp = await client.patch(url, json=mine, headers=w.h("admin", "agent"))
    assert resp.status_code == 403
    assert resp.json()["detail"]["code"] == "human_only"
    # the rest of the record is a planner's, the link sent back unchanged included
    same = {"user_id": w.user["owner"].id, "title": "Lead"}
    assert (await client.patch(url, json=same, headers=w.h("architect"))).status_code == 200
    assert (await client.patch(url, json=mine, headers=w.h("admin"))).status_code == 200


@pytest.mark.asyncio
async def test_a_new_engineer_may_be_made_with_their_login(client: Any, w: World) -> None:
    """The first link: a record just made holds no seat, so naming its login gives none."""
    resp = await client.post(f"{API}/team/engineers", headers=w.h("architect"),
                             json={"name": "New", "user_id": w.user["engineer"].id})
    assert resp.status_code == 201


# --- /access ----------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_access_names_who_may_plan(client: Any, w: World, db_session: Any) -> None:
    async def read(key: str, name: str = "engineer") -> dict[str, Any]:
        resp = await client.get(f"{API}/projects/{w[key]}/access", headers=w.h(name))
        assert resp.status_code == 200
        assert "@" not in resp.text
        return resp.json()

    mine = await read("project", "owner")
    assert mine["can_edit"] is True
    assert mine["can_govern"] is False
    assert (await read("project", "lead"))["can_govern"] is True
    assert mine["planners"] == [
        {"name": "Owner", "reasons": ["project_owner"]},
        {"name": "Lead", "reasons": ["initiative_owner"]},
        {"name": "Director", "reasons": ["team_director"]},
    ]
    assert (mine["planner_count"], mine["any_planner"]) == (3, False)
    viewers = await read("viewers")
    assert viewers["can_edit"] is False
    assert (viewers["planners"], viewers["planner_count"]) == ([], 0)
    other = await read("ungoverned")
    assert (other["planners"], other["any_planner"], other["planner_count"]) == ([], True, 4)
    # an owner with no account to sign in with is not among them, and the page says why
    assert (mine["owner_has_login"], other["owner_has_login"]) == (True, None)
    owner = await db_session.get(Engineer, w.engineer["owner"])
    owner.user_id = None
    await db_session.commit()
    gone = await read("project")
    assert (gone["owner_name"], gone["owner_has_login"]) == ("Owner", False)
    assert [p["name"] for p in gone["planners"]] == ["Lead", "Director"]


@pytest.mark.asyncio
async def test_access_never_shows_an_address(client: Any, w: World, db_session: Any) -> None:
    engineer = await db_session.get(Engineer, w.engineer["owner"])
    engineer.name = "owner@example.com"
    w.user["owner"].full_name = None
    db_session.add(w.user["owner"])
    await db_session.commit()
    resp = await client.get(f"{API}/projects/{w['project']}/access", headers=w.h("engineer"))
    assert "@" not in resp.text
    assert resp.json()["planners"][0]["name"] == f"user {w.user['owner'].id}"
