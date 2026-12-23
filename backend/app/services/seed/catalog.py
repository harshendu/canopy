"""Schema for the declarative demo datasets (lives in the repo; extend it as features grow).

A dataset is plain data: frozen dataclasses (no DB, no logic) describing people, an org, and
initiatives → projects → a scheduled WBS plus every surface the UI shows (architecture, ADRs,
specs, risks, outcomes, docs, blockers, retros, scenarios, connectors). The generic loader
(``loader.py``) turns a :class:`Dataset` into rows. The shipped narrative is a fictional online
retailer — see ``ecommerce.py`` / ``ecommerce_projects.py``; ``DATASETS`` in the package init
registers it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from app.models.base import UserFunction, UserRole

# Shared password for every demo login (local/dev only; surfaced in the UI in demo mode).
DEMO_PASSWORD = "canopy-demo"


# --------------------------------------------------------------------------- #
# People
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class DemoUser:
    email: str
    full_name: str
    role: UserRole
    function: UserFunction


@dataclass(frozen=True)
class DemoEngineer:
    name: str
    title: str
    skill_tags: tuple[str, ...]
    timezone: str
    committed_hours_per_week: float
    github_login: str
    role_name: str
    user_email: str | None = None  # links the team member to a login (for /me + attribution)


@dataclass(frozen=True)
class DemoAvailability:
    engineer: str
    start_weeks: int  # weeks from today (may be negative)
    end_weeks: int
    capacity_factor: float
    note: str


# --------------------------------------------------------------------------- #
# Work breakdown
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class TaskSpec:
    name: str
    duration: int = 3
    status: str = "To Do"  # To Do | In Progress | In Review | Done
    entered_days_ago: int = 0  # when it entered its current status (drives history + aging)
    assignee: str | None = None  # engineer name
    tags: tuple[str, ...] = ()
    estimate: tuple[int, int, int] | None = None  # PERT optimistic/likely/pessimistic
    milestone: bool = False
    deadline_weeks: int | None = None  # a hard deadline (weeks from today; < end = a miss)
    implements: str | None = None  # an ADR title in the same project (decision → work trace)


@dataclass(frozen=True)
class PhaseSpec:
    name: str
    tasks: tuple[TaskSpec, ...]


@dataclass(frozen=True)
class MilestoneSpec:
    name: str
    target_weeks: int  # weeks from today (negative = already due → overdue alert)
    status: str = "planned"  # planned | at_risk | hit | missed


# --------------------------------------------------------------------------- #
# Architecture + decisions
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class ComponentSpec:
    name: str
    kind: str  # service | module | datastore | external | ui
    tier: str  # presentation | business | data | infra
    criticality: str  # low | med | high
    owner: str | None = None


@dataclass(frozen=True)
class LinkSpec:
    source: str
    target: str
    kind: str = "depends_on"  # depends_on | calls | publishes_to | reads_from


@dataclass(frozen=True)
class BindingSpec:
    component: str
    path_glob: str
    module_prefix: str | None = None


@dataclass(frozen=True)
class FitnessSpec:
    kind: str  # forbid | require
    source: str
    target: str
    description: str


@dataclass(frozen=True)
class ADRCommentSpec:
    author: str
    body: str
    kind: str = "comment"  # comment | approve | request_changes | reject


@dataclass(frozen=True)
class ADRSpec:
    title: str
    status: str  # proposed | under_discussion | accepted | rejected | superseded | deferred
    reversibility: str | None = None  # one_way | two_way
    owner: str | None = None
    proposer: str | None = None
    context: str | None = None
    decision: str | None = None
    consequences: str | None = None
    alternatives: tuple[str, ...] = ()
    components: tuple[str, ...] = ()
    stakeholders: tuple[str, ...] = ()
    comments: tuple[ADRCommentSpec, ...] = ()
    fitness: FitnessSpec | None = None
    created_days_ago: int = 2
    decide_by_weeks: int | None = None  # for `deferred` (negative = overdue in the queue)


@dataclass(frozen=True)
class DriftSpec:
    kind: str  # unexpected_dependency | dead_dependency | unimplemented_adr | implicit_decision
    #            | fitness_violation
    summary: str
    components: tuple[str, ...] = ()
    detail: str | None = None
    suspected_cause: str | None = None
    status: str = "open"  # open | accepted | rejected | false_positive
    # The decision an `unimplemented_adr` or `fitness_violation` event is about (an ADR title in
    # the same project; for a violation, its fitness rule): the event then carries the scan's own
    # rule key, so the traceability ledger ties it to the decision.
    adr: str | None = None


# --------------------------------------------------------------------------- #
# Specs / risk / outcomes / docs / blockers / retro / draft / activity
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class CriterionSpec:
    """A criterion, made through `specs.add_criterion` (which gives it its reference: `AC-2.1`
    under a story, `AC-0.1` feature-wide, `AC-1` on a spec without stories); its verdict and
    evidence go through `specs.set_criterion_status`, so its history starts with the seed."""

    text: str
    status: str = "open"  # open | met | unmet | waived
    verification: str | None = None
    story: str | None = None  # a story's title on the same spec; None: feature-wide
    kind: str = "functional"  # functional | non_functional
    priority: str | None = None  # must | should | could; None: its story's
    design_ref: str | None = None  # where the design meets it (a section, a decision)
    evidence_url: str | None = None  # what showed the verdict
    evidence_note: str | None = None
    case_refs: tuple[str, ...] = ()  # the validation cases (V-3)


@dataclass(frozen=True)
class StorySpec:
    """A story on a spec (docs/LEARNING_SUITE.md §5.1), made through `specs.add_story` (which
    gives it the next `S-<n>`), its narrative composed from its parts as the API does."""

    title: str
    as_a: str
    i_want: str
    so_that: str
    priority: str = "must"  # must | should | could
    task: str | None = None  # its task, in the same project (it then implements the spec)


@dataclass(frozen=True)
class SpecSpec:
    title: str
    problem: str
    status: str  # draft | approved | in_progress | verified | archived
    owner: str | None = None
    context: str | None = None
    out_of_scope: str | None = None
    adr_title: str | None = None  # link to an ADR in the same project
    source_url: str | None = None
    criteria: tuple[CriterionSpec, ...] = ()
    task_names: tuple[str, ...] = ()  # tasks that implement the spec
    stories: tuple[StorySpec, ...] = ()  # made before the criteria, in order (S-1, S-2, …)


@dataclass(frozen=True)
class RiskSpec:
    title: str
    category: str  # schedule | scope | technical | resource | external | quality | security
    probability: str  # low | medium | high
    impact: str
    status: str  # open | mitigating | accepted | resolved | occurred
    owner: str | None = None
    mitigation: str | None = None
    contingency: str | None = None
    target_weeks: int | None = None  # negative = overdue resolution (fires an alert)


@dataclass(frozen=True)
class MitigationSpec:
    indicator_key: str
    note: str
    owner: str | None = None
    resolved: bool = False
    check_in_weeks: int | None = None


@dataclass(frozen=True)
class OutcomeSpec:
    statement: str
    metric: str
    unit: str
    baseline: float
    target: float
    current: float
    status: str  # pending | on_track | at_risk | validated | invalidated
    owner: str | None = None
    target_weeks: int = 12
    # When to measure it and decide the verdict, in days from today (negative: past, so the
    # `outcome_check_due` alert and the digest show it). None: no check date.
    check_days: int | None = None


@dataclass(frozen=True)
class DocLinkSpec:
    """A link from a design doc to an entity of the same project, resolved by name."""

    entity_type: str  # task | decision | spec | milestone
    name: str  # the task / milestone name, ADR title or spec title
    relation: str = "reference"  # basis | gate | reference


@dataclass(frozen=True)
class DocSpec:
    kind: str  # any kind: prd | design | tech_design | … | a custom one (an open catalog)
    title: str
    url: str
    source: str = "manual"  # jira_epic | manual | repo | drive | agent
    task_name: str | None = None  # if set, attach at task scope (else project/initiative)
    # the design-doc layer (USER_FLOWS §V5): all optional, so plain links stay one-liners
    format: str | None = None  # document | page | prototype | … (else inferred from the URL)
    review_status: str | None = None  # draft | in_review | approved | superseded | archived
    version: str | None = None  # the current version label at the source
    approved_version: str | None = None  # set with review_status="approved"
    visibility: str | None = None  # owner | users | org | public (Claude docs)
    summary: str | None = None
    personal_for: str | None = None  # a demo user's email: a personal doc only they see
    links: tuple[DocLinkSpec, ...] = ()
    kind_stage: str | None = None  # stage for a custom kind the catalog has not seen
    # In review: how long ago its review was asked (what a feature waiting on it counts from).
    review_asked_days_ago: float | None = None


@dataclass(frozen=True)
class BlockerSpec:
    task_name: str
    reason: str
    category: str  # dependency | resource | decision | external | technical
    severity: str  # low | medium | high | critical
    owner: str | None = None
    raised_by: str | None = None
    resolved: bool = False
    created_days_ago: int = 6
    needed_weeks: int | None = None


@dataclass(frozen=True)
class RetroCommentSpec:
    author: str
    body: str


@dataclass(frozen=True)
class RetroSpec:
    title: str
    kind: str = "project_retro"  # project_retro | incident_postmortem
    body: str = ""
    components: tuple[str, ...] = ()
    comments: tuple[RetroCommentSpec, ...] = ()


@dataclass(frozen=True)
class DraftTaskSpec:
    name: str
    type: str = "task"  # task | summary | milestone
    estimate_days: int = 1
    story_points: float | None = None
    story: str | None = None  # the spec story it delivers (a story's title in the project)


@dataclass(frozen=True)
class DraftDependencySpec:
    """One draft task waiting on another, by name (`drafts.add_dependency` checks it)."""

    predecessor: str
    successor: str
    type: str = "FS"  # FS | SS | FF | SF
    lag: int = 0


@dataclass(frozen=True)
class DraftSpec:
    title: str
    description: str
    epic: str
    tasks: tuple[DraftTaskSpec, ...] = ()
    dependencies: tuple[DraftDependencySpec, ...] = ()
    # The session that drafted it named the plan with a client reference (§5.4), made by
    # `made_by` (a demo user's email) in `client_namespace`.
    client_ref: str | None = None
    client_namespace: str = "learning-suite"
    made_by: str | None = None


@dataclass(frozen=True)
class IncidentSpec:
    summary: str
    opened_days_ago: int
    recovered_hours: int = 6
    component: str | None = None


@dataclass(frozen=True)
class AgentWorkSpec:
    """A task delegated to the agent work queue, built through the real work-queue services
    (claim, plan, hand-off, question, release) so the demo shows each state the UI renders
    (docs/AGENT_EXECUTION.md): ``ready`` (delegated, waiting for a session), ``working`` (a
    session holds it), ``question`` (it asked a person), ``handed_off`` (into review), and
    ``parked`` (three sessions gave it back unfinished). Agents run under tokens the dataset's
    ``agent_owner_email`` issued; ``agent`` is the token's label."""

    task: str  # a task name in the same project (it must start in a column agents pull from)
    state: str  # ready | working | question | handed_off | parked
    agent: str = "checkout-ci"
    runner: str = "headless"  # interactive | loop | headless | cloud | sdk | action
    components: tuple[str, ...] = ()  # component names the task touches (the brief's decisions)
    plan: str = ""
    steps: tuple[str, ...] = ()
    affected_paths: tuple[str, ...] = ()
    note: str | None = None  # working: the last progress note; handed_off: the summary
    question: str | None = None  # question: what it asks
    options: tuple[str, ...] = ()
    attempt_notes: tuple[str, ...] = ()  # parked: each released attempt's note


