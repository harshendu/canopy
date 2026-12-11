"""feature lifecycle

C2 of docs/LEARNING_SUITE.md (§4, §9): `productfeature` (a feature: one idea and what became
of it, keyed `<PROJECT>-F<n>`, its stage and state written only by
`lifecycle_service.record_stage`) and `featurestageevent` (every move of a feature, with the
exit checks as they stood and what was waived). `project.next_feature_number` hands out the
feature numbers; `spec`, `draftplan` and `architecturedecision` gain a nullable `feature_id`.

`docreference` gains `review_requested_at`, when the review of the version in review was asked
(the wait on its approval runs from it, so a check of the document no longer restarts the
wait): a document in review now takes its last change as the best date there is.

Portability: every closed set is VARCHAR, the idea's long fields, the reason and the source's
link are TEXT and never indexed, the unique keys are over a VARCHAR(267) (a feature key carries
the whole project key: 255 characters at most on MySQL, then `-F` and up to ten digits; 1,068
bytes under utf8mb4, within InnoDB's 3,072) and integers, the new timestamp is a naive UTC
DATETIME, and the added columns go through `batch_alter_table` with the default
`recreate='auto'` and named foreign keys. A feature's `epic_task_id` is a plain id:
a task names its spec and a spec its feature, so a key back to the task would close a cycle. The new members of `DocStage` (`verify`),
`DocLinkEntity` (`feature`) and `ProposalEntity` (`feature`) are VARCHAR values and need no
migration.

Data: the new built-in document kinds (`review`, `validation_report`, `feature_record`,
`rulebook`, `knowledge`) are added to the catalog where a kind of that key is not there yet (a
workspace's own kind of the same key is kept as it is). The built-in `qa` moves to the `verify`
stage on a new install only (one with no project yet): an existing install keeps its stage,
which a planner can change (§4.6, §18).

Revision ID: a084cb2a2301
Revises: 35b8d9b130b8
Create Date: 2026-12-10 21:56:34
"""

from datetime import UTC, datetime

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "a084cb2a2301"
down_revision = "35b8d9b130b8"
branch_labels = None
depends_on = None

_STR = sqlmodel.sql.sqltypes.AutoString
_FEATURE_TABLES = ("spec", "draftplan", "architecturedecision")

# (key, label, stage, expected, sort_order): between the kinds the catalog was seeded with
# (research 0 … rfc 50, qa 60, release 70, runbook 80, other 90). None is expected of every
# project: the verify and learn exit checks ask each feature for its validation report and its
# feature record.
_NEW_KINDS = (
    ("review", "Review", "build", False, 55),
    ("validation_report", "Validation report", "verify", False, 65),
    ("feature_record", "Feature record", "learn", False, 85),
    ("rulebook", "Rulebook", "learn", False, 86),
    ("knowledge", "Knowledge", "learn", False, 87),
)

_kind = sa.table(
    "dockinddef",
    sa.column("id", sa.Integer),
    sa.column("created_at", sa.DateTime),
    sa.column("updated_at", sa.DateTime),
    sa.column("key", sa.String),
    sa.column("label", sa.String),
    sa.column("stage", sa.String),
    sa.column("expected", sa.Boolean),
    sa.column("builtin", sa.Boolean),
    sa.column("sort_order", sa.Integer),
)
_project = sa.table("project", sa.column("id", sa.Integer))
_doc = sa.table(
    "docreference",
    sa.column("review_status", sa.String),
    sa.column("updated_at", sa.DateTime),
    sa.column("review_requested_at", sa.DateTime),
)


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)  # naive UTC, like `models/base.py:utcnow`


