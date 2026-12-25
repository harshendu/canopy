"""Stage policy (pure, unit-tested) — docs/AGENT_EXECUTION.md §9.

A workflow column can carry a **stage policy**: who works it (an agent role, people, or nobody — a
queue), what must be true to enter it (typed **checks**, each `off | warn | block`), which human
decision guards it (a **checkpoint** on the work in it, or a **decision column**), and where work
goes when a verdict fails. This module holds the vocabulary, validation of stored policy
documents, the built-in default pipeline, `evaluate` (the one function the dry run and the real
hand-off both call — preview equals enforcement), the risk **conditions** that decide whether a
person must look, and routing. No database, no clock reads — callers pass facts in.
"""

from __future__ import annotations

import math
import re
from collections.abc import Generator, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, NamedTuple

from app.services import flow

# --------------------------------------------------------------------------- #
# Vocabulary
# --------------------------------------------------------------------------- #

HUMAN = "human"  # `worked_by` of a decision column
ENFORCEMENTS = ("off", "warn", "block")
AUDIENCES = ("agents", "everyone")
OBSERVED = "observed"  # canopy saw the fact for itself (P8)
ATTESTED = "attested"  # an agent or a person stated it

# check name -> (kind of fact, allowed params)
CHECKS: dict[str, tuple[str, frozenset[str]]] = {
    "dependencies_done": (OBSERVED, frozenset()),
    "no_open_blockers": (OBSERVED, frozenset()),
    "spec_approved": (OBSERVED, frozenset()),
    "artifact": (OBSERVED, frozenset({"kind"})),
    "plan_approved": (OBSERVED, frozenset()),
    "gate_approved": (OBSERVED, frozenset({"kind"})),
    "pr_linked": (OBSERVED, frozenset({"state"})),
    "pr_checks": (OBSERVED, frozenset({"state"})),
    "pr_approved": (OBSERVED, frozenset()),
    "pr_size": (OBSERVED, frozenset({"max_changed_lines"})),
    "verdict": (ATTESTED, frozenset({"kind", "in"})),
    "criteria_met": (ATTESTED, frozenset()),
    "attestations_complete": (ATTESTED, frozenset()),
    "distinct_actor": (OBSERVED, frozenset({"role", "by"})),
    "distinct_issuer": (OBSERVED, frozenset({"role"})),
}

# How `distinct_actor` tells two sessions apart (docs/LEARNING_SUITE.md §6.2): by their agent
# tokens (the default), or by their session references, so that one person whose plugin
# carries one token may review their own build in a separate session.
DISTINCT_BY = ("token", "session")

# Checks about *who works* a column, evaluated when a session claims work in it (and when it
# submits its verdict) — never when an earlier role's hand-off moves the task in.
CLAIM_TIME_CHECKS = frozenset({"distinct_actor", "distinct_issuer"})

# A plan's declared change classes that make a change a one-way door on their own.
ONE_WAY_CHANGE_CLASSES = frozenset(
    {"schema_migration", "public_api", "security_boundary", "data_deletion"}
)
CHANGE_CLASSES = ONE_WAY_CHANGE_CLASSES | {"infrastructure", "dependency_upgrade"}
SIMPLE_CONDITIONS = frozenset(
    {"one_way_door", "high_criticality", "unsettled_decision", "no_spec", "low_confidence"}
)
APPROVER_RULES = frozenset(
    {"project_planners", "project_owner", "assignee", "initiative_leads", "team_directors",
     "engineers"}
)
SATISFIED_BY = frozenset({"canopy", "pr_approval", "pr_merge"})
# What a stage's session hands off: the implementer's hand-off, or a review / QA verdict.
ARTIFACTS = ("handoff", "review", "qa_report")
_ROLE_ARTIFACT = {"reviewer": "review", "qa": "qa_report"}
CHECKPOINTS = ("plan", "handoff")
# Who a column's claimants setting lets claim besides the assignee and the planners, and only on
# a column that hands off one of these (docs/AGENT_EXECUTION.md §9).
CLAIMANT_MODES = ("contributors", "engineers")
CLAIMANT_ARTIFACTS = ("review", "qa_report")
CLAIMANT_ENGINEERS_MAX = 50
# An engineer id a database column can hold (a larger one is nobody, not a query).
_ID_MAX = 2**31 - 1

# The keys of one column's policy document.
DOC_KEYS = ("worked_by", "artifact", "instructions", "pulls_from", "enter", "on_changes",
            "decision", "checkpoints", "lease_minutes", "max_attempts", "max_rework", "claimants")
# The keys inside it (a check's `params` are each check's own, `CHECKS`).
_ENTER_KEYS = ("checks",)
_CHECK_KEYS = ("check", "enforcement", "applies_to", "params")
_DECISION_KEYS = ("kind", "when", "approvers", "approver_engineer_ids", "exclude_requester",
                  "satisfied_by", "remind_after_hours", "escalate_after_hours", "on_approve",
                  "on_changes", "on_reject")
_CHECKPOINT_KEYS = ("required", "approval_when", "decision", "pre_approved")
_CLAIMANT_KEYS = ("also", "engineer_ids")
# A gate's kind is a short database column (MySQL refuses a longer value).
_DECISION_KIND_MAX = 64
_COUNT_RE = re.compile(r"[0-9]{1,9}")  # how a write counts a `probation:` condition
_SURROGATE_RE = re.compile(r"[\ud800-\udfff]")

DEFAULT_LEASE_MINUTES = 30
DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_MAX_REWORK = 3
DEFAULT_REMIND_HOURS = 4
DEFAULT_ESCALATE_HOURS = 24
# The risk-based plan checkpoint of the agentic-delivery template (open decision D2).
DEFAULT_PLAN_APPROVAL_WHEN: tuple[str, ...] = (
    "one_way_door",
    "unsettled_decision",
    "no_spec",
    "low_confidence",
    "probation:5",
)


class PolicyError(ValueError):
    """A stage policy document that cannot be stored (422; `code` is `policy_invalid` unless a
    rule of its own refused it)."""

    def __init__(
        self, message: str, *, column: str | None = None, code: str = "policy_invalid"
    ) -> None:
        super().__init__(message)
        self.column = column
        self.code = code


@dataclass(frozen=True)
class CheckSpec:
    check: str
    params: Mapping[str, Any] = field(default_factory=dict)
    enforcement: str = "block"
    applies_to: str = "agents"

    def to_doc(self) -> dict[str, Any]:
        doc: dict[str, Any] = {"check": self.check, "enforcement": self.enforcement}
        if self.params:
            doc["params"] = dict(self.params)
        if self.applies_to != "agents":
            doc["applies_to"] = self.applies_to
        return doc

    def label(self) -> str:
        if not self.params:
            return self.check
        return f"{self.check}:" + ",".join(str(v) for v in self.params.values())


@dataclass
class DecisionSpec:
    """Who decides, when, and where each answer sends the task."""

    kind: str = "signoff"
    when: list[str] = field(default_factory=lambda: ["always"])
    approvers: str = "project_planners"
    approver_engineer_ids: list[int] = field(default_factory=list)
    exclude_requester: bool = True
    satisfied_by: list[str] = field(default_factory=lambda: ["canopy"])
    remind_after_hours: int = DEFAULT_REMIND_HOURS
    escalate_after_hours: int = DEFAULT_ESCALATE_HOURS
    on_approve: str | None = None
    on_changes: str | None = None
    on_reject: str | None = None

    def to_doc(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "when": "always" if self.when == ["always"] else list(self.when),
            "approvers": self.approvers,
            **({"approver_engineer_ids": self.approver_engineer_ids}
               if self.approver_engineer_ids else {}),
            "exclude_requester": self.exclude_requester,
            "satisfied_by": list(self.satisfied_by),
            "remind_after_hours": self.remind_after_hours,
            "escalate_after_hours": self.escalate_after_hours,
            "on_approve": self.on_approve,
            "on_changes": self.on_changes,
            "on_reject": self.on_reject,
        }


@dataclass
class CheckpointSpec:
    required: bool = True
    approval_when: list[str] = field(default_factory=lambda: list(DEFAULT_PLAN_APPROVAL_WHEN))
    decision: DecisionSpec | None = None
    # Graduated autonomy (Phase 4): change classes people pre-approved — `tag:<tag>` — whose
    # plans / hand-offs skip the person except for the safety floor (PRE_APPROVAL_FLOOR).
    pre_approved: list[str] = field(default_factory=list)

    def to_doc(self) -> dict[str, Any]:
        doc: dict[str, Any] = {"required": self.required, "approval_when": self.approval_when}
        if self.decision is not None:
            doc["decision"] = self.decision.to_doc()
        if self.pre_approved:
            doc["pre_approved"] = list(self.pre_approved)
        return doc


@dataclass(frozen=True)
class Claimants:
    """Who may claim a review or QA column's work besides the assignee and the project's
    planners: any contributor with an engineer record (`contributors`), or the engineers named
    (`engineers`)."""

    also: str
    engineer_ids: tuple[int, ...] = ()

    def to_doc(self) -> dict[str, Any]:
        doc: dict[str, Any] = {"also": self.also}
        if self.also == "engineers":
            doc["engineer_ids"] = list(self.engineer_ids)
        return doc


