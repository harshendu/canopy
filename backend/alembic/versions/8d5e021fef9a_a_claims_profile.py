"""a claim's profile

C4 of docs/LEARNING_SUITE.md (§6.6, §9): `workclaim` gains `profile`, the development profile
a claim was made under while the learning suite is connected — the stage its role works, that
stage's effort, the effective profile and what fell below a floor, tokens only — so the
measures can say what effort each piece of work had. Claims made before C4, and every claim
made standalone, keep none.

Portability: a JSON column, nullable, added through `batch_alter_table` with the default
`recreate='auto'` (SQLite rebuilds, PostgreSQL and MySQL/MariaDB alter in place).

Revision ID: 8d5e021fef9a
Revises: 90456e0a1134
Create Date: 2026-12-12 00:11:00
"""

import sqlalchemy as sa
from alembic import op

revision = "8d5e021fef9a"
down_revision = "90456e0a1134"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("workclaim") as batch:
        batch.add_column(sa.Column("profile", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("workclaim") as batch:
        batch.drop_column("profile")
