"""Every call of the learning suite's contract, pinned against canopy's tools
(docs/LEARNING_SUITE.md §16.7, §16.9, §16.13, §16.17; B11): each call is a tool, each argument
the contract names is still accepted, and every argument a tool adds is optional. canopy speaks
2.5, and the pins of 2.1, 2.2, 2.3 and 2.4 stay beside it: a suite at 2.1, 2.2, 2.3 or 2.4 makes
every call it knows against canopy at 2.5. `tests/data/contract-2.1-calls.json` to
`contract-2.5-calls.json` are the calls of the learning repository's tools/canopy/contract.json
at each version; every one of them is built."""

from __future__ import annotations

import inspect
import json
from pathlib import Path

import pytest
from test_lifecycle_tools import FakeClient, FakeMCP

import tools.architecture as architecture
import tools.connectors as connectors
import tools.delivery as delivery
import tools.docs as docs
import tools.drafts as drafts
import tools.learning_suite as learning_suite
import tools.lifecycle as lifecycle
import tools.metadata as metadata
import tools.outcomes as outcomes
import tools.planning as planning
import tools.projects as projects
import tools.proposals as proposals
import tools.scenarios as scenarios
import tools.specs as specs
import tools.sprints as sprints
import tools.team as team
import tools.tracking as tracking
import tools.work as work

DATA = Path(__file__).parent / "data"
PIN = json.loads((DATA / "contract-2.1-calls.json").read_text())
CALLS: dict[str, dict] = PIN["calls"]
PIN_2_2 = json.loads((DATA / "contract-2.2-calls.json").read_text())
CALLS_2_2: dict[str, dict] = PIN_2_2["calls"]
# What 2.2 adds (the umbrella's L-8; docs/LEARNING_SUITE.md §16.7 and §16.10): ten calls and
# optional arguments on five calls of 2.1.
NEW_IN_2_2 = {"find_work", "check_advance", "get_task_execution", "get_gate", "wait_for_gate",
              "list_gates", "ask_human", "report_progress", "release_work", "list_knowledge"}
ARGS_NEW_IN_2_2 = {
    "submit_plan": {"provenance", "citations"},
    "submit_work": {"provenance", "citations"},
    "submit_review": {"provenance", "citations"},
    "comment_adr": {"client_ref"},
    "push_knowledge_index": {"scope_level", "scope_label", "source_version", "complete",
                             "retired", "home_doc_id"},
}
PIN_2_3 = json.loads((DATA / "contract-2.3-calls.json").read_text())
CALLS_2_3: dict[str, dict] = PIN_2_3["calls"]
# What 2.3 adds (the umbrella's L-9, from canopy's C6; docs/LEARNING_SUITE.md §16.14 and
# §16.17): the feature's close, its traceability and the lifecycle measures, the outcome's
# check date on a call of 2.2, and — amended after the M4 trials, before 2.3 merged — a
# deploy's own time on `record_activity`.
NEW_IN_2_3 = {"set_feature_state", "get_feature_traceability", "get_lifecycle_metrics"}
ARGS_NEW_IN_2_3 = {"update_outcome": {"check_at"}, "record_activity": {"occurred_at"}}
PIN_2_4 = json.loads((DATA / "contract-2.4-calls.json").read_text())
CALLS_2_4: dict[str, dict] = PIN_2_4["calls"]
# 2.4 adds no call and no argument (the suite's run ledger; docs/LEARNING_SUITE.md §16.20): it
# widens the `provenance` object that submit_plan, submit_work and submit_review carry.
PIN_2_5 = json.loads((DATA / "contract-2.5-calls.json").read_text())
CALLS_2_5: dict[str, dict] = PIN_2_5["calls"]
# 2.5 adds no call and one optional argument: a review's verdict per acceptance criterion
# (the high-gaps design §7).
ARGS_NEW_IN_2_5 = {"submit_review": {"criteria"}}
MODULES = (projects, proposals, planning, connectors, team, architecture, drafts, scenarios,
           metadata, docs, specs, delivery, outcomes, sprints, tracking, work, learning_suite,
           lifecycle)


def _every_tool() -> dict:
    mcp = FakeMCP()
    for module in MODULES:
        module.register(mcp, FakeClient())
    return mcp.tools


TOOLS = _every_tool()


def test_the_pin_is_all_of_2_1() -> None:
    assert PIN["contract"] == "2.1"
    assert len(CALLS) == 48
    assert set(TOOLS) >= {"submit_work", "claim_work", "connect_learning_suite"}


def test_every_call_of_2_1_is_built() -> None:
    assert sorted(name for name in CALLS if name not in TOOLS) == []


@pytest.mark.parametrize("name", sorted(CALLS))
def test_every_call_of_2_1_takes_its_arguments_and_adds_only_optional_ones(name: str) -> None:
    call = CALLS[name]
    parameters = inspect.signature(TOOLS[name]).parameters
    accepted = set(parameters)
    assert set(call["args"]) <= accepted, (name, sorted(set(call["args"]) - accepted))
    required = {p for p, spec in parameters.items() if spec.default is inspect.Parameter.empty}
    assert required <= set(call["required"]), (name, sorted(required - set(call["required"])))


