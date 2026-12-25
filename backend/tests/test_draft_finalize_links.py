"""What finalising a plan links (docs/LEARNING_SUITE.md §5.3): each draft task's story, its spec,
the dependencies between draft tasks, the profiles and the delegation — at once for a native
project, and for a mirrored one when a sync brings the pushed items back as tasks. Problems
are notes in the result, never a failed finalise; a mirrored plan keeps them.

The profile and the delegation are acts of the person who finalised. The reconciliation does
them later, so it does them only on what that person approved, as they approved it, on a task
a sync made of the item after they did, and only as the person may now (the C3 review)."""

from __future__ import annotations

from typing import Any

from sqlmodel import col, select

from app.connectors.jira import JiraConnector
from app.core.security import hash_password
from app.models.base import (
    DependencyType,
    StatusCategory,
    StatusSource,
    SuiteMode,
    TaskType,
    UserRole,
)
from app.models.draft import DraftDependency, DraftPlan, DraftTask
from app.models.feature import FeatureFlag
from app.models.integration import Connection
from app.models.learning import DevProfile
from app.models.project import Dependency, Project, Task
from app.models.spec import Spec, SpecStory
from app.models.team import Engineer
from app.models.user import User
from app.services import (
    draft_sync,
    learning_suite,
    lifecycle_service,
    plan_links,
    specs,
    tracker_sync,
    work_service,
    workflow,
)
from app.services.tracker_types import KIND_EPIC, WorkItem
from app.services.work_service import Caller
from tests.helpers import bind_project, jira_connection

API = "/api/v1"


async def _person(session: Any, email: str = "arch@example.com",
                  role: UserRole = UserRole.architect) -> tuple[User, Caller]:
    user = User(email=email, hashed_password="x", role=role, full_name=email.split("@")[0])
    session.add(user)
    await session.flush()
    return user, await work_service.caller_for(session, user, None, is_agent=False)


async def _spec(session: Any, project: Project, *, feature_id: int | None = None,
                stories: tuple[str, ...] = ("Export refunds", "Email the export")
                ) -> tuple[Spec, list[SpecStory]]:
    spec = Spec(project_id=project.id or 0, title="Refund export", problem="Refunds take a week",
                feature_id=feature_id)
    session.add(spec)
    await session.flush()
    made = [await specs.add_story(session, spec, title=title) for title in stories]
    for story in made:
        await specs.add_criterion(session, spec, text=f"{story.title} works", story_id=story.id)
    return spec, made


async def _plan(session: Any, project: Project, *, feature_id: int | None = None) -> DraftPlan:
    plan = DraftPlan(project_id=project.id or 0, title="Refund plan", feature_id=feature_id)
    session.add(plan)
    await session.flush()
    return plan


async def _draft(session: Any, plan: DraftPlan, name: str, *, story: SpecStory | None = None,
                 parent: DraftTask | None = None, summary: bool = False,
                 order: int = 0) -> DraftTask:
    draft = DraftTask(plan_id=plan.id or 0, name=name, sort_order=order, estimate_days=2,
                      type=TaskType.summary if summary else TaskType.task,
                      story_id=story.id if story is not None else None,
                      parent_id=parent.id if parent is not None else None)
    session.add(draft)
    await session.flush()
    return draft


async def _finalise(session: Any, plan: DraftPlan, person: Caller, **options: Any) -> Any:
    return await draft_sync.finalize_plan(
        session, plan.id or 0, connection_id=None, user_id=person.user_id, author="arch",
        person=person, **options,
    )


async def _deps(session: Any, project_id: int) -> list[Dependency]:
    in_project = select(Task.id).where(Task.project_id == project_id)
    return list((await session.execute(
        select(Dependency).where(col(Dependency.predecessor_id).in_(in_project))
        .order_by(col(Dependency.id))
    )).scalars().all())


