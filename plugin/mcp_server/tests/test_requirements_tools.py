"""Requirements as records (docs/LEARNING_SUITE.md §5, §12.1): what the story, criterion,
evidence and draft-plan tools send canopy, their client references, the refusal form with its
hints, the learning suite contract's arguments, and each tool's answer as an object. A fake
canopy; no network."""

from __future__ import annotations

import asyncio
import inspect
from typing import Any

import pytest
from test_lifecycle_tools import FakeClient, _status, _tools, run

import tools.architecture as architecture
import tools.drafts as drafts
import tools.lifecycle as lifecycle
import tools.specs as specs

NEW = {"add_spec_story", "update_spec_story", "record_criterion_evidence", "add_draft_dependency"}
NS = lifecycle.CLIENT_NAMESPACE

# The learning repository's tools/canopy/contract.json (contract 2.0): the arguments a
# connected session sends each call this file covers. canopy's tools take each of them.
CONTRACT_ARGS = {
    "create_feature": {"project_id", "title", "idea", "for_whom", "why_now", "size",
                       "client_ref"},
    "create_spec": {"project_id", "title", "problem", "context", "out_of_scope", "source_url",
                    "adr_id", "owner_engineer_id", "feature_id", "client_ref"},
    "add_spec_story": {"spec_id", "title", "as_a", "i_want", "so_that", "ref", "client_ref"},
    "add_spec_criterion": {"spec_id", "text", "verification", "sort_order", "story_id", "ref",
                           "kind", "priority", "design_ref", "client_ref"},
    "propose_adr": {"project_id", "title", "proposed_by_id", "context", "decision",
                    "alternatives", "reversibility", "stakeholder_ids", "feature_id"},
    "create_draft_plan": {"project_id", "title", "description", "source", "source_doc_id",
                          "source_doc_version", "feature_id", "client_ref"},
    "add_draft_task": {"plan_id", "name", "task_type", "estimate_days", "story_points",
                       "parent_id", "description", "story_id", "profile", "client_ref"},
    "add_draft_dependency": {"plan_id", "predecessor_id", "successor_id", "type", "lag"},
    "get_draft_plan": {"plan_id"},
    "record_criterion_evidence": {"criterion_id", "verdict", "evidence_url", "note",
                                  "client_ref"},
}


def _all(client: FakeClient) -> dict:
    return _tools(client, specs, drafts, architecture, lifecycle)


def test_the_new_verbs_register() -> None:
    assert NEW <= set(_tools(FakeClient(), specs, drafts))


def test_each_tool_takes_the_contracts_arguments() -> None:
    tools = _all(FakeClient())
    for name, args in CONTRACT_ARGS.items():
        params = set(inspect.signature(tools[name]).parameters)
        assert args <= params, (name, sorted(args - params))


def test_a_story_and_its_criteria() -> None:
    client = FakeClient()
    tools = _tools(client, specs)
    run(tools["add_spec_story"](spec_id=4, title="Refund by card", as_a="buyer",
                                i_want="my refund on my card", so_that="I can pay again",
                                client_ref="acme/pay:PAY-F3:S-1"))
    run(tools["add_spec_criterion"](spec_id=4, text="A refund lands in 5 days", story_id=9,
                                    kind="non_functional", design_ref="D-1",
                                    client_ref="acme/pay:PAY-F3:AC-1.1"))
    run(tools["add_spec_criterion"](spec_id=4, text="Pages load in 2s"))
    assert client.calls == [
        ("POST", "/specs/4/stories", {
            "title": "Refund by card", "as_a": "buyer", "i_want": "my refund on my card",
            "so_that": "I can pay again", "client_ref": "acme/pay:PAY-F3:S-1",
            "client_namespace": NS}),
        ("POST", "/specs/4/criteria", {
            "text": "A refund lands in 5 days", "sort_order": 0, "story_id": 9,
            "kind": "non_functional", "design_ref": "D-1",
            "client_ref": "acme/pay:PAY-F3:AC-1.1", "client_namespace": NS}),
        ("POST", "/specs/4/criteria", {"text": "Pages load in 2s", "sort_order": 0}),
    ]


def test_updates_send_what_changes_and_clear_only_what_may_go() -> None:
    client = FakeClient()
    tools = _tools(client, specs, drafts)
    run(tools["update_spec_story"](story_id=9, priority="should", clear_task=True))
    run(tools["update_spec_criterion"](criterion_id=5, clear=["story_id", "design_ref"]))
    run(tools["update_draft_task"](task_id=3, story_id=9, clear=["profile"]))
    assert client.calls == [
        ("PATCH", "/spec-stories/9", {"priority": "should", "task_id": None}),
        ("PATCH", "/criteria/5", {"story_id": None, "design_ref": None}),
        ("PATCH", "/draft-tasks/3", {"story_id": 9, "profile": None}),
    ]
    bad = run(tools["update_spec_criterion"](criterion_id=5, clear=["status"]))
    assert bad["ok"] is False and "status" in bad["error"]
    assert run(tools["update_spec_story"](story_id=9))["ok"] is False
    assert run(tools["update_draft_task"](task_id=3, clear=["name"]))["ok"] is False
    assert len(client.calls) == 3


