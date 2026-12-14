"""docreference answered_request_at

The request a document's last approval answered: `review_requested_at` when it was approved
from review, else null (an approval with no review asked answered no wait). Written only by
`design_docs.approve`; the feature lifecycle's measures read a document's wait from it, so an
approval of a new version made without a request no longer pairs with an old request
(docs/LEARNING_SUITE.md §16.16). A nullable column, added through `batch_alter_table`
(SQLite rebuilds the table; PostgreSQL and MySQL/MariaDB get a native ALTER). It changes no
stored row: documents approved before it carry no answered request, and count no wait.

Revision ID: be7256021832
Revises: 76d69ec982ff
Create Date: 2026-12-14 00:14:57.668598
"""
from alembic import op
import sqlalchemy as sa


revision = 'be7256021832'
down_revision = '76d69ec982ff'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('docreference', schema=None) as batch_op:
        batch_op.add_column(sa.Column('answered_request_at', sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('docreference', schema=None) as batch_op:
        batch_op.drop_column('answered_request_at')
