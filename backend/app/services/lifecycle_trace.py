"""A feature's traceability — docs/LEARNING_SUITE.md §8, pure.

From each story to what shows it was built and checked: the story's task and pull requests,
the reviews of it (their verdicts; their citations only while the learning suite is
connected), its QA reports (each case's references and result, never the steps, the expected
or the actual text), and its criteria with their verdicts and evidence (a link, the note cut
as a spec's bundle cuts it, the case references as a count). A spec without stories has no
story to trace: each of its tasks is a unit of its own (`spec_tasks`), with the spec's
criteria as the task's sign-off reads them (`specs.criteria_for_task`) and a verdict by the
same rule as a story's. Beside them: the feature-wide criteria, the tasks no story or such
spec owns, and the feature's decisions with their fitness rules and — connected — the
decision checks the suite's knowledge index lists for them.

Every verdict is computed on each read and never stored: a story's from its task, its
criteria and its latest review and QA report; a decision's by `traceability.verdict`. The
database side is `lifecycle_trace_service`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.models.base import ArtifactKind, CriterionStatus, Verdict
from app.services import specs

# The story verdicts, in the order they are tried: the first that holds.
STORY_VERDICTS = ("not_started", "failing", "verified", "reviewed", "built", "in_progress")
CITATIONS_SHOWN = 20  # per review; the rest as a count
CASES_SHOWN = 50  # per QA report; the rest as a count


@dataclass
class TraceTask:
    id: int
    key: str | None
    name: str
    status: str | None
    done: bool
    spec_id: int | None = None


@dataclass
class TracePr:
    task_id: int
    repo: str
    number: int
    url: str | None
    state: str
    merged: bool


@dataclass
class TraceCase:
    ref: str | None
    criterion_ref: str | None
    criterion_id: int | None
    result: str


@dataclass
class TraceReview:
    """A review or a QA report on a task, the latest revision last."""

    task_id: int
    artifact_id: int
    kind: str  # review | qa_report
    revision: int
    verdict: str | None
    at: datetime
    checked: int = 0  # what the review says it checked the work against, as a count
    citations: list[str] = field(default_factory=list)  # kept only while connected
    cases: list[TraceCase] = field(default_factory=list)


@dataclass
class TraceCriterion:
    id: int
    spec_id: int
    story_id: int | None
    ref: str | None
    text: str
    kind: str
    status: str
    evidence_url: str | None = None
    evidence_note: str | None = None
    case_refs: list[str] = field(default_factory=list)
    verified_at: datetime | None = None


@dataclass
class TraceStory:
    id: int
    spec_id: int
    ref: str
    title: str
    priority: str
    task_id: int | None


@dataclass
class TraceSpec:
    id: int
    title: str
    status: str


@dataclass
class TraceDecision:
    """A decision as the ledger summarises it (`traceability.summary`), its fitness rules and
    — connected — its decision checks (titles and links, never a check's text)."""

    summary: dict[str, Any]
    fitness: list[dict[str, Any]] = field(default_factory=list)
    checks: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class TraceInputs:
    specs: Sequence[TraceSpec] = ()
    stories: Sequence[TraceStory] = ()
    criteria: Sequence[TraceCriterion] = ()
    tasks: Sequence[TraceTask] = ()
    prs: Sequence[TracePr] = ()
    reviews: Sequence[TraceReview] = ()
    decisions: Sequence[TraceDecision] = ()
    connected: bool = False
    checks_shown: bool = False  # the decision checks were read (connected, gates on)


def criterion_view(c: TraceCriterion) -> dict[str, Any]:
    note, cut = specs.cut_note(c.evidence_note)
    return {
        "id": c.id, "ref": c.ref, "text": c.text, "kind": c.kind, "status": c.status,
        "evidence_url": c.evidence_url, "evidence_note": note, "evidence_note_cut": cut,
        "case_refs_count": len(c.case_refs), "verified_at": c.verified_at,
    }


def review_view(r: TraceReview, connected: bool) -> dict[str, Any]:
    out: dict[str, Any] = {
        "artifact_id": r.artifact_id, "kind": r.kind, "revision": r.revision,
        "verdict": r.verdict, "at": r.at, "checked": r.checked,
    }
    if connected:
        out["citations"] = r.citations[:CITATIONS_SHOWN]
        out["citations_count"] = len(r.citations)
    if r.kind == ArtifactKind.qa_report.value:
        out["cases"] = [{"ref": c.ref, "criterion_ref": c.criterion_ref,
                         "criterion_id": c.criterion_id, "result": c.result}
                        for c in r.cases[:CASES_SHOWN]]
        out["cases_count"] = len(r.cases)
        out["cases_failed"] = sum(1 for c in r.cases if c.result == "fail")
    return out


def task_view(t: TraceTask) -> dict[str, Any]:
    return {"id": t.id, "key": t.key, "name": t.name, "status": t.status, "done": t.done}


def pr_view(p: TracePr) -> dict[str, Any]:
    return {"repo": p.repo, "number": p.number, "url": p.url, "state": p.state,
            "merged": p.merged}


def _latest(reviews: Sequence[TraceReview], kind: str) -> TraceReview | None:
    rows = [r for r in reviews if r.kind == kind]
    return max(rows, key=lambda r: (r.revision, r.at, r.artifact_id)) if rows else None


def story_verdict(
    task: TraceTask | None,
    criteria: Sequence[TraceCriterion],
    reviews: Sequence[TraceReview],
    prs: Sequence[TracePr],
) -> tuple[str, str]:
    """(verdict, why) for one story — the first of `STORY_VERDICTS` that holds."""
    if task is None:
        return "not_started", "No task delivers it yet."
    unmet = [c for c in criteria if c.status == CriterionStatus.unmet.value]
    if unmet:
        refs = ", ".join(c.ref or f"#{c.id}" for c in unmet[:5])
        return "failing", f"{len(unmet)} criterion(s) unmet: {refs}."
    qa = _latest(reviews, ArtifactKind.qa_report.value)
    review = _latest(reviews, ArtifactKind.review.value)
    if qa is not None and qa.verdict == Verdict.failed.value:
        return "failing", "Its latest QA report failed."
    if review is not None and review.verdict == Verdict.failed.value:
        return "failing", "Its latest review failed."
    settled = (CriterionStatus.met.value, CriterionStatus.waived.value)
    if criteria and all(c.status in settled for c in criteria):
        return "verified", "Every criterion is met or waived."
    if not criteria and qa is not None and qa.verdict == Verdict.passed.value:
        return "verified", "Its latest QA report passed (it has no criteria)."
    open_ = sum(1 for c in criteria if c.status not in settled)
    left = f" {open_} criterion(s) still open." if open_ else ""
    if review is not None and review.verdict in (Verdict.passed.value, Verdict.concerns.value):
        return "reviewed", f"Its latest review: {review.verdict}.{left}"
    if task.done or any(p.merged for p in prs):
        return "built", f"Its task is done or its pull request merged.{left}"
    return "in_progress", f"Its task is under way.{left}"


def trace(inputs: TraceInputs) -> dict[str, Any]:
    """The feature's trace: its stories, then what no story owns, its decisions and totals."""
    tasks = {t.id: t for t in inputs.tasks}
    prs_of: dict[int, list[TracePr]] = {}
    for p in inputs.prs:
        prs_of.setdefault(p.task_id, []).append(p)
    reviews_of: dict[int, list[TraceReview]] = {}
    for r in sorted(inputs.reviews, key=lambda r: (r.at, r.artifact_id)):
        reviews_of.setdefault(r.task_id, []).append(r)
    criteria_of: dict[int, list[TraceCriterion]] = {}
    loose: list[TraceCriterion] = []
    for c in inputs.criteria:
        if c.story_id is None:
            loose.append(c)
        else:
            criteria_of.setdefault(c.story_id, []).append(c)
    connected = inputs.connected

    def work(task_id: int) -> dict[str, Any]:
        reviews = reviews_of.get(task_id, [])
        return {
            "prs": [pr_view(p) for p in prs_of.get(task_id, [])],
            "reviews": [review_view(r, connected) for r in reviews
                        if r.kind == ArtifactKind.review.value],
            "qa_reports": [review_view(r, connected) for r in reviews
                           if r.kind == ArtifactKind.qa_report.value],
        }

    stories: list[dict[str, Any]] = []
    storied_tasks: set[int] = set()
    verdict_counts = dict.fromkeys(STORY_VERDICTS, 0)
    spec_titles = {s.id: s.title for s in inputs.specs}
    for story in inputs.stories:
        task = tasks.get(story.task_id) if story.task_id is not None else None
        criteria = criteria_of.get(story.id, [])
        if task is not None:
            storied_tasks.add(task.id)
        code, why = story_verdict(
            task, criteria, reviews_of.get(task.id, []) if task else [],
            prs_of.get(task.id, []) if task else [])
        verdict_counts[code] += 1
        stories.append({
            "id": story.id, "ref": story.ref, "title": story.title, "priority": story.priority,
            "spec_id": story.spec_id, "spec_title": spec_titles.get(story.spec_id),
            "verdict": code, "reason": why,
            "task": task_view(task) if task else None,
            **(work(task.id) if task else {"prs": [], "reviews": [], "qa_reports": []}),
            "criteria": [criterion_view(c) for c in criteria],
        })
    # A spec without stories: each of its tasks is a unit, with every criterion of the spec
    # (as `specs.criteria_for_task` gives a task's sign-off).
    storied_specs = {story.spec_id for story in inputs.stories}
    storiless = {sp.id for sp in inputs.specs if sp.id not in storied_specs}
    spec_criteria: dict[int, list[TraceCriterion]] = {}
    for c in inputs.criteria:
        if c.spec_id in storiless:
            spec_criteria.setdefault(c.spec_id, []).append(c)
    spec_tasks: list[dict[str, Any]] = []
    shown_specs: set[int] = set()
    for t in inputs.tasks:
        if t.id in storied_tasks or t.spec_id is None or t.spec_id not in storiless:
            continue
        criteria = spec_criteria.get(t.spec_id, [])
        code, why = story_verdict(t, criteria, reviews_of.get(t.id, []), prs_of.get(t.id, []))
        verdict_counts[code] += 1
        shown_specs.add(t.spec_id)
        spec_tasks.append({
            "spec_id": t.spec_id, "spec_title": spec_titles.get(t.spec_id),
            "verdict": code, "reason": why, "task": task_view(t), **work(t.id),
            "criteria": [criterion_view(c) for c in criteria],
        })
    unit_tasks = storied_tasks | {int(row["task"]["id"]) for row in spec_tasks}
    other = [{"task": task_view(t), **work(t.id)} for t in inputs.tasks
             if t.id not in unit_tasks]
    # The criteria shown under a spec's tasks are not repeated as feature-wide.
    loose = [c for c in loose if c.spec_id not in shown_specs]
    decisions = []
    for d in inputs.decisions:
        row: dict[str, Any] = {**d.summary, "fitness_rules": d.fitness}
        if inputs.checks_shown:
            row["checks"] = d.checks
        decisions.append(row)
    statuses = [c.status for c in inputs.criteria]
    reviews = list(inputs.reviews)
    return {
        "connected": connected,
        "checks_shown": inputs.checks_shown,
        "specs": [{"id": s.id, "title": s.title, "status": s.status} for s in inputs.specs],
        "stories": stories,
        "spec_tasks": spec_tasks,
        "feature_criteria": [criterion_view(c) for c in loose],
        "other_tasks": other,
        "decisions": decisions,
        "totals": {
            "stories": len(stories),
            "spec_tasks": len(spec_tasks),
            "by_verdict": verdict_counts,  # the stories' and the spec tasks' verdicts
            "criteria": len(statuses),
            "met": statuses.count(CriterionStatus.met.value),
            "unmet": statuses.count(CriterionStatus.unmet.value),
            "open": statuses.count(CriterionStatus.open.value),
            "waived": statuses.count(CriterionStatus.waived.value),
            "tasks": len(inputs.tasks),
            "prs": len(inputs.prs),
            "merged": sum(1 for p in inputs.prs if p.merged),
            "reviews": sum(1 for r in reviews if r.kind == ArtifactKind.review.value),
            "reviews_failed": sum(1 for r in reviews if r.kind == ArtifactKind.review.value
                                  and r.verdict == Verdict.failed.value),
            "qa_reports": sum(1 for r in reviews if r.kind == ArtifactKind.qa_report.value),
            "qa_failed": sum(1 for r in reviews if r.kind == ArtifactKind.qa_report.value
                             and r.verdict == Verdict.failed.value),
            "decisions": len(decisions),
            "decisions_honored": sum(1 for d in decisions if d.get("verdict") == "honored"),
        },
    }
