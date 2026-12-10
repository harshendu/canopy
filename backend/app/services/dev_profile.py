"""Development profiles: the pure resolver and validator — docs/LEARNING_SUITE.md §3.2, the
learning repository's umbrella plan, Appendix A.7.

A profile says which of the learning suite's kits review a scope's work and how hard: `effort`
(light | medium | heavy), `stages` (a level per stage), `kits`, `skip`, `lead`, the floor
(`minimum`, `required`), `verify_on` (where verify starts the application) and a `note`.

* `resolve(layers, kit_names)` combines layers, most specific first (canopy's are task, feature,
  project; the suite places its own around them), into `effective`, `from` (the level each value
  came from), `violations` (a choice below a floor set at its own layer or a less specific one:
  kept, and refused on write) and `raised` (a less specific choice the floor overrode).
* `validate(profile, vocabulary)` lists one profile's problems. Without a vocabulary (no
  handshake yet) it checks the form only: levels and stages are canopy's own, so they are still
  checked; kits, lenses, concerns, dimensions and sources are left unchecked. Every value is a
  token (`app/models/learning.py`): a list or a map holds at most 64 entries, a `path:` or
  `component:` at most 200 characters of a path's, and anything that is not even a string is a
  problem, never a crash.

Both are pure (no database, no I/O). The shared test cases — `tests/data/profile_cases.json`, a
copy of the learning repository's `tools/canopy/profile_cases.json` — pin them, and the suite
runs the same file, so the two resolvers cannot drift.
"""

from __future__ import annotations

import re
from typing import Any, TypeGuard

from app.models.learning import PROFILE_LIST_LIMIT, PROFILE_NOTE_LIMIT, PROFILE_SCOPE

LEVELS: tuple[str, ...] = ("light", "medium", "heavy")
RANK: dict[str, int] = {level: i for i, level in enumerate(LEVELS)}
# The lifecycle's nine stages (canopy's own vocabulary, which the suite shares).
STAGES: tuple[str, ...] = (
    "idea", "requirements", "design", "plan", "build", "review", "verify", "release", "learn",
)
FIELDS: tuple[str, ...] = (
    "effort", "stages", "kits", "skip", "lead", "minimum", "required", "verify_on", "note",
)
NOTE_LIMIT = PROFILE_NOTE_LIMIT
# A run target's name, or a machine's name after `machine:`.
TARGET_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
# A kit, lens, concern, dimension or source, when no vocabulary can say which it is.
_PLAIN_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_SCOPED_PREFIXES = ("path", "component", "source", "stage")
# What follows `path:` or `component:`: at most 200 characters of a path's.
_SCOPE_FORM = re.compile(PROFILE_SCOPE)

Profile = dict[str, Any]
Vocabulary = dict[str, Any]


# --------------------------------------------------------------------------- #
# Resolving
# --------------------------------------------------------------------------- #


def _floor(values: list[tuple[int, str | None]]) -> tuple[int | None, str | None]:
    """The highest level among (layer index, level); on a tie, the least specific layer (the
    larger index). Unknown levels are ignored."""
    best: str | None = None
    at: int | None = None
    for i, value in values:
        if value is None or value not in RANK:
            continue
        if (
            best is None
            or RANK[value] > RANK[best]
            or (RANK[value] == RANK[best] and at is not None and i > at)
        ):
            best, at = value, i
    return at, best


def covers(skipped: str, required: str) -> bool:
    """A skipped name covers a required one: the same name, or a kit whose lens is required."""
    return skipped == required or required.startswith(skipped + ".")


def _plain_minimum(profile: Profile) -> str | None:
    value = profile.get("minimum")
    return value if isinstance(value, str) else None


def _stage_minimum(profile: Profile, stage: str) -> str | None:
    value = profile.get("minimum")
    if isinstance(value, dict):
        level = value.get(stage)
        return level if isinstance(level, str) else None
    return None


def _rank(level: str | None) -> int | None:
    return RANK.get(level) if level is not None else None


