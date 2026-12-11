"""requirements as records

C3 of docs/LEARNING_SUITE.md (§5, §9): requirements as records of their own.

- `specstory` — a story on a spec, with its feature-local reference (`S-2`, unique per spec),
  its narrative, priority and order, and its task once the plan makes one.
- `speccriterion` gains its story (none = feature-wide), its reference (`AC-2.1`, unique per
  spec over a nullable column: criteria made before C3 keep none), kind, priority, where the
  design meets it, the evidence behind its verdict and who set the verdict when.
- `criterionevent` — each change of a criterion's verdict or evidence (who, when, from where).
- `drafttask` gains the story it delivers, a profile for the task it becomes, and what a person
  approved when they finalised a mirrored plan (when, and a digest of the draft task as it
  was); `draftdependency` holds the typed dependencies between a plan's draft tasks;
  `draftplan` remembers a person's "delegate" until a mirrored plan's tasks are linked, who
  asked, and the latest notes on what linking could not do.
- `clientref` — a client's references (`namespace`, `entity_type`, `ref`, unique), so a
  session can send a record twice without making two.

Portability: every closed set is VARCHAR, long text and links are TEXT and never indexed, the
unique keys are over VARCHAR(128) references (VARCHAR(64) namespaces) and integers, the new
timestamps are naive UTC, and the added columns go through `batch_alter_table` with the
default `recreate='auto'` and named foreign keys. A story's `draft_task_id` is a plain id: a
draft task names its story, so a key back would close a cycle. Existing criteria take the kind
`functional`, and existing plans delegate nothing.

Revision ID: 90456e0a1134
Revises: a084cb2a2301
Create Date: 2026-12-11 02:11:55
"""

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "90456e0a1134"
down_revision = "a084cb2a2301"
branch_labels = None
depends_on = None

_STR = sqlmodel.sql.sqltypes.AutoString


