"""every session a claim passed through, and why a pull request is a task's

The review of C4 (docs/LEARNING_SUITE.md §16.9):

* `workclaim.session_refs` — every session that worked under a claim beside the one that made
  it (a held claim handed back to another session, or one acting on it), so `distinct_actor` by
  session compares against each of them (§6.2).
* `pullrequest.link_basis` — `keys` (the sync matched the task's key; NULL for every earlier
  row means the same) or `named` (a session's hand-off named it, not yet corroborated by the
  sync). Keys win; a named link satisfies a bare `pr_linked` only (§6.4).

Portability: a nullable JSON column and a nullable VARCHAR(16), added through
`batch_alter_table` with the default `recreate='auto'` (SQLite rebuilds, PostgreSQL and
MySQL/MariaDB alter in place). No data moves.

Revision ID: b7c4e19a2d6f
Revises: 8d5e021fef9a
Create Date: 2026-12-12 03:10:00
"""

import sqlalchemy as sa
from alembic import op

revision = "b7c4e19a2d6f"
down_revision = "8d5e021fef9a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("workclaim") as batch:
        batch.add_column(sa.Column("session_refs", sa.JSON(), nullable=True))
    with op.batch_alter_table("pullrequest") as batch:
        batch.add_column(sa.Column("link_basis", sa.String(length=16), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("pullrequest") as batch:
        batch.drop_column("link_basis")
    with op.batch_alter_table("workclaim") as batch:
        batch.drop_column("session_refs")