async def test_finalising_a_native_plan_links_its_work(db_session: Any) -> None:
    _, arch = await _person(db_session)
    project = Project(key="PAY", name="Payments")
    db_session.add(project)
    await db_session.flush()
    feature = await lifecycle_service.create_feature(
        db_session, project, arch, {"title": "Refund export", "idea": "Refunds take a week"})
    await db_session.flush()
    spec, (s1, s2) = await _spec(db_session, project, feature_id=feature.id)
    plan = await _plan(db_session, project, feature_id=feature.id)
    epic = await _draft(db_session, plan, "Refund epic", summary=True)
    d1 = await _draft(db_session, plan, "Export", story=s1, parent=epic, order=1)
    d2 = await _draft(db_session, plan, "Email", story=s2, parent=epic, order=2)
    d3 = await _draft(db_session, plan, "Runbook", parent=epic, order=3)
    db_session.add(DraftDependency(plan_id=plan.id or 0, predecessor_id=d1.id or 0,
                                   successor_id=d2.id or 0, type="FS", lag=1))
    await db_session.commit()

    result = await _finalise(db_session, plan, arch, delegate=True, open_intake=True)

    assert result.mode == "native" and result.created == 4
    links = result.links
    assert links is not None
    t1, t2, t3 = [await db_session.get(Task, d.task_id) for d in (d1, d2, d3)]
    assert t1 is not None and t2 is not None and t3 is not None
    assert links.stories == [f"S-1 → {t1.key}", f"S-2 → {t2.key}"]
    assert (s1.task_id, s1.draft_task_id) == (t1.id, d1.id)
    assert s2.task_id == t2.id
    # Every leaf task implements the spec: the stories' tasks through their story, the runbook
    # as the feature's only spec.
    assert {t.spec_id for t in (t1, t2, t3)} == {spec.id}
    assert links.specs == 3
    deps = await _deps(db_session, project.id or 0)
    assert [(d.predecessor_id, d.successor_id, d.type, d.lag) for d in deps] == [
        (t1.id, t2.id, DependencyType.FS, 1)]
    assert links.dependencies == 1
    # The leaves are delegated (the epic is a summary), and the intake is open.
    assert links.delegated == 3
    assert {t.delegation for t in (t1, t2, t3)} == {"agent"}
    assert links.intake == "on"
    await db_session.refresh(project)
    assert project.agent_intake == "on"
    assert links.notes == []
    # The plan's tasks are the feature's, through its stories and its plan.
    names = {t.name for t in await lifecycle_service.feature_tasks(db_session, feature)}
    assert names == {"Export", "Email", "Runbook"}
    # Each story task's sign-off reads its own story's criteria.
    assert [c.ref for c in await specs.criteria_for_task(db_session, t1)] == ["AC-1.1"]
    assert [c.ref for c in await specs.criteria_for_task(db_session, t3)] == []

    # A second finalise updates: the dependency's type and lag follow the draft, nothing doubles.
    dependency = (await drafts_of(db_session, plan))[0]
    dependency.type, dependency.lag = "SS", 2
    await db_session.commit()
    again = await _finalise(db_session, plan, arch, delegate=True)
    assert again.links is not None
    assert (again.created, again.updated) == (0, 4)
    assert again.links.stories == [] and again.links.dependencies == 0
    assert again.links.dependencies_updated == 1 and again.links.delegated == 0
    deps = await _deps(db_session, project.id or 0)
    assert [(d.type, d.lag) for d in deps] == [(DependencyType.SS, 2)]


async def drafts_of(session: Any, plan: DraftPlan) -> list[DraftDependency]:
    return list((await session.execute(
        select(DraftDependency).where(DraftDependency.plan_id == plan.id)
    )).scalars().all())


async def test_a_delivered_story_keeps_its_task(db_session: Any) -> None:
    _, arch = await _person(db_session)
    project = Project(key="PAY", name="Payments")
    db_session.add(project)
    await db_session.flush()
    spec, (s1,) = await _spec(db_session, project, stories=("Export refunds",))
    holder = Task(project_id=project.id or 0, name="Export (old)", type=TaskType.task)
    db_session.add(holder)
    await db_session.flush()
    await workflow.initialise_native_task(db_session, holder, status=None, native_enabled=True,
                                          author="test")
    await specs.update_story(db_session, s1, {"task_id": holder.id})
    plan = await _plan(db_session, project)
    d1 = await _draft(db_session, plan, "Export")
    d1.story_id = s1.id
    await db_session.commit()

    result = await _finalise(db_session, plan, arch)
    assert result.links is not None
    assert result.links.stories == []
    assert result.links.notes == [
        f"S-1 is already delivered by {holder.key}: "
        f"{(await db_session.get(Task, d1.task_id)).key} was not linked to it."  # type: ignore[union-attr]
    ]
    assert s1.task_id == holder.id

    # Once its task is cancelled, the story takes the new one.
    workflow.record_transition(db_session, holder, "Cancelled",
                               category=StatusCategory.cancelled.value,
                               source=StatusSource.canopy)
    await db_session.commit()
    again = await _finalise(db_session, plan, arch)
    assert again.links is not None
    assert s1.task_id == d1.task_id
    assert again.links.notes == []
    assert spec.id == (await db_session.get(Task, d1.task_id)).spec_id  # type: ignore[union-attr]


