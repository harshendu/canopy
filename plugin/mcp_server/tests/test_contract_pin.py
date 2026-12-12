"""Every call of the learning suite's contract 2.1, pinned against canopy's tools
(docs/LEARNING_SUITE.md §16.7, §16.9; B11): each call is a tool, each argument 2.1 names is still
accepted, and every argument a tool adds is optional — so a suite at 2.1 makes every call it knows
against a canopy that has moved on to 2.2. `tests/data/contract-2.1-calls.json` is the calls of
the learning repository's tools/canopy/contract.json at 2.1; a call marked C5 is canopy's to
build in C5 and is the only one allowed to be missing."""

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

PIN = json.loads((Path(__file__).parent / "data" / "contract-2.1-calls.json").read_text())
CALLS: dict[str, dict] = PIN["calls"]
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


def test_only_a_call_for_c5_is_not_built_yet() -> None:
    missing = sorted(name for name in CALLS if name not in TOOLS)
    assert all(CALLS[name]["since"] == "C5" for name in missing), missing


@pytest.mark.parametrize("name", sorted(n for n in CALLS if n in TOOLS))
def test_every_call_of_2_1_takes_its_arguments_and_adds_only_optional_ones(name: str) -> None:
    call = CALLS[name]
    parameters = inspect.signature(TOOLS[name]).parameters
    accepted = set(parameters)
    assert set(call["args"]) <= accepted, (name, sorted(set(call["args"]) - accepted))
    required = {p for p, spec in parameters.items() if spec.default is inspect.Parameter.empty}
    assert required <= set(call["required"]), (name, sorted(required - set(call["required"])))
