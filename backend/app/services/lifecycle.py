"""The feature lifecycle's exit checks and next step — docs/LEARNING_SUITE.md §4.3, pure.

A feature moves through nine stages. Each stage has **exit checks**, computed here from the
feature's inputs (assembled by `lifecycle_service.load_inputs`) and never stored. A check
`pass`es, `fail`s or does not apply (`n/a`), with a line of detail and its evidence. Its
**class** decides what a failing check does at the **effort** of its stage (the stage's level in
the feature's effective profile; medium when the learning suite is not connected):

=========  ==========================  =========================  =======================
class      light                       medium                     heavy
=========  ==========================  =========================  =======================
record     shown                       shown                      blocks until a person
                                                                  waives it
approval   not asked                   asked: waits for the        blocks until approved
                                       approval or a "go on"
door       blocks                      blocks                     blocks (never waived)
=========  ==========================  =========================  =======================

Where a check speaks of stories, it reads the stories of the feature's specs (C3): each story
through its task, a story without a task counting as not started. A feature whose specs have no
stories reads its tasks instead, as before C3: its specs' tasks, its epic's descendants and the
tasks its finalised plans made. A task that is done counts as built and reviewed, so a team that
does not use the agent work queue still flows.

Nothing here touches the database: `lifecycle_service` loads, this module decides.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from enum import StrEnum

from app.models.base import (
    ADRStatus,
    CriterionStatus,
    DocReviewStatus,
    DocStage,
    FeatureState,
    LifecycleStage,
    Reversibility,
    SpecStatus,
    StatusCategory,
    Verdict,
)
from app.services.agent_flow import p85

STAGES: tuple[str, ...] = tuple(stage.value for stage in LifecycleStage)
EFFORTS: tuple[str, ...] = ("light", "medium", "heavy")
DEFAULT_EFFORT = "medium"
# The stages canopy moves a feature through by itself, following its stories (§4.4).
FOLLOWS_STORIES: tuple[str, ...] = (
    LifecycleStage.plan.value, LifecycleStage.build.value, LifecycleStage.review.value,
)
# The document stage each lifecycle stage reads (the kind catalog's `stage`, never a kind's
# name, as coverage reads it).
DOC_STAGE: dict[str, str] = {
    LifecycleStage.idea.value: DocStage.frame.value,
    LifecycleStage.requirements.value: DocStage.define.value,
    LifecycleStage.design.value: DocStage.design.value,
    LifecycleStage.plan.value: DocStage.plan.value,
    LifecycleStage.build.value: DocStage.build.value,
    LifecycleStage.review.value: DocStage.build.value,
    LifecycleStage.verify.value: DocStage.verify.value,
    LifecycleStage.release.value: DocStage.release.value,
    LifecycleStage.learn.value: DocStage.learn.value,
}
# The kinds the cockpit names per stage (what it expects and shows as present).
STAGE_KINDS: dict[str, tuple[str, ...]] = {
    LifecycleStage.requirements.value: ("prd",),
    LifecycleStage.design.value: ("tech_design",),
    LifecycleStage.verify.value: ("validation_report",),
    LifecycleStage.release.value: ("release",),
    LifecycleStage.learn.value: ("feature_record",),
}
# A decision is settled when a person accepted it, rejected it, or replaced it.
_SETTLED = frozenset({
    ADRStatus.accepted.value, ADRStatus.rejected.value, ADRStatus.superseded.value,
    ADRStatus.deprecated.value,
})
_SPEC_APPROVED = frozenset({
    SpecStatus.approved.value, SpecStatus.in_progress.value, SpecStatus.verified.value,
})
_REVIEWED = frozenset({Verdict.passed.value, Verdict.concerns.value})
# Where `workflow.record_transition` and `work_service.add_artifact` note the tasks whose story
# moved, in the session's `info`, for `lifecycle_service.follow_stories` to read once the
# operation is done (a sync's parents wired, a move's rank placed).
STORY_EVENTS = "canopy.lifecycle.story_events"


def queue_story_event(info: dict[str, object], task_id: int | None) -> None:
    """Note that a task's story moved (a no-op without an id)."""
    if task_id is None:
        return
    queued = info.setdefault(STORY_EVENTS, set())
    if isinstance(queued, set):
        queued.add(task_id)


def take_story_events(info: dict[str, object]) -> list[int]:
    """The tasks noted since the last call, oldest id first; the note is cleared."""
    queued = info.pop(STORY_EVENTS, None)
    return sorted(int(t) for t in queued) if isinstance(queued, set) else []


def stage_efforts(effective: dict[str, object] | None) -> dict[str, str]:
    """The effort of each stage in a resolved profile (`dev_profile.resolve`'s `effective`): a
    stage's own level, else the plain effort, raised to the stage's floor; medium where the
    profile says nothing."""
    out: dict[str, str] = {}
    profile = effective or {}
    stages = profile.get("stages")
    own = stages if isinstance(stages, dict) else {}
    floors = profile.get("minimum_stages")
    stage_floor = floors if isinstance(floors, dict) else {}
    plain = profile.get("effort")
    plain_floor = profile.get("minimum")
    rank = {level: i for i, level in enumerate(EFFORTS)}
    for stage in STAGES:
        level = own.get(stage) if isinstance(own.get(stage), str) else None
        level = level or (plain if isinstance(plain, str) else None) or DEFAULT_EFFORT
        for floor in (plain_floor, stage_floor.get(stage)):
            if isinstance(floor, str) and floor in rank and rank.get(level, 1) < rank[floor]:
                level = floor
        out[stage] = level if level in rank else DEFAULT_EFFORT
    return out


class CheckClass(StrEnum):
    record = "record"  # a record exists or is complete (a guardrail)
    approval = "approval"  # a person's approval of a document, or a sign-off
    door = "door"  # a one-way decision


class CheckStatus(StrEnum):
    passed = "pass"
    failed = "fail"
    na = "n/a"


@dataclass(frozen=True)
class CheckDef:
    key: str
    stage: str
    cls: str
    label: str  # what passing means, as a person reads it
    todo: str  # what to do while it fails