@dataclass
class StageDef:
    """One column of a pipeline, with its policy (a column without one has every default)."""

    status_name: str
    category: str
    position: int
    worked_by: str | None = None  # None (a queue / terminal column) | "human" | an agent role
    artifact: str | None = None  # what its session hands off; None = by role (see `hands_off`)
    instructions: str = ""
    pulls_from: list[str] | None = None  # None = the queue column just before, if any
    enter_checks: list[CheckSpec] = field(default_factory=list)
    on_changes: str | None = None  # where a failed verdict sends the task
    decision: DecisionSpec | None = None  # set on a decision column
    checkpoints: dict[str, CheckpointSpec] = field(default_factory=dict)
    lease_minutes: int = DEFAULT_LEASE_MINUTES
    max_attempts: int = DEFAULT_MAX_ATTEMPTS
    max_rework: int = DEFAULT_MAX_REWORK
    claimants: Claimants | None = None  # None = only the assignee and the planners
    has_policy: bool = False
    source: str = "none"  # policy | default | none

    @property
    def key(self) -> str:
        return self.status_name.casefold()

    @property
    def hands_off(self) -> str:
        """The artifact a session working this stage submits: its policy's `artifact`, else by
        role — a `reviewer` submits a review, `qa` a QA report, any other role a hand-off. A
        claim can only submit this kind (a reviewer token can't hand off code, §18.2)."""
        if self.artifact:
            return self.artifact
        return _ROLE_ARTIFACT.get(self.worked_by or "", "handoff")

    @property
    def is_agent_stage(self) -> bool:
        return self.worked_by is not None and self.worked_by != HUMAN

    @property
    def is_decision_column(self) -> bool:
        return self.worked_by == HUMAN

    @property
    def closed(self) -> bool:
        return self.category in (flow.DONE, flow.CANCELLED)

    def policy_doc(self) -> dict[str, Any]:
        """The stored form of this column's policy (`claimants` only when it is widened)."""
        widened = {"claimants": self.claimants.to_doc()} if self.claimants is not None else {}
        return {
            "worked_by": self.worked_by,
            "artifact": self.artifact,
            "instructions": self.instructions,
            "pulls_from": self.pulls_from,
            "enter": {"checks": [c.to_doc() for c in self.enter_checks]},
            "on_changes": self.on_changes,
            "decision": self.decision.to_doc() if self.decision is not None else None,
            "checkpoints": {k: v.to_doc() for k, v in self.checkpoints.items()},
            "lease_minutes": self.lease_minutes,
            "max_attempts": self.max_attempts,
            "max_rework": self.max_rework,
            **widened,
        }


@dataclass
class Pipeline:
    """A project's columns in order, each with its stage definition."""

    stages: list[StageDef]
    configured: bool = False  # True when stored policies define it (else the built-in default)

    def stage(self, name: str | None) -> StageDef | None:
        if name is None:
            return None
        key = name.strip().casefold()
        return next((s for s in self.stages if s.key == key), None)

    def stages_for(self, role: str) -> list[StageDef]:
        return [s for s in self.stages if s.worked_by == role]

    def roles(self) -> list[str]:
        out: list[str] = []
        for s in self.stages:
            if s.is_agent_stage and s.worked_by not in out:
                out.append(str(s.worked_by))
        return out

    def feeders(self, stage: StageDef) -> list[StageDef]:
        """The columns a stage pulls new work from: `pulls_from`, else the queue column just
        before it (a column nobody works that is still open)."""
        if stage.pulls_from is not None:
            return [s for name in stage.pulls_from if (s := self.stage(name)) is not None]
        before = [s for s in self.stages if s.position < stage.position]
        if not before:
            return []
        prev = max(before, key=lambda s: s.position)
        if prev.worked_by is None and not prev.closed:
            return [prev]
        return []

    def next_after(self, stage: StageDef) -> StageDef | None:
        """Where a hand-off goes by default: the next open-or-done column after this one."""
        later = sorted(
            (
                s
                for s in self.stages
                if s.position > stage.position and s.category != flow.CANCELLED
            ),
            key=lambda s: s.position,
        )
        return later[0] if later else None

    def first_of(self, category: str) -> StageDef | None:
        return next(
            (s for s in sorted(self.stages, key=lambda s: s.position) if s.category == category),
            None,
        )

    def rework_target(self, stage: StageDef) -> StageDef | None:
        """Where a failed verdict / requested changes send work from `stage`: its `on_changes`,
        else the nearest earlier column worked by *another* agent role."""
        if stage.on_changes:
            return self.stage(stage.on_changes)
        earlier = sorted(
            (s for s in self.stages if s.position < stage.position and s.is_agent_stage
             and s.worked_by != stage.worked_by),
            key=lambda s: s.position,
            reverse=True,
        )
        return earlier[0] if earlier else None


# --------------------------------------------------------------------------- #
# Building pipelines
# --------------------------------------------------------------------------- #


def bare_stages(columns: Sequence[flow.ColumnDef]) -> list[StageDef]:
    return [
        StageDef(status_name=c.name, category=c.category, position=c.position)
        for c in sorted(columns, key=lambda c: c.position)
    ]


def default_pipeline(columns: Sequence[flow.ColumnDef]) -> Pipeline:
    """The built-in default for a workflow nobody configured (§6.2): the first `in_progress`
    column is the implementer's stage, fed by the last `todo` column before it. The column after
    it asks for a hand-off and warns when no PR is linked. Nothing else is agent-worked."""
    stages = bare_stages(columns)
    work = next((s for s in stages if s.category == flow.IN_PROGRESS), None)
    if work is None:
        return Pipeline(stages=stages)
    work.worked_by = "implementer"
    work.source = "default"
    work.instructions = (
        "Implement the task: plan first (submit_plan), keep the change small, open a pull "
        "request titled with the task key, then hand off with submit_work."
    )
    todo_before = [s for s in stages if s.position < work.position and s.category == flow.TODO]
    work.pulls_from = [todo_before[-1].status_name] if todo_before else []
    nxt = Pipeline(stages=stages).next_after(work)
    if nxt is not None:
        nxt.source = "default"
        nxt.enter_checks = [
            CheckSpec("artifact", {"kind": "handoff"}, "block"),
            CheckSpec("pr_linked", {}, "warn"),
        ]
    return Pipeline(stages=stages, configured=False)


def pipeline_from_policies(
    columns: Sequence[flow.ColumnDef],
    policies: Mapping[str, Mapping[str, Any]],
    *,
    strict: bool = True,
    stored: Mapping[str, Mapping[str, Any]] | None = None,
) -> Pipeline:
    """A pipeline from stored policy documents keyed by column name (case-insensitive). With no
    policies at all, the built-in default applies; a stored policy for a column that no longer
    exists is ignored. `strict` raises PolicyError on an invalid or malformed document (saving;
    `stored` is what those columns hold now, see `check_shape`); otherwise that column simply has
    no policy (loading — a stale document never breaks a board)."""
    if not policies:
        return default_pipeline(columns)
    stages = bare_stages(columns)
    by_key = {k.strip().casefold(): v for k, v in policies.items()}
    held = {k.strip().casefold(): v for k, v in (stored or {}).items()}
    names = [s.status_name for s in stages]
    for index, stage in enumerate(stages):
        doc = by_key.get(stage.key)
        if doc is None:
            continue
        candidate = replace(stage)
        try:
            if strict:
                check_shape(doc, stage.status_name, held.get(stage.key))
            apply_policy_doc(candidate, doc, names)
        except PolicyError:
            if strict:
                raise
            continue
        stages[index] = candidate
    return Pipeline(stages=stages, configured=True)


# --------------------------------------------------------------------------- #
# The shape of a document a write sends
# --------------------------------------------------------------------------- #


class _Problem(NamedTuple):
    """One rule of a write that a document breaks."""

    message: str
    # The field that breaks it, and what is there. "" for a rule no stored value excuses (a
    # wrong container, a key canopy would drop).
    where: str = ""
    value: Any = None


_Problems = Iterator[_Problem]


def _object(value: Any, where: str) -> Generator[_Problem, None, Mapping[str, Any]]:
    if value is not None and not isinstance(value, Mapping):
        yield _Problem(f"{where} must be an object")
        return {}
    return value or {}


def _list(value: Any, where: str) -> Generator[_Problem, None, list[Any]]:
    if value is not None and not isinstance(value, list):
        yield _Problem(f"{where} must be a list")
        return []
    return value or []


def _text(value: Any, label: str, where: str = "") -> _Problems:
    if value is not None and not isinstance(value, str):
        yield _Problem(f"{label} must be text", where or label, value)


def _texts(value: Any, label: str, where: str = "") -> _Problems:
    items = yield from _list(value, label)
    if not all(isinstance(item, str) for item in items):
        yield _Problem(f"{label} must be a list of text", where or label, value)


def _flag(value: Any, label: str) -> _Problems:
    if value is not None and not isinstance(value, bool):
        yield _Problem(f"{label} must be true or false", label, value)


