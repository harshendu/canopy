"""The feature lifecycle, stored — docs/LEARNING_SUITE.md §4.

Keys per project, who may make each move (§4.4, §4.5), the waivers a person alone gives,
canopy following the stories through a board move, a sync and a hand-off, the alerts and the
notification, a `feature` proposal item, the feature's profile layer, a finalised plan's epic,
and deleting a feature.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlmodel import col

from app.models.architecture import ArchitectureDecision
from app.models.base import (
    ArtifactKind,
    DocLinkEntity,
    DocScope,
    FeatureMove,
    ProposalAction,
    ProposalEntity,
    ProposalScope,
    Provider,
    SuiteMode,
    TaskType,
    UserRole,
    utcnow,
)
from app.models.doc import DocLink, DocReference
from app.models.draft import DraftPlan, DraftTask
from app.models.feature import FeatureFlag
from app.models.integration import PullRequest
from app.models.learning import DevProfile
from app.models.lifecycle import FeatureStageEvent, ProductFeature
from app.models.notify import OutboundWebhook, OutboxMessage
from app.models.outcome import Outcome
from app.models.project import Project, Task
from app.models.proposal import Proposal, ProposalItem
from app.models.spec import Spec
from app.models.team import Engineer
from app.models.user import User
from app.services import (
    access,
    alerts,
    cascade,
    design_docs,
    dev_profile_service,
    draft_sync,
    ingest,
    learning_suite,
    lifecycle,
    lifecycle_service,
    notify,
    proposals,
    work_service,
    workflow,
)
from app.services.learning_suite import SuiteError
from app.services.lifecycle_service import LifecycleError
from app.services.work_service import Caller


async def _user(session: Any, email: str, role: UserRole) -> User:
    user = User(email=email, hashed_password="x", role=role, full_name=email.split("@")[0])
    session.add(user)
    await session.flush()
    return user


async def _world(session: Any) -> dict[str, Any]:
    """A project, an architect who plans it, an engineer who owns features, another
    engineer, a viewer and an admin."""
    admin = await _user(session, "admin@example.com", UserRole.admin)
    architect = await _user(session, "arch@example.com", UserRole.architect)
    dev = await _user(session, "dev@example.com", UserRole.engineer)
    other = await _user(session, "other@example.com", UserRole.engineer)
    viewer = await _user(session, "viewer@example.com", UserRole.viewer)
    dana = Engineer(name="Dana", email="dev@example.com", user_id=dev.id)
    omar = Engineer(name="Omar", email="other@example.com", user_id=other.id)
    session.add_all([dana, omar])
    project = Project(key="PAY", name="Payments")
    session.add(project)
    await session.flush()
    return {
        "project": project, "admin": admin, "architect": architect, "dev_user": dev,
        "dana": dana, "omar": omar,
        "arch": await work_service.caller_for(session, architect, None, is_agent=False),
        "arch_agent": await work_service.caller_for(session, architect, None, is_agent=True),
        "dev": await work_service.caller_for(session, dev, None, is_agent=False),
        "dev_agent": await work_service.caller_for(session, dev, None, is_agent=True),
        "other": await work_service.caller_for(session, other, None, is_agent=False),
        "viewer": await work_service.caller_for(session, viewer, None, is_agent=False),
    }


async def _feature(session: Any, w: dict[str, Any], caller: Caller | None = None,
                   **fields: Any) -> ProductFeature:
    values = {"title": "Refund export", "idea": "Refunds take a week", **fields}
    feature = await lifecycle_service.create_feature(session, w["project"], caller or w["dev"],
                                                     values)
    await session.flush()
    return feature


async def _gate_off(session: Any, key: str = "planning.lifecycle") -> None:
    session.add(FeatureFlag(key=key, enabled=False))
    await session.flush()


async def _events(session: Any, feature: ProductFeature) -> list[FeatureStageEvent]:
    return list((await session.execute(
        select(FeatureStageEvent).where(FeatureStageEvent.feature_id == feature.id)
        .order_by(col(FeatureStageEvent.id))
    )).scalars().all())


async def _native_task(session: Any, project: Project, name: str, *,
                       parent: Task | None = None, summary: bool = False) -> Task:
    task = Task(project_id=project.id or 0, name=name,
                type=TaskType.summary if summary else TaskType.task,
                parent_id=parent.id if parent is not None else None)
    session.add(task)
    await session.flush()
    await workflow.initialise_native_task(session, task, status=None, native_enabled=True,
                                          author="test")
    await session.flush()
    return task


async def _at(session: Any, feature: ProductFeature, stage: str) -> None:
    """Put a feature at a stage (a person's reopen-free shortcut through the one writer)."""
    lifecycle_service.record_stage(
        session, feature, move=FeatureMove.advanced, actor=lifecycle_service.SYSTEM,
        to_stage=stage)
    await session.flush()


# --------------------------------------------------------------------------- #
# Creating and editing
# --------------------------------------------------------------------------- #


async def test_keys_per_project_and_the_created_event(db_session: Any) -> None:
    w = await _world(db_session)
    first = await _feature(db_session, w)
    second = await _feature(db_session, w, title="Partial refunds")
    assert (first.key, first.number, second.key, second.number) == ("PAY-F1", 1, "PAY-F2", 2)
    assert (first.stage, first.state) == ("idea", "active")
    assert first.owner_engineer_id == w["dana"].id  # the creator's engineer, by default
    events = await _events(db_session, first)
    assert [(e.move, e.to_stage, e.actor_kind, e.user_id) for e in events] == [
        ("created", "idea", "human", w["dev_user"].id)]
    found = await lifecycle_service.find(db_session, "pay-f2")
    assert found is not None and found.id == second.id


async def test_retime_dates_the_moves_and_changes_no_stage_or_state(db_session: Any) -> None:
    w = await _world(db_session)
    feature = await _feature(db_session, w)
    await _at(db_session, feature, "requirements")
    lifecycle_service.record_stage(db_session, feature, move=FeatureMove.paused,
                                   actor=lifecycle_service.SYSTEM, to_state="paused")
    await db_session.flush()
    events = await _events(db_session, feature)
    then = utcnow() - timedelta(days=9)
    times = [then, then + timedelta(days=2), then + timedelta(days=3)]
    lifecycle_service.retime(feature, events, times)
    assert (feature.stage, feature.state) == ("requirements", "paused")
    assert [e.at for e in events] == times
    assert feature.stage_entered_at == times[1]  # the pause did not enter a stage
    assert feature.closed_at is None


async def test_who_adds_and_edits_an_idea(db_session: Any) -> None:
    w = await _world(db_session)
    with pytest.raises(LifecycleError) as raised:
        await _feature(db_session, w, w["viewer"])
    assert raised.value.status_code == 403
    feature = await _feature(db_session, w)  # Dana's
    await lifecycle_service.update_feature(db_session, feature, w["dev_agent"],
                                           {"size": "m", "for_whom": "Support"})
    assert feature.size == "m" and feature.for_whom == "Support"
    with pytest.raises(LifecycleError) as raised:
        await lifecycle_service.update_feature(db_session, feature, w["other"], {"size": "s"})
    assert raised.value.code == "not_permitted"
    await lifecycle_service.update_feature(db_session, feature, w["arch"], {"size": "s"})
    for bad in ({"stage": "build"}, {"size": "huge"}, {"title": "  "},
                {"source_url": "javascript:alert(1)"}, {"owner_engineer_id": 999}):
        with pytest.raises(LifecycleError) as raised:
            await lifecycle_service.update_feature(db_session, feature, w["arch"], bad)
        assert raised.value.status_code == 422, bad
    # An outcome of another project is not this feature's bet.
    other = Project(key="OPS", name="Ops")
    db_session.add(other)
    await db_session.flush()
    bet = Outcome(scope_level="project", scope_id=other.id or 0, statement="Fewer pages")
    db_session.add(bet)
    await db_session.flush()
    with pytest.raises(LifecycleError):
        await lifecycle_service.update_feature(db_session, feature, w["arch"],
                                               {"outcome_id": bet.id})


async def test_an_epic_is_one_features(db_session: Any) -> None:
    w = await _world(db_session)
    epic = await _native_task(db_session, w["project"], "Refund epic", summary=True)
    leaf = await _native_task(db_session, w["project"], "A story", parent=epic)
    first = await _feature(db_session, w)
    second = await _feature(db_session, w, title="Other")
    await lifecycle_service.update_feature(db_session, first, w["arch"],
                                           {"epic_task_id": epic.id})
    with pytest.raises(LifecycleError) as raised:
        await lifecycle_service.update_feature(db_session, second, w["arch"],
                                               {"epic_task_id": epic.id})
    assert raised.value.code == "epic_taken"
    with pytest.raises(LifecycleError):
        await lifecycle_service.update_feature(db_session, second, w["arch"],
                                               {"epic_task_id": leaf.id})  # not a summary
    assert [t.id for t in await lifecycle_service.feature_tasks(db_session, first)] == [leaf.id]
    assert [f.id for f in await lifecycle_service.features_for_task(db_session, leaf)] == [
        first.id]


# --------------------------------------------------------------------------- #
# Moves
# --------------------------------------------------------------------------- #


async def test_advance_records_failing_checks_at_medium(db_session: Any) -> None:
    w = await _world(db_session)
    feature = await _feature(db_session, w, no_outcome=False)
    result = await lifecycle_service.advance(db_session, feature, w["dev_agent"])
    assert feature.stage == "requirements"
    assert [c.key for c in result.recorded] == ["outcome_named"]
    event = (await _events(db_session, feature))[-1]
    assert (event.move, event.from_stage, event.to_stage, event.actor_kind) == (
        "advanced", "idea", "requirements", "agent")
    assert {c["key"]: c["status"] for c in event.checks}["outcome_named"] == "fail"


async def test_skipping_needs_waivers_and_a_door_never_opens(db_session: Any) -> None:
    w = await _world(db_session)
    feature = await _feature(db_session, w, no_outcome=True)
    with pytest.raises(LifecycleError) as raised:
        await lifecycle_service.advance(db_session, feature, w["dev"], target="design")
    assert raised.value.code == "exit_checks_failing" and raised.value.status_code == 409
    blocking = {c["key"] for c in raised.value.extra["checks"]}
    assert "prd_registered" in blocking
    reasons = {key: "A one-pager in the ticket" for key in blocking if key != "prd_approved"}
    result = await lifecycle_service.advance(db_session, feature, w["dev"], target="design",
                                             waivers=reasons, go_on=True)
    assert feature.stage == "design"
    kinds = {wv["check"]: wv["kind"] for wv in result.event.waived}
    assert kinds["prd_approved"] == "go_on" and kinds["prd_registered"] == "waiver"
    assert all(wv["by_user_id"] == w["dev_user"].id for wv in result.event.waived)
    # A one-way decision that no person settled holds the design, whatever is waived.
    db_session.add(ArchitectureDecision(project_id=w["project"].id or 0, number=1,
                                        title="Ledger store", status="proposed",
                                        reversibility="one_way", feature_id=feature.id))
    await db_session.flush()
    with pytest.raises(LifecycleError) as raised:
        await lifecycle_service.advance(
            db_session, feature, w["arch"], go_on=True,
            waivers={"one_way_decisions_accepted": "urgent", "design_registered": "later",
                     "components_known": "later"})
    assert [c["key"] for c in raised.value.extra["checks"]] == ["one_way_decisions_accepted"]


async def test_a_blocking_check_is_waived_by_a_person_only(db_session: Any) -> None:
    w = await _world(db_session)
    await learning_suite.set_mode(db_session, SuiteMode.connected, w["admin"])
    feature = await _feature(db_session, w, owner_engineer_id=None)
    feature.owner_engineer_id = None
    db_session.add(DevProfile(scope_level="feature", scope_id=feature.id or 0,
                              stages={"idea": "heavy"}))
    await db_session.flush()
    with pytest.raises(LifecycleError) as raised:
        await lifecycle_service.advance(db_session, feature, w["arch_agent"])
    assert raised.value.code == "exit_checks_failing"
    assert {c["key"] for c in raised.value.extra["checks"]} == {"owner_set", "outcome_named"}
    reasons = {"owner_set": "Named at kickoff", "outcome_named": "Decided next week"}
    with pytest.raises(LifecycleError) as raised:
        await lifecycle_service.advance(db_session, feature, w["arch_agent"], waivers=reasons)
    assert raised.value.code == "human_only" and raised.value.status_code == 403
    assert feature.stage == "idea"
    result = await lifecycle_service.advance(db_session, feature, w["arch"], waivers=reasons)
    assert feature.stage == "requirements"
    assert {wv["check"] for wv in result.event.waived} == set(reasons)


async def test_reopen_pause_resume_close_and_abandon(db_session: Any) -> None:
    w = await _world(db_session)
    feature = await _feature(db_session, w, no_outcome=True)
    await _at(db_session, feature, "design")
    with pytest.raises(LifecycleError) as raised:
        await lifecycle_service.reopen(db_session, feature, w["dev"], target="requirements",
                                       reason=" ")
    assert raised.value.code == "reason_required"
    with pytest.raises(LifecycleError) as raised:
        await lifecycle_service.reopen(db_session, feature, w["dev"], target="build",
                                       reason="no")
    assert raised.value.code == "invalid_target"
    await lifecycle_service.reopen(db_session, feature, w["dev_agent"], target="requirements",
                                   reason="The PRD missed partial refunds")
    assert feature.stage == "requirements"
    await lifecycle_service.set_state(db_session, feature, w["dev"], action="pause")
    assert feature.state == "paused"
    with pytest.raises(LifecycleError) as raised:
        await lifecycle_service.advance(db_session, feature, w["dev"])
    assert raised.value.code == "feature_not_active"
    await lifecycle_service.set_state(db_session, feature, w["dev"], action="resume")
    with pytest.raises(LifecycleError) as raised:
        await lifecycle_service.set_state(db_session, feature, w["dev"], action="close")
    assert raised.value.code == "not_in_learn"
    with pytest.raises(LifecycleError) as raised:
        await lifecycle_service.set_state(db_session, feature, w["dev_agent"], action="abandon",
                                          reason="Superseded")
    assert raised.value.code == "human_only"
    with pytest.raises(LifecycleError) as raised:
        await lifecycle_service.set_state(db_session, feature, w["dev"], action="abandon")
    assert raised.value.code == "reason_required"
    await lifecycle_service.set_state(db_session, feature, w["dev"], action="abandon",
                                      reason="Superseded by the ledger work")
    assert feature.state == "abandoned" and feature.closed_at is not None
    for action in ("resume", "pause"):
        with pytest.raises(LifecycleError) as raised:
            await lifecycle_service.set_state(db_session, feature, w["dev"], action=action)
        assert raised.value.code == "feature_closed"
    moves = [e.move for e in await _events(db_session, feature)]
    assert moves == ["created", "advanced", "reopened", "paused", "resumed", "abandoned"]


async def test_close_from_learn_waives_each_failing_check(db_session: Any) -> None:
    w = await _world(db_session)
    feature = await _feature(db_session, w, no_outcome=True)
    await _at(db_session, feature, "learn")
    with pytest.raises(LifecycleError) as raised:
        await lifecycle_service.set_state(db_session, feature, w["dev"], action="close")
    assert {c["key"] for c in raised.value.extra["checks"]} == {"feature_record", "retro_done"}
    result = await lifecycle_service.set_state(
        db_session, feature, w["dev_agent"], action="close",
        waivers={"feature_record": "In the wiki", "retro_done": "Folded into the quarter's"})
    assert feature.state == "closed" and len(result.event.waived) == 2


async def test_delete_is_a_planners_and_a_persons(db_session: Any) -> None:
    w = await _world(db_session)
    feature = await _feature(db_session, w)
    spec = Spec(project_id=w["project"].id or 0, title="Refund spec", problem="Refunds take days.",
                feature_id=feature.id)
    db_session.add(spec)
    doc = DocReference(url="https://docs.example.com/prd", kind="prd", title="PRD",
                       scope_level=DocScope.project, scope_id=w["project"].id)
    db_session.add(doc)
    await db_session.flush()
    db_session.add(DocLink(doc_id=doc.id or 0, entity_type="feature",
                           entity_id=feature.id or 0))
    db_session.add(DevProfile(scope_level="feature", scope_id=feature.id or 0, effort="light"))
    await db_session.flush()
    for caller, code in ((w["dev"], "not_permitted"), (w["arch_agent"], "human_only")):
        with pytest.raises(LifecycleError) as raised:
            await lifecycle_service.delete_feature(db_session, feature, caller)
        assert raised.value.code == code
    await _at(db_session, feature, "design")
    with pytest.raises(LifecycleError) as raised:
        await lifecycle_service.delete_feature(db_session, feature, w["arch"])
    assert raised.value.code == "feature_in_progress"
    await lifecycle_service.set_state(db_session, feature, w["arch"], action="abandon",
                                      reason="Dropped")
    fid, spec_id, doc_id = feature.id, spec.id, doc.id
    await lifecycle_service.delete_feature(db_session, feature, w["arch"])
    await db_session.commit()
    db_session.expire_all()
    assert await db_session.get(ProductFeature, fid) is None
    assert (await db_session.execute(select(FeatureStageEvent))).scalars().all() == []
    assert (await db_session.execute(select(DocLink))).scalars().all() == []
    assert (await db_session.execute(select(DevProfile))).scalars().all() == []
    assert (await db_session.get(Spec, spec_id)).feature_id is None  # type: ignore[union-attr]
    assert await db_session.get(DocReference, doc_id) is not None


# --------------------------------------------------------------------------- #
# Following the stories (§4.4)
# --------------------------------------------------------------------------- #


async def test_a_board_move_moves_the_feature(db_session: Any) -> None:
    w = await _world(db_session)
    epic = await _native_task(db_session, w["project"], "Refund epic", summary=True)
    one = await _native_task(db_session, w["project"], "Export the CSV", parent=epic)
    two = await _native_task(db_session, w["project"], "Email the CSV", parent=epic)
    feature = await _feature(db_session, w, epic_task_id=epic.id)
    await _at(db_session, feature, "plan")
    await workflow.move_task(db_session, one, to_status="In Progress", author="dev")
    assert feature.stage == "build"
    event = (await _events(db_session, feature))[-1]
    assert (event.actor_kind, event.source, event.reason) == (
        "system", "system", "Its first story started.")
    # A done story counts as built and reviewed: when both are done, it follows to verify,
    # one stage at a time, and stops there.
    await workflow.move_task(db_session, one, to_status="Done", author="dev")
    assert feature.stage == "build"
    await workflow.move_task(db_session, two, to_status="Done", author="dev")
    assert feature.stage == "verify"
    moves = [(e.from_stage, e.to_stage) for e in await _events(db_session, feature)][-3:]
    assert moves == [("plan", "build"), ("build", "review"), ("review", "verify")]
    # Never backwards: a story reopened leaves the feature where it is.
    await workflow.move_task(db_session, two, to_status="In Progress", author="dev")
    assert feature.stage == "verify"
    loaded = await lifecycle_service.load(db_session, feature)
    card = lifecycle_service.card(loaded)
    assert [b["label"] for b in card["behind"]] == [two.key]


async def test_a_heavy_stage_holds_the_following(db_session: Any) -> None:
    """canopy never moves a feature past a check that blocks: a heavy plan with no finalised
    plan waits for a person's waiver even when a story starts."""
    w = await _world(db_session)
    await learning_suite.set_mode(db_session, SuiteMode.connected, w["admin"])
    feature = await _feature(db_session, w)
    spec = Spec(project_id=w["project"].id or 0, title="Refund spec", problem="Refunds take days.",
                feature_id=feature.id)
    db_session.add(spec)
    db_session.add(DevProfile(scope_level="feature", scope_id=feature.id or 0,
                              stages={"plan": "heavy"}))
    await db_session.flush()
    task = await _native_task(db_session, w["project"], "Export the CSV")
    task.spec_id = spec.id
    await db_session.flush()
    await _at(db_session, feature, "plan")
    await workflow.move_task(db_session, task, to_status="In Progress", author="dev")
    assert feature.stage == "plan"
    # A person waives it, and the feature moves on.
    await lifecycle_service.advance(db_session, feature, w["arch"],
                                    waivers={"plan_finalised": "Planned on the whiteboard"})
    assert feature.stage == "build"


async def test_with_the_gate_off_nothing_follows(db_session: Any) -> None:
    w = await _world(db_session)
    epic = await _native_task(db_session, w["project"], "Refund epic", summary=True)
    task = await _native_task(db_session, w["project"], "Export", parent=epic)
    feature = await _feature(db_session, w, epic_task_id=epic.id)
    await _at(db_session, feature, "plan")
    await _gate_off(db_session)
    await workflow.move_task(db_session, task, to_status="In Progress", author="dev")
    assert feature.stage == "plan"


async def test_a_sync_and_a_hand_off_move_the_feature(db_session: Any) -> None:
    w = await _world(db_session)
    epic = await _native_task(db_session, w["project"], "Refund epic", summary=True)
    feature = await _feature(db_session, w, epic_task_id=epic.id)
    await _at(db_session, feature, "plan")
    # A mirrored story arrives in progress under the epic: the sync's parent pass follows.
    from app.models.integration import ExternalRef

    db_session.add(ExternalRef(provider=Provider.jira, external_id="E-1", entity_type="task",
                               entity_id=epic.id or 0, external_key="PAY-100"))
    await db_session.flush()
    _action, task_id = await ingest.upsert_task_from_external(
        db_session, provider=Provider.jira, project_id=w["project"].id or 0,
        external_id="S-1", external_key="PAY-101", summary="Export the CSV",
        status="In Progress", is_epic=False, updated=None)
    await ingest.wire_parents(db_session, Provider.jira, [("S-1", "E-1")])
    assert feature.stage == "build"
    # Built: a pull request linked and a hand-off.
    task = await db_session.get(Task, task_id)
    assert task is not None
    from app.models.integration import PullRequest

    db_session.add(PullRequest(repo="shop/payments", number=7, title="PAY-101 export",
                               state="open", task_id=task.id))
    await db_session.flush()
    await work_service.add_artifact(db_session, task, ArtifactKind.handoff, body="Done",
                                    caller=w["dev"])
    assert feature.stage == "review"


# --------------------------------------------------------------------------- #
# Alerts, the notification, the review queue, profiles and plans
# --------------------------------------------------------------------------- #


async def _prd_in_review(session: Any, w: dict[str, Any], feature: ProductFeature,
                         asked_days_ago: float,
                         url: str = "https://docs.example.com/refund-prd") -> DocReference:
    doc = DocReference(url=url, kind="prd", title="Refund PRD", scope_level=DocScope.project,
                       scope_id=w["project"].id, review_status="in_review")
    session.add(doc)
    await session.flush()
    doc.review_requested_at = doc.updated_at = utcnow() - timedelta(days=asked_days_ago)
    session.add(DocLink(doc_id=doc.id or 0, entity_type="feature", entity_id=feature.id or 0))
    await session.flush()
    return doc


async def test_waiting_alert_and_notification(db_session: Any) -> None:
    w = await _world(db_session)
    feature = await _feature(db_session, w)
    await _at(db_session, feature, "requirements")
    feature.stage_entered_at = utcnow() - timedelta(days=10)
    await _prd_in_review(db_session, w, feature, asked_days_ago=5)
    facts = await lifecycle_service.alert_facts(db_session, w["project"])
    found = alerts.feature_alerts(facts)
    assert [(a.kind, a.entity_type, a.entity_id) for a in found] == [
        ("feature_waiting", "feature", feature.id)]
    assert "PAY-F1" in found[0].message
    # What it waits for, in canopy's words (never the document's title).
    assert "(the requirements wait for a person's approval)" in found[0].message
    hook = OutboundWebhook(scope_level="project", scope_id=w["project"].id or 0, name="ops",
                           url="https://hooks.example.com/x", events=["feature.waiting"])
    db_session.add(hook)
    await db_session.flush()
    assert await lifecycle_service.notify_waiting(db_session) == 1
    assert await lifecycle_service.notify_waiting(db_session) == 0  # once per wait
    row = (await db_session.execute(select(OutboxMessage))).scalars().one()
    assert row.event == "feature.waiting" and row.payload["feature_key"] == "PAY-F1"
    from app.services import notify

    text = notify.message_text(row.event, row.payload)
    assert "the requirements wait for a person's approval" in text
    assert "Refund PRD" not in text  # canopy's words, never a document's title
    # The planners see it waiting on them; an engineer plans nothing here.
    pid = w["project"].id or 0
    assert await lifecycle_service.waiting_for(db_session, w["arch"].user, [pid]) == [
        "PAY-F1: the requirements wait for a person's approval in canopy"]
    assert await lifecycle_service.waiting_for(db_session, w["dev"].user, [pid]) == []
    counts = await lifecycle_service.stage_counts(db_session, [pid])
    assert counts[pid] == {"by_stage": {"requirements": 1}, "waiting_on_person": 1}
    # The gate off: no alert.
    await _gate_off(db_session)
    assert await lifecycle_service.alert_facts(db_session, w["project"]) == []


async def test_a_feature_proposal_item(db_session: Any) -> None:
    w = await _world(db_session)
    pid = w["project"].id or 0
    proposal = Proposal(scope_level=ProposalScope.project, scope_id=pid, title="From standup",
                        created_by_user_id=w["architect"].id)
    db_session.add(proposal)
    await db_session.flush()
    items = [
        ProposalItem(proposal_id=proposal.id or 0, sort_order=0,
                     entity_type=ProposalEntity.feature, action=ProposalAction.create,
                     payload={"title": "Refund status page", "idea": "Customers ask daily",
                              "source_kind": "slack", "source_label": "#support"}),
        ProposalItem(proposal_id=proposal.id or 0, sort_order=1,
                     entity_type=ProposalEntity.feature, action=ProposalAction.create,
                     payload={"title": "Bad", "stage": "build"}),
    ]
    issues = await proposals.check_items(db_session, ProposalScope.project, pid, items)
    assert [i.index for i in issues] == [1]  # the stage is never stageable
    feature = await _feature(db_session, w)
    update = ProposalItem(proposal_id=proposal.id or 0, sort_order=2,
                          entity_type=ProposalEntity.feature, action=ProposalAction.update,
                          entity_id=feature.id, payload={"size": "l"})
    assert await proposals.check_items(db_session, ProposalScope.project, pid, [update]) == []
    db_session.add_all([items[0], update])
    await db_session.flush()
    await proposals.apply_proposal(db_session, proposal, w["architect"].id)
    made = (await db_session.execute(
        select(ProductFeature).where(ProductFeature.title == "Refund status page")
    )).scalars().one()
    assert (made.key, made.stage, made.source_label) == ("PAY-F2", "idea", "#support")
    assert feature.size == "l"
    # With the gate off, a feature item is refused at staging.
    await _gate_off(db_session)
    again = ProposalItem(proposal_id=proposal.id or 0, sort_order=3,
                         entity_type=ProposalEntity.feature, action=ProposalAction.create,
                         payload={"title": "Later"})
    issues = await proposals.check_items(db_session, ProposalScope.project, pid, [again])
    assert "planning.lifecycle" in issues[0].error


async def test_the_feature_layer_of_a_profile(db_session: Any) -> None:
    w = await _world(db_session)
    await learning_suite.set_mode(db_session, SuiteMode.connected, w["admin"])
    epic = await _native_task(db_session, w["project"], "Refund epic", summary=True)
    task = await _native_task(db_session, w["project"], "Export", parent=epic)
    feature = await _feature(db_session, w, epic_task_id=epic.id)
    target = await dev_profile_service.target_for(db_session, "feature", feature.id or 0)
    # The owner sets anything above the floor; the floor is a planner's and a person's.
    await dev_profile_service.write(db_session, target, {"effort": "heavy"}, w["dev_agent"])
    with pytest.raises(SuiteError) as raised:
        await dev_profile_service.write(db_session, target, {"minimum": "medium"}, w["dev"])
    assert raised.value.code == "floor_planners_only"
    with pytest.raises(SuiteError) as raised:
        await dev_profile_service.write(db_session, target, {"minimum": "medium"},
                                        w["arch_agent"])
    assert raised.value.code == "human_only"
    with pytest.raises(SuiteError) as raised:
        await dev_profile_service.write(db_session, target, {"effort": "light"}, w["other"])
    assert raised.value.code == "not_permitted"
    await dev_profile_service.write(db_session, target, {"minimum": "medium"}, w["arch"])
    task_target = await dev_profile_service.target_for(db_session, "task", task.id or 0)
    layers = await dev_profile_service.layers_for(db_session, task_target)
    assert [layer["level"] for layer in layers] == ["task", "feature", "project"]
    assert layers[1]["key"] == feature.key
    effective = await dev_profile_service.effective(db_session, task_target)
    assert effective["effective"]["effort"] == "heavy"
    # Below the feature's floor, a task's choice is refused.
    with pytest.raises(SuiteError) as raised:
        await dev_profile_service.write(db_session, task_target, {"effort": "light"}, w["arch"])
    assert raised.value.code == "below_floor"
    loaded = await lifecycle_service.load(db_session, feature)
    assert loaded.inputs.efforts["idea"] == "heavy"


async def test_a_finalised_native_plan_gives_the_feature_its_epic(db_session: Any) -> None:
    w = await _world(db_session)
    feature = await _feature(db_session, w)
    plan = DraftPlan(project_id=w["project"].id or 0, title="Refund plan",
                     feature_id=feature.id)
    db_session.add(plan)
    await db_session.flush()
    epic = DraftTask(plan_id=plan.id or 0, name="Refund epic", type=TaskType.summary,
                     sort_order=0)
    db_session.add(epic)
    await db_session.flush()
    db_session.add(DraftTask(plan_id=plan.id or 0, name="Export", parent_id=epic.id,
                             sort_order=1, estimate_days=2))
    await db_session.flush()
    await draft_sync.materialize_native(db_session, plan, author="arch")
    assert feature.epic_task_id == epic.task_id
    assert [t.name for t in await lifecycle_service.feature_tasks(db_session, feature)] == [
        "Export"]


async def test_docs_link_to_a_feature(db_session: Any) -> None:
    w = await _world(db_session)
    feature = await _feature(db_session, w)
    target = await design_docs.resolve_entity(db_session, DocLinkEntity.feature,
                                              feature.id or 0)
    assert (target.label, target.project_id) == ("PAY-F1 Refund export", w["project"].id)
    # Its owner may hang a doc on it; another engineer may not.
    await design_docs.ensure_target_writable(db_session, w["dev_user"], target,
                                             personal_doc=False)
    other = await db_session.get(User, w["other"].user_id)
    assert other is not None
    with pytest.raises(design_docs.DocError):
        await design_docs.ensure_target_writable(db_session, other, target, personal_doc=False)
    labels = await design_docs.entity_labels(db_session, [("feature", feature.id or 0)])
    assert labels[("feature", feature.id or 0)] == "PAY-F1 Refund export"


async def test_deleting_the_project_or_the_epic(db_session: Any) -> None:
    w = await _world(db_session)
    epic = await _native_task(db_session, w["project"], "Refund epic", summary=True)
    feature = await _feature(db_session, w, epic_task_id=epic.id)
    await cascade.delete_task_cascade(db_session, epic.id or 0)
    await db_session.flush()
    await db_session.refresh(feature)
    assert feature.epic_task_id is None
    await cascade.delete_project_cascade(db_session, w["project"].id or 0)
    await db_session.commit()
    assert (await db_session.execute(select(ProductFeature))).scalars().all() == []
    assert (await db_session.execute(select(FeatureStageEvent))).scalars().all() == []


# --------------------------------------------------------------------------- #
# Found by the review of C2 (docs/LEARNING_SUITE.md §16.3)
# --------------------------------------------------------------------------- #


async def test_a_reopen_stands_until_new_evidence(db_session: Any) -> None:
    """After a person reopens a feature, canopy follows its stories only on what happened since
    (the review found the next story event undoing a reopen on the old facts)."""
    w = await _world(db_session)
    epic = await _native_task(db_session, w["project"], "Refund epic", summary=True)
    story = await _native_task(db_session, w["project"], "Export the CSV", parent=epic)
    feature = await _feature(db_session, w, epic_task_id=epic.id)
    await _at(db_session, feature, "plan")
    await workflow.move_task(db_session, story, to_status="In Progress", author="dev")
    db_session.add(PullRequest(repo="shop/payments", number=7, title="Export", state="open",
                               task_id=story.id))
    await db_session.flush()
    await work_service.add_artifact(db_session, story, ArtifactKind.handoff, body="Done",
                                    caller=w["dev"])
    assert feature.stage == "review"
    await lifecycle_service.reopen(db_session, feature, w["arch"], target="build",
                                   reason="The review found the CSV misses refunds")
    assert feature.stage == "build"
    # A board move and a sync pass bring nothing new: it stays where the person put it.
    await workflow.move_task(db_session, story, to_status="In Review", author="dev")
    lifecycle.queue_story_event(db_session.info, story.id)
    await lifecycle_service.follow_stories(db_session)
    assert feature.stage == "build"
    card = lifecycle_service.card(await lifecycle_service.load(db_session, feature))
    assert card["next_step"]["text"] == (
        "Building: 0 of 1 built since it was reopened. It moves to review when every story "
        "is built again.")
    # A new pull request and a new hand-off since the reopen: built again, so it follows.
    db_session.add(PullRequest(repo="shop/payments", number=8, title="Refunds in the CSV",
                               state="open", task_id=story.id))
    await db_session.flush()
    await work_service.add_artifact(db_session, story, ArtifactKind.handoff,
                                    body="Refunds are in", caller=w["dev"])
    assert feature.stage == "review"
    # In review, the review before the reopen does not count either: a new one does.
    card = lifecycle_service.card(await lifecycle_service.load(db_session, feature))
    assert card["next_step"]["text"].startswith("In review: 0 of 1 reviewed since it was")


async def test_a_check_of_the_document_keeps_the_wait(db_session: Any) -> None:
    """The wait on an approval runs from when its review was asked, not from the document's
    last change: a session's check of the document (the review found it resetting the clock)
    changes neither the alert nor the notification already sent."""
    w = await _world(db_session)
    feature = await _feature(db_session, w)
    await _at(db_session, feature, "requirements")
    feature.stage_entered_at = utcnow() - timedelta(days=10)
    doc = await _prd_in_review(db_session, w, feature, asked_days_ago=5)
    db_session.add(OutboundWebhook(scope_level="project", scope_id=w["project"].id or 0,
                                   name="ops", url="https://hooks.example.com/x",
                                   events=["feature.waiting"]))
    await db_session.flush()
    assert await lifecycle_service.notify_waiting(db_session) == 1
    await design_docs.record_revision(db_session, w["architect"], doc, version=None)
    assert doc.review_status == "in_review"
    facts = await lifecycle_service.alert_facts(db_session, w["project"])
    assert [a.kind for a in alerts.feature_alerts(facts)] == ["feature_waiting"]
    assert (facts[0].waiting_hours or 0) >= 5 * 24 - 1
    assert await lifecycle_service.notify_waiting(db_session) == 0  # the same wait
    # Asking for the review again (a new version) starts a new wait.
    await design_docs.request_review(db_session, w["architect"], doc, version="v2")
    assert doc.review_requested_at is not None
    assert utcnow() - doc.review_requested_at < timedelta(minutes=1)
    facts = await lifecycle_service.alert_facts(db_session, w["project"])
    assert [a.kind for a in alerts.feature_alerts(facts)] == []


async def _dated(session: Any, w: dict[str, Any], title: str, days_ago: float,
                 moves: list[tuple[FeatureMove, dict[str, str], float]]) -> ProductFeature:
    """A feature made `days_ago` days back, then moved as `moves` say (move, the stage or
    state it goes to, days ago)."""
    feature = await _feature(session, w, title=title)
    for move, fields, _ in moves:
        lifecycle_service.record_stage(session, feature, move=move,
                                       actor=lifecycle_service.SYSTEM, **fields)
    await session.flush()
    now = utcnow()
    times = [now - timedelta(days=days_ago), *(now - timedelta(days=d) for *_, d in moves)]
    lifecycle_service.retime(feature, await _events(session, feature), times)
    await session.flush()
    return feature


async def test_paused_time_is_not_time_in_the_stage(db_session: Any) -> None:
    """A pause stops a stage's clock: the time in the stage, the stalled alert and the team's
    thresholds leave it out (the review found a resumed feature stalled by its pause)."""
    w = await _world(db_session)
    paused, resumed = FeatureMove.paused, FeatureMove.resumed
    to_paused, to_active = {"to_state": "paused"}, {"to_state": "active"}
    # Five features left their idea after nine days, seven of them paused: two days each.
    for n in range(5):
        await _dated(db_session, w, f"Left its idea {n}", 20, [
            (paused, to_paused, 19), (resumed, to_active, 12),
            (FeatureMove.advanced, {"to_stage": "requirements"}, 11)])
    assert await lifecycle_service.stall_thresholds(db_session, w["project"]) == {"idea": 2.0}
    rested = await _dated(db_session, w, "Rested", 4, [
        (paused, to_paused, 3.5), (resumed, to_active, 0.5)])
    plain = await _dated(db_session, w, "Plain", 3, [])
    resting = await _dated(db_session, w, "Resting", 5, [(paused, to_paused, 4)])
    found = alerts.feature_alerts(await lifecycle_service.alert_facts(db_session, w["project"]))
    assert [(a.kind, a.entity_id) for a in found] == [("feature_stalled", plain.id)]
    cards = {c["id"]: c for c in await lifecycle_service.list_cards(db_session,
                                                                     [w["project"].id or 0])}
    assert cards[rested.id]["days_in_stage"] == 1.0
    assert cards[resting.id]["days_in_stage"] == 1.0  # its clock stopped when it paused
    assert cards[plain.id]["days_in_stage"] == 3.0


async def test_notify_waiting_asks_who_decides_once_per_project(
    db_session: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = await _world(db_session)
    for n, title in enumerate(("Refund export", "Refund email")):
        feature = await _feature(db_session, w, title=title)
        await _at(db_session, feature, "requirements")
        feature.stage_entered_at = utcnow() - timedelta(days=10)
        await _prd_in_review(db_session, w, feature, asked_days_ago=5,
                             url=f"https://docs.example.com/refund-prd-{n}")
    monkeypatch.setattr(notify, "email_enabled", lambda: True)
    calls: list[tuple[int, int]] = []
    real = access.project_can_edit

    async def counted(session: Any, user: User, project: Project) -> bool:
        calls.append((int(user.id or 0), int(project.id or 0)))
        return await real(session, user, project)

    monkeypatch.setattr(access, "project_can_edit", counted)
    # Two features waiting, each mailed to the project's two planners.
    assert await lifecycle_service.notify_waiting(db_session) == 4
    assert calls and len(calls) == len(set(calls))
