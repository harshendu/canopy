"""Requirements as records (C3, docs/LEARNING_SUITE.md §5.1 and §5.2): stories on a spec, the
references stories and criteria take, a story's task, and what a task's sign-off reads
(`criteria_met`, per story)."""

from __future__ import annotations

from typing import Any

import pytest
from sqlmodel import select

from app.models.base import CriterionStatus, TaskType, UserRole
from app.models.draft import DraftPlan, DraftTask
from app.models.project import Project, Task
from app.models.spec import CriterionEvent, Spec, SpecCriterion, SpecStory
from app.models.user import User
from app.services import policy_service, specs, workflow
from app.services.specs import SpecError, Verdictor

# --------------------------------------------------------------------------- #
# Pure
# --------------------------------------------------------------------------- #


def test_story_references_count_up() -> None:
    assert specs.next_story_ref([]) == "S-1"
    assert specs.next_story_ref(["S-1", "S-3", "custom"]) == "S-4"


def test_criterion_references_follow_their_story() -> None:
    # A story's criteria: AC-<story>.<n>; feature-wide on a spec with stories: AC-0.<n>.
    assert specs.next_criterion_ref([], "S-2", has_stories=True) == "AC-2.1"
    assert specs.next_criterion_ref(["AC-2.1", "AC-2.2", "AC-1.5"], "S-2",
                                    has_stories=True) == "AC-2.3"
    assert specs.next_criterion_ref(["AC-2.1"], None, has_stories=True) == "AC-0.1"
    # A story whose reference is not S-<n> counts as feature-local 0.
    assert specs.next_criterion_ref([], "LOGIN", has_stories=True) == "AC-0.1"
    # A spec without stories: AC-<n>, as the suite numbers them.
    assert specs.next_criterion_ref(["AC-1", "AC-2"], None, has_stories=False) == "AC-3"


def test_a_narrative_from_its_parts() -> None:
    assert specs.narrative("shopper", "to see my refund", "I stop calling support") == (
        "As a shopper, I want to see my refund, so that I stop calling support.")
    assert specs.narrative(None, "a CSV export", None) == "I want a CSV export."
    assert specs.narrative("admin", "a switch", None) == "As an admin, I want a switch."
    assert specs.narrative("user", "a switch", None) == "As a user, I want a switch."
    assert specs.narrative("the owner", "a switch", None) == "As the owner, I want a switch."
    assert specs.narrative(None, None, " ") is None


def test_a_reference_is_checked() -> None:
    assert specs.check_ref(" S-2 ") == "S-2"
    with pytest.raises(SpecError) as raised:
        specs.check_ref("-bad ref")
    assert raised.value.code == "invalid_ref"


# --------------------------------------------------------------------------- #
# Stored
# --------------------------------------------------------------------------- #


async def _world(session: Any) -> dict[str, Any]:
    user = User(email="arch@example.com", hashed_password="x", role=UserRole.architect)
    project = Project(key="PAY", name="Payments")
    other = Project(key="OPS", name="Operations")
    session.add_all([user, project, other])
    await session.flush()
    spec = Spec(project_id=project.id or 0, title="Refund export", problem="Refunds are slow")
    session.add(spec)
    await session.flush()
    return {"user": user, "project": project, "other": other, "spec": spec}


async def _task(session: Any, project: Project, name: str, *, summary: bool = False) -> Task:
    task = Task(project_id=project.id or 0, name=name,
                type=TaskType.summary if summary else TaskType.task)
    session.add(task)
    await session.flush()
    await workflow.initialise_native_task(session, task, status=None, native_enabled=True,
                                          author="test")
    await session.flush()
    return task