def _below(level: str | None, floor: str | None) -> bool:
    low, high = _rank(level), _rank(floor)
    return low is not None and high is not None and low < high


def resolve(layers: list[dict[str, Any]], kit_names: list[str] | None = None) -> dict[str, Any]:
    """Combine `layers` ({"level": name, "profile": {...}}, most specific first) as Appendix A.7
    sets out. `kit_names` tells a required kit from a required lens or concern; without it no
    required kit is added to, or missed from, a kits list."""
    kits_known = set(kit_names or [])
    profiles: list[Profile] = [dict(layer.get("profile") or {}) for layer in layers]
    names: list[str] = [str(layer.get("level") or "") for layer in layers]
    violations: list[dict[str, Any]] = []
    raised: list[dict[str, Any]] = []
    source: dict[str, str] = {}

    def first(field: str) -> tuple[int | None, Any]:
        for i, profile in enumerate(profiles):
            if profile.get(field) is not None:
                return i, profile[field]
        return None, None

    # 1. The effort, plain, against the plain floor.
    effort_index, effort = first("effort")
    minimum_index, minimum = _floor([(i, _plain_minimum(p)) for i, p in enumerate(profiles)])
    final_effort, effort_at = effort, effort_index
    if effort_index is not None and minimum_index is not None and _below(effort, minimum):
        if effort_index > minimum_index:
            raised.append({"field": "effort", "stage": None, "value": effort, "to": minimum,
                           "floor_at": names[minimum_index]})
            final_effort, effort_at = minimum, minimum_index
        else:
            violations.append({"field": "effort", "stage": None, "value": effort,
                               "floor": minimum, "chosen_at": names[effort_index],
                               "floor_at": names[minimum_index]})
    if final_effort is not None and effort_at is not None:
        source["effort"] = names[effort_at]

    # The stages named anywhere (a `stages` entry, or a minimum per stage), most specific first.
    stage_names: list[str] = []
    for profile in profiles:
        own = profile.get("stages") or {}
        floor_value = profile.get("minimum")
        per_stage: dict[str, Any] = floor_value if isinstance(floor_value, dict) else {}
        for stage in [*own.keys(), *per_stage.keys()]:
            if stage not in stage_names:
                stage_names.append(stage)

    stages: dict[str, str] = {}
    minimum_stages: dict[str, str] = {}
    for stage in stage_names:
        stage_index: int | None = None
        level: str | None = None
        for i, profile in enumerate(profiles):
            own_level = (profile.get("stages") or {}).get(stage)
            if own_level is not None:
                stage_index, level = i, own_level
                break
            if profile.get("effort") is not None:
                stage_index, level = i, profile["effort"]
                break
        floor_index, floor = _floor(
            [(i, _plain_minimum(p)) for i, p in enumerate(profiles)]
            + [(i, _stage_minimum(p, stage)) for i, p in enumerate(profiles)]
        )
        if floor is not None and floor_index is not None and (
            minimum is None or RANK[floor] > RANK[minimum]
        ):
            minimum_stages[stage] = floor
            source[f"minimum_stages.{stage}"] = names[floor_index]
        # A stage that only follows the plain effort (and has no floor of its own) reports no
        # violation of its own: the plain effort's covers it.
        follows_plain = (
            stage_index == effort_index and level == effort
            and floor == minimum and floor_index == minimum_index
        )
        final: str | None = level
        final_at = stage_index
        if follows_plain:
            final, final_at = final_effort, effort_at
        elif (
            stage_index is not None and floor_index is not None and _below(level, floor)
        ):
            if stage_index > floor_index:
                raised.append({"field": "effort", "stage": stage, "value": level, "to": floor,
                               "floor_at": names[floor_index]})
                final, final_at = floor, floor_index
            else:
                violations.append({"field": "effort", "stage": stage, "value": level,
                                   "floor": floor, "chosen_at": names[stage_index],
                                   "floor_at": names[floor_index]})
        if final is not None and final != final_effort and final_at is not None:
            stages[stage] = final
            source[f"stages.{stage}"] = names[final_at]

    # Required names, in order of first appearance; each bound at its least specific layer.
    required: list[str] = []
    required_at: dict[str, int] = {}
    for i, profile in enumerate(profiles):
        for name in profile.get("required") or []:
            if name not in required:
                required.append(name)
            required_at[name] = i
    for name in required:
        source[f"required.{name}"] = names[required_at[name]]

    # 2. Kits, lead and where verify runs: the most specific layer that sets each, taken whole.
    kits_index, kits_value = first("kits")
    kits: list[str] | None = None
    if kits_value is not None and kits_index is not None:
        kits = list(kits_value)
        source["kits"] = names[kits_index]
        for name in required:
            if name in kits_known and name not in kits:
                bound = required_at[name]
                if kits_index > bound:
                    kits.append(name)
                    raised.append({"field": "kits", "stage": None, "value": name, "to": "added",
                                   "floor_at": names[bound]})
                else:
                    violations.append({"field": "kits", "stage": None, "value": name,
                                       "floor": "required", "chosen_at": names[kits_index],
                                       "floor_at": names[bound]})
    lead_index, lead = first("lead")
    if lead is not None and lead_index is not None:
        source["lead"] = names[lead_index]
    verify_index, verify_value = first("verify_on")
    verify_on: list[str] | None = None
    if verify_value is not None and verify_index is not None:
        verify_on = list(verify_value)
        source["verify_on"] = names[verify_index]

    # 3. Skips add up, each name once; 5. one that covers a required name is dropped or refused.
    skip: list[str] = []
    skip_at: dict[str, int] = {}
    for i, profile in enumerate(profiles):
        for name in profile.get("skip") or []:
            if name not in skip_at:
                skip_at[name] = i
                skip.append(name)
    kept: list[str] = []
    for name in skip:
        covered = [r for r in required if covers(name, r)]
        if not covered:
            kept.append(name)
            source[f"skip.{name}"] = names[skip_at[name]]
            continue
        bound = max(required_at[r] for r in covered)
        if skip_at[name] > bound:
            raised.append({"field": "skip", "stage": None, "value": name, "to": "dropped",
                           "floor_at": names[bound]})
        else:
            violations.append({"field": "skip", "stage": None, "value": name,
                               "floor": "required", "chosen_at": names[skip_at[name]],
                               "floor_at": names[bound]})
            kept.append(name)
            source[f"skip.{name}"] = names[skip_at[name]]

    if minimum is not None and minimum_index is not None:
        source["minimum"] = names[minimum_index]
    return {
        "effective": {
            "effort": final_effort, "stages": stages, "kits": kits, "skip": kept, "lead": lead,
            "minimum": minimum, "minimum_stages": minimum_stages, "required": required,
            "verify_on": verify_on,
        },
        "from": source,
        "violations": violations,
        "raised": raised,
    }