def _whole(value: Any, label: str, where: str = "") -> _Problems:
    if value is not None and type(value) is not int:
        yield _Problem(f"{label} must be a whole number", where or label, value)


def _keys(value: Mapping[str, Any], allowed: Sequence[str], subject: str) -> _Problems:
    if unknown := sorted(set(value) - set(allowed)):
        yield _Problem(f"Unknown key {unknown[0]!r}{subject} {', '.join(allowed)}")


def _storable(document: Mapping[str, Any]) -> _Problems:
    """Every string in a column's document is one a database and a JSON answer can hold (no NUL,
    no half of a surrogate pair), each under the field it is in. Iterative, so nesting can't
    exhaust the stack."""
    for key, value in document.items():
        pending = [key, value]
        while pending:
            item = pending.pop()
            if isinstance(item, str):
                if "\x00" in item or _SURROGATE_RE.search(item):
                    yield _Problem("Text can't hold a NUL or an unpaired surrogate",
                                   f"{key} text", item)
            elif isinstance(item, Mapping):
                pending += [*item.keys(), *item.values()]
            elif isinstance(item, list):
                pending += item


def _probation(conditions: Any, where: str) -> _Problems:
    """A `probation:N` a write sends counts in up to 9 ASCII digits."""
    if not isinstance(conditions, list):
        return
    for raw in conditions:
        condition = raw.strip() if isinstance(raw, str) else ""
        head, _, arg = condition.partition(":")
        if head == "probation" and arg.isdigit() and not _COUNT_RE.fullmatch(arg):
            yield _Problem(f"{where}: probation counts up to 999999999, in the digits 0 to 9",
                           where, condition)


def _check_problems(check: Any) -> _Problems:
    if not isinstance(check, Mapping):
        yield _Problem("enter.checks lists objects")
        return
    yield from _keys(check, _CHECK_KEYS, " in enter.checks: it takes")
    for key in ("check", "enforcement", "applies_to"):
        yield from _text(check.get(key), f"enter.checks.{key}")
    params = yield from _object(check.get("params"), "enter.checks.params")
    # A check's parameters are its own, so a stored one excuses only that check's.
    name = check.get("check") if isinstance(check.get("check"), str) else ""
    for key in ("kind", "state", "role", "by"):
        yield from _text(params.get(key), f"params.{key}", f"{name}.params.{key}")
    yield from _texts(params.get("in"), "params.in", f"{name}.params.in")
    yield from _whole(params.get("max_changed_lines"), "params.max_changed_lines",
                      f"{name}.params.max_changed_lines")


def _decision_problems(value: Any, where: str) -> _Problems:
    decision = yield from _object(value, where)
    yield from _keys(decision, _DECISION_KEYS, f" in {where}: it takes")
    for key in ("kind", "approvers", "on_approve", "on_changes", "on_reject"):
        yield from _text(decision.get(key), f"{where}.{key}")
    kind = decision.get("kind")
    if isinstance(kind, str) and len(kind) > _DECISION_KIND_MAX:
        yield _Problem(f"{where}.kind is at most {_DECISION_KIND_MAX} characters",
                       f"{where}.kind", kind)
    yield from _flag(decision.get("exclude_requester"), f"{where}.exclude_requester")
    yield from _texts(decision.get("satisfied_by"), f"{where}.satisfied_by")
    for key in ("remind_after_hours", "escalate_after_hours"):
        yield from _whole(decision.get(key), f"{where}.{key}")
    named = f"{where}.approver_engineer_ids"
    ids = yield from _list(decision.get("approver_engineer_ids"), named)
    message = f"{named} lists up to {CLAIMANT_ENGINEERS_MAX} engineer ids"
    if len(ids) > CLAIMANT_ENGINEERS_MAX:
        yield _Problem(message, named, ids)
    for i in ids:
        if type(i) is not int or not 1 <= i <= _ID_MAX:
            yield _Problem(message, f"{named} item", i)
    yield from _probation(decision.get("when"), f"{where}.when")


def _shape_problems(doc: Mapping[str, Any]) -> _Problems:
    """Where a column's document breaks a rule of a write, in the order the fields are read."""
    yield from _storable(doc)
    yield from _keys(doc, DOC_KEYS, ": a column's policy takes")
    for key in ("worked_by", "artifact", "instructions", "on_changes"):
        yield from _text(doc.get(key), key)
    yield from _texts(doc.get("pulls_from"), "pulls_from")
    for key in ("lease_minutes", "max_attempts", "max_rework"):
        yield from _whole(doc.get(key), key)
    enter = yield from _object(doc.get("enter"), "enter")
    yield from _keys(enter, _ENTER_KEYS, " in enter: it takes")
    for check in (yield from _list(enter.get("checks"), "enter.checks")):
        yield from _check_problems(check)
    if doc.get("decision") is not None:
        yield from _decision_problems(doc["decision"], "decision")
    checkpoints = yield from _object(doc.get("checkpoints"), "checkpoints")
    for name, value in checkpoints.items():
        where = f"checkpoints.{name}"
        checkpoint = yield from _object(value, where)
        yield from _keys(checkpoint, _CHECKPOINT_KEYS, f" in {where}: it takes")
        yield from _flag(checkpoint.get("required"), f"{where}.required")
        yield from _probation(checkpoint.get("approval_when"), f"{where}.approval_when")
        if checkpoint.get("decision") is not None:
            yield from _decision_problems(checkpoint["decision"], f"{where}.decision")
    if isinstance(doc.get("claimants"), Mapping):
        yield from _keys(doc["claimants"], _CLAIMANT_KEYS, " in claimants: it takes")


def _excused(problem: _Problem, held: Sequence[_Problem]) -> bool:
    """Whether the stored document breaks the same rule in the same field with the same value."""
    if not problem.where:
        return False
    for had in held:
        try:
            if (had.where, type(had.value)) == (problem.where, type(problem.value)) \
                    and had.value == problem.value:
                return True
        except RecursionError:  # nested too deep to compare, so not what is stored
            return False
    return False


def check_shape(
    doc: Mapping[str, Any], column: str, stored: Mapping[str, Any] | None = None
) -> None:
    """What a write may put in a column's policy document (raises PolicyError): each field of the
    kind the parser reads (null or absent is its default), within what a database and a gate can
    hold, only text they can, and no key canopy would drop without a word. What the column's
    `stored` document already holds is excused: it was taken before a rule here was written, and
    the drawer sends every column back. Loading doesn't call it, so a document already stored is
    never dropped for its shape. `conditions`, `pre_approved` and `claimants` are checked where
    they are read."""
    held = [p for p in _shape_problems(stored or {}) if p.where]
    for problem in _shape_problems(doc):
        if not _excused(problem, held):
            raise PolicyError(problem.message, column=column)


# --------------------------------------------------------------------------- #
# Validation of stored documents
# --------------------------------------------------------------------------- #


def _column_ref(value: Any, names: Sequence[str], where: str, column: str) -> str | None:
    if value is None or value == "":
        return None
    keys = {n.casefold(): n for n in names}
    found = keys.get(str(value).strip().casefold())
    if found is None:
        raise PolicyError(f"{where}: {value!r} is not a column of this workflow", column=column)
    return found


def _int(value: Any, where: str, column: str, *, lo: int, hi: int, default: int) -> int:
    if value is None:
        return default
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise PolicyError(f"{where} must be a whole number", column=column) from exc
    if not lo <= number <= hi:
        raise PolicyError(f"{where} must be between {lo} and {hi}", column=column)
    return number


def parse_check(doc: Mapping[str, Any], column: str) -> CheckSpec:
    name = str(doc.get("check") or "").strip()
    if name not in CHECKS:
        raise PolicyError(f"Unknown check {name!r}", column=column)
    params = dict(doc.get("params") or {})
    allowed = CHECKS[name][1]
    unknown = set(params) - allowed
    if unknown:
        raise PolicyError(f"Check {name!r} takes no parameter {sorted(unknown)}", column=column)
    enforcement = str(doc.get("enforcement") or "block")
    if enforcement not in ENFORCEMENTS:
        raise PolicyError(f"Check {name!r}: enforcement must be off|warn|block", column=column)
    applies_to = str(doc.get("applies_to") or "agents")
    if applies_to not in AUDIENCES:
        raise PolicyError(f"Check {name!r}: applies_to must be agents|everyone", column=column)
    if name in ("artifact", "verdict") and not params.get("kind"):
        raise PolicyError(f"Check {name!r} needs params.kind", column=column)
    if name == "verdict":
        allowed_verdicts = params.get("in") or ["pass"]
        if not isinstance(allowed_verdicts, list) or not set(allowed_verdicts) <= {
            "pass", "concerns", "fail",
        }:
            raise PolicyError("Check 'verdict': params.in must list pass|concerns|fail",
                              column=column)
        params["in"] = list(allowed_verdicts)
    if name == "pr_size":
        params["max_changed_lines"] = _int(
            params.get("max_changed_lines"), "pr_size max_changed_lines", column,
            lo=1, hi=100000, default=400,
        )
    if name in ("distinct_actor", "distinct_issuer") and not params.get("role"):
        raise PolicyError(f"Check {name!r} needs params.role", column=column)
    if name == "distinct_actor" and "by" in params and params["by"] not in DISTINCT_BY:
        raise PolicyError("Check 'distinct_actor': params.by must be token|session",
                          column=column)
    return CheckSpec(check=name, params=params, enforcement=enforcement, applies_to=applies_to)


