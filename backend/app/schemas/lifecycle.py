"""Shapes of the feature lifecycle's routes — docs/LEARNING_SUITE.md §4 and §11.

A write never carries a feature's `stage` or `state`: those move only through `advance`,
`reopen` and `state`, which `lifecycle_service.record_stage` records
(`tests/test_lifecycle_single_writer.py`)."""

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.lifecycle import FEATURE_TITLE_LIMIT
from app.schemas.entities import CardWaitRead

Size = Literal["xs", "s", "m", "l", "xl"]
StateAction = Literal["pause", "resume", "close", "abandon"]
_IDEA = 8000
_REASON = 2000


class _Fields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    idea: str | None = Field(default=None, max_length=_IDEA)
    for_whom: str | None = Field(default=None, max_length=_IDEA)
    why_now: str | None = Field(default=None, max_length=_IDEA)
    size: Size | None = None
    owner_engineer_id: int | None = None
    outcome_id: int | None = None
    no_outcome: bool | None = None  # "no outcome": said on purpose, which the idea's check accepts
    epic_task_id: int | None = None
    source_kind: str | None = Field(default=None, max_length=32)
    source_label: str | None = Field(default=None, max_length=200)
    source_url: str | None = Field(default=None, max_length=2048)


class FeatureCreate(_Fields):
    """An idea (any contributor who can see the project, a session too). Its owner defaults
    to the caller's engineer record. `client_ref`: a create sent twice makes one feature
    (docs/LEARNING_SUITE.md §5.4)."""

    title: str = Field(min_length=1, max_length=FEATURE_TITLE_LIMIT)
    client_ref: str | None = Field(default=None, max_length=128)
    client_namespace: str | None = Field(default=None, max_length=64)


class FeatureUpdate(_Fields):
    """The idea's fields, the owner, the outcome and the epic: the owner or a planner."""

    title: str | None = Field(default=None, min_length=1, max_length=FEATURE_TITLE_LIMIT)


class WaiverIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    check: str = Field(min_length=1, max_length=64)
    reason: str = Field(min_length=1, max_length=_REASON)


class FeatureAdvance(BaseModel):
    """Forward past the exit checks (§4.4). `target` defaults to the next stage; skipping needs
    each skipped check waived. `go_on` answers an approval at medium (a session may send it
    when its person said so in the chat). Waiving a check that blocks is a person's."""

    model_config = ConfigDict(extra="forbid")

    target: str | None = Field(default=None, max_length=16)
    waive: list[WaiverIn] = Field(default_factory=list, max_length=40)
    go_on: bool = False
    note: str | None = Field(default=None, max_length=_REASON)


