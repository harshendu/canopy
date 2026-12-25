"""Who may apply what a proposal carries (USER_FLOWS §AA): what the same write needs at its own
route.

`NEEDS` says it for every entity and action, `FIELD_NEEDS` for a field that takes more.
`tests/test_proposal_rights.py` asks each one both ways, from a proposal and at its route, and
fails for an entity, action or field with no row.

Two questions, in the order the apply route asks them:

- **the role** (`planner_only`, pure): what an architect or engineering manager applies, whoever
  plans the project. The review page names these before the click.
- **the reach** (`ensure_reach`): that the person may make each write where it lands, by the very
  check its route runs. An initiative's proposal reaches projects with an owner of their own, a
  doc link a document filed elsewhere, a sprint change a team's sprint.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from enum import StrEnum
from typing import Any

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.base import DocLinkEntity, DocScope, ProposalAction, ProposalEntity
from app.models.doc import DocReference
from app.models.lifecycle import ProductFeature
from app.models.project import Milestone, Project, Task
from app.models.proposal import ProposalItem
from app.models.sprint import Sprint
from app.models.user import User
from app.services import access, design_docs


class Need(StrEnum):
    contribute = "contribute"  # any contributor's
    plan = "plan"  # who may plan the project it lands in
    role = "role"  # a planner's role
    govern = "govern"  # that role, and the right to plan the project
    adr = "adr"  # a contributor's; a planner's only where they may plan
    feature = "feature"  # the feature's owner's, or a planner's of its project
    doc_home = "doc_home"  # who may file a document there
    doc_link = "doc_link"  # who may change the document and the record it is linked to
    sprint = "sprint"  # a planner's role, and the right to plan the team's sprints
    profile = "profile"  # `proposals.check_learning_items`, which the apply route runs too


_E, _A = ProposalEntity, ProposalAction

NEEDS: dict[tuple[ProposalEntity, ProposalAction], Need] = {
    (_E.task, _A.create): Need.plan,
    (_E.task, _A.update): Need.plan,
    (_E.dependency, _A.create): Need.plan,
    (_E.milestone, _A.create): Need.plan,
    (_E.milestone, _A.update): Need.plan,
    (_E.blocker, _A.create): Need.contribute,
    (_E.blocker, _A.resolve): Need.contribute,
    (_E.risk, _A.create): Need.role,
    (_E.risk, _A.update): Need.role,
    (_E.outcome, _A.create): Need.role,
    (_E.outcome, _A.update): Need.role,
    (_E.decision, _A.create): Need.adr,
    (_E.doc_reference, _A.create): Need.doc_home,
    (_E.doc_link, _A.create): Need.doc_link,
    (_E.rule, _A.create): Need.govern,
    (_E.dev_profile, _A.update): Need.profile,
    (_E.feature, _A.create): Need.contribute,
    (_E.feature, _A.update): Need.feature,
    (_E.code_binding, _A.create): Need.role,
}
FIELD_NEEDS: dict[tuple[ProposalEntity, str], Need] = {(_E.task, "sprint_id"): Need.sprint}

_ROLE_NEEDS = frozenset({Need.role, Need.govern, Need.sprint})
# What the refusal and the review page call each change that takes the role.
_WHAT: dict[ProposalEntity, str] = {
    _E.rule: "a delivery rule",
    _E.risk: "a risk",
    _E.outcome: "an outcome",
    _E.code_binding: "where a component lives in code",
    _E.task: "a task's sprint",
}


def needs_of(item: ProposalItem, payload: dict[str, Any]) -> list[Need]:
    """What applying this change takes. One the table doesn't know takes a planner's role."""
    needs = [NEEDS.get((item.entity_type, item.action), Need.role)]
    needs += [need for (entity, field), need in FIELD_NEEDS.items()
              if entity == item.entity_type and field in payload]
    return needs


def planner_only(item: ProposalItem, payload: dict[str, Any]) -> str | None:
    """What this change writes that takes a planner's role, in words; None when anyone who may
    plan the project applies it. Pure."""
    if _ROLE_NEEDS.isdisjoint(needs_of(item, payload)):
        return None
    return _WHAT.get(item.entity_type, "a planner's change")


# --------------------------------------------------------------------------- #
# The reach
# --------------------------------------------------------------------------- #

_Check = Callable[
    [AsyncSession, User, ProposalItem, dict[str, Any], Sequence[ProposalItem]], Awaitable[None]]


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


async def _planned_projects(
    session: AsyncSession, item: ProposalItem, payload: dict[str, Any]
) -> set[int]:
    """The projects a planning change writes to: its own, or its tasks'. A target that is gone
    is left to the item checks."""
    if item.action == ProposalAction.create and item.entity_type != ProposalEntity.dependency:
        project_id = _int(payload.get("project_id"))
        return {project_id} if project_id is not None else set()
    if item.entity_type == ProposalEntity.milestone:
        milestone = await session.get(Milestone, item.entity_id or 0)
        return {milestone.project_id} if milestone is not None else set()
    ids = ([payload.get("predecessor_id"), payload.get("successor_id")]
           if item.entity_type == ProposalEntity.dependency else [item.entity_id])
    tasks = [await session.get(Task, i) for v in ids if (i := _int(v)) is not None]
    return {t.project_id for t in tasks if t is not None}


async def _plan(
    session: AsyncSession, user: User, item: ProposalItem, payload: dict[str, Any],
    _: Sequence[ProposalItem],
) -> None:
    for project_id in sorted(await _planned_projects(session, item, payload)):
        if await session.get(Project, project_id) is not None:
            await access.ensure_project_planner(session, user, project_id)


async def _adr(
    session: AsyncSession, user: User, item: ProposalItem, payload: dict[str, Any],
    _: Sequence[ProposalItem],
) -> None:
    project_id = _int(payload.get("project_id"))
    if project_id is not None:
        await access.ensure_project_editable(session, user, project_id)


async def _govern(
    session: AsyncSession, user: User, item: ProposalItem, payload: dict[str, Any],
    _: Sequence[ProposalItem],
) -> None:
    project = await session.get(Project, _int(payload.get("scope_id")) or 0)
    if project is not None and not await access.project_can_govern(session, user, project):
        raise HTTPException(status_code=403, detail={
            "code": "not_permitted",
            "message": "Only planners who may edit the project edit its rules"})


async def _feature(
    session: AsyncSession, user: User, item: ProposalItem, payload: dict[str, Any],
    _: Sequence[ProposalItem],
) -> None:
    from app.services import lifecycle_service, work_service

    feature = await session.get(ProductFeature, item.entity_id or 0)
    if feature is None:
        return
    try:
        await lifecycle_service.ensure_may_edit(
            session, await work_service.caller_for(session, user, None, is_agent=False),
            feature, await lifecycle_service.project_of(session, feature))
    except lifecycle_service.LifecycleError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail()) from exc


async def _sprint(
    session: AsyncSession, user: User, item: ProposalItem, payload: dict[str, Any],
    _: Sequence[ProposalItem],
) -> None:
    """The sprint it joins, or the one it leaves."""
    sprint_id = _int(payload.get("sprint_id"))
    if sprint_id is None and item.entity_id is not None:
        task = await session.get(Task, item.entity_id)
        sprint_id = task.sprint_id if task is not None else None
    sprint = await session.get(Sprint, sprint_id) if sprint_id is not None else None
    if sprint is not None:
        await access.ensure_sprint_manageable(session, user, sprint.team_id)


async def _doc_home(
    session: AsyncSession, user: User, item: ProposalItem, payload: dict[str, Any],
    _: Sequence[ProposalItem],
) -> None:
    scope_id = _int(payload.get("scope_id"))
    if scope_id is not None:
        await design_docs.ensure_home_writable(
            session, user, DocScope(str(payload.get("scope_level"))), scope_id)


async def _doc_link(
    session: AsyncSession, user: User, item: ProposalItem, payload: dict[str, Any],
    items: Sequence[ProposalItem],
) -> None:
    doc_id, entity_id = _int(payload.get("doc_id")), _int(payload.get("entity_id"))
    doc = await session.get(DocReference, doc_id) if doc_id is not None else None
    if (ref := payload.get("doc_ref")) is not None:
        # Staged here, and perhaps tracked already: then the link lands on that record.
        staged = next((i for i in items if i.ref == ref and not i.excluded), None)
        fields = {**(staged.payload or {}), **(staged.overrides or {})} if staged else {}
        if url := fields.get("url"):
            doc = await design_docs.find_by_identity(
                session, design_docs.classify(str(url), strict=False), shared_only=True)
    if doc is not None:
        await design_docs.ensure_doc_writable(session, user, doc)
    if entity_id is not None:  # a record made by this proposal is judged as its own change
        target = await design_docs.resolve_entity(
            session, DocLinkEntity(str(payload.get("entity_type"))), entity_id)
        await design_docs.ensure_target_writable(session, user, target, personal_doc=False)


_CHECKS: dict[Need, _Check] = {
    Need.plan: _plan, Need.adr: _adr, Need.govern: _govern, Need.feature: _feature,
    Need.sprint: _sprint, Need.doc_home: _doc_home, Need.doc_link: _doc_link,
}


async def ensure_reach(
    session: AsyncSession, user: User, item: ProposalItem, payload: dict[str, Any],
    items: Sequence[ProposalItem], position: int,
) -> None:
    """403, as the change's own route answers and naming the item, unless `user` may make this
    write where it lands. What is wrong with the change itself (a missing target, a bad value)
    is the item checks' to say."""
    for need in needs_of(item, payload):
        check = _CHECKS.get(need)
        if check is None:
            continue
        try:
            await check(session, user, item, payload, items)
            continue
        except design_docs.DocError as exc:
            status, detail = exc.status_code, {"code": exc.code, "message": exc.message}
        except HTTPException as exc:
            status = exc.status_code
            detail = dict(exc.detail) if isinstance(exc.detail, dict) else {
                "code": "not_permitted", "message": str(exc.detail)}
        except ValueError:
            continue
        if status == 403:
            raise HTTPException(status_code=403, detail={
                **detail, "message": f"Item {position}: {detail.get('message')}"})
