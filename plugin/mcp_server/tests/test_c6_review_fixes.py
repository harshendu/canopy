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

