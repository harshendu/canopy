"""FK-safe delete regression tests (BUG-01).

Postgres/MySQL enforce foreign keys; a bare ``session.delete()`` on a non-empty project/task
500s there while silently orphaning on default SQLite. These tests run the cascade helpers under
a SQLite engine with ``PRAGMA foreign_keys=ON`` — which reproduces the production behaviour — over
the *fully-populated* demo dataset, so a referencing table missed by the cascade fails loudly with
an IntegrityError instead of passing on lax SQLite.
"""

import pytest
import pytest_asyncio
from sqlalchemy import event, func
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, col, select

import app.models  # noqa: F401 — register every table on SQLModel.metadata
from app.models.project import Dependency, Project, Task, TaskStatusHistory
from app.models.scenario import ScenarioProject, ScenarioTask
from app.services import seed
from app.services.cascade import delete_project_cascade, delete_task_cascade


@pytest_asyncio.fixture
async def fk_session() -> AsyncSession:
    """A SQLite session with foreign-key enforcement ON (mirrors Postgres/MySQL)."""
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine.sync_engine, "connect")
    def _enforce_fks(dbapi_conn, _record) -> None:
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as session:
        yield session
    await engine.dispose()


async def _count(session: AsyncSession, model: type, *where) -> int:
    stmt = select(func.count()).select_from(model)
    for clause in where:
        stmt = stmt.where(clause)
    return (await session.execute(stmt)).scalar_one()


@pytest.mark.asyncio
async def test_delete_project_cascade_is_fk_safe(fk_session: AsyncSession) -> None:
    await seed.load_seed_data(fk_session, set())
    # Pick the richest project (most tasks) — one inside an initiative that has a scenario, so the
    # scenario-references-live-project FKs are exercised too.
    rows = (
        await fk_session.execute(
            select(Task.project_id, func.count()).group_by(col(Task.project_id))
        )
    ).all()
    pid = max(rows, key=lambda r: r[1])[0]
    assert await _count(fk_session, Task, col(Task.project_id) == pid) > 0
    # Sanity: this project is snapshotted by at least one scenario.
    assert await _count(fk_session, ScenarioTask, col(ScenarioTask.project_id) == pid) > 0

    # Under FK enforcement an omitted referencing table raises IntegrityError here.
    await delete_project_cascade(fk_session, pid)
    await fk_session.commit()

    assert await fk_session.get(Project, pid) is None
    assert await _count(fk_session, Task, col(Task.project_id) == pid) == 0
    assert await _count(fk_session, ScenarioTask, col(ScenarioTask.project_id) == pid) == 0
    assert await _count(fk_session, ScenarioProject, col(ScenarioProject.project_id) == pid) == 0
    # Other projects survive untouched.
    assert await _count(fk_session, Project) > 0


@pytest.mark.asyncio
async def test_delete_task_cascade_promotes_children_and_clears_refs(
    fk_session: AsyncSession,
) -> None:
    await seed.load_seed_data(fk_session, set())
    # A summary task with children (WBS parent) — deleting it must not dangle the children.
    parent = (
        await fk_session.execute(
            select(Task).where(col(Task.parent_id).is_(None), col(Task.type) == "summary")
        )
    ).scalars().first()
    assert parent is not None and parent.id is not None
    grandparent = parent.parent_id  # None (top-level phase)
    child_ids = [
        t.id
        for t in (
            await fk_session.execute(select(Task).where(col(Task.parent_id) == parent.id))
        ).scalars().all()
    ]

    await delete_task_cascade(fk_session, parent.id)
    await fk_session.commit()

    assert await fk_session.get(Task, parent.id) is None
    # Children survived and were promoted to the deleted task's parent.
    for cid in child_ids:
        child = await fk_session.get(Task, cid)
        assert child is not None
        assert child.parent_id == grandparent
    # No dependency or status-history row still references the deleted task.
    assert (
        await _count(
            fk_session,
            Dependency,
            (col(Dependency.predecessor_id) == parent.id)
            | (col(Dependency.successor_id) == parent.id),
        )
        == 0
    )
    assert (
        await _count(fk_session, TaskStatusHistory, col(TaskStatusHistory.task_id) == parent.id)
        == 0
    )


