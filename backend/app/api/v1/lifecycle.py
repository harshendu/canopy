"""The feature lifecycle's routes — docs/LEARNING_SUITE.md §4 and §11. The router is gated by
`planning.lifecycle` (403 `feature_disabled` when off). Reads are open to any signed-in
caller; an idea is any contributor's; editing and moving are the owner's or a planner's (and
sessions acting for them); waiving a check that blocks, abandoning and deleting are a
person's (403 `human_only` for an agent token). A feature's profile lives with the other
profiles (`learning_suite.py`, `/lifecycle/features/{ref}/dev-profile`)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlmodel import col, select

from app.api import refs
from app.api.deps import (
    AgentTokenDep,
    CurrentUser,
    FeatureGate,
    Impersonator,
    SessionDep,
    TokenScopeDep,
)
from app.core.events import publish
from app.models.base import ClientRefEntity, TokenScope
from app.models.lifecycle import ProductFeature
from app.models.org import Team
from app.models.project import Initiative, Project
from app.schemas.lifecycle import (
    FeatureAdvance,
    FeatureBoard,
    FeatureCard,
    FeatureCockpit,
    FeatureCreate,
    FeatureEventRead,
    FeatureMoveRead,
    FeatureReopen,
    FeatureStateChange,
    FeatureTrace,
    FeatureUpdate,
    InitiativeFeatures,
    LifecycleMetrics,
    LifecycleSummary,
)
from app.services import (
    client_refs,
    lifecycle,
    lifecycle_metrics,
    lifecycle_metrics_service,
    lifecycle_service,
    lifecycle_trace_service,
    work_service,
)
from app.services.lifecycle_service import LifecycleError, MoveResult
from app.services.work_service import Caller

router = APIRouter()


async def get_caller(
    session: SessionDep, user: CurrentUser, token: AgentTokenDep, scope: TokenScopeDep
) -> Caller:
    return await work_service.caller_for(
        session, user, token, is_agent=scope == TokenScope.agent
    )


CallerDep = Annotated[Caller, Depends(get_caller)]


def http(exc: LifecycleError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail())


async def _feature(session: SessionDep, ref: str) -> ProductFeature:
    try:
        return await lifecycle_service.require(session, ref)
    except LifecycleError as exc:
        raise http(exc) from exc


async def _project(session: SessionDep, project_id: int) -> Project:
    project = await session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"code": "not_found", "message": "Project not found"})
    return project


async def _cockpit(session: SessionDep, feature: ProductFeature, caller: Caller) -> dict[str, Any]:
    loaded = await lifecycle_service.load(session, feature)
    return await lifecycle_service.cockpit(session, loaded, caller)


async def _changed(feature: ProductFeature, what: str) -> None:
    await publish({"type": "lifecycle", "project_id": feature.project_id,
                   "feature_id": feature.id, "key": feature.key, "change": what})


async def _moved(
    session: SessionDep, caller: Caller, result: MoveResult, what: str
) -> dict[str, Any]:
    await session.commit()
    feature = result.feature
    await session.refresh(feature)
    events = await lifecycle_service.event_views(session, [result.event, *result.followed])
    await _changed(feature, what)
    return {
        "feature": await _cockpit(session, feature, caller),
        "event": events[0],
        "followed": events[1:],
        "recorded": [lifecycle_service.result_view(r) for r in result.recorded],
        "unused_waivers": result.unused_waivers,
    }


# --------------------------------------------------------------------------- #
# A project's features: the board, and adding an idea
# --------------------------------------------------------------------------- #


@router.get("/projects/{project_id}/features", response_model=FeatureBoard)
async def list_features(
    session: SessionDep,
    _: CurrentUser,
    project_id: int,
    include_closed: Annotated[bool, Query()] = True,
) -> dict[str, Any]:
    """The lifecycle board: a column per stage and a card per feature, with its checks at a
    glance, the oldest wait on a person and its stories' progress."""
    await _project(session, project_id)
    return {
        "project_id": project_id,
        "columns": lifecycle_service.board_columns(),
        "features": await lifecycle_service.list_cards(
            session, [project_id], include_closed=include_closed
        ),
    }


