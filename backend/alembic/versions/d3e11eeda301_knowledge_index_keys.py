"""knowledge index keys: an entry is one per (source, scope, home, reference)

The review of C5 (docs/LEARNING_SUITE.md §16.12): an index belongs to its scope and its home
document, so the unique `(source, ref)` gives way to `entry_key`, the SHA-256 of the source, the
scope key (`workspace` | `project:<id>:<label, case-folded>`), the home key (`doc:<id>` |
`user:<id>`) and the reference case-folded. Hex compares byte for byte under every collation,
so the same push answers alike on SQLite, PostgreSQL and MySQL/MariaDB (whose collation ignores
case and accents). Visibility is worked out on each read from the home document, so
`private_to_user_id` goes. A workspace entry keeps its components' names and its decision's key
in `targets` and links nothing; its old links become names. A run recipe keeps its targets
(name, kind, where, service: tokens) in `run_targets`.

Existing rows are keyed as they stand. The downgrade keeps the first row of each `(source, ref)`
(the old unique), marks rows personal as their home stands, and drops workspace entries' names.

Revision ID: d3e11eeda301
Revises: 202b3deaad58
Create Date: 2026-12-13 04:38:12.000000
"""
import hashlib

from alembic import op
import sqlalchemy as sa
import sqlmodel


revision = 'd3e11eeda301'
down_revision = '202b3deaad58'
branch_labels = None
depends_on = None

_SHARED = ('org', 'users', 'public')  # DocVisibility values a Claude document is shared at


def _fold(text):
    return (text or '').strip().casefold()


def _keys(row):
    scope_key = ('workspace' if row.scope_level == 'workspace'
                 else f'project:{row.scope_id}:{_fold(row.scope_label)}')
    owner = row.private_to_user_id or row.pushed_by_user_id
    home_key = f'doc:{row.home_doc_id}' if row.home_doc_id is not None else f'user:{owner}'
    raw = '\x1f'.join((row.source, scope_key, home_key, _fold(row.ref)))
    return scope_key, home_key, hashlib.sha256(raw.encode('utf-8')).hexdigest()


def upgrade() -> None:
    with op.batch_alter_table('knowledgeentry') as batch:
        batch.add_column(sa.Column('scope_key', sqlmodel.sql.sqltypes.AutoString(length=255),
                                   nullable=True))
        batch.add_column(sa.Column('home_key', sqlmodel.sql.sqltypes.AutoString(length=40),
                                   nullable=True))
        batch.add_column(sa.Column('entry_key', sqlmodel.sql.sqltypes.AutoString(length=64),
                                   nullable=True))
        batch.add_column(sa.Column('targets', sa.JSON(), nullable=True))
        batch.add_column(sa.Column('run_targets', sa.JSON(), nullable=True))

    bind = op.get_bind()
    entry = sa.table('knowledgeentry', sa.column('id', sa.Integer),
                     sa.column('source', sa.String), sa.column('ref', sa.String),
                     sa.column('scope_level', sa.String), sa.column('scope_id', sa.Integer),
                     sa.column('scope_label', sa.String), sa.column('home_doc_id', sa.Integer),
                     sa.column('private_to_user_id', sa.Integer),
                     sa.column('pushed_by_user_id', sa.Integer), sa.column('adr_id', sa.Integer),
                     sa.column('scope_key', sa.String), sa.column('home_key', sa.String),
                     sa.column('entry_key', sa.String), sa.column('targets', sa.JSON))
    link = sa.table('knowledgecomponentlink', sa.column('entry_id', sa.Integer),
                    sa.column('component_id', sa.Integer))
    component = sa.table('architecturecomponent', sa.column('id', sa.Integer),
                         sa.column('name', sa.String))
    decision = sa.table('architecturedecision', sa.column('id', sa.Integer),
                        sa.column('number', sa.Integer))
    rows = bind.execute(sa.select(entry)).fetchall()
    for row in rows:
        scope_key, home_key, entry_key = _keys(row)
        values = {'scope_key': scope_key, 'home_key': home_key, 'entry_key': entry_key}
        if row.scope_level == 'workspace':
            # A workspace entry names what it links, and each project matches the names.
            names = [name for (name,) in bind.execute(
                sa.select(component.c.name).select_from(
                    link.join(component, link.c.component_id == component.c.id))
                .where(link.c.entry_id == row.id).order_by(component.c.name)).fetchall()]
            number = None
            if row.adr_id is not None:
                number = bind.execute(sa.select(decision.c.number).where(
                    decision.c.id == row.adr_id)).scalar()
            values['targets'] = {'components': names,
                                 'adr': f'ADR-{number:04d}' if number is not None else None}
            values['adr_id'] = None
            bind.execute(sa.delete(link).where(link.c.entry_id == row.id))
        bind.execute(sa.update(entry).where(entry.c.id == row.id).values(**values))

    with op.batch_alter_table('knowledgeentry') as batch:
        batch.alter_column('scope_key', existing_type=sqlmodel.sql.sqltypes.AutoString(
            length=255), nullable=False)
        batch.alter_column('home_key', existing_type=sqlmodel.sql.sqltypes.AutoString(
            length=40), nullable=False)
        batch.alter_column('entry_key', existing_type=sqlmodel.sql.sqltypes.AutoString(
            length=64), nullable=False)
        batch.drop_index('ix_knowledgeentry_private_to_user_id')
        batch.drop_constraint('uq_knowledgeentry_ref', type_='unique')
        batch.create_index('ix_knowledgeentry_home_doc_id', ['home_doc_id'], unique=False)
        batch.create_index('ix_knowledgeentry_home_key', ['home_key'], unique=False)
        batch.create_index('ix_knowledgeentry_scope_key', ['scope_key'], unique=False)
        batch.create_unique_constraint('uq_knowledgeentry_key', ['entry_key'])
        batch.drop_column('private_to_user_id')