class FeatureReopen(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target: str = Field(max_length=16)
    reason: str = Field(min_length=1, max_length=_REASON)


class FeatureStateChange(BaseModel):
    """Pause or resume; close from learn (each failing check waived with a reason); abandon
    (a person, with a reason)."""

    model_config = ConfigDict(extra="forbid")

    action: StateAction
    reason: str | None = Field(default=None, max_length=_REASON)
    waive: list[WaiverIn] = Field(default_factory=list, max_length=40)


# --------------------------------------------------------------------------- #
# Reads
# --------------------------------------------------------------------------- #


class CheckGlance(BaseModel):
    key: str
    label: str
    status: str  # pass | fail | n/a
    cls: str  # record | approval | door
    effort: str
    asked: bool
    blocks: bool


class EvidenceRead(BaseModel):
    label: str
    kind: str
    id: int | None = None


class CheckRead(CheckGlance):
    detail: str
    todo: str
    waivable: bool
    people_only: bool
    evidence: list[EvidenceRead] = []


class WaitRead(BaseModel):
    check: str
    what: str
    since: datetime
    hours: float


class StoryProgressRead(BaseModel):
    total: int
    started: int
    built: int
    reviewed: int
    done: int


class BehindRead(BaseModel):
    task_id: int | None = None  # None: a spec story with no task yet
    label: str
    where: str


class NextStepRead(BaseModel):
    text: str
    action: str | None = None  # advance | approve | fix | close | resume | wait
    waiting_on: str | None = None  # person | stories


class FeatureCard(BaseModel):
    """A feature at a glance: the lifecycle board's card."""

    id: int
    key: str
    number: int
    project_id: int
    project_key: str
    title: str
    size: str | None = None
    stage: str
    state: str
    stage_entered_at: datetime
    days_in_stage: float
    closed_at: datetime | None = None
    created_at: datetime
    owner_engineer_id: int | None = None
    owner_name: str | None = None
    outcome_id: int | None = None
    epic_task_id: int | None = None
    checks: list[CheckGlance] = []
    passing: int = 0
    failing: int = 0
    blocking: int = 0
    waiting: WaitRead | None = None
    stories: StoryProgressRead
    behind: list[BehindRead] = []
    next_step: NextStepRead


class StageColumn(BaseModel):
    stage: str
    label: str


class FeatureBoard(BaseModel):
    project_id: int
    columns: list[StageColumn]
    features: list[FeatureCard]


class StageView(BaseModel):
    stage: str
    index: int
    current: bool
    reached: bool
    effort: str
    checks: list[CheckRead]
    kinds_expected: list[str]
    kinds_present: list[str]


class FeatureOutcomeRead(BaseModel):
    id: int
    statement: str
    target_date: date | None = None
    check_at: date | None = None  # when to measure the bet; the learn check reads it first
    status: str


class FeatureEpicRead(BaseModel):
    id: int
    key: str | None = None
    name: str


class FeatureDocRead(BaseModel):
    id: int
    title: str
    kind: str
    kind_label: str
    stage: str
    url: str
    review_status: str | None = None
    provider: str | None = None


class FeatureCriterionRead(BaseModel):
    id: int
    text: str
    status: str
    verification: str | None = None
    ref: str | None = None  # AC-2.1 (C3)
    story_id: int | None = None  # None: feature-wide
    kind: str = "functional"
    priority: str | None = None  # its own, or its story's
    design_ref: str | None = None


class FeatureStoryRead(BaseModel):
    """A story on the feature's spec (C3), with its task once the plan made one."""

    id: int
    ref: str
    title: str
    priority: str
    task_id: int | None = None
    task_key: str | None = None


class FeatureSpecRead(BaseModel):
    id: int
    title: str
    status: str
    criteria: list[FeatureCriterionRead] = []
    stories: list[FeatureStoryRead] = []


class FeatureDecisionRead(BaseModel):
    id: int
    number: int
    title: str
    status: str
    reversibility: str | None = None


class FeaturePlanRead(BaseModel):
    id: int
    title: str
    status: str


class FeaturePullRequestRead(BaseModel):
    repo: str
    number: int
    state: str
    merged: bool
    url: str | None = None


class FeatureTaskRead(BaseModel):
    id: int
    key: str | None = None
    name: str
    status: str | None = None
    category: str | None = None
    built: bool
    reviewed: bool
    has_handoff: bool
    review_verdict: str | None = None
    has_qa_report: bool
    merged_at: datetime | None = None
    assignee_name: str | None = None
    pull_requests: list[FeaturePullRequestRead] = []
    # Delegated and not claimable yet: what it waits for, and who does it.
    waits: list[CardWaitRead] = []


class FeatureProfileRead(BaseModel):
    """The feature's effective development profile, connected (§3): where each value came
    from, and anything below the floor."""

    model_config = ConfigDict(populate_by_name=True)
    effective: dict[str, Any]
    from_: dict[str, str] = Field(default_factory=dict, alias="from")
    violations: list[dict[str, Any]] = []


class FeatureAbilities(BaseModel):
    """What the caller may do here, for the cockpit's buttons."""

    edit: bool
    advance: bool
    reopen: bool
    pause: bool
    resume: bool
    close: bool
    abandon: bool
    waive: bool
    delete: bool
    # Plans the feature's project: links its specs, decisions and plans, and edits the floors of
    # its profile.
    plan: bool


class FeatureCockpit(FeatureCard):
    """Everything the feature cockpit shows (§4.8)."""

    idea: str | None = None
    for_whom: str | None = None
    why_now: str | None = None
    no_outcome: bool = False
    source_kind: str | None = None
    source_label: str | None = None
    source_url: str | None = None
    project_name: str
    initiative_id: int | None = None
    outcome: FeatureOutcomeRead | None = None
    epic: FeatureEpicRead | None = None
    stages: list[StageView]
    docs: list[FeatureDocRead] = []
    specs: list[FeatureSpecRead] = []
    decisions: list[FeatureDecisionRead] = []
    plans: list[FeaturePlanRead] = []
    tasks: list[FeatureTaskRead] = []
    waits: list[WaitRead] = []
    connected: bool
    profile: FeatureProfileRead | None = None
    verify_on: list[str] | None = None  # connected: where its verify runs, in order
    efforts: dict[str, str]
    can: FeatureAbilities
    existing: bool = False  # a create answered by its client reference


class FeatureEventRead(BaseModel):
    """One move in a feature's history: who made it, why, the checks as they stood and what
    was waived."""

    id: int
    at: datetime
    move: str
    from_stage: str | None = None
    to_stage: str
    from_state: str | None = None
    to_state: str
    actor_kind: str
    actor: str
    reason: str | None = None
    checks: list[dict[str, Any]] = []
    waived: list[dict[str, Any]] = []
    source: str


class FeatureMoveRead(BaseModel):
    """A move's answer: the feature after it, the event, canopy's own moves that followed,
    the failing checks recorded without blocking, and waivers that had nothing to waive."""

    feature: FeatureCockpit
    event: FeatureEventRead
    followed: list[FeatureEventRead] = []
    recorded: list[CheckRead] = []
    unused_waivers: list[str] = []


class ProjectStages(BaseModel):
    project_id: int
    project_key: str
    by_stage: dict[str, int]
    waiting_on_person: int


class LifecycleSummary(BaseModel):
    """A session's orientation (`get_workspace_context`, §10.4): each project's live features
    by stage, and the features that wait on the caller."""

    projects: list[ProjectStages]
    waiting_for_you: list[str]


class MyFeatureRead(BaseModel):
    """A feature that waits on the caller, with the first step that is theirs (My work)."""

    feature_id: int
    key: str
    title: str
    project_id: int
    stage: str
    kind: Literal["approval", "decision", "plan", "advance", "close"]
    action: str  # "Approve the requirements"
    since: datetime


class InitiativeFeatures(BaseModel):
    """The initiative cockpit's strip: its projects' features by stage."""

    initiative_id: int
    columns: list[StageColumn]
    by_stage: dict[str, int]
    waiting_on_person: int
    features: list[FeatureCard]


# --------------------------------------------------------------------------- #
# The measures (§8): team-level, never a person
# --------------------------------------------------------------------------- #


class StageTime(BaseModel):
    """The days features spent in a stage they left in the window (paused time left out)."""

    stage: str
    left: int  # the stays that ended in the window
    features_left: int  # the distinct features those stays were (the percentiles' minimums)
    p50_days: float | None = None
    p85_days: float | None = None
    now: int  # live features in the stage now


class ApprovalWait(BaseModel):
    """Approvals answered in the window, from asked to answered: a document's by the lifecycle
    stage its kind belongs to (`doc_approval`), a gate's by its kind."""

    kind: str
    stage: str | None = None
    answered: int
    median_hours: float | None = None
    p85_hours: float | None = None


class LifecycleWaits(BaseModel):
    by_kind: list[ApprovalWait]
    answered: int
    median_hours: float | None = None  # over every answered wait, from three
    p85_hours: float | None = None  # from five
    open_now: int  # live features waiting on a person now
    oldest_open_hours: float | None = None


class ReopenCount(BaseModel):
    from_stage: str
    to_stage: str
    count: int


class LifecycleRework(BaseModel):
    features_reopened: int
    features_reopened_share: float | None = None
    reopens: list[ReopenCount]
    reviews_failed: int  # review → build
    qa_failed: int  # verify → build
    stories_sent_back: int
    stories_sent_back_share: float | None = None


class WaiverCount(BaseModel):
    check: str
    label: str
    stage: str | None = None
    waived: int
    went_on: int  # gone on past an approval at medium (`go_on`)


class LifecycleWaivers(BaseModel):
    total: int
    by_check: list[WaiverCount]


class StageWeek(BaseModel):
    week_ending: str  # an ISO week's Sunday (UTC); the last is the current week
    partial: bool = False  # the current week, so far
    by_stage: dict[str, int]


class FeatureCounts(BaseModel):
    total: int
    active: int
    paused: int
    closed: int
    abandoned: int


class LifecycleMetrics(BaseModel):
    """How a project's, an initiative's or a team's features moved through the stages:
    time per stage, waits on people, rework, waivers and the stages over time. Team-level only;
    `sufficient` false (with the reason) when the times are thin."""

    scope: Literal["project", "initiative", "team"]
    scope_id: int
    project_ids: list[int]
    weeks: int
    since: datetime
    features: FeatureCounts
    stages: list[StageTime]
    waits: LifecycleWaits
    rework: LifecycleRework
    waivers: LifecycleWaivers
    trend: list[StageWeek]
    sufficient: bool
    reason: str | None = None


# --------------------------------------------------------------------------- #
# A feature's traceability (§8): verdicts computed on each read
# --------------------------------------------------------------------------- #


class TraceTaskRead(BaseModel):
    id: int
    key: str | None = None
    name: str
    status: str | None = None
    done: bool


class TracePrRead(BaseModel):
    repo: str
    number: int
    url: str | None = None
    state: str
    merged: bool


class TraceCaseRead(BaseModel):
    """A QA case's references and result — never its steps, expected or actual text."""

    ref: str | None = None
    criterion_ref: str | None = None
    criterion_id: int | None = None
    result: str


class TraceReviewRead(BaseModel):
    artifact_id: int
    kind: str  # review | qa_report
    revision: int
    verdict: str | None = None
    at: datetime
    checked: int  # what the review says it checked the work against, as a count
    # Only while the learning suite is connected (absent standalone).
    citations: list[str] | None = None
    citations_count: int | None = None
    # A QA report's.
    cases: list[TraceCaseRead] | None = None
    cases_count: int | None = None
    cases_failed: int | None = None


class TraceCriterionRead(BaseModel):
    id: int
    ref: str | None = None
    text: str
    kind: str
    status: str
    evidence_url: str | None = None
    evidence_note: str | None = None  # cut to 280 characters
    evidence_note_cut: bool = False
    case_refs_count: int = 0
    verified_at: datetime | None = None


class TraceStoryRead(BaseModel):
    id: int
    ref: str
    title: str
    priority: str
    spec_id: int
    spec_title: str | None = None
    verdict: Literal["not_started", "failing", "verified", "reviewed", "built", "in_progress"]
    reason: str
    task: TraceTaskRead | None = None
    prs: list[TracePrRead]
    reviews: list[TraceReviewRead]
    qa_reports: list[TraceReviewRead]
    criteria: list[TraceCriterionRead]


class TraceSpecTask(BaseModel):
    """A task of a spec without stories: a unit of the trace, with the spec's criteria (as its
    sign-off reads them) and a verdict by a story's rule."""

    spec_id: int
    spec_title: str | None = None
    verdict: Literal["not_started", "failing", "verified", "reviewed", "built", "in_progress"]
    reason: str
    task: TraceTaskRead
    prs: list[TracePrRead]
    reviews: list[TraceReviewRead]
    qa_reports: list[TraceReviewRead]
    criteria: list[TraceCriterionRead]


class TraceOtherTask(BaseModel):
    task: TraceTaskRead
    prs: list[TracePrRead]
    reviews: list[TraceReviewRead]
    qa_reports: list[TraceReviewRead]


class TraceFitnessRead(BaseModel):
    id: int
    kind: str
    source: str
    target: str
    violated: bool


class TraceCheckRead(BaseModel):
    """A decision check the suite's knowledge index lists: a title and a link, never text."""

    id: int
    ref: str
    title: str
    level: str | None = None
    shown_state: str
    home_url: str | None = None
    personal: bool = False
    shared_by: str | None = None
    yours: bool = False


class TraceDecisionRead(BaseModel):
    adr_id: int
    number: int
    title: str
    status: str
    verdict: str
    reason: str
    tasks: int
    implementing: int
    done: int
    prs: int
    merged: int
    fitness: int
    violated: int
    reviews_checked: int
    cited: int
    open_drift: int
    fitness_rules: list[TraceFitnessRead]
    checks: list[TraceCheckRead] | None = None  # only while the checks are shown


class TraceSpecRead(BaseModel):
    id: int
    title: str
    status: str


class TraceTotals(BaseModel):
    stories: int
    spec_tasks: int
    by_verdict: dict[str, int]  # the stories' and the spec tasks' verdicts
    criteria: int
    met: int
    unmet: int
    open: int
    waived: int
    tasks: int
    prs: int
    merged: int
    reviews: int
    reviews_failed: int
    qa_reports: int
    qa_failed: int
    decisions: int
    decisions_honored: int


class FeatureTrace(BaseModel):
    """From each story to its task, pull requests, reviews, QA reports and criteria; each task
    of a spec without stories as a unit of its own (`spec_tasks`); the feature-wide criteria;
    the tasks no story or such spec owns; the decisions with their fitness rules and
    (connected) decision checks. Verdicts are computed on each read."""

    feature_id: int
    project_id: int
    key: str
    title: str
    stage: str
    state: str
    connected: bool
    checks_shown: bool
    specs: list[TraceSpecRead]
    stories: list[TraceStoryRead]
    spec_tasks: list[TraceSpecTask]
    feature_criteria: list[TraceCriterionRead]
    other_tasks: list[TraceOtherTask]
    decisions: list[TraceDecisionRead]
    totals: TraceTotals
