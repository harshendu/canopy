"""API shapes for stage policies and delivery rules — docs/AGENT_EXECUTION.md §9.1, §10, §13."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

_read = ConfigDict(from_attributes=True)


class StageColumnRead(BaseModel):
    """One column of a workflow with its stage policy (null = none: the built-in default, or
    a column nobody works)."""

    status: str
    category: str
    position: int
    wip_limit: int | None = None
    worked_by: str | None = None
    # What a session working it hands off (agent columns): handoff | review | qa_report.
    hands_off: str | None = None
    source: str = "none"  # policy | default | none
    policy: dict[str, Any] | None = None


class PipelineRead(BaseModel):
    scope: str  # where the columns (and so the policies) come from: project|team|template|default
    inherited: bool
    workflow_id: int | None = None
    team_id: int | None = None  # set when the columns are a team's (edit them there)
    configured: bool  # stored policies apply (False: the built-in default)
    wip_enforcement: str
    roles: list[str] = []
    columns: list[StageColumnRead]
    can_edit: bool = False


class PolicyUpdate(BaseModel):
    """Replace every policy at one scope: column name → policy document (null or absent = the
    column has none). An empty map returns the scope to the built-in default. A document is
    checked by `stage_policy`, so whatever is wrong with it is one 422 `policy_invalid`."""

    policies: dict[str, Any] = {}


class TemplateApplyRequest(BaseModel):
    # The agentic-delivery template (Appendix A), or the story template a feature's stories move
    # through when the learning suite works them (docs/LEARNING_SUITE.md §6.1).
    template: Literal["agentic-delivery", "feature-stories"] = "agentic-delivery"
    dry_run: bool = True
    # Where cards in columns the template doesn't have go — {"Old": "New"}; suggested by the
    # preview, and anything not named falls back to the suggestion.
    move_tasks_to: dict[str, str] = {}
    # A mirrored project only: the tracker's status for a stage of the template, or null for "no
    # status"; a stage left out is matched by canopy. Applying sends the preview's `digest` back.
    statuses: dict[
        Literal["ready", "work", "review", "qa", "signoff", "done", "cancelled"], str | None
    ] = {}
    digest: str | None = Field(default=None, max_length=64)


class TemplateColumnRead(BaseModel):
    name: str
    category: str
    worked_by: str | None = None
    policy: dict[str, Any] | None = None


class TemplateMoveRead(BaseModel):
    from_status: str
    to_status: str
    tasks: int


class StageMatchRead(BaseModel):
    """One of the template's stages and the tracker's status that stands for it."""

    model_config = _read
    slot: str  # ready | work | review | qa | signoff | done | cancelled
    name: str
    worked_by: str | None = None
    status: str | None = None
    matched_by: Literal["name", "category", "person", "none", "unmatched"]
    required: bool = False
    left_out: list[dict[str, Any]] = []  # with no status: its own entry checks, left out


class TemplateProblemRead(BaseModel):
    model_config = _read
    code: str
    message: str
    slot: str | None = None


class DroppedCheckRead(BaseModel):
    model_config = _read
    status: str
    check: str
    slot: str  # the stage without a status that the check needed


class TrackerTemplateRead(BaseModel):
    """The template on a tracker's statuses: policies alone, no column, card or tracker write."""

    tracker: str  # its name, e.g. Jira
    stages: list[StageMatchRead]
    dropped: list[DroppedCheckRead] = []
    replaces: list[str] = []  # statuses whose stored rules the template replaces
    keeps: list[str] = []  # statuses whose stored rules stay
    removes: list[str] = []  # stored rules on statuses the tracker no longer has: they go
    notes: list[str] = []
    problems: list[TemplateProblemRead] = []  # any: it can't be applied yet
    digest: str


class TemplatePreview(BaseModel):
    template: str
    columns: list[TemplateColumnRead]
    current_columns: list[str]
    moves: list[TemplateMoveRead]
    wip_enforcement: str
    applied: bool = False
    pipeline: PipelineRead | None = None
    tracker: TrackerTemplateRead | None = None  # a mirrored project's


# --- Rules -----------------------------------------------------------------------------------


class RuleSelector(BaseModel):
    tags: list[str] = []
    components: list[int] = []
    paths: list[str] = []