def validate_conditions(values: Any, column: str) -> list[str]:
    if values in (None, "always"):
        return ["always"]
    if values == "never":
        return ["never"]
    if not isinstance(values, list):
        raise PolicyError("Conditions must be 'always', 'never' or a list", column=column)
    out: list[str] = []
    for raw in values:
        if not isinstance(raw, str):
            raise PolicyError("A condition must be text", column=column)
        cond = raw.strip()
        head, _, arg = cond.partition(":")
        known = (
            cond in ("always", "never")
            or (head in SIMPLE_CONDITIONS and not arg)
            or (head == "probation" and arg.isdigit())  # a write is held to `check_shape`
            or (head == "tag" and bool(arg))
            or head == "large_change"
        )
        if not known:
            raise PolicyError(f"Unknown condition {cond!r}", column=column)
        out.append(cond)
    return out or ["never"]


def parse_decision(doc: Mapping[str, Any], names: Sequence[str], column: str) -> DecisionSpec:
    approvers = str(doc.get("approvers") or "project_planners")
    if approvers not in APPROVER_RULES:
        raise PolicyError(f"approvers must be one of {sorted(APPROVER_RULES)}", column=column)
    satisfied = [str(s) for s in (doc.get("satisfied_by") or ["canopy"])]
    if not set(satisfied) <= SATISFIED_BY or "canopy" not in satisfied:
        raise PolicyError("satisfied_by lists canopy, and may add pr_approval / pr_merge",
                          column=column)
    ids = [int(i) for i in doc.get("approver_engineer_ids") or []]
    if approvers == "engineers" and not ids:
        raise PolicyError("approvers 'engineers' needs approver_engineer_ids", column=column)
    return DecisionSpec(
        kind=str(doc.get("kind") or "signoff").strip() or "signoff",
        when=validate_conditions(doc.get("when"), column),
        approvers=approvers,
        approver_engineer_ids=ids,
        exclude_requester=doc.get("exclude_requester") is not False,
        satisfied_by=satisfied,
        remind_after_hours=_int(doc.get("remind_after_hours"), "remind_after_hours", column,
                                lo=1, hi=24 * 30, default=DEFAULT_REMIND_HOURS),
        escalate_after_hours=_int(doc.get("escalate_after_hours"), "escalate_after_hours",
                                  column, lo=1, hi=24 * 60, default=DEFAULT_ESCALATE_HOURS),
        on_approve=_column_ref(doc.get("on_approve"), names, "on_approve", column),
        on_changes=_column_ref(doc.get("on_changes"), names, "on_changes", column),
        on_reject=_column_ref(doc.get("on_reject"), names, "on_reject", column),
    )


def parse_claimants(raw: Any, stage: StageDef, column: str) -> Claimants | None:
    """A column's claimants setting (None, `{}` or a null `also` is the default), accepted only
    where the column hands off a review or a QA report."""
    if raw is None or raw == {} or (isinstance(raw, Mapping) and raw.get("also") is None):
        return None
    if not stage.is_agent_stage or stage.hands_off not in CLAIMANT_ARTIFACTS:
        raise PolicyError("Only a column that hands off a review or a QA report can widen who may "
                          "claim", column=column)
    also = raw.get("also") if isinstance(raw, Mapping) else None
    if also not in CLAIMANT_MODES:
        raise PolicyError("claimants.also must be contributors | engineers", column=column)
    if also == "contributors":
        return Claimants(also)
    ids = raw.get("engineer_ids")
    if not isinstance(ids, list) or any(type(i) is not int for i in ids):
        raise PolicyError(f"Name 1 to {CLAIMANT_ENGINEERS_MAX} engineers", column=column)
    named = tuple(dict.fromkeys(ids))
    if not 1 <= len(named) <= CLAIMANT_ENGINEERS_MAX:
        raise PolicyError(f"Name 1 to {CLAIMANT_ENGINEERS_MAX} engineers", column=column)
    for engineer_id in named:
        if not 1 <= engineer_id <= _ID_MAX:
            raise PolicyError(f"No such engineer: {engineer_id}", column=column)
    return Claimants(also, named)


def apply_policy_doc(stage: StageDef, doc: Mapping[str, Any], names: Sequence[str]) -> None:
    """Validate one stored policy document and apply it to `stage` (raises PolicyError)."""
    column = stage.status_name
    worked_by = doc.get("worked_by")
    if worked_by is not None:
        worked_by = str(worked_by).strip().lower() or None
    if worked_by is not None and worked_by != HUMAN:
        from app.services.agent_tokens import ROLE_KEY_RE

        if not ROLE_KEY_RE.match(worked_by):
            raise PolicyError(f"worked_by {worked_by!r} is not a role key", column=column)
    if worked_by is not None and stage.closed:
        raise PolicyError("A done or cancelled column cannot be worked", column=column)
    stage.worked_by = worked_by
    artifact = doc.get("artifact")
    if artifact not in (None, ""):
        artifact = str(artifact).strip()
        if artifact not in ARTIFACTS:
            raise PolicyError("artifact must be handoff | review | qa_report", column=column)
        if not stage.is_agent_stage:
            raise PolicyError("Only a column an agent role works hands something off",
                              column=column)
        stage.artifact = artifact
    else:
        stage.artifact = None
    stage.claimants = parse_claimants(doc.get("claimants"), stage, column)
    stage.instructions = str(doc.get("instructions") or "")[:8000]
    pulls = doc.get("pulls_from")
    if pulls is not None:
        if not isinstance(pulls, list):
            raise PolicyError("pulls_from must be a list of column names", column=column)
        stage.pulls_from = [
            name for raw in pulls
            if (name := _column_ref(raw, names, "pulls_from", column)) is not None
        ]
    else:
        stage.pulls_from = None
    enter = doc.get("enter") or {}
    stage.enter_checks = [parse_check(c, column) for c in (enter.get("checks") or [])]
    stage.on_changes = _column_ref(doc.get("on_changes"), names, "on_changes", column)
    decision = doc.get("decision")
    stage.decision = parse_decision(decision, names, column) if decision else None
    if stage.decision is not None and worked_by != HUMAN:
        raise PolicyError("Only a decision column (worked_by 'human') has a decision",
                          column=column)
    if worked_by == HUMAN and stage.decision is None:
        stage.decision = DecisionSpec()
    checkpoints: dict[str, CheckpointSpec] = {}
    for name, cp in (doc.get("checkpoints") or {}).items():
        if name not in CHECKPOINTS:
            raise PolicyError(f"Unknown checkpoint {name!r} (plan | handoff)", column=column)
        if not stage.is_agent_stage:
            raise PolicyError("Checkpoints belong on a column an agent role works",
                              column=column)
        cp_doc = cp or {}
        decision_doc = cp_doc.get("decision")
        checkpoints[name] = CheckpointSpec(
            required=cp_doc.get("required") is not False,
            approval_when=validate_conditions(
                cp_doc.get("approval_when", decision_doc.get("when") if decision_doc else None),
                column,
            ),
            decision=parse_decision(decision_doc, names, column) if decision_doc else None,
            pre_approved=validate_change_classes(cp_doc.get("pre_approved"), column),
        )
    stage.checkpoints = checkpoints
    stage.lease_minutes = _int(doc.get("lease_minutes"), "lease_minutes", column, lo=5, hi=720,
                               default=DEFAULT_LEASE_MINUTES)
    stage.max_attempts = _int(doc.get("max_attempts"), "max_attempts", column, lo=1, hi=20,
                              default=DEFAULT_MAX_ATTEMPTS)
    stage.max_rework = _int(doc.get("max_rework"), "max_rework", column, lo=1, hi=20,
                            default=DEFAULT_MAX_REWORK)
    stage.has_policy = True
    stage.source = "policy"


# --------------------------------------------------------------------------- #
# Evaluation (preview == enforcement)
# --------------------------------------------------------------------------- #


@dataclass
class ArtifactFact:
    kind: str
    revision: int
    created_at: datetime
    verdict: str | None = None
    head_sha: str | None = None
    data: Mapping[str, Any] = field(default_factory=dict)


# Why a pull request is its task's (`PullRequest.link_basis`, docs/LEARNING_SUITE.md §6.4): the
# sync matched the task's key in its title or branch, or a hand-off named it.
LINK_KEYS = "keys"
LINK_NAMED = "named"


@dataclass
class PullRequestFact:
    state: str
    merged: bool = False
    head_sha: str | None = None
    checks_state: str | None = None
    approved_by: Sequence[str] = ()
    changed_lines: int | None = None
    # `keys` — canopy's own match — or `named`: a hand-off's word, which satisfies a bare
    # `pr_linked` and no check that reads the pull request itself (its state, checks,
    # approvals or size).
    basis: str = LINK_KEYS
    name: str = ""  # owner/repo#number, for the words


