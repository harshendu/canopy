"""The C3 follow-ups in the tools (docs/LEARNING_SUITE.md §14.2, §16.5): a person's acts that
canopy refuses a session (a decision's review, an outcome's verdict, a criterion's waiver,
removing a draft task with a floor) come back in the refusal form with what to do; the same
fitness rule answers the rule already there; a switched-off gate is named. A fake canopy; no
network."""

from __future__ import annotations

import httpx
from test_lifecycle_tools import FakeClient, _status, _tools, run

import tools.architecture as architecture
import tools.drafts as drafts
import tools.lifecycle as lifecycle
import tools.outcomes as outcomes
import tools.specs as specs


def _human_only(field: str) -> httpx.HTTPStatusError:
    return _status(403, {"code": "human_only", "message": "A person's", "field": field})


def test_a_persons_acts_come_back_as_refusals_with_what_to_do() -> None:
    cases = [
        (architecture, "comment_adr", ("POST", "/architecture/adrs/4/comments"), "kind",
         {"adr_id": 4, "body": "LGTM", "kind": "approve"}),
        (outcomes, "update_outcome", ("PATCH", "/outcomes/6"), "status",
         {"outcome_id": 6, "status": "validated"}),
        (outcomes, "add_outcome", ("POST", "/outcomes"), "status",
         {"scope_level": "project", "scope_id": 3, "statement": "A bet"}),
        (specs, "update_spec_criterion", ("PATCH", "/criteria/5"), "status",
         {"criterion_id": 5, "status": "waived"}),
        (specs, "record_criterion_evidence", ("POST", "/criteria/5/evidence"), "status",
         {"criterion_id": 5, "verdict": "waived"}),
        (drafts, "delete_draft_task", ("DELETE", "/draft-tasks/7"), "profile",
         {"task_id": 7}),
    ]
    for module, name, route, field, kwargs in cases:
        client = FakeClient({route: _human_only(field)})
        out = run(_tools(client, module)[name](**kwargs))
        assert (out["ok"], out["status_code"], out["error"]["code"]) == (
            False, 403, "human_only"), name
        assert out["what_to_do"] == module.HINTS["human_only"], name
    # Each says what the session does instead, and that the person decides in canopy.
    assert "plain comment" in architecture.HINTS["human_only"]
    assert "current_value" in outcomes.HINTS["human_only"]
    assert "met or unmet" in specs.HINTS["human_only"]
    assert "removed by a person" in drafts.HINTS["human_only"]


def test_a_comment_is_sent_as_given() -> None:
    client = FakeClient({("POST", "/architecture/adrs/4/comments"): {"id": 1}})
    out = run(_tools(client, architecture)["comment_adr"](adr_id=4, body="Worth a spike."))
    assert out == {"id": 1}
    assert client.calls == [("POST", "/architecture/adrs/4/comments", {
        "body": "Worth a spike.", "kind": "comment", "engineer_id": None,
        "author_name": None})]


def test_a_comment_sent_twice_carries_its_client_reference() -> None:
    """Contract 2.2: `comment_adr` takes `client_ref`, sent in the suite's namespace, so a
    retried post is posted once (canopy answers the first, `existing: true`)."""
    client = FakeClient({("POST", "/architecture/adrs/4/comments"): {"id": 1,
                                                                      "existing": True}})
    out = run(_tools(client, architecture)["comment_adr"](
        adr_id=4, body="Review of PAY-F1.", client_ref="PAY-F1:review-1:D-1"))
    assert out == {"id": 1, "existing": True}
    assert client.calls == [("POST", "/architecture/adrs/4/comments", {
        "body": "Review of PAY-F1.", "kind": "comment", "engineer_id": None,
        "author_name": None, "client_ref": "PAY-F1:review-1:D-1",
        "client_namespace": lifecycle.CLIENT_NAMESPACE})]


def test_the_same_fitness_rule_answers_the_rule_there() -> None:
    there = {"id": 9, "adr_id": 4, "kind": "forbid", "source_component_id": 1,
             "target_component_id": 2, "description": "Through the queue", "existing": True}
    client = FakeClient({("POST", "/architecture/adrs/4/fitness"): there})
    out = run(_tools(client, architecture)["add_adr_fitness"](
        adr_id=4, source_component_id=1, target_component_id=2))
    assert out == there
    # A refusal comes back in the refusal form, not as an error the session cannot read.
    client = FakeClient({("POST", "/architecture/adrs/4/fitness"):
                         _status(400, "Components must belong to the ADR's project")})
    out = run(_tools(client, architecture)["add_adr_fitness"](
        adr_id=4, source_component_id=1, target_component_id=20))
    assert (out["ok"], out["status_code"]) == (False, 400)


def test_a_switched_off_gate_is_named() -> None:
    """The gate hint names the gate canopy reported (`feature`), not always the lifecycle's."""
    for module, name, route, gate, kwargs in (
        (specs, "get_spec", ("GET", "/specs/4"), "governance.specs", {"spec_id": 4}),
        (architecture, "comment_adr", ("POST", "/architecture/adrs/4/comments"),
         "architecture", {"adr_id": 4, "body": "x"}),
        (lifecycle, "get_feature", ("GET", "/lifecycle/features/PAY-F3"),
         "planning.lifecycle", {"feature": "PAY-F3"}),
    ):
        client = FakeClient({route: _status(403, {"code": "feature_disabled", "feature": gate,
                                                  "message": "Switched off"})})
        out = run(_tools(client, module)[name](**kwargs))
        assert out["error"]["code"] == "feature_disabled", name
        assert out["what_to_do"] == lifecycle.gate_hint(gate), name
        assert gate in out["what_to_do"], name
        if gate != "planning.lifecycle":
            assert "planning.lifecycle" not in out["what_to_do"], name
    # A refusal that names no gate keeps the general hint.
    client = FakeClient({("GET", "/specs/4"): _status(403, {"code": "feature_disabled"})})
    out = run(_tools(client, specs)["get_spec"](spec_id=4))
    assert out["what_to_do"] == lifecycle.HINTS["feature_disabled"]


def test_an_outcomes_numbers_and_date_are_sent_as_given() -> None:
    """A session records what it measured and, for a planner, the bet's target: its value and
    its date (the learn stage sets the date, skill working-a-feature)."""
    client = FakeClient()
    run(_tools(client, outcomes)["update_outcome"](outcome_id=6, current_value=2,
                                                   target_date="2027-03-01"))
    assert client.calls == [("PATCH", "/outcomes/6", {"current_value": 2,
                                                      "target_date": "2027-03-01"})]