class RuleCreate(BaseModel):
    scope_level: Literal["workspace", "team", "project"]
    scope_id: int = 0  # 0 for the workspace
    key: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9][a-z0-9_.-]*$")
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(default="", max_length=800)
    kind: Literal["guidance", "attestation"] = "guidance"
    roles: list[str] = []
    selector: RuleSelector = RuleSelector()
    enforcement: Literal["off", "warn", "block"] = "warn"
    locked: bool = False
    disabled: bool = False
    source_adr_id: int | None = None
    source_url: str | None = Field(default=None, max_length=2000)


class RuleUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    body: str | None = Field(default=None, max_length=800)
    kind: Literal["guidance", "attestation"] | None = None
    roles: list[str] | None = None
    selector: RuleSelector | None = None
    enforcement: Literal["off", "warn", "block"] | None = None
    locked: bool | None = None
    disabled: bool | None = None
    source_adr_id: int | None = None
    source_url: str | None = Field(default=None, max_length=2000)


class RuleRead(BaseModel):
    model_config = _read
    id: int
    scope_level: str
    scope_id: int
    key: str
    title: str
    body: str
    kind: str
    roles: list[str] = []
    selector: dict[str, Any] = {}
    enforcement: str
    locked: bool
    disabled: bool
    source_adr_id: int | None = None
    source_url: str | None = None
    created_at: datetime
    updated_at: datetime


class RuleScopeRead(BaseModel):
    """A scope whose rules apply to a project or team, and whether the caller may edit it."""

    scope_level: str
    scope_id: int
    name: str
    can_edit: bool = False


class EffectiveRuleRead(BaseModel):
    """A rule as it applies to a project: where it came from, what it overrides, the
    enforcement canopy checks (an attestation's, after the stricter-wins merge; `off` for
    guidance, which canopy never checks — `rule.enforcement` keeps the saved value), and
    whether its source decision moved on (a stale rule still applies)."""

    rule: RuleRead
    origin: str
    overrides: list[str] = []
    enforcement: str
    stale: bool = False
    stale_reason: str | None = None
    can_edit: bool = False


# --- Graduated autonomy (Phase 4) ------------------------------------------------------------


class ChangeClassRead(BaseModel):
    """The evidence for one change class (`tag:<tag>`) over the window."""

    change_class: str
    tasks: int
    decided: dict[str, int] = {}  # gate kind → decided
    approval_rate: dict[str, float | None] = {}  # approved as written
    median_decision_hours: dict[str, float | None] = {}
    reviews: int = 0
    first_pass_rate: float | None = None
    rework_tasks: int = 0
    parked: int = 0


class AutonomySuggestionRead(BaseModel):
    action: Literal["pre_approve", "revoke"]
    checkpoint: str
    change_class: str
    reason: str


class AutonomyRead(BaseModel):
    stage: str | None = None  # the column whose checkpoints this tunes
    checkpoints: list[str] = []
    pre_approved: dict[str, list[str]] = {}  # checkpoint → classes
    floor: list[str] = []  # conditions a pre-approval never skips
    weeks: int
    classes: list[ChangeClassRead] = []
    suggestions: list[AutonomySuggestionRead] = []
    can_edit: bool = False


class AutonomyChange(BaseModel):
    checkpoint: Literal["plan", "handoff"] = "plan"
    change_class: str = Field(min_length=5, max_length=80, pattern=r"^tag:[a-z0-9][a-z0-9_.-]*$")
    action: Literal["add", "remove"]


class RuleSuggestionExample(BaseModel):
    source: str  # gate (a person's request-changes note) | review (a reviewer's finding)
    source_id: int
    task_key: str | None = None
    text: str  # content: someone's words, shown as evidence


class RuleSuggestionRead(BaseModel):
    """A theme that keeps coming back in review — a candidate rule (Phase 4). Stage it as a
    `rule` proposal item for a person to accept."""

    key: str
    words: list[str]
    count: int
    tasks: list[str]
    examples: list[RuleSuggestionExample]
    # Connected to the learning suite: `code` (a proposal for one of the suite's knowledge
    # packs, curated in the suite) or `process` (stage it as a delivery rule); null standalone
    # (docs/LEARNING_SUITE.md §7).
    kind: Literal["code", "process"] | None = None
    # The files its reviewers' findings name, each once, the most common first (at most 10, each
    # at most 500 characters): the learning suite files a code theme in the knowledge pack of its
    # most common file (§18, ask 12). Standalone too; [] when no finding names a file.
    paths: list[str] = Field(default_factory=list)
