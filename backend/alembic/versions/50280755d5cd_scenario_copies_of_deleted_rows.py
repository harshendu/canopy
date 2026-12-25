"""scenario copies of rows deleted before deletes marked them removed

A what-if scenario's copy names the live row it was cloned from; a copy with no live id that is
not `removed` reads as added in the scenario, so applying it creates a row. Deleting a task, a
project or an engineer used to clear the live id and nothing else, so a scenario captured before
this release would create those deleted rows again (USER_FLOWS §T2).

Which copies those are is read from the rows: the snapshot made every copy in the request that
created the scenario, so a row added in the scenario is newer than all of them. A copy with no
live id that is older than a copy of the same scenario that still has one was therefore cloned,
and its live row is gone: it is marked removed, and a task's subtasks move up to its parent, as
a delete does now. A copy newer than every surviving one cannot be told from an added row and
is left (re-create such a scenario before applying it). A scenario that was ever applied is left
alone: apply gives added rows a live id, so the rule does not hold there.

Portability: data only, read and written by primary key or by plain columns (no statement reads
the table it changes), so it runs alike on SQLite, PostgreSQL and MySQL/MariaDB. The downgrade
keeps the rows as they are: which of them were marked here is not recorded, and unmarking one
would let apply create a deleted row.

Revision ID: 50280755d5cd
Revises: c9e53fbd6f42
Create Date: 2026-12-23 08:00:00.000000
"""
from typing import Any

from alembic import op
import sqlalchemy as sa


revision = '50280755d5cd'
down_revision = 'c9e53fbd6f42'
branch_labels = None
depends_on = None

# Each scenario table and its column naming the live row.
_COPIES = (
    ('scenariotask', 'live_task_id'),
    ('scenariodependency', 'live_dep_id'),
    ('scenariomilestone', 'live_milestone_id'),
    ('scenarioallocation', 'live_allocation_id'),
    ('scenarioavailability', 'live_availability_id'),
)


def _copy_table(name: str, link: str) -> Any:
    extra = [sa.column('parent_id', sa.Integer)] if name == 'scenariotask' else []
    return sa.table(
        name, sa.column('id', sa.Integer), sa.column('scenario_id', sa.Integer),
        sa.column(link, sa.Integer), sa.column('removed', sa.Boolean),
        sa.column('created_at', sa.DateTime), *extra,
    )


def _move_subtasks_up(conn: Any, task: Any, scenario_id: int, orphaned: Any) -> None:
    """A task copy about to be marked removed: its subtasks move up past it."""
    orphans = dict(conn.execute(sa.select(task.c.id, task.c.parent_id).where(orphaned)).all())
    if not orphans:
        return
    children = conn.execute(
        sa.select(task.c.id, task.c.parent_id).where(
            task.c.scenario_id == scenario_id, task.c.parent_id.is_not(None))
    ).all()
    for child_id, parent_id in children:
        if child_id in orphans or parent_id not in orphans:
            continue
        up, seen = parent_id, set()
        while up in orphans and up not in seen:
            seen.add(up)
            up = orphans[up]
        conn.execute(
            task.update().where(task.c.id == child_id)
            .values(parent_id=None if up in orphans or up == child_id else up)
        )


def upgrade() -> None:
    conn = op.get_bind()
    scenario = sa.table(
        'scenario', sa.column('id', sa.Integer), sa.column('status', sa.String),
        sa.column('applied_at', sa.DateTime),
    )
    never_applied = conn.execute(
        sa.select(scenario.c.id).where(
            scenario.c.applied_at.is_(None), scenario.c.status != 'applied')
    ).scalars().all()
    tables = [(_copy_table(name, link), link) for name, link in _COPIES]
    for scenario_id in never_applied:
        # The newest row the snapshot is known to have made: one that still has its live id.
        survivors = [
            conn.execute(
                sa.select(sa.func.max(table.c.created_at)).where(
                    table.c.scenario_id == scenario_id, table.c[link].is_not(None))
            ).scalar()
            for table, link in tables
        ]
        newest = max((s for s in survivors if s is not None), default=None)
        if newest is None:
            continue
        for table, link in tables:
            orphaned = sa.and_(
                table.c.scenario_id == scenario_id, table.c[link].is_(None),
                table.c.removed == sa.false(), table.c.created_at < newest,
            )
            if table.name == 'scenariotask':
                _move_subtasks_up(conn, table, scenario_id, orphaned)
            conn.execute(table.update().where(orphaned).values(removed=True))


def downgrade() -> None:
    pass  # see the module docstring