@dataclass(frozen=True)
class QACaseSpec:
    """One case of a seeded QA report: the criterion it checks, by its reference in the task's
    spec (``AC-2``), and what QA did and saw. Its result sets the criterion (docs/
    LEARNING_SUITE.md §6.5): ``pass`` met, ``fail`` unmet, ``skipped`` as it was."""

    criterion: str
    ref: str
    steps: str
    expected: str
    actual: str
    result: str = "pass"  # pass | fail | skipped


@dataclass(frozen=True)
class ReviewVerdictSpec:
    """A seeded review's verdict on one criterion of the task's spec, by its reference."""

    criterion: str
    verdict: str  # met | partly | not_met | cannot_tell
    note: str | None = None
    deferred_reason: str | None = None  # the reviewer's words, never a waiver


@dataclass(frozen=True)
class SuiteRunSpec:
    """A delegated task taken through the agentic-delivery columns while the learning suite is
    connected (docs/LEARNING_SUITE.md §6), each role a session of its own under its own token
    (``implementer``, ``reviewer``, ``qa`` are the tokens' labels). The implementer plans, and
    a planner (``approver``, not the tokens' issuer) approves the plan; the implementer hands
    off naming the pull request it opened, which the GitHub sync had cached without the task's
    key, so the hand-off is what links it (§6.4); a reviewer reviews it, and QA runs ``cases``,
    which set the spec's criteria (§6.5). The reviewer's token is the dataset's agent owner's
    unless ``reviewer_by`` (a demo user's email) issued it, who then needs the Review column to
    let them claim the task; the review keeps ``verdicts``. Every artifact carries the suite's
    provenance and
    citations (§6.3), every claim the profile it was made under (§6.6); the provenance names
    the suite and contract of the last handshake. It ends waiting on a person's sign-off."""

    task: str  # a task in the implementer's column, linked to a spec
    approver: str  # an engineer who plans the project and approves the plan
    implementer: str
    reviewer: str
    qa: str
    components: tuple[str, ...]
    plan: str
    steps: tuple[str, ...]
    affected_paths: tuple[str, ...]
    pr_number: int
    pr_title: str  # without the task's key
    pr_branch: str  # the loader puts the task's key in front, so the sync matches it by key
    pr_author: str  # github login
    pr_size: tuple[int, int, int]  # additions, deletions, changed files
    handoff: str
    verification: tuple[tuple[str, str], ...]  # (command, result)
    attestations: tuple[tuple[str, str, str], ...]  # (rule key, done | n/a, evidence)
    review: str
    findings: tuple[tuple[str, str, str], ...]  # (severity, path, note)
    qa_report: str
    cases: tuple[QACaseSpec, ...]
    cites: tuple[str, ...] = ()  # code a hand-off cites (``CTX:<path>``), beside its decision
    decision: str | None = None  # an ADR title in the project, cited as canopy prints it
    reviewer_by: str | None = None
    verdicts: tuple[ReviewVerdictSpec, ...] = ()