def downgrade() -> None:
    with op.batch_alter_table('knowledgeentry') as batch:
        batch.add_column(sa.Column('private_to_user_id', sa.Integer(), nullable=True))

    bind = op.get_bind()
    entry = sa.table('knowledgeentry', sa.column('id', sa.Integer),
                     sa.column('source', sa.String), sa.column('ref', sa.String),
                     sa.column('home_doc_id', sa.Integer), sa.column('home_key', sa.String),
                     sa.column('pushed_by_user_id', sa.Integer),
                     sa.column('private_to_user_id', sa.Integer))
    link = sa.table('knowledgecomponentlink', sa.column('entry_id', sa.Integer))
    doc = sa.table('docreference', sa.column('id', sa.Integer),
                   sa.column('private_to_user_id', sa.Integer),
                   sa.column('provider', sa.String), sa.column('visibility', sa.String))
    kept: set[tuple[str, str]] = set()
    for row in bind.execute(sa.select(entry).order_by(entry.c.id)).fetchall():
        if (row.source, row.ref) in kept:  # the old unique keeps one row per reference
            bind.execute(sa.delete(link).where(link.c.entry_id == row.id))
            bind.execute(sa.delete(entry).where(entry.c.id == row.id))
            continue
        kept.add((row.source, row.ref))
        home = None
        if row.home_doc_id is not None:
            home = bind.execute(sa.select(doc).where(doc.c.id == row.home_doc_id)).first()
        shared = home is not None and home.private_to_user_id is None and (
            home.provider != 'claude' or home.visibility in _SHARED)
        if not shared:
            owner = row.pushed_by_user_id
            if row.home_key.startswith('user:') and row.home_key[5:].isdigit():
                owner = int(row.home_key[5:])
            bind.execute(sa.update(entry).where(entry.c.id == row.id).values(
                private_to_user_id=owner))

    with op.batch_alter_table('knowledgeentry') as batch:
        batch.drop_constraint('uq_knowledgeentry_key', type_='unique')
        batch.drop_index('ix_knowledgeentry_scope_key')
        batch.drop_index('ix_knowledgeentry_home_key')
        batch.drop_index('ix_knowledgeentry_home_doc_id')
        batch.create_unique_constraint('uq_knowledgeentry_ref', ['source', 'ref'])
        batch.create_index('ix_knowledgeentry_private_to_user_id', ['private_to_user_id'],
                           unique=False)
        batch.drop_column('run_targets')
        batch.drop_column('targets')
        batch.drop_column('entry_key')
        batch.drop_column('home_key')
        batch.drop_column('scope_key')
