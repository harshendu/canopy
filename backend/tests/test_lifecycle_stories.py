"""The feature lifecycle reads stories where a feature's specs have them (C3,
docs/LEARNING_SUITE.md §5): each story needs criteria of its own, criteria map to the design,
each story is one unit of the plan, build and review checks (through its task, or standing in
until it has one), and a feature's tasks include what its stories and its finalised plans made
— a mirrored plan's once the reconciliation after a sync links them, and the feature follows
them then.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from app.connectors.jira import JiraConnector
from app.models.base import FeatureMove, TaskType, UserRole
from app.models.draft import DraftPlan, DraftTask
from app.models.lifecycle import ProductFeature
from app.models.project import Project, Task
from app.models.spec import Spec, SpecStory
from app.models.user import User
from app.services import (
    draft_sync,
    lifecycle,
    lifecycle_service,
    specs,
    tracker_sync,
    work_service,
    workflow,
)
from app.services.lifecycle import (
    CriterionInput,
    FeatureInputs,
    SpecInput,
    SpecStoryInput,
    StoryInput,
)
from app.services.tracker_types import WorkItem
from tests.helpers import bind_project, jira_connection

NOW = datetime(2026, 6, 1, 12, 0)


def _inputs(stage: str, **fields: Any) -> FeatureInputs:
    return FeatureInputs(key="PAY-F1", title="Refund export", stage=stage, state="active",
                         stage_entered_at=NOW - timedelta(days=2), **fields)


def _check(inputs: FeatureInputs, stage: str, key: str) -> lifecycle.CheckResult:
    return next(r for r in lifecycle.evaluate(inputs, stage) if r.key == key)


def _spec(criteria: list[CriterionInput], stories: list[SpecStoryInput]) -> SpecInput:
    return SpecInput(1, "Refund export", "approved", criteria=criteria, stories=stories)


def test_each_story_needs_criteria_of_its_own() -> None:
    stories = [SpecStoryInput(1, "S-1", "Export"), SpecStoryInput(2, "S-2", "Email")]
    wide = CriterionInput(10, "Runs in a minute", "open", ref="AC-0.1")
    first = CriterionInput(11, "Lists every refund", "open", ref="AC-1.1", story_id=1)
    inputs = _inputs("requirements", specs=[_spec([wide, first], stories)])
    result = _check(inputs, "requirements", "stories_have_criteria")
    assert (result.status, result.detail) == ("fail", "S-2 has no acceptance criteria.")
    assert ("S-2", "story", 2) in [(e.label, e.kind, e.id) for e in result.evidence]
    second = CriterionInput(12, "Emails the file", "open", ref="AC-2.1", story_id=2)
    inputs = _inputs("requirements", specs=[_spec([wide, first, second], stories)])
    result = _check(inputs, "requirements", "stories_have_criteria")
    assert (result.status, result.detail) == ("pass", "3 criteria over 2 stories.")


def test_criteria_map_to_the_design() -> None:
    assert _check(_inputs("design", specs=[_spec([], [])]), "design",
                  "criteria_mapped").status == "n/a"
    mapped = CriterionInput(1, "a", "open", ref="AC-1", design_ref="§3.2")
    loose = CriterionInput(2, "b", "open", ref="AC-2")
    result = _check(_inputs("design", specs=[_spec([mapped, loose], [])]), "design",
                    "criteria_mapped")
    assert (result.status, result.detail) == (
        "fail", "1 of 2 criteria map to the design; not yet AC-2.")
    loose.design_ref = "D-1"
    result = _check(_inputs("design", specs=[_spec([mapped, loose], [])]), "design",
                    "criteria_mapped")
    assert (result.status, result.detail) == ("pass", "Each of the 2 criteria maps to the design.")


def _story_world() -> FeatureInputs:
    stories = [SpecStoryInput(1, "S-1", "Export", task_id=10),
               SpecStoryInput(2, "S-2", "Email"),
               SpecStoryInput(3, "S-3", "Archive", task_id=12)]
    tasks = [
        StoryInput(10, "PAY-10", "Export job", category="in_progress"),
        StoryInput(12, "PAY-12", "Archive job", category="cancelled"),
        StoryInput(13, "PAY-13", "Runbook", category="done"),  # no story's: not a unit
    ]
    return _inputs("plan", specs=[_spec([], stories)], stories=tasks)


def test_stories_are_the_units_where_specs_have_them() -> None:
    inputs = _story_world()
    units = inputs.live_stories
    # S-1 through its task; S-2 stands in with none; S-3's task was cancelled, so it drops out.
    assert [(u.label, u.has_task) for u in units] == [("S-1 (PAY-10)", True), ("S-2", False)]
    assert [t.id for t in inputs.live_tasks] == [10, 13]
    result = _check(inputs, "plan", "stories_have_tasks")
    assert (result.status, result.detail) == ("fail", "S-2 has no task yet.")
    assert [(e.kind, e.id) for e in result.evidence] == [("story", 2)]
    built = _check(inputs, "build", "stories_built")
    assert (built.status, built.detail) == ("fail", "0 of 2 built; waiting on S-1 (PAY-10), S-2.")
    # Canopy follows the stories: one has started, so the plan moves to build.
    assert lifecycle.follow_target(inputs) == "build"
    # A story behind the feature with no task yet has no task to name.
    later = _inputs("verify", specs=inputs.specs, stories=inputs.stories)
    assert [(b.task_id, b.label, b.where) for b in lifecycle.behind(later)] == [
        (10, "S-1 (PAY-10)", "build"), (None, "S-2", "build")]


def test_without_stories_the_tasks_are_the_units() -> None:
    tasks = [StoryInput(10, "PAY-10", "Export job", category="done"),
             StoryInput(11, "PAY-11", "Old idea", category="cancelled")]
    inputs = _inputs("build", specs=[_spec([], [])], stories=tasks)
    assert [u.id for u in inputs.live_stories] == [10]
    assert _check(inputs, "plan", "stories_have_tasks").detail == "1 task."
    assert _check(inputs, "build", "stories_built").detail == "All 1 built."


# --------------------------------------------------------------------------- #
# Stored: a feature's tasks through its stories and its plans
# --------------------------------------------------------------------------- #


async def test_a_features_tasks_come_from_its_stories_and_its_plans(db_session: Any) -> None:
    user = User(email="arch@example.com", hashed_password="x", role=UserRole.architect)
    db_session.add(user)
    project = Project(key="PAY", name="Payments")
    db_session.add(project)
    await db_session.flush()
    arch = await work_service.caller_for(db_session, user, None, is_agent=False)
    feature = await lifecycle_service.create_feature(
        db_session, project, arch, {"title": "Refund export", "idea": "Refunds take a week"})
    await db_session.flush()

    async def task(name: str) -> Task:
        made = Task(project_id=project.id or 0, name=name, type=TaskType.task)
        db_session.add(made)
        await db_session.flush()
        await workflow.initialise_native_task(db_session, made, status=None,
                                              native_enabled=True, author="test")
        return made

    spec = Spec(project_id=project.id or 0, title="Refund export", problem="p",
                feature_id=feature.id)
    db_session.add(spec)
    await db_session.flush()
    story_task, plan_task, stranger = await task("Export"), await task("Runbook"), await task("x")
    await specs.add_story(db_session, spec, title="Export", task_id=story_task.id)
    # A finalised plan of the feature made a task that implements no spec of it.
    plan = DraftPlan(project_id=project.id or 0, title="Plan", feature_id=feature.id,
                     status="synced")
    db_session.add(plan)
    await db_session.flush()
    db_session.add(DraftTask(plan_id=plan.id or 0, name="Runbook", task_id=plan_task.id))
    await db_session.flush()

    names = {t.name for t in await lifecycle_service.feature_tasks(db_session, feature)}
    assert names == {"Export", "Runbook"}
    assert stranger.name not in names
    hit = await lifecycle_service.features_for_task(db_session, plan_task)
    assert [f.id for f in hit] == [feature.id]
    loaded = await lifecycle_service.load(db_session, feature)
    assert [s.ref for s in loaded.inputs.spec_stories] == ["S-1"]
    assert [u.label for u in loaded.inputs.live_stories] == ["S-1 (PAY-1)"]


async def test_a_feature_follows_the_stories_a_reconciliation_links(
    db_session: Any, monkeypatch: Any
) -> None:
    """A mirrored plan's task is the feature's once the reconciliation after the sync links it
    to its story: the feature follows it in that same pass, not at some later sync."""
    user = User(email="arch@example.com", hashed_password="x", role=UserRole.architect)
    db_session.add(user)
    project = Project(key="PLAT", name="Platform")
    db_session.add(project)
    await db_session.flush()
    arch = await work_service.caller_for(db_session, user, None, is_agent=False)
    connection = await jira_connection(db_session)
    await bind_project(db_session, connection, project.id or 0, {"project_key": "PLAT"})
    feature = await lifecycle_service.create_feature(
        db_session, project, arch, {"title": "Sign-in", "idea": "People forget passwords"})
    await db_session.flush()
    lifecycle_service.record_stage(db_session, feature, move=FeatureMove.advanced,
                                   actor=lifecycle_service.SYSTEM, to_stage="plan")
    spec = Spec(project_id=project.id or 0, title="Sign-in", problem="p",
                feature_id=feature.id)
    db_session.add(spec)
    await db_session.flush()
    story = await specs.add_story(db_session, spec, title="Log in")
    plan = DraftPlan(project_id=project.id or 0, title="Sign-in plan", feature_id=feature.id)
    db_session.add(plan)
    await db_session.flush()
    db_session.add(DraftTask(plan_id=plan.id or 0, name="Login", story_id=story.id,
                             estimate_days=2))
    await db_session.commit()

    async def create_issue(self: Any, **_: Any) -> dict[str, str]:
        return {"id": "1001", "key": "PLAT-1"}

    monkeypatch.setattr(JiraConnector, "_create_issue", create_issue)
    result = await draft_sync.finalize_plan(db_session, plan.id or 0, connection_id=None,
                                            user_id=user.id, author="arch", person=arch)
    assert result.mode == "tracker" and result.created == 1
    ids = (feature.id, story.id, project.id)

    # The sync brings the item back, already started.
    await tracker_sync.ingest_items(db_session, connection, [WorkItem(
        external_id="1001", key="PLAT-1", title="Login", status_name="In Progress",
        status_category="in_progress")], project_id=ids[2])
    db_session.expire_all()
    linked = await db_session.get(SpecStory, ids[1])
    assert linked is not None and linked.task_id is not None
    followed = await db_session.get(ProductFeature, ids[0])
    assert followed is not None and followed.stage == "build"