@dataclass(frozen=True)
class RuleSpec:
    """A delivery rule (docs/AGENT_EXECUTION.md §10): guidance read in the brief, or a
    Definition-of-Done item a hand-off attests. ``scope`` is ``workspace``, ``team:<KEY>`` or
    ``project:<KEY>``; the same ``key`` lower down replaces one above unless that one is
    locked, and ``disabled`` switches an inherited rule off."""

    scope: str
    key: str
    title: str
    body: str = ""
    kind: str = "guidance"  # guidance | attestation
    enforcement: str = "warn"  # off | warn | block (attestations)
    roles: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    paths: tuple[str, ...] = ()
    locked: bool = False
    disabled: bool = False
    source_adr: str | None = None  # an ADR title in the rule's project (project scope only)
    source_url: str | None = None


@dataclass(frozen=True)
class WebhookSpec:
    """An outbound webhook (USER_FLOWS §AE10) at ``workspace``, ``team:<KEY>`` or
    ``project:<KEY>`` scope. Seeded switched off: the demo shows the setup without sending
    anything to the placeholder URLs."""

    scope: str
    name: str
    url: str
    events: tuple[str, ...]
    format: str = "json"  # json | slack
    enabled: bool = False


@dataclass(frozen=True)
class RepositorySpec:
    """A repository the project's code lives in (docs/LEARNING_SUITE.md §2.3): ``paths`` are
    the project's prefixes in a monorepo (none: the whole repository). A session's checkout
    finds the project through these — the work queue, the learning suite's handshake."""

    repo: str  # owner/name
    paths: tuple[str, ...] = ()
    primary: bool = False


