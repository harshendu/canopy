"""The feature lifecycle — docs/LEARNING_SUITE.md §4.

* `ProductFeature` — one idea and what became of it: its requirements, its design, its plan,
  its stories and what was learned. "Feature" on screen; `ProductFeature` in code, because
  canopy already calls its gates "features" (`FeatureFlag`). Its key is `<PROJECT>-F<n>`, from
  `Project.next_feature_number`. `stage` and `state` are written ONLY by
  `lifecycle_service.record_stage` (`tests/test_lifecycle_single_writer.py`), which also
  appends the stage event.
* `FeatureStageEvent` — every move of a feature: who made it, why, the exit checks as they
  stood, and what was waived and by whom. Append-only.

The exit checks are computed and never stored (`app/services/lifecycle.py`, pure).
"""

from datetime import datetime

from sqlalchemy import JSON, Column, Index, Text, UniqueConstraint
from sqlmodel import Field

from app.models.base import (
    ActorKind,
    FeatureMove,
    FeatureState,
    LifecycleStage,
    MoveSource,
    TimestampMixin,
    utcnow,
)

# A feature key carries its project's whole key (never cut, so two projects whose keys share a
# beginning keep apart): the longest project key MySQL holds (`project.key` is an unbounded
# string, VARCHAR(255) there), then `-F` and up to ten digits. 1,068 bytes under utf8mb4, within
# InnoDB's 3,072-byte index limit.
PROJECT_KEY_LIMIT = 255
FEATURE_KEY_LIMIT = PROJECT_KEY_LIMIT + len("-F") + 10
FEATURE_TITLE_LIMIT = 200


class ProductFeature(TimestampMixin, table=True):
    __table_args__ = (
        UniqueConstraint("key", name="uq_productfeature_key"),
        UniqueConstraint("project_id", "number", name="uq_productfeature_number"),
    )

    id: int | None = Field(default=None, primary_key=True)
    project_id: int = Field(foreign_key="project.id", index=True)
    number: int
    key: str = Field(max_length=FEATURE_KEY_LIMIT)  # <PROJECT>-F<n>
    title: str = Field(max_length=FEATURE_TITLE_LIMIT)
    # The idea, in the owner's words: the problem, who has it, why now.
    idea: str | None = Field(default=None, sa_column=Column(Text))
    for_whom: str | None = Field(default=None, sa_column=Column(Text))
    why_now: str | None = Field(default=None, sa_column=Column(Text))
    size: str | None = Field(default=None, max_length=8)  # FeatureSize, a guess
    stage: str = Field(default=LifecycleStage.idea.value, max_length=16)  # LifecycleStage
    state: str = Field(default=FeatureState.active.value, max_length=16)  # FeatureState
    stage_entered_at: datetime = Field(default_factory=utcnow)
    closed_at: datetime | None = None
    # The accountable person, as on projects and initiatives.
    owner_engineer_id: int | None = Field(default=None, foreign_key="engineer.id")
    # The epic (a summary task) once the plan has made it, or a sync has brought it back. A
    # plain id, not a foreign key: a task names its spec and a spec its feature, so a key here
    # would close a cycle the table sort of a full delete cannot resolve. `cascade.py` nulls it
    # when the task goes.
    epic_task_id: int | None = Field(default=None, index=True)
    # The bet it serves; `no_outcome` is the owner saying it serves none (the idea's check).
    outcome_id: int | None = Field(default=None, foreign_key="outcome.id")
    no_outcome: bool = False
    # Where the idea came from, as on proposal items (a thread, a meeting, a document).
    source_kind: str | None = Field(default=None, max_length=32)
    source_label: str | None = Field(default=None, max_length=200)
    source_url: str | None = Field(default=None, sa_column=Column(Text))
    created_by_user_id: int | None = None  # audit metadata, a plain id


class FeatureStageEvent(TimestampMixin, table=True):
    __table_args__ = (Index("ix_featurestageevent_feature_at", "feature_id", "at"),)

    id: int | None = Field(default=None, primary_key=True)
    feature_id: int = Field(foreign_key="productfeature.id")
    at: datetime = Field(default_factory=utcnow)
    move: str = Field(default=FeatureMove.advanced.value, max_length=16)  # FeatureMove
    from_stage: str | None = Field(default=None, max_length=16)
    to_stage: str = Field(max_length=16)
    from_state: str | None = Field(default=None, max_length=16)
    to_state: str = Field(default=FeatureState.active.value, max_length=16)
    # Who: a person, an agent token acting for one, or canopy following the stories. Plain ids
    # (audit metadata), so the history never blocks deleting a user or revoking a token.
    actor_kind: str = Field(default=ActorKind.human.value, max_length=16)
    user_id: int | None = None
    agent_token_id: int | None = None
    reason: str | None = Field(default=None, sa_column=Column(Text))
    # The stage's exit checks as they stood: [{key, class, status, effort, blocks, detail}].
    checks: list = Field(default_factory=list, sa_column=Column(JSON))
    # What was waived and by whom: [{check, stage, reason, kind: waiver | go_on, by_user_id}].
    waived: list = Field(default_factory=list, sa_column=Column(JSON))
    source: str = Field(default=MoveSource.api.value, max_length=16)  # MoveSource