async def test_a_dependency_closing_a_cycle_is_a_note(db_session: Any) -> None:
    _, arch = await _person(db_session)
    project = Project(key="PAY", name="Payments")
    db_session.add(project)
    await db_session.flush()
    plan = await _plan(db_session, project)
    d1 = await _draft(db_session, plan, "Export", order=1)
    d2 = await _draft(db_session, plan, "Email", order=2)
    await db_session.commit()
    await _finalise(db_session, plan, arch)
    # A person joined the tasks the other way round in the schedule since.
    db_session.add(Dependency(predecessor_id=d2.task_id or 0, successor_id=d1.task_id or 0))
    db_session.add(DraftDependency(plan_id=plan.id or 0, predecessor_id=d1.id or 0,
                                   successor_id=d2.id or 0))
    await db_session.commit()

    result = await _finalise(db_session, plan, arch)

    assert result.links is not None and result.links.dependencies == 0
    assert result.links.notes == [
        f"The dependency draft task {d1.id} → {d2.id} (FS) would close a cycle in the "
        "schedule: it was not made."]
    assert [(d.predecessor_id, d.successor_id) for d in await _deps(db_session, project.id or 0)
            ] == [(d2.task_id, d1.task_id)]


async def test_profiles_apply_only_while_connected(db_session: Any) -> None:
    admin, _ = await _person(db_session, "admin@example.com", UserRole.admin)
    _, arch = await _person(db_session)
    project = Project(key="PAY", name="Payments")
    db_session.add(project)
    await db_session.flush()
    await learning_suite.set_mode(db_session, SuiteMode.connected, admin)
    plan = await _plan(db_session, project)
    d1 = await _draft(db_session, plan, "Export")
    d1.profile = {"effort": "heavy"}
    await db_session.commit()

    result = await _finalise(db_session, plan, arch)
    assert result.links is not None and result.links.profiles == 1
    profile = (await db_session.execute(
        select(DevProfile).where(DevProfile.scope_level == "task",
                                 DevProfile.scope_id == d1.task_id)
    )).scalars().one()
    assert profile.effort == "heavy"

    # Standalone, the draft keeps its profile and the result says it was not applied.
    plan2 = await _plan(db_session, project)
    d2 = await _draft(db_session, plan2, "Email")
    d2.profile = {"effort": "light"}
    await learning_suite.set_mode(db_session, SuiteMode.standalone, admin)
    await db_session.commit()
    result2 = await _finalise(db_session, plan2, arch)
    assert result2.links is not None and result2.links.profiles == 0
    assert result2.links.notes == [
        "1 draft task profile(s) not applied: the learning suite is not connected."]
    assert (await db_session.execute(
        select(DevProfile).where(DevProfile.scope_id == d2.task_id)
    )).scalars().first() is None
    assert d2.profile == {"effort": "light"}


def _fake_jira(monkeypatch: Any) -> None:
    counter = {"n": 0}

    async def fake_create(self: Any, **_: Any) -> dict[str, str]:
        counter["n"] += 1
        return {"id": f"100{counter['n']}", "key": f"PLAT-{counter['n']}"}

    async def fake_update(self: Any, issue_id_or_key: str, **_: Any) -> None:
        return None

    async def fake_search(self: Any, client: Any, jql: str, *_: Any, **__: Any
                          ) -> list[dict[str, Any]]:
        n = jql.rsplit("issue = 100", 1)[-1]
        return [{"id": f"100{n}", "key": f"PLAT-{n}", "fields": {}}] if n.isdigit() else []

    monkeypatch.setattr(JiraConnector, "_search", fake_search)
    monkeypatch.setattr(JiraConnector, "_create_issue", fake_create)
    monkeypatch.setattr(JiraConnector, "_update_issue", fake_update)