@dataclass(frozen=True)
class ProfileSpec:
    """A development profile (docs/LEARNING_SUITE.md §3) on a project, or on one of its tasks
    (``task`` names it), set by the dataset's agent owner as a planner. ``profile`` holds the
    fields as the API takes them; the loader writes it through the same checks."""

    project_key: str
    profile: dict[str, object]
    task: str | None = None


@dataclass(frozen=True)
class LearningSuiteSpec:
    """The learning-suite link (docs/LEARNING_SUITE.md §2): connected by an admin
    (``enabled_by_email``), with the last handshake a session made — the suite's name, version,
    vocabulary and the link to its knowledge home (``rulebook_url``; the demo's is a knowledge
    sheet, as canopy asks of the suite) — and the profiles planners set while it was
    connected."""

    enabled_by_email: str
    suite_name: str
    suite_version: str
    vocabulary: dict[str, object]
    rulebook_url: str | None = None
    handshake_by_email: str | None = None  # whose session made the handshake
    session_ref: str | None = None
    profiles: tuple[ProfileSpec, ...] = ()


@dataclass(frozen=True)
class KnowledgeEntrySpec:
    """One entry of a knowledge push (docs/LEARNING_SUITE.md §7): the suite's reference (an
    item's id, ``component:<pack id>`` or ``lesson:<item id>``), a title and a link to its row
    in the suite's knowledge sheet, never its text. ``adr`` names a decision of the push's
    project by title (pushed as its key, ADR-<nnnn>, as the suite sends it); ``components`` its
    components by name; ``counts`` are pairs (name, count); ``targets`` a run recipe's
    targets."""

    ref: str
    kind: str  # house_rule | decision_check | component_profile | lesson | run_recipe
    title: str
    level: str | None = None  # must-fix | should-fix | fix-when-touching | note
    state: str = "active"  # active | proposed | retired
    home_url: str | None = None
    adr: str | None = None
    components: tuple[str, ...] = ()
    counts: tuple[tuple[str, int], ...] = ()
    targets: tuple[dict[str, str], ...] = ()  # a run recipe's: {name, kind, on, service?}