# --------------------------------------------------------------------------- #
# Validating one profile
# --------------------------------------------------------------------------- #


def _stage_names(vocabulary: Vocabulary | None) -> list[str]:
    stages = (vocabulary or {}).get("stages")
    return [str(s) for s in stages] if isinstance(stages, list) and stages else list(STAGES)


def _kits(vocabulary: Vocabulary | None) -> dict[str, Any] | None:
    kits = (vocabulary or {}).get("kits")
    return kits if isinstance(kits, dict) else None


def _lenses(kits: dict[str, Any], kit: str) -> list[str]:
    entry = kits.get(kit)
    lenses = entry.get("lenses") if isinstance(entry, dict) else None
    return [str(lens) for lens in lenses] if isinstance(lenses, list) else []


def _names(vocabulary: Vocabulary | None, key: str) -> list[str]:
    values = (vocabulary or {}).get(key)
    return [str(v) for v in values] if isinstance(values, list) else []


def name_kind(name: str, vocabulary: Vocabulary | None) -> str | None:
    """What a skipped or required name is: kit, lens, concern, dimension, path, component,
    source or stage; `unchecked` for a well-formed name no vocabulary can place; None when it
    is unknown or malformed."""
    if not isinstance(name, str) or not name:
        return None
    kits = _kits(vocabulary)
    if kits is not None and name in kits:
        return "kit"
    if "." in name and ":" not in name:
        kit, _, lens = name.partition(".")
        if kits is None:
            return "unchecked" if _PLAIN_NAME.match(kit) and _PLAIN_NAME.match(lens) else None
        if kit in kits and lens in _lenses(kits, kit):
            return "lens"
        return None
    kind, sep, rest = name.partition(":")
    if sep:
        if not rest or kind not in _SCOPED_PREFIXES:
            return None
        if kind in ("path", "component"):
            return kind if _SCOPE_FORM.match(rest) else None
        if kind == "stage":
            return "stage" if rest in _stage_names(vocabulary) else None
        if vocabulary is None:
            return "unchecked" if _PLAIN_NAME.match(rest) else None
        return "source" if rest in _names(vocabulary, "sources") else None
    if vocabulary is None:
        return "unchecked" if _PLAIN_NAME.match(name) else None
    if name in _names(vocabulary, "concerns"):
        return "concern"
    if name in _names(vocabulary, "dimensions"):
        return "dimension"
    return None