async def _agent_work(session: AsyncSession) -> tuple[int, int, int]:
    """A project with intake on and two delegated tasks carrying every kind of agent-work row:
    a claim, plan and note artifacts, a question gate, work events and component links."""
    from app.models.architecture import ArchitectureComponent
    from app.models.base import ArtifactKind, GateKind, UserRole
    from app.models.team import Engineer
    from app.models.user import User
    from app.services import work_service
    from app.services.workflow import initialise_native_task

    user = User(email="worker@example.com", hashed_password="x", role=UserRole.architect)
    project = Project(key="AGW", name="Agent work", agent_intake="on")
    session.add_all([user, project])
    await session.flush()
    assert project.id is not None
    engineer = Engineer(name="Worker", user_id=user.id)
    component = ArchitectureComponent(project_id=project.id, name="API")
    session.add_all([engineer, component])
    await session.flush()
    assert component.id is not None
    caller = work_service.Caller(user=user, engineer_id=engineer.id)
    task_ids: list[int] = []
    for name in ("first", "second"):
        task = Task(project_id=project.id, name=name, delegation="agent")
        session.add(task)
        await session.flush()
        await initialise_native_task(session, task, status="To Do", native_enabled=True,
                                     author="test")
        await work_service.set_components(session, task, [component.id], caller)
        claim = await work_service.claim_work(session, caller, "implementer", task_id=task.id)
        assert claim is not None
        await work_service.submit_plan(session, claim, caller, body="plan",
                                       data={"approach": "plan", "affected_paths": []})
        await work_service.add_artifact(session, task, ArtifactKind.note, body="note",
                                        caller=caller)
        await work_service.ask_human(session, claim, caller, kind=GateKind.question,
                                     title="Q?", prompt="Which one?")
        assert task.id is not None
        task_ids.append(task.id)
    await work_service.set_intake(session, project, caller, "paused")  # a project-level event
    await session.commit()
    return project.id, task_ids[0], task_ids[1]


@pytest.mark.asyncio
async def test_cascades_clear_agent_work(fk_session: AsyncSession) -> None:
    from app.models.architecture import TaskComponentLink
    from app.models.gate import Gate
    from app.models.work import TaskArtifact, WorkClaim, WorkEvent

    pid, first, second = await _agent_work(fk_session)
    assert await _count(fk_session, Gate, col(Gate.task_id) == first) == 1

    # One task: its claims, artifacts, gates, events and component links go with it.
    await delete_task_cascade(fk_session, first)
    await fk_session.commit()
    for model, column in ((WorkClaim, WorkClaim.task_id), (TaskArtifact, TaskArtifact.task_id),
                          (Gate, Gate.task_id), (WorkEvent, WorkEvent.task_id),
                          (TaskComponentLink, TaskComponentLink.task_id)):
        assert await _count(fk_session, model, col(column) == first) == 0, model
    assert await _count(fk_session, WorkClaim, col(WorkClaim.task_id) == second) == 1

    # The project: everything, including project-level events (intake changes).
    await delete_project_cascade(fk_session, pid)
    await fk_session.commit()
    assert await fk_session.get(Project, pid) is None
    assert await _count(fk_session, WorkEvent, col(WorkEvent.project_id) == pid) == 0
    assert await _count(fk_session, Gate, col(Gate.project_id) == pid) == 0
    assert await _count(fk_session, WorkClaim) == 0 and await _count(fk_session, TaskArtifact) == 0


async def _orphaned_learning_rows(session: AsyncSession) -> list[str]:
    """Profiles whose project or task is gone, and repository rows whose project is gone. A
    profile's scope is polymorphic (no foreign key), so only a check like this catches one."""
    from app.models.learning import DevProfile, ProjectRepository
    from app.models.lifecycle import ProductFeature

    projects = set((await session.execute(select(Project.id))).scalars().all())
    tasks = set((await session.execute(select(Task.id))).scalars().all())
    features = set((await session.execute(select(ProductFeature.id))).scalars().all())
    alive_by_level = {"project": projects, "task": tasks, "feature": features}
    out: list[str] = []
    for row in (await session.execute(select(DevProfile))).scalars().all():
        if row.scope_id not in alive_by_level[row.scope_level]:
            out.append(f"profile {row.scope_level} {row.scope_id}")
    for repo in (await session.execute(select(ProjectRepository))).scalars().all():
        if repo.project_id not in projects:
            out.append(f"repository {repo.repo} of project {repo.project_id}")
    # The knowledge index's project scope is a plain id too (docs/LEARNING_SUITE.md §9.4).
    from app.models.learning import KnowledgeEntry

    for entry in (await session.execute(select(KnowledgeEntry))).scalars().all():
        if entry.scope_level == "project" and entry.scope_id not in projects:
            out.append(f"knowledge entry {entry.ref} of project {entry.scope_id}")
    # and its shares (a person's share of their own index of that project).
    from app.models.learning import KnowledgeShare

    for share in (await session.execute(select(KnowledgeShare))).scalars().all():
        if share.scope_id not in projects:
            out.append(f"knowledge share {share.id} of project {share.scope_id}")
    return out


