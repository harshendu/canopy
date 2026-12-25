"""A stage-policy template on a tracker's statuses (USER_FLOWS §AE9; pure, unit-tested).

A mirrored project's columns are its tracker's statuses, so a template brings it policies alone:
each of the template's stages is matched to one status, the template's documents are rewritten to
those names, and nothing is written but the binding's policies — no column, no card, nothing to
the tracker. `plan` is the one computation: the preview shows it and applying saves it, and its
`digest` says whether both saw the same thing.

A stage is matched by name (whole names, never a part of one). Category alone places only the
stages it can speak for — ready, the work, done, cancelled. Review, QA and sign-off are never
guessed: with no match, a person picks a status or says there is none, and then the checks that
need that stage are left out, since they could never pass.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.services import flow, stage_policy

# The template's stages a status can stand for, in the order work goes through them (its
# backlog has no rules, so it needs no status). `cancelled` stands beside that order.
READY, WORK, REVIEW, QA, SIGNOFF, DONE, CANCELLED = STAGES = (
    "ready", "work", "review", "qa", "signoff", "done", "cancelled")

# Whole status names that say what a status is for (compared by their words, case-folded).
_NAMES: dict[str, frozenset[str]] = {
    READY: frozenset({"ready", "ready for development", "ready for dev", "ready for work",
                      "ready to build", "ready to start", "selected for development"}),
    WORK: frozenset({"in progress", "build", "building", "in build", "development",
                     "in development", "in dev", "implementing", "coding", "doing"}),
    REVIEW: frozenset({"review", "in review", "under review", "reviewing", "code review",
                       "in code review", "peer review", "in peer review", "pr review"}),
    QA: frozenset({"qa", "in qa", "verify", "verifying", "verification", "in verification",
                   "test", "in test", "testing", "in testing", "qa testing",
                   "quality assurance"}),
    SIGNOFF: frozenset({"sign off", "signoff", "in sign off", "awaiting sign off",
                        "pending sign off", "approval", "final approval", "awaiting approval",
                        "pending approval", "waiting for approval", "acceptance"}),
    DONE: frozenset({"done", "completed", "complete", "closed", "resolved"}),
    CANCELLED: frozenset({"cancelled", "canceled", "won t do", "wont do", "won t fix",
                          "rejected", "declined", "abandoned"}),
}
# What a check waits for that only one stage can bring.
_ROLE_STAGE = {"implementer": WORK, "reviewer": REVIEW, "qa": QA}
_ARTIFACT_STAGE = {"handoff": WORK, "review": REVIEW, "qa_report": QA}
_WAITS_FOR = {REVIEW: "a review", QA: "a QA report", SIGNOFF: "a sign-off"}


@dataclass
class StageMatch:
    """One of the template's stages and the status that stands for it (None: no status)."""

    slot: str
    name: str  # the template's name for it
    worked_by: str | None = None
    status: str | None = None
    # How it was matched: name | category | person | none (a person said there is none, or the
    # tracker has nothing it could be) | unmatched (a person must choose).
    matched_by: str = "unmatched"
    required: bool = False
    # With no status: its own entry checks, which go with it.
    left_out: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class Problem:
    """Why the template can't be applied as matched."""

    code: str
    message: str
    slot: str | None = None


@dataclass(frozen=True)
class DroppedCheck:
    status: str
    check: str
    slot: str  # the stage it needed


@dataclass
class TrackerPlan:
    stages: list[StageMatch]
    policies: dict[str, dict[str, Any]] = field(default_factory=dict)  # the binding's, whole
    dropped: list[DroppedCheck] = field(default_factory=list)
    replaces: list[str] = field(default_factory=list)  # statuses whose stored rules go
    keeps: list[str] = field(default_factory=list)  # unmatched statuses whose rules stay
    # stored rules on statuses the tracker no longer has: applying removes them
    removes: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)
    digest: str = ""