def _is_target(target: Any) -> bool:
    if not isinstance(target, str):
        return False
    if target in ("anywhere", "url"):
        return True
    if target.startswith("machine:"):
        return bool(TARGET_NAME.match(target[len("machine:"):]))
    return ":" not in target and bool(TARGET_NAME.match(target))


def _level(value: Any) -> TypeGuard[str]:
    return isinstance(value, str) and value in RANK


def validate(profile: Profile, vocabulary: Vocabulary | None = None) -> list[dict[str, Any]]:
    """One profile's problems, each {field, value, problem}: `unknown_field`, `unknown`,
    `lead_not_in_kits`, `below_minimum`, `required_kit_missing`, `skips_required` or
    `bad_form` (Appendix A.7). `vocabulary` is the last handshake's; None checks the form only.
    A list or map over 64 entries is one `bad_form`, its value the count."""
    problems: list[dict[str, Any]] = []
    kits_vocab = _kits(vocabulary)
    stage_names = _stage_names(vocabulary)

    def bad(field: str, value: Any, problem: str) -> None:
        problems.append({"field": field, "value": value, "problem": problem})

    def bounded_list(field: str) -> list[Any] | None:
        value = profile.get(field)
        if value is not None and not isinstance(value, list):
            bad(field, value, "bad_form")
            return None
        if value is not None and len(value) > PROFILE_LIST_LIMIT:
            bad(field, len(value), "bad_form")
            return None
        return value

    def too_many(field: str, value: dict[str, Any]) -> bool:
        if len(value) > PROFILE_LIST_LIMIT:
            bad(field, len(value), "bad_form")
            return True
        return False

    for field in profile:
        if field not in FIELDS:
            bad(field, None, "unknown_field")
    effort = profile.get("effort")
    if effort is not None and not _level(effort):
        bad("effort", effort, "unknown")
    own_stages = profile.get("stages")
    if own_stages is not None and not isinstance(own_stages, dict):
        bad("stages", own_stages, "bad_form")
        own_stages = {}
    elif own_stages is not None and too_many("stages", own_stages):
        own_stages = {}
    for stage, level in (own_stages or {}).items():
        if stage not in stage_names:
            bad("stages", stage, "unknown")
        elif not _level(level):
            bad(f"stages.{stage}", level, "unknown")
    kits = bounded_list("kits")
    for kit in kits or []:
        if not isinstance(kit, str):
            bad("kits", kit, "unknown")
        elif kits_vocab is not None:
            if kit not in kits_vocab:
                bad("kits", kit, "unknown")
        elif not _PLAIN_NAME.match(kit):
            bad("kits", kit, "unknown")
    lead = profile.get("lead")
    if lead is not None:
        if not isinstance(lead, str) or (kits_vocab is not None and lead not in kits_vocab) or (
            kits_vocab is None and not _PLAIN_NAME.match(lead)
        ):
            bad("lead", lead, "unknown")
        elif kits is not None and lead not in kits:
            bad("lead", lead, "lead_not_in_kits")
    skips = bounded_list("skip")
    for name in skips or []:
        if name_kind(name, vocabulary) is None:
            bad("skip", name, "unknown")
    minimum = profile.get("minimum")
    if isinstance(minimum, str):
        if minimum not in RANK:
            bad("minimum", minimum, "unknown")
    elif isinstance(minimum, dict):
        if too_many("minimum", minimum):
            minimum = {}
        for stage, level in minimum.items():
            if stage not in stage_names:
                bad("minimum", stage, "unknown")
            elif not _level(level):
                bad(f"minimum.{stage}", level, "unknown")
    elif minimum is not None:
        bad("minimum", minimum, "bad_form")
    required = bounded_list("required")
    for name in required or []:
        if name_kind(name, vocabulary) not in ("kit", "lens", "concern", "unchecked"):
            bad("required", name, "unknown")
    verify_on = bounded_list("verify_on")
    for target in verify_on or []:
        if not _is_target(target):
            bad("verify_on", target, "bad_form")
    note = profile.get("note")
    if note is not None and (not isinstance(note, str) or len(note) > NOTE_LIMIT):
        bad("note", None, "bad_form")

    # The same profile below its own floor.
    plain_floor = minimum if _level(minimum) else None
    stage_floor: dict[str, Any] = minimum if isinstance(minimum, dict) else {}
    if _level(effort) and _below(effort, plain_floor):
        bad("effort", effort, "below_minimum")
    for stage in stage_names:
        own_level = (own_stages or {}).get(stage)
        if own_level is None and stage_floor.get(stage) is None:
            continue  # the plain effort against the plain minimum, checked above
        level = own_level if own_level is not None else effort
        floors = [f for f in (plain_floor, stage_floor.get(stage)) if _level(f)]
        if _level(level) and floors:
            floor = max(floors, key=lambda f: RANK[f])
            if RANK[level] < RANK[floor]:
                bad(f"stages.{stage}", level, "below_minimum")
    for name in required or []:
        if (kits_vocab is not None and isinstance(name, str) and name in kits_vocab
                and kits is not None and name not in kits):
            bad("kits", name, "required_kit_missing")
        for skipped in skips or []:
            if isinstance(skipped, str) and isinstance(name, str) and covers(skipped, name):
                bad("skip", skipped, "skips_required")
    return problems