def _named_only(pr: PullRequestFact, what: str) -> str:
    return (f"{pr.name or 'The PR'} is linked on the hand-off's word: canopy reads {what} once "
            "the sync matches it to the task by its key")


@dataclass
class ActorFact:
    """Who completed a stage (or holds the current claim): their token, its issuer, and the
    session's reference (`WorkClaim.session_ref`; None when the session sent none) — with every
    other session that worked under the same claims (`session_refs`: a claim handed between
    sessions, docs/LEARNING_SUITE.md §6.2)."""

    agent_token_id: int | None
    user_id: int | None
    session_ref: str | None = None
    session_refs: frozenset[str] = frozenset()


# How distinct two actors were (docs/LEARNING_SUITE.md §6.2), from the most to the least.
DISTINCT_PERSON = "person"
DISTINCT_TOKEN = "token"
DISTINCT_SESSION = "session"
DISTINCT_SAME = "same"
SAME_SESSION = "the same session"
DISTINCT_LABELS = {
    DISTINCT_PERSON: "a different person",
    DISTINCT_TOKEN: "a different token",
    DISTINCT_SESSION: "the same person, a separate session (as the sessions say)",
}


def same_token(a: ActorFact, b: ActorFact) -> bool:
    """The same agent token — or, for two of a person's own sessions (no token), the same
    person: today's `distinct_actor` rule."""
    if a.agent_token_id is not None or b.agent_token_id is not None:
        return a.agent_token_id == b.agent_token_id
    return a.user_id == b.user_id


def refs_of(actor: ActorFact) -> frozenset[str]:
    """Every session reference an actor worked under: its own and those of the sessions its
    claims passed through. Pure."""
    refs = {r.strip() for r in actor.session_refs if r and r.strip()}
    if actor.session_ref and actor.session_ref.strip():
        refs.add(actor.session_ref.strip())
    return frozenset(refs)


def distinctness(before: ActorFact, now: ActorFact) -> tuple[str, str]:
    """How distinct `now` was from `before`, and the words for it: a different person, a
    different token, the same person in a separate session (both named references and no
    session worked as both), or the same — one session, or one token with no reference to tell
    its sessions apart. A separate session is the sessions' own word: canopy sees tokens, not
    sessions. Pure."""
    if before.user_id != now.user_id:
        return DISTINCT_PERSON, DISTINCT_LABELS[DISTINCT_PERSON]
    if not same_token(before, now):
        return DISTINCT_TOKEN, DISTINCT_LABELS[DISTINCT_TOKEN]
    first, second = refs_of(before), refs_of(now)
    if first and second and not first & second:
        return DISTINCT_SESSION, DISTINCT_LABELS[DISTINCT_SESSION]
    if first and second:
        return DISTINCT_SAME, SAME_SESSION
    return DISTINCT_SAME, "the same token, with no session reference to tell its sessions apart"


# From the least to the most distinct.
_WEAKEST_FIRST = (DISTINCT_SAME, DISTINCT_SESSION, DISTINCT_TOKEN, DISTINCT_PERSON)


def weakest_distinctness(
    builders: Sequence[ActorFact], now: ActorFact
) -> tuple[str, str] | None:
    """`distinctness` from whoever of `builders` was closest to `now`: a task handed off, sent
    back and handed off again by someone else holds the work of both, so `now` is as distinct as
    the least of them (of equals, the last given: the latest). None without any. Pure."""
    found = [distinctness(before, now) for before in reversed(builders)]
    return min(found, key=lambda d: _WEAKEST_FIRST.index(d[0]), default=None)


@dataclass
class EvalContext:
    """Everything `evaluate` reads. `round_started_at` is when the current round of work began
    (the last return for rework, else the first claim); artifacts older than it don't count."""

    actor: str = "agent"  # agent | human | system
    dependencies_done: bool = True
    open_blockers: int = 0
    spec_status: str | None = None
    criteria: Sequence[str] = ()  # each criterion's status (waived ones included)
    artifacts: Sequence[ArtifactFact] = ()
    round_started_at: datetime | None = None
    approved_plan_revision: int | None = None  # the plan revision a gate approved
    plan_approval_required: bool = False  # the latest plan revision needed an approval
    approved_gate_kinds: frozenset[str] = frozenset()  # approved since the last rework
    pull_request: PullRequestFact | None = None
    requester_logins: frozenset[str] = frozenset()  # the issuer's GitHub login(s)
    # the GitHub login(s) of everyone whose hand-off is in the work, in any round
    builder_logins: frozenset[str] = frozenset()
    viewer_logins: frozenset[str] = frozenset()  # case-folded: a viewer approves nothing
    rules_required: Sequence[str] = ()  # attestation rule keys that apply
    attested: Mapping[str, str] = field(default_factory=dict)  # rule key -> status
    # A rule's own enforcement (warn | block): an unattested `block` rule refuses the move even
    # where the column's `attestations_complete` check only warns.
    rule_enforcement: Mapping[str, str] = field(default_factory=dict)
    current: ActorFact | None = None  # the claim being handed off (or the mover)
    stage_actors: Mapping[str, ActorFact] = field(default_factory=dict)  # role -> who did it
    # role -> everyone whose hand-off is in the work, in any round, oldest first
    builders: Mapping[str, Sequence[ActorFact]] = field(default_factory=dict)


@dataclass
class CheckResult:
    check: str
    label: str
    enforcement: str
    fact: str  # observed | attested
    passed: bool
    message: str
    applies_to: str = "agents"

    def to_dict(self) -> dict[str, Any]:
        return {
            "check": self.check,
            "label": self.label,
            "enforcement": self.enforcement,
            "fact": self.fact,
            "passed": self.passed,
            "message": self.message,
            "applies_to": self.applies_to,
        }


@dataclass
class Evaluation:
    target: str
    allowed: bool
    failures: list[CheckResult]
    warnings: list[CheckResult]
    results: list[CheckResult]  # the column's own checks, as its policy names them
    # canopy's own advice beside the checks, never blocking ({code, criteria, omitted, message};
    # today only `must_criteria_unmet`, whose warning also stands in `warnings`).
    advisories: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "allowed": self.allowed,
            "failures": [r.to_dict() for r in self.failures],
            "warnings": [r.to_dict() for r in self.warnings],
            "results": [r.to_dict() for r in self.results],
            "advisories": [dict(a) for a in self.advisories],
        }


def _in_round(fact: ArtifactFact, ctx: EvalContext) -> bool:
    return ctx.round_started_at is None or fact.created_at >= ctx.round_started_at


def latest_artifact(ctx: EvalContext, kind: str) -> ArtifactFact | None:
    rows = [a for a in ctx.artifacts if a.kind == kind]
    return max(rows, key=lambda a: a.revision) if rows else None