@pytest.mark.asyncio
async def test_cascades_clear_the_knowledge_index(fk_session: AsyncSession) -> None:
    """A project's scoped entries go with their component links, and every link to its
    components goes (§9.4, C5). A workspace entry names its components and decision, matched
    per project at read, so it links nothing and keeps its names (§16.12)."""
    from app.models.architecture import ArchitectureComponent, ArchitectureDecision
    from app.models.base import UserRole
    from app.models.doc import DocReference
    from app.models.learning import KnowledgeComponentLink, KnowledgeEntry, KnowledgeShare
    from app.models.user import User
    from app.services import knowledge_index
    from app.services.knowledge_index import EntryIn, PushIn

    admin = User(email="admin@example.com", hashed_password="x", role=UserRole.admin)
    doomed, kept = Project(key="KNO", name="Knowledge"), Project(key="KEP", name="Kept")
    fk_session.add_all([admin, doomed, kept])
    await fk_session.flush()
    assert doomed.id is not None and kept.id is not None
    register = DocReference(url="https://docs.example.com/register", title="Register")
    fk_session.add_all([
        register,
        ArchitectureComponent(project_id=doomed.id, name="Refunds"),
        ArchitectureComponent(project_id=kept.id, name="Search"),
        ArchitectureDecision(project_id=doomed.id, number=1, title="Integers"),
    ])
    await fk_session.flush()

    async def push(project_id: int, scope: str, ref: str, component: str, adr: str | None) -> None:
        await knowledge_index.apply_push(fk_session, user=admin, impersonator=None, push=PushIn(
            project_id=project_id, scope_level=scope, home_doc_id=register.id,
            entries=[EntryIn(ref=ref, kind="house_rule", title=ref, components=[component],
                             adr=adr)]))

    await push(doomed.id, "project", "[ORG:p]", "Refunds", "ADR-1")
    await push(doomed.id, "workspace", "[ORG:g]", "Refunds", "ADR-1")
    await push(kept.id, "project", "[ORG:k]", "Search", None)
    # a personal index of each project, shared
    for project_id, ref in ((doomed.id, "[ORG:mp]"), (kept.id, "[ORG:mk]")):
        await knowledge_index.apply_push(fk_session, user=admin, impersonator=None, push=PushIn(
            project_id=project_id, entries=[EntryIn(ref=ref, kind="house_rule", title=ref)]))
        [view] = await knowledge_index.list_indexes(fk_session, admin, None, project_id)
        assert view.digest is not None
        await knowledge_index.share_index(
            fk_session, user=admin, impersonator=None, project_id=project_id,
            index_key=view.index_key, digest=view.digest)
    await fk_session.commit()
    assert await _count(fk_session, KnowledgeShare) == 2
    assert await _count(fk_session, KnowledgeComponentLink) == 2  # the project entries'

    await delete_project_cascade(fk_session, doomed.id)
    await fk_session.commit()
    rows = {e.ref: e.adr_id for e in (await fk_session.execute(
        select(KnowledgeEntry))).scalars().all()}
    assert rows == {"[ORG:g]": None, "[ORG:k]": None, "[ORG:mk]": None}
    assert [r.scope_id for r in (await fk_session.execute(
        select(KnowledgeShare))).scalars().all()] == [kept.id]
    workspace = (await fk_session.execute(select(KnowledgeEntry).where(
        KnowledgeEntry.ref == "[ORG:g]"))).scalars().one()
    assert workspace.targets == {"components": ["Refunds"], "adr": "ADR-1"}
    assert await _count(fk_session, KnowledgeComponentLink) == 1  # the kept project's
    assert await _orphaned_learning_rows(fk_session) == []