def upgrade() -> None:
    op.create_table(
        "clientref",
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("namespace", _STR(length=64), nullable=False),
        sa.Column("entity_type", _STR(length=32), nullable=False),
        sa.Column("ref", _STR(length=128), nullable=False),
        sa.Column("entity_id", sa.Integer(), nullable=False),
        sa.Column("created_by_user_id", sa.Integer(), nullable=False),
        sa.Column("agent_token_id", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("namespace", "entity_type", "ref", name="uq_clientref_ref"),
    )
    op.create_index(
        "ix_clientref_entity", "clientref", ["entity_type", "entity_id"], unique=False
    )
    op.create_table(
        "specstory",
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("spec_id", sa.Integer(), nullable=False),
        sa.Column("ref", _STR(length=128), nullable=False),
        sa.Column("title", _STR(length=300), nullable=False),
        sa.Column("narrative", sa.Text(), nullable=True),
        sa.Column("priority", _STR(length=16), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=True),
        sa.Column("draft_task_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["spec_id"], ["spec.id"], name="fk_specstory_spec_id_spec"),
        sa.ForeignKeyConstraint(["task_id"], ["task.id"], name="fk_specstory_task_id_task"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("spec_id", "ref", name="uq_specstory_ref"),
    )
    op.create_index(op.f("ix_specstory_spec_id"), "specstory", ["spec_id"], unique=False)
    op.create_index(op.f("ix_specstory_task_id"), "specstory", ["task_id"], unique=False)
    op.create_table(
        "criterionevent",
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("criterion_id", sa.Integer(), nullable=False),
        sa.Column("at", sa.DateTime(), nullable=False),
        sa.Column("from_status", _STR(length=16), nullable=True),
        sa.Column("to_status", _STR(length=16), nullable=False),
        sa.Column("evidence_url", sa.Text(), nullable=True),
        sa.Column("evidence_note", sa.Text(), nullable=True),
        sa.Column("case_refs", sa.JSON(), nullable=True),
        sa.Column("actor_kind", _STR(length=16), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("agent_token_id", sa.Integer(), nullable=True),
        sa.Column("claim_id", sa.Integer(), nullable=True),
        sa.Column("source", _STR(length=16), nullable=False),
        sa.ForeignKeyConstraint(
            ["criterion_id"], ["speccriterion.id"],
            name="fk_criterionevent_criterion_id_speccriterion",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_criterionevent_criterion_at", "criterionevent", ["criterion_id", "at"],
        unique=False,
    )
    with op.batch_alter_table("speccriterion") as batch:
        batch.add_column(sa.Column("story_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("ref", _STR(length=128), nullable=True))
        batch.add_column(
            sa.Column("kind", _STR(length=16), nullable=False, server_default="functional")
        )
        batch.add_column(sa.Column("priority", _STR(length=16), nullable=True))
        batch.add_column(sa.Column("design_ref", _STR(length=300), nullable=True))
        batch.add_column(sa.Column("evidence_url", sa.Text(), nullable=True))
        batch.add_column(sa.Column("evidence_note", sa.Text(), nullable=True))
        batch.add_column(sa.Column("case_refs", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("verified_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("verified_by_kind", _STR(length=16), nullable=True))
        batch.add_column(sa.Column("verified_by_user_id", sa.Integer(), nullable=True))
        batch.create_index("ix_speccriterion_story_id", ["story_id"], unique=False)
        batch.create_unique_constraint("uq_speccriterion_ref", ["spec_id", "ref"])
        batch.create_foreign_key(
            "fk_speccriterion_story_id_specstory", "specstory", ["story_id"], ["id"]
        )
    with op.batch_alter_table("drafttask") as batch:
        batch.add_column(sa.Column("story_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("profile", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("finalise_approved_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("finalise_digest", _STR(length=64), nullable=True))
        batch.create_index("ix_drafttask_story_id", ["story_id"], unique=False)
        batch.create_foreign_key(
            "fk_drafttask_story_id_specstory", "specstory", ["story_id"], ["id"]
        )
    with op.batch_alter_table("draftplan") as batch:
        batch.add_column(
            sa.Column("delegate_on_link", sa.Boolean(), nullable=False,
                      server_default=sa.false())
        )
        batch.add_column(sa.Column("finalized_by_user_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("link_notes", sa.JSON(), nullable=True))
    op.create_table(
        "draftdependency",
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("plan_id", sa.Integer(), nullable=False),
        sa.Column("predecessor_id", sa.Integer(), nullable=False),
        sa.Column("successor_id", sa.Integer(), nullable=False),
        sa.Column("type", _STR(length=2), nullable=False),
        sa.Column("lag", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["plan_id"], ["draftplan.id"], name="fk_draftdependency_plan_id_draftplan"
        ),
        sa.ForeignKeyConstraint(
            ["predecessor_id"], ["drafttask.id"],
            name="fk_draftdependency_predecessor_id_drafttask",
        ),
        sa.ForeignKeyConstraint(
            ["successor_id"], ["drafttask.id"], name="fk_draftdependency_successor_id_drafttask"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("predecessor_id", "successor_id", name="uq_draftdependency_pair"),
    )
    op.create_index(
        op.f("ix_draftdependency_plan_id"), "draftdependency", ["plan_id"], unique=False
    )
    op.create_index(
        op.f("ix_draftdependency_successor_id"), "draftdependency", ["successor_id"],
        unique=False,
    )


def downgrade() -> None:
    # Dropping a table drops its indexes; dropping one of them first fails on MySQL/MariaDB
    # when it backs a foreign key. The columns that name a story go before the stories.
    op.drop_table("draftdependency")
    with op.batch_alter_table("draftplan") as batch:
        batch.drop_column("link_notes")
        batch.drop_column("finalized_by_user_id")
        batch.drop_column("delegate_on_link")
    with op.batch_alter_table("drafttask") as batch:
        batch.drop_constraint("fk_drafttask_story_id_specstory", type_="foreignkey")
        batch.drop_index("ix_drafttask_story_id")
        batch.drop_column("finalise_digest")
        batch.drop_column("finalise_approved_at")
        batch.drop_column("profile")
        batch.drop_column("story_id")
    op.drop_table("criterionevent")
    with op.batch_alter_table("speccriterion") as batch:
        batch.drop_constraint("fk_speccriterion_story_id_specstory", type_="foreignkey")
        batch.drop_constraint("uq_speccriterion_ref", type_="unique")
        batch.drop_index("ix_speccriterion_story_id")
        for column in ("verified_by_user_id", "verified_by_kind", "verified_at", "case_refs",
                       "evidence_note", "evidence_url", "design_ref", "priority", "kind", "ref",
                       "story_id"):
            batch.drop_column(column)
    op.drop_table("specstory")
    op.drop_table("clientref")