def _check(spec: CheckSpec, ctx: EvalContext) -> tuple[bool, str]:
    name, params = spec.check, spec.params
    pr = ctx.pull_request
    if name == "dependencies_done":
        return ctx.dependencies_done, "Predecessors are done" if ctx.dependencies_done else (
            "A predecessor isn't done yet")
    if name == "no_open_blockers":
        ok = ctx.open_blockers == 0
        return ok, "No open blockers" if ok else f"{ctx.open_blockers} open blocker(s)"
    if name == "spec_approved":
        ok = ctx.spec_status in ("approved", "in_progress", "verified")
        return ok, "The spec is approved" if ok else "No approved spec"
    if name == "artifact":
        kind = str(params.get("kind"))
        art = latest_artifact(ctx, kind)
        ok = art is not None and _in_round(art, ctx)
        return ok, f"A {kind} was recorded" if ok else f"No {kind} in this round"
    if name == "plan_approved":
        plan = latest_artifact(ctx, "plan")
        if plan is None or not ctx.plan_approval_required:
            return True, "No plan approval was needed"
        ok = ctx.approved_plan_revision == plan.revision
        return ok, ("The plan was approved" if ok
                    else f"Plan revision {plan.revision} is waiting for approval")
    if name == "gate_approved":
        kind = str(params.get("kind"))
        ok = kind in ctx.approved_gate_kinds
        return ok, f"{kind} approved" if ok else f"{kind} not approved yet"
    if name == "pr_linked":
        want = params.get("state")
        if pr is None:
            return False, "No pull request is linked"
        if want in ("merged", "open") and pr.basis == LINK_NAMED:
            return False, _named_only(pr, "its state")
        if want == "merged":
            return pr.merged, "The PR is merged" if pr.merged else "The PR isn't merged"
        if want == "open":
            ok = pr.state == "open" and not pr.merged
            return ok, "An open PR is linked" if ok else "The linked PR isn't open"
        return True, "A pull request is linked"
    if name == "pr_checks":
        if pr is not None and pr.basis == LINK_NAMED:
            return False, _named_only(pr, "its checks")
        ok = pr is not None and pr.checks_state == "passing"
        state = pr.checks_state if pr is not None else None
        return ok, "PR checks pass" if ok else f"PR checks: {state or 'none seen'}"
    if name == "pr_approved":
        if pr is not None and pr.basis == LINK_NAMED:
            return False, _named_only(pr, "its approvals")
        # GitHub logins are case-insensitive, as the gate path reads them.
        requester = {login.strip().casefold() for login in ctx.requester_logins}
        builders = {login.strip().casefold() for login in ctx.builder_logins}
        approved_by = pr.approved_by if pr is not None else []
        built = [login for login in approved_by if login.strip().casefold() in builders]
        outside = [
            login for login in approved_by
            if login.strip().casefold() not in requester | builders
        ]
        others = [o for o in outside if o.strip().casefold() not in ctx.viewer_logins]
        ok = bool(others)
        if ok:
            return ok, f"Approved by {', '.join(others)}"
        message = "No approval from someone other than the requester"
        ignored = []
        if built:
            theirs = "that approval doesn't" if len(built) == 1 else "those approvals don't"
            ignored.append(f"{', '.join(built)} handed off work on this task, so {theirs} count")
        if outside:
            ignored.append("a viewer's doesn't count")
        return ok, f"{message} ({'; '.join(ignored)})" if ignored else message
    if name == "pr_size":
        if pr is not None and pr.basis == LINK_NAMED:
            return False, _named_only(pr, "its size")
        limit = int(params.get("max_changed_lines") or 400)
        lines = pr.changed_lines if pr is not None else None
        if lines is None:
            return True, "PR size unknown"
        return lines <= limit, f"{lines} changed lines (limit {limit})"
    if name == "verdict":
        kind = str(params.get("kind"))
        allowed = list(params.get("in") or ["pass"])
        art = latest_artifact(ctx, kind)
        if art is None or not _in_round(art, ctx):
            return False, f"No {kind} verdict in this round"
        stale = bool(pr and pr.head_sha and art.head_sha and art.head_sha != pr.head_sha)
        if stale:
            return False, f"The {kind} verdict is stale (the PR moved past it)"
        ok = art.verdict in allowed
        return ok, f"{kind}: {art.verdict}" + ("" if ok else f" (needs {'/'.join(allowed)})")
    if name == "criteria_met":
        open_ones = [c for c in ctx.criteria if c not in ("met", "waived")]
        if not ctx.criteria:
            return True, "No acceptance criteria"
        return not open_ones, ("Every criterion is met or waived" if not open_ones
                               else f"{len(open_ones)} criterion(s) not met")
    if name == "attestations_complete":
        missing = [k for k in ctx.rules_required if ctx.attested.get(k) not in ("done", "n/a")]
        return not missing, ("Every Definition-of-Done item is attested" if not missing
                             else "Not attested: " + ", ".join(missing))
    if name in ("distinct_actor", "distinct_issuer"):
        role = str(params.get("role"))
        # Everyone who handed off this work, whichever round, then the role's last actor.
        before = [*ctx.builders.get(role, ()),
                  *([ctx.stage_actors[role]] if role in ctx.stage_actors else [])]
        now = ctx.current
        if not before or now is None:
            return True, f"No {role} work to compare against"
        if name == "distinct_actor":
            return _distinct_actor(before, now, role, by=str(params.get("by") or "token"))
        same_user = now.user_id is not None and any(b.user_id == now.user_id for b in before)
        return not same_user, (f"A different person than the {role}'s issuer" if not same_user
                               else f"The same person who issued the {role} session")
    return True, "Unknown check"  # pragma: no cover - validated on save


def fact_of(spec: CheckSpec) -> str:
    """Who vouches for a check's result: canopy (observed) or someone's word (attested).
    `distinct_actor` by session rests on the session references the sessions sent, so it is
    attested; by token it is canopy's own observation. Pure."""
    if spec.check == "distinct_actor" and str((spec.params or {}).get("by") or "") == "session":
        return ATTESTED
    return CHECKS[spec.check][0]


def _distinct_actor(
    before: Sequence[ActorFact], now: ActorFact, role: str, *, by: str
) -> tuple[bool, str]:
    """`distinct_actor`: by token, the session must hold another token (or be another person's);
    by session, a separate session of the same person and token passes too — when both claims
    carry a session reference. Without one on either, the token rule decides, and says so."""
    found = weakest_distinctness(before, now)
    assert found is not None  # the caller answers "no work to compare" itself
    level, label = found
    if level == DISTINCT_PERSON:
        return True, f"A different person than the {role}"
    if level == DISTINCT_TOKEN:
        return True, f"A different token than the {role}"
    if by != "session":
        return False, f"The same token that did the {role} work"
    if level == DISTINCT_SESSION:
        return True, f"The same person as the {role}, in a separate session (as the sessions say)"
    if label == SAME_SESSION:
        return False, f"The same session that did the {role} work"
    return False, (f"The same token that did the {role} work, and no session reference to tell "
                   "the sessions apart: the token rule decides")


def claim_refusal(stage: StageDef, failures: Sequence[CheckResult]) -> str:
    """Why this session may not work `stage` — the claim-time checks' own words — and who can:
    a task may have been built by several people over its rounds, so a refusal never leaves it
    with no way on. Pure."""
    failed = {f.check for f in failures}
    if "distinct_issuer" in failed:
        who = ("Only a person who handed off none of this work can claim it; if nobody is left, "
               "a person can move the card, or a planner can change the column's check")
    elif any(c.check == "distinct_actor" and c.enforcement == "block"
             and (c.params or {}).get("by") != "session" for c in stage.enter_checks):
        who = "A person or an agent token that handed off none of this work can claim it"
    else:
        who = ("A person who handed off none of this work can claim it, or a separate session, "
               "naming itself, that worked on none of its hand-offs")
    return f"{', '.join(f.message for f in failures)}. {who}"


def evaluate(target: StageDef, ctx: EvalContext, *, phase: str = "enter") -> Evaluation:
    """Can a task enter `target` (`phase="enter"`), or may this session work it there
    (`phase="claim"`: the claim-time checks only)? Blocking checks that fail refuse it; warning
    checks are reported. A person's move only feels checks marked `everyone` as refusals (D4)."""
    failures: list[CheckResult] = []
    warnings: list[CheckResult] = []
    results: list[CheckResult] = []
    for spec in target.enter_checks:
        if spec.enforcement == "off":
            continue
        if (spec.check in CLAIM_TIME_CHECKS) != (phase == "claim"):
            continue
        passed, message = _check(spec, ctx)
        # An unattested `block` rule makes the attestations check block whatever the column says,
        # and the result says so: a refusal never lists a check at `warn`.
        strict = spec.enforcement == "block" or (
            not passed
            and spec.check == "attestations_complete"
            and any(ctx.rule_enforcement.get(k) == "block" for k in ctx.rules_required
                    if ctx.attested.get(k) not in ("done", "n/a"))
        )
        result = CheckResult(
            check=spec.check, label=spec.label(),
            enforcement="block" if strict else spec.enforcement,
            fact=fact_of(spec), passed=passed, message=message,
            applies_to=spec.applies_to,
        )
        results.append(result)
        if passed:
            continue
        blocking = strict and (ctx.actor != "human" or spec.applies_to == "everyone")
        (failures if blocking else warnings).append(result)
    return Evaluation(target=target.status_name, allowed=not failures, failures=failures,
                      warnings=warnings, results=results)


MUST = "must"
_SETTLED_CRITERIA = ("met", "waived")
MUST_WARNING_REFS = 10
# canopy's own warning, never a check a policy names: `CHECKS` (the vocabulary the suite
# mirrors) is unchanged, as `wip_limit_exceeded` is a move's warning and no check.
MUST_CRITERIA_UNMET = "must_criteria_unmet"


@dataclass(frozen=True)
class CriterionFact:
    """One acceptance criterion as canopy's records hold it: its reference (or `#<id>`), its
    status and its effective priority (its own, else its story's; None when it has neither)."""

    ref: str
    status: str
    priority: str | None


def must_criteria_open(criteria: Sequence[CriterionFact]) -> list[str]:
    """The references of the must criteria that are neither met nor waived. A criterion with
    no priority of its own or its story's counts as must: canopy's default priority is must
    (docs/LEARNING_SUITE.md §16.17). Pure."""
    return [c.ref for c in criteria
            if (c.priority or MUST) == MUST and c.status not in _SETTLED_CRITERIA]


def must_criteria_message(refs: Sequence[str]) -> str:
    """What canopy says of must criteria still open: their references, at most ten named."""
    named = ", ".join(refs[:MUST_WARNING_REFS])
    more = len(refs) - MUST_WARNING_REFS
    return (f"Must criteria not met in canopy's records: {named}"
            + (f" and {more} more" if more > 0 else ""))


def must_criteria_warning(refs: Sequence[str]) -> dict[str, Any]:
    """The brief's form of the same warning: its code, the references (at most ten) and the
    message. Pure."""
    return {"code": MUST_CRITERIA_UNMET, "criteria": list(refs[:MUST_WARNING_REFS]),
            "omitted": max(0, len(refs) - MUST_WARNING_REFS),
            "message": must_criteria_message(refs)}