@router.post("/projects/{project_id}/features", response_model=FeatureCockpit,
             status_code=status.HTTP_201_CREATED)
async def create_feature(
    session: SessionDep, caller: CallerDep, project_id: int, payload: FeatureCreate,
    response: Response,
) -> dict[str, Any]:
    """Add an idea (any contributor, a session too): the feature starts in its idea stage with
    a key `<PROJECT>-F<n>`; its owner defaults to the caller. With a `client_ref`, a create
    sent twice answers the first feature (200, `existing: true`)."""
    project = await _project(session, project_id)
    ref_key, found = await refs.lookup(
        session, ClientRefEntity.feature, payload.client_ref, payload.client_namespace,
        caller.user_id, parent=("project_id", project_id),
    )
    if found is not None:
        refs.answered(response)
        return {**await _cockpit(session, found, caller), "existing": True}
    try:
        feature = await lifecycle_service.create_feature(
            session, project, caller,
            payload.model_dump(exclude_unset=True, exclude={"client_ref", "client_namespace"}),
        )
    except LifecycleError as exc:
        await session.rollback()
        raise http(exc) from exc
    client_refs.remember(session, ref_key, feature.id, caller.user_id, caller.token_id)
    winner = await refs.commit(
        session, ref_key, caller.user_id, parent=("project_id", project_id),
    )
    if winner is not None:
        refs.answered(response)
        # The losing create was rolled back, which expired the caller's rows too.
        await session.refresh(caller.user)
        if caller.token is not None:
            await session.refresh(caller.token)
        return {**await _cockpit(session, winner, caller), "existing": True}
    await session.refresh(feature)
    await _changed(feature, "created")
    return await _cockpit(session, feature, caller)


# --------------------------------------------------------------------------- #
# One feature
# --------------------------------------------------------------------------- #


@router.get("/lifecycle/features/{ref}", response_model=FeatureCockpit)
async def get_feature(session: SessionDep, caller: CallerDep, ref: str) -> dict[str, Any]:
    """The cockpit: the stage strip with each check and its evidence, the idea, the outcome,
    the documents, specs, decisions, plans and tasks, the waits, the profile (connected), the
    next step and what the caller may do. `ref` is an id or a key (`PAY-F3`)."""
    return await _cockpit(session, await _feature(session, ref), caller)


@router.patch("/lifecycle/features/{ref}", response_model=FeatureCockpit)
async def update_feature(
    session: SessionDep, caller: CallerDep, ref: str, payload: FeatureUpdate
) -> dict[str, Any]:
    """The idea's fields, the owner, the outcome and the epic (the owner or a planner).
    Never the stage or the state: advance, reopen and state move a feature."""
    feature = await _feature(session, ref)
    try:
        await lifecycle_service.update_feature(
            session, feature, caller, payload.model_dump(exclude_unset=True)
        )
    except LifecycleError as exc:
        await session.rollback()
        raise http(exc) from exc
    await session.commit()
    await session.refresh(feature)
    await _changed(feature, "updated")
    return await _cockpit(session, feature, caller)


