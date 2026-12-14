"""workclaim stage_attempt

A claim's nth place among the task's claims at its column (the M3 trials' finding 17;
docs/LEARNING_SUITE.md §16.17): "attempt 1 at Verify", beside `attempt`, the task's nth claim
across its columns, which keeps its meaning. Set when a claim is made, by
`work_service`; the stage's limit still counts unfinished attempts, not this. A nullable column,
added through `batch_alter_table` (SQLite rebuilds the table; PostgreSQL and MySQL/MariaDB get a
native ALTER). It changes no stored row: claims made before it carry none, and their answers
show null (a backfill would need an UPDATE that reads its own table, which MySQL refuses).

Revision ID: 42fb93f6998c
Revises: be7256021832
Create Date: 2026-12-14 04:58:40.627336
"""
from alembic import op
import sqlalchemy as sa


revision = '42fb93f6998c'
down_revision = 'be7256021832'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('workclaim', schema=None) as batch_op:
        batch_op.add_column(sa.Column('stage_attempt', sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('workclaim', schema=None) as batch_op:
        batch_op.drop_column('stage_attempt')