CHECKS: tuple[CheckDef, ...] = (
    CheckDef("owner_set", "idea", CheckClass.record, "An owner is named",
             "Name the feature's owner."),
    CheckDef("problem_stated", "idea", CheckClass.record, "The problem is stated",
             "State the problem: what it is and who has it."),
    CheckDef("outcome_named", "idea", CheckClass.record, "An outcome is named, or none said",
             "Link the outcome it serves, or say it serves none."),
    CheckDef("prd_registered", "requirements", CheckClass.record, "The PRD is registered",
             "Register the PRD and link it to the feature."),
    CheckDef("stories_have_criteria", "requirements", CheckClass.record,
             "The spec has acceptance criteria",
             "Write the spec's acceptance criteria and link the spec to the feature."),
    CheckDef("criteria_verifiable", "requirements", CheckClass.record,
             "Each criterion says how it is verified",
             "Say how each criterion will be verified."),
    CheckDef("spec_approved", "requirements", CheckClass.record, "The spec is approved",
             "Have a planner approve the spec."),
    CheckDef("prd_approved", "requirements", CheckClass.approval, "The PRD is approved",
             "Ask for the PRD's approval in canopy."),
    CheckDef("design_registered", "design", CheckClass.record, "The design is registered",
             "Register the technical design and link it to the feature."),
    CheckDef("criteria_mapped", "design", CheckClass.record,
             "Each criterion maps to the design", "Map each criterion to the design."),
    CheckDef("components_known", "design", CheckClass.record, "The components are known",
             "Name the components the design touches (on its decisions or its tasks)."),
    CheckDef("one_way_decisions_accepted", "design", CheckClass.door,
             "Every one-way decision is settled",
             "Have a person accept, reject or reclassify each one-way decision."),
    CheckDef("design_approved", "design", CheckClass.approval, "The design is approved",
             "Ask for the design's approval in canopy."),
    CheckDef("plan_finalised", "plan", CheckClass.record, "The plan is finalised",
             "Draft the plan and have a person finalise it."),
    CheckDef("stories_have_tasks", "plan", CheckClass.record, "The stories have tasks",
             "Make the stories' tasks (finalise the plan, or add them under the epic)."),
    CheckDef("profiles_resolve", "plan", CheckClass.record,
             "Each task's development profile resolves",
             "Fix the profiles that go below their floor."),
    CheckDef("stories_built", "build", CheckClass.record, "Every story is built",
             "Build the stories: each needs a pull request linked and a hand-off."),
    CheckDef("stories_reviewed", "review", CheckClass.record, "Every story is reviewed",
             "Review the stories: each needs a review that passes or has concerns."),
    CheckDef("qa_reported", "verify", CheckClass.record, "QA has reported",
             "Run the validation and record a QA report or a validation report."),
    CheckDef("criteria_met", "verify", CheckClass.record,
             "Every criterion is met, or waived with a reason",
             "Record each criterion's verdict: met, or waived with a reason."),
    CheckDef("qa_signed_off", "verify", CheckClass.approval, "QA is signed off",
             "Ask for the validation report's approval, or the sign-off, in canopy."),
    CheckDef("stories_done", "release", CheckClass.record, "Every story's task is done",
             "Take each story's task to done: its sign-off, and its pull request seen merged."),
    CheckDef("deployed", "release", CheckClass.record, "It is deployed",
             "Record the deploy (a deploy in the activity feed after the stories' merges)."),
    CheckDef("release_notes", "release", CheckClass.record, "The release notes are written",
             "Register the release notes and link them to the feature."),
    CheckDef("rollback_written", "release", CheckClass.record, "The way back is written down",
             "Link a runbook that says how to roll it back."),
    CheckDef("feature_record", "learn", CheckClass.record, "The feature record is kept",
             "Register the feature record and link it to the feature."),
    CheckDef("retro_done", "learn", CheckClass.record, "A retrospective was held",
             "Hold a retrospective of the project, or say why it is skipped."),
    CheckDef("outcome_check_set", "learn", CheckClass.record,
             "The date to read the outcome is set",
             "Set the outcome's check date (check_at), when to measure it."),
)
CHECKS_BY_KEY: dict[str, CheckDef] = {check.key: check for check in CHECKS}
# An approval of a document starts with the document: while none is registered, its `todo`
# (and the next step) say to register it first.
APPROVAL_NEEDS: dict[str, str] = {"prd_approved": "prd_registered",
                                  "design_approved": "design_registered"}
# What a wait on a person is, in canopy's own words (never a document's title): the session's
# line and the notifications use these.
WAIT_WORDS: dict[str, str] = {
    "prd_approved": "the requirements wait for a person's approval",
    "design_approved": "the design waits for a person's approval",
    "qa_signed_off": "the QA sign-off waits for a person",
    "one_way_decisions_accepted": "a one-way decision waits for a person's call",
}
# The same waits as the thing to do, for a person's own list (My work).
WAIT_ACTIONS: dict[str, str] = {
    "prd_approved": "Approve the requirements",
    "design_approved": "Approve the design",
    "qa_signed_off": "Sign off QA",
    "one_way_decisions_accepted": "Settle a decision",
}
CHECKS_BY_STAGE: dict[str, tuple[CheckDef, ...]] = {
    stage: tuple(c for c in CHECKS if c.stage == stage) for stage in STAGES
}


# --------------------------------------------------------------------------- #
# Inputs (assembled by lifecycle_service.load_inputs; plain values only)
# --------------------------------------------------------------------------- #


@dataclass
class DocInput:
    id: int
    title: str
    kind: str
    stage: str  # the kind's stage in the catalog
    expected: bool  # the catalog expects the kind
    review_status: str | None = None
    asked_at: datetime | None = None  # when its review was asked (`review_requested_at`)


@dataclass
class CriterionInput:
    id: int
    text: str
    status: str
    verification: str | None = None
    ref: str | None = None  # AC-2.1
    story_id: int | None = None  # None: feature-wide
    design_ref: str | None = None  # where the design meets it (`criteria_mapped`)

    @property
    def label(self) -> str:
        return self.ref or f"criterion {self.id}"


@dataclass
class SpecStoryInput:
    """A story on one of the feature's specs (C3), with its task once the plan made one."""

    id: int
    ref: str
    title: str
    priority: str = "must"
    task_id: int | None = None


@dataclass
class SpecInput:
    id: int
    title: str
    status: str
    criteria: list[CriterionInput] = field(default_factory=list)
    stories: list[SpecStoryInput] = field(default_factory=list)


@dataclass
class DecisionInput:
    id: int
    number: int
    title: str
    status: str
    reversibility: str | None = None
    component_ids: list[int] = field(default_factory=list)
    updated_at: datetime | None = None


@dataclass
class PlanInput:
    id: int
    title: str
    status: str  # draft | synced | archived
    drafts: int = 0  # its draft tasks


