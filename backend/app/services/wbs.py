"""Parent chains (the WBS): what may be a task's parent.

A live task, a draft task and a scenario task each name their parent in `parent_id`. A live
task's parent may be in another project (the tracker sync and initiative proposals use it).
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.project import Task

INVALID_PARENT = "invalid_parent"


async def parent_problem(session: AsyncSession, parent_id: int) -> str | None:
    """Why `parent_id` cannot be a task's parent, in words; None when it can."""
    if await session.get(Task, parent_id) is None:
        return f"Parent task {parent_id} does not exist."
    return None
