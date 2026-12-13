"""outcome check date

An outcome carries the date to look at the bet again: measure it and decide the verdict
(docs/LEARNING_SUITE.md §8, for the learning suite's release-and-learn step). A nullable date
column; past it with no settled verdict, the project alerts and the initiative digest say so
(`outcome_check_due`). Added through `batch_alter_table` (SQLite rebuilds the table;
PostgreSQL and MySQL/MariaDB get a native ALTER).

Revision ID: 76d69ec982ff
Revises: d3e11eeda301
Create Date: 2026-12-13 20:41:38.838143
"""
from alembic import op
import sqlalchemy as sa


revision = '76d69ec982ff'
down_revision = 'd3e11eeda301'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('outcome', schema=None) as batch_op:
        batch_op.add_column(sa.Column('check_at', sa.Date(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('outcome', schema=None) as batch_op:
        batch_op.drop_column('check_at')
