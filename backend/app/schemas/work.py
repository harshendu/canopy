"""API shapes for agent execution — docs/AGENT_EXECUTION.md §13."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.entities import TaskRead

_read = ConfigDict(from_attributes=True)


class AgentInfoIn(BaseModel):
    label: str | None = Field(default=None, max_length=120)
    runner: Literal["interactive", "loop", "headless", "cloud", "sdk", "action"] | None = None
    session_ref: str | None = Field(default=None, max_length=2000)


class ClaimRequest(BaseModel):
    role: str = Field(min_length=1, max_length=32)
    task_id: int | None = None
    project_id: int | None = None
    team_id: int | None = None
    repo: str | None = None
    agent: AgentInfoIn | None = None
    wait_s: int = Field(default=0, ge=0, le=25)


class ClaimRead(BaseModel):
    model_config = _read
    id: int
    task_id: int
    role: str
    stage: str
    attempt: int  # the nth claim on the task, across its columns
    # Its attempt at its column ("attempt 1 at Verify"): the task's claims at this column up to
    # and including this one, computed per read (`work_queue.column_attempts`), never stored.
    column_attempt: int = 1
    state: str
    outcome: str | None = None
    end_reason: str | None = None
    user_id: int
    agent_token_id: int | None = None
    agent_label: str | None = None
    runner: str | None = None
    session_ref: str | None = None
    # Every other session that worked under the claim (docs/LEARNING_SUITE.md §6.2).
    session_refs: list[str] | None = None
    claimed_at: datetime
    heartbeat_at: datetime
    lease_minutes: int
    lease_expires_at: datetime
    finished_at: datetime | None = None
    progress_note: str | None = None
    branch: str | None = None
    pr_url: str | None = None
    usage: dict[str, Any] | None = None
    # The profile the claim was made under (docs/LEARNING_SUITE.md §6.6): shown only while the
    # learning suite is connected.
    profile: dict[str, Any] | None = None
    # The holder's name: never an email address, `user <id>` when the account has none.
    holder_name: str | None = None


class ClaimResponse(BaseModel):
    claim: ClaimRead | None = None
    brief: dict[str, Any] | None = None
    retry_after_s: int | None = None
    reasons: dict[str, int] = {}
    # A mirrored task (§17): the move to make in its tracker — canopy never writes its status.
    tracker_transition: dict[str, Any] | None = None


class PlanStep(BaseModel):
    content: str = Field(min_length=1, max_length=300)
    status: Literal["pending", "in_progress", "completed", "canceled"] = "pending"


class HeartbeatRequest(BaseModel):
    note: str | None = Field(default=None, max_length=2000)
    steps: list[PlanStep] | None = None
    branch: str | None = Field(default=None, max_length=255)
    pr_url: str | None = Field(default=None, max_length=2000)
    # The session acting under the claim (docs/LEARNING_SUITE.md §6.2): canopy keeps it with the
    # claim's sessions, so `distinct_actor` by session counts it as the claim's role.
    session_ref: str | None = Field(default=None, max_length=2000)


class HeartbeatResponse(BaseModel):
    directive: Literal["continue", "stop"]
    reason: str | None = None
    lease_expires_at: datetime | None = None
    heartbeat_interval_s: int


class PlanData(BaseModel):
    """The structured fields of a plan (§8). Everything is optional except what the session
    can always say: its approach."""

    approach: str = Field(min_length=1, max_length=4000)
    steps: list[PlanStep] = []
    affected_paths: list[str] = []
    affected_component_ids: list[int] = []
    change_classes: list[
        Literal["schema_migration", "public_api", "security_boundary", "data_deletion",
                "infrastructure", "dependency_upgrade"]
    ] = []
    risks: list[str] = []
    test_plan: str | None = None
    out_of_scope: str | None = None
    open_questions: list[str] = []
    confidence: Literal["high", "medium", "low"] = "medium"
    criteria_map: dict[str, str] = {}
    # The learning suite's (docs/LEARNING_SUITE.md §6.3): kept only while it is connected.
    provenance: dict[str, Any] | None = None
    citations: list[str] | None = None


class ArtifactCreate(BaseModel):
    kind: Literal["plan", "note"]
    title: str | None = Field(default=None, max_length=200)
    body: str = Field(default="", max_length=20000)
    data: dict[str, Any] = {}
    # The session acting under the claim (docs/LEARNING_SUITE.md §6.2): canopy keeps it with the
    # claim's sessions, so `distinct_actor` by session counts it as the claim's role.
    session_ref: str | None = Field(default=None, max_length=2000)


class DistinctnessRead(BaseModel):
    """How distinct a review's or a QA report's session was from those of every hand-off before
    it, the weakest of them (docs/LEARNING_SUITE.md §6.2): a different person, a different token,
    the same person in a separate session, or the same. `handoff_id` is the latest one's."""

    level: Literal["person", "token", "session", "same"]
    label: str
    compared_with: str = "handoff"
    handoff_id: int | None = None
    role: str | None = None  # the role that built it (the latest hand-off's claim)
    kind: str | None = None  # on a gate: the artifact's kind (review | qa_report)
    artifact_id: int | None = None  # on a gate: the artifact compared


