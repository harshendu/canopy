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
import tools.docs as docs
import tools.drafts as drafts
import tools.learning_suite as learning_suite
import tools.lifecycle as lifecycle
import tools.specs as specs
import tools.work as work

NEW = {"add_spec_story", "update_spec_story", "record_criterion_evidence", "add_draft_dependency"}
NS = lifecycle.CLIENT_NAMESPACE

# The learning repository's tools/canopy/contract.json, contract 2.1 (docs/LEARNING_SUITE.md
# §12): for each call this file pins, the arguments a connected session may send, and those it
# always sends (`required`). Contract 2.1 corrects advance_feature (feature, target, go_on,
# note), adds optional arguments (get_feature.history, create_feature.no_outcome,
# add_spec_story.narrative/priority, add_draft_dependency.client_ref, propose_adr.client_ref,
# component_ids and an optional proposed_by_id, get_dev_profile.feature) and the calls from
# update_spec_story to reopen_feature below. No my_workspace: propose_adr takes the caller's
# engineer itself. A minor version: a suite at 2.0 still connects (the handshake compares
# majors). canopy speaks 2.2 since the suite's L-8 (docs/LEARNING_SUITE.md §16.13): what it adds,
# and each later minor, is pinned with every other call in tests/test_contract_pin.py; this
# file's calls are all in those.
CONTRACT_VERSION = "2.5"
CONTRACT_ARGS = {
    "create_feature": {"project_id", "title", "idea", "for_whom", "why_now", "size",
                       "no_outcome", "client_ref"},
    "get_feature": {"feature", "history"},
    "advance_feature": {"feature", "target", "go_on", "note"},
    "get_dev_profile": {"task_id", "project_id", "feature"},
    "create_spec": {"project_id", "title", "problem", "context", "out_of_scope", "source_url",
                    "adr_id", "owner_engineer_id", "feature_id", "client_ref"},
    "add_spec_story": {"spec_id", "title", "as_a", "i_want", "so_that", "narrative",
                       "priority", "ref", "client_ref"},
    "add_spec_criterion": {"spec_id", "text", "verification", "sort_order", "story_id", "ref",
                           "kind", "priority", "design_ref", "client_ref"},
    "propose_adr": {"project_id", "title", "proposed_by_id", "context", "decision",
                    "alternatives", "reversibility", "stakeholder_ids", "feature_id",
                    "client_ref", "component_ids"},
    "create_draft_plan": {"project_id", "title", "description", "source", "source_doc_id",
                          "source_doc_version", "feature_id", "client_ref"},
    "add_draft_task": {"plan_id", "name", "task_type", "estimate_days", "story_points",
                       "parent_id", "description", "story_id", "profile", "client_ref"},
    "add_draft_dependency": {"plan_id", "predecessor_id", "successor_id", "type", "lag",
                             "client_ref"},
    "get_draft_plan": {"plan_id"},
    "record_criterion_evidence": {"criterion_id", "verdict", "evidence_url", "note",
                                  "client_ref"},
    # The calls 2.1 adds.
    "update_spec_story": {"story_id", "title", "as_a", "i_want", "so_that", "narrative",
                          "priority"},
    "update_spec_criterion": {"criterion_id", "text", "verification", "story_id", "kind",
                              "priority", "design_ref"},  # never `status`: a verdict is evidence
    "get_spec": {"spec_id", "history"},
    "record_design_doc_version": {"doc_id", "version", "content_hash", "change_summary"},
    "update_draft_task": {"task_id", "name", "estimate_days", "story_points", "description",
                          "story_id", "profile"},
    "delete_draft_task": {"task_id"},
    "list_components": {"project_id"},
    "list_rules": {"project_id"},
    "reopen_feature": {"feature", "target", "reason"},
}
CONTRACT_REQUIRED = {
    "create_feature": {"project_id", "title"},
    "get_feature": {"feature"},
    "advance_feature": {"feature"},
    "get_dev_profile": set(),
    "create_spec": {"project_id", "title", "problem"},
    "add_spec_story": {"spec_id", "title"},
    "add_spec_criterion": {"spec_id", "text"},
    "propose_adr": {"project_id", "title"},
    "create_draft_plan": {"project_id", "title"},
    "add_draft_task": {"plan_id", "name"},
    "add_draft_dependency": {"plan_id", "predecessor_id", "successor_id"},
    "get_draft_plan": {"plan_id"},
    "record_criterion_evidence": {"criterion_id", "verdict"},
    "update_spec_story": {"story_id"},
    "update_spec_criterion": {"criterion_id"},
    "get_spec": {"spec_id"},
    "record_design_doc_version": {"doc_id"},
    "update_draft_task": {"task_id"},
    "delete_draft_task": {"task_id"},
    "list_components": {"project_id"},
    "list_rules": {"project_id"},
    "reopen_feature": {"feature", "target", "reason"},
}


def _all(client: FakeClient) -> dict:
    return _tools(client, specs, drafts, architecture, lifecycle, learning_suite, docs, work)


def test_the_new_verbs_register() -> None:
    assert NEW <= set(_tools(FakeClient(), specs, drafts))