@dataclass
class StoryInput:
    """A story's task, or one of the feature's tasks where its specs have no stories. `id` 0
    with a `story_ref`: a story with no task yet, which has started nothing."""

    id: int
    key: str | None
    name: str
    category: str | None = None  # the status's category
    status: str | None = None  # its column's name, for the words (`stories_done`)
    has_pr: bool = False
    merged_at: datetime | None = None  # the latest merge of its pull requests
    has_handoff: bool = False
    review_verdict: str | None = None  # its latest review's verdict
    has_qa_report: bool = False
    signoff_approved: bool = False
    signoff_open_since: datetime | None = None  # a sign-off gate waiting on a person
    component_ids: list[int] = field(default_factory=list)
    # When each piece of evidence happened, for the following after a reopen (§16.3): its
    # status's last change, its pull requests' last activity canopy saw (first seen, updated on
    # the host, merged), its latest hand-off and its latest review.
    status_at: datetime | None = None
    pr_at: datetime | None = None
    handoff_at: datetime | None = None
    review_at: datetime | None = None
    story_ref: str | None = None  # S-2, when it stands for a spec story
    story_id: int | None = None

    @property
    def label(self) -> str:
        if self.story_ref is None:
            return self.key or self.name
        return f"{self.story_ref} ({self.key or self.name})" if self.id else self.story_ref

    @property
    def has_task(self) -> bool:
        return self.id != 0

    def evidence(self) -> Evidence:
        if self.has_task:
            return Evidence(self.label, "task", self.id)
        return Evidence(self.label, "story", self.story_id)

    @property
    def cancelled(self) -> bool:
        return self.category == StatusCategory.cancelled.value

    @property
    def done(self) -> bool:
        return self.category == StatusCategory.done.value

    @property
    def started(self) -> bool:
        return self.category in (StatusCategory.in_progress.value, StatusCategory.done.value)

    @property
    def built(self) -> bool:
        return self.done or (self.has_pr and self.has_handoff)

    @property
    def reviewed(self) -> bool:
        return self.done or self.review_verdict in _REVIEWED

    # The same, counting only what happened at or after `at` (the feature's latest reopen).
    def started_since(self, at: datetime) -> bool:
        return self.started and _since(self.status_at, at)

    def done_since(self, at: datetime) -> bool:
        return self.done and _since(self.status_at, at)

    def built_since(self, at: datetime) -> bool:
        return self.done_since(at) or (
            self.has_pr and _since(self.pr_at, at)
            and self.has_handoff and _since(self.handoff_at, at)
        )

    def reviewed_since(self, at: datetime) -> bool:
        return self.done_since(at) or (
            self.review_verdict in _REVIEWED and _since(self.review_at, at))


def _since(happened: datetime | None, at: datetime) -> bool:
    return happened is not None and happened >= at


@dataclass
class OutcomeInput:
    id: int
    statement: str
    target_date: date | None = None
    check_at: date | None = None  # when to measure the bet — the date a session may set


@dataclass
class RetroInput:
    id: int
    title: str
    created_at: datetime


@dataclass
class FeatureInputs:
    key: str
    title: str
    stage: str
    state: str
    stage_entered_at: datetime
    owner_engineer_id: int | None = None
    owner_name: str | None = None
    idea: str | None = None
    for_whom: str | None = None
    outcome: OutcomeInput | None = None
    no_outcome: bool = False
    epic_key: str | None = None
    docs: list[DocInput] = field(default_factory=list)
    specs: list[SpecInput] = field(default_factory=list)
    decisions: list[DecisionInput] = field(default_factory=list)
    plans: list[PlanInput] = field(default_factory=list)
    stories: list[StoryInput] = field(default_factory=list)
    deploys: list[datetime] = field(default_factory=list)  # the project's deploy events
    retros: list[RetroInput] = field(default_factory=list)  # the project's retrospectives
    release_entered_at: datetime | None = None  # the last time it entered release
    # The latest reopen: canopy's following counts only what happened since (§16.3).
    reopened_at: datetime | None = None
    # The spans it was paused in its current stage (the last open while it is paused): not
    # time in the stage.
    pauses: list[tuple[datetime, datetime | None]] = field(default_factory=list)
    connected: bool = False
    efforts: dict[str, str] = field(default_factory=dict)  # the effective effort per stage
    # Connected: the feature's tasks whose effective profile goes below its floor.
    profile_violations: list[str] | None = None
    verify_on: list[str] | None = None  # connected: where its verify runs

    @property
    def live_tasks(self) -> list[StoryInput]:
        """The feature's tasks that are not cancelled."""
        return [s for s in self.stories if not s.cancelled]

    @property
    def spec_stories(self) -> list[SpecStoryInput]:
        return [story for spec in self.live_specs for story in spec.stories]

    @property
    def has_stories(self) -> bool:
        return bool(self.spec_stories)

    @property
    def live_stories(self) -> list[StoryInput]:
        """What the checks and canopy's following count as the stories: each spec story through
        its task (a story with no task yet stands in, started nothing; a story whose task was
        cancelled drops out, as a cancelled task does), or the live tasks where the feature's
        specs have no stories."""
        if not self.has_stories:
            return self.live_tasks
        by_id = {s.id: s for s in self.stories}
        units: list[StoryInput] = []
        for story in self.spec_stories:
            task = by_id.get(story.task_id) if story.task_id is not None else None
            if task is None:
                units.append(StoryInput(id=0, key=None, name=story.title, story_ref=story.ref,
                                        story_id=story.id))
            elif not task.cancelled:
                units.append(replace(task, story_ref=story.ref, story_id=story.id))
        return units

    @property
    def story_noun(self) -> str:
        return "story" if self.has_stories else "task"

    @property
    def criteria(self) -> list[CriterionInput]:
        return [c for spec in self.live_specs for c in spec.criteria]

    @property
    def live_specs(self) -> list[SpecInput]:
        return [s for s in self.specs if s.status != SpecStatus.archived.value]

    @property
    def stage_index_or_none(self) -> int | None:
        return STAGES.index(self.stage) if self.stage in STAGES else None


# --------------------------------------------------------------------------- #
# Results
# --------------------------------------------------------------------------- #


@dataclass
class Evidence:
    label: str
    kind: str  # doc | spec | decision | plan | task | outcome | retro | deploy | person
    id: int | None = None


@dataclass
class CheckResult:
    key: str
    stage: str
    cls: str
    label: str
    status: str
    detail: str
    todo: str
    effort: str
    evidence: list[Evidence] = field(default_factory=list)
    asked: bool = True  # an approval is not asked at light
    blocks: bool = False  # failing, and its effort makes it block
    waivable: bool = True  # a waiver (or, for an approval at medium, a "go on") clears it
    people_only: bool = False  # waiving it is a person's call

    def snapshot(self) -> dict[str, object]:
        """The check as a stage event keeps it."""
        return {"key": self.key, "stage": self.stage, "class": self.cls,
                "status": self.status, "effort": self.effort, "asked": self.asked,
                "blocks": self.blocks, "detail": self.detail}


def effort_of(inputs: FeatureInputs, stage: str) -> str:
    effort = inputs.efforts.get(stage) or DEFAULT_EFFORT
    return effort if effort in EFFORTS else DEFAULT_EFFORT


def _docs(inputs: FeatureInputs, stage: str, *, exclude_kinds: Iterable[str] = ()
          ) -> list[DocInput]:
    skip = set(exclude_kinds)
    return [d for d in inputs.docs if d.stage == stage and d.kind not in skip]


