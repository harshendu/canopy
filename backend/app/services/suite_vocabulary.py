"""The learning suite's contract, from canopy's side — docs/LEARNING_SUITE.md §2.2 and §15.

Pure (no database, no I/O):

* `CONTRACT_VERSION` — the contract canopy speaks. The handshake connects only when the suite's
  major is the same (a suite at 2.0 to 2.4 connects to canopy at 2.5); the shared profile
  cases (`tests/data/profile_cases.json`) carry the major too. 2.1 (docs/LEARNING_SUITE.md §12)
  adds calls and optional arguments, and `propose_adr` takes the caller's engineer; 2.2
  (§16.13) adds the queue's calls and optional arguments for the suite's L-8; 2.3 (§16.17)
  adds the feature's close, its traceability and the lifecycle measures (C6) and
  `update_outcome`'s `check_at` for the suite's L-9; 2.4 (§16.20) adds no call and widens an
  artifact's provenance by `run`, `packs` and `items`; 2.5 adds no call and one argument, a
  review's `criteria` (a verdict per acceptance criterion). The plugin's
  `tests/test_contract_pin.py` pins every call of 2.1 to 2.5 against the tools.
* `canopy_vocabulary(kinds)` — canopy's own names, which the handshake answers with: the
  lifecycle's stages, the document kinds with their stages, the severity scale and the work
  roles. The lifecycle's exit-check keys come with the feature lifecycle (C2).
* `check_vocabulary(raw)` — what a handshake may carry: names only, at most 16 KB. Keys canopy
  does not know are dropped, so a newer minor of the suite still connects.
* `compare(before, after)` — the names a new vocabulary lost and added (vocabulary drift).
* `carries_names(vocabulary)` — whether a checked vocabulary holds any name; a handshake
  without one keeps the stored vocabulary.
* `role_commands(suite_name)` — the suite's command for each work role, which the brief's
  learning block names (`run`): the brief and the check for the implementer, the review for the
  reviewer, and for QA the feature's protocol, then the story's verify (the suite's verify since
  0.22, a story's verify under a canopy claim since 0.25). They live under the hub's plugin name,
  which the last handshake sent (`deep-context` from the suite's 0.37.0, `review-context`
  before it); `ROLE_COMMANDS` holds them under `SUITE_HUB`.
* `ROLE_STAGES` — the lifecycle stage each work role works, whose effort a claim records with
  the profile it was made under (§6.6).
* `check_provenance(raw)` / `check_citations(raw)` — what an artifact's `provenance` and
  `citations` may hold (§6.3, the umbrella's Appendix A.4): tokens and numbers, at most 4 KB;
  at most 100 references. Keys canopy does not know are dropped, as a vocabulary's are.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from app.services.dev_profile import STAGES, vocabulary_names

CONTRACT_VERSION = "2.5"
VOCABULARY_LIMIT = 16 * 1024
SEVERITIES: tuple[str, ...] = ("blocker", "major", "minor", "nit")
ROLES: tuple[str, ...] = ("implementer", "reviewer", "qa")
# The suite's hub, whose plugin name is its commands' namespace: `deep-context` from the
# suite's 0.37.0, `review-context` before it. A handshake's `suite.name` names the one it runs.
SUITE_HUB = "deep-context"
ROLE_FORMS: dict[str, str] = {
    "implementer": "/{hub}:brief before writing the code, then /{hub}:check before handing off",
    "reviewer": "/{hub}:review <the pull request>",
    "qa": "/{hub}:feature <the feature's key>, then the story's verify: verify where S-<n>, "
          "vplan draft S-<n>, verify start S-<n>, verify report",
}
ROLE_STAGES: dict[str, str] = {"implementer": "build", "reviewer": "review", "qa": "verify"}
# One name in a vocabulary: a kit, lens, mode, concern, dimension, source, level or stage.
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


def role_commands(suite_name: str | None) -> dict[str, str]:
    """The suite's command for each work role, under the hub the last handshake named (its
    `suite.name`). No name, or one that is not a plugin's name, gives `SUITE_HUB`'s: the name
    goes into the brief's policy, so only a token is ever put there."""
    hub = suite_name if suite_name and NAME.match(suite_name) else SUITE_HUB
    return {role: form.format(hub=hub) for role, form in ROLE_FORMS.items()}


