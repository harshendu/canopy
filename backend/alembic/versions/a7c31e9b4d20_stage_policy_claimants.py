"""stage policy claimants

Who may claim a column's work beyond the assignee and the project's planners is a setting of
the column's policy, opt-in per column (USER_FLOWS §AE): `stagepolicy` gains `claimants`
({"also": "contributors"} or {"also": "engineers", "engineer_ids": [...]}), so every stored
policy reads the default and no board changes behaviour.

Portability: a JSON column, nullable with no server default (NULL reads as "the default"), added
through `batch_alter_table` with the default `recreate='auto'` (SQLite rebuilds, PostgreSQL and
MySQL/MariaDB alter in place). It changes no stored row.

Revision ID: a7c31e9b4d20
Revises: df6176ba5f82
Create Date: 2026-12-22 21:15:56.335739
"""
from alembic import op
import sqlalchemy as sa


revision = 'a7c31e9b4d20'
down_revision = 'df6176ba5f82'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('stagepolicy', schema=None) as batch_op:
        batch_op.add_column(sa.Column('claimants', sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('stagepolicy', schema=None) as batch_op:
        batch_op.drop_column('claimants')
