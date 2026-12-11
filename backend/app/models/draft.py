"""Draft plans: a staging area for a proposed project plan the architect reviews before
any real work or Jira tickets exist.

Drafts are kept deliberately separate from live `Task`s so the Gantt/CPM/board never see
unreviewed work. Finalising a plan **creates Jira tickets** (content only — canopy never
owns ticket status); the next Jira sync then pulls those issues back as canopy `Task`s.
That keeps Jira the source of truth for tickets while letting the architect author and
review the plan here first.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Column, Text, UniqueConstraint
from sqlmodel import Field

from app.models.base import DependencyType, TaskType, TimestampMixin

# DraftPlan lifecycle: a plan under review, one whose tickets have been pushed, or one
# the architect has set aside. Status is canopy-local (it is not a Jira status).
DRAFT_PLAN_STATUSES = ("draft", "synced", "archived")


class DraftPlan(TimestampMixin, table=True):
    """A reviewable, not-yet-committed plan for a project."""

    id: int | None = Field(default=None, primary_key=True)
    project_id: int = Field(foreign_key="project.id", index=True)
    title: str
    description: str | None = Field(default=None, sa_column=Column(Text))
    status: str = "draft"  # draft | synced | archived
    # free-text note on where the plan came from (doc/PRD/url)
    source: str | None = Field(default=None, sa_column=Column(Text))
    synced_at: datetime | None = None  # when its tickets were last pushed to Jira
    # The tracked design doc the plan was drafted from, and the version read (§V9). Finalising
    # links the doc to the created tasks (native) or cites it in the tickets (mirrored).
    source_doc_id: int | None = Field(default=None, foreign_key="docreference.id")
    source_doc_version: str | None = Field(default=None, max_length=64)
    # The feature this plan delivers (docs/LEARNING_SUITE.md §4.2): finalising it is the plan
    # stage's exit check.
    feature_id: int | None = Field(default=None, foreign_key="productfeature.id", index=True)
    # Finalise and delegate (docs/LEARNING_SUITE.md §5.3): a mirrored plan's tasks exist only
    # once the sync brings its items back, so the plan keeps the person's "delegate" until the
    # reconciliation links them, and who asked (a plain id, audit metadata).
    delegate_on_link: bool = False
    finalized_by_user_id: int | None = None
    # What linking its tasks could not do, latest last (`[{"at", "source", "text"}]`, capped):
    # the finalise's notes, then each reconciliation's, which has no one to answer.
    link_notes: list[dict[str, Any]] | None = Field(default=None, sa_column=Column(JSON))


class DraftTask(TimestampMixin, table=True):
    """A proposed work item inside a DraftPlan. Mirrors a Task's planning shape but is freely
    editable during review and never scheduled. `jira_*` are set once the item is pushed."""

    id: int | None = Field(default=None, primary_key=True)
    plan_id: int = Field(foreign_key="draftplan.id", index=True)
    parent_id: int | None = Field(default=None, foreign_key="drafttask.id", index=True)
    name: str
    description: str | None = Field(default=None, sa_column=Column(Text))
    type: TaskType = Field(default=TaskType.task)  # task | summary (epic/phase) | milestone
    estimate_days: int = 1  # canopy duration sense (working days)
    story_points: float | None = None  # pushed to the tracker's estimate field
    sort_order: int = 0

    # Where finalising put it: an item in a tracker (`external_*`), or a native canopy task
    # (`task_id`). Either makes a re-finalise an update rather than a duplicate.
    external_provider: str | None = None
    external_id: str | None = None
    external_key: str | None = None
    task_id: int | None = Field(default=None, foreign_key="task.id")
    # C3 (docs/LEARNING_SUITE.md §5.3): the spec story it delivers, and a development profile
    # for the task it becomes (applied only while the learning suite is connected).
    story_id: int | None = Field(default=None, foreign_key="specstory.id", index=True)
    profile: dict | None = Field(default=None, sa_column=Column(JSON))
    # What a person approved when they finalised a mirrored plan (§5.3): when, and a digest of
    # this draft task's id, item, story and profile. The reconciliation acts for that person
    # (delegation, the profile) only on a draft task still so, and only on a task a sync made
    # of its item after this. Any later edit, dependency change or recorded push clears it.
    finalise_approved_at: datetime | None = None
    finalise_digest: str | None = Field(default=None, max_length=64)


class DraftDependency(TimestampMixin, table=True):
    """A dependency between two draft tasks of one plan (typed FS/SS/FF/SF with a lag, as a
    `Dependency`). Finalising makes it a `Dependency` between the tasks they became — canopy's
    own, never a tracker's link."""

    __table_args__ = (
        UniqueConstraint("predecessor_id", "successor_id", name="uq_draftdependency_pair"),
    )

    id: int | None = Field(default=None, primary_key=True)
    plan_id: int = Field(foreign_key="draftplan.id", index=True)
    predecessor_id: int = Field(foreign_key="drafttask.id")
    successor_id: int = Field(foreign_key="drafttask.id", index=True)
    type: str = Field(default=DependencyType.FS.value, max_length=2)  # DependencyType
    lag: int = 0  # working days
