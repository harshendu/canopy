"""Parent chains (the WBS): what may be a task's parent, and no task is its own ancestor.

A live task, a draft task and a scenario task each name their parent in `parent_id`. Every
write that takes one from outside goes through these checks; a tracker's loop is cut instead
(`ingest.wire_parents`), so a sync never fails for it. A live task's parent may be in another
project (the tracker sync and initiative proposals use it). Walks stop at a node already seen,
so a loop a database holds from before never hangs one.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_named
from app.models.project import Task

INVALID_PARENT = "invalid_parent"


def makes_loop(parents: Mapping[int, int | None], node: int, parent: int) -> bool:
    """Putting `node` under `parent` would make it its own ancestor. Pure."""
    seen: set[int] = set()
    current: int | None = parent
    while current is not None and current not in seen:
        if current == node:
            return True
        seen.add(current)
        current = parents.get(current)
    return False


def loops(parents: Mapping[int, int | None]) -> list[list[int]]:
    """The loops among `parents` (node → its parent), each as its members. Pure."""
    found: list[list[int]] = []
    done: set[int] = set()
    for start in sorted(parents):
        path: list[int] = []
        at: dict[int, int] = {}
        current: int | None = start
        while current is not None and current in parents and current not in done:
            if current in at:
                found.append(path[at[current]:])
                break
            at[current] = len(path)
            path.append(current)
            current = parents[current]
        done.update(path)
    return found


def without_loops(
    parents: Mapping[int, int | None], asserted: Collection[int] = (),
    unsaid: Collection[int] = (),
) -> dict[int, int | None]:
    """`parents` as a forest: a parent that is not among its nodes is dropped, and each loop is
    cut at one member, which becomes a root. For a sync, `asserted` are the links it has just
    been told and `unsaid` the tasks it carried without one: an `unsaid` member goes first,
    then one whose link is not asserted, then any; the lowest id of those. Pure."""
    forest = {node: (parent if parent in parents else None) for node, parent in parents.items()}
    for loop in loops(forest):
        forest[min([node for node in loop if node in unsaid]
                   or [node for node in loop if node not in asserted] or loop)] = None
    return forest


async def would_loop(
    session: AsyncSession, task_id: int, parent_id: int,
    moves: Mapping[int, int | None] | None = None,
) -> bool:
    """Putting task `task_id` under `parent_id` would make it its own ancestor, with the other
    tasks' parents as stored, or as `moves` (task → new parent) is about to leave them."""
    seen: set[int] = set()
    current: int | None = parent_id
    while current is not None and current not in seen:
        if current == task_id:
            return True
        seen.add(current)
        if moves is not None and current in moves:
            current = moves[current]
        else:
            row = await get_named(session, Task, current)
            current = row.parent_id if row is not None else None
    return False


def loop_message(task_id: int, parent_id: int) -> str:
    if task_id == parent_id:
        return f"Task {task_id} cannot be its own parent."
    return f"Task {parent_id} is under task {task_id}, so this would loop."


async def parent_problem(
    session: AsyncSession, parent_id: int, task_id: int | None = None
) -> str | None:
    """Why `parent_id` cannot be the parent of `task_id` (None: a task not made yet), in words;
    None when it can."""
    if await get_named(session, Task, parent_id) is None:
        return f"Parent task {parent_id} does not exist."
    if task_id is not None and await would_loop(session, task_id, parent_id):
        return loop_message(task_id, parent_id)
    return None


async def parents_above(
    session: AsyncSession, links: Mapping[int, int]
) -> dict[int, int | None]:
    """The parent graph around `links` (task → the parent it is about to get): each linked task
    and everything above it, with the other tasks' parents as stored."""
    parents: dict[int, int | None] = dict(links)
    pending = list(links.values())
    while pending:
        task_id = pending.pop()
        if task_id in parents:
            continue
        row = await session.get(Task, task_id)
        if row is None:
            continue
        parents[task_id] = row.parent_id
        if row.parent_id is not None:
            pending.append(row.parent_id)
    return parents
