"""The outcomes' database side for the alerts and the digest (docs/LEARNING_SUITE.md §8).

`outcome_check_due` reads the outcomes that carry a check date. It shows only while
`portfolio.outcomes` is on: with it off the outcome routes answer 403, so no alert or digest
line asks a person to measure an outcome they cannot open. A check comes due by the UTC date,
as canopy keeps its times in naive UTC.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from sqlalchemy import or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.models.base import OutcomeScope, utcnow
from app.models.outcome import Outcome
from app.services import digest, features
from app.services.alerts import Alert, AlertOutcome, outcome_alerts

GATE = "portfolio.outcomes"


def check_day() -> date:
    """The date a check comes due by: the UTC date, never the server's local one."""
    return utcnow().date()


async def check_facts(
    session: AsyncSession, *, project_ids: Sequence[int] = (),
    initiative_ids: Sequence[int] = (),
) -> list[AlertOutcome]:
    """The outcomes of these projects and initiatives that carry a check date, what
    `alerts.outcome_alerts` reads. None while `portfolio.outcomes` is off."""
    clauses = []
    if project_ids:
        clauses.append((col(Outcome.scope_level) == OutcomeScope.project)
                       & col(Outcome.scope_id).in_(list(project_ids)))
    if initiative_ids:
        clauses.append((col(Outcome.scope_level) == OutcomeScope.initiative)
                       & col(Outcome.scope_id).in_(list(initiative_ids)))
    if not clauses or not await features.feature_enabled(session, GATE):
        return []
    rows = (await session.execute(
        select(Outcome).where(or_(*clauses), col(Outcome.check_at).is_not(None))
        .order_by(col(Outcome.check_at), col(Outcome.id))
    )).scalars().all()
    return [AlertOutcome(int(o.id), o.statement, str(getattr(o.status, "value", o.status)),
                         o.check_at) for o in rows if o.id is not None]


async def digest_outcomes(
    session: AsyncSession, initiative_id: int, projects: Sequence[tuple[int, str]],
) -> list[str]:
    """The initiative digest's outcomes: the initiative's own, then each of its projects'
    (in the order given, `(id, key)`), each line naming its scope
    (`digest.outcome_line`)."""
    keys = dict(projects)
    clauses = [(col(Outcome.scope_level) == OutcomeScope.initiative)
               & (col(Outcome.scope_id) == initiative_id)]
    if keys:
        clauses.append((col(Outcome.scope_level) == OutcomeScope.project)
                       & col(Outcome.scope_id).in_(list(keys)))
    rows = (await session.execute(
        select(Outcome).where(or_(*clauses)).order_by(col(Outcome.id))
    )).scalars().all()
    order = {pid: i for i, (pid, _key) in enumerate(projects)}

    def place(o: Outcome) -> tuple[int, int]:
        if _level(o) == OutcomeScope.initiative.value:
            return (-1, int(o.id or 0))
        return (order.get(o.scope_id, len(order)), int(o.id or 0))

    return [
        digest.outcome_line(
            o.statement, str(getattr(o.status, "value", o.status)),
            digest.outcome_scope(_level(o), keys.get(o.scope_id)),
        )
        for o in sorted(rows, key=place)
    ]


def _level(o: Outcome) -> str:
    return str(getattr(o.scope_level, "value", o.scope_level))


async def checks_due(
    session: AsyncSession, *, project_ids: Sequence[int] = (),
    initiative_ids: Sequence[int] = (),
) -> list[Alert]:
    """The `outcome_check_due` alerts of these projects and initiatives, as of the UTC date:
    the initiative digest's lines."""
    facts = await check_facts(session, project_ids=project_ids, initiative_ids=initiative_ids)
    return outcome_alerts(facts, check_day())