def with_must_criteria_warning(result: Evaluation, open_refs: Sequence[str]) -> Evaluation:
    """A hand-off's evaluation with canopy's own warning, `must_criteria_unmet`, when must
    criteria are still open (the M3 trials' finding 2). It never blocks. It joins `warnings`
    (which a hand-off's answer names) and `advisories` (its detail), never `results`, which
    stay the column's own checks. A policy that checks `criteria_met` on the target already
    says it (passed: every criterion is met or waived; failed: its own result), so then
    nothing is added. Pure."""
    if not open_refs or any(r.check == "criteria_met" for r in result.results):
        return result
    warning = CheckResult(
        check=MUST_CRITERIA_UNMET, label="Must criteria met in canopy's records",
        enforcement="warn", fact=ATTESTED, passed=False,
        message=must_criteria_message(open_refs), applies_to="agents",
    )
    return Evaluation(target=result.target, allowed=result.allowed, failures=result.failures,
                      warnings=[*result.warnings, warning], results=result.results,
                      advisories=[*result.advisories, must_criteria_warning(open_refs)])


# --------------------------------------------------------------------------- #
# Conditions: must a person look?
# --------------------------------------------------------------------------- #


@dataclass
class DecisionFact:
    adr_id: int
    number: int
    title: str
    status: str
    reversibility: str | None


@dataclass
class ConditionFacts:
    governing: Sequence[DecisionFact] = ()  # accepted decisions on the touched components
    unsettled: Sequence[DecisionFact] = ()  # proposed / under-discussion ones
    high_criticality: Sequence[str] = ()  # names of touched high-criticality components
    spec_approved: bool = False
    criteria_count: int = 0
    plan_confidence: str | None = None
    change_classes: Sequence[str] = ()
    affected_paths: int = 0
    task_duration_days: int | None = None
    tags: Sequence[str] = ()
    agent_done_count: int = 0


# What a pre-approved change class can never skip: a one-way door, a high-criticality
# component, a decision still under discussion, a plan unsure of itself.
PRE_APPROVAL_FLOOR = frozenset({"one_way_door", "high_criticality", "unsettled_decision",
                                "low_confidence"})
_CLASS_RE = re.compile(r"^tag:[a-z0-9][a-z0-9_.-]{0,63}$")


def validate_change_classes(raw: Any, column: str) -> list[str]:
    """`pre_approved`: a list of `tag:<tag>` change classes."""
    if raw in (None, []):
        return []
    if not isinstance(raw, list):
        raise PolicyError("pre_approved must be a list of change classes", column=column)
    out: list[str] = []
    for item in raw:
        value = str(item).strip().lower()
        if not _CLASS_RE.match(value):
            raise PolicyError(f"{item!r} isn't a change class (tag:<tag>)", column=column)
        if value not in out:
            out.append(value)
    return out


def pre_approval_class(pre_approved: Sequence[str], tags: Sequence[str]) -> str | None:
    """The first pre-approved change class this task belongs to (None: none)."""
    have = {t.strip().lower() for t in tags}
    for cls in pre_approved:
        head, _, arg = cls.partition(":")
        if head == "tag" and arg in have:
            return cls
    return None


def checkpoint_outcome(
    conditions: Sequence[str], facts: ConditionFacts, pre_approved: Sequence[str] = ()
) -> tuple[list[str], list[str], str | None]:
    """(reasons a person must decide, reasons a pre-approval waived, the class that waived
    them). A pre-approved class skips everything but the safety floor — and a condition that
    names another tag ("always ask for security work") stays a team's explicit call."""
    pairs = _matched(conditions, facts)
    cls = pre_approval_class(pre_approved, facts.tags) if pre_approved else None
    if cls is None:
        return _dedupe(r for _, r in pairs), [], None
    own_tag = cls.partition(":")[2]

    def holds(cond: str) -> bool:
        head, _, arg = cond.partition(":")
        return head in PRE_APPROVAL_FLOOR or (head == "tag" and arg != own_tag)

    kept = _dedupe(r for cond, r in pairs if holds(cond))
    waived = _dedupe(r for cond, r in pairs if not holds(cond))
    return kept, waived, cls


def _dedupe(reasons: Any) -> list[str]:
    out: list[str] = []
    for reason in reasons:
        if reason not in out:
            out.append(reason)
    return out


def matched_conditions(conditions: Sequence[str], facts: ConditionFacts) -> list[str]:
    """The reasons a person must decide, in plain words — empty means no approval is needed.
    Fail closed: a decision with no reversibility recorded counts as a one-way door (§A6)."""
    return _dedupe(r for _, r in _matched(conditions, facts))


def _matched(conditions: Sequence[str], facts: ConditionFacts) -> list[tuple[str, str]]:
    """(condition, reason) for every condition that holds — the whole condition, e.g.
    `tag:security`, so a pre-approval can tell which tag a condition names."""
    reasons: list[tuple[str, str]] = []
    for cond in conditions:
        head, _, arg = cond.partition(":")
        if cond == "always":
            reasons.append((cond, "This stage always asks a person"))
        elif cond == "never":
            continue
        elif head == "one_way_door":
            doors = [d for d in facts.governing if d.reversibility != "two_way"]
            for d in doors:
                reasons.append((cond,
                    f"Touches what ADR-{d.number:04d} “{d.title}” governs as a one-way door"
                    if d.reversibility == "one_way"
                    else f"Touches what ADR-{d.number:04d} “{d.title}” governs, and that "
                         "decision isn't classified as reversible"
                ))
            declared = sorted(set(facts.change_classes) & ONE_WAY_CHANGE_CLASSES)
            if declared:
                reasons.append((cond, "The plan declares " + ", ".join(
                    c.replace("_", " ") for c in declared)))
        elif head == "high_criticality" and facts.high_criticality:
            reasons.append((cond, "Touches high-criticality "
                            + ", ".join(facts.high_criticality)))
        elif head == "unsettled_decision" and facts.unsettled:
            reasons.extend(
                (cond, f"ADR-{d.number:04d} “{d.title}” is still {d.status.replace('_', ' ')}")
                for d in facts.unsettled
            )
        elif head == "no_spec" and (not facts.spec_approved or facts.criteria_count == 0):
            reasons.append((cond, "No approved spec with acceptance criteria"))
        elif head == "low_confidence" and facts.plan_confidence == "low":
            reasons.append((cond, "The plan's own confidence is low"))
        elif head == "large_change":
            max_paths, max_days = _large_change_limits(arg)
            if facts.affected_paths > max_paths:
                reasons.append((cond, f"The plan touches {facts.affected_paths} paths "
                                f"(limit {max_paths})"))
            if facts.task_duration_days is not None and facts.task_duration_days > max_days:
                reasons.append((cond,
                    f"The task is sized at {facts.task_duration_days} days (limit {max_days})"
                ))
        elif head == "probation" and arg.isdigit() and facts.agent_done_count < _count(arg):
            reasons.append((cond,
                f"Fewer than {arg} agent-worked tasks have reached done in this project"
            ))
        elif head == "tag" and arg and arg in facts.tags:
            reasons.append((cond, f"The task is tagged {arg}"))
    return reasons


def _count(digits: str) -> float:
    """The count of a `probation:` condition. One `int()` can't read (a superscript digit,
    thousands of digits) is a count no project reaches, so the person still looks."""
    try:
        return int(digits)
    except ValueError:
        return math.inf


def _large_change_limits(arg: str) -> tuple[int, int]:
    """`large_change` or `large_change:<max_paths>,<max_days>` (defaults 12 paths, 5 days)."""
    parts = [p for p in arg.split(",") if p.strip()]
    try:
        max_paths = int(parts[0]) if parts else 12
        max_days = int(parts[1]) if len(parts) > 1 else 5
    except ValueError:
        return 12, 5
    return max_paths, max_days


# --------------------------------------------------------------------------- #
# The agentic-delivery template (Appendix A)
# --------------------------------------------------------------------------- #

TEMPLATE_KEY = "agentic-delivery"