ROLE_COMMANDS: dict[str, str] = role_commands(SUITE_HUB)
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


# --------------------------------------------------------------------------- #
# An artifact's provenance and citations (docs/LEARNING_SUITE.md §6.3)
# --------------------------------------------------------------------------- #

PROVENANCE_LIMIT = 4 * 1024
CITATIONS_LIMIT = 100
CITATION_LENGTH = 300
PROVENANCE_LIST_LIMIT = 64
# A version: "0.23.0", "2.1", "1.0.0-rc.1".
VERSION = re.compile(r"^[0-9]{1,6}(?:\.[0-9]{1,6}){0,3}(?:[-+][0-9A-Za-z.-]{1,32})?$")
# A value in a provenance's lists: a token, never prose — a name, `source:slack`,
# `stage:review`, a kit's lens (`pythonic.security`), a path after `path:`.
TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+*-]{0,199}$")
_PROFILE_LISTS = ("stages", "kits", "skipped", "waived")
ITEM_COUNTS = ("applied", "violated", "not_applicable", "cited", "unmarked")


@dataclass
class ProvenanceCheck:
    provenance: dict[str, Any] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)


def _token_list(value: Any, where: str, problems: list[str]) -> list[str]:
    if not isinstance(value, list) or len(value) > PROVENANCE_LIST_LIMIT:
        problems.append(f"{where}: a list of at most {PROVENANCE_LIST_LIMIT} tokens")
        return []
    out: list[str] = []
    for item in value:
        if not isinstance(item, str) or not TOKEN.match(item):
            problems.append(f"{where}: {str(item)[:40]!r} is not a token")
        elif item not in out:
            out.append(item)
    return out


def _stage_map(value: dict[Any, Any], where: str, problems: list[str]) -> dict[str, str]:
    """A profile's `stages` as `claim.profile.effective.stages` hands it out: a stage to its
    effort, both tokens."""
    if len(value) > PROVENANCE_LIST_LIMIT:
        problems.append(f"{where}: at most {PROVENANCE_LIST_LIMIT} stages")
        return {}
    out: dict[str, str] = {}
    for stage, effort in value.items():
        if not (isinstance(stage, str) and TOKEN.match(stage) and isinstance(effort, str)
                and TOKEN.match(effort)):
            problems.append(f"{where}: {str(stage)[:40]!r} is not a stage with an effort")
        else:
            out[stage] = effort
    return out


def _count(value: Any, where: str, problems: list[str]) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 100_000:
        problems.append(f"{where}: a whole number from 0")
        return None
    return value