async def test_a_mirrored_plan_links_when_its_items_come_back(
    db_session: Any, monkeypatch: Any
) -> None:
    _, arch = await _person(db_session)
    project = Project(key="PLAT", name="Platform")
    db_session.add(project)
    await db_session.flush()
    connection = await jira_connection(db_session)
    await bind_project(db_session, connection, project.id or 0, {"project_key": "PLAT"})
    spec, (s1,) = await _spec(db_session, project, stories=("Log in",))
    plan = await _plan(db_session, project)
    epic = await _draft(db_session, plan, "Auth epic", summary=True)
    d1 = await _draft(db_session, plan, "Login", story=s1, parent=epic, order=1)
    d2 = await _draft(db_session, plan, "Logout", parent=epic, order=2)
    db_session.add(DraftDependency(plan_id=plan.id or 0, predecessor_id=d1.id or 0,
                                   successor_id=d2.id or 0))
    await db_session.commit()
    _fake_jira(monkeypatch)

    result = await _finalise(db_session, plan, arch, delegate=True)

    assert result.mode == "tracker" and result.created == 3
    assert result.delegate_on_link is True
    assert result.links is not None and result.links.stories == []  # nothing came back yet
    await db_session.refresh(plan)
    assert plan.finalized_by_user_id == arch.user_id and plan.delegate_on_link
    assert (d1.external_id, d2.external_id) == ("1002", "1003")

    # The sync brings the items back as tasks; the reconciliation links them.
    items = [
        WorkItem(external_id="1001", key="PLAT-1", title="Auth epic", kind=KIND_EPIC),
        WorkItem(external_id="1002", key="PLAT-2", title="Login", parent_external_id="1001",
                 status_name="To Do", status_category="todo"),
        WorkItem(external_id="1003", key="PLAT-3", title="Logout", parent_external_id="1001",
                 status_name="To Do", status_category="todo"),
    ]
    ids = (d1.id, d2.id, s1.id, spec.id, project.id or 0, connection.id)
    await tracker_sync.ingest_items(db_session, connection, items, project_id=project.id)
    db_session.expire_all()

    d1 = await db_session.get(DraftTask, ids[0])
    d2 = await db_session.get(DraftTask, ids[1])
    assert d1 is not None and d2 is not None
    login = await db_session.get(Task, d1.task_id)
    logout = await db_session.get(Task, d2.task_id)
    assert login is not None and logout is not None
    assert (login.key, logout.key) == ("PLAT-2", "PLAT-3")
    story = await db_session.get(SpecStory, ids[2])
    assert story is not None and story.task_id == login.id
    assert login.spec_id == ids[3] and logout.spec_id is None
    assert [(d.predecessor_id, d.successor_id) for d in await _deps(db_session, ids[4])
            ] == [(login.id, logout.id)]
    assert (login.delegation, logout.delegation) == ("agent", "agent")

    # Another sync changes nothing: what is linked stays linked, once.
    connection = await db_session.get(Connection, ids[5])
    assert connection is not None
    await tracker_sync.ingest_items(db_session, connection, items, project_id=ids[4])
    db_session.expire_all()
    assert len(await _deps(db_session, ids[4])) == 1


# --------------------------------------------------------------------------- #
# The person's acts, deferred to the reconciliation (the C3 review, findings 1, 2 and 6)
# --------------------------------------------------------------------------- #

LOGIN = WorkItem(external_id="1001", key="PLAT-1", title="Login", status_name="To Do",
                 status_category="todo")
# A task a person already works on, mirrored before any of the below.
OUTAGE_FIX = WorkItem(external_id="9999", key="PLAT-99", title="Payment outage fix",
                      status_name="In Progress", status_category="in_progress")
FLOOR = {"minimum": "heavy", "required": ["security"]}


