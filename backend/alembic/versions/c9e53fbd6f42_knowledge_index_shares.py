"""knowledge index shares: a person shares their own index

A person may share the personal entries their own sessions pushed for one repository of a project
(USER_FLOWS §LS5b). `knowledgeentry` gains `index_key`, the SHA-256 of the source, the scope key
and the home key joined by the unit separator, set only for a personal (`user:<id>`) home, so it
is one value for one pusher's index; and `knowledgeshare` records who shared which index, and who
stopped it. The existing personal entries are keyed here as they stand (inline, with no app
import); an entry homed at a document keeps NULL.

Portability: a nullable column added through `batch_alter_table` with the default
`recreate='auto'`, a new table, and a Python backfill that reads and writes by primary key, so it
runs alike on SQLite, PostgreSQL and MySQL/MariaDB.

Revision ID: c9e53fbd6f42
Revises: a7c31e9b4d20
Create Date: 2026-12-22 23:00:00.000000
"""
import hashlib

from alembic import op
import sqlalchemy as sa
import sqlmodel


revision = 'c9e53fbd6f42'
down_revision = 'a7c31e9b4d20'
branch_labels = None
depends_on = None


def _index_key(source: str, scope_key: str, home_key: str) -> str:
    raw = '\x1f'.join((source, scope_key, home_key))
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def upgrade() -> None:
    op.create_table(
        'knowledgeshare',
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('index_key', sqlmodel.sql.sqltypes.AutoString(length=64), nullable=False),
        sa.Column('scope_id', sa.Integer(), nullable=False),
        sa.Column('scope_label', sqlmodel.sql.sqltypes.AutoString(length=200), nullable=True),
        sa.Column('owner_user_id', sa.Integer(), nullable=False),
        sa.Column('shared_at', sa.DateTime(), nullable=False),
        sa.Column('stopped_at', sa.DateTime(), nullable=True),
        sa.Column('stopped_by_user_id', sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('index_key', name='uq_knowledgeshare_index'),
    )
    with op.batch_alter_table('knowledgeshare', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_knowledgeshare_scope_id'), ['scope_id'],
                              unique=False)
    with op.batch_alter_table('knowledgeentry', schema=None) as batch_op:
        batch_op.add_column(sa.Column('index_key', sqlmodel.sql.sqltypes.AutoString(length=64),
                                      nullable=True))
        batch_op.create_index(batch_op.f('ix_knowledgeentry_index_key'), ['index_key'],
                              unique=False)

    bind = op.get_bind()
    entry = sa.table('knowledgeentry', sa.column('id', sa.Integer),
                     sa.column('source', sa.String), sa.column('scope_key', sa.String),
                     sa.column('home_key', sa.String), sa.column('index_key', sa.String))
    rows = bind.execute(sa.select(entry.c.id, entry.c.source, entry.c.scope_key,
                                  entry.c.home_key).where(
        entry.c.home_key.like('user:%'))).fetchall()
    for row in rows:
        bind.execute(sa.update(entry).where(entry.c.id == row.id).values(
            index_key=_index_key(row.source, row.scope_key, row.home_key)))


def downgrade() -> None:
    with op.batch_alter_table('knowledgeentry', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_knowledgeentry_index_key'))
        batch_op.drop_column('index_key')
    with op.batch_alter_table('knowledgeshare', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_knowledgeshare_scope_id'))
    op.drop_table('knowledgeshare')
