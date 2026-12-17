"""The learning-suite link, its handshake and development profiles — docs/LEARNING_SUITE.md
§2, §3 and §11. The whole router is gated by `integrations.learning_suite` (403
`feature_disabled` when off, which a session reads as standalone); the profile routes answer
409 `learning_suite_off` while the link is off.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.api.deps import (
    AdminUser,
    AgentTokenDep,
    CurrentUser,
    FeatureGate,
    HumanOnly,
    SessionDep,
    TokenScopeDep,
)
from app.core.events import publish
from app.models.base import DevProfileScope, TokenScope
from app.models.project import Task
from app.schemas.learning_suite import (
    DevProfileRead,
    DevProfileWrite,
    EffectiveProfileRead,
    HandshakeAnswer,
    HandshakeRequest,
    LearningSuiteRead,
    SuiteModeUpdate,
    WaiverCreate,
)
from app.schemas.work import WorkEventRead
from app.services import dev_profile_service, learning_suite, lifecycle_service, work_service
from app.services.learning_suite import SuiteError
from app.services.lifecycle_service import LifecycleError
from app.services.work_service import Caller

router = APIRouter()


async def get_caller(
    session: SessionDep, user: CurrentUser, token: AgentTokenDep, scope: TokenScopeDep
) -> Caller:
    return await work_service.caller_for(
        session, user, token, is_agent=scope == TokenScope.agent
    )


CallerDep = Annotated[Caller, Depends(get_caller)]


def http(exc: SuiteError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail())


async def _connected(session: SessionDep) -> None:
    try:
        await learning_suite.require_connected(session)
    except SuiteError as exc:
        raise http(exc) from exc


Connected = Annotated[None, Depends(_connected)]


# --------------------------------------------------------------------------- #
# The link
# --------------------------------------------------------------------------- #


@router.get("/integrations/learning-suite", response_model=LearningSuiteRead)
async def get_learning_suite(session: SessionDep, _: CurrentUser) -> dict[str, Any]:
    """The link: standalone or connected, the last handshake, the vocabulary (with the kits
    kept from earlier handshakes) and its changes, the link to the suite's knowledge home, and
    the profiles naming something the stored vocabulary lacks."""
    return await learning_suite.link_view(session)


@router.put("/admin/learning-suite", response_model=LearningSuiteRead)
async def set_learning_suite(
    session: SessionDep, admin: AdminUser, _human: HumanOnly, payload: SuiteModeUpdate
) -> dict[str, Any]:
    """Turn the link on or off (an admin; people-only). Off keeps every record already made;
    the panels hide live (SSE `learning_suite`)."""
    link = await learning_suite.set_mode(session, payload.mode, admin)
    await session.commit()
    await publish({"type": "learning_suite", "mode": link.mode})
    return await learning_suite.link_view(session)


@router.post(
    "/integrations/learning-suite/handshake",
    response_model=HandshakeAnswer,
    response_model_exclude_none=True,
)
async def handshake(
    session: SessionDep,
    user: CurrentUser,
    scope: TokenScopeDep,
    token: AgentTokenDep,
    payload: HandshakeRequest,
) -> dict[str, Any]:
    """How a session finds out whether it is connected (any caller, agent tokens included):
    standalone with a reason and nothing stored, or connected with the repository's projects,
    the caller's rights, canopy's vocabulary and the gate map (Appendix A.1)."""
    request = learning_suite.HandshakeInput(
        suite_name=payload.suite.name, suite_version=payload.suite.version,
        contract=payload.contract, vocabulary=payload.vocabulary, rulebook=payload.rulebook,
        repo=payload.repo, paths=payload.paths, session_ref=payload.session,
    )
    try:
        answer = await learning_suite.handshake(
            session, user=user, scope=scope, token=token, request=request
        )
    except SuiteError as exc:
        await session.rollback()
        raise http(exc) from exc
    if answer["mode"] == "connected":
        await session.commit()
        await publish({"type": "learning_suite", "mode": "connected", "handshake": True})
    return answer


# --------------------------------------------------------------------------- #
# Development profiles
# --------------------------------------------------------------------------- #


async def _target(session: SessionDep, level: str, scope_id: int) -> dev_profile_service.Target:
    try:
        return await dev_profile_service.target_for(session, level, scope_id)
    except SuiteError as exc:
        raise http(exc) from exc


async def _write(
    session: SessionDep, caller: Caller, level: str, scope_id: int, payload: DevProfileWrite
) -> dict[str, Any]:
    target = await _target(session, level, scope_id)
    try:
        await dev_profile_service.write(
            session, target, payload.model_dump(exclude_unset=True), caller
        )
    except SuiteError as exc:
        await session.rollback()
        raise http(exc) from exc
    await session.commit()
    await publish({"type": "dev_profile", "project_id": target.project.id,
                   "scope_level": level, "scope_id": scope_id})
    return await dev_profile_service.view(session, target)


async def _remove(session: SessionDep, caller: Caller, level: str, scope_id: int) -> Response:
    target = await _target(session, level, scope_id)
    try:
        await dev_profile_service.remove(session, target, caller)
    except SuiteError as exc:
        await session.rollback()
        raise http(exc) from exc
    await session.commit()
    await publish({"type": "dev_profile", "project_id": target.project.id,
                   "scope_level": level, "scope_id": scope_id})
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/projects/{project_id}/dev-profile", response_model=DevProfileRead)
async def get_project_profile(
    session: SessionDep, _: CurrentUser, _on: Connected, project_id: int
) -> dict[str, Any]:
    return await dev_profile_service.view(
        session, await _target(session, DevProfileScope.project.value, project_id)
    )


@router.put("/projects/{project_id}/dev-profile", response_model=DevProfileRead)
async def put_project_profile(
    session: SessionDep, caller: CallerDep, _on: Connected, project_id: int,
    payload: DevProfileWrite,
) -> dict[str, Any]:
    """A planner of the project, a person (§3.3): its floor binds every task in it."""
    return await _write(session, caller, DevProfileScope.project.value, project_id, payload)


@router.delete("/projects/{project_id}/dev-profile", status_code=204)
async def delete_project_profile(
    session: SessionDep, caller: CallerDep, _on: Connected, project_id: int
) -> Response:
    return await _remove(session, caller, DevProfileScope.project.value, project_id)


@router.get("/tasks/{task_id}/dev-profile", response_model=DevProfileRead)
async def get_task_profile(
    session: SessionDep, _: CurrentUser, _on: Connected, task_id: int
) -> dict[str, Any]:
    return await dev_profile_service.view(
        session, await _target(session, DevProfileScope.task.value, task_id)
    )


@router.put("/tasks/{task_id}/dev-profile", response_model=DevProfileRead)
async def put_task_profile(
    session: SessionDep, caller: CallerDep, _on: Connected, task_id: int,
    payload: DevProfileWrite,
) -> dict[str, Any]:
    """A planner, or the task's assignee above the floor; the floor only a planner, a
    person. Below a floor set above: 422 `below_floor`."""
    return await _write(session, caller, DevProfileScope.task.value, task_id, payload)


@router.delete("/tasks/{task_id}/dev-profile", status_code=204)
async def delete_task_profile(
    session: SessionDep, caller: CallerDep, _on: Connected, task_id: int
) -> Response:
    return await _remove(session, caller, DevProfileScope.task.value, task_id)


# A feature's profile sits between its tasks' and its project's (§3.2): with the lifecycle's
# gate as well as the link's.
_LIFECYCLE = [FeatureGate("planning.lifecycle")]


async def _feature_id(session: SessionDep, ref: str) -> int:
    try:
        feature = await lifecycle_service.require(session, ref)
    except LifecycleError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail()) from exc
    assert feature.id is not None
    return feature.id


@router.get("/lifecycle/features/{ref}/dev-profile", response_model=DevProfileRead,
            dependencies=_LIFECYCLE)
async def get_feature_profile(
    session: SessionDep, _: CurrentUser, _on: Connected, ref: str
) -> dict[str, Any]:
    return await dev_profile_service.view(
        session, await _target(session, DevProfileScope.feature.value,
                               await _feature_id(session, ref))
    )


@router.put("/lifecycle/features/{ref}/dev-profile", response_model=DevProfileRead,
            dependencies=_LIFECYCLE)
async def put_feature_profile(
    session: SessionDep, caller: CallerDep, _on: Connected, ref: str,
    payload: DevProfileWrite,
) -> dict[str, Any]:
    """A planner, or the feature's owner above the floor; the floor only a planner, a
    person. Its stages' efforts decide which exit checks block (§4.3)."""
    return await _write(session, caller, DevProfileScope.feature.value,
                        await _feature_id(session, ref), payload)