class ArtifactRead(BaseModel):
    model_config = _read
    id: int
    task_id: int
    kind: str
    revision: int
    title: str | None = None
    body: str
    data: dict[str, Any] = {}
    verdict: str | None = None
    head_sha: str | None = None
    author_kind: str
    author_user_id: int | None = None
    work_claim_id: int | None = None
    created_at: datetime
    # A review or a QA report: how distinct its session was from the hand-offs' (§6.2).
    distinct: DistinctnessRead | None = None
    # The author's name: never an email address, `user <id>` when the account has none.
    author_name: str | None = None
    # A review that gave a verdict per criterion: the task's must criteria it gave none.
    must_not_judged: int | None = None


class DecisionRead(BaseModel):
    adr_id: int
    adr: str
    title: str
    status: str
    reversibility: str | None = None
    why: str
    decision: str | None = None
    fitness: list[dict[str, Any]] = []


class PlanApproval(BaseModel):
    required: bool
    reasons: list[str] = []
    gate_id: int | None = None


class PlanResponse(BaseModel):
    artifact: ArtifactRead
    governing_decisions: list[DecisionRead]
    # The machine-checkable rules of those decisions, flattened (each names its ADR).
    fitness_rules: list[dict[str, Any]] = []
    unsettled: list[DecisionRead]
    approval: PlanApproval
    # The provenance's keys canopy dropped, connected (docs/LEARNING_SUITE.md §6.3).
    provenance_dropped: list[str] = []


class QuestionOption(BaseModel):
    value: str = Field(min_length=1, max_length=200)
    label: str | None = Field(default=None, max_length=200)


class AskRequest(BaseModel):
    kind: Literal["question", "escalation"] = "question"
    title: str = Field(min_length=1, max_length=200)
    prompt: str = Field(min_length=1, max_length=8000)
    options: list[QuestionOption] = []
    allow_text: bool = True
    # The session acting under the claim (docs/LEARNING_SUITE.md §6.2): canopy keeps it with the
    # claim's sessions, so `distinct_actor` by session counts it as the claim's role.
    session_ref: str | None = Field(default=None, max_length=2000)


class VerificationRun(BaseModel):
    command: str = Field(max_length=500)
    result: str = Field(max_length=4000)


class Attestation(BaseModel):
    rule_key: str = Field(max_length=64)
    status: Literal["done", "n/a", "not_done"]
    evidence: str | None = Field(default=None, max_length=2000)


class CriterionAudit(BaseModel):
    criterion_id: int
    status: Literal["met", "unmet", "waived"]
    evidence: str | None = Field(default=None, max_length=2000)