def agentic_delivery_template() -> tuple[list[tuple[str, str]], dict[str, dict[str, Any]]]:
    """The Appendix A columns (name, category) and their policy documents."""
    columns = [
        ("Backlog", flow.TODO),
        ("Ready", flow.TODO),
        ("In Progress", flow.IN_PROGRESS),
        ("In Review", flow.IN_PROGRESS),
        ("QA", flow.IN_PROGRESS),
        ("Sign-off", flow.IN_PROGRESS),
        ("Done", flow.DONE),
        ("Cancelled", flow.CANCELLED),
    ]
    policies: dict[str, dict[str, Any]] = {
        "In Progress": {
            "worked_by": "implementer",
            "artifact": "handoff",
            "instructions": (
                "Plan first: submit_plan before writing code, and wait if a person must approve. "
                "Keep the PR under 400 changed lines; split the task if it can't be. Title the PR "
                "with the task key, run the tests, then hand off with submit_work."
            ),
            "pulls_from": ["Ready"],
            "enter": {"checks": [
                {"check": "dependencies_done", "enforcement": "block"},
                {"check": "no_open_blockers", "enforcement": "block"},
            ]},
            "checkpoints": {"plan": {"required": True,
                                     "approval_when": list(DEFAULT_PLAN_APPROVAL_WHEN)}},
        },
        "In Review": {
            "worked_by": "reviewer",
            "artifact": "review",
            "instructions": (
                "Review the PR against the spec, the approved plan, the binding decisions and the "
                "team's rules. Run the pr-to-adr-linker. Record findings by severity; don't fix "
                "them yourself — a failed review goes back to the implementer."
            ),
            "enter": {"checks": [
                {"check": "artifact", "params": {"kind": "handoff"}, "enforcement": "block"},
                {"check": "pr_linked", "params": {"state": "open"}, "enforcement": "block"},
                {"check": "pr_checks", "params": {"state": "passing"}, "enforcement": "block"},
                {"check": "plan_approved", "enforcement": "block"},
                {"check": "distinct_actor", "params": {"role": "implementer"},
                 "enforcement": "block"},
                {"check": "attestations_complete", "enforcement": "warn"},
                {"check": "pr_size", "params": {"max_changed_lines": 400},
                 "enforcement": "warn"},
            ]},
        },
        "QA": {
            "worked_by": "qa",
            "artifact": "qa_report",
            "instructions": (
                "Verify each acceptance criterion against the running change and record what you "
                "did and saw. A failed criterion is a fail verdict."
            ),
            "enter": {"checks": [
                {"check": "verdict", "params": {"kind": "review", "in": ["pass", "concerns"]},
                 "enforcement": "block"},
                {"check": "distinct_actor", "params": {"role": "implementer"},
                 "enforcement": "block"},
            ]},
        },
        "Sign-off": {
            "worked_by": HUMAN,
            "enter": {"checks": [
                {"check": "verdict", "params": {"kind": "qa_report", "in": ["pass", "concerns"]},
                 "enforcement": "block"},
                {"check": "criteria_met", "enforcement": "warn"},
            ]},
            "decision": {
                "kind": "signoff",
                "when": "always",
                "approvers": "project_planners",
                "exclude_requester": True,
                "satisfied_by": ["canopy", "pr_approval", "pr_merge"],
                "remind_after_hours": DEFAULT_REMIND_HOURS,
                "escalate_after_hours": DEFAULT_ESCALATE_HOURS,
                "on_approve": "Done",
                "on_changes": "In Progress",
                "on_reject": "Cancelled",
            },
        },
        "Done": {
            "worked_by": None,
            "enter": {"checks": [
                {"check": "pr_linked", "params": {"state": "merged"}, "enforcement": "block"},
            ]},
        },
    }
    return columns, policies


# --------------------------------------------------------------------------- #
# The story template (docs/LEARNING_SUITE.md §6.1)
# --------------------------------------------------------------------------- #

FEATURE_STORIES_KEY = "feature-stories"


def feature_stories_template() -> tuple[list[tuple[str, str]], dict[str, dict[str, Any]]]:
    """The columns a feature's stories move through, for the learning suite to work them
    (§6.1). Every check exists in `CHECKS`, and the checks are the same at every effort: the
    effort changes the work behind them. Review and Verify ask for another session than the
    build's — by session, so one person whose plugin carries one token can still review their
    own build in a separate session (§6.2) — and are open to anyone with an engineer record, so
    another person may do them (gap G-02); a sign-off stays the planners'."""
    columns = [
        ("Backlog", flow.TODO),
        ("Ready", flow.TODO),
        ("Build", flow.IN_PROGRESS),
        ("Review", flow.IN_PROGRESS),
        ("Verify", flow.IN_PROGRESS),
        ("Sign-off", flow.IN_PROGRESS),
        ("Done", flow.DONE),
        ("Cancelled", flow.CANCELLED),
    ]
    distinct = {"check": "distinct_actor", "params": {"role": "implementer", "by": "session"},
                "enforcement": "block"}
    policies: dict[str, dict[str, Any]] = {
        "Ready": {
            "worked_by": None,
            "enter": {"checks": [
                {"check": "spec_approved", "enforcement": "block"},
                {"check": "dependencies_done", "enforcement": "block"},
                {"check": "no_open_blockers", "enforcement": "block"},
            ]},
        },
        "Build": {
            "worked_by": "implementer",
            "artifact": "handoff",
            "instructions": (
                "Build the story to its acceptance criteria. Plan first: submit_plan, and wait "
                "if a person must approve. Open a pull request, then hand off with submit_work: "
                "its pr_url, the criteria audit and what you verified."
            ),
            "pulls_from": ["Ready"],
            # Ready's observed checks again: a person who moves a story into Ready is warned,
            # not stopped (D4), and a predecessor can be reopened after the move.
            "enter": {"checks": [
                {"check": "dependencies_done", "enforcement": "block"},
                {"check": "no_open_blockers", "enforcement": "block"},
            ]},
            "checkpoints": {"plan": {"required": True,
                                     "approval_when": list(DEFAULT_PLAN_APPROVAL_WHEN)}},
        },
        "Review": {
            "worked_by": "reviewer",
            "artifact": "review",
            "claimants": {"also": "contributors"},
            "instructions": (
                "Review the pull request against the story's criteria, the approved plan and the "
                "binding decisions. Record findings by severity and cite what you checked; don't "
                "fix them — a failed review goes back to Build."
            ),
            "on_changes": "Build",
            "enter": {"checks": [
                {"check": "artifact", "params": {"kind": "handoff"}, "enforcement": "block"},
                {"check": "pr_linked", "enforcement": "block"},
                {"check": "plan_approved", "enforcement": "block"},
                distinct,
            ]},
        },
        "Verify": {
            "worked_by": "qa",
            "artifact": "qa_report",
            "claimants": {"also": "contributors"},
            "instructions": (
                "Verify each acceptance criterion the brief lists for this story against the "
                "running change: one case per criterion, naming it (criterion_id, or "
                "criterion_ref such as AC-1.2), with what you did and saw. canopy sets each "
                "criterion from its case: a pass meets it, a fail leaves it unmet, a skipped "
                "case leaves it as it was. A failed case is a fail verdict; concerns goes on to "
                "Sign-off with your findings for the person who signs off. Where the spec has "
                "stories, Sign-off counts the story's own criteria: a feature-wide criterion "
                "may have a case too, and one you could not run is a skipped case that doesn't "
                "hold the story. Where it has none, every criterion of the spec is the story's: "
                "one you could not run holds the story at Verify until it is met — by a later "
                "QA report, its evidence, or a person's waiver."
            ),
            "on_changes": "Build",
            "enter": {"checks": [
                {"check": "verdict", "params": {"kind": "review", "in": ["pass", "concerns"]},
                 "enforcement": "block"},
                dict(distinct),
            ]},
        },
        "Sign-off": {
            "worked_by": HUMAN,
            "enter": {"checks": [
                # Concerns go on, findings attached: the person who signs off decides (the
                # review of C4, Q3); an unmet criterion still blocks.
                {"check": "verdict", "params": {"kind": "qa_report", "in": ["pass", "concerns"]},
                 "enforcement": "block"},
                {"check": "criteria_met", "enforcement": "block"},
            ]},
            "decision": {
                "kind": "signoff",
                "when": "always",
                "approvers": "project_planners",
                "exclude_requester": True,
                "satisfied_by": ["canopy"],
                "remind_after_hours": DEFAULT_REMIND_HOURS,
                "escalate_after_hours": DEFAULT_ESCALATE_HOURS,
                "on_approve": "Done",
                "on_changes": "Build",
                "on_reject": "Cancelled",
            },
        },
        "Done": {
            "worked_by": None,
            "enter": {"checks": [
                {"check": "pr_linked", "params": {"state": "merged"}, "enforcement": "block"},
            ]},
        },
    }
    return columns, policies


@dataclass(frozen=True)
class Template:
    """A template a planner applies to a board: its columns and their policies, and where
    `policy_template.suggest_moves` sends the cards of a column it lacks, by what that column
    was for (`slots`: backlog, ready, work, review, qa, signoff, done, cancelled)."""

    key: str
    name: str  # the workflow's name, when the scope had no columns of its own
    slots: Mapping[str, str]

    def build(self) -> tuple[list[tuple[str, str]], dict[str, dict[str, Any]]]:
        if self.key == FEATURE_STORIES_KEY:
            return feature_stories_template()
        return agentic_delivery_template()


TEMPLATES: dict[str, Template] = {
    TEMPLATE_KEY: Template(
        key=TEMPLATE_KEY, name="Agentic delivery",
        slots={"backlog": "Backlog", "ready": "Ready", "work": "In Progress",
               "review": "In Review", "qa": "QA", "signoff": "Sign-off", "done": "Done",
               "cancelled": "Cancelled"},
    ),
    FEATURE_STORIES_KEY: Template(
        key=FEATURE_STORIES_KEY, name="A feature's stories",
        slots={"backlog": "Backlog", "ready": "Ready", "work": "Build", "review": "Review",
               "qa": "Verify", "signoff": "Sign-off", "done": "Done",
               "cancelled": "Cancelled"},
    ),
}


def template(key: str | None) -> Template:
    """The template a key names (the agentic-delivery one when none is named)."""
    found = TEMPLATES.get(key or TEMPLATE_KEY)
    if found is None:
        raise PolicyError(f"Unknown template {key!r}: {', '.join(TEMPLATES)}")
    return found