def test_the_pin_of_2_2_is_2_1_and_what_2_2_adds() -> None:
    """2.2 is a minor version: every call of 2.1 is in it with the same required arguments,
    and what it adds is ten calls and optional arguments."""
    assert PIN_2_2["contract"] == "2.2"
    assert len(CALLS_2_2) == 58
    assert set(CALLS_2_2) - set(CALLS) == NEW_IN_2_2
    assert {name for name, call in CALLS_2_2.items() if call.get("added") == "2.2"} == NEW_IN_2_2
    for name, call in CALLS.items():
        assert set(call["args"]) <= set(CALLS_2_2[name]["args"]), name
        assert set(call["required"]) == set(CALLS_2_2[name]["required"]), name
    added = {name: set(CALLS_2_2[name]["args"]) - set(call["args"])
             for name, call in CALLS.items()}
    assert {name: args for name, args in added.items() if args} == ARGS_NEW_IN_2_2
    for name, args in ARGS_NEW_IN_2_2.items():
        assert set(CALLS_2_2[name]["args_added"]) == args, name
        assert not args & set(CALLS_2_2[name]["required"]), name


@pytest.mark.parametrize("name", sorted(CALLS_2_2))
def test_every_call_of_2_2_takes_its_arguments_and_adds_only_optional_ones(name: str) -> None:
    assert name in TOOLS, name
    call = CALLS_2_2[name]
    parameters = inspect.signature(TOOLS[name]).parameters
    accepted = set(parameters)
    assert set(call["args"]) <= accepted, (name, sorted(set(call["args"]) - accepted))
    required = {p for p, spec in parameters.items() if spec.default is inspect.Parameter.empty}
    assert required <= set(call["required"]), (name, sorted(required - set(call["required"])))


def test_the_pin_of_2_3_is_2_2_and_what_2_3_adds() -> None:
    """2.3 is a minor version: every call of 2.2 is in it with the same required arguments,
    and what it adds is three calls and one optional argument."""
    assert PIN_2_3["contract"] == "2.3"
    assert len(CALLS_2_3) == 61
    assert set(CALLS_2_3) - set(CALLS_2_2) == NEW_IN_2_3
    assert {name for name, call in CALLS_2_3.items() if call.get("added") == "2.3"} == NEW_IN_2_3
    assert {name for name, call in CALLS_2_3.items() if call.get("added") == "2.2"} == NEW_IN_2_2
    for name, call in CALLS_2_2.items():
        assert set(call["args"]) <= set(CALLS_2_3[name]["args"]), name
        assert set(call["required"]) == set(CALLS_2_3[name]["required"]), name
    added = {name: set(CALLS_2_3[name]["args"]) - set(call["args"])
             for name, call in CALLS_2_2.items()}
    assert {name: args for name, args in added.items() if args} == ARGS_NEW_IN_2_3
    for name, args in ARGS_NEW_IN_2_3.items():
        assert set(CALLS_2_3[name]["args_added"]) == args, name
        assert not args & set(CALLS_2_3[name]["required"]), name


@pytest.mark.parametrize("name", sorted(CALLS_2_3))
def test_every_call_of_2_3_takes_its_arguments_and_adds_only_optional_ones(name: str) -> None:
    assert name in TOOLS, name
    call = CALLS_2_3[name]
    parameters = inspect.signature(TOOLS[name]).parameters
    accepted = set(parameters)
    assert set(call["args"]) <= accepted, (name, sorted(set(call["args"]) - accepted))
    required = {p for p, spec in parameters.items() if spec.default is inspect.Parameter.empty}
    assert required <= set(call["required"]), (name, sorted(required - set(call["required"])))


def test_2_4_adds_no_call() -> None:
    """2.4 is 2.3's calls with the same arguments: it widens provenance's keys, not a call."""
    assert PIN_2_4["contract"] == "2.4"
    assert len(CALLS_2_4) == 61
    assert CALLS_2_4 == CALLS_2_3


@pytest.mark.parametrize("name", sorted(CALLS_2_4))
def test_every_call_of_2_4_takes_its_arguments_and_adds_only_optional_ones(name: str) -> None:
    assert name in TOOLS, name
    call = CALLS_2_4[name]
    parameters = inspect.signature(TOOLS[name]).parameters
    accepted = set(parameters)
    assert set(call["args"]) <= accepted, (name, sorted(set(call["args"]) - accepted))
    required = {p for p, spec in parameters.items() if spec.default is inspect.Parameter.empty}
    assert required <= set(call["required"]), (name, sorted(required - set(call["required"])))


def test_2_5_adds_only_criteria_on_submit_review() -> None:
    """2.5 is a minor version: 2.4's 61 calls with the same required arguments, and one
    optional argument, `criteria`, on submit_review."""
    assert PIN_2_5["contract"] == "2.5"
    assert len(CALLS_2_5) == 61
    assert set(CALLS_2_5) == set(CALLS_2_4)
    for name, call in CALLS_2_4.items():
        assert set(call["required"]) == set(CALLS_2_5[name]["required"]), name
        if name not in ARGS_NEW_IN_2_5:
            assert CALLS_2_5[name] == call, name
    added = {name: set(CALLS_2_5[name]["args"]) - set(call["args"])
             for name, call in CALLS_2_4.items()}
    assert {name: args for name, args in added.items() if args} == ARGS_NEW_IN_2_5
    review = CALLS_2_5["submit_review"]
    assert set(review["args_added"]) == {"criteria"}
    assert "criteria" not in review["required"]
    assert set(CALLS_2_4["submit_review"]["args"]) <= set(review["args"])
    assert inspect.signature(TOOLS["submit_review"]).parameters["criteria"].default is None


@pytest.mark.parametrize("name", sorted(CALLS_2_5))
def test_every_call_of_2_5_takes_its_arguments_and_adds_only_optional_ones(name: str) -> None:
    assert name in TOOLS, name
    call = CALLS_2_5[name]
    parameters = inspect.signature(TOOLS[name]).parameters
    accepted = set(parameters)
    assert set(call["args"]) <= accepted, (name, sorted(set(call["args"]) - accepted))
    required = {p for p, spec in parameters.items() if spec.default is inspect.Parameter.empty}
    assert required <= set(call["required"]), (name, sorted(required - set(call["required"])))