async def _signed_in(client: Any, session: Any, email: str,
                     role: UserRole) -> tuple[User, dict[str, str]]:
    user = User(email=email, hashed_password=hash_password("secret123"), role=role,
                full_name=email.split("@")[0].title())
    session.add(user)
    await session.flush()
    session.add(Engineer(name=user.full_name or email, user_id=user.id))
    await session.commit()
    resp = await client.post(f"{API}/auth/login",
                             data={"username": email, "password": "secret123"})
    return user, {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _finalised_mirrored_plan(client: Any, session: Any, monkeypatch: Any, *,
                                   delegate: bool, connected: bool = False) -> dict[str, Any]:
    """A person (an architect) finalised a mirrored plan: its draft task "Login" went to the
    tracker as item 1001. Item 9999 was synced already, and the person has an agent token."""
    admin, _ = await _signed_in(client, session, "admin@example.com", UserRole.admin)
    arch, arch_headers = await _signed_in(client, session, "arch@example.com",
                                          UserRole.architect)
    if connected:
        await learning_suite.set_mode(session, SuiteMode.connected, admin)
    project = Project(key="PLAT", name="Platform")
    session.add(project)
    await session.flush()
    connection = await jira_connection(session)
    await bind_project(session, connection, project.id or 0, {"project_key": "PLAT"})
    plan = await _plan(session, project)
    login = await _draft(session, plan, "Login")
    await session.commit()
    _fake_jira(monkeypatch)
    ids: dict[str, Any] = {"arch_id": arch.id, "project": project.id,
                           "connection": connection.id, "plan": plan.id, "login": login.id}
    person = await work_service.caller_for(session, arch, None, is_agent=False)
    result = await _finalise(session, plan, person, delegate=delegate)
    assert result.mode == "tracker" and result.created == 1
    await _sync(session, ids, OUTAGE_FIX)
    ids["fix"] = (await session.execute(
        select(Task.id).where(Task.key == "PLAT-99"))).scalars().one()
    token = (await client.post(f"{API}/auth/agent-token", json={}, headers=arch_headers)).json()
    return {**ids, "arch": arch_headers,
            "agent": {"Authorization": f"Bearer {token['access_token']}"}}


async def _sync(session: Any, ids: dict[str, Any], *items: WorkItem) -> None:
    connection = await session.get(Connection, ids["connection"])
    assert connection is not None
    await tracker_sync.ingest_items(session, connection, list(items), project_id=ids["project"])
    session.expire_all()


async def _agent_records(client: Any, s: dict[str, Any], item: WorkItem,
                         **fields: Any) -> int:
    """The agent token adds a draft task to the finalised plan and records `item` as its push."""
    added = await client.post(f"{API}/draft-plans/{s['plan']}/tasks",
                              json={"name": "Anything", **fields}, headers=s["agent"])
    assert added.status_code == 201, added.text
    recorded = await client.post(
        f"{API}/draft-plans/{s['plan']}/record-push",
        json={"results": [{"draft_task_id": added.json()["id"], "provider": "jira",
                           "external_id": item.external_id, "external_key": item.key}]},
        headers=s["agent"])
    assert recorded.status_code == 200, recorded.text
    return int(added.json()["id"])


async def _task_profile(session: Any, task_id: int) -> DevProfile | None:
    return (await session.execute(select(DevProfile).where(
        DevProfile.scope_level == "task", DevProfile.scope_id == task_id))).scalars().first()


async def _sync_notes(client: Any, s: dict[str, Any]) -> list[str]:
    plan = (await client.get(f"{API}/draft-plans/{s['plan']}", headers=s["arch"])).json()
    return [note["text"] for note in plan["link_notes"] if note["source"] == "sync"]


async def test_an_agent_cannot_delegate_a_task_by_recording_its_item(
    client: Any, db_session: Any, monkeypatch: Any
) -> None:
    s = await _finalised_mirrored_plan(client, db_session, monkeypatch, delegate=True)
    # Delegating is a person's act: the agent token may not do it itself...
    direct = await client.post(f"{API}/tasks/{s['fix']}/delegation",
                               json={"delegation": "agent"}, headers=s["agent"])
    assert direct.status_code == 403
    # ...nor through the plan, by recording an existing task's item as a draft task's push.
    recorded = await _agent_records(client, s, OUTAGE_FIX)
    await _sync(db_session, s, OUTAGE_FIX)
    fix = await db_session.get(Task, s["fix"])
    assert fix is not None and fix.delegation is None
    # A task that was in canopy before the draft task is never its task.
    draft = await db_session.get(DraftTask, recorded)
    assert draft is not None and draft.task_id is None


async def test_an_agent_cannot_set_a_floor_by_recording_an_item(
    client: Any, db_session: Any, monkeypatch: Any
) -> None:
    s = await _finalised_mirrored_plan(client, db_session, monkeypatch, delegate=False,
                                       connected=True)
    direct = await client.put(f"{API}/tasks/{s['fix']}/dev-profile", json=FLOOR,
                              headers=s["agent"])
    assert direct.status_code == 403  # a floor is people-only
    # Nor a draft task's floor (the second round)...
    added = await client.post(f"{API}/draft-plans/{s['plan']}/tasks",
                              json={"name": "Anything", "profile": FLOOR}, headers=s["agent"])
    assert added.status_code == 403, added.text
    assert added.json()["detail"]["code"] == "human_only"
    # ...and recording an existing task's item for a draft task the person gave one does not
    # give the task that floor.
    made = await client.post(f"{API}/draft-plans/{s['plan']}/tasks",
                             json={"name": "Anything", "profile": FLOOR}, headers=s["arch"])
    assert made.status_code == 201, made.text
    recorded = await client.post(
        f"{API}/draft-plans/{s['plan']}/record-push",
        json={"results": [{"draft_task_id": made.json()["id"], "provider": "jira",
                           "external_id": OUTAGE_FIX.external_id,
                           "external_key": OUTAGE_FIX.key}]},
        headers=s["agent"])
    assert recorded.status_code == 200, recorded.text
    await _sync(db_session, s, OUTAGE_FIX)
    assert await _task_profile(db_session, s["fix"]) is None


async def test_an_agent_ingest_cannot_complete_a_delegation(
    client: Any, db_session: Any, monkeypatch: Any
) -> None:
    """As above, with the agent token running the sync itself through the ingest route."""
    s = await _finalised_mirrored_plan(client, db_session, monkeypatch, delegate=True)
    await _agent_records(client, s, OUTAGE_FIX)
    ingested = await client.post(
        f"{API}/connectors/connections/{s['connection']}/ingest/issues",
        json={"issues": [{"external_id": "9999", "external_key": "PLAT-99",
                          "summary": "Payment outage fix", "status": "In Progress",
                          "status_category": "in_progress"}],
              "project_id": s["project"]},
        headers=s["agent"])
    assert ingested.status_code == 200, ingested.text
    db_session.expire_all()
    fix = await db_session.get(Task, s["fix"])
    assert fix is not None and fix.delegation is None


async def test_a_draft_task_changed_after_the_finalise_loses_the_persons_acts(
    client: Any, db_session: Any, monkeypatch: Any
) -> None:
    s = await _finalised_mirrored_plan(client, db_session, monkeypatch, delegate=True,
                                       connected=True)
    # Before the sync brings item 1001 back, the agent token changes the pushed draft task
    # (above its floor: a floor is a person's).
    patched = await client.patch(f"{API}/draft-tasks/{s['login']}",
                                 json={"profile": {"effort": "heavy"}}, headers=s["agent"])
    assert patched.status_code == 200, patched.text
    await _sync(db_session, s, LOGIN)
    login = (await db_session.execute(select(Task).where(Task.key == "PLAT-1"))).scalars().one()
    login_id = login.id or 0
    draft = await db_session.get(DraftTask, s["login"])
    assert draft is not None and draft.task_id == login_id  # linked, as any task is
    assert login.delegation is None  # but neither delegated...
    assert await _task_profile(db_session, login_id) is None  # ...nor given the profile
    assert await _sync_notes(client, s) == [
        "PLAT-1: it was not delegated and its profile was not applied: its draft task changed "
        "after the plan was finalised (an edit, a dependency or a recorded item); finalising "
        "the plan again does so."]

    # The person finalises again, as the plan is now: they are there, so it is done at once.
    again = await client.post(f"{API}/draft-plans/{s['plan']}/finalize",
                              json={"delegate": True}, headers=s["arch"])
    assert again.status_code == 200, again.text
    assert again.json()["links"]["delegated"] == 1 and again.json()["links"]["profiles"] == 1
    await db_session.rollback()  # a new snapshot: MySQL's would still show the task as before
    login = await db_session.get(Task, login_id)
    assert login is not None and login.delegation == "agent"
    profile = await _task_profile(db_session, login_id)
    assert profile is not None and profile.as_profile().get("effort") == "heavy"


async def test_a_task_synced_before_the_finalise_is_not_acted_on(
    client: Any, db_session: Any, monkeypatch: Any
) -> None:
    """The item came back as a task before the person finalised again (linking it had failed):
    the next reconciliation links it, but does not act for the person on a task that was in
    canopy before their approval. Finalising again, with the task linked, does."""
    s = await _finalised_mirrored_plan(client, db_session, monkeypatch, delegate=False)

    async def fails(*_: Any, **__: Any) -> None:
        raise RuntimeError("the database went away")

    with monkeypatch.context() as patch:
        patch.setattr(draft_sync, "reconcile_synced_plans", fails)
        await _sync(db_session, s, LOGIN)  # the task is made; linking it fails (logged)
    draft = await db_session.get(DraftTask, s["login"])
    assert draft is not None and draft.task_id is None
    first = await client.post(f"{API}/draft-plans/{s['plan']}/finalize",
                              json={"delegate": True}, headers=s["arch"])
    assert first.status_code == 200, first.text
    await _sync(db_session, s, LOGIN)
    task = (await db_session.execute(select(Task).where(Task.key == "PLAT-1"))).scalars().one()
    draft = await db_session.get(DraftTask, s["login"])
    assert draft is not None and draft.task_id == task.id
    assert task.delegation is None
    assert await _sync_notes(client, s) == [
        "PLAT-1: it was not delegated: it was in canopy before the plan was finalised; "
        "finalising the plan again does so."]
    again = await client.post(f"{API}/draft-plans/{s['plan']}/finalize",
                              json={"delegate": True}, headers=s["arch"])
    assert again.status_code == 200, again.text
    assert again.json()["links"]["delegated"] == 1


async def test_deferred_delegation_waits_for_the_work_queue_gate(
    client: Any, db_session: Any, monkeypatch: Any
) -> None:
    s = await _finalised_mirrored_plan(client, db_session, monkeypatch, delegate=True)
    db_session.add(FeatureFlag(key="ai.work_queue", enabled=False))  # an admin switched it off
    await db_session.commit()
    await _sync(db_session, s, LOGIN)
    login = (await db_session.execute(select(Task).where(Task.key == "PLAT-1"))).scalars().one()
    assert login.delegation is None
    # The note stays on the plan, with when and where it was made.
    plan = (await client.get(f"{API}/draft-plans/{s['plan']}", headers=s["arch"])).json()
    assert [(n["source"], n["text"]) for n in plan["link_notes"]] == [
        ("sync", "1 task(s) not delegated: the agent work queue (ai.work_queue) is switched "
                 "off.")]
    assert plan["link_notes"][0]["at"]


async def test_deferred_delegation_needs_the_persons_current_rights(
    client: Any, db_session: Any, monkeypatch: Any
) -> None:
    s = await _finalised_mirrored_plan(client, db_session, monkeypatch, delegate=True)
    arch = await db_session.get(User, s["arch_id"])
    assert arch is not None
    arch.role = UserRole.viewer  # since the finalise, the person may no longer delegate
    await db_session.commit()
    await _sync(db_session, s, LOGIN)
    login = (await db_session.execute(select(Task).where(Task.key == "PLAT-1"))).scalars().one()
    assert login.delegation is None
    assert await _sync_notes(client, s) == [
        "1 task(s) not delegated (PLAT-1): the person who finalised the plan may no longer "
        "delegate them — a planner who may edit the project, or a task's assignee, can."]


async def test_a_draft_tasks_floor_is_a_persons(
    client: Any, db_session: Any, monkeypatch: Any
) -> None:
    """Finalising writes a draft task's profile as the person who finalises, so its floor
    (`minimum`, `required`) is theirs, as on a task's own profile: an agent token that sets or
    clears it is refused, and the rest of the profile stays open (the C3 review's second
    round). The plan shows each profile, floor included, and the finalise lists those it
    wrote."""
    admin, _ = await _signed_in(client, db_session, "admin@example.com", UserRole.admin)
    _, arch = await _signed_in(client, db_session, "arch@example.com", UserRole.architect)
    await learning_suite.set_mode(db_session, SuiteMode.connected, admin)
    await db_session.commit()
    project = (await client.post(f"{API}/projects", json={"key": "PAY", "name": "Payments"},
                                 headers=arch)).json()["id"]
    plan = (await client.post(f"{API}/projects/{project}/draft-plans", json={"title": "P"},
                              headers=arch)).json()["id"]
    token = (await client.post(f"{API}/auth/agent-token", json={}, headers=arch)).json()
    agent = {"Authorization": f"Bearer {token['access_token']}"}
    refunds = (await client.post(f"{API}/draft-plans/{plan}/tasks", json={"name": "Refunds"},
                                 headers=agent)).json()["id"]

    async def by_agent(body: dict[str, Any]) -> Any:
        return await client.patch(f"{API}/draft-tasks/{refunds}", json=body, headers=agent)

    for body in ({"profile": FLOOR}, {"profile": {"effort": "heavy", "minimum": "heavy"}}):
        refused = await by_agent(body)
        assert refused.status_code == 403, refused.text
        detail = refused.json()["detail"]
        assert (detail["code"], detail["field"]) == ("human_only", "profile")
        assert "get_draft_plan" in detail["what_to_do"]
    added = await client.post(f"{API}/draft-plans/{plan}/tasks", json={
        "name": "Audit", "profile": {"required": ["security"]}}, headers=agent)
    assert (added.status_code, added.json()["detail"]["code"]) == (403, "human_only")
    assert (await by_agent({"profile": {"effort": "heavy"}})).status_code == 200

    # The person sets the floor. The agent may change the rest, sending the floor as it is,
    # but may not clear it.
    person = await client.patch(f"{API}/draft-tasks/{refunds}",
                                json={"profile": {"effort": "heavy", **FLOOR}}, headers=arch)
    assert person.status_code == 200, person.text
    noted = {"effort": "heavy", **FLOOR, "note": "The refund export"}
    assert (await by_agent({"profile": noted})).status_code == 200
    for body in ({"profile": {"effort": "heavy"}}, {"profile": None}):
        assert (await by_agent(body)).status_code == 403

    shown = (await client.get(f"{API}/draft-plans/{plan}", headers=arch)).json()["tasks"]
    assert [t["profile"] for t in shown] == [noted]
    done = await client.post(f"{API}/draft-plans/{plan}/finalize", json={}, headers=arch)
    assert done.status_code == 200, done.text
    task = await db_session.get(Task, done.json()["results"][0]["task_id"])
    assert task is not None
    links = done.json()["links"]
    assert links["profiles"] == 1
    [applied] = links["applied_profiles"]
    assert (applied["task_id"], applied["task_key"]) == (task.id, task.key)
    assert {k: applied["profile"].get(k) for k in noted} == noted


async def test_an_item_older_than_its_draft_task_is_a_note(
    client: Any, db_session: Any, monkeypatch: Any
) -> None:
    """A recorded item whose task was in canopy before its draft task stays unlinked, and the
    plan says which and why, once (the C3 review's second round)."""
    s = await _finalised_mirrored_plan(client, db_session, monkeypatch, delegate=False)
    recorded = await _agent_records(client, s, OUTAGE_FIX)
    await _sync(db_session, s, OUTAGE_FIX)
    draft = await db_session.get(DraftTask, recorded)
    assert draft is not None and draft.task_id is None
    note = ('Item PLAT-99 (draft task "Anything") was not linked: its task, PLAT-99, was in '
            "canopy before the draft task was made, and a plan links only the tasks its own "
            "items become. Record the item this draft task's push made, or link that work by "
            "hand.")
    assert await _sync_notes(client, s) == [note]
    await _sync(db_session, s, OUTAGE_FIX)  # the next sync finds it again: still one note
    assert await _sync_notes(client, s) == [note]


def test_a_plan_keeps_its_latest_link_notes() -> None:
    plan = DraftPlan(project_id=1, title="Plan")
    draft_sync.keep_notes(plan, ["a"], source="finalise", replace=True)
    for n in range(30):
        draft_sync.keep_notes(plan, [f"sync {n}"], source="sync", replace=False)
    notes = plan.link_notes or []
    assert len(notes) == plan_links.NOTES_LIMIT
    assert [n["text"] for n in notes[-2:]] == ["sync 28", "sync 29"]
    assert {n["source"] for n in notes} == {"sync"}
    draft_sync.keep_notes(plan, [], source="sync", replace=False)  # nothing new: kept
    assert len(plan.link_notes or []) == plan_links.NOTES_LIMIT
    draft_sync.keep_notes(plan, [], source="finalise", replace=True)  # a finalise starts over
    assert plan.link_notes is None
