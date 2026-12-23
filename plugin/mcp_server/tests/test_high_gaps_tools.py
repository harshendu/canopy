"""What the high-gaps design asks of the plugin (docs/superpowers/specs/
2026-12-22-high-gaps-design.md §2.3, §3.1, §6 and §7): a review's verdict per acceptance
criterion, what a session is told at each new refusal, what the reads now carry, and that no
tool shares knowledge. A fake canopy; no network."""

from __future__ import annotations

import inspect
import json
from pathlib import Path

import pytest
from test_lifecycle_tools import FakeClient, _status, _tools, run

import tools.learning_suite as learning_suite
import tools.work as work

PLUGIN = Path(__file__).resolve().parents[2]
ENTRY = {"ref": "pay.webhook-idempotency", "kind": "house_rule", "title": "Webhooks"}
# The spec's words (§2.3), exactly.
NOT_READY = (
    "The task isn't ready for this role: reasons says why. For not_permitted, tell the user the "
    "message: it names who can claim and who can widen it. claim_work with that task_id says "
    "who may."
)
CRITERIA = [
    {"criterion_ref": "AC-1.1", "verdict": "met"},
    {"criterion_ref": "AC-1.2", "verdict": "not_met", "note": "No retry on a timeout",
     "deferred_reason": "The next story adds it"},
]


def _doc(tools: dict, name: str) -> str:
    return " ".join((tools[name].__doc__ or "").split())


def test_submit_review_sends_criteria_only_when_given() -> None:
    client = FakeClient()
    tools = _tools(client, work)
    run(tools["submit_review"](claim_id=3, verdict="concerns", head_sha="1a2b3c4",
                               criteria=CRITERIA))
    run(tools["submit_review"](claim_id=3, verdict="pass"))
    run(tools["submit_review"](claim_id=3, verdict="pass", criteria=[]))
    given, none, empty = (call[2]["review"] for call in client.calls)
    assert given["criteria"] == CRITERIA and given["head_sha"] == "1a2b3c4"
    assert "criteria" not in none and "criteria" not in empty


def test_the_answers_dropped_refs_and_advisories_come_through() -> None:
    answer = {"criteria_dropped": ["AC-9.9"], "evaluation": {"advisories": [{
        "code": "review_criteria_missing", "criteria": ["AC-1.3"], "omitted": 0,
        "message": "No verdict for AC-1.3."}]}}
    client = FakeClient({("POST", "/work/claims/3/submit"): answer})
    out = run(_tools(client, work)["submit_review"](3, "pass", criteria=CRITERIA))
    assert out == answer


def test_not_ready_says_to_tell_the_user_who_may_claim() -> None:
    message = ("Task isn't ready for reviewer: Assigned to Dev Rao: only they or a planner "
               "(Ana Cruz) can claim it.")
    client = FakeClient({("POST", "/work/claims"): _status(
        409, {"code": "not_ready", "message": message, "reasons": ["not_permitted"]})})
    out = run(_tools(client, work)["claim_work"](role="reviewer", task_id=5))
    assert out["what_to_do"] == NOT_READY
    assert out["error"]["message"] == message


@pytest.mark.parametrize(("tool", "kwargs", "method", "route"), [
    ("submit_work", {"claim_id": 3, "summary": "Done"}, "POST", "/work/claims/3/submit"),
    ("submit_review", {"claim_id": 3, "verdict": "pass"}, "POST", "/work/claims/3/submit"),
    ("check_advance", {"task_id": 5}, "GET", "/tasks/5/advance-check"),
])
def test_a_column_no_longer_worked_as_the_role_says_to_release(
    tool: str, kwargs: dict, method: str, route: str
) -> None:
    refusal = {"code": "wrong_artifact",
               "message": "In Review is no longer worked as reviewer: release it"}
    client = FakeClient({(method, route): _status(409, refusal)})
    out = run(_tools(client, work)[tool](**kwargs))
    hint = out["what_to_do"]
    assert ("If the message says the column is no longer worked as your role, release the claim "
            "(release_work) instead of submitting again.") in hint
    assert "submit_review (see `expected`)" in hint  # the other half stays
    assert out["error"] == refusal