@pytest.mark.asyncio
async def test_cascades_leave_no_profile_or_repository_behind(fk_session: AsyncSession) -> None:
    """The learning suite's rows (docs/LEARNING_SUITE.md §9.4): deleting a task removes its
    profile; deleting a project removes its repository map, its profile and its tasks'."""
    from app.models.learning import DevProfile, ProjectRepository

    await seed.load_seed_data(fk_session, set())
    profiled_tasks = list((await fk_session.execute(select(DevProfile.scope_id).where(
        col(DevProfile.scope_level) == "task"))).scalars().all())
    task_project = dict((await fk_session.execute(
        select(Task.id, Task.project_id).where(col(Task.id).in_(profiled_tasks)))).all())
    profiled = set((await fk_session.execute(select(DevProfile.scope_id).where(
        col(DevProfile.scope_level) == "project"))).scalars().all())
    mapped = set((await fk_session.execute(select(ProjectRepository.project_id))).scalars().all())
    # The project to delete holds a profile, a repository map and a profiled task; the task
    # deleted first is another project's.
    pid = min(profiled & mapped & set(task_project.values()))
    elsewhere = sorted(tid for tid, project_id in task_project.items() if project_id != pid)
    assert elsewhere, "the demo seed profiles tasks in two projects"

    await delete_task_cascade(fk_session, elsewhere[0])
    await fk_session.commit()
    assert await _orphaned_learning_rows(fk_session) == []
    assert await _count(fk_session, DevProfile, col(DevProfile.scope_level) == "task",
                        col(DevProfile.scope_id) == elsewhere[0]) == 0

    project_tasks = set((await fk_session.execute(
        select(Task.id).where(col(Task.project_id) == pid))).scalars().all())
    assert await _count(fk_session, DevProfile, col(DevProfile.scope_level) == "task",
                        col(DevProfile.scope_id).in_(project_tasks)) > 0
    await delete_project_cascade(fk_session, pid)
    await fk_session.commit()
    assert await _orphaned_learning_rows(fk_session) == []
    assert await _count(fk_session, ProjectRepository) > 0  # other projects keep theirs
    assert await _count(fk_session, DevProfile) > 0


async def _feature_world(session: AsyncSession) -> tuple[int, int, int, int]:
    """A project with two features carrying every row the lifecycle adds: stage events, an
    epic, a spec, a draft plan and a decision that name the feature, a feature profile and a
    doc link (docs/LEARNING_SUITE.md §4)."""
    from app.models.architecture import ArchitectureDecision
    from app.models.base import ActorKind, DocLinkEntity, DocScope, FeatureMove, UserRole
    from app.models.doc import DocLink, DocReference
    from app.models.draft import DraftPlan
    from app.models.learning import DevProfile
    from app.models.spec import Spec
    from app.models.user import User
    from app.services import lifecycle_service
    from app.services.lifecycle_service import Actor
    from app.services.workflow import initialise_native_task

    user = User(email="pm@example.com", hashed_password="x", role=UserRole.architect)
    project = Project(key="FEA", name="Features")
    session.add_all([user, project])
    await session.flush()
    assert project.id is not None and user.id is not None
    epic = Task(project_id=project.id, name="Refund epic", type="summary")
    session.add(epic)
    await session.flush()
    story = Task(project_id=project.id, name="Refund story", parent_id=epic.id)
    session.add(story)
    await session.flush()
    await initialise_native_task(session, story, status="To Do", native_enabled=True,
                                 author="test")
    actor = Actor(ActorKind.human.value, user.id)
    ids: list[int] = []
    for title, epic_id in (("Faster refunds", epic.id), ("Gift wrap", None)):
        feature = await lifecycle_service.create(
            session, project, {"title": title, "epic_task_id": epic_id}, actor=actor,
            created_by_user_id=user.id)
        lifecycle_service.record_stage(session, feature, move=FeatureMove.advanced,
                                       actor=actor, to_stage="design")
        assert feature.id is not None
        session.add_all([
            Spec(project_id=project.id, title=f"{title} spec", problem="Slow.",
                 feature_id=feature.id),
            DraftPlan(project_id=project.id, title=f"{title} plan", feature_id=feature.id),
            ArchitectureDecision(project_id=project.id, number=len(ids) + 1,
                                 title=f"{title} ADR", feature_id=feature.id),
            DevProfile(scope_level="feature", scope_id=feature.id, effort="light"),
        ])
        doc = DocReference(url=f"https://docs.example.com/{feature.key}", kind="prd",
                           title=f"{title} PRD", scope_level=DocScope.project,
                           scope_id=project.id)
        session.add(doc)
        await session.flush()
        session.add(DocLink(doc_id=doc.id or 0, entity_type=DocLinkEntity.feature,
                            entity_id=feature.id))
        ids.append(feature.id)
    await session.commit()
    assert epic.id is not None
    return project.id, epic.id, ids[0], ids[1]