def _words(name: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", name.casefold()))


def _one(columns: Sequence[flow.ColumnDef]) -> flow.ColumnDef | None:
    return columns[0] if len(columns) == 1 else None


def _fits(slot: str, category: str) -> bool:
    if slot == DONE:
        return category == flow.DONE
    if slot == CANCELLED:
        return category in (flow.DONE, flow.CANCELLED)
    return category in (flow.TODO, flow.IN_PROGRESS)


def _by_name(slot: str, stage: str, free: Sequence[flow.ColumnDef]) -> flow.ColumnDef | None:
    """The status named as the template names the stage, else the only one whose name says it is
    that. Two that do are nobody's guess."""
    wanted = {READY: (flow.TODO, flow.IN_PROGRESS), DONE: (flow.DONE,),
              CANCELLED: (flow.CANCELLED, flow.DONE)}.get(slot, (flow.IN_PROGRESS,))
    fitting = [c for c in free if c.category in wanted]
    own = _one([c for c in fitting if _words(c.name) == _words(stage)])
    return own or _one([c for c in fitting if _words(c.name) in _NAMES[slot]])


def _match(
    columns: Sequence[flow.ColumnDef], stages: list[StageMatch],
    chosen: Mapping[str, str | None], problems: list[Problem], label: str,
) -> dict[str, flow.ColumnDef]:
    """Give each stage its status: a person's choices first, then names, then what a category
    alone can say."""
    by_key = {c.name.casefold(): c for c in columns}
    held: dict[str, flow.ColumnDef] = {}
    for stage in stages:
        if stage.slot not in chosen:
            continue
        name = chosen[stage.slot]
        if name is None:
            stage.matched_by = "none"
            continue
        column = by_key.get(name.strip().casefold())
        if column is None:
            problems.append(Problem("unknown_status", f"{label} has no status {name!r}.",
                                    stage.slot))
            continue
        if not _fits(stage.slot, column.category):
            wants = "a done status" if stage.slot == DONE else "a closed status" if (
                stage.slot == CANCELLED) else "an open status"
            problems.append(Problem("status_unfit", f"{stage.name} needs {wants}: "
                                    f"{column.name} is not one.", stage.slot))
            continue
        stage.matched_by = "person"
        held[stage.slot] = column

    def free() -> list[flow.ColumnDef]:
        used = {c.name for c in held.values()}
        return [c for c in columns if c.name not in used]

    open_stages = [s for s in stages if s.slot not in chosen]
    # Every name is read before any category, so a status is never taken by its category from
    # the stage it is named for; and the names are read against the same statuses.
    unnamed = free()
    for stage in open_stages:
        column = _by_name(stage.slot, stage.name, unnamed)
        if column is not None:
            held[stage.slot] = column
            stage.matched_by = "name"
    for stage in open_stages:
        if stage.slot in held:
            continue
        column, none = _by_category(stage.slot, free(), held.get(WORK))
        if column is not None:
            held[stage.slot] = column
            stage.matched_by = "category"
        elif none:
            stage.matched_by = "none"
    for stage in stages:
        if (found := held.get(stage.slot)) is not None:
            stage.status = found.name
    return held


def _by_category(
    slot: str, free: Sequence[flow.ColumnDef], work: flow.ColumnDef | None
) -> tuple[flow.ColumnDef | None, bool]:
    """The status a category alone gives a stage, and else whether the tracker has nothing the
    stage could be, so there is nothing to ask."""
    if slot in (REVIEW, QA, SIGNOFF):
        return None, False
    if slot == WORK:
        return _one([c for c in free if c.category == flow.IN_PROGRESS]), False
    if slot == READY:  # the queue just before the work, as the built-in default feeds it
        before = [c for c in free if c.category == flow.TODO
                  and (work is None or c.position < work.position)]
        return (before[-1] if before else None), not before
    fitting = [c for c in free if c.category == (flow.DONE if slot == DONE else flow.CANCELLED)]
    return _one(fitting), not fitting


def _needs(check: Mapping[str, Any]) -> str | None:
    """The stage whose work this check waits for, if it is one's."""
    params = check.get("params") or {}
    name = check.get("check")
    if name in ("artifact", "verdict"):
        return _ARTIFACT_STAGE.get(str(params.get("kind")))
    if name in ("distinct_actor", "distinct_issuer"):
        return _ROLE_STAGE.get(str(params.get("role")))
    if name == "gate_approved" and params.get("kind") == "signoff":
        return SIGNOFF
    return None


def _document(
    doc: Mapping[str, Any], names: Mapping[str, str | None], gone: set[str], status: str,
    dropped: list[DroppedCheck],
) -> dict[str, Any]:
    """A template's document for one stage, as `status` holds it: every column it names by the
    status that stands for it, without the checks that need a stage there is no status for."""
    def ref(value: Any) -> Any:
        return names.get(value, value) if isinstance(value, str) else value

    out = dict(doc)
    if doc.get("pulls_from") is not None:
        # An empty list, never None: None would pull from whatever stands before it.
        out["pulls_from"] = [r for v in doc["pulls_from"] if (r := ref(v)) is not None]
    if doc.get("on_changes"):
        out["on_changes"] = ref(doc["on_changes"])
    if doc.get("decision"):
        out["decision"] = {k: ref(v) if k.startswith("on_") else v
                           for k, v in doc["decision"].items()}
    kept = []
    for check in (doc.get("enter") or {}).get("checks") or []:
        need = _needs(check)
        if need is not None and need in gone:
            dropped.append(DroppedCheck(status, str(check["check"]), need))
        else:
            kept.append(dict(check))
    out["enter"] = {"checks": kept}
    if text := str(doc.get("instructions") or ""):
        # The instructions speak of the template's stages: say which status each is here.
        said = [f"{stage} is {here}" if here else f"there is no {stage}"
                for stage, here in names.items()
                if here != stage and re.search(rf"\b{re.escape(stage)}\b", text)]
        if said:
            out["instructions"] = f"{text} In this project's tracker, {'; '.join(said)}."
    return out


def _notes(stages: Sequence[StageMatch], dropped: Sequence[DroppedCheck],
           columns: Sequence[flow.ColumnDef]) -> list[str]:
    """What leaving each stage out means, in words."""
    by_slot = {s.slot: s for s in stages}
    out: list[str] = []
    for stage in stages:
        if stage.matched_by != "none":
            continue
        said = [f"No status for {stage.name}."]
        if stage.slot in _WAITS_FOR:
            for status in dict.fromkeys(d.status for d in dropped if d.slot == stage.slot):
                said.append(f"{status} will not wait for {_WAITS_FOR[stage.slot]}.")
            if stage.slot == SIGNOFF:
                said.append("No person signs the work off in canopy.")
            if stage.left_out:
                said.append(f"{stage.name}'s own checks are left out.")
        elif stage.slot == READY:
            work = by_slot[WORK].status or by_slot[WORK].name
            said.append(f"Sessions take only work that is already in {work}.")
        elif stage.slot == DONE:
            said.append("Nothing checks that the pull request is merged.")
        elif stage.slot == CANCELLED:
            closed = next((c.name for c in columns if c.category == flow.CANCELLED), None)
            said.append(f"Rejected work goes to {closed}." if closed
                        else "Rejected work stays where it is.")
        out.append(" ".join(said))
    return out


def plan(
    columns: Sequence[flow.ColumnDef], template: stage_policy.Template,
    stored: Mapping[str, Mapping[str, Any]], chosen: Mapping[str, str | None],
    *, label: str = "The tracker",
) -> TrackerPlan:
    """What the template gives these statuses. `stored` is the binding's policies now; `chosen`
    a person's picks by stage (a status, or None for "no status"), the rest is matched."""
    ordered = sorted(columns, key=lambda c: c.position)
    _, documents = template.build()
    problems: list[Problem] = []
    stages = [
        StageMatch(slot=slot, name=template.slots[slot], required=slot == WORK,
                   worked_by=(documents.get(template.slots[slot]) or {}).get("worked_by"))
        for slot in STAGES
    ]
    held = _match(ordered, stages, chosen, problems, label)
    asked = {p.slot for p in problems}
    for stage in stages:
        if stage.status is not None or stage.slot in asked:
            continue
        if stage.slot == WORK:
            problems.append(Problem("template_incomplete",
                                    "Choose the status where work is built.", WORK))
        elif stage.matched_by == "unmatched":
            problems.append(Problem(
                "template_incomplete",
                f"Choose the status for {stage.name}, or say there is none.", stage.slot))
    problems += _order_problems(stages, held, label)

    result = TrackerPlan(stages=stages, problems=problems)
    names = {s.name: s.status for s in stages}
    gone = {s.slot for s in stages if s.status is None}
    held_docs = {k.casefold(): dict(v) for k, v in stored.items()}
    matched = {c.name.casefold() for c in held.values()}
    for column in ordered:
        doc = held_docs.get(column.name.casefold())
        if doc is not None:
            (result.replaces if column.name.casefold() in matched
             else result.keeps).append(column.name)
            if column.name.casefold() not in matched:
                result.policies[column.name] = doc
    here = {c.name.casefold() for c in ordered}
    result.removes = sorted(name for name in stored if name.casefold() not in here)
    for stage in stages:
        doc = documents.get(stage.name)
        if stage.matched_by == "none" and doc is not None:
            stage.left_out = [dict(c) for c in (doc.get("enter") or {}).get("checks") or []]
        if stage.status is not None and doc is not None:
            result.policies[stage.status] = _document(doc, names, gone, stage.status,
                                                      result.dropped)
    result.notes = _notes(stages, result.dropped, ordered) + _between(ordered, held)
    result.digest = _digest(ordered, template.key, result, stored)
    return result


def _order_problems(
    stages: Sequence[StageMatch], held: Mapping[str, flow.ColumnDef], label: str
) -> list[Problem]:
    """Each status stands for one stage, and they follow each other as the stages do: a hand-off
    goes to the next status in the tracker's order."""
    out: list[Problem] = []
    seen: dict[str, str] = {}
    before: tuple[str, flow.ColumnDef] | None = None
    for stage in stages:
        column = held.get(stage.slot)
        if column is None:
            continue
        if column.name in seen:
            out.append(Problem("status_taken", f"{column.name} already stands for "
                               f"{seen[column.name]}: choose one status per stage.", stage.slot))
            continue
        seen[column.name] = stage.name
        if stage.slot == CANCELLED:
            continue
        if before is not None and column.position < before[1].position:
            out.append(Problem(
                "out_of_order",
                f"{label} lists {column.name} before {before[1].name}, and work is handed on in "
                f"that order, so {stage.name} can't come after {before[0]}. Choose other "
                "statuses, or change their order in the tracker and sync.", stage.slot))
        before = (stage.name, column)
    return out


def _between(
    columns: Sequence[flow.ColumnDef], held: Mapping[str, flow.ColumnDef]
) -> list[str]:
    """Where a status no stage was matched to stands on the way: work handed on lands there."""
    matched = {c.name for c in held.values()}
    route = sorted((c for slot, c in held.items() if slot in (WORK, REVIEW, QA)),
                   key=lambda c: c.position)
    last = max((c.position for slot, c in held.items() if slot != CANCELLED), default=0)
    out: list[str] = []
    for column in route:
        after = next((c for c in columns if c.position > column.position
                      and c.category != flow.CANCELLED), None)
        if after is not None and after.name not in matched and after.position < last:
            out.append(f"Work handed on from {column.name} goes to {after.name} first, which "
                       "the template sets no rules for.")
    return out


def _digest(columns: Sequence[flow.ColumnDef], key: str, result: TrackerPlan,
            stored: Mapping[str, Mapping[str, Any]]) -> str:
    """One value for everything the preview rests on and everything it would save: another
    status, category or order, a stored policy that changed, or another match gives another."""
    seen = {
        "template": key,
        "statuses": [[c.name, c.category, c.position] for c in columns],
        "stages": [[s.slot, s.status] for s in result.stages],
        "stored": {k: dict(v) for k, v in stored.items()},
        "policies": result.policies,
    }
    return hashlib.sha256(
        json.dumps(seen, sort_keys=True, default=str).encode()).hexdigest()