@dataclass(frozen=True)
class KnowledgePushSpec:
    """A push of the knowledge index by ``by`` (a demo user's email), made in order through
    `knowledge_index.apply_push` as the API makes it. ``home_doc`` names a document of the
    push's project by title: a shared one makes the push shared, none keeps it personal to
    ``by``. ``share`` makes ``by`` then share their personal project index on the project
    (§6 of the high-gaps design). ``complete`` retires the scope's entries the push leaves out."""

    project_key: str
    by: str
    entries: tuple[KnowledgeEntrySpec, ...]
    scope_level: str = "project"  # workspace | project
    scope_label: str | None = None
    source_version: str | None = None
    complete: bool = False
    home_doc: str | None = None
    share: bool = False


@dataclass(frozen=True)
class ReviewNoteSpec:
    """A person's review of finished work that raised concerns: what the project's rule
    suggestions read (docs/LEARNING_SUITE.md §16.10). ``findings`` are (note, path) pairs;
    ``by`` is a demo user's email; the review is dated ``days_ago``."""

    project_key: str
    task: str
    by: str
    days_ago: int
    findings: tuple[tuple[str, str | None], ...]


# --------------------------------------------------------------------------- #
# The feature lifecycle (docs/LEARNING_SUITE.md §4)
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class FeatureMoveSpec:
    """One move of a seeded feature, made through `lifecycle_service` as ``by`` (else the
    feature's ``by``) and then back-dated ``days_ago``. ``to`` is a stage ahead (an advance,
    past the exit checks: ``waivers`` and ``go_on`` answer the ones that block), a stage behind
    (a reopen, ``note`` its reason), or a state action: pause | resume | close | abandon.
    ``followed_days_ago`` times canopy's own moves right after it (following the stories)."""

    to: str
    days_ago: float
    note: str | None = None
    waivers: tuple[tuple[str, str], ...] = ()  # (check key, reason)
    go_on: bool = False
    by: str | None = None  # a demo user's email
    followed_days_ago: tuple[float, ...] = ()