@router.delete("/lifecycle/features/{ref}/dev-profile", status_code=204,
               dependencies=_LIFECYCLE)
async def delete_feature_profile(
    session: SessionDep, caller: CallerDep, _on: Connected, ref: str
) -> Response:
    return await _remove(session, caller, DevProfileScope.feature.value,
                         await _feature_id(session, ref))


@router.get("/tasks/{task_id}/dev-profile/effective", response_model=EffectiveProfileRead)
async def get_effective_profile(
    session: SessionDep, _: CurrentUser, _on: Connected, task_id: int
) -> dict[str, Any]:
    """The task's layers (task, project) resolved, with the layers themselves (Appendix A.2)."""
    return await dev_profile_service.effective(
        session, await _target(session, DevProfileScope.task.value, task_id)
    )


@router.post("/tasks/{task_id}/dev-profile/waivers", response_model=WorkEventRead,
             status_code=201)
async def record_waiver(
    session: SessionDep, caller: CallerDep, _on: Connected, task_id: int, payload: WaiverCreate
) -> Any:
    """A session's run below the floor, waived (the suite's `--below-floor`): recorded on the
    task as a `profile_waived` work event, which the retrospective counts. A planner of the
    project, the task's assignee or the session holding its claim (§3.3)."""
    task = await session.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    try:
        await dev_profile_service.check_waiver_permission(session, task, caller)
        event = dev_profile_service.record_waiver(
            session, task, caller, reason=payload.reason, violations=payload.violations,
            session_ref=payload.session,
        )
    except SuiteError as exc:
        raise http(exc) from exc
    await session.commit()
    await session.refresh(event)
    await work_service.notify(task.project_id, task.id)
    return event