def upgrade() -> None:
    op.create_table(
        "productfeature",
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("key", _STR(length=267), nullable=False),
        sa.Column("title", _STR(length=200), nullable=False),
        sa.Column("idea", sa.Text(), nullable=True),
        sa.Column("for_whom", sa.Text(), nullable=True),
        sa.Column("why_now", sa.Text(), nullable=True),
        sa.Column("size", _STR(length=8), nullable=True),
        sa.Column("stage", _STR(length=16), nullable=False),
        sa.Column("state", _STR(length=16), nullable=False),
        sa.Column("stage_entered_at", sa.DateTime(), nullable=False),
        sa.Column("closed_at", sa.DateTime(), nullable=True),
        sa.Column("owner_engineer_id", sa.Integer(), nullable=True),
        sa.Column("epic_task_id", sa.Integer(), nullable=True),
        sa.Column("outcome_id", sa.Integer(), nullable=True),
        sa.Column("no_outcome", sa.Boolean(), nullable=False),
        sa.Column("source_kind", _STR(length=32), nullable=True),
        sa.Column("source_label", _STR(length=200), nullable=True),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["outcome_id"], ["outcome.id"]),
        sa.ForeignKeyConstraint(["owner_engineer_id"], ["engineer.id"]),
        sa.ForeignKeyConstraint(["project_id"], ["project.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key", name="uq_productfeature_key"),
        sa.UniqueConstraint("project_id", "number", name="uq_productfeature_number"),
    )
    op.create_index(
        op.f("ix_productfeature_project_id"), "productfeature", ["project_id"], unique=False
    )
    op.create_index(
        op.f("ix_productfeature_epic_task_id"), "productfeature", ["epic_task_id"], unique=False
    )

    op.create_table(
        "featurestageevent",
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("feature_id", sa.Integer(), nullable=False),
        sa.Column("at", sa.DateTime(), nullable=False),
        sa.Column("move", _STR(length=16), nullable=False),
        sa.Column("from_stage", _STR(length=16), nullable=True),
        sa.Column("to_stage", _STR(length=16), nullable=False),
        sa.Column("from_state", _STR(length=16), nullable=True),
        sa.Column("to_state", _STR(length=16), nullable=False),
        sa.Column("actor_kind", _STR(length=16), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("agent_token_id", sa.Integer(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("checks", sa.JSON(), nullable=True),
        sa.Column("waived", sa.JSON(), nullable=True),
        sa.Column("source", _STR(length=16), nullable=False),
        sa.ForeignKeyConstraint(["feature_id"], ["productfeature.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_featurestageevent_feature_at", "featurestageevent", ["feature_id", "at"],
        unique=False,
    )

    with op.batch_alter_table("project") as batch:
        batch.add_column(
            sa.Column("next_feature_number", sa.Integer(), nullable=False, server_default="1")
        )

    for table in _FEATURE_TABLES:
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column("feature_id", sa.Integer(), nullable=True))
            batch.create_index(f"ix_{table}_feature_id", ["feature_id"], unique=False)
            batch.create_foreign_key(
                f"fk_{table}_feature_id_productfeature", "productfeature",
                ["feature_id"], ["id"],
            )

    with op.batch_alter_table("docreference") as batch:
        batch.add_column(sa.Column("review_requested_at", sa.DateTime(), nullable=True))
    op.get_bind().execute(
        _doc.update()
        .where(_doc.c.review_status == "in_review")
        .values(review_requested_at=_doc.c.updated_at)
    )

    _seed_kinds()


def _seed_kinds() -> None:
    bind = op.get_bind()
    present = {row[0] for row in bind.execute(sa.select(_kind.c.key))}
    now = _now()
    rows = [
        {"created_at": now, "updated_at": now, "key": key, "label": label, "stage": stage,
         "expected": expected, "builtin": True, "sort_order": order}
        for key, label, stage, expected, order in _NEW_KINDS
        if key not in present
    ]
    if rows:
        bind.execute(_kind.insert(), rows)
    new_install = bind.execute(sa.select(_project.c.id).limit(1)).first() is None
    if new_install:
        bind.execute(
            _kind.update()
            .where(_kind.c.key == "qa", _kind.c.builtin.is_(True), _kind.c.stage == "build")
            .values(stage="verify", updated_at=now)
        )


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        _kind.update()
        .where(_kind.c.key == "qa", _kind.c.builtin.is_(True), _kind.c.stage == "verify")
        .values(stage="build", updated_at=_now())
    )
    bind.execute(
        _kind.delete().where(
            _kind.c.key.in_([k[0] for k in _NEW_KINDS]), _kind.c.builtin.is_(True)
        )
    )
    with op.batch_alter_table("docreference") as batch:
        batch.drop_column("review_requested_at")
    for table in reversed(_FEATURE_TABLES):
        with op.batch_alter_table(table) as batch:
            batch.drop_constraint(f"fk_{table}_feature_id_productfeature", type_="foreignkey")
            batch.drop_index(f"ix_{table}_feature_id")
            batch.drop_column("feature_id")
    with op.batch_alter_table("project") as batch:
        batch.drop_column("next_feature_number")
    op.drop_index("ix_featurestageevent_feature_at", table_name="featurestageevent")
    op.drop_table("featurestageevent")
    op.drop_index(op.f("ix_productfeature_epic_task_id"), table_name="productfeature")
    op.drop_index(op.f("ix_productfeature_project_id"), table_name="productfeature")
    op.drop_table("productfeature")