async def test_stories_take_references_and_their_criteria_follow(db_session: Any) -> None:
    w = await _world(db_session)
    spec = w["spec"]
    s1 = await specs.add_story(db_session, spec, title="See a refund",
                               narrative_text=specs.narrative("shopper", "to see it", None))
    s2 = await specs.add_story(db_session, spec, title="Export refunds", priority="should")
    assert (s1.ref, s2.ref, s2.priority, s2.sort_order) == ("S-1", "S-2", "should", 1)
    with pytest.raises(SpecError) as raised:
        await specs.add_story(db_session, spec, title="Again", ref="S-2")
    assert (raised.value.code, raised.value.status_code) == ("ref_taken", 409)
    with pytest.raises(SpecError) as raised:
        await specs.add_story(db_session, spec, title="Bad", priority="urgent")
    assert raised.value.code == "invalid_field"

    a = await specs.add_criterion(db_session, spec, text="Shows the amount",
                                  story_id=s2.id)
    b = await specs.add_criterion(db_session, spec, text="Shows the date", story_id=s2.id,
                                  priority="could", design_ref="D-1")
    wide = await specs.add_criterion(db_session, spec, text="Loads in 200 ms",
                                     kind="non_functional")
    assert (a.ref, b.ref, wide.ref) == ("AC-2.1", "AC-2.2", "AC-0.1")
    assert (wide.story_id, wide.kind, b.design_ref) == (None, "non_functional", "D-1")
    # A criterion's priority is its own, or its story's.
    assert specs.effective_priority(a, s2) == "should"
    assert specs.effective_priority(b, s2) == "could"
    assert specs.effective_priority(wide, None) is None
    with pytest.raises(SpecError) as raised:
        await specs.add_criterion(db_session, spec, text="Dup", ref="AC-2.1")
    assert raised.value.code == "ref_taken"
    # A story of another spec is refused.
    other_spec = Spec(project_id=w["project"].id or 0, title="Other", problem="p")
    db_session.add(other_spec)
    await db_session.flush()
    with pytest.raises(SpecError) as raised:
        await specs.add_criterion(db_session, other_spec, text="x", story_id=s1.id)
    assert raised.value.code == "invalid_story"
    # Editing never touches the verdict.
    await specs.update_criterion(db_session, a, {"story_id": s1.id, "ref": "AC-1.1",
                                                 "kind": "functional", "priority": None})
    assert (a.story_id, a.ref, a.status) == (s1.id, "AC-1.1", CriterionStatus.open)


async def test_a_spec_without_stories_numbers_as_before(db_session: Any) -> None:
    w = await _world(db_session)
    first = await specs.add_criterion(db_session, w["spec"], text="One")
    second = await specs.add_criterion(db_session, w["spec"], text="Two")
    assert (first.ref, second.ref) == ("AC-1", "AC-2")


async def test_a_storys_task(db_session: Any) -> None:
    w = await _world(db_session)
    spec = w["spec"]
    task = await _task(db_session, w["project"], "Export the CSV")
    epic = await _task(db_session, w["project"], "Refund epic", summary=True)
    elsewhere = await _task(db_session, w["other"], "Other project")
    story = await specs.add_story(db_session, spec, title="Export", task_id=task.id)
    # Giving a story its task makes the task implement the spec.
    assert (story.task_id, task.spec_id) == (task.id, spec.id)
    for bad in (epic.id, elsewhere.id):
        with pytest.raises(SpecError) as raised:
            await specs.update_story(db_session, story, {"task_id": bad})
        assert raised.value.code == "invalid_task"
    other_spec = Spec(project_id=w["project"].id or 0, title="Other", problem="p")
    db_session.add(other_spec)
    await db_session.flush()
    with pytest.raises(SpecError) as raised:
        await specs.add_story(db_session, other_spec, title="Taken", task_id=task.id)
    assert raised.value.message == "That task implements another spec."
    await specs.update_story(db_session, story, {"task_id": None, "title": "Export v2"})
    assert (story.task_id, story.title) == (None, "Export v2")


async def test_criteria_met_reads_the_storys_criteria(db_session: Any) -> None:
    """The stage policy's `criteria_met` reads, for a story's task, that story's criteria;
    feature-wide criteria are the feature's verify stage's; a spec without stories reads every
    criterion, as before C3 (docs/LEARNING_SUITE.md §5.2)."""
    w = await _world(db_session)
    spec = w["spec"]
    t1 = await _task(db_session, w["project"], "See a refund")
    t2 = await _task(db_session, w["project"], "Export refunds")
    loose = await _task(db_session, w["project"], "Tidy up")
    loose.spec_id = spec.id
    s1 = await specs.add_story(db_session, spec, title="See", task_id=t1.id)
    s2 = await specs.add_story(db_session, spec, title="Export", task_id=t2.id)
    c1 = await specs.add_criterion(db_session, spec, text="Shows it", story_id=s1.id)
    c2 = await specs.add_criterion(db_session, spec, text="Exports it", story_id=s2.id)
    await specs.add_criterion(db_session, spec, text="Fast")  # feature-wide
    verdict = Verdictor(user_id=w["user"].id)
    await specs.set_criterion_status(db_session, c1, CriterionStatus.met, by=verdict)
    assert [c.id for c in await specs.criteria_for_task(db_session, t1)] == [c1.id]
    assert [c.id for c in await specs.criteria_for_task(db_session, t2)] == [c2.id]
    assert await specs.criteria_for_task(db_session, loose) == []
    pipeline = await policy_service.resolve_pipeline(db_session, w["project"])
    ctx = await policy_service.evaluation_context(db_session, t1, pipeline, actor="agent")
    assert list(ctx.criteria) == ["met"]
    ctx = await policy_service.evaluation_context(db_session, t2, pipeline, actor="agent")
    assert list(ctx.criteria) == ["open"]

    # Without stories: every criterion.
    plain = Spec(project_id=w["project"].id or 0, title="Plain", problem="p")
    db_session.add(plain)
    await db_session.flush()
    t3 = await _task(db_session, w["project"], "Plain work")
    t3.spec_id = plain.id
    await specs.add_criterion(db_session, plain, text="One")
    await specs.add_criterion(db_session, plain, text="Two")
    ctx = await policy_service.evaluation_context(db_session, t3, pipeline, actor="agent")
    assert list(ctx.criteria) == ["open", "open"]