def test_the_queue_skill_says_to_release_a_claim_its_column_no_longer_takes() -> None:
    skill = (PLUGIN / "skills" / "working-the-queue" / "SKILL.md").read_text()
    row = next(line for line in skill.splitlines() if line.startswith("| `wrong_artifact`"))
    assert "no longer worked as your role" in row and "`release_work`" in row


def test_invalid_criterion_names_a_reviews_criteria_too() -> None:
    client = FakeClient({("POST", "/work/claims/3/submit"): _status(
        422, {"code": "invalid_criterion", "message": "AC-2.1 is judged twice."})})
    out = run(_tools(client, work)["submit_review"](3, "pass", criteria=CRITERIA))
    hint = out["what_to_do"]
    assert "A review's `criteria` judge each reference once" in hint
    assert "a QA report takes none" in hint
    assert "criteria the brief lists" in hint  # the QA case half stays


@pytest.mark.parametrize(("tool", "kwargs", "route"), [
    ("submit_work", {"claim_id": 3, "summary": "Done", "to_status": "Done"},
     ("POST", "/work/claims/3/submit")),
    ("submit_review", {"claim_id": 3, "verdict": "pass", "to_status": "Done"},
     ("POST", "/work/claims/3/submit")),
    ("check_advance", {"task_id": 5, "to_status": "Done"},
     ("GET", "/tasks/5/advance-check")),
])
def test_a_column_skip_says_to_leave_to_status_out(tool: str, kwargs: dict, route: tuple) -> None:
    client = FakeClient({route: _status(422, {"code": "to_status_not_allowed",
                                              "message": "No"})})
    out = run(_tools(client, work)[tool](**kwargs))
    assert out["ok"] is False
    assert "Leave out `to_status`" in out["what_to_do"]


def test_a_token_limited_to_other_projects_is_told_nothing_was_stored() -> None:
    client = FakeClient({("POST", "/knowledge/push"): _status(403, {
        "code": "token_project_scope",
        "message": "This agent token is limited to other projects, and these entries are "
                   "shared on one it does not cover."})})
    out = run(_tools(client, learning_suite)["push_knowledge_index"](project_id=7,
                                                                     entries=[ENTRY]))
    assert out["status_code"] == 403
    assert "Nothing was stored" in out["what_to_do"]


def test_a_shared_push_refused_says_the_entries_are_yours_until_shared() -> None:
    hint = learning_suite.KNOWLEDGE_HINTS["not_planner"]
    assert hint.endswith("(yours alone until you share them in canopy)")
    client = FakeClient({("POST", "/knowledge/push"): _status(
        403, {"code": "not_planner", "message": "No"})})
    out = run(_tools(client, learning_suite)["push_knowledge_index"](project_id=7,
                                                                     entries=[ENTRY]))
    assert out["what_to_do"] == hint


def test_no_tool_shares_knowledge() -> None:
    """Sharing is a person's act in canopy's UI (D37): the plugin has no tool for it."""
    assert not [n for n in _tools(FakeClient(), work, learning_suite) if "share" in n]


def test_the_review_tool_says_how_criteria_go() -> None:
    doc = _doc(_tools(FakeClient(), work), "submit_review")
    assert "criterion of this task" in doc and "`intent.note`" in doc
    assert "give the other stories' none" in doc
    for words in ("`criteria`", "met | partly | not_met | cannot_tell", "`deferred_reason`",
                  "criteria_dropped", "review_criteria_unmet", "review_criteria_missing",
                  "review_heavy_suite_only", "not a waiver", "writes no criterion's status"):
        assert words in doc, words
    assert inspect.signature(
        _tools(FakeClient(), work)["submit_review"]).parameters["criteria"].default is None


