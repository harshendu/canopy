"""What finalising a plan links (docs/LEARNING_SUITE.md §5.3): each draft task's story, its spec,
the dependencies between draft tasks, the profiles and the delegation — at once for a native
project, and for a mirrored one when a sync brings the pushed items back as tasks. Problems
are notes in the result, never a failed finalise."""

from __future__ import annotations

from typing import Any

from sqlmodel import col, select

from app.connectors.jira import JiraConnector
from app.models.base import (
    DependencyType,
    StatusCategory,
    StatusSource,
    SuiteMode,
    TaskType,
    UserRole,
)
from app.models.draft import DraftDependency, DraftPlan, DraftTask
from app.models.integration import Connection
from app.models.learning import DevProfile
from app.models.project import Dependency, Project, Task
from app.models.spec import Spec, SpecStory
from app.models.user import User
from app.services import (
    draft_sync,
    learning_suite,
    lifecycle_service,
    specs,
    tracker_sync,
    work_service,
    workflow,
)
from app.services.tracker_types import KIND_EPIC, WorkItem
from app.services.work_service import Caller
from tests.helpers import bind_project, jira_connection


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
