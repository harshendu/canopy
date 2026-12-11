"""The learning suite's contract, from canopy's side — docs/LEARNING_SUITE.md §2.2 and §15.

Pure (no database, no I/O):

* `CONTRACT_VERSION` — the contract canopy speaks. The handshake connects only when the suite's
  major is the same (a suite at 2.0 connects to canopy at 2.1); the shared profile cases
  (`tests/data/profile_cases.json`) carry the major too. 2.1 (docs/LEARNING_SUITE.md §12) adds
  calls and optional arguments, and `propose_adr` takes the caller's engineer; the plugin's
  `tests/test_requirements_tools.py` pins each call's arguments against the tools.
* `canopy_vocabulary(kinds)` — canopy's own names, which the handshake answers with: the
  lifecycle's stages, the document kinds with their stages, the severity scale and the work
  roles. The lifecycle's exit-check keys come with the feature lifecycle (C2).
* `check_vocabulary(raw)` — what a handshake may carry: names only, at most 16 KB. Keys canopy
  does not know are dropped, so a newer minor of the suite still connects.
* `compare(before, after)` — the names a new vocabulary lost and added (vocabulary drift).
* `carries_names(vocabulary)` — whether a checked vocabulary holds any name; a handshake
  without one keeps the stored vocabulary.
* `ROLE_COMMANDS` — the suite's command for each work role, which the brief's learning block
  names (`run`). Verify arrives with the suite's verify release, so QA has none yet.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from app.services.dev_profile import STAGES, vocabulary_names

CONTRACT_VERSION = "2.1"
VOCABULARY_LIMIT = 16 * 1024
SEVERITIES: tuple[str, ...] = ("blocker", "major", "minor", "nit")
ROLES: tuple[str, ...] = ("implementer", "reviewer", "qa")
ROLE_COMMANDS: dict[str, str | None] = {
    "implementer": "/review-context:brief before writing the code, then /review-context:check "
                   "before handing off",
    "reviewer": "/review-context:review <the pull request>",
    "qa": None,
}
# One name in a vocabulary: a kit, lens, mode, concern, dimension, source, level or stage.
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_LISTS = ("levels", "stages", "concerns", "dimensions", "sources")


def major(version: str | None) -> int | None:
    """The major number of a contract version ("2.1" → 2); None when it has none."""
    head = (version or "").strip().split(".", 1)[0]
    return int(head) if head.isdigit() else None


def same_major(theirs: str | None, ours: str = CONTRACT_VERSION) -> bool:
    mine, other = major(ours), major(theirs)
    return mine is not None and mine == other


def older_side(theirs: str | None, ours: str = CONTRACT_VERSION) -> str:
    """Which side to update when the majors differ: the one with the lower major."""
    mine, other = major(ours), major(theirs)
    if other is None or (mine is not None and other < mine):
        return "learning suite"
    return "canopy"


def canopy_vocabulary(kinds: dict[str, str]) -> dict[str, Any]:
    """canopy's names for the handshake's answer. `kinds` maps each document kind to its
    lifecycle stage (the kinds catalog, `doc_kinds.load_catalog`)."""
    return {
        "stages": list(STAGES),
        "doc_kinds": dict(kinds),
        "severities": list(SEVERITIES),
        "roles": list(ROLES),
    }


@dataclass
class VocabularyCheck:
    vocabulary: dict[str, Any] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)


def _name_list(value: Any, where: str, problems: list[str]) -> list[str]:
    if not isinstance(value, list):
        problems.append(f"{where}: a list of names")
        return []
    out: list[str] = []
    for item in value:
        if not isinstance(item, str) or not NAME.match(item):
            problems.append(f"{where}: {str(item)[:40]!r} is not a name")
        elif item not in out:
            out.append(item)
    return out


def check_vocabulary(raw: Any) -> VocabularyCheck:
    """Keep what a handshake's vocabulary may hold: names only (§15). The lists are levels,
    stages, concerns, dimensions and sources; `kits` maps a kit's name to its `lenses` and
    `modes`. Anything else is dropped and named in `dropped`; a malformed entry is a problem,
    and a vocabulary over 16 KB is refused whole."""
    result = VocabularyCheck()
    if raw is None:
        return result
    if not isinstance(raw, dict):
        result.problems.append("the vocabulary is an object of names")
        return result
    if len(json.dumps(raw, separators=(",", ":"), default=str).encode()) > VOCABULARY_LIMIT:
        result.problems.append(f"the vocabulary is over {VOCABULARY_LIMIT // 1024} KB")
        return result
    for key, value in raw.items():
        if key in _LISTS:
            result.vocabulary[key] = _name_list(value, key, result.problems)
        elif key == "kits":
            if not isinstance(value, dict):
                result.problems.append("kits: an object of kits")
                continue
            kits: dict[str, Any] = {}
            for kit, entry in value.items():
                if not isinstance(kit, str) or not NAME.match(kit):
                    result.problems.append(f"kits: {str(kit)[:40]!r} is not a name")
                    continue
                entry = entry if isinstance(entry, dict) else {}
                kits[kit] = {
                    "lenses": _name_list(entry.get("lenses", []), f"kits.{kit}.lenses",
                                         result.problems),
                    "modes": _name_list(entry.get("modes", []), f"kits.{kit}.modes",
                                        result.problems),
                }
            result.vocabulary["kits"] = kits
        else:
            result.dropped.append(str(key)[:40])
    return result


def compare(before: dict[str, Any] | None, after: dict[str, Any]) -> dict[str, list[str]]:
    """The names `after` lost and added against `before`, sorted. Nothing before (the first
    handshake) is no change."""
    if not before:
        return {"lost": [], "added": []}
    old, new = vocabulary_names(before), vocabulary_names(after)
    return {"lost": sorted(old - new), "added": sorted(new - old)}


def carries_names(vocabulary: dict[str, Any] | None) -> bool:
    """Whether a checked vocabulary holds any name. A handshake whose vocabulary holds none
    (absent, empty, or only keys canopy does not know) leaves the stored one as it is."""
    return bool(vocabulary_names(vocabulary))
