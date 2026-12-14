"""Outcomes — outcomes over output: a project/initiative is a *bet* toward a measurable result.

An `Outcome` is the hypothesis + a success metric tracked baseline→target→current with a verdict.
Scope is polymorphic (project | initiative), validated at the route (no FK), mirroring the risk
register. See `docs/AI_NATIVE_EXECUTION.md` §1/§5. The verdict (`status`) is a person's: an
agent token that sets or changes it gets 403 `human_only` (its numbers stay a planner's). A
verdict cannot be cleared: an explicit null status is 422 `invalid_status`, whoever sends it.
"""

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import update as sa_update
from sqlmodel import col, select

from app.api.deps import CurrentUser, PlannerWriter, SessionDep, TokenScopeDep
from app.models.base import DocLinkEntity, OutcomeScope, OutcomeStatus, TokenScope
from app.models.lifecycle import ProductFeature
from app.models.outcome import Outcome
from app.models.project import Initiative, Project
from app.schemas.entities import OutcomeCreate, OutcomeRead, OutcomeUpdate
from app.services import design_docs

router = APIRouter()


async def _validate_scope(session: SessionDep, scope_level: OutcomeScope, scope_id: int) -> None:
    if scope_level == OutcomeScope.project:
        exists = await session.get(Project, scope_id) is not None
    else:
        exists = await session.get(Initiative, scope_id) is not None
    if not exists:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"{scope_level.value} {scope_id} not found",
        )


@router.get("/outcomes", response_model=list[OutcomeRead])
async def list_outcomes(
    session: SessionDep,
    _: CurrentUser,
    scope_level: OutcomeScope | None = None,
    scope_id: int | None = None,
    status: OutcomeStatus | None = None,
) -> list[Outcome]:
    """Outcomes, newest first. Filter by scope and/or status."""
    stmt = select(Outcome)
    if scope_level is not None:
        stmt = stmt.where(Outcome.scope_level == scope_level)
    if scope_id is not None:
        stmt = stmt.where(Outcome.scope_id == scope_id)
    if status is not None:
        stmt = stmt.where(Outcome.status == status)
    rows = await session.execute(stmt.order_by(col(Outcome.id).desc()))
    return list(rows.scalars().all())


VERDICT_WHAT_TO_DO = (
    "Record what you measured (current_value) and tell the user what it shows: whether the bet "
    "is on track, at risk, validated or invalidated is theirs to set, in canopy."
)


def _check_verdict(scope: TokenScope, before: OutcomeStatus | None, after: OutcomeStatus) -> None:
    """An outcome's status is its verdict on the bet, a person's: an agent token that sets or
    changes it is refused (403 `human_only`). Sending the verdict it already has changes
    nothing and passes; a new outcome starts `pending`. Its numbers, statement, metric and
    target stay a planner's, a session's too."""
    if scope == TokenScope.agent and after != (before or OutcomeStatus.pending):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "human_only",
                "message": "An outcome's verdict (its status) is a person's.",
                "field": "status",
                "what_to_do": VERDICT_WHAT_TO_DO,
            },
        )


@router.post("/outcomes", response_model=OutcomeRead, status_code=status.HTTP_201_CREATED)
async def create_outcome(
    session: SessionDep, _: PlannerWriter, scope: TokenScopeDep, payload: OutcomeCreate
) -> Outcome:
    _check_verdict(scope, None, payload.status)
    await _validate_scope(session, payload.scope_level, payload.scope_id)
    outcome = Outcome(**payload.model_dump())
    session.add(outcome)
    await session.commit()
    await session.refresh(outcome)
    return outcome


@router.get("/outcomes/{outcome_id}", response_model=OutcomeRead)
async def get_outcome(session: SessionDep, _: CurrentUser, outcome_id: int) -> Outcome:
    outcome = await session.get(Outcome, outcome_id)
    if outcome is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Outcome not found")
    return outcome


@router.patch("/outcomes/{outcome_id}", response_model=OutcomeRead)
async def update_outcome(
    session: SessionDep, _: PlannerWriter, scope: TokenScopeDep, outcome_id: int,
    payload: OutcomeUpdate,
) -> Outcome:
    outcome = await session.get(Outcome, outcome_id)
    if outcome is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Outcome not found")
    if "status" in payload.model_fields_set and payload.status is None:
        # Not a verdict change: a verdict cannot be cleared, whoever asks.
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_status", "field": "status",
                    "message": "A verdict cannot be cleared; set it to pending."},
        )
    if "statement" in payload.model_fields_set and payload.statement is None:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_field", "field": "statement",
                    "message": "An outcome needs its statement: it cannot be cleared."},
        )
    if payload.status is not None:
        _check_verdict(scope, outcome.status, payload.status)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(outcome, field, value)
    await session.commit()
    await session.refresh(outcome)
    return outcome


@router.delete("/outcomes/{outcome_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_outcome(session: SessionDep, _: PlannerWriter, outcome_id: int) -> None:
    outcome = await session.get(Outcome, outcome_id)
    if outcome is not None:
        await design_docs.drop_links_to(session, DocLinkEntity.outcome, [outcome_id])
        # A feature that served this bet forgets it (its idea's check asks again).
        await session.execute(
            sa_update(ProductFeature)
            .where(col(ProductFeature.outcome_id) == outcome_id)
            .values(outcome_id=None)
        )
        await session.delete(outcome)
        await session.commit()