def check_provenance(raw: Any) -> ProvenanceCheck:
    """Keep what an artifact's provenance may hold (§6.3, the umbrella's Appendix A.4): the
    suite's and the contract's versions, the profile used (`effort`; `stages`, a stage to its
    effort as `claim.profile.effective` hands it out, or a list of tokens; lists of tokens:
    `kits`, `skipped`, `waived`), the subagents' reasoning effort (`reasoning`: a name
    to a name), the cross-validation counts (`blind_second_review`, `verified`, `refuted`) and the
    distinctness the suite saw (`distinct`) and, from contract 2.4, the suite's run ledger's keys:
    `run` (the run that made the record, a token), `packs` (the knowledge packs the review was
    given, a list of tokens) and `items` (how the review marked the house-rule items it was
    given: `applied`, `violated`, `not_applicable`, `cited`, `unmarked`, each a whole number).
    Tokens and numbers only — no prose. Keys canopy
    does not know are dropped and named in `dropped`; a malformed value is a problem, and a
    provenance over 4 KB is refused whole."""
    result = ProvenanceCheck()
    if raw is None:
        return result
    if not isinstance(raw, dict):
        result.problems.append("provenance: an object")
        return result
    if len(json.dumps(raw, separators=(",", ":"), default=str).encode()) > PROVENANCE_LIMIT:
        result.problems.append(f"provenance: over {PROVENANCE_LIMIT // 1024} KB")
        return result
    problems = result.problems
    for key, value in raw.items():
        if key in ("suite", "contract"):
            if isinstance(value, str) and VERSION.match(value):
                result.provenance[key] = value
            else:
                problems.append(f"provenance.{key}: a version such as 2.1")
        elif key == "distinct":
            if isinstance(value, str) and NAME.match(value):
                result.provenance[key] = value
            else:
                problems.append("provenance.distinct: a name such as session")
        elif key == "run":
            if isinstance(value, str) and TOKEN.match(value):
                result.provenance[key] = value
            else:
                problems.append("provenance.run: a run id such as 2026-12-18-review-1a2b3c4d5e")
        elif key == "packs":
            result.provenance[key] = _token_list(value, "provenance.packs", problems)
        elif key == "items":
            if not isinstance(value, dict):
                problems.append("provenance.items: an object of counts")
                continue
            items: dict[str, int] = {}
            for name, entry in value.items():
                if name in ITEM_COUNTS:
                    number = _count(entry, f"provenance.items.{name}", problems)
                    if number is not None:
                        items[name] = number
                else:
                    result.dropped.append(f"items.{str(name)[:40]}")
            result.provenance[key] = items
        elif key == "profile":
            if not isinstance(value, dict):
                problems.append("provenance.profile: an object")
                continue
            profile: dict[str, Any] = {}
            for name, entry in value.items():
                if name == "effort":
                    if isinstance(entry, str) and NAME.match(entry):
                        profile[name] = entry
                    else:
                        problems.append("provenance.profile.effort: a level such as heavy")
                elif name == "stages" and isinstance(entry, dict):
                    profile[name] = _stage_map(entry, "provenance.profile.stages", problems)
                elif name in _PROFILE_LISTS:
                    profile[name] = _token_list(entry, f"provenance.profile.{name}", problems)
                else:
                    result.dropped.append(f"profile.{str(name)[:40]}")
            result.provenance[key] = profile
        elif key == "reasoning":
            if not isinstance(value, dict) or len(value) > PROVENANCE_LIST_LIMIT:
                problems.append("provenance.reasoning: an object of names to levels")
                continue
            reasoning: dict[str, str] = {}
            for name, level in value.items():
                if not (isinstance(name, str) and NAME.match(name) and isinstance(level, str)
                        and NAME.match(level)):
                    problems.append(f"provenance.reasoning: {str(name)[:40]!r} is not a name "
                                    "with a level")
                else:
                    reasoning[name] = level
            result.provenance[key] = reasoning
        elif key == "cross_validation":
            if not isinstance(value, dict):
                problems.append("provenance.cross_validation: an object")
                continue
            cross: dict[str, Any] = {}
            for name, entry in value.items():
                where = f"provenance.cross_validation.{name}"
                if name == "blind_second_review":
                    if isinstance(entry, bool):
                        cross[name] = entry
                    else:
                        problems.append(f"{where}: true or false")
                elif name in ("verified", "refuted"):
                    number = _count(entry, where, problems)
                    if number is not None:
                        cross[name] = number
                else:
                    result.dropped.append(f"cross_validation.{str(name)[:40]}")
            result.provenance[key] = cross
        else:
            result.dropped.append(str(key)[:40])
    return result


@dataclass
class CitationsCheck:
    citations: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def check_citations(raw: Any) -> CitationsCheck:
    """Keep an artifact's citations (§6.3): at most 100, each of 1 to 300 printable characters — an
    entry's reference as the suite prints it. The suite sends a knowledge pack's item as
    `[ORG:<pack>.<item>]` (`[ORG:pay.web.clickable-roles]`), canopy's own rule as `DR:<key>`
    (the agreed form, sent from suite 0.34.2; a rule whose key the suite does not know, and
    every one before 0.34.2, as `[ORG:canopy.<project>.<slug>]`), a decision as `ADR-<n>`, a
    criterion as `<feature>:AC-<n>.<m>` (`PAY-F3:AC-1.2`), a proposed decision as
    `<feature>:D-<n>` and a file it read as `CTX:<path>`. No form is required: any printable
    reference is kept. Repeats are kept once."""
    result = CitationsCheck()
    if raw is None:
        return result
    if not isinstance(raw, list):
        result.problems.append("citations: a list of references")
        return result
    if len(raw) > CITATIONS_LIMIT:
        result.problems.append(f"citations: at most {CITATIONS_LIMIT}")
        return result
    for index, item in enumerate(raw):
        text = item.strip() if isinstance(item, str) else ""
        if not text or len(text) > CITATION_LENGTH or not text.isprintable():
            result.problems.append(
                f"citations[{index}]: 1 to {CITATION_LENGTH} printable characters")
        elif text not in result.citations:
            result.citations.append(text)
    return result
