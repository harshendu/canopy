"""a kit's last handshake

The learning suite's handshake vocabulary depends on the session that sends it: a kit bound
on one machine, in one repository or for one session (the suite's bound kits) is in that
session's handshake and missing from the next one's. `suitelink` gains `kits_seen`, when each
stored kit was last carried by a handshake and from which repository ({kit: {"at": ISO-8601
naive UTC, "repo": "owner/name" | null}}), so `learning_suite.record_handshake` keeps a kit a
handshake leaves out until it has gone unseen for `KIT_KEEP_DAYS`, instead of replacing the
kits wholesale (docs/LEARNING_SUITE.md §2.2).

Portability: a JSON column, nullable with no server default (NULL reads as "no kit seen yet":
each stored kit then counts as seen at the link's last handshake), added through
`batch_alter_table` with the default `recreate='auto'` (SQLite rebuilds, PostgreSQL and
MySQL/MariaDB alter in place). It changes no stored row.

Revision ID: df6176ba5f82
Revises: cdf74999618e
Create Date: 2026-12-16 06:15:54.100485
"""
from alembic import op
import sqlalchemy as sa


revision = 'df6176ba5f82'
down_revision = 'cdf74999618e'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('suitelink', schema=None) as batch_op:
        batch_op.add_column(sa.Column('kits_seen', sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('suitelink', schema=None) as batch_op:
        batch_op.drop_column('kits_seen')