@pytest.mark.asyncio
async def test_cascades_clear_the_feature_lifecycle(fk_session: AsyncSession) -> None:
    """Deleting a feature's epic leaves the feature without one; deleting a feature takes its
    events, profile and links and leaves its spec, plan and decision unlinked; deleting the
    project takes the rest (docs/LEARNING_SUITE.md §4.1)."""
    from app.models.architecture import ArchitectureDecision
    from app.models.doc import DocLink
    from app.models.draft import DraftPlan
    from app.models.learning import DevProfile
    from app.models.lifecycle import FeatureStageEvent, ProductFeature
    from app.models.spec import Spec
    from app.services.cascade import delete_feature_cascade

    pid, epic_id, first, second = await _feature_world(fk_session)
    assert (await fk_session.get(ProductFeature, first)).epic_task_id == epic_id  # type: ignore[union-attr]
    assert await _count(fk_session, FeatureStageEvent) == 4

    await delete_task_cascade(fk_session, epic_id)
    await fk_session.commit()
    fk_session.expire_all()
    assert (await fk_session.get(ProductFeature, first)).epic_task_id is None  # type: ignore[union-attr]

    await delete_feature_cascade(fk_session, first)
    await fk_session.commit()
    assert await fk_session.get(ProductFeature, first) is None
    assert await _count(fk_session, FeatureStageEvent,
                        col(FeatureStageEvent.feature_id) == first) == 0
    assert await _count(fk_session, DocLink, col(DocLink.entity_type) == "feature",
                        col(DocLink.entity_id) == first) == 0
    for model in (Spec, DraftPlan, ArchitectureDecision):
        assert await _count(fk_session, model, col(model.feature_id) == first) == 0, model  # type: ignore[attr-defined]
        assert await _count(fk_session, model, col(model.project_id) == pid) == 2, model  # type: ignore[attr-defined]
    assert await _orphaned_learning_rows(fk_session) == []

    await delete_project_cascade(fk_session, pid)
    await fk_session.commit()
    assert await fk_session.get(ProductFeature, second) is None
    for model in (FeatureStageEvent, DevProfile, DocLink, Spec, DraftPlan, ArchitectureDecision):
        assert await _count(fk_session, model) == 0, model