async def test_deleting_a_story_takes_its_criteria_and_their_history(db_session: Any) -> None:
    w = await _world(db_session)
    spec = w["spec"]
    story = await specs.add_story(db_session, spec, title="Export")
    kept = await specs.add_criterion(db_session, spec, text="Fast")
    gone = await specs.add_criterion(db_session, spec, text="Exports", story_id=story.id)
    await specs.set_criterion_status(db_session, gone, "met", by=Verdictor(),
                                     evidence_url="https://ci.example.com/run/1")
    plan = DraftPlan(project_id=w["project"].id or 0, title="Plan")
    db_session.add(plan)
    await db_session.flush()
    draft = DraftTask(plan_id=plan.id or 0, name="Export", story_id=story.id)
    db_session.add(draft)
    await db_session.flush()
    await specs.delete_story(db_session, story)
    await db_session.flush()
    left = (await db_session.execute(select(SpecCriterion))).scalars().all()
    assert [c.id for c in left] == [kept.id]
    assert (await db_session.execute(select(CriterionEvent))).scalars().all() == []
    await db_session.refresh(draft)
    assert draft.story_id is None
    # A spec's records go child before parent.
    await specs.add_story(db_session, spec, title="Again")
    await specs.delete_records(db_session, [spec.id])
    await db_session.flush()
    assert (await db_session.execute(select(SpecStory))).scalars().all() == []
    assert (await db_session.execute(select(SpecCriterion))).scalars().all() == []


async def test_the_brief_names_the_story_and_its_criteria_first(db_session: Any) -> None:
    """The brief's intent (docs/LEARNING_SUITE.md §5.1): the story the task delivers, then its
    own criteria, the feature-wide ones and the other stories' as context; a task on a spec
    with stories that delivers none is told so."""
    from app.services import work_brief

    w = await _world(db_session)
    spec = w["spec"]
    t1 = await _task(db_session, w["project"], "Export refunds")
    t2 = await _task(db_session, w["project"], "Email the export")
    loose = await _task(db_session, w["project"], "Tidy up")
    loose.spec_id = spec.id
    s1 = await specs.add_story(db_session, spec, title="Export", task_id=t1.id,
                               narrative_text="As a finance lead, I want an export.")
    s2 = await specs.add_story(db_session, spec, title="Email", task_id=t2.id, priority="should")
    await specs.add_criterion(db_session, spec, text="Emails it", story_id=s2.id)
    await specs.add_criterion(db_session, spec, text="Fast", kind="non_functional")
    await specs.add_criterion(db_session, spec, text="Lists every refund", story_id=s1.id)
    await db_session.flush()

    intent = (await work_brief.build_brief(db_session, t1, "implementer"))["intent"]
    assert intent["story"] == {"id": s1.id, "ref": "S-1", "title": "Export",
                               "narrative": "As a finance lead, I want an export.",
                               "priority": "must"}
    assert [(c["ref"], c["story"], c["kind"], c["priority"]) for c in intent["criteria"]] == [
        ("AC-1.1", "S-1", "functional", "must"),
        ("AC-0.1", None, "non_functional", None),
        ("AC-2.1", "S-2", "functional", "should"),
    ]
    other = (await work_brief.build_brief(db_session, loose, "implementer"))["intent"]
    assert other["story"] is None and "delivers none of them" in other["note"]