def test_each_tool_takes_the_contracts_arguments() -> None:
    """A contract argument a tool does not take fails here (canopy's argument check would
    refuse every call that sends it); so does a parameter the tool requires that the contract
    does not always send (M7: propose_adr's proposed_by_id)."""
    assert set(CONTRACT_REQUIRED) == set(CONTRACT_ARGS)
    assert "my_workspace" not in CONTRACT_ARGS
    tools = _all(FakeClient())
    for name, args in CONTRACT_ARGS.items():
        assert name in tools, name
        signature = inspect.signature(tools[name]).parameters
        params = set(signature)
        assert args <= params, (name, sorted(args - params))
        assert CONTRACT_REQUIRED[name] <= args, name
        required = {p for p, spec in signature.items() if spec.default is inspect.Parameter.empty}
        assert required <= CONTRACT_REQUIRED[name], (name, sorted(required - CONTRACT_REQUIRED[name]))


def test_the_contract_version_is_canopys() -> None:
    """The pin and canopy's own CONTRACT_VERSION move together (backend/app/services/
    suite_vocabulary.py); the handshake compares majors."""
    from pathlib import Path

    source = (Path(__file__).resolve().parents[3] / "backend" / "app" / "services"
              / "suite_vocabulary.py").read_text()
    assert f'CONTRACT_VERSION = "{CONTRACT_VERSION}"' in source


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
    # What the tool refuses itself says what to do, as canopy's refusals do.
    refused = [
        run(tools["update_spec_criterion"](criterion_id=5, clear=["status"])),
        run(tools["update_spec_criterion"](criterion_id=5)),
        run(tools["update_spec_story"](story_id=9)),
        run(tools["update_draft_task"](task_id=3, clear=["name"])),
    ]
    assert "status" in refused[0]["error"]["message"]
    assert [(r["ok"], bool(r["what_to_do"])) for r in refused] == [(False, True)] * 4
    # The spec tools' own refusals come in canopy's form: a 422 with a code (the C3
    # follow-ups).
    assert [(r["status_code"], r["error"]["code"]) for r in refused[:3]] == [
        (422, "invalid_field"), (422, "nothing_to_change"), (422, "nothing_to_change")]
    assert refused[0]["error"]["field"] == "clear"
    assert "record_criterion_evidence" in refused[1]["what_to_do"]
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
    without loading its schema, so an argument they never saw could not help. canopy's bundle
    carries each criterion's latest changes (and how many earlier ones it leaves out), so
    get_spec is one call; history=false asks for the bundle without them."""
    spec = {"id": 4, "criteria": [{"id": 5, "history": [{"id": 3}], "history_omitted": 0}]}
    client = FakeClient({("GET", "/specs/4"): spec})
    out = run(_tools(client, specs)["get_spec"](spec_id=4))
    assert out == spec and client.calls == [("GET", "/specs/4", None)]

    lean = FakeClient({("GET", "/specs/4"): {"id": 4, "criteria": [{"id": 5}]}})
    run(_tools(lean, specs)["get_spec"](spec_id=4, history=False))
    assert lean.calls == [("GET", "/specs/4", {"history": "false"})]

    gone = FakeClient({("GET", "/specs/4"): _status(404, {"code": "not_found", "message": "No"})})
    out = run(_tools(gone, specs)["get_spec"](spec_id=4))
    assert out["ok"] is False and len(gone.calls) == 1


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


def test_a_proposal_takes_the_callers_engineer_and_names_components() -> None:
    """propose_adr leaves proposed_by_id out unless it is given (canopy takes the caller's
    engineer, an agent token's issuer's) and sends the components the decision touches."""
    client = FakeClient()
    tools = _tools(client, architecture)
    run(tools["propose_adr"](project_id=3, title="Ledger", component_ids=[4, 5],
                             reversibility="one_way"))
    run(tools["propose_adr"](project_id=3, title="Queue", proposed_by_id=2))
    first, second = [body for _, path, body in client.calls if path == "/architecture/adrs"]
    assert "proposed_by_id" not in first and first["component_ids"] == [4, 5]
    assert first["status"] == "proposed" and first["reversibility"] == "one_way"
    assert second["proposed_by_id"] == 2 and second["component_ids"] == []
    assert "proposed_by_id" in architecture.HINTS["no_engineer"]
    assert "Link to a login" in architecture.HINTS["no_engineer"]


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
        (architecture, "propose_adr", ("POST", "/architecture/adrs"), 422, "no_engineer",
         {"project_id": 3, "title": "Ledger"}),
        (architecture, "propose_adr", ("POST", "/architecture/adrs"), 422, "invalid_component",
         {"project_id": 3, "title": "Ledger", "component_ids": [40]}),
        # The second round: a draft task's floor is a person's; a spec's structure, its
        # project's planners'.
        (drafts, "update_draft_task", ("PATCH", "/draft-tasks/7"), 403, "human_only",
         {"task_id": 7, "profile": {"minimum": "heavy"}}),
        (specs, "update_spec_story", ("PATCH", "/spec-stories/8"), 403, "not_initiative_lead",
         {"story_id": 8, "title": "Export"}),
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