def test_the_execution_read_says_who_and_each_verdict() -> None:
    doc = _doc(_tools(FakeClient(), work), "get_task_execution")
    for words in ("`author_name`", "`holder_name`", "`data.criteria`", "never an email"):
        assert words in doc, words


def test_the_knowledge_tools_say_who_sees_an_entry() -> None:
    tools = _tools(FakeClient(), learning_suite)
    push = _doc(tools, "push_knowledge_index")
    for words in ("`shared_through`", "home_document", "Share with everyone",
                  "token_project_scope"):
        assert words in push, words
    read = _doc(tools, "list_knowledge")
    assert "`shared_by`" in read and "`yours`" in read


def test_only_a_planner_or_the_assignee_sets_components() -> None:
    doc = _doc(_tools(FakeClient(), work), "set_task_components")
    assert "claim is not enough" in doc and "The claim holder, the assignee" not in doc


def test_the_plugin_is_at_0_10() -> None:
    manifest = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())
    version = tuple(int(part) for part in str(manifest["version"]).split("."))
    assert version >= (0, 10, 0)


def _text(*parts: str) -> str:
    return " ".join((PLUGIN.joinpath(*parts)).read_text().split())


def test_the_reviewers_skill_judges_each_criterion_and_relays_what_canopy_says() -> None:
    skill = _text("skills", "reviewing-changes", "SKILL.md")
    for words in ("criteria=[{criterion_ref", "`head_sha`", "exit_contract.review_criteria",
                  "exit_contract.review_heavy", "review_criteria_unmet",
                  "review_criteria_missing", "review_heavy_suite_only", "criteria_dropped",
                  "history.handoff.head_sha", "tell the user"):
        assert words in skill, words
    agent = _text("agents", "change-reviewer.md")
    for words in ("criteria", "head_sha", "advisories"):
        assert words in agent, words


def test_the_reviewer_judges_only_this_tasks_criteria() -> None:
    """The brief lists the other stories' criteria too, as context; canopy drops a verdict on
    one, so a reviewer must neither judge them nor fail the change for them."""
    skill = _text("skills", "reviewing-changes", "SKILL.md")
    for words in ("judge this task's criteria only", "`intent.story.ref`", "`intent.note`",
                  "the feature-wide ones (`story` null)",
                  "give them no verdict, and do not fail the change for them"):
        assert words in skill, words
    assert "judge each acceptance criterion on its own evidence" not in skill
    agent = _text("agents", "change-reviewer.md")
    for words in ("one `criteria` verdict per criterion of this task", "`intent.story.ref`",
                  "`intent.note`", "feature-wide", "no verdict"):
        assert words in agent, words
    assert "per acceptance criterion the brief lists" not in agent


def test_the_queue_skill_covers_a_rework_round_and_who_may_claim() -> None:
    skill = _text("skills", "working-the-queue", "SKILL.md")
    for words in ("criteria_not_met", "not_permitted", "tell the user",
                  "to_status_not_allowed", "evaluation.advisories"):
        assert words in skill, words


def test_the_connected_skill_says_a_session_never_shares() -> None:
    skill = _text("skills", "working-with-the-learning-suite", "SKILL.md")
    for words in ("A session never shares knowledge", "`shared_through`", "`shared_by`",
                  "`criteria`"):
        assert words in skill, words


def test_the_connected_skill_never_sends_the_user_to_share_global_entries() -> None:
    """A Global (library) push is never shareable from a project (D34)."""
    skill = _text("skills", "working-with-the-learning-suite", "SKILL.md")
    for words in ("for a project push, tell the user where to share",
                  "Global (library) entries stay theirs",
                  "personal to the person who pushed them until they share them"):
        assert words in skill, words
    assert "null when only you do: then tell the user where to share" not in skill
    assert "(until you share it, below)" not in skill