@dataclass(frozen=True)
class FeatureSpec:
    """A feature of the lifecycle (docs/LEARNING_SUITE.md §4): made as an idea by ``by`` (a
    demo user who may add it) ``created_days_ago``, linked to its project's specs, decisions,
    draft plans and documents by title, then moved through ``moves``. It must end at ``stage``
    in ``state``; tests/test_demo_seed.py pins that, and every name it uses."""

    project_key: str
    title: str
    idea: str
    by: str  # a demo user's email
    created_days_ago: float
    stage: str  # where its moves leave it
    state: str = "active"
    for_whom: str | None = None
    why_now: str | None = None
    size: str | None = None  # xs | s | m | l | xl
    owner: str | None = None  # engineer name
    outcome: str | None = None  # an outcome of its project or of the project's initiative
    no_outcome: bool = False
    specs: tuple[str, ...] = ()  # spec titles in its project
    decisions: tuple[str, ...] = ()  # ADR titles in its project
    plans: tuple[str, ...] = ()  # draft plan titles in its project
    docs: tuple[str, ...] = ()  # titles of documents filed in its project (or its tasks)
    source_kind: str | None = None  # where the idea came from
    source_label: str | None = None
    moves: tuple[FeatureMoveSpec, ...] = ()


# --------------------------------------------------------------------------- #
# Projects + initiatives + scenarios
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class ProjectSpec:
    key: str
    name: str
    description: str
    initiative_key: str | None
    start_weeks_ago: int
    target_weeks_ahead: int
    skip_weekends: bool
    health: str | None
    status_note: str
    tags: tuple[str, ...]
    phases: tuple[PhaseSpec, ...]
    milestones: tuple[MilestoneSpec, ...] = ()
    components: tuple[ComponentSpec, ...] = ()
    component_links: tuple[LinkSpec, ...] = ()
    bindings: tuple[BindingSpec, ...] = ()
    adrs: tuple[ADRSpec, ...] = ()
    drift: tuple[DriftSpec, ...] = ()
    specs: tuple[SpecSpec, ...] = ()
    risks: tuple[RiskSpec, ...] = ()
    mitigations: tuple[MitigationSpec, ...] = ()
    outcomes: tuple[OutcomeSpec, ...] = ()
    docs: tuple[DocSpec, ...] = ()
    blockers: tuple[BlockerSpec, ...] = ()
    retro: RetroSpec | None = None
    draft: DraftSpec | None = None
    incidents: tuple[IncidentSpec, ...] = ()
    deploy_weeks: int = 8  # weekly deploy events (DORA + activity feed)
    pod: str | None = None  # the pod that runs the project (USER_FLOWS §R6)
    owner: str | None = None  # the project's single owner (engineer name)
    # Agent work (docs/AGENT_EXECUTION.md): the project's intake once seeded, and its
    # delegated tasks.
    agent_intake: str = "off"  # off | on | paused
    agent_work: tuple[AgentWorkSpec, ...] = ()
    # "agentic-delivery": the project's own columns and stage policies become the Appendix A
    # template, applied after its agent work is built (the team adopting it mid-flight).
    stage_policy: str | None = None
    # Review or QA columns of those policies anyone with an engineer record may claim.
    open_columns: tuple[str, ...] = ()
    repositories: tuple[RepositorySpec, ...] = ()  # where its code lives (the repository map)
    # Work taken through the queue while the learning suite is connected (§6), built once the
    # link is (after the dataset's learning suite).
    suite_runs: tuple[SuiteRunSpec, ...] = ()