class HandoffIn(BaseModel):
    summary: str = Field(min_length=1, max_length=4000)
    body: str = Field(default="", max_length=20000)
    pr_url: str | None = Field(default=None, max_length=2000)
    branch: str | None = Field(default=None, max_length=255)
    head_sha: str | None = Field(default=None, max_length=64)
    verification: list[VerificationRun] = []
    attestations: list[Attestation] = []
    criteria_audit: list[CriterionAudit] = []
    known_gaps: list[str] = []
    follow_ups: list[str] = []
    # The learning suite's (docs/LEARNING_SUITE.md §6.3): the suite's version, the profile used,
    # what was skipped and waived, the reasoning effort, the cross-validation counts and the
    # distinctness; and the references the work cites. Kept only while it is connected.
    provenance: dict[str, Any] | None = None
    citations: list[str] | None = None


class Finding(BaseModel):
    severity: Literal["blocker", "major", "minor", "nit"] = "major"
    path: str | None = Field(default=None, max_length=500)
    line: int | None = None
    note: str = Field(min_length=1, max_length=4000)


class QACase(BaseModel):
    """One QA case. A case naming one of the task's criteria sets it (docs/LEARNING_SUITE.md
    §6.5): a fail makes it unmet, else a pass met; skipped cases leave it as it was. It names
    the criterion by `criterion_id` or by `criterion_ref` (`AC-1.2`, within the task's spec);
    both, only when they are the same criterion. `ref` is the case's own reference, kept in the
    criterion's evidence. `evidence_url` is the case's link (a CI run, a screenshot): the
    criterion it decides keeps the first deciding case's (the M4 trials' finding 1), checked
    by `specs.check_evidence_url` as the evidence route checks it (http(s), up to 2048
    characters, else 422 `invalid_field`), so no length is set here."""

    criterion_id: int | None = None
    criterion_ref: str | None = Field(default=None, max_length=32)
    ref: str | None = Field(default=None, max_length=128)
    steps: str = Field(default="", max_length=4000)
    expected: str = Field(default="", max_length=2000)
    actual: str = Field(default="", max_length=2000)
    result: Literal["pass", "fail", "skipped"] = "pass"
    evidence_url: str | None = None


class CriterionVerdictIn(BaseModel):
    """A reviewer's verdict on one acceptance criterion, named by its reference (`AC-1.2`). It
    is kept on the review and writes no criterion's status. `deferred_reason` is the reviewer's
    word, never a waiver."""

    criterion_ref: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1,
                                                   max_length=32)]
    verdict: Literal["met", "partly", "not_met", "cannot_tell"]
    note: str | None = Field(default=None, max_length=2000)
    deferred_reason: str | None = Field(default=None, max_length=1000)


class ReviewIn(BaseModel):
    kind: Literal["review", "qa_report"] = "review"
    verdict: Literal["pass", "concerns", "fail"]
    body: str = Field(default="", max_length=20000)
    findings: list[Finding] = []
    cases: list[QACase] = []
    # What the review checked the work against — paths, decisions (ADR-12), criteria: at most
    # 100, each of 1 to 300 characters, as the suite's citations are. The traceability ledger
    # reads it for the decisions it names.
    checked: list[Annotated[str, StringConstraints(min_length=1, max_length=300)]] = Field(
        default=[], max_length=100)
    # A verdict per acceptance criterion (a review only, never a QA report).
    criteria: list[CriterionVerdictIn] = Field(default=[], max_length=100)
    head_sha: str | None = Field(default=None, max_length=64)
    # The learning suite's (docs/LEARNING_SUITE.md §6.3), kept only while it is connected, in
    # their own fields; the traceability ledger reads the citations only while connected.
    provenance: dict[str, Any] | None = None
    citations: list[str] | None = None


class SubmitRequest(BaseModel):
    handoff: HandoffIn | None = None
    review: ReviewIn | None = None
    to_status: str | None = None
    usage: dict[str, Any] | None = None
    # The session acting under the claim (docs/LEARNING_SUITE.md §6.2): canopy keeps it with the
    # claim's sessions, so `distinct_actor` by session counts it as the claim's role.
    session_ref: str | None = Field(default=None, max_length=2000)


class ReleaseRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)
    note: str | None = Field(default=None, max_length=2000)
    needs_human: bool = False
    usage: dict[str, Any] | None = None  # what the session cost, when the runner knows
    # The session acting under the claim (docs/LEARNING_SUITE.md §6.2): canopy keeps it with the
    # claim's sessions, so `distinct_actor` by session counts it as the claim's role.
    session_ref: str | None = Field(default=None, max_length=2000)


class UsageReport(BaseModel):
    """What a session cost, reported by its runner after the session ended (§15). Team-level
    accounting only: it feeds the agent-flow cost per task, never a per-person figure."""

    cost_usd: float | None = Field(default=None, ge=0)
    turns: int | None = Field(default=None, ge=0)
    duration_s: float | None = Field(default=None, ge=0)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    cache_read_input_tokens: int | None = Field(default=None, ge=0)
    model: str | None = Field(default=None, max_length=64)
    outcome: str | None = Field(default=None, max_length=64)  # the runner's view: success, …


class GateRead(BaseModel):
    model_config = _read
    id: int
    task_id: int
    project_id: int
    kind: str
    origin: str
    stage: str | None = None
    status: str
    title: str
    prompt: str | None = None
    options: list[dict[str, Any]] = []
    allow_text: bool = True
    allowed_decisions: list[str] = []
    reasons: list[str] = []
    evidence: dict[str, Any] = {}
    subject_artifact_id: int | None = None
    requested_by_claim_id: int | None = None
    requested_by_user_id: int | None = None
    approvers: str
    exclude_requester: bool = False
    satisfied_by: list[str] = []
    remind_at: datetime | None = None
    escalate_at: datetime | None = None
    escalation_level: int = 0
    on_approve: str | None = None
    on_changes: str | None = None
    on_reject: str | None = None
    decision: str | None = None
    decided_by_user_id: int | None = None
    decided_by_label: str | None = None
    decided_via: str | None = None
    decided_at: datetime | None = None
    response_note: str | None = None
    response_data: dict[str, Any] = {}
    routed_at: datetime | None = None
    created_at: datetime
    # Derived for the inbox.
    task_key: str | None = None
    task_name: str | None = None
    project_key: str | None = None
    requester_name: str | None = None
    age_hours: float = 0.0
    may_decide: bool = False
    # Why separation of duties stops the caller deciding this open gate: they handed off work
    # on the task, or made the request.
    blocked_reason: Literal["requester", "handed_off"] | None = None
    waiting_for_evidence: bool = False
    # A mirrored task this gate cleared to move: make the move in its tracker (§17).
    tracker_transition: dict[str, Any] | None = None
    # The task's latest review and QA report, each with how distinct its session was from the
    # hand-off's (docs/LEARNING_SUITE.md §6.2).
    distinct: list[DistinctnessRead] = []


class WorkEventRead(BaseModel):
    model_config = _read
    id: int
    task_id: int | None = None
    project_id: int
    at: datetime
    kind: str
    actor_kind: str
    user_id: int | None = None
    agent_token_id: int | None = None
    work_claim_id: int | None = None
    gate_id: int | None = None
    artifact_id: int | None = None
    data: dict[str, Any] = {}


class GateDetail(BaseModel):
    gate: GateRead
    task: TaskRead
    subject: ArtifactRead | None = None
    previous: ArtifactRead | None = None
    handoff: ArtifactRead | None = None
    reviews: list[ArtifactRead] = []
    trail: list[WorkEventRead] = []
    # The claim the gate holds — the one that asked, else the one that made what is under
    # review — with the profile it was made under while the learning suite is connected (§6.6).
    claim: ClaimRead | None = None


class GateDecideRequest(BaseModel):
    decision: str
    note: str | None = Field(default=None, max_length=8000)
    option: str | None = Field(default=None, max_length=200)
    plan: dict[str, Any] | None = None
    subject_revision: int | None = None


class GateReassignRequest(BaseModel):
    approver_engineer_ids: list[int] = Field(min_length=1)


