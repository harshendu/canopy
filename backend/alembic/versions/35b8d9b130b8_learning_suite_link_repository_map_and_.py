"""learning suite link, repository map and development profiles

C1 of docs/LEARNING_SUITE.md (§2, §3, §9.1): `suitelink` (the learning-suite link and its last
handshake; at most one row, kept so by the unique `link_key`), `projectrepository` (the
repositories a project's code lives in, with path prefixes for a monorepo) and `devprofile` (a
project's or a task's development profile, scoped polymorphically like the risk register; a
feature's comes with C2 and needs no migration). Additive only: three new tables. Every closed
set is VARCHAR, every list or map is JSON, `rulebook_url` is TEXT, and the unique keys are over
short VARCHARs and integers, so they fit MySQL's index limit under utf8mb4. The new
`proposalitem.entity_type` member (`dev_profile`) and `workevent.kind` member (`profile_waived`)
are VARCHAR values and need no migration.

Revision ID: 35b8d9b130b8
Revises: f4a5b6c7d8e9
Create Date: 2026-12-10 18:53:49
"""

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "35b8d9b130b8"
down_revision = "f4a5b6c7d8e9"
branch_labels = None
depends_on = None

_STR = sqlmodel.sql.sqltypes.AutoString


def upgrade() -> None:
    op.create_table(
        "devprofile",
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("scope_level", _STR(length=16), nullable=False),
        sa.Column("scope_id", sa.Integer(), nullable=False),
        sa.Column("effort", _STR(length=16), nullable=True),
        sa.Column("stages", sa.JSON(), nullable=True),
        sa.Column("kits", sa.JSON(), nullable=True),
        sa.Column("skip", sa.JSON(), nullable=True),
        sa.Column("lead", _STR(length=64), nullable=True),
        sa.Column("minimum", sa.JSON(), nullable=True),
        sa.Column("required", sa.JSON(), nullable=True),
        sa.Column("verify_on", sa.JSON(), nullable=True),
        sa.Column("note", _STR(length=200), nullable=True),
        sa.Column("updated_by_user_id", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("scope_level", "scope_id", name="uq_devprofile_scope"),
    )
    op.create_index(op.f("ix_devprofile_scope_id"), "devprofile", ["scope_id"], unique=False)

    op.create_table(
        "suitelink",
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("link_key", _STR(length=32), nullable=False),
        sa.Column("mode", _STR(length=16), nullable=False),
        sa.Column("enabled_by_user_id", sa.Integer(), nullable=True),
        sa.Column("enabled_at", sa.DateTime(), nullable=True),
        sa.Column("suite_name", _STR(length=64), nullable=True),
        sa.Column("suite_version", _STR(length=32), nullable=True),
        sa.Column("contract_version", _STR(length=16), nullable=True),
        sa.Column("vocabulary", sa.JSON(), nullable=True),
        sa.Column("vocabulary_changed_at", sa.DateTime(), nullable=True),
        sa.Column("vocabulary_change", sa.JSON(), nullable=True),
        sa.Column("rulebook_url", sa.Text(), nullable=True),
        sa.Column("last_handshake_at", sa.DateTime(), nullable=True),
        sa.Column("last_handshake_user_id", sa.Integer(), nullable=True),
        sa.Column("last_handshake_session", _STR(length=200), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("link_key", name="uq_suitelink_link_key"),
    )

    op.create_table(
        "projectrepository",
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("repo", _STR(length=200), nullable=False),
        sa.Column("paths", sa.JSON(), nullable=True),
        sa.Column("is_primary", sa.Boolean(), nullable=False),
        sa.Column("added_by_user_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["project.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "repo", name="uq_projectrepository_repo"),
    )
    op.create_index(
        op.f("ix_projectrepository_project_id"), "projectrepository", ["project_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_projectrepository_repo"), "projectrepository", ["repo"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_projectrepository_repo"), table_name="projectrepository")
    op.drop_index(op.f("ix_projectrepository_project_id"), table_name="projectrepository")
    op.drop_table("projectrepository")
    op.drop_table("suitelink")
    op.drop_index(op.f("ix_devprofile_scope_id"), table_name="devprofile")
    op.drop_table("devprofile")