@dataclass(frozen=True)
class InitiativeSpec:
    key: str
    name: str
    outcome_statement: str
    target_weeks_ahead: int
    owner_engineer: str
    tags: tuple[str, ...]
    health: str | None
    status_note: str
    outcomes: tuple[OutcomeSpec, ...] = ()
    risks: tuple[RiskSpec, ...] = ()
    docs: tuple[DocSpec, ...] = ()
    # The initiative's owners: (engineer name, seat: technical | product | design | manager).
    # Several per initiative; one person may own several. Empty (and no team) → plain role
    # rules (USER_FLOWS §R6).
    leads: tuple[tuple[str, str], ...] = ()
    team_key: str | None = None  # the team (product/platform group) it belongs to


@dataclass(frozen=True)
class TeamSpec:
    """A team that owns a product or platform: its pods and its director/manager seats."""

    key: str
    name: str
    description: str
    pods: tuple[str, ...]
    directors: tuple[str, ...] = ()  # engineer names
    managers: tuple[str, ...] = ()
    # How the team runs work (USER_FLOWS §C11). A sprint team gets seeded sprints: three
    # completed, one active, one planned, with story points on its projects' tasks.
    delivery_method: str = "kanban"


@dataclass(frozen=True)
class LeadershipNoteSpec:
    """A note from the executive layer on an initiative/project view (USER_FLOWS §BR)."""

    scope_key: str  # initiative key or project key (per `scope_level`)
    scope_level: str  # initiative | project
    author_email: str
    kind: str  # watch | priority | feedback
    body: str
    priority: int | None = None
    target_kind: str | None = None  # decision | risk | outcome | milestone
    target_title: str | None = None  # the target's title/name inside that scope
    status: str = "open"  # open | acknowledged | resolved
    response: str | None = None
    responder_email: str | None = None
    created_days_ago: int = 3


@dataclass(frozen=True)
class ScenarioAddedTask:
    """A brand-new task the what-if introduces (no live counterpart)."""

    name: str
    duration: int = 4
    assignee: str | None = None
    after_task: str | None = None  # live task name (in project_key) it depends on (FS)


@dataclass(frozen=True)
class ScenarioAllocSpec:
    """A scenario-only engineer allocation (e.g. pulling someone onto the work)."""

    engineer: str
    project_key: str
    percent_allocation: float = 100.0
    start_weeks: int = 0  # weeks from today
    end_weeks: int = 12


@dataclass(frozen=True)
class ScenarioAvailSpec:
    """A scenario-only availability override (PTO / ramp-up / conference)."""

    engineer: str
    start_weeks: int
    end_weeks: int
    capacity_factor: float = 0.0  # 0..1
    note: str | None = None


@dataclass(frozen=True)
class ScenarioMilestonePull:
    """Pull a cloned milestone's target date in (negative) or out (positive)."""

    name: str  # the milestone name within project_key
    weeks_delta: int


@dataclass(frozen=True)
class ScenarioSpec:
    initiative_key: str
    title: str
    description: str
    project_key: str  # the project whose tasks anchor the edits
    status: str = "draft"  # draft | ready (applied/archived would desync from live — never seeded)
    added_tasks: tuple[ScenarioAddedTask, ...] = ()
    removed_tasks: tuple[str, ...] = ()  # live task names (in project_key) to tombstone
    duration_overrides: tuple[tuple[str, int], ...] = ()  # (live task name, new duration)
    allocations: tuple[ScenarioAllocSpec, ...] = ()
    availability: tuple[ScenarioAvailSpec, ...] = ()
    milestone_pulls: tuple[ScenarioMilestonePull, ...] = ()
    target_weeks_delta: int = 0  # shift the project_key scenario target date


@dataclass(frozen=True)
class DemoAccount:
    email: str
    full_name: str
    role: str
    function: str


@dataclass(frozen=True)
class DemoConnection:
    provider: str
    name: str
    config: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class PullRequestSpec:
    """A cached GitHub PR on the flagship project, tied to the task it implements."""

    number: int
    title: str
    state: str  # open | closed
    author: str  # github login
    task_name: str
    merged: bool = False


