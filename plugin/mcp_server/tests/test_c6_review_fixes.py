"""C6's review, fixed (docs/LEARNING_SUITE.md §16.16): the plugin's repros from review C6-B,
each named for its finding, and the tests the fixes added. A fake canopy; no network. A repro
adapted from the reviewer's says how and why."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from test_lifecycle_tools import FakeClient, _status, _tools, run

import tools.outcomes as outcomes

SKILL = Path(__file__).resolve().parents[2] / "skills" / "working-a-feature" / "SKILL.md"


def test_b4_add_outcome_reads_none_as_no_date_as_update_does() -> None:
    """update_outcome reads check_at "none" (and "") as no date; add_outcome sends "none" to
    canopy as a date, which canopy's schema refuses (422)."""
    client = FakeClient()
    tools = _tools(client, outcomes)
    run(tools["add_outcome"](scope_level="project", scope_id=3, statement="Refunds in a day",
                             check_at="none"))
    run(tools["update_outcome"](outcome_id=5, check_at="none"))
    added, updated = client.calls[0][2], client.calls[1][2]
    assert updated == {"check_at": None}
    assert added.get("check_at") is None, added


def test_b4_both_tools_read_a_date_the_same_way() -> None:
    """One parser: "", "none" and "None" are no date in both tools; a date passes as given."""
    client = FakeClient()
    tools = _tools(client, outcomes)
    for value in ("", "None", " none "):
        run(tools["add_outcome"](scope_level="project", scope_id=3, statement="S",
                                 check_at=value))
        run(tools["update_outcome"](outcome_id=5, check_at=value))
    run(tools["add_outcome"](scope_level="project", scope_id=3, statement="S",
                             check_at="2027-01-05"))
    sent = [call[2] for call in client.calls]
    assert all("check_at" not in body for body in sent[0:6:2])
    assert all(body == {"check_at": None} for body in sent[1:6:2])
    assert sent[6]["check_at"] == "2027-01-05"


def test_b2_a_check_date_a_session_may_not_set_says_what_to_do() -> None:
    """§16.14: "a session may set it". A session acting for an engineer gets PATCH
    /outcomes/{id}'s role refusal (PlannerWriter: a plain string) and a malformed date gets
    pydantic's 422: both come back with no code and no what_to_do."""
    client = FakeClient({
        ("PATCH", "/outcomes/5"): _status(
            403, "Requires one of: admin, architect, engineering_manager"),
        ("PATCH", "/outcomes/6"): _status(
            422, [{"loc": ["body", "check_at"], "msg": "Input should be a valid date",
                   "type": "date_from_datetime_parsing"}]),
    })
    tools = _tools(client, outcomes)
    role: Any = run(tools["update_outcome"](outcome_id=5, check_at="2027-01-05"))
    bad: Any = run(tools["update_outcome"](outcome_id=6, check_at="in four weeks"))
    assert role["ok"] is False and bad["ok"] is False
    assert role.get("what_to_do"), role
    assert bad.get("what_to_do"), bad
    # Added by the fix: the hints say what to do, not only that something is.
    assert "propose_changes" in role["what_to_do"] and '"outcome"' in role["what_to_do"]
    assert "YYYY-MM-DD" in bad["what_to_do"]


def test_b2_the_outcome_refusals_keep_their_codes_hints() -> None:
    """A coded refusal keeps its own hint: the verdict's `human_only`, the gate's
    `feature_disabled` (named), a cleared verdict's `invalid_status`; list_outcomes answers
    refusals too (B7)."""
    client = FakeClient({
        ("PATCH", "/outcomes/5"): _status(403, {"code": "human_only", "field": "status"}),
        ("PATCH", "/outcomes/6"): _status(422, {"code": "invalid_status", "field": "status"}),
        ("GET", "/outcomes"): _status(403, {"code": "feature_disabled",
                                            "feature": "portfolio.outcomes"}),
    })
    tools = _tools(client, outcomes)
    verdict: Any = run(tools["update_outcome"](outcome_id=5, status="validated"))
    cleared: Any = run(tools["update_outcome"](outcome_id=6, current_value=3.0))
    listed: Any = run(tools["list_outcomes"](scope_level="project", scope_id=3))
    assert "a person's" in verdict["what_to_do"]
    assert "cannot be cleared" in cleared["what_to_do"]
    assert listed["ok"] is False and "portfolio.outcomes" in listed["what_to_do"]


def test_b13_a_session_does_not_rewrite_the_bet() -> None:
    """Adapted (the decisions' B13): canopy's rule stands, a planner's session may change the
    statement, metric and targets, so the tool still sends what it is given. The suite's
    restraint (its B3) is its own: what changes is the texts. The skill's learn row tells a
    session to set the check date (`check_at`), not the target date, and update_outcome's
    docstring says the bet is the person's, changed only when they ask."""
    client = FakeClient()
    tool = _tools(client, outcomes)["update_outcome"]
    run(tool(outcome_id=5, target_value=1.0, target_date="2027-01-01",
             statement="A smaller bet", metric="anything"))
    sent = client.calls[0][2]
    assert {"target_value", "target_date", "statement", "metric"} <= set(sent)
    doc = " ".join((tool.__doc__ or "").split())
    assert "the bet itself, the person's" in doc and "only when the person asks" in doc
    learn = next(line for line in SKILL.read_text().splitlines() if line.startswith("| learn"))
    assert "check_at" in learn and "the outcome's target date" not in learn
    assert "change them only when they ask" in learn