def test_a_verdict_with_its_evidence() -> None:
    client = FakeClient()
    run(_tools(client, specs)["record_criterion_evidence"](
        criterion_id=5, verdict="met", evidence_url="https://ci.example.com/run/7",
        note="The refund test passed", case_refs=["V-3"], client_ref="acme/pay:run-7:AC-1.1"))
    assert client.calls == [("POST", "/criteria/5/evidence", {
        "verdict": "met", "evidence_url": "https://ci.example.com/run/7",
        "note": "The refund test passed", "case_refs": ["V-3"],
        "client_ref": "acme/pay:run-7:AC-1.1", "client_namespace": NS})]


def test_a_specs_history_goes_on_its_criteria() -> None:
    """The local run's sessions found no criterion history (§16.6): they called get_spec
    without loading its schema, so an argument they never saw could not help. get_spec reads
    the spec's history by default, in one more call, and puts each criterion's changes on it;
    history=false reads the bundle alone; a refusal is passed on as it came."""
    events = [{"id": 1, "criterion_id": 5, "to_status": "met"},
              {"id": 2, "criterion_id": 6, "to_status": "unmet"},
              {"id": 3, "criterion_id": 5, "to_status": "waived"}]
    spec = {"id": 4, "criteria": [{"id": 5, "ref": "AC-1.1"}, {"id": 6, "ref": "AC-0.1"},
                                  {"id": 7, "ref": "AC-2.1"}]}
    client = FakeClient({("GET", "/specs/4"): spec, ("GET", "/specs/4/history"): events})
    out = run(_tools(client, specs)["get_spec"](spec_id=4))
    assert [[e["id"] for e in c["history"]] for c in out["criteria"]] == [[1, 3], [2], []]
    assert [(m, p) for m, p, _ in client.calls] == [("GET", "/specs/4"),
                                                   ("GET", "/specs/4/history")]

    plain = FakeClient({("GET", "/specs/4"): {"id": 4, "criteria": [{"id": 5}]}})
    out = run(_tools(plain, specs)["get_spec"](spec_id=4, history=False))
    assert "history" not in out["criteria"][0] and len(plain.calls) == 1

    gone = FakeClient({("GET", "/specs/4"): _status(404, {"code": "not_found", "message": "No"})})
    out = run(_tools(gone, specs)["get_spec"](spec_id=4))
    assert out["ok"] is False and len(gone.calls) == 1
    refused = FakeClient({("GET", "/specs/4"): {"id": 4, "criteria": [{"id": 5}]},
                          ("GET", "/specs/4/history"):
                          _status(403, {"code": "feature_disabled", "message": "Off"})})
    out = run(_tools(refused, specs)["get_spec"](spec_id=4))
    assert out["history"]["ok"] is False and "history" not in out["criteria"][0]


def test_a_plan_with_stories_dependencies_and_delegation() -> None:
    client = FakeClient()
    tools = _tools(client, drafts)
    run(tools["create_draft_plan"](project_id=3, title="Refunds", feature_id=7,
                                   client_ref="acme/pay:PAY-F3:plan"))
    run(tools["add_draft_task"](plan_id=2, name="Card refunds", story_id=9,
                                profile={"effort": "heavy"}, client_ref="acme/pay:PAY-F3:S-1"))
    run(tools["add_draft_dependency"](plan_id=2, predecessor_id=11, successor_id=12, type="SS",
                                      lag=2))
    run(tools["finalize_draft_plan"](plan_id=2, delegate=True, open_intake=True))
    run(tools["finalize_draft_plan"](plan_id=2))
    assert client.calls == [
        ("POST", "/projects/3/draft-plans", {
            "title": "Refunds", "description": None, "source": None, "source_doc_id": None,
            "source_doc_version": None, "feature_id": 7, "client_ref": "acme/pay:PAY-F3:plan",
            "client_namespace": NS}),
        ("POST", "/draft-plans/2/tasks", {
            "name": "Card refunds", "type": "task", "estimate_days": 1, "story_points": None,
            "parent_id": None, "description": None, "story_id": 9,
            "profile": {"effort": "heavy"}, "client_ref": "acme/pay:PAY-F3:S-1",
            "client_namespace": NS}),
        ("POST", "/draft-plans/2/dependencies", {
            "predecessor_id": 11, "successor_id": 12, "type": "SS", "lag": 2}),
        ("POST", "/draft-plans/2/finalize", {"delegate": True, "open_intake": True}),
        ("POST", "/draft-plans/2/finalize", {}),
    ]