async def _requirements_world(session: AsyncSession) -> dict[str, int]:
    """A project carrying every row C3 adds (docs/LEARNING_SUITE.md §9): stories (one with a
    task), criteria with their verdicts' history, a draft plan whose tasks deliver a story and
    depend on each other, and a client reference for each kind of record."""
    from app.models.base import ClientRefEntity, CriterionStatus, UserRole
    from app.models.draft import DraftDependency, DraftPlan, DraftTask
    from app.models.spec import Spec
    from app.models.user import User
    from app.services import client_refs, specs
    from app.services.workflow import initialise_native_task

    user = User(email="pm@example.com", hashed_password="x", role=UserRole.architect)
    project = Project(key="REQ", name="Requirements")
    session.add_all([user, project])
    await session.flush()
    assert project.id is not None and user.id is not None
    tasks = []
    for name in ("Export", "Email"):
        task = Task(project_id=project.id, name=name)
        session.add(task)
        await session.flush()
        await initialise_native_task(session, task, status="To Do", native_enabled=True,
                                     author="test")
        tasks.append(task)
    spec = Spec(project_id=project.id, title="Refund export", problem="Slow.")
    session.add(spec)
    await session.flush()
    s1 = await specs.add_story(session, spec, title="Export", task_id=tasks[0].id)
    s2 = await specs.add_story(session, spec, title="Email")
    c1 = await specs.add_criterion(session, spec, text="Lists every refund", story_id=s1.id)
    c2 = await specs.add_criterion(session, spec, text="Emails it", story_id=s2.id)
    wide = await specs.add_criterion(session, spec, text="Runs in a minute")
    by = specs.Verdictor(user_id=user.id)
    events = [await specs.set_criterion_status(session, c, CriterionStatus.met, by=by)
              for c in (c1, c2, wide)]
    plan = DraftPlan(project_id=project.id, title="Plan")
    session.add(plan)
    await session.flush()
    d1 = DraftTask(plan_id=plan.id or 0, name="Export", story_id=s1.id, task_id=tasks[0].id)
    d2 = DraftTask(plan_id=plan.id or 0, name="Email", story_id=s2.id, task_id=tasks[1].id)
    session.add_all([d1, d2])
    await session.flush()
    s1.draft_task_id = d1.id
    dep = DraftDependency(plan_id=plan.id or 0, predecessor_id=d1.id or 0,
                          successor_id=d2.id or 0)
    session.add(dep)
    await session.flush()
    from app.models.architecture import ADRComment, ArchitectureDecision
    adr = ArchitectureDecision(project_id=project.id, number=1, title="Queue the export")
    session.add(adr)
    await session.flush()
    comment = ADRComment(adr_id=adr.id or 0, body="Worth a spike.", author_name="PM")
    session.add(comment)
    await session.flush()
    for kind, entity_id in (
        (ClientRefEntity.adr, adr.id), (ClientRefEntity.adr_comment, comment.id),
        (ClientRefEntity.spec, spec.id), (ClientRefEntity.spec_story, s1.id),
        (ClientRefEntity.spec_story, s2.id), (ClientRefEntity.criterion, c1.id),
        (ClientRefEntity.criterion_evidence, events[0].id if events[0] else None),
        (ClientRefEntity.draft_plan, plan.id), (ClientRefEntity.draft_task, d1.id),
        (ClientRefEntity.draft_dependency, dep.id),
    ):
        client_refs.remember(session, client_refs.key(kind, f"{kind.value}-{entity_id}", None),
                             entity_id, user.id, None)
    await session.commit()
    return {"project": project.id, "export": tasks[0].id or 0, "s1": s1.id or 0,
            "s2": s2.id or 0, "d1": d1.id or 0, "d2": d2.id or 0}


@pytest.mark.asyncio
async def test_cascades_clear_requirements_records(fk_session: AsyncSession) -> None:
    """Deleting a story's task leaves the story without one; deleting a story takes its
    criteria and their history; deleting a draft task takes its dependencies; deleting the
    project takes every C3 row and every client reference, a decision's and its thread's posts'
    too (docs/LEARNING_SUITE.md §9.4)."""
    from app.models.client_ref import ClientRef
    from app.models.draft import DraftDependency, DraftPlan, DraftTask
    from app.models.spec import CriterionEvent, SpecCriterion, SpecStory
    from app.services import drafts, specs

    ids = await _requirements_world(fk_session)
    assert await _count(fk_session, CriterionEvent) == 3
    assert await _count(fk_session, ClientRef) == 10

    await delete_task_cascade(fk_session, ids["export"])
    await fk_session.commit()
    fk_session.expire_all()
    s1 = await fk_session.get(SpecStory, ids["s1"])
    d1 = await fk_session.get(DraftTask, ids["d1"])
    assert s1 is not None and s1.task_id is None and s1.draft_task_id == ids["d1"]
    assert d1 is not None and d1.task_id is None

    # A story goes with its criteria and their history; its draft task forgets it.
    s2 = await fk_session.get(SpecStory, ids["s2"])
    assert s2 is not None
    await specs.delete_story(fk_session, s2)
    await fk_session.commit()
    fk_session.expire_all()
    assert await _count(fk_session, SpecCriterion) == 2
    assert await _count(fk_session, CriterionEvent) == 2
    d2 = await fk_session.get(DraftTask, ids["d2"])
    assert d2 is not None and d2.story_id is None
    # A draft task goes with its dependencies; the story it became forgets it.
    d1 = await fk_session.get(DraftTask, ids["d1"])
    assert d1 is not None
    await drafts.delete_task(fk_session, d1)
    await fk_session.commit()
    fk_session.expire_all()
    assert await _count(fk_session, DraftDependency) == 0
    s1 = await fk_session.get(SpecStory, ids["s1"])
    assert s1 is not None and s1.draft_task_id is None

    await delete_project_cascade(fk_session, ids["project"])
    await fk_session.commit()
    for model in (SpecStory, SpecCriterion, CriterionEvent, DraftDependency, DraftTask,
                  DraftPlan, ClientRef):
        assert await _count(fk_session, model) == 0, model