# --------------------------------------------------------------------------- #
# The plugin's refusals
# --------------------------------------------------------------------------- #


def test_b5_a_missing_claims_hint_is_not_about_projects_and_the_board() -> None:
    """C6's work HINTS["not_found"] answers every work tool's 404, a missing claim included
    (work_service.get_claim: `not_found`, "Claim not found"), with "list_projects lists the
    projects, get_board a project's tasks" — neither shows a claim."""
    import tools.work as work

    client = FakeClient({("POST", "/work/claims/999/release"):
                         _status(404, {"code": "not_found", "message": "Claim not found"})})
    refused: Any = run(_tools(client, work)["release_work"](claim_id=999, reason="done"))
    assert refused["ok"] is False and refused["status_code"] == 404
    assert "get_board" not in refused.get("what_to_do", ""), refused["what_to_do"]
    # Added by the fix: it names the tools that do show a claim (decision D2).
    assert "get_task_execution" in refused["what_to_do"]
    assert "claim_work" in refused["what_to_do"]


def test_b5_other_not_founds_keep_the_project_hint() -> None:
    import tools.work as work

    client = FakeClient({("GET", "/tasks/77/execution"):
                         _status(404, {"code": "not_found", "message": "Task not found"})})
    refused: Any = run(_tools(client, work)["get_task_execution"](task_id=77))
    assert "get_board" in refused["what_to_do"]


def test_b6_list_rules_with_its_gate_off_says_what_to_do() -> None:
    """§16.14: "`list_rules` gains `what_to_do`". The rules router sits behind
    `ai.stage_policy`; with it off, list_rules answers 403 `feature_disabled` with no
    what_to_do (work's _refusal has no gate hint, where tools.lifecycle.answer names the
    gate)."""
    import tools.work as work

    client = FakeClient({("GET", "/rules/effective"):
                         _status(403, {"code": "feature_disabled",
                                       "feature": "ai.stage_policy"})})
    refused: Any = run(_tools(client, work)["list_rules"](project_id=3))
    assert refused["ok"] is False and refused["status_code"] == 403
    assert "ai.stage_policy" in refused.get("what_to_do", ""), refused
    assert "admin" in refused["what_to_do"]  # who switches it back on (the decisions' B6)


def test_b7_the_calls_2_3_should_take_answer_refusals_as_the_rest_do() -> None:
    """§16.14 lists `create_retrospective(kind="project_retro")` (and `list_alerts`,
    `get_initiative_digest`) for contract 2.3, but these still raise on canopy's 4xx: with
    `governance.retros` off, create_retrospective raises httpx.HTTPStatusError instead of
    answering `{ok: false, status_code, error, what_to_do}`."""
    import tools.planning as planning

    client = FakeClient({("POST", "/projects/3/retrospectives"):
                         _status(403, {"code": "feature_disabled",
                                       "feature": "governance.retros"})})
    refused: Any = run(_tools(client, planning)["create_retrospective"](project_id=3))
    assert refused["ok"] is False
    assert "governance.retros" in refused["what_to_do"]  # added by the fix


def test_b7_alerts_and_the_digest_answer_refusals_too() -> None:
    import tools.planning as planning
    import tools.projects as projects

    client = FakeClient({
        ("GET", "/projects/9/alerts"): _status(404, "Project not found"),
        ("GET", "/initiatives/4/digest"): _status(403, {"code": "feature_disabled",
                                                        "feature": "portfolio.initiatives"}),
    })
    tools = _tools(client, planning, projects)
    alerts: Any = run(tools["list_alerts"](project_id=9))
    digest: Any = run(tools["get_initiative_digest"](initiative_id=4))
    assert alerts["ok"] is False and alerts["status_code"] == 404
    assert digest["ok"] is False and "portfolio.initiatives" in digest["what_to_do"]
    for name in ("list_alerts", "get_initiative_digest", "create_retrospective"):
        assert "{ok: false" in " ".join((tools[name].__doc__ or "").split()), name
    assert "outcome_check_due" in (tools["list_alerts"].__doc__ or "")
    assert "Feature lifecycle" in (tools["create_retrospective"].__doc__ or "")
    assert "features_stalled" in (tools["get_initiative_digest"].__doc__ or "")


def test_b7_the_work_and_sprint_tools_answer_a_400() -> None:
    """§16.14 says the work and sprint tools answer all five statuses: a 400 too."""
    import tools.sprints as sprints
    import tools.work as work

    bad = _status(400, {"code": "bad_request", "message": "No"})
    client = FakeClient({("GET", "/rules/effective"): bad, ("GET", "/teams/2/delivery"): bad})
    tools = _tools(client, work, sprints)
    for out in (run(tools["list_rules"](project_id=3)),
                run(tools["get_team_delivery"](team_id=2))):
        assert out["ok"] is False and out["status_code"] == 400
