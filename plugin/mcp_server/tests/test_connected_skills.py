"""The skills' connected lines (docs/LEARNING_SUITE.md §16.9, B5): a feature's step opens the
feature with the suite's command first — it loads the protocol that knows where
`canopy_feature.py` lives — and only then makes the calls `canopy_feature.py next` prints; and a
person's decisions wait for a person connected too."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

SKILLS = Path(__file__).resolve().parents[2] / "skills"
OPEN = "/review-context:feature <KEY>"
NEXT = "canopy_feature.py next --feature <KEY>"


def _connected(skill: str) -> str:
    text = (SKILLS / skill / "SKILL.md").read_text()
    found = re.search(r"\*\*Connected\*\* \(`get_workspace_context\.learning_suite\.mode`\)"
                      r"(.*?)(?:\n\n|$)", text, re.S)
    assert found is not None, f"{skill}: no connected line"
    return " ".join(found.group(1).split())


@pytest.mark.parametrize("skill", [
    "spec-driven-development", "drafting-tickets", "writing-adrs", "updating-canopy",
    "working-a-feature"])
def test_a_features_step_opens_the_feature_before_the_suites_calls(skill: str) -> None:
    line = _connected(skill)
    assert OPEN in line and NEXT in line, line
    assert line.index(OPEN) < line.index(NEXT), line
    assert "first" in line[line.index(OPEN):line.index(NEXT)], line


def test_a_person_still_decides_while_connected() -> None:
    text = (SKILLS / "working-a-feature" / "SKILL.md").read_text()
    line = _connected("working-a-feature")
    assert "§2–§4 are for standalone" in line and "§5 holds either way" in line, line
    stop = text.split("## 5. Stop for a person", 1)[1]
    assert " ".join(stop.split()).startswith("Connected or standalone, these wait for a person")