def unknown_names(profile: Profile, vocabulary: Vocabulary | None) -> list[str]:
    """The names in `profile` the vocabulary lacks (vocabulary drift, §2.2). Empty without a
    vocabulary: nothing can be called unknown before the first handshake."""
    if vocabulary is None:
        return []
    out: list[str] = []
    for problem in validate(profile, vocabulary):
        if problem["problem"] != "unknown":
            continue
        value = problem["value"]
        if isinstance(value, str) and value not in out:
            out.append(value)
    return out


def vocabulary_names(vocabulary: Vocabulary | None) -> set[str]:
    """Every name a vocabulary offers, in the forms a profile uses them (kits, `<kit>.<lens>`,
    concerns, dimensions, `source:<name>`, `stage:<name>`) — for comparing two handshakes."""
    if not vocabulary:
        return set()
    out: set[str] = set()
    kits = _kits(vocabulary) or {}
    for kit in kits:
        out.add(str(kit))
        out.update(f"{kit}.{lens}" for lens in _lenses(kits, kit))
    out.update(_names(vocabulary, "concerns"))
    out.update(_names(vocabulary, "dimensions"))
    out.update(f"source:{s}" for s in _names(vocabulary, "sources"))
    out.update(f"stage:{s}" for s in _names(vocabulary, "stages"))
    out.update(_names(vocabulary, "levels"))
    return out


def changes_floor(before: Profile, after: Profile) -> bool:
    """Whether a write changes the floor (`minimum` or `required`), which only people set."""
    return (before.get("minimum") != after.get("minimum")
            or list(before.get("required") or []) != list(after.get("required") or []))