@dataclass(frozen=True)
class ProposalItemSpec:
    """One staged change in a seeded review-queue proposal (USER_FLOWS §AA).

    ``payload`` is the staged payload as an agent would send it, plus name-based shorthands
    the loader resolves so the data stays readable: ``assignee`` / ``owner`` (engineer name →
    ``*_engineer_id``), ``task`` / ``parent`` / ``predecessor`` / ``successor`` (a live task
    name in the project → its id), ``component`` (a component's name in the project → its
    ``component_id``), and ``<date field>_weeks`` (weeks from today → that date field, e.g.
    ``target_date_weeks``). ``target`` names the live thing an update/resolve edits (a blocker
    is found by the task it sits on)."""

    # task | dependency | milestone | blocker | risk | outcome | decision | doc_reference |
    # code_binding | ...
    entity: str
    action: str = "create"  # create | update | resolve
    payload: dict[str, object] = field(default_factory=dict)
    target: str | None = None
    ref: str | None = None
    reason: str | None = None
    source_kind: str | None = None  # slack | email | meeting | jira | github | drive | ...
    source_label: str | None = None
    source_url: str | None = None


@dataclass(frozen=True)
class ProposalSpec:
    """An **open** change proposal awaiting review, scoped to one project — the review
    workspace's demo content (plan preview + change list)."""

    project_key: str
    title: str
    summary: str
    author_email: str
    origin: str = "claude-session"
    items: tuple[ProposalItemSpec, ...] = ()


@dataclass(frozen=True)
class Dataset:
    """One complete, self-contained demo narrative (people → initiatives → projects → extras).

    The loader is generic over this holder, so alternate datasets are pure data modules that
    build one of these (see ``ecommerce.py``); ``DATASETS`` in ``__init__`` registers them.
    """

    key: str
    name: str
    description: str
    users: tuple[DemoUser, ...]
    team_roles: tuple[str, ...]
    engineers: tuple[DemoEngineer, ...]
    availability: tuple[DemoAvailability, ...]
    allocations: tuple[tuple[str, str, float], ...]
    initiatives: tuple[InitiativeSpec, ...]
    projects: tuple[ProjectSpec, ...]
    cross_project_handoffs: tuple[tuple[tuple[str, str], tuple[str, str]], ...]
    scenarios: tuple[ScenarioSpec, ...]
    flagship_key: str
    baseline_inflight_task: str  # flagship task that slips after the baseline (variance)
    github_repo: str  # "owner/repo" of the flagship's PR cache
    jira_project_key: str
    jira_epic: tuple[str, str]  # (issue id, key) linked to the flagship project
    jira_task_keys: tuple[tuple[str, str, str], ...]  # (issue id, key, flagship task name)
    pull_requests: tuple[PullRequestSpec, ...]
    connections: Callable[[int], list[DemoConnection]]  # flagship project id → connections
    leadership_notes: tuple[LeadershipNoteSpec, ...] = ()
    teams: tuple[TeamSpec, ...] = ()
    proposals: tuple[ProposalSpec, ...] = ()
    # The planner who delegates the seeded agent work, switches intake and issues the agent
    # tokens the sessions ran under (docs/AGENT_EXECUTION.md).
    agent_owner_email: str | None = None
    rules: tuple[RuleSpec, ...] = ()  # working agreements + the Definition of Done
    webhooks: tuple[WebhookSpec, ...] = ()  # push starts and gate notifications (switched off)
    learning_suite: LearningSuiteSpec | None = None  # the link, connected, and its profiles
    knowledge: tuple[KnowledgePushSpec, ...] = ()  # the suite's knowledge index, as pushed
    review_notes: tuple[ReviewNoteSpec, ...] = ()  # reviews whose notes keep coming back
    features: tuple[FeatureSpec, ...] = ()  # the feature lifecycle's board and cockpits

    def accounts(self) -> list[DemoAccount]:
        return [DemoAccount(u.email, u.full_name, u.role.value, u.function.value)
                for u in self.users]