class PullRequestLinkRead(BaseModel):
    """What a hand-off's `pr_url` linked (docs/LEARNING_SUITE.md §6.4): the cached pull request
    for its address, or a row made from it whose state is `unknown` until the sync sees it.
    Nothing is linked for an address that is not a pull request's, for one in a repository
    that is not the project's, or for one another task has or whose keys name another task
    (`reason`). `link_basis` says why it is the task's: `keys`, the sync's own match by the
    task's key, or `named`, the hand-off's word — which satisfies a bare `pr_linked` and no
    check that reads the pull request's state. `kept` says whether the link stands: false in
    the dry run and in a refused hand-off, whose answer says what a hand-off that passes would
    link."""

    url: str
    linked: bool
    reason: Literal[
        "not_a_pull_request", "repository_not_in_project", "linked_elsewhere"
    ] | None = None
    repo: str | None = None
    number: int | None = None
    pull_request_id: int | None = None
    state: str | None = None  # open | closed | merged | unknown
    link_basis: Literal["keys", "named"] | None = None
    created: bool = False  # the row is (or would be) made from the address
    kept: bool = False
    message: str


class PolicyCheckRead(BaseModel):
    """One entry check as the policy evaluation found it (`stage_policy.CheckResult`)."""

    check: str
    label: str
    enforcement: str  # off | warn | block
    fact: str  # observed | attested
    passed: bool
    message: str
    applies_to: str = "agents"


class AdvisoryRead(BaseModel):
    """canopy's own advice beside a column's checks (`evaluation.advisories`): never a check a
    policy names, never blocking — today only `must_criteria_unmet` (the M3 trials' finding 2)."""

    code: str
    criteria: list[str] = []
    omitted: int = 0
    message: str


class AdvanceCheckRead(BaseModel):
    """`GET /tasks/{id}/advance-check`: could the task enter `target` now — the evaluation a
    hand-off or a move runs, written nowhere — and, for a `pr_url`, what linking it would do
    (`pr_link`, never `kept`)."""

    target: str
    allowed: bool
    failures: list[PolicyCheckRead]
    warnings: list[PolicyCheckRead]
    results: list[PolicyCheckRead]
    advisories: list[AdvisoryRead] = []
    pr_link: PullRequestLinkRead | None = None


class CriterionVerdictRead(BaseModel):
    criterion_id: int
    ref: str | None = None
    from_status: str
    to_status: str
    changed: bool  # False: it already said so, with the same evidence
    kept: bool = True  # False in a refused hand-off's answer: nothing was kept


class CriterionSkipRead(BaseModel):
    criterion_id: int
    ref: str | None = None
    reason: Literal["skipped", "waived", "unmet_by_another_task"]
    task_key: str | None = None  # unmet_by_another_task: the task whose QA report found it
    message: str


class QACriteriaRead(BaseModel):
    """What a QA report's cases did to the criteria they name (docs/LEARNING_SUITE.md §6.5),
    each through the criterion's one writer, with the cases' evidence and the claim in its
    history: those `updated`, and those left as they were (`skipped`: only skipped cases, a
    person's waiver, or an unmet another task's QA report found, which a pass doesn't
    overturn). `kept` says whether it stands: false in a refused hand-off's answer, where
    `updated` is what a QA report that passes would set."""

    updated: list[CriterionVerdictRead] = []
    skipped: list[CriterionSkipRead] = []
    kept: bool = True
    message: str | None = None


class SubmitResponse(BaseModel):
    claim: ClaimRead
    task: TaskRead
    moved_to: str | None = None
    # A mirrored task: canopy cleared the move instead of making it — make it in the tracker
    # (`tracker_transition`), or let the tracker's automation (§17).
    cleared_to: str | None = None
    tracker_transition: dict[str, Any] | None = None
    gate: GateRead | None = None
    evaluation: dict[str, Any] = {}
    warnings: list[str] = []
    pr_link: PullRequestLinkRead | None = None
    criteria: QACriteriaRead | None = None
    # A review's references the task does not have, as sent: their verdicts were not kept.
    criteria_dropped: list[str] = []
    # The provenance's keys canopy dropped, connected (docs/LEARNING_SUITE.md §6.3).
    provenance_dropped: list[str] = []


