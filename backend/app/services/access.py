"""Ownership-scoped editing across the org structure (USER_FLOWS §R6).

The role matrix (`app/api/deps.py`) says *what kind* of write a role may make; this layer says
*where*. For a planner-role user (architect / engineering manager / legacy member):

* an **initiative owner** (`InitiativeLead`: a pod's technical / product / design lead, or a
  manager — several per initiative, and one person may own several initiatives) plans the whole
  initiative and every project in it;
* a **team director** (`TeamMember` role `director`) plans every initiative in their team;
* a **project owner** (`Project.owner_engineer_id`, exactly one per project) plans that project,
  even inside an initiative they do not own;
* everyone else reads — complete lateral visibility, no cross-team edits.

Admins are exempt. An initiative is *governed* once it has owners or belongs to a team; an
ungoverned initiative (no owners, no team) keeps the plain role rules.
Contributor writes by engineers (own-task progress, blockers, criterion verdicts, decision
comments) are not scoped here — they stay governed by role alone.

Denials are 403 with a machine-readable `code` so the UI can explain *why*.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.models.base import TeamRole, UserRole
from app.models.leadership import InitiativeLead
from app.models.org import TeamMember
from app.models.project import Initiative, Project, Task
from app.models.team import Engineer
from app.models.user import User

# Roles whose writes are scoped by ownership (admin is exempt; engineer/viewer writes are
# decided by role alone).
OWNERSHIP_ROLES = frozenset({UserRole.architect, UserRole.engineering_manager, UserRole.member})


async def engineer_ids_for_user(session: AsyncSession, user: User) -> set[int]:
    rows = (
        await session.execute(select(Engineer.id).where(Engineer.user_id == user.id))
    ).scalars().all()
    return {e for e in rows if e is not None}


def viewer_cannot_decide(names: Sequence[str]) -> str:
    """The words a write that would let a viewer decide is refused with."""
    return f"A viewer can't decide: {', '.join(names)}. Name someone else."


async def viewer_names(session: AsyncSession, engineer_ids: Iterable[int]) -> list[str]:
    """The names, in order, of those of these engineers whose account is a viewer's. A viewer
    decides nothing, so no write may name one to decide."""
    # An id no column holds (one an older policy stored unchecked) names nobody.
    ids = sorted(i for i in set(engineer_ids) if 0 < i < 2**31)
    if not ids:
        return []
    rows = await session.execute(
        select(Engineer.name)
        .join(User, col(User.id) == col(Engineer.user_id))
        .where(col(Engineer.id).in_(ids), col(User.role) == UserRole.viewer)
        .order_by(col(Engineer.name))
    )
    return list(rows.scalars().all())


async def viewer_logins(session: AsyncSession) -> frozenset[str]:
    """The GitHub logins (case-folded: GitHub's are case-insensitive) of viewers' accounts."""
    rows = await session.execute(
        select(Engineer.github_login)
        .join(User, col(User.id) == col(Engineer.user_id))
        .where(col(User.role) == UserRole.viewer, col(Engineer.github_login).is_not(None))
    )
    return frozenset(login.strip().casefold() for login in rows.scalars().all() if login)


async def led_initiative_ids(session: AsyncSession, user: User) -> set[int]:
    """Initiatives the user is an owner of (via their linked Engineer rows)."""
    eng_ids = await engineer_ids_for_user(session, user)
    if not eng_ids:
        return set()
    rows = (
        await session.execute(
            select(InitiativeLead.initiative_id).where(
                col(InitiativeLead.engineer_id).in_(eng_ids)
            )
        )
    ).scalars().all()
    return set(rows)


async def directed_team_ids(session: AsyncSession, user: User) -> set[int]:
    """Teams the user is a director of."""
    eng_ids = await engineer_ids_for_user(session, user)
    if not eng_ids:
        return set()
    rows = (
        await session.execute(
            select(TeamMember.team_id).where(
                col(TeamMember.engineer_id).in_(eng_ids),
                TeamMember.role == TeamRole.director,
            )
        )
    ).scalars().all()
    return set(rows)


async def owned_project_ids(session: AsyncSession, user: User) -> set[int]:
    eng_ids = await engineer_ids_for_user(session, user)
    if not eng_ids:
        return set()
    rows = (
        await session.execute(
            select(Project.id).where(col(Project.owner_engineer_id).in_(eng_ids))
        )
    ).scalars().all()
    return {p for p in rows if p is not None}


async def initiative_has_leads(session: AsyncSession, initiative_id: int) -> bool:
    row = (
        await session.execute(
            select(InitiativeLead.id).where(InitiativeLead.initiative_id == initiative_id).limit(1)
        )
    ).scalar_one_or_none()
    return row is not None


def can_edit(
    user: User,
    *,
    governed: bool,
    is_lead: bool,
    is_director: bool = False,
    is_project_owner: bool = False,
) -> bool:
    """Pure decision: may this user make planning writes here?"""
    if user.role == UserRole.admin:
        return True
    if user.role not in OWNERSHIP_ROLES:
        return False
    return not governed or is_lead or is_director or is_project_owner


async def _initiative_facts(
    session: AsyncSession, user: User, initiative_id: int
) -> tuple[bool, bool, bool]:
    """(governed, is_lead, is_director) for one initiative."""
    initiative = await session.get(Initiative, initiative_id)
    team_id = initiative.team_id if initiative is not None else None
    has_leads = await initiative_has_leads(session, initiative_id)
    governed = has_leads or team_id is not None
    if not governed:
        return False, False, False
    is_lead = initiative_id in await led_initiative_ids(session, user)
    is_director = team_id is not None and team_id in await directed_team_ids(session, user)
    return True, is_lead, is_director


async def initiative_can_edit(session: AsyncSession, user: User, initiative_id: int) -> bool:
    governed, is_lead, is_director = await _initiative_facts(session, user, initiative_id)
    return can_edit(user, governed=governed, is_lead=is_lead, is_director=is_director)


async def project_can_edit(session: AsyncSession, user: User, project: Project) -> bool:
    is_owner = project.id is not None and project.id in await owned_project_ids(session, user)
    if project.initiative_id is None:
        # Outside any initiative a project is governed only by its own owner.
        governed = project.owner_engineer_id is not None
        return can_edit(user, governed=governed, is_lead=False, is_project_owner=is_owner)
    governed, is_lead, is_director = await _initiative_facts(session, user, project.initiative_id)
    governed = governed or project.owner_engineer_id is not None
    return can_edit(
        user,
        governed=governed,
        is_lead=is_lead,
        is_director=is_director,
        is_project_owner=is_owner,
    )


async def planners_of(session: AsyncSession, project: Project) -> list[User]:
    """The active users who may plan `project`: `project_can_edit` for everyone at once, in at
    most four queries. Planners in id order, admins last."""
    eligible: set[int] = set()
    governed = project.owner_engineer_id is not None
    if project.owner_engineer_id is not None:
        eligible.add(project.owner_engineer_id)
    if project.initiative_id is not None:  # as `_initiative_facts` reads one initiative
        initiative = await session.get(Initiative, project.initiative_id)
        team_id = initiative.team_id if initiative is not None else None
        leads = set((await session.execute(
            select(InitiativeLead.engineer_id).where(
                InitiativeLead.initiative_id == project.initiative_id))).scalars().all())
        if leads or team_id is not None:
            governed = True
            eligible |= leads
            if team_id is not None:
                eligible |= set((await session.execute(
                    select(TeamMember.engineer_id).where(
                        TeamMember.team_id == team_id,
                        TeamMember.role == TeamRole.director))).scalars().all())
    roles = [UserRole.admin, *OWNERSHIP_ROLES]
    users = list((await session.execute(
        select(User).where(col(User.is_active).is_(True), col(User.role).in_(roles))
        .order_by(col(User.id)))).scalars().all())
    if governed:
        allowed = set((await session.execute(
            select(Engineer.user_id).where(col(Engineer.id).in_(eligible)))).scalars().all())
        users = [u for u in users if u.role == UserRole.admin or u.id in allowed]
    return sorted(users, key=lambda u: u.role == UserRole.admin)


async def plannable_project_ids(
    session: AsyncSession, user: User, projects: list[Project]
) -> set[int]:
    """The ids among `projects` the user may plan: `project_can_edit` for many projects at
    once, in at most five queries whatever their number (the learning suite's handshake lists
    every project a session's person may plan)."""
    return {project_id for _, project_id in await plannable_pairs(session, [user], projects)}


async def plannable_pairs(
    session: AsyncSession, users: Iterable[User], projects: Sequence[Project]
) -> set[tuple[int, int]]:
    """Which of `users` may plan which of `projects`, as (user id, project id):
    `project_can_edit` for all of them at once, in at most five queries whatever their number."""
    ids = {p.id for p in projects if p.id is not None}
    people = {u.id: u for u in users if u.id is not None}
    out = {(uid, pid) for uid, u in people.items() if u.role == UserRole.admin for pid in ids}
    planners = {uid: u for uid, u in people.items() if u.role in OWNERSHIP_ROLES}
    if not ids or not planners:
        return out
    user_of: dict[int, int] = {}  # engineer -> the planner whose record it is
    for engineer_id, user_id in (await session.execute(
        select(Engineer.id, Engineer.user_id).where(
            col(Engineer.user_id).in_(planners)))).all():
        user_of[engineer_id] = user_id
    initiative_ids = {p.initiative_id for p in projects if p.initiative_id is not None}
    teams: dict[int, int | None] = {}
    with_leads: set[int] = set()
    led: set[tuple[int, int]] = set()  # (user, initiative)
    directed: set[tuple[int, int]] = set()  # (user, team)
    if initiative_ids:
        teams = {
            row[0]: row[1]
            for row in (await session.execute(
                select(Initiative.id, Initiative.team_id).where(
                    col(Initiative.id).in_(initiative_ids)))).all()
        }
        with_leads = set((await session.execute(
            select(InitiativeLead.initiative_id).where(
                col(InitiativeLead.initiative_id).in_(initiative_ids)))).scalars().all())
        if user_of:
            led = {(user_of[row[0]], row[1]) for row in (await session.execute(
                select(InitiativeLead.engineer_id, InitiativeLead.initiative_id).where(
                    col(InitiativeLead.engineer_id).in_(user_of)))).all()}
            directed = {(user_of[row[0]], row[1]) for row in (await session.execute(
                select(TeamMember.engineer_id, TeamMember.team_id).where(
                    col(TeamMember.engineer_id).in_(user_of),
                    TeamMember.role == TeamRole.director))).all()}
    for project in projects:
        if project.id is None:
            continue
        owner = user_of.get(project.owner_engineer_id or 0)
        initiative_id = project.initiative_id
        team_id = teams.get(initiative_id) if initiative_id is not None else None
        # as `_initiative_facts` reads one initiative
        governed = (project.owner_engineer_id is not None or initiative_id in with_leads
                    or team_id is not None)
        for uid, user in planners.items():
            if can_edit(user, governed=governed, is_lead=(uid, initiative_id) in led,
                        is_director=(uid, team_id) in directed, is_project_owner=owner == uid):
                out.add((uid, project.id))
    return out


def _denied(name: str, initiative_id: int | None) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={
            "code": "not_initiative_lead",
            "initiative_id": initiative_id,
            "message": f"Only the owners of '{name}' can change its plans; "
            "you have read-only visibility.",
        },
    )


async def ensure_initiative_editable(
    session: AsyncSession, user: User, initiative_id: int | None
) -> None:
    """403 when a planner-role user tries an initiative-level write they do not own.

    Non-planner roles pass through (their role gate decides); `None` (no initiative) is unscoped.
    """
    if initiative_id is None or user.role == UserRole.admin or user.role not in OWNERSHIP_ROLES:
        return
    if await initiative_can_edit(session, user, initiative_id):
        return
    initiative = await session.get(Initiative, initiative_id)
    raise _denied(initiative.name if initiative is not None else f"#{initiative_id}", initiative_id)


async def ensure_project_editable(session: AsyncSession, user: User, project_id: int) -> None:
    """403 when a planner-role user tries a project write outside what they own or direct."""
    if user.role == UserRole.admin or user.role not in OWNERSHIP_ROLES:
        return
    project = await session.get(Project, project_id)
    if project is None:
        return  # the handler raises its own 404
    if await project_can_edit(session, user, project):
        return
    raise _denied(project.name, project.initiative_id)


async def ensure_task_editable(session: AsyncSession, user: User, task_id: int) -> None:
    task = await session.get(Task, task_id)
    if task is None:
        return
    await ensure_project_editable(session, user, task.project_id)


async def team_seat_roles(session: AsyncSession, user: User, team_id: int) -> set[TeamRole]:
    """The director/manager seats the user holds on a team."""
    eng_ids = await engineer_ids_for_user(session, user)
    if not eng_ids:
        return set()
    rows = (
        await session.execute(
            select(TeamMember.role).where(
                TeamMember.team_id == team_id, col(TeamMember.engineer_id).in_(eng_ids)
            )
        )
    ).scalars().all()
    return {TeamRole(r) for r in rows}


async def team_can_manage(session: AsyncSession, user: User, team_id: int) -> bool:
    """May change the team's delivery settings and board workflow: a director or manager
    seat on the team, or an admin."""
    if user.role == UserRole.admin:
        return True
    return bool(await team_seat_roles(session, user, team_id))


async def ensure_team_manageable(session: AsyncSession, user: User, team_id: int) -> None:
    if await team_can_manage(session, user, team_id):
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={
            "code": "not_team_lead",
            "team_id": team_id,
            "message": "Only the team's directors and managers can change its delivery "
            "settings; you have read-only visibility.",
        },
    )


async def sprint_can_manage(session: AsyncSession, user: User, team_id: int) -> bool:
    """May plan and run the team's sprints: an admin, a director/manager seat on the team, or
    a planner who may edit at least one of the team's projects."""
    if user.role == UserRole.admin or await team_can_manage(session, user, team_id):
        return True
    if user.role not in OWNERSHIP_ROLES:
        return False
    from app.services.org import team_project_ids

    for project_id in await team_project_ids(session, team_id):
        project = await session.get(Project, project_id)
        if project is not None and await project_can_edit(session, user, project):
            return True
    return False


async def ensure_sprint_manageable(session: AsyncSession, user: User, team_id: int) -> None:
    if await sprint_can_manage(session, user, team_id):
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={
            "code": "not_team_planner",
            "team_id": team_id,
            "message": "Only the team's directors/managers and the planners of its projects "
            "can plan its sprints; you have read-only visibility.",
        },
    )
