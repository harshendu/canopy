"""Specs — intent as the source of truth (docs/AI_NATIVE_EXECUTION.md) — and, from C3, the
requirements as records (docs/LEARNING_SUITE.md §5):

* `Spec` — the problem, its context and what is out of scope.
* `SpecStory` — a story on a spec ("As a … I want … so that …"), with its feature-local reference
  (`S-2`) and, once the plan makes one, its task. A spec without stories works as before.
* `SpecCriterion` — one checkable acceptance criterion: a story's, or feature-wide (no story, the
  suite's story 0), with its reference (`AC-2.1`), kind, priority, where the design meets it, and
  the evidence behind its verdict. `status` is written ONLY by `specs.set_criterion_status`
  (`tests/test_criterion_single_writer.py`), which appends the `CriterionEvent`.
* `CriterionEvent` — each change of a criterion's verdict or evidence: who, when, from where.
"""

from datetime import datetime

from sqlalchemy import JSON, Column, Index, Text, UniqueConstraint
from sqlmodel import Field

from app.models.base import (
    CriterionKind,
    CriterionSource,
    CriterionStatus,
    SpecStatus,
    StoryPriority,
    TimestampMixin,
    utcnow,
)

# A reference a person or a session gives a story or a criterion (`S-2`, `AC-2.1`), or a client
# reference (`acme/pay:PAY-F3:AC-2.1`): VARCHAR(128), so the unique keys fit MySQL's index limit.
REF_LIMIT = 128
STORY_TITLE_LIMIT = 300
DESIGN_REF_LIMIT = 300
# A verdict's evidence is bounded, so a criterion's history stays readable: a link, a note, and
# up to 100 validation cases of up to REF_LIMIT characters each.
EVIDENCE_URL_LIMIT = 2048
EVIDENCE_NOTE_LIMIT = 4000
CASE_REFS_LIMIT = 100


class Spec(TimestampMixin, table=True):
    """A specification — *intent as the source of truth* for a slice of work.

    Spec-driven development: the architect/PM states the problem and explicit, checkable
    **acceptance criteria** before work begins; tasks implement it (`Task.spec_id`), and an
    agent self-audits each criterion against the implementation. Source docs (PRD / design)
    live in the document graph (§V) or link via `source_url`; the governing decision links via
    `adr_id`. This is the intent end of the spine in `docs/AI_NATIVE_EXECUTION.md`.
    """

    id: int | None = Field(default=None, primary_key=True)
    project_id: int = Field(foreign_key="project.id", index=True)
    title: str
    problem: str = Field(sa_column=Column(Text, nullable=False))  # the problem / intent
    context: str | None = Field(default=None, sa_column=Column(Text))
    out_of_scope: str | None = Field(default=None, sa_column=Column(Text))
    status: SpecStatus = Field(default=SpecStatus.draft, index=True)
    owner_engineer_id: int | None = Field(default=None, foreign_key="engineer.id")
    adr_id: int | None = Field(default=None, foreign_key="architecturedecision.id")
    source_url: str | None = Field(default=None, sa_column=Column(Text))  # PRD / design link
    # The feature whose requirements this spec states (docs/LEARNING_SUITE.md §4.2).
    feature_id: int | None = Field(default=None, foreign_key="productfeature.id", index=True)


class SpecCriterion(TimestampMixin, table=True):
    """One acceptance criterion of a `Spec` — the checkable unit the agent self-audits."""

    __table_args__ = (UniqueConstraint("spec_id", "ref", name="uq_speccriterion_ref"),)

    id: int | None = Field(default=None, primary_key=True)
    spec_id: int = Field(foreign_key="spec.id", index=True)
    text: str = Field(sa_column=Column(Text, nullable=False))
    status: CriterionStatus = Field(default=CriterionStatus.open)
    verification: str | None = Field(default=None, sa_column=Column(Text))  # how it was checked
    sort_order: int = 0
    # C3 (docs/LEARNING_SUITE.md §5.2). The story it belongs to; none = feature-wide.
    story_id: int | None = Field(default=None, foreign_key="specstory.id", index=True)
    # `AC-2.1`, unique per spec; criteria made before C3 keep none (several NULLs are allowed).
    ref: str | None = Field(default=None, max_length=REF_LIMIT)
    kind: str = Field(default=CriterionKind.functional.value, max_length=16)  # CriterionKind
    priority: str | None = Field(default=None, max_length=16)  # StoryPriority; none = its story's
    # Where the design meets it: a section, a decision (`D-1`, `ADR-0012`). `criteria_mapped`.
    design_ref: str | None = Field(default=None, max_length=DESIGN_REF_LIMIT)
    # What showed the verdict: a link (an evidence folder, a report), a note, validation cases.
    evidence_url: str | None = Field(default=None, sa_column=Column(Text))
    evidence_note: str | None = Field(default=None, sa_column=Column(Text))
    case_refs: list = Field(default_factory=list, sa_column=Column(JSON))
    verified_at: datetime | None = None
    verified_by_kind: str | None = Field(default=None, max_length=16)  # ActorKind
    verified_by_user_id: int | None = None  # audit metadata, a plain id


class SpecStory(TimestampMixin, table=True):
    """A story on a spec (docs/LEARNING_SUITE.md §5.1): requirements exist before any task does,
    so a story is a record of its own, linked to its task once the plan makes one."""

    __table_args__ = (UniqueConstraint("spec_id", "ref", name="uq_specstory_ref"),)

    id: int | None = Field(default=None, primary_key=True)
    spec_id: int = Field(foreign_key="spec.id", index=True)
    ref: str = Field(max_length=REF_LIMIT)  # the feature-local id, `S-2`
    title: str = Field(max_length=STORY_TITLE_LIMIT)
    narrative: str | None = Field(default=None, sa_column=Column(Text))  # As a … I want … so that …
    priority: str = Field(default=StoryPriority.must.value, max_length=16)  # StoryPriority
    sort_order: int = 0
    task_id: int | None = Field(default=None, foreign_key="task.id", index=True)
    # The draft task that became its task. A plain id, not a foreign key: a draft task names its
    # story, so a key back would close a cycle the table sort of a full delete cannot order.
    draft_task_id: int | None = None


class CriterionEvent(TimestampMixin, table=True):
    """One change of a criterion's verdict or evidence. Append-only; written with the verdict by
    `specs.set_criterion_status`."""

    __table_args__ = (Index("ix_criterionevent_criterion_at", "criterion_id", "at"),)

    id: int | None = Field(default=None, primary_key=True)
    criterion_id: int = Field(foreign_key="speccriterion.id")
    at: datetime = Field(default_factory=utcnow)
    from_status: str | None = Field(default=None, max_length=16)
    to_status: str = Field(max_length=16)
    evidence_url: str | None = Field(default=None, sa_column=Column(Text))
    evidence_note: str | None = Field(default=None, sa_column=Column(Text))
    case_refs: list = Field(default_factory=list, sa_column=Column(JSON))
    # Who: a person, an agent token acting for one, or canopy. Plain ids (audit metadata), so
    # the history never blocks deleting a user, revoking a token or ending a claim.
    actor_kind: str = Field(max_length=16)  # ActorKind
    user_id: int | None = None
    agent_token_id: int | None = None
    claim_id: int | None = None
    source: str = Field(default=CriterionSource.update.value, max_length=16)  # CriterionSource