class QueueItemRead(BaseModel):
    task_id: int
    key: str | None = None
    name: str
    project_id: int
    project_key: str
    status: str | None = None
    stage: str
    pull: bool
    rank: int


class QueueResponse(BaseModel):
    role: str
    roles: list[str] = []
    ready: list[QueueItemRead] = []
    reasons: dict[str, int] = {}


class AvailableWorkItem(BaseModel):
    """Work on someone else's task that a column's "Who may claim" opens to the caller."""

    model_config = ConfigDict(from_attributes=True)
    task_id: int
    key: str | None = None
    name: str
    project_id: int
    project_key: str
    project_name: str
    status: str | None = None
    stage: str
    role: str
    hands_off: str  # review | qa_report
    built_by: str | None = None  # who handed the work off last, by name
    waiting_since: datetime | None = None  # when it came to the column it stands in
    named: bool = False  # the column names the caller


class AvailableWorkResponse(BaseModel):
    total: int
    items: list[AvailableWorkItem] = []
    at_claim_limit: bool = False  # there is some, and a claim of it is refused `claim_limit`


class DelegationRequest(BaseModel):
    delegation: Literal["agent"] | None = None


class DelegationResponse(BaseModel):
    task: TaskRead
    hints: list[str] = []


class IntakeRequest(BaseModel):
    state: Literal["off", "on", "paused"]


class IntakeResponse(BaseModel):
    project_id: int
    agent_intake: str
    stopped: int = 0


class ComponentsRequest(BaseModel):
    component_ids: list[int] = []


class ComponentsResponse(BaseModel):
    task_id: int
    component_ids: list[int]


class ExecutionResponse(BaseModel):
    task_id: int
    delegation: str | None = None
    stage: str | None = None
    worked_by: str | None = None
    active_claim: ClaimRead | None = None
    claims: list[ClaimRead] = []
    artifacts: list[ArtifactRead] = []
    gates: list[GateRead] = []
    events: list[WorkEventRead] = []
    exit_contract: dict[str, Any] | None = None
    readiness: dict[str, Any] | None = None
    tracker_transition: dict[str, Any] | None = None  # a mirrored task's pending move (§17)
    # The caller may delegate, take back and add guidance: a planner, or the task's assignee.
    may_manage: bool = False


class StageRead(BaseModel):
    status: str
    category: str
    worked_by: str | None = None
    source: str = "none"


class AgentsWorkingRead(BaseModel):
    claim: ClaimRead
    task_key: str | None = None
    task_name: str
    heartbeat_age_s: int


class ParkedRead(BaseModel):
    task_id: int
    key: str | None = None
    name: str
    gate_id: int


class AgentsViewResponse(BaseModel):
    project_id: int
    agent_intake: str
    can_manage: bool
    configured: bool
    stages: list[StageRead]
    ready: dict[str, list[QueueItemRead]] = {}
    reasons: dict[str, int] = {}
    working: list[AgentsWorkingRead] = []
    waiting: list[GateRead] = []
    parked: list[ParkedRead] = []
    delegated: int = 0


class AgentFlowResponse(BaseModel):
    """Agent-flow metrics for a project, initiative or team (docs/AGENT_EXECUTION.md §19) —
    team-level by design; `sufficient: false` (with `reason`) on thin data."""

    scope: str
    scope_id: int
    weeks: int
    since: datetime
    projects: int
    sufficient: bool
    reason: str | None = None
    queue: dict[str, Any]
    human_wait: dict[str, Any]
    first_pass: dict[str, Any]
    rework: dict[str, Any]
    claims: dict[str, Any]
    flow_efficiency: float | None = None
    gate_load: dict[str, Any]
    gates_as_experiments: list[dict[str, Any]] = []
    unassisted_share: float | None = None
    agent_tasks_done: int = 0
    cost_per_task_usd: float | None = None
