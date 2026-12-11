from datetime import date

from sqlalchemy import JSON, Column, Text, UniqueConstraint
from sqlmodel import Field

from app.models.base import (
    ADRCommentKind,
    ADRStatus,
    Reversibility,
    TimestampMixin,
)


class ArchitectureComponent(TimestampMixin, table=True):
    id: int | None = Field(default=None, primary_key=True)
    project_id: int = Field(foreign_key="project.id", index=True)
    name: str
    kind: str = "service"  # service | module | datastore | external | ui
    description: str | None = Field(default=None, sa_column=Column(Text))
    repo_url: str | None = None
    owner_engineer_id: int | None = Field(default=None, foreign_key="engineer.id")
    criticality: str | None = None  # low | med | high
    tier: str | None = None  # presentation | business | data | infra
    observability_url: str | None = None  # dashboard / trace link


class ComponentLink(TimestampMixin, table=True):
    """A directed relationship between two architecture components (the system map edges)."""

    __table_args__ = (UniqueConstraint("source_id", "target_id", name="uq_component_link"),)

    id: int | None = Field(default=None, primary_key=True)
    source_id: int = Field(foreign_key="architecturecomponent.id", index=True)
    target_id: int = Field(foreign_key="architecturecomponent.id", index=True)
    kind: str = "depends_on"  # depends_on | calls | publishes_to | reads_from


class ArchitectureDecision(TimestampMixin, table=True):
    """An ADR — a first-class *decision*, with a supersession chain, PR links, a review
    lifecycle, and a comment thread. The decision (not the task) is the architect's unit
    of work; tasks can be blocked on an ADR reaching `accepted`."""

    id: int | None = Field(default=None, primary_key=True)
    project_id: int = Field(foreign_key="project.id", index=True)
    number: int  # sequential within a project, e.g. ADR-0007
    title: str
    status: ADRStatus = Field(default=ADRStatus.proposed)
    context: str | None = Field(default=None, sa_column=Column(Text))
    decision: str | None = Field(default=None, sa_column=Column(Text))
    consequences: str | None = Field(default=None, sa_column=Column(Text))
    alternatives: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    reversibility: Reversibility | None = None
    decision_owner_id: int | None = Field(default=None, foreign_key="engineer.id")
    proposed_by_id: int | None = Field(default=None, foreign_key="engineer.id")
    decide_by: date | None = None  # required while status is `deferred`
    rfc_url: str | None = None  # optional link to an external RFC doc (Drive/repo)
    supersedes_id: int | None = Field(default=None, foreign_key="architecturedecision.id")
    pr_links: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    # The feature whose design stage made this decision (docs/LEARNING_SUITE.md §4.2).
    feature_id: int | None = Field(default=None, foreign_key="productfeature.id", index=True)


class ADRComponentLink(TimestampMixin, table=True):
    """M:N link between ADRs and the components they affect."""

    adr_id: int = Field(foreign_key="architecturedecision.id", primary_key=True)
    component_id: int = Field(foreign_key="architecturecomponent.id", primary_key=True)


class TaskComponentLink(TimestampMixin, table=True):
    """M:N link between tasks and the architecture components they touch — how the work brief
    finds the decisions that govern a task before any code exists (docs/AGENT_EXECUTION.md §7)."""

    task_id: int = Field(foreign_key="task.id", primary_key=True)
    component_id: int = Field(foreign_key="architecturecomponent.id", primary_key=True)


class ADRStakeholder(TimestampMixin, table=True):
    """An engineer who must review an ADR (their latest comment carries their decision)."""

    adr_id: int = Field(foreign_key="architecturedecision.id", primary_key=True)
    engineer_id: int = Field(foreign_key="engineer.id", primary_key=True)


class ADRComment(TimestampMixin, table=True):
    """A message on an ADR's thread. `kind` doubles as a formal review action when an
    engineer approves / requests changes / rejects (plain `comment` otherwise)."""

    id: int | None = Field(default=None, primary_key=True)
    adr_id: int = Field(foreign_key="architecturedecision.id", index=True)
    engineer_id: int | None = Field(default=None, foreign_key="engineer.id")
    author_name: str | None = None  # fallback label when no engineer is linked
    body: str = Field(sa_column=Column(Text, nullable=False))
    kind: ADRCommentKind = Field(default=ADRCommentKind.comment)


class ComponentCodeBinding(TimestampMixin, table=True):
    """Where a component lives in code — the linchpin for drift detection. A component
    can have several bindings (e.g. a service split across paths)."""

    id: int | None = Field(default=None, primary_key=True)
    component_id: int = Field(foreign_key="architecturecomponent.id", index=True)
    connection_id: int | None = Field(default=None, foreign_key="connection.id")
    repo: str | None = None  # owner/repo (defaults to the connection's configured repo)
    path_glob: str  # e.g. "backend/app/services/**"
    module_prefix: str | None = None  # e.g. "app.services" — maps imports back to this component


class DriftEvent(TimestampMixin, table=True):
    """A detected divergence between the declared architecture and the code (or the
    decision record). Triaged via the drift queue; reconciliation sets `status`."""

    id: int | None = Field(default=None, primary_key=True)
    project_id: int = Field(foreign_key="project.id", index=True)
    kind: str  # unexpected_dependency | dead_dependency | unimplemented_adr | implicit_decision
    rule_key: str = Field(index=True)  # stable id for dedupe + suppression
    summary: str = Field(sa_column=Column(Text, nullable=False))
    detail: str | None = Field(default=None, sa_column=Column(Text))
    # PR/commit reference, when known
    suspected_cause: str | None = Field(default=None, sa_column=Column(Text))
    affected_component_ids: list[int] = Field(default_factory=list, sa_column=Column(JSON))
    status: str = "open"  # open | accepted | rejected | false_positive


class DriftSuppression(TimestampMixin, table=True):
    """A per-project rule the detector learns to ignore (from `false_positive` triage)."""

    id: int | None = Field(default=None, primary_key=True)
    project_id: int = Field(foreign_key="project.id", index=True)
    rule_key: str = Field(index=True)


class DriftScan(TimestampMixin, table=True):
    """A log entry per drift scan, so 'scanned and clean' is distinguishable from 'never
    scanned'. `created_at` is when the scan ran; powers the drift staleness signal (scan_due)."""

    id: int | None = Field(default=None, primary_key=True)
    project_id: int = Field(foreign_key="project.id", index=True)
    finding_count: int = 0


class ADRFitnessFunction(TimestampMixin, table=True):
    """A machine-checkable assertion attached to an ADR — a dependency rule over the component
    graph that the drift scan evaluates. `forbid`: the source must NOT depend on the target;
    `require`: it MUST. A violation on an *accepted* ADR is the strongest drift signal."""

    id: int | None = Field(default=None, primary_key=True)
    adr_id: int = Field(foreign_key="architecturedecision.id", index=True)
    kind: str = "forbid"  # forbid | require
    source_component_id: int = Field(foreign_key="architecturecomponent.id")
    target_component_id: int = Field(foreign_key="architecturecomponent.id")
    description: str | None = Field(default=None, sa_column=Column(Text))