def _doc_evidence(docs: Sequence[DocInput]) -> list[Evidence]:
    return [Evidence(d.title, "doc", d.id) for d in docs]


def _count(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _names(stories: Sequence[StoryInput], limit: int = 5) -> str:
    labels = [s.label for s in stories[:limit]]
    more = len(stories) - len(labels)
    return ", ".join(labels) + (f" and {more} more" if more > 0 else "")


def _not_done(stories: Sequence[StoryInput], limit: int = 5) -> str:
    """Each story not done, with where its task is ("S-1 (CAN-2) in Sign-off"), or that it has
    no task yet. Pure."""
    def words(story: StoryInput) -> str:
        if not story.has_task:
            return f"{story.label} with no task yet"
        return f"{story.label} in {story.status}" if story.status else story.label

    shown = [words(s) for s in stories[:limit]]
    more = len(stories) - len(shown)
    return ", ".join(shown) + (f" and {more} more" if more > 0 else "")


def _check(inputs: FeatureInputs, key: str) -> tuple[str, str, list[Evidence]]:
    """(status, detail, evidence) of one check."""
    ok, no, na = CheckStatus.passed.value, CheckStatus.failed.value, CheckStatus.na.value
    stories = inputs.live_stories  # the spec stories, or the tasks where there are none
    tasks = inputs.live_tasks
    if key == "owner_set":
        if inputs.owner_engineer_id is None:
            return no, "No owner yet.", []
        name = inputs.owner_name or f"engineer {inputs.owner_engineer_id}"
        return ok, f"Owned by {name}.", [Evidence(name, "person", inputs.owner_engineer_id)]
    if key == "problem_stated":
        if not (inputs.idea or "").strip():
            return no, "The problem is not stated yet.", []
        whom = " and who has it" if (inputs.for_whom or "").strip() else ""
        return ok, f"The problem{whom} is stated.", []
    if key == "outcome_named":
        if inputs.outcome is not None:
            return ok, f"Serves: {inputs.outcome.statement}", [
                Evidence(inputs.outcome.statement, "outcome", inputs.outcome.id)]
        if inputs.no_outcome:
            return ok, "The owner said it serves no outcome.", []
        return no, "No outcome linked, and none said.", []
    if key in ("prd_registered", "prd_approved", "design_registered", "design_approved"):
        doc_stage = DocStage.define.value if key.startswith("prd") else DocStage.design.value
        what = "requirements document" if key.startswith("prd") else "design document"
        docs = _docs(inputs, doc_stage)
        if not docs:
            return no, f"No {what} is linked to the feature.", []
        if key.endswith("registered"):
            return ok, f"{_count(len(docs), what)} linked.", _doc_evidence(docs)
        approved = [d for d in docs if d.review_status == DocReviewStatus.approved.value]
        if approved:
            return ok, f"Approved: {approved[0].title}.", _doc_evidence(approved)
        asked = [d for d in docs if d.review_status == DocReviewStatus.in_review.value]
        if asked:
            return no, f"{asked[0].title} waits for approval.", _doc_evidence(asked)
        return no, f"No {what} approved, and none is in review.", _doc_evidence(docs)
    if key == "stories_have_criteria":
        specs = inputs.live_specs
        if not specs:
            return no, "No spec is linked to the feature.", []
        evidence = [Evidence(s.title, "spec", s.id) for s in specs]
        bare = [s for s in specs if not s.stories and not s.criteria]
        if bare:
            return no, f"{bare[0].title} has no acceptance criteria.", evidence
        # A spec with stories: each story has a criterion of its own (feature-wide ones are
        # the feature's, not a story's).
        bare_stories = [
            story for spec in specs for story in spec.stories
            if not any(c.story_id == story.id for c in spec.criteria)
        ]
        if bare_stories:
            names = ", ".join(st.ref for st in bare_stories[:5])
            verb = "has" if len(bare_stories) == 1 else "have"
            return no, f"{names} {verb} no acceptance criteria.", evidence + [
                Evidence(st.ref, "story", st.id) for st in bare_stories]
        over = f" over {_count(len(inputs.spec_stories), 'story', 'stories')}" if (
            inputs.has_stories) else ""
        return ok, f"{_count(len(inputs.criteria), 'criterion', 'criteria')}{over}.", evidence
    if key == "criteria_verifiable":
        criteria = inputs.criteria
        if not criteria:
            return na, "No criteria yet.", []
        vague = [c for c in criteria if not (c.verification or "").strip()]
        if vague:
            return no, f"{_count(len(vague), 'criterion', 'criteria')} without a way to " \
                       "verify.", []
        return ok, "Each criterion says how it is verified.", []
    if key == "spec_approved":
        specs = inputs.live_specs
        if not specs:
            return no, "No spec is linked to the feature.", []
        draft = [s for s in specs if s.status not in _SPEC_APPROVED]
        evidence = [Evidence(s.title, "spec", s.id) for s in specs]
        if draft:
            return no, f"{draft[0].title} is {draft[0].status}.", evidence
        return ok, "The spec is approved.", evidence
    if key == "criteria_mapped":
        criteria = inputs.criteria
        if not criteria:
            return na, "No criteria yet.", []
        unmapped = [c for c in criteria if not (c.design_ref or "").strip()]
        if unmapped:
            names = ", ".join(c.label for c in unmapped[:5])
            more = f" and {len(unmapped) - 5} more" if len(unmapped) > 5 else ""
            return no, f"{len(criteria) - len(unmapped)} of {len(criteria)} criteria map to the " \
                       f"design; not yet {names}{more}.", []
        return ok, f"Each of the {_count(len(criteria), 'criterion', 'criteria')} maps to the " \
                   "design.", []
    if key == "components_known":
        components = {c for d in inputs.decisions for c in d.component_ids} | {
            c for s in tasks for c in s.component_ids}
        if not components:
            return no, "No component is named on its decisions or its tasks.", []
        return ok, f"{_count(len(components), 'component')} named.", []
    if key == "one_way_decisions_accepted":
        doors = [d for d in inputs.decisions if d.reversibility == Reversibility.one_way.value]
        open_doors = [d for d in doors if d.status not in _SETTLED]
        evidence = [Evidence(f"ADR-{d.number:04d} {d.title}", "decision", d.id)
                    for d in open_doors or doors]
        if open_doors:
            return no, f"ADR-{open_doors[0].number:04d} is {open_doors[0].status}.", evidence
        if not doors:
            return ok, "No one-way decisions.", []
        return ok, f"{_count(len(doors), 'one-way decision')} settled.", evidence
    if key == "plan_finalised":
        synced = [p for p in inputs.plans if p.status == "synced"]
        if synced:
            return ok, f"Finalised: {synced[0].title}.", [
                Evidence(p.title, "plan", p.id) for p in synced]
        if inputs.epic_key and tasks:
            return ok, f"The epic {inputs.epic_key} holds its tasks.", []
        drafts = [p for p in inputs.plans if p.status == "draft"]
        if drafts:
            return no, f"{drafts[0].title} is still a draft.", [
                Evidence(p.title, "plan", p.id) for p in drafts]
        return no, "No plan yet.", []
    if key == "stories_have_tasks":
        if inputs.has_stories:
            if not stories:
                return na, "Every story's task was cancelled.", []
            missing = [s for s in stories if not s.has_task]
            if missing:
                verb = "has" if len(missing) == 1 else "have"
                return no, f"{_names(missing)} {verb} no task yet.", [
                    s.evidence() for s in missing]
            return ok, f"Each of the {_count(len(stories), 'story', 'stories')} has its task.", []
        if not stories:
            return no, "No tasks yet.", []
        return ok, f"{_count(len(stories), 'task')}.", []
    if key == "profiles_resolve":
        if not inputs.connected or inputs.profile_violations is None:
            return na, "Profiles apply when the learning suite is connected.", []
        if not tasks:
            return na, "No tasks yet.", []
        if inputs.profile_violations:
            return no, "Below the floor: " + ", ".join(inputs.profile_violations[:5]) + ".", []
        return ok, "Every task's profile resolves.", []
    if key in ("stories_built", "stories_reviewed"):
        if not stories:
            return no, f"No {'stories' if inputs.has_stories else 'tasks'} yet.", []
        built = key == "stories_built"
        left = [s for s in stories if not (s.built if built else s.reviewed)]
        verb = "built" if built else "reviewed"
        if left:
            return no, f"{len(stories) - len(left)} of {len(stories)} {verb}; waiting on " \
                       f"{_names(left)}.", [s.evidence() for s in left]
        return ok, f"All {len(stories)} {verb}.", []
    if key == "qa_reported":
        docs = _docs(inputs, DocStage.verify.value)
        reported = [s for s in tasks if s.has_qa_report]
        if docs or reported:
            return ok, "QA has reported.", _doc_evidence(docs) + [
                Evidence(s.label, "task", s.id) for s in reported]
        return no, "No QA report and no validation report yet.", []
    if key == "criteria_met":
        criteria = inputs.criteria
        if not criteria:
            return na, "No criteria to meet.", []
        settled = (CriterionStatus.met.value, CriterionStatus.waived.value)
        unsettled = [c for c in criteria if c.status not in settled]
        if unsettled:
            return no, f"{len(criteria) - len(unsettled)} of {len(criteria)} met or waived.", []
        return ok, f"All {len(criteria)} met or waived.", []
    if key == "qa_signed_off":
        docs = _docs(inputs, DocStage.verify.value)
        approved = [d for d in docs if d.review_status == DocReviewStatus.approved.value]
        signed = [s for s in tasks if s.signoff_approved]
        if approved or signed:
            return ok, "Signed off.", _doc_evidence(approved) + [
                Evidence(s.label, "task", s.id) for s in signed]
        asked = [d for d in docs if d.review_status == DocReviewStatus.in_review.value]
        if asked or any(s.signoff_open_since for s in tasks):
            return no, "The sign-off waits on a person.", _doc_evidence(asked)
        return no, "Not signed off, and no sign-off is asked yet.", []
    if key == "stories_done":
        # The M4 trials' finding 2: a feature went through release and closed while its story's
        # task waited short of done. A record, so it acts by effort (shown, blocking at heavy).
        if not stories:
            return no, f"No {'stories' if inputs.has_stories else 'tasks'} yet.", []
        left = [s for s in stories if not s.done]
        if left:
            return no, (f"{len(stories) - len(left)} of {len(stories)} done; not done: "
                        f"{_not_done(left)}."), [s.evidence() for s in left]
        return ok, f"All {len(stories)} done.", []
    if key == "deployed":
        merges = [s.merged_at for s in tasks if s.merged_at is not None]
        since = max(merges) if merges else (inputs.release_entered_at or inputs.stage_entered_at)
        after = [d for d in inputs.deploys if d >= since]
        if after:
            return ok, f"Deployed on {max(after).date().isoformat()}.", [
                Evidence(f"deploy {max(after).date().isoformat()}", "deploy")]
        what = "the stories' merges" if merges else "it entered release"
        return no, f"No deploy since {what}.", []
    if key == "release_notes":
        docs = _docs(inputs, DocStage.release.value, exclude_kinds=("runbook",))
        if docs:
            return ok, f"{docs[0].title}.", _doc_evidence(docs)
        return no, "No release notes linked.", []
    if key == "rollback_written":
        if effort_of(inputs, LifecycleStage.release.value) != "heavy":
            return na, "Asked at heavy only.", []
        runbooks = [d for d in inputs.docs if d.kind == "runbook"]
        if runbooks:
            return ok, f"{runbooks[0].title}.", _doc_evidence(runbooks)
        return no, "No runbook linked.", []
    if key == "feature_record":
        docs = [d for d in inputs.docs if d.kind == "feature_record" or (
            d.stage == DocStage.learn.value and d.expected)]
        if docs:
            return ok, f"{docs[0].title}.", _doc_evidence(docs)
        return no, "No feature record linked.", []
    if key == "retro_done":
        since = inputs.release_entered_at or inputs.stage_entered_at
        held = [r for r in inputs.retros if r.created_at >= since]
        if held:
            return ok, f"{held[0].title}.", [Evidence(r.title, "retro", r.id) for r in held]
        return no, "No retrospective of the project since it was released.", []
    if key == "outcome_check_set":
        if inputs.outcome is None:
            if inputs.no_outcome:
                return na, "It serves no outcome.", []
            return no, "No outcome linked.", []
        read_on = inputs.outcome.check_at or inputs.outcome.target_date
        if read_on is None:
            return no, "The outcome has no check date or target date.", [
                Evidence(inputs.outcome.statement, "outcome", inputs.outcome.id)]
        return ok, f"Read it on {read_on.isoformat()}.", [
            Evidence(inputs.outcome.statement, "outcome", inputs.outcome.id)]
    raise KeyError(key)


def _result(inputs: FeatureInputs, check: CheckDef) -> CheckResult:
    status, detail, evidence = _check(inputs, check.key)
    effort = effort_of(inputs, check.stage)
    failing = status == CheckStatus.failed.value
    todo = check.todo
    needs = APPROVAL_NEEDS.get(check.key)
    if failing and needs is not None and _check(inputs, needs)[0] == CheckStatus.failed.value:
        todo = f"{CHECKS_BY_KEY[needs].todo.rstrip('.')}, then {todo[0].lower()}{todo[1:]}"
    result = CheckResult(
        key=check.key, stage=check.stage, cls=check.cls, label=check.label, status=status,
        detail=detail, todo=todo, effort=effort, evidence=evidence,
    )
    if check.cls == CheckClass.record:
        result.blocks = failing and effort == "heavy"
        result.people_only = result.blocks
    elif check.cls == CheckClass.approval:
        result.asked = effort != "light"
        result.blocks = failing and result.asked
        result.waivable = effort == "medium"  # a "go on" (or a waiver) at medium only
    else:  # a door
        result.blocks = failing
        result.waivable = False
    return result


def evaluate(inputs: FeatureInputs, stage: str | None = None) -> list[CheckResult]:
    """The exit checks of `stage` (the feature's current stage by default)."""
    return [_result(inputs, check) for check in CHECKS_BY_STAGE[stage or inputs.stage]]


def evaluate_all(inputs: FeatureInputs) -> dict[str, list[CheckResult]]:
    return {stage: evaluate(inputs, stage) for stage in STAGES}


# --------------------------------------------------------------------------- #
# Moving forward
# --------------------------------------------------------------------------- #


def stage_index(stage: str) -> int:
    return STAGES.index(stage)


def next_stage(stage: str) -> str | None:
    index = stage_index(stage)
    return STAGES[index + 1] if index + 1 < len(STAGES) else None


@dataclass
class Waiver:
    check: str
    stage: str
    reason: str
    kind: str = "waiver"  # waiver | go_on
    people_only: bool = False

    def snapshot(self, by_user_id: int | None) -> dict[str, object]:
        return {"check": self.check, "stage": self.stage, "reason": self.reason,
                "kind": self.kind, "by_user_id": by_user_id}


@dataclass
class Assessment:
    """What an advance to `target` meets: the checks of the current stage and of each stage it
    skips, what blocks, and the waivers it records."""

    target: str
    checks: list[CheckResult]
    blocking: list[CheckResult] = field(default_factory=list)
    waivers: list[Waiver] = field(default_factory=list)
    unused_waivers: list[str] = field(default_factory=list)  # named, yet nothing to waive

    @property
    def ok(self) -> bool:
        return not self.blocking

    @property
    def people_only(self) -> list[Waiver]:
        return [w for w in self.waivers if w.people_only]


class AdvanceError(ValueError):
    """The request itself is wrong (a target that is not ahead, a check that is not there)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def assess(
    inputs: FeatureInputs,
    target: str | None = None,
    *,
    waivers: dict[str, str] | None = None,
    go_on: bool = False,
) -> Assessment:
    """Assess an advance from the feature's stage to `target` (the next stage by default).

    The current stage's failing checks act by their class and effort; each skipped stage's
    failing checks must be waived with a reason, whatever their effort (a door never, an
    approval at heavy never: it must be given). `go_on` answers an approval at medium. Raises
    AdvanceError for a target that is not ahead or a waiver of a check the move does not meet.
    """
    waivers = dict((waivers or {}).items())
    current = inputs.stage
    goal = target or next_stage(current)
    if goal is None:
        raise AdvanceError("invalid_target", "learn is the last stage: close the feature")
    if goal not in STAGES:
        raise AdvanceError("invalid_target", f"{goal!r} is not a stage")
    if stage_index(goal) <= stage_index(current):
        raise AdvanceError("invalid_target",
                           f"{goal} is not ahead of {current}: reopen the feature to go back")
    passing = STAGES[stage_index(current):stage_index(goal)]
    known = {c.key for stage in passing for c in CHECKS_BY_STAGE[stage]}
    unknown = sorted(set(waivers) - known)
    if unknown:
        raise AdvanceError(
            "invalid_waiver",
            f"{', '.join(unknown)}: not a check of the stages this move passes "
            f"({', '.join(passing)})",
        )
    for key, reason in waivers.items():
        if not (reason or "").strip():
            raise AdvanceError("reason_required", f"Waiving {key} needs a reason")

    assessment = Assessment(target=goal, checks=[])
    used: set[str] = set()
    for stage in passing:
        skipped = stage != current
        for result in evaluate(inputs, stage):
            assessment.checks.append(result)
            if result.status != CheckStatus.failed.value:
                continue
            if result.cls == CheckClass.approval and not result.asked:
                continue  # light: not asked, noted as such in the event
            waived = result.key in waivers
            if result.cls == CheckClass.door:
                assessment.blocking.append(result)
                continue
            if result.cls == CheckClass.approval:
                if result.effort == "heavy":
                    assessment.blocking.append(result)
                    continue
                if go_on or waived:
                    used.add(result.key)
                    reason = waivers.get(result.key) or "go on"
                    assessment.waivers.append(Waiver(
                        result.key, stage, reason, "waiver" if waived else "go_on"))
                    continue
                assessment.blocking.append(result)
                continue
            # a record
            if waived:
                used.add(result.key)
                assessment.waivers.append(Waiver(result.key, stage, waivers[result.key],
                                                 people_only=result.blocks))
            elif skipped or result.blocks:
                assessment.blocking.append(result)
    assessment.unused_waivers = sorted(set(waivers) - used)
    return assessment


@dataclass
class StoryProgress:
    total: int
    started: int
    built: int
    reviewed: int
    done: int


def story_progress(inputs: FeatureInputs, since: datetime | None = None) -> StoryProgress:
    """How far the live stories are; with `since`, counting only what happened at or after it."""
    stories = inputs.live_stories
    if since is None:
        return StoryProgress(
            total=len(stories),
            started=sum(1 for s in stories if s.started),
            built=sum(1 for s in stories if s.built),
            reviewed=sum(1 for s in stories if s.reviewed),
            done=sum(1 for s in stories if s.done),
        )
    return StoryProgress(
        total=len(stories),
        started=sum(1 for s in stories if s.started_since(since)),
        built=sum(1 for s in stories if s.built_since(since)),
        reviewed=sum(1 for s in stories if s.reviewed_since(since)),
        done=sum(1 for s in stories if s.done_since(since)),
    )


def following_progress(inputs: FeatureInputs) -> StoryProgress:
    """What canopy's following reads: after a person reopened the feature, only the evidence
    since the latest reopen counts (a start, a pull request with a hand-off, a done status, a
    review), so the stories' old facts never undo the reopen (§16.3)."""
    return story_progress(inputs, inputs.reopened_at)


def follow_target(inputs: FeatureInputs) -> str | None:
    """Where canopy moves an active feature by itself, following its stories (§4.4): plan to
    build when the first story starts, build to review when every story is built, review to
    verify when every story is reviewed. None when it stays. After a reopen, only what happened
    since counts (`following_progress`)."""
    if inputs.state != FeatureState.active.value or inputs.stage not in FOLLOWS_STORIES:
        return None
    progress = following_progress(inputs)
    if progress.total == 0:
        return None
    if inputs.stage == LifecycleStage.plan.value and progress.started > 0:
        return LifecycleStage.build.value
    if inputs.stage == LifecycleStage.build.value and progress.built == progress.total:
        return LifecycleStage.review.value
    if inputs.stage == LifecycleStage.review.value and progress.reviewed == progress.total:
        return LifecycleStage.verify.value
    return None


@dataclass
class Behind:
    task_id: int | None  # None: a story with no task yet
    label: str
    where: str  # build | review: where the story went back to


def behind(inputs: FeatureInputs) -> list[Behind]:
    """Stories behind the feature (§4.4): a story that verify sent back does not move the
    feature, so the cockpit says "verify, with S-2 back in build"."""
    if inputs.stage_index_or_none is None:
        return []
    out: list[Behind] = []
    past_build = inputs.stage_index_or_none > stage_index(LifecycleStage.build.value)
    past_review = inputs.stage_index_or_none > stage_index(LifecycleStage.review.value)
    for story in inputs.live_stories:
        task_id = story.id if story.has_task else None
        if past_build and not story.built:
            out.append(Behind(task_id, story.label, LifecycleStage.build.value))
        elif past_review and not story.reviewed:
            out.append(Behind(task_id, story.label, LifecycleStage.review.value))
    return out


# --------------------------------------------------------------------------- #
# Waiting on a person, and the next step
# --------------------------------------------------------------------------- #


@dataclass
class Wait:
    check: str
    since: datetime
    what: str  # "The PRD 'Refund export' waits for approval"
    doc_id: int | None = None  # the document to approve
    task_id: int | None = None  # the task whose sign-off gate is open


def waits(inputs: FeatureInputs, results: Sequence[CheckResult] | None = None) -> list[Wait]:
    """What the feature's current stage waits on a person for: an approval asked (a document
    in review, a sign-off gate open) and a one-way decision not settled. Oldest first."""
    if inputs.state != FeatureState.active.value:
        return []
    out: list[Wait] = []
    for result in results if results is not None else evaluate(inputs):
        if result.status != CheckStatus.failed.value or not result.asked:
            continue
        if result.cls == CheckClass.approval:
            stage = DOC_STAGE[result.stage]
            asked = [d for d in inputs.docs if d.stage == stage
                     and d.review_status == DocReviewStatus.in_review.value]
            for doc in asked:
                out.append(Wait(result.key, max(doc.asked_at or inputs.stage_entered_at,
                                                inputs.stage_entered_at),
                                f"{doc.title} waits for approval", doc_id=doc.id))
            if result.key == "qa_signed_off":
                for story in inputs.live_tasks:
                    if story.signoff_open_since is not None:
                        out.append(Wait(result.key, story.signoff_open_since,
                                        f"The sign-off of {story.label} waits on a person",
                                        task_id=story.id))
        elif result.cls == CheckClass.door:
            for decision in inputs.decisions:
                if decision.reversibility == Reversibility.one_way.value and (
                        decision.status not in _SETTLED):
                    out.append(Wait(result.key, max(decision.updated_at or inputs.stage_entered_at,
                                                    inputs.stage_entered_at),
                                    f"ADR-{decision.number:04d} {decision.title} waits for a "
                                    "person's decision"))
    return sorted(out, key=lambda w: w.since)


@dataclass
class NextStep:
    text: str
    action: str | None  # advance | approve | fix | close | resume | wait | None
    waiting_on: str | None = None  # person | stories | None


def next_step(inputs: FeatureInputs, results: Sequence[CheckResult] | None = None) -> NextStep:
    """The next step, in words a person or a session can act on."""
    if inputs.state == FeatureState.paused.value:
        return NextStep("Paused. Its owner or a planner resumes it.", "resume")
    if inputs.state == FeatureState.closed.value:
        return NextStep("Closed: it was learned from.", None)
    if inputs.state == FeatureState.abandoned.value:
        return NextStep("Abandoned.", None)
    results = list(results) if results is not None else evaluate(inputs)
    pending = waits(inputs, results)
    if pending:
        # canopy's own words: a document's or a decision's title is content, never part of
        # what a session is told to do (the wait itself, `Wait.what`, names it).
        words = WAIT_WORDS.get(pending[0].check, "it waits for a person")
        return NextStep(f"{words[0].upper()}{words[1:]} in canopy.", "approve", "person")
    blocking = [r for r in results if r.blocks]
    follow = inputs.stage in FOLLOWS_STORIES
    progress = following_progress(inputs)
    reopened = inputs.reopened_at is not None
    since, again = (" since it was reopened", " again") if reopened else ("", "")
    if follow and progress.total and not blocking:
        if inputs.stage == LifecycleStage.plan.value and progress.started == 0:
            noun = inputs.story_noun
            plural = "stories" if noun == "story" else "tasks"
            if reopened:
                return NextStep(
                    f"Planned: {_count(progress.total, noun, plural)}, none started since it "
                    "was reopened. It moves to build when one starts.", "wait", "stories")
            return NextStep(
                f"Planned: {_count(progress.total, noun, plural)}. It moves to build when the "
                "first starts.", "wait", "stories")
        if inputs.stage == LifecycleStage.build.value and progress.built < progress.total:
            return NextStep(
                f"Building: {progress.built} of {progress.total} built{since}. It moves to "
                f"review when every story is built{again}.", "wait", "stories")
        if inputs.stage == LifecycleStage.review.value and progress.reviewed < progress.total:
            return NextStep(
                f"In review: {progress.reviewed} of {progress.total} reviewed{since}. It moves "
                f"to verify when every story is reviewed{again}.", "wait", "stories")
    if blocking:
        first = blocking[0]
        if first.cls == CheckClass.approval:
            # Its document not registered yet: the step is to register it (APPROVAL_NEEDS).
            unregistered = APPROVAL_NEEDS.get(first.key) in {
                r.key for r in results if r.status == CheckStatus.failed.value}
            return NextStep(f"{first.todo.rstrip('.')} (its {first.stage} stage runs at "
                            f"{first.effort}).",
                            "fix" if unregistered else "approve")
        if first.cls == CheckClass.door:
            return NextStep(first.todo, "approve", "person")
        return NextStep(f"{first.todo} At heavy it blocks until done, or a person waives it.",
                        "fix")
    if inputs.stage == LifecycleStage.learn.value:
        failing = [r for r in results if r.status == CheckStatus.failed.value]
        if failing:
            return NextStep(f"{failing[0].todo} Then close the feature.", "fix")
        return NextStep("Its checks pass: close the feature.", "close")
    target = next_stage(inputs.stage)
    failing = [r for r in results if r.status == CheckStatus.failed.value and r.asked]
    where = ""
    if (inputs.stage == LifecycleStage.verify.value or target == LifecycleStage.verify.value) and (
            inputs.verify_on):
        where = f" Verify runs on {', '.join(inputs.verify_on)}: open a session there."
    if failing:
        return NextStep(
            f"{failing[0].todo} Or advance to {target}: {_count(len(failing), 'check')} "
            f"failing, recorded.{where}", "advance")
    return NextStep(f"Its checks pass: advance it to {target}.{where}", "advance")


class StepKind(StrEnum):
    approval = "approval"  # a document in review, or a sign-off
    decision = "decision"  # a one-way decision
    plan = "plan"  # a draft plan to finalise
    advance = "advance"  # every check passes: move it on
    close = "close"  # every check of learn passes


@dataclass
class PersonStep:
    """What a feature waits on a person for, `waits` and two more: its plan's finalise, and
    the move once every check passes. Those two are on a person's own list and nowhere else:
    no alert, notice or measure counts them."""

    kind: str
    action: str  # "Approve the requirements"
    words: str  # canopy's own words for a session, as WAIT_WORDS
    since: datetime
    doc_id: int | None = None
    task_id: int | None = None


def person_steps(inputs: FeatureInputs, results: Sequence[CheckResult] | None = None
                 ) -> list[PersonStep]:
    """The steps an active feature waits on a person for, the first to take first. Whose each
    is, the caller works out (`lifecycle_service.steps_for`)."""
    if inputs.state != FeatureState.active.value:
        return []
    results = list(results) if results is not None else evaluate(inputs)
    steps = [
        PersonStep(
            StepKind.decision.value if CHECKS_BY_KEY[w.check].cls == CheckClass.door
            else StepKind.approval.value,
            WAIT_ACTIONS[w.check], WAIT_WORDS[w.check], w.since, w.doc_id, w.task_id)
        for w in waits(inputs, results)
    ]
    failing = [r for r in results if r.status == CheckStatus.failed.value and r.asked]
    if any(r.key == "plan_finalised" for r in failing) and any(
            p.status == "draft" and p.drafts for p in inputs.plans):
        steps.append(PersonStep(StepKind.plan.value, "Finalise the plan",
                                "its plan waits for a person to finalise it",
                                inputs.stage_entered_at))
    # In plan, build and review canopy moves the feature itself, so `next_step` says wait.
    action = next_step(inputs, results).action
    if not failing and action in (StepKind.advance.value, StepKind.close.value):
        target = next_stage(inputs.stage)
        if target is None:
            steps.append(PersonStep(
                StepKind.close.value, "Ready to close",
                f"every check of {inputs.stage} passes, so it can be closed",
                inputs.stage_entered_at))
        else:
            steps.append(PersonStep(
                StepKind.advance.value, f"Ready to move to {target.capitalize()}",
                f"every check of {inputs.stage} passes, so it can move on to {target}",
                inputs.stage_entered_at))
    return steps


# --------------------------------------------------------------------------- #
# Time in a stage (the stalled alert)
# --------------------------------------------------------------------------- #


@dataclass
class StageMove:
    feature_id: int
    at: datetime
    from_stage: str | None
    to_stage: str
    from_state: str | None = None
    to_state: str | None = None


STALL_MIN_FEATURES = 5  # features that must have left a stage before it has a P85


@dataclass
class Stay:
    """One stay of a feature in a stage it left: when it entered and left, and the days it
    spent there less the time it was paused."""

    feature_id: int
    stage: str
    entered: datetime
    left: datetime
    days: float


def stays(moves: Iterable[StageMove]) -> list[Stay]:
    """Every stay a feature ended, oldest first per feature: the days less the time it was
    paused there. A move within a stage (a pause, a resume) does not end the stay; a feature
    reopened while paused starts its new stay paused."""
    paused_value = FeatureState.paused.value
    by_feature: dict[int, list[StageMove]] = {}
    for move in moves:
        by_feature.setdefault(move.feature_id, []).append(move)
    out: list[Stay] = []
    for feature_id, rows in by_feature.items():
        rows.sort(key=lambda m: m.at)
        current: str | None = None
        entered: datetime | None = None
        paused_since: datetime | None = None
        paused = 0.0  # seconds paused in the current stay, pauses that ended
        for move in rows:
            if move.to_stage != current:
                if current is not None and entered is not None:
                    seconds = (move.at - entered).total_seconds() - paused
                    if paused_since is not None:
                        seconds -= (move.at - paused_since).total_seconds()
                    out.append(Stay(feature_id, current, entered, move.at,
                                    max(0.0, seconds / 86400)))
                current, entered, paused = move.to_stage, move.at, 0.0
                if paused_since is not None:
                    paused_since = move.at
            if move.to_state == paused_value:
                if paused_since is None:
                    paused_since = move.at
            elif move.to_state is not None and paused_since is not None:
                paused += (move.at - paused_since).total_seconds()
                paused_since = None
    return out


def stage_durations(moves: Iterable[StageMove]) -> dict[str, list[float]]:
    """Days each feature spent in each stage it left, by stage, less the time it was paused
    there (`stays`)."""
    out: dict[str, list[float]] = {}
    for stay in stays(moves):
        out.setdefault(stay.stage, []).append(stay.days)
    return out


def features_among(rows: Iterable[Stay]) -> int:
    """How many distinct features these stays are of — a stage's minimums count features, not
    stays, so one feature going back and forth is still one."""
    return len({stay.feature_id for stay in rows})


def stall_thresholds(rows: Iterable[Stay]) -> dict[str, float]:
    """The 85th percentile of days per stage, over every stay that left it, where at least
    `STALL_MIN_FEATURES` distinct features left it."""
    by_stage: dict[str, list[Stay]] = {}
    for stay in rows:
        by_stage.setdefault(stay.stage, []).append(stay)
    out: dict[str, float] = {}
    for stage, left in by_stage.items():
        if features_among(left) >= STALL_MIN_FEATURES:
            value = p85([stay.days for stay in left])
            if value is not None:
                out[stage] = value
    return out


def paused_spans(
    moves: Iterable[tuple[datetime, str | None, str | None]], since: datetime
) -> list[tuple[datetime, datetime | None]]:
    """The spans a feature was paused at or after `since`, from its moves in time order (when,
    the state it left, the state it went to); the last is open while it is still paused."""
    spans: list[tuple[datetime, datetime | None]] = []
    start: datetime | None = None
    for at, _left, to_state in moves:
        if to_state == FeatureState.paused.value:
            if start is None:
                start = at
        elif to_state is not None and start is not None:
            spans.append((start, at))
            start = None
    if start is not None:
        spans.append((start, None))
    return [(max(begin, since), end) for begin, end in spans if end is None or end > since]


def days_in_stage(inputs: FeatureInputs, now: datetime) -> float:
    """Days since it entered its stage, less the time it was paused there: a paused feature's
    clock stands still."""
    seconds = (now - inputs.stage_entered_at).total_seconds()
    for begin, end in inputs.pauses:
        start, stop = max(begin, inputs.stage_entered_at), min(end or now, now)
        if stop > start:
            seconds -= (stop - start).total_seconds()
    return max(0.0, seconds / 86400)