def test_feature_id_names_the_feature_as_the_contract_says() -> None:
    client = FakeClient()
    tools = _all(client)
    run(tools["create_spec"](project_id=3, title="Refunds", problem="Slow", feature_id=7))
    run(tools["propose_adr"](project_id=3, title="Ledger", proposed_by_id=1, feature_id=7,
                             client_ref="acme/pay:PAY-F3:D-1"))
    run(tools["create_feature"](project_id=3, title="Refunds", client_ref="acme/pay:idea-1"))
    posts = [(path, body.get("feature_id"), body.get("client_ref"))
             for method, path, body in client.calls if method == "POST"]
    assert posts == [("/specs", 7, None), ("/architecture/adrs", 7, "acme/pay:PAY-F3:D-1"),
                     ("/projects/3/features", None, "acme/pay:idea-1")]
    assert all(c[0] == "POST" for c in client.calls)  # an id needs no lookup


def test_refusals_say_what_to_do() -> None:
    cases = [
        (drafts, "add_draft_dependency", ("POST", "/draft-plans/2/dependencies"), 422,
         "dependency_cycle", {"plan_id": 2, "predecessor_id": 1, "successor_id": 2}),
        (drafts, "add_draft_task", ("POST", "/draft-plans/2/tasks"), 409,
         "learning_suite_off", {"plan_id": 2, "name": "X", "profile": {"effort": "heavy"}}),
        (specs, "add_spec_story", ("POST", "/specs/4/stories"), 409, "client_ref_taken",
         {"spec_id": 4, "title": "X", "client_ref": "r"}),
        (specs, "update_spec_criterion", ("PATCH", "/criteria/5"), 403, "planner_only",
         {"criterion_id": 5, "story_id": 9}),
    ]
    for module, name, route, code, error, kwargs in cases:
        client = FakeClient({route: _status(code, {"code": error, "message": "No"})})
        out = run(_tools(client, module)[name](**kwargs))
        assert out["ok"] is False and out["error"]["code"] == error, name
        hints = {**lifecycle.HINTS, **module.HINTS}
        assert out["what_to_do"] == hints[error], name
    # An agent token's finalise: canopy answers a plain 403, and the tool says whose it is.
    client = FakeClient({("POST", "/draft-plans/2/finalize"):
                         _status(403, "reserved for a human")})
    out = run(_tools(client, drafts)["finalize_draft_plan"](plan_id=2, delegate=True))
    assert out["ok"] is False and out["what_to_do"] == drafts.FINALISE_IS_A_PERSONS


def test_each_tool_answers_its_object_unwrapped() -> None:
    """As the lifecycle's tools do (§16.4): each of these declares an object, so FastMCP
    hands a session canopy's answer itself, a refusal included."""
    fastmcp = pytest.importorskip("fastmcp")
    plan = {"id": 2, "tasks": [], "dependencies": [], "stories": []}
    client = FakeClient({("GET", "/draft-plans/2"): plan,
                         ("POST", "/draft-plans/2/dependencies"):
                         _status(409, {"code": "dependency_exists", "message": "No"})})
    mcp = fastmcp.FastMCP("requirements-test")
    specs.register(mcp, client)
    drafts.register(mcp, client)

    async def check() -> None:
        async with fastmcp.Client(mcp) as session:
            listed = {t.name: t for t in await session.list_tools()}
            for name in NEW | {"get_draft_plan", "add_spec_criterion", "add_draft_task",
                               "finalize_draft_plan", "create_spec", "create_draft_plan"}:
                tool = listed[name]
                schema = (getattr(tool, "output_schema", None)
                          or getattr(tool, "outputSchema", None) or {})
                assert schema.get("type") == "object", (name, schema)
                assert not schema.get("x-fastmcp-wrap-result"), (name, schema)
            got = await session.call_tool("get_draft_plan", {"plan_id": 2})
            assert got.structured_content == plan
            refused = await session.call_tool("add_draft_dependency", {
                "plan_id": 2, "predecessor_id": 1, "successor_id": 2})
            assert refused.structured_content["error"]["code"] == "dependency_exists"

    asyncio.run(check())


def test_a_resent_create_answers_the_first_record() -> None:
    """canopy answers a resend with the first record and `existing: true`; the tool passes
    it on untouched, so a session can tell a resend from a new record."""
    first = {"id": 9, "ref": "S-1", "existing": True}
    client = FakeClient({("POST", "/specs/4/stories"): first})
    out = run(_tools(client, specs)["add_spec_story"](spec_id=4, title="Refund by card",
                                                      client_ref="acme/pay:PAY-F3:S-1"))
    assert out == first
    params: dict[str, Any] = dict(inspect.signature(
        _tools(FakeClient(), specs)["add_spec_story"]).parameters)
    assert params["client_ref"].default is None
