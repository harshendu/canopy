"""activityevent occurred_at

When an activity event happened, where the caller said so: a deploy recorded after the fact
keeps its own time (`record_activity`'s and `POST /projects/{id}/activity`'s `occurred_at`,
naive UTC). Null = it happened at the call, so `created_at` stands; every reader of an event's
time (the `deployed` exit check, DORA, the feed's order) reads it through
`services.activity.event_time` (docs/LEARNING_SUITE.md §16.17). A nullable column, added
through `batch_alter_table` (SQLite rebuilds the table; PostgreSQL and MySQL/MariaDB get a
native ALTER). It changes no stored row: events recorded before it read their `created_at`.

Revision ID: cdf74999618e
Revises: be7256021832
Create Date: 2026-12-14 10:42:21.845978
"""
from alembic import op
import sqlalchemy as sa


revision = 'cdf74999618e'
down_revision = 'be7256021832'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('activityevent', schema=None) as batch_op:
        batch_op.add_column(sa.Column('occurred_at', sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('activityevent', schema=None) as batch_op:
        batch_op.drop_column('occurred_at')
