"""The contract version canopy speaks agrees with everything that names it
(docs/LEARNING_SUITE.md §8).

`suite_vocabulary.CONTRACT_VERSION` is the one place canopy states it. The plugin pins each
version's calls in `plugin/mcp_server/tests/data/contract-<version>-calls.json` (copied from the
learning repository's tools/canopy/contract.json); the newest pin is the version canopy speaks.
The shared profile cases carry the contract's major, the plugin's handshake tool names the
version to a session, and CLAUDE.md names it to whoever works here. Raising the version means
adding its pin and changing each of these in the same change."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app.services import suite_vocabulary
from app.services.suite_vocabulary import CONTRACT_VERSION, major

BACKEND = Path(__file__).resolve().parent.parent
REPO = BACKEND.parent
PINS = REPO / "plugin" / "mcp_server" / "tests" / "data"
PIN_NAME = re.compile(r"^contract-(\d+)\.(\d+)-calls\.json$")

pytestmark = pytest.mark.skipif(not PINS.exists(), reason="the plugin ships beside the backend")


def _pins() -> dict[tuple[int, int], Path]:
    found: dict[tuple[int, int], Path] = {}
    for path in PINS.glob("contract-*-calls.json"):
        match = PIN_NAME.match(path.name)
        assert match, f"{path.name} is not named contract-<major>.<minor>-calls.json"
        found[(int(match[1]), int(match[2]))] = path
    return found


def test_the_newest_pin_is_the_version_canopy_speaks() -> None:
    pins = _pins()
    assert pins, "no contract pin in the plugin's tests/data"
    newest = max(pins)
    assert f"{newest[0]}.{newest[1]}" == CONTRACT_VERSION
    for (pin_major, pin_minor), path in pins.items():
        body = json.loads(path.read_text())
        assert body["contract"] == f"{pin_major}.{pin_minor}", path.name
        assert body["calls"], path.name
        # Every pinned minor of this major still connects: the handshake compares majors.
        assert suite_vocabulary.same_major(body["contract"]), path.name


def test_the_shared_profile_cases_carry_the_contracts_major() -> None:
    cases = json.loads((BACKEND / "tests" / "data" / "profile_cases.json").read_text())
    assert major(cases["version"]) == major(CONTRACT_VERSION)


def test_the_plugin_and_claude_md_name_the_version() -> None:
    tool = (REPO / "plugin" / "mcp_server" / "tools" / "learning_suite.py").read_text()
    assert f'contract version ("{CONTRACT_VERSION}";' in tool
    guide = (REPO / "CLAUDE.md").read_text()
    assert f"canopy speaks contract {CONTRACT_VERSION}" in guide