@router.delete("/lifecycle/features/{ref}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_feature(session: SessionDep, caller: CallerDep, ref: str) -> Response:
    """A planner's, a person's, while the feature is an idea or abandoned (otherwise abandon
    it). Its specs, plans and decisions stay, unlinked."""
    feature = await _feature(session, ref)
    project_id, fid, key = feature.project_id, feature.id, feature.key
    try:
        await lifecycle_service.delete_feature(session, feature, caller)
    except LifecycleError as exc:
        await session.rollback()
        raise http(exc) from exc
    await session.commit()
    await publish({"type": "lifecycle", "project_id": project_id, "feature_id": fid,
                   "key": key, "change": "deleted"})
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/lifecycle/features/{ref}/history", response_model=list[FeatureEventRead])
async def feature_history(session: SessionDep, _: CurrentUser, ref: str) -> list[dict[str, Any]]:
    """Every move: who made it (canopy, a person, or a person's agent), why, the checks as
    they stood and what was waived."""
    return await lifecycle_service.history(session, await _feature(session, ref))


@router.get("/lifecycle/features/{ref}/traceability", response_model=FeatureTrace)
async def feature_traceability(
    session: SessionDep, user: CurrentUser, impersonator: Impersonator, ref: str
) -> FeatureTrace:
    """From each story to its task, pull requests, reviews (their citations only while the
    learning suite is connected) and QA reports (each case's references and result), and its
    criteria with their verdicts and evidence; where a spec has no stories, each of its tasks
    as a unit with the spec's criteria; the feature-wide criteria; the tasks no story or such
    spec owns; and the decisions with their fitness rules and, connected, the decision checks you
    may see. Every verdict is computed on this read."""
    feature = await _feature(session, ref)
    data = await lifecycle_trace_service.trace_for(session, feature, user, impersonator)
    return FeatureTrace.model_validate(data)


@router.post("/lifecycle/features/{ref}/advance", response_model=FeatureMoveRead)
async def advance_feature(
    session: SessionDep, caller: CallerDep, ref: str, payload: FeatureAdvance
) -> dict[str, Any]:
    """Forward past the exit checks (§4.4): a pass moves it; a failing check that does not
    block is recorded; a blocking one answers 409 `exit_checks_failing` with the list.
    Waiving a check that blocks is a person's (403 `human_only`)."""
    feature = await _feature(session, ref)
    try:
        result = await lifecycle_service.advance(
            session, feature, caller, target=payload.target,
            waivers={w.check: w.reason for w in payload.waive}, go_on=payload.go_on,
            note=payload.note,
        )
    except LifecycleError as exc:
        await session.rollback()
        raise http(exc) from exc
    return await _moved(session, caller, result, "advanced")


@router.post("/lifecycle/features/{ref}/reopen", response_model=FeatureMoveRead)
async def reopen_feature(
    session: SessionDep, caller: CallerDep, ref: str, payload: FeatureReopen
) -> dict[str, Any]:
    """Back to an earlier stage, with a reason (the owner, a planner, or a session)."""
    feature = await _feature(session, ref)
    try:
        result = await lifecycle_service.reopen(
            session, feature, caller, target=payload.target, reason=payload.reason
        )
    except LifecycleError as exc:
        await session.rollback()
        raise http(exc) from exc
    return await _moved(session, caller, result, "reopened")


@router.post("/lifecycle/features/{ref}/state", response_model=FeatureMoveRead)
async def set_feature_state(
    session: SessionDep, caller: CallerDep, ref: str, payload: FeatureStateChange
) -> dict[str, Any]:
    """Pause or resume; close from learn once its checks pass or each is waived with a
    reason; abandon (a person, with a reason). Closed and abandoned are final."""
    feature = await _feature(session, ref)
    try:
        result = await lifecycle_service.set_state(
            session, feature, caller, action=payload.action, reason=payload.reason,
            waivers={w.check: w.reason for w in payload.waive},
        )
    except LifecycleError as exc:
        await session.rollback()
        raise http(exc) from exc
    return await _moved(session, caller, result, payload.action)


# --------------------------------------------------------------------------- #
# An initiative's strip
# --------------------------------------------------------------------------- #


@router.get(
    "/initiatives/{initiative_id}/features",
    response_model=InitiativeFeatures,
    dependencies=[FeatureGate("portfolio.initiatives")],
)
async def initiative_features(
    session: SessionDep,
    _: CurrentUser,
    initiative_id: int,
    include_closed: Annotated[bool, Query()] = False,
) -> dict[str, Any]:
    """The initiative cockpit's strip: its projects' features by stage, and how many wait on
    a person."""
    if await session.get(Initiative, initiative_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"code": "not_found", "message": "Initiative not found"})
    project_ids = list((await session.execute(
        select(Project.id).where(col(Project.initiative_id) == initiative_id)
    )).scalars().all())
    cards: list[dict[str, Any]] = await lifecycle_service.list_cards(
        session, [int(p) for p in project_ids if p is not None], include_closed=include_closed
    )
    by_stage = dict.fromkeys(lifecycle.STAGES, 0)
    for card in cards:
        if card["state"] not in lifecycle_service.FINAL_STATES:
            by_stage[card["stage"]] += 1
    return {
        "initiative_id": initiative_id,
        "columns": lifecycle_service.board_columns(),
        "by_stage": by_stage,
        "waiting_on_person": sum(1 for c in cards if c["waiting"] is not None),
        "features": [FeatureCard.model_validate(c) for c in cards],
    }


