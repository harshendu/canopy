"""The M4 trials' canopy findings, as the plugin carries them (docs/LEARNING_SUITE.md §16.17):
`record_activity` sends `occurred_at` (finding 4) and names its refusal, a QA case's
`evidence_url` goes to canopy as the session gives it (finding 1), and a `human_only` refusal
carries canopy's own `what_to_do` for the route it refused (finding 9). A fake canopy; no
network."""

from __future__ import annotations

from typing import Any

from test_lifecycle_tools import FakeClient, _status, _tools, run

import tools.connectors as connectors
import tools.drafts as drafts
import tools.lifecycle as lifecycle
import tools.work as work


def test_record_activity_sends_the_stated_time() -> None:
    client = FakeClient()
    tools = _tools(client, connectors)
    run(tools["record_activity"](project_id=9, kind="deploy", summary="v2",
                                 occurred_at="2026-12-14T10:08:00Z"))
    run(tools["record_activity"](project_id=9, kind="deploy", summary="v3"))
    [(_, path, stated), (_, _, plain)] = client.calls
    assert path == "/projects/9/activity"
    assert stated["occurred_at"] == "2026-12-14T10:08:00Z"
    assert "occurred_at" not in plain  # left out: the event happened at the call


def test_record_activity_names_a_refused_time() -> None:
    client = FakeClient({("POST", "/projects/9/activity"): _status(422, {
        "code": "invalid_occurred_at", "field": "occurred_at",
        "message": "occurred_at is more than 5 minutes in the future"})})
    refused: Any = run(_tools(client, connectors)["record_activity"](
        project_id=9, kind="deploy", summary="v2", occurred_at="2027-01-01T00:00:00Z"))
    assert refused["ok"] is False and refused["status_code"] == 422
    assert refused["error"]["code"] == "invalid_occurred_at"
    assert refused["what_to_do"] == connectors.ACTIVITY_HINTS["invalid_occurred_at"]
    assert "ISO 8601" in refused["what_to_do"] and "UTC" in refused["what_to_do"]


def test_a_qa_cases_link_goes_to_canopy() -> None:
    client = FakeClient()
    run(_tools(client, work)["submit_review"](
        claim_id=4, verdict="pass", kind="qa_report",
        cases=[{"criterion_ref": "AC-1.1", "result": "pass", "ref": "QA-1",
                "evidence_url": "https://ci.example.com/run/1"}]))
    [(_, path, body)] = [c for c in client.calls if c[1].endswith("/submit")]
    assert path == "/work/claims/4/submit"
    assert body["review"]["cases"][0]["evidence_url"] == "https://ci.example.com/run/1"


def test_a_human_only_refusal_carries_canopys_what_to_do() -> None:
    """Finalising a draft plan is a person's: canopy says so for the route, and the draft
    tools' own `human_only` hint (about a draft task's floor) no longer stands in for it."""
    said = "Finalising a draft plan turns it into work, and is a person's."
    client = FakeClient({("POST", "/draft-plans/5/finalize"): _status(403, {
        "code": "human_only", "message": "Finalising a draft plan is a person's.",
        "what_to_do": said})})
    refused: Any = run(_tools(client, drafts)["finalize_draft_plan"](plan_id=5))
    assert refused["ok"] is False and refused["status_code"] == 403
    assert refused["what_to_do"] == said
    # Without canopy's own words, the tool's hint stands, as before.
    bare = FakeClient({("POST", "/draft-plans/5/finalize"): _status(403, {
        "code": "human_only", "message": "A person's"})})
    hinted: Any = run(_tools(bare, drafts)["finalize_draft_plan"](plan_id=5))
    assert hinted["what_to_do"] == drafts.HINTS["human_only"]
    # And a gate that is off still names the gate.
    off = FakeClient({("POST", "/draft-plans/5/finalize"): _status(403, {
        "code": "feature_disabled", "feature": "planning.drafts", "what_to_do": "x"})})
    gated: Any = run(_tools(off, drafts)["finalize_draft_plan"](plan_id=5))
    assert gated["what_to_do"] == lifecycle.gate_hint("planning.drafts")
