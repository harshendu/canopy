"""The feature lifecycle's pure decisions — docs/LEARNING_SUITE.md §4.3 and §4.4.

`app/services/lifecycle.py` computes the exit checks from plain inputs; these pin what each
class does at each effort, what an advance meets, how canopy follows the stories, and the
stalled threshold. No database.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import pytest

from app.services import lifecycle
from app.services.lifecycle import (
    AdvanceError,
    CheckStatus,
    DecisionInput,
    DocInput,
    FeatureInputs,
    OutcomeInput,
    SpecInput,
    StageMove,
    StoryInput,
)

NOW = datetime(2026, 6, 1, 12, 0)


def _inputs(stage: str = "idea", **fields: Any) -> FeatureInputs:
    values: dict[str, Any] = {
        "key": "PAY-F1", "title": "Refund export", "stage": stage, "state": "active",
        "stage_entered_at": NOW - timedelta(days=2),
    }
    values.update(fields)
    return FeatureInputs(**values)


def _ready_idea(**fields: Any) -> FeatureInputs:
    values: dict[str, Any] = {"owner_engineer_id": 7, "owner_name": "Dana",
                              "idea": "Refunds are slow",
                              "outcome": OutcomeInput(3, "Refunds in a day")}
    values.update(fields)
    return _inputs(**values)


def _status(results: list[lifecycle.CheckResult], key: str) -> str:
    return next(r.status for r in results if r.key == key)


def _result(results: list[lifecycle.CheckResult], key: str) -> lifecycle.CheckResult:
    return next(r for r in results if r.key == key)


def _prd(review: str | None = "draft", *, kind: str = "prd", stage: str = "define",
         asked: datetime | None = None) -> DocInput:
    return DocInput(1, "Refund PRD", kind, stage, True, review, asked)


# --------------------------------------------------------------------------- #
# The checks
# --------------------------------------------------------------------------- #


def test_the_idea_checks() -> None:
    results = lifecycle.evaluate(_inputs())
    assert [r.key for r in results] == ["owner_set", "problem_stated", "outcome_named"]
    assert {r.status for r in results} == {CheckStatus.failed.value}
    results = lifecycle.evaluate(_ready_idea())
    assert {r.status for r in results} == {CheckStatus.passed.value}
    # Saying it serves no outcome passes the outcome's check, and its learn check is n/a.
    no_bet = _inputs(no_outcome=True)
    assert _status(lifecycle.evaluate(no_bet), "outcome_named") == "pass"
    assert _status(lifecycle.evaluate(no_bet, "learn"), "outcome_check_set") == "n/a"


def test_every_stage_has_checks_and_every_check_a_stage() -> None:
    assert lifecycle.STAGES == ("idea", "requirements", "design", "plan", "build", "review",
                                "verify", "release", "learn")
    for stage in lifecycle.STAGES:
        assert lifecycle.CHECKS_BY_STAGE[stage], stage
    # 28: release's `stories_done` (the M4 trials' finding 2) joined the 27.
    assert len(lifecycle.CHECKS) == len(lifecycle.CHECKS_BY_KEY) == 28
    for check in lifecycle.CHECKS:
        assert check.label and check.todo
    assert set(lifecycle.WAIT_WORDS) == {
        c.key for c in lifecycle.CHECKS
        if c.cls in (lifecycle.CheckClass.approval, lifecycle.CheckClass.door)}


def test_documents_count_by_their_kinds_stage_not_their_kinds_name() -> None:
    """A team's own kind in the define stage is the PRD's check, as coverage reads stages."""
    own_kind = _inputs("requirements", docs=[_prd(kind="product_brief")])
    assert _status(lifecycle.evaluate(own_kind), "prd_registered") == "pass"
    wrong_stage = _inputs("requirements", docs=[_prd(kind="prd", stage="design")])
    assert _status(lifecycle.evaluate(wrong_stage), "prd_registered") == "fail"


def test_the_requirements_checks_read_the_spec() -> None:
    bare = SpecInput(4, "Refund spec", "draft", [])
    inputs = _inputs("requirements", specs=[bare])
    results = lifecycle.evaluate(inputs)
    assert _status(results, "stories_have_criteria") == "fail"
    assert _status(results, "criteria_verifiable") == "n/a"
    assert _status(results, "spec_approved") == "fail"
    criteria = [lifecycle.CriterionInput(1, "Exports a CSV", "unmet", "an end-to-end test"),
                lifecycle.CriterionInput(2, "Under a minute", "unmet", None)]
    inputs = _inputs("requirements", specs=[SpecInput(4, "Refund spec", "approved", criteria)])
    results = lifecycle.evaluate(inputs)
    assert _status(results, "stories_have_criteria") == "pass"
    assert _status(results, "criteria_verifiable") == "fail"
    assert _status(results, "spec_approved") == "pass"
    # An archived spec is not the feature's spec any more.
    inputs = _inputs("requirements", specs=[SpecInput(4, "Old", "archived", criteria)])
    assert _status(lifecycle.evaluate(inputs), "stories_have_criteria") == "fail"


# --------------------------------------------------------------------------- #
# What a failing check does at each effort
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(("effort", "blocks", "people_only"), [
    ("light", False, False), ("medium", False, False), ("heavy", True, True)])
def test_a_record_blocks_only_at_heavy(effort: str, blocks: bool, people_only: bool) -> None:
    result = _result(lifecycle.evaluate(_inputs(efforts={"idea": effort})), "owner_set")
    assert (result.blocks, result.people_only, result.waivable) == (blocks, people_only, True)


@pytest.mark.parametrize(("effort", "asked", "blocks", "waivable"), [
    ("light", False, False, False), ("medium", True, True, True),
    ("heavy", True, True, False)])
def test_an_approval_by_effort(effort: str, asked: bool, blocks: bool, waivable: bool) -> None:
    inputs = _inputs("requirements", docs=[_prd("in_review")], efforts={"requirements": effort})
    result = _result(lifecycle.evaluate(inputs), "prd_approved")
    assert result.status == "fail"
    assert (result.asked, result.blocks, result.waivable) == (asked, blocks, waivable)


@pytest.mark.parametrize("effort", ["light", "medium", "heavy"])
def test_a_one_way_door_always_blocks(effort: str) -> None:
    door = DecisionInput(9, 12, "Ledger store", "proposed", "one_way")
    inputs = _inputs("design", decisions=[door], efforts={"design": effort})
    result = _result(lifecycle.evaluate(inputs), "one_way_decisions_accepted")
    assert (result.status, result.blocks, result.waivable) == ("fail", True, False)
    settled = _inputs("design", decisions=[DecisionInput(9, 12, "Ledger store", "accepted",
                                                         "one_way")])
    assert _status(lifecycle.evaluate(settled), "one_way_decisions_accepted") == "pass"
    two_way = _inputs("design", decisions=[DecisionInput(9, 12, "Cache", "proposed", "two_way")])
    assert _status(lifecycle.evaluate(two_way), "one_way_decisions_accepted") == "pass"


def test_rollback_is_asked_at_heavy_only() -> None:
    medium = _inputs("release")
    assert _status(lifecycle.evaluate(medium), "rollback_written") == "n/a"
    heavy = _inputs("release", efforts={"release": "heavy"})
    assert _status(lifecycle.evaluate(heavy), "rollback_written") == "fail"
    runbook = DocInput(5, "Refund runbook", "runbook", "release", False, None)
    heavy.docs.append(runbook)
    assert _status(lifecycle.evaluate(heavy), "rollback_written") == "pass"
    # A runbook is not release notes.
    assert _status(lifecycle.evaluate(heavy), "release_notes") == "fail"


# --------------------------------------------------------------------------- #
# Advancing
# --------------------------------------------------------------------------- #


def test_advance_at_medium_records_failing_records() -> None:
    assessment = lifecycle.assess(_inputs())  # idea → requirements, nothing filled in
    assert assessment.ok and assessment.target == "requirements"
    assert {c.key for c in assessment.checks if c.status == "fail"} == {
        "owner_set", "problem_stated", "outcome_named"}
    assert assessment.waivers == []


def test_advance_at_heavy_needs_a_persons_waiver() -> None:
    inputs = _ready_idea(efforts={"idea": "heavy"}, owner_engineer_id=None)
    assessment = lifecycle.assess(inputs)
    assert not assessment.ok and [c.key for c in assessment.blocking] == ["owner_set"]
    waived = lifecycle.assess(inputs, waivers={"owner_set": "The owner joins next week"})
    assert waived.ok
    assert [(w.check, w.people_only) for w in waived.waivers] == [("owner_set", True)]
    assert waived.people_only and waived.people_only[0].reason == "The owner joins next week"


def test_skipping_a_stage_needs_each_failing_check_waived() -> None:
    inputs = _ready_idea()
    with pytest.raises(AdvanceError) as raised:
        lifecycle.assess(inputs, "design", waivers={"design_approved": "x"})
    assert raised.value.code == "invalid_waiver"  # a design check is not passed by this move
    assessment = lifecycle.assess(inputs, "design")
    assert not assessment.ok
    blocking = {c.key for c in assessment.blocking}
    assert {"prd_registered", "stories_have_criteria", "spec_approved"} <= blocking
    # The PRD's approval at medium: a "go on" answers it; the records need reasons.
    reasons = {key: "A one-pager instead" for key in blocking if key != "prd_approved"}
    assert not lifecycle.assess(inputs, "design", waivers=reasons).ok
    assessment = lifecycle.assess(inputs, "design", waivers=reasons, go_on=True)
    assert assessment.ok
    kinds = {w.check: w.kind for w in assessment.waivers}
    assert kinds["prd_approved"] == "go_on" and kinds["prd_registered"] == "waiver"
    # At medium none of these is a person's call.
    assert assessment.people_only == []


def test_go_on_answers_an_approval_at_medium_only() -> None:
    medium = _inputs("requirements", docs=[_prd("in_review")], specs=[
        SpecInput(4, "Spec", "approved", [lifecycle.CriterionInput(1, "c", "unmet", "a test")])])
    assert not lifecycle.assess(medium).ok
    assert lifecycle.assess(medium, go_on=True).ok
    heavy = _inputs("requirements", docs=[_prd("in_review")], specs=medium.specs,
                    efforts={"requirements": "heavy"})
    assert not lifecycle.assess(heavy, go_on=True).ok
    assert not lifecycle.assess(heavy, waivers={"prd_approved": "trust me"}).ok
    light = _inputs("requirements", docs=[_prd("in_review")], specs=medium.specs,
                    efforts={"requirements": "light"})
    assert lifecycle.assess(light).ok  # not asked at light


def test_a_door_is_never_waived() -> None:
    door = DecisionInput(9, 12, "Ledger store", "proposed", "one_way")
    inputs = _inputs("design", decisions=[door], docs=[
        DocInput(2, "Design", "tech_design", "design", True, "approved")])
    assessment = lifecycle.assess(inputs, waivers={"one_way_decisions_accepted": "urgent"},
                                  go_on=True)
    assert [c.key for c in assessment.blocking] == ["one_way_decisions_accepted"]


def test_bad_targets_and_reasons() -> None:
    inputs = _inputs("design")
    for target, code in (("idea", "invalid_target"), ("design", "invalid_target"),
                         ("shipping", "invalid_target")):
        with pytest.raises(AdvanceError) as raised:
            lifecycle.assess(inputs, target)
        assert raised.value.code == code
    with pytest.raises(AdvanceError) as raised:
        lifecycle.assess(_inputs("learn"))
    assert raised.value.code == "invalid_target"
    with pytest.raises(AdvanceError) as raised:
        lifecycle.assess(_inputs(efforts={"idea": "heavy"}), waivers={"owner_set": "  "})
    assert raised.value.code == "reason_required"


def test_unused_waivers_are_reported() -> None:
    assessment = lifecycle.assess(_ready_idea(), waivers={"owner_set": "not needed"})
    assert assessment.ok and assessment.unused_waivers == ["owner_set"]


# --------------------------------------------------------------------------- #
# Following the stories
# --------------------------------------------------------------------------- #


def _story(task_id: int, category: str | None = "todo", **fields: Any) -> StoryInput:
    return StoryInput(task_id, f"PAY-{task_id}", f"Story {task_id}", category, **fields)


def test_follow_plan_build_review_verify() -> None:
    plan = _inputs("plan", stories=[_story(1), _story(2)])
    assert lifecycle.follow_target(plan) is None
    plan.stories[0].category = "in_progress"
    assert lifecycle.follow_target(plan) == "build"
    build = _inputs("build", stories=[_story(1, "in_progress", has_pr=True, has_handoff=True),
                                      _story(2, "in_progress", has_pr=True)])
    assert lifecycle.follow_target(build) is None
    build.stories[1].has_handoff = True
    assert lifecycle.follow_target(build) == "review"
    review = _inputs("review", stories=[_story(1, "in_progress", review_verdict="pass"),
                                        _story(2, "done")])
    assert lifecycle.follow_target(review) == "verify"
    review.stories[0].review_verdict = "fail"
    assert lifecycle.follow_target(review) is None
    # A cancelled story does not hold the feature back; a paused feature does not follow.
    review.stories[0].category = "cancelled"
    assert lifecycle.follow_target(review) == "verify"
    review.state = "paused"
    assert lifecycle.follow_target(review) is None
    # Outside plan, build and review, canopy never moves a feature by itself.
    assert lifecycle.follow_target(_inputs("verify", stories=[_story(1, "done")])) is None


def test_no_stories_no_following() -> None:
    assert lifecycle.follow_target(_inputs("plan")) is None
    assert lifecycle.follow_target(_inputs("build")) is None


def test_stories_behind_the_feature() -> None:
    inputs = _inputs("verify", stories=[_story(1, "done"), _story(2, "in_progress"),
                                        _story(3, "in_progress", has_pr=True, has_handoff=True)])
    assert [(b.label, b.where) for b in lifecycle.behind(inputs)] == [
        ("PAY-2", "build"), ("PAY-3", "review")]
    assert lifecycle.behind(_inputs("build", stories=[_story(1)])) == []


def test_progress_and_the_next_step_while_following() -> None:
    inputs = _inputs("build", stories=[_story(1, "in_progress", has_pr=True, has_handoff=True),
                                       _story(2, "in_progress")])
    progress = lifecycle.story_progress(inputs)
    assert (progress.total, progress.started, progress.built, progress.reviewed) == (2, 2, 1, 0)
    step = lifecycle.next_step(inputs)
    assert step.action == "wait" and step.waiting_on == "stories"
    assert "1 of 2 built" in step.text


# --------------------------------------------------------------------------- #
# Waiting on a person, and the next step
# --------------------------------------------------------------------------- #


def test_waits_name_the_document_and_the_decision() -> None:
    asked = NOW - timedelta(days=1)
    inputs = _inputs("requirements", docs=[_prd("in_review", asked=asked)])
    waits = lifecycle.waits(inputs)
    assert [(w.check, w.since) for w in waits] == [("prd_approved", asked)]
    assert waits[0].what == "Refund PRD waits for approval"  # the wait names the document
    step = lifecycle.next_step(inputs)
    assert step.action == "approve" and step.waiting_on == "person"
    # What a session is told is canopy's own words, never the document's title.
    assert step.text == "The requirements wait for a person's approval in canopy."
    # Not asked at light: nothing waits.
    inputs.efforts = {"requirements": "light"}
    assert lifecycle.waits(inputs) == []
    # A one-way decision waits from when it was last changed (or the stage was entered).
    door = DecisionInput(9, 12, "Ledger store", "proposed", "one_way", updated_at=NOW)
    waits = lifecycle.waits(_inputs("design", decisions=[door]))
    assert [(w.check, w.since) for w in waits] == [("one_way_decisions_accepted", NOW)]
    # A paused feature waits on nothing.
    assert lifecycle.waits(_inputs("design", decisions=[door], state="paused")) == []


def test_the_next_step_in_words() -> None:
    assert lifecycle.next_step(_inputs(state="paused")).action == "resume"
    assert lifecycle.next_step(_inputs(state="closed")).action is None
    step = lifecycle.next_step(_ready_idea())
    assert step.action == "advance" and "advance it to requirements" in step.text
    step = lifecycle.next_step(_inputs())
    assert step.action == "advance" and "3 checks failing" in step.text
    heavy = lifecycle.next_step(_inputs(efforts={"idea": "heavy"}))
    assert heavy.action == "fix" and "a person waives it" in heavy.text
    approval = lifecycle.next_step(_inputs("design", docs=[
        DocInput(2, "Design", "tech_design", "design", True, "draft")]))
    assert (approval.action, approval.text) == (
        "approve", "Ask for the design's approval in canopy (its design stage runs at medium).")
    learn = _inputs("learn", no_outcome=True, docs=[
        DocInput(3, "Record", "feature_record", "learn", True, None)],
        retros=[lifecycle.RetroInput(1, "Retro", NOW)], release_entered_at=NOW - timedelta(1))
    assert lifecycle.next_step(learn).action == "close"
    verify = _inputs("review", verify_on=["workstation"], stories=[_story(1, "done")])
    assert "Verify runs on workstation" in lifecycle.next_step(verify).text


def test_an_approval_asks_for_its_document_first() -> None:
    """The local run (§16.4): just in requirements, with no PRD registered, the next step said
    to ask for the PRD's approval. A document's approval starts with registering it."""
    fresh = _inputs("requirements")
    prd = _result(lifecycle.evaluate(fresh), "prd_approved")
    assert prd.todo == ("Register the PRD and link it to the feature, then ask for the PRD's "
                        "approval in canopy.")
    step = lifecycle.next_step(fresh)
    assert (step.action, step.text) == (
        "fix", "Register the PRD and link it to the feature, then ask for the PRD's approval "
        "in canopy (its requirements stage runs at medium).")
    # Registered, the step is the approval itself.
    registered = _inputs("requirements", docs=[_prd()])
    assert _result(lifecycle.evaluate(registered), "prd_approved").todo == (
        "Ask for the PRD's approval in canopy.")
    assert lifecycle.next_step(registered).action == "approve"
    # The design likewise; a passing approval keeps its own words.
    design = lifecycle.next_step(_inputs("design"))
    assert (design.action, design.text) == (
        "fix", "Register the technical design and link it to the feature, then ask for the "
        "design's approval in canopy (its design stage runs at medium).")
    approved = _inputs("requirements", docs=[_prd("approved")])
    assert _result(lifecycle.evaluate(approved), "prd_approved").todo == (
        "Ask for the PRD's approval in canopy.")


def test_release_and_learn_read_deploys_and_retros() -> None:
    merged = NOW - timedelta(days=3)
    inputs = _inputs("release", stories=[_story(1, "done", merged_at=merged)],
                     deploys=[NOW - timedelta(days=5)])
    assert _status(lifecycle.evaluate(inputs), "deployed") == "fail"  # before the merge
    inputs.deploys.append(NOW - timedelta(days=1))
    assert _status(lifecycle.evaluate(inputs), "deployed") == "pass"
    learn = _inputs("learn", release_entered_at=NOW - timedelta(days=4),
                    retros=[lifecycle.RetroInput(1, "Old retro", NOW - timedelta(days=9))],
                    outcome=OutcomeInput(3, "Refunds in a day"))
    results = lifecycle.evaluate(learn)
    assert _status(results, "retro_done") == "fail"
    assert _status(results, "outcome_check_set") == "fail"
    learn.retros.append(lifecycle.RetroInput(2, "Refund retro", NOW))
    learn.outcome = OutcomeInput(3, "Refunds in a day", date(2026, 9, 1))
    results = lifecycle.evaluate(learn)
    assert _status(results, "retro_done") == "pass"
    assert _status(results, "outcome_check_set") == "pass"


def test_a_done_task_counts_as_built_and_reviewed() -> None:
    story = _story(1, "done")
    assert story.built and story.reviewed
    pr_only = _story(2, "in_progress", has_pr=True)
    assert not pr_only.built
    reviewed = _story(3, "in_progress", review_verdict="concerns")
    assert reviewed.reviewed


# --------------------------------------------------------------------------- #
# Efforts from a profile, and the stalled threshold
# --------------------------------------------------------------------------- #


def test_stage_efforts_from_a_resolved_profile() -> None:
    assert set(lifecycle.stage_efforts(None).values()) == {"medium"}
    efforts = lifecycle.stage_efforts({"effort": "light", "stages": {"review": "heavy"}})
    assert efforts["idea"] == "light" and efforts["review"] == "heavy"
    raised = lifecycle.stage_efforts({"effort": "light", "minimum": "medium",
                                      "minimum_stages": {"verify": "heavy"}})
    assert raised["idea"] == "medium" and raised["verify"] == "heavy"
    assert lifecycle.stage_efforts({"effort": "extreme"})["plan"] == "medium"


def test_stall_threshold_needs_five_features() -> None:
    start = datetime(2026, 1, 1)
    moves = []
    for fid, days in enumerate([1, 2, 3, 4, 10], start=1):
        moves.append(StageMove(fid, start, None, "idea"))
        moves.append(StageMove(fid, start + timedelta(days=days), "idea", "requirements"))
    durations = lifecycle.stage_durations(moves)
    assert sorted(durations["idea"]) == [1.0, 2.0, 3.0, 4.0, 10.0]
    thresholds = lifecycle.stall_thresholds(lifecycle.stays(moves))
    assert "idea" in thresholds and thresholds["idea"] >= 4.0
    assert "requirements" not in thresholds  # nobody left it yet
    assert lifecycle.stall_thresholds(lifecycle.stays(moves[:8])) == {}  # four features
    # A pause within a stage does not end the stay.
    paused = [StageMove(9, start, None, "idea"), StageMove(9, start + timedelta(1), "idea", "idea"),
              StageMove(9, start + timedelta(3), "idea", "requirements")]
    assert lifecycle.stage_durations(paused) == {"idea": [3.0]}


def test_the_story_event_queue() -> None:
    info: dict[str, object] = {}
    lifecycle.queue_story_event(info, 5)
    lifecycle.queue_story_event(info, 2)
    lifecycle.queue_story_event(info, 5)
    lifecycle.queue_story_event(info, None)
    assert lifecycle.take_story_events(info) == [2, 5]
    assert lifecycle.take_story_events(info) == []


# --------------------------------------------------------------------------- #
# Found by the review of C2 (docs/LEARNING_SUITE.md §16.3)
# --------------------------------------------------------------------------- #


def test_a_reopen_fences_the_following() -> None:
    """After a reopen, canopy's following counts only what happened since: a start, a pull
    request with a hand-off, a done status or a review older than the reopen does not count."""
    fence = NOW - timedelta(days=1)
    old, new = NOW - timedelta(days=2), NOW - timedelta(hours=1)
    reworked = _story(1, "in_progress", has_pr=True, pr_at=old, has_handoff=True,
                      handoff_at=old, status_at=old)
    build = _inputs("build", stories=[reworked], reopened_at=fence)
    assert lifecycle.follow_target(build) is None
    reworked.handoff_at = new
    assert lifecycle.follow_target(build) is None  # its pull request is older
    reworked.pr_at = new
    assert lifecycle.follow_target(build) == "review"
    done = _inputs("build", stories=[_story(2, "done", status_at=old)], reopened_at=fence)
    assert lifecycle.follow_target(done) is None
    done.stories[0].status_at = new
    assert lifecycle.follow_target(done) == "review"
    review = _inputs("review", reopened_at=fence, stories=[
        _story(3, "in_progress", review_verdict="pass", review_at=old)])
    assert lifecycle.follow_target(review) is None
    review.stories[0].review_at = new
    assert lifecycle.follow_target(review) == "verify"
    plan = _inputs("plan", stories=[_story(4, "in_progress", status_at=old)],
                   reopened_at=fence)
    assert lifecycle.follow_target(plan) is None
    assert lifecycle.next_step(plan).text == (
        "Planned: 1 task, none started since it was reopened. It moves to build when one "
        "starts.")
    plan.stories[0].status_at = new
    assert lifecycle.follow_target(plan) == "build"
    # Never reopened: evidence of any time counts, as before.
    assert lifecycle.follow_target(_inputs("build", stories=[_story(5, "done")])) == "review"


def test_paused_time_is_not_time_in_a_stage() -> None:
    start, day = NOW - timedelta(days=30), timedelta(days=1)
    moves = [
        StageMove(1, start, None, "idea", None, "active"),
        StageMove(1, start + 2 * day, "idea", "idea", "active", "paused"),
        StageMove(1, start + 9 * day, "idea", "idea", "paused", "active"),
        StageMove(1, start + 10 * day, "idea", "requirements", "active", "active"),
        StageMove(1, start + 11 * day, "requirements", "requirements", "active", "paused"),
        # Reopened while paused: the stage ends paused, and the next starts paused.
        StageMove(1, start + 12 * day, "requirements", "idea", "paused", "paused"),
        StageMove(1, start + 15 * day, "idea", "idea", "paused", "active"),
        StageMove(1, start + 16 * day, "idea", "requirements", "active", "active"),
    ]
    assert lifecycle.stage_durations(moves) == {"idea": [3.0, 1.0], "requirements": [1.0]}
    inputs = _inputs("requirements", stage_entered_at=NOW - 10 * day,
                     pauses=[(NOW - 8 * day, NOW - 5 * day), (NOW - 2 * day, None)])
    assert lifecycle.days_in_stage(inputs, NOW) == 5.0
    assert lifecycle.paused_spans(
        [(start, None, "active"), (start + day, "active", "paused"),
         (start + 3 * day, "paused", "active"), (start + 4 * day, "active", "paused")],
        since=start + 2 * day,
    ) == [(start + 2 * day, start + 3 * day), (start + 4 * day, None)]