# --------------------------------------------------------------------------- #
# A session's orientation
# --------------------------------------------------------------------------- #


@router.get("/lifecycle/summary", response_model=LifecycleSummary)
async def lifecycle_summary(session: SessionDep, user: CurrentUser) -> dict[str, Any]:
    """Each project's live features by stage with the number waiting on a person, and the
    features that wait on the caller (up to twenty of `GET /me/features`: an approval, a one-way
    decision, a plan to finalise, or every check passing) — what `get_workspace_context` reports
    (§10.4). `waiting_on_person` counts the approvals and decisions alone, whoever's they are."""
    projects = list((await session.execute(
        select(Project).order_by(col(Project.key))
    )).scalars().all())
    ids = [int(p.id) for p in projects if p.id is not None]
    counts = await lifecycle_service.stage_counts(session, ids)
    return {
        "projects": [
            {"project_id": p.id, "project_key": p.key, "by_stage": counts[int(p.id)]["by_stage"],
             "waiting_on_person": counts[int(p.id)]["waiting_on_person"]}
            for p in projects if p.id is not None and int(p.id) in counts
        ],
        "waiting_for_you": await lifecycle_service.waiting_for(session, user, ids, limit=20),
    }


# --------------------------------------------------------------------------- #
# The measures (§8): team-level, never a person
# --------------------------------------------------------------------------- #

Weeks = Annotated[int, Query(ge=1, le=lifecycle_metrics.WEEKS_MAX)]


async def _metrics(
    session: SessionDep, scope: str, scope_id: int, weeks: int
) -> LifecycleMetrics:
    data = await lifecycle_metrics_service.metrics_for(session, scope, scope_id, weeks)
    return LifecycleMetrics.model_validate(data)


@router.get("/projects/{project_id}/lifecycle/metrics", response_model=LifecycleMetrics)
async def project_lifecycle_metrics(
    session: SessionDep, _: CurrentUser, project_id: int,
    weeks: Weeks = lifecycle_metrics.WEEKS_DEFAULT,
) -> LifecycleMetrics:
    """How the project's features moved through the stages in the last `weeks` weeks: days
    per stage (P50/P85, paused time left out), waits on people, rework, waivers by check and
    the features per stage each week. Team-level only — never per person."""
    await _project(session, project_id)
    return await _metrics(session, "project", project_id, weeks)


@router.get("/initiatives/{initiative_id}/lifecycle/metrics", response_model=LifecycleMetrics)
async def initiative_lifecycle_metrics(
    session: SessionDep, _: CurrentUser, initiative_id: int,
    weeks: Weeks = lifecycle_metrics.WEEKS_DEFAULT,
) -> LifecycleMetrics:
    if await session.get(Initiative, initiative_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"code": "not_found", "message": "Initiative not found"})
    return await _metrics(session, "initiative", initiative_id, weeks)


@router.get("/teams/{team_id}/lifecycle/metrics", response_model=LifecycleMetrics)
async def team_lifecycle_metrics(
    session: SessionDep, _: CurrentUser, team_id: int,
    weeks: Weeks = lifecycle_metrics.WEEKS_DEFAULT,
) -> LifecycleMetrics:
    if await session.get(Team, team_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"code": "not_found", "message": "Team not found"})
    return await _metrics(session, "team", team_id, weeks)
