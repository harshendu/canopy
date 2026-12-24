"""The knowledge index — docs/LEARNING_SUITE.md §7 (C5).

Gated by `governance.docs` and `integrations.learning_suite` at include time (403
`feature_disabled`), and every route also needs the link connected (409 `learning_suite_off`):
off, entries are kept and hidden (§2.4, §14). A push is titles and links only. A person shares
their own index of a project, and it or a planner of the project stops it: both are a person's
acts (403 `human_only` for an agent token, refused under impersonation).
"""

import asyncio
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.exc import DBAPIError

from app.api.deps import (
    AgentTokenDep,
    CurrentUser,
    Impersonator,
    SessionDep,
    ShareHuman,
    StopHuman,
)
from app.core.events import publish
from app.models.architecture import ArchitectureComponent, ArchitectureDecision
from app.models.base import KnowledgeKind
from app.schemas.knowledge import (
    ComponentKnowledge,
    KnowledgeEntryRead,
    KnowledgeIndexList,
    KnowledgeIndexRead,
    KnowledgeList,
    KnowledgePush,
    KnowledgePushResult,
    KnowledgeShareIn,
    KnowledgeSummary,
    RunTargetRead,
)
from app.services import knowledge_index, learning_suite
from app.services.knowledge_index import EntryIn, IndexView, KnowledgeError, PushIn, Shown
from app.services.learning_suite import SuiteError
from app.services.work_brief import sanitize

logger = logging.getLogger(__name__)
router = APIRouter()

# A push that lost a race at the database (another push of the same entries took their keys, or
# two deadlocked) is made again, in a new transaction that reads what the other wrote.
PUSH_TRIES = 5


async def _connected(session: SessionDep) -> None:
    try:
        await learning_suite.require_connected(session)
    except SuiteError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail()) from exc


Connected = Annotated[None, Depends(_connected)]


def _http(exc: KnowledgeError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail())


def _read(item: Shown) -> KnowledgeEntryRead:
    """An entry as sessions read it: pushed text is content, so it goes through
    `work_brief.sanitize` (no HTML comments, no invisible characters) on the way back."""
    entry = item.entry
    assert entry.id is not None
    return KnowledgeEntryRead(
        id=entry.id, source=entry.source, ref=sanitize(entry.ref), kind=entry.kind,
        title=sanitize(entry.title), level=entry.level, state=entry.state,
        shown_state=item.shown_state, scope_level=entry.scope_level, scope_id=entry.scope_id,
        scope_label=sanitize(entry.scope_label) or None,
        adr_id=item.adr_id, home_url=entry.home_url,
        home_provider=knowledge_index.home_provider(entry.home_url),
        home_doc_id=entry.home_doc_id, source_version=entry.source_version,
        counts={k: v for k, v in (entry.counts or {}).items() if isinstance(v, int)},
        personal=item.personal, component_ids=item.component_ids,
        targets=[RunTargetRead(**t) for t in knowledge_index.run_targets(entry)],
        pushed_at=entry.pushed_at, shared_by=item.shared_by, yours=item.yours,
    )


async def _announce(view: IndexView, project_id: int) -> None:
    """A share changed what others see on the project."""
    if view.changed:
        await publish({"type": "knowledge", "project_id": project_id})


@router.post("/knowledge/push", response_model=KnowledgePushResult)
async def push_knowledge(
    payload: KnowledgePush,
    session: SessionDep,
    user: CurrentUser,
    impersonator: Impersonator,
    token: AgentTokenDep,
    _: Connected,
) -> KnowledgePushResult:
    """Upsert a scope's entries by reference; a complete push retires the scope's unlisted
    entries. Shared when the home document is a shared one, or the pusher shares this index;
    personal otherwise."""
    push = PushIn(
        project_id=payload.project_id,
        entries=[EntryIn(**entry.model_dump()) for entry in payload.entries],
        scope_level=payload.scope_level.value, scope_label=payload.scope_label,
        source_version=payload.source_version, complete=payload.complete,
        retired=list(payload.retired), home_doc_id=payload.home_doc_id,
    )
    for attempt in range(1, PUSH_TRIES + 1):
        try:
            result = await knowledge_index.apply_push(
                session, user=user, impersonator=impersonator, push=push,
                token_project_ids=token.project_ids or () if token is not None else ())
            await session.commit()
            break
        except KnowledgeError as exc:
            await session.rollback()
            raise _http(exc) from exc
        except DBAPIError as exc:
            await session.rollback()
            if attempt == PUSH_TRIES:
                # Kept in the log: the answer hides a failure that is no race.
                logger.warning("a knowledge push failed %s times", PUSH_TRIES, exc_info=exc)
                raise HTTPException(status_code=409, detail={
                    "code": "push_conflict", "retryable": True,
                    "message": "The entries could not be written, as other pushes of them may be "
                    "under way. Nothing of this push was kept: push it again."}) from exc
            # The rollback expired the rows the next try reads.
            for row in (user, impersonator, token):
                if row is not None:
                    await session.refresh(row)
            await asyncio.sleep(0.05 * attempt)
    # A personal index is its owner's alone: no project-wide event announces it.
    changed = result["added"] or result["updated"] or result["retired"]
    if changed and result["shared_through"] is not None:
        await publish({"type": "knowledge", "project_id": payload.project_id})
    return KnowledgePushResult.model_validate(result)


@router.get("/knowledge", response_model=KnowledgeList)
async def list_knowledge(
    session: SessionDep,
    user: CurrentUser,
    impersonator: Impersonator,
    _: Connected,
    project_id: int | None = None,
    kind: KnowledgeKind | None = None,
    component_id: int | None = None,
    adr_id: int | None = None,
    include_retired: Annotated[bool, Query()] = False,
) -> KnowledgeList:
    """The entries you may see — a project's (its own scope and the workspace's) with the
    Knowledge tab's summary, or filtered by kind, component or decision. A component or a
    decision alone reads its project's (a workspace entry matched by name)."""
    scope_project = project_id
    if scope_project is None and component_id is not None:
        component = await session.get(ArchitectureComponent, component_id)
        if component is None:
            raise HTTPException(status_code=404, detail="Component not found")
        scope_project = component.project_id
    if scope_project is None and adr_id is not None:
        decision = await session.get(ArchitectureDecision, adr_id)
        if decision is None:
            raise HTTPException(status_code=404, detail="Decision not found")
        scope_project = decision.project_id
    shown = await knowledge_index.list_entries(
        session, user, impersonator, project_id=scope_project,
        kind=kind.value if kind is not None else None, component_id=component_id,
        adr_id=adr_id, include_retired=include_retired)
    summary = None
    if project_id is not None:
        # The summary reads the project's whole live set, whatever the list is filtered by:
        # a retired profile no longer covers its component.
        everything = shown
        if kind is not None or component_id is not None or adr_id is not None or (
            include_retired
        ):
            everything = await knowledge_index.list_entries(
                session, user, impersonator, project_id=project_id)
        summary = KnowledgeSummary.model_validate(
            await knowledge_index.summary(session, project_id, everything))
    return KnowledgeList(entries=[_read(item) for item in shown], summary=summary)


@router.get("/knowledge/indexes", response_model=KnowledgeIndexList)
async def list_knowledge_indexes(
    session: SessionDep,
    user: CurrentUser,
    impersonator: Impersonator,
    _: Connected,
    project_id: int,
) -> KnowledgeIndexList:
    """Your own indexes of a project, and everyone's shared ones."""
    try:
        views = await knowledge_index.list_indexes(session, user, impersonator, project_id)
    except KnowledgeError as exc:
        raise _http(exc) from exc
    return KnowledgeIndexList(indexes=[KnowledgeIndexRead.model_validate(v) for v in views])


@router.post("/knowledge/shares", response_model=KnowledgeIndexRead)
async def share_knowledge(
    payload: KnowledgeShareIn,
    session: SessionDep,
    user: CurrentUser,
    impersonator: Impersonator,
    _human: ShareHuman,
    _: Connected,
) -> KnowledgeIndexRead:
    """Share your own index of a project with everyone who uses canopy (a person's act)."""
    try:
        view = await knowledge_index.share_index(
            session, user=user, impersonator=impersonator, project_id=payload.project_id,
            index_key=payload.index_key, digest=payload.digest)
    except KnowledgeError as exc:
        await session.rollback()
        raise _http(exc) from exc
    await session.commit()
    await _announce(view, payload.project_id)
    return KnowledgeIndexRead.model_validate(view)


@router.delete("/knowledge/shares/{share_id}", response_model=KnowledgeIndexRead)
async def stop_sharing_knowledge(
    share_id: int,
    session: SessionDep,
    user: CurrentUser,
    impersonator: Impersonator,
    _human: StopHuman,
    _: Connected,
) -> KnowledgeIndexRead:
    """Stop a share: its entries are its owner's alone again (a person's act)."""
    try:
        view = await knowledge_index.stop_sharing(
            session, user=user, impersonator=impersonator, share_id=share_id)
    except KnowledgeError as exc:
        await session.rollback()
        raise _http(exc) from exc
    await session.commit()
    await _announce(view, view.project_id)
    return KnowledgeIndexRead.model_validate(view)


@router.get("/architecture/components/{component_id}/knowledge",
            response_model=ComponentKnowledge)
async def component_knowledge(
    component_id: int,
    session: SessionDep,
    user: CurrentUser,
    impersonator: Impersonator,
    _: Connected,
) -> ComponentKnowledge:
    """What reviewers know about a component: its house rules, decision checks, profile (with
    its facts count) and lessons."""
    component = await session.get(ArchitectureComponent, component_id)
    if component is None:
        raise HTTPException(status_code=404, detail="Component not found")
    groups = await knowledge_index.component_knowledge(session, user, impersonator, component)
    assert component.id is not None

    def items(kind: KnowledgeKind) -> list[KnowledgeEntryRead]:
        return [_read(item) for item in groups[kind.value]]

    return ComponentKnowledge(
        component_id=component.id, component_name=component.name,
        house_rules=items(KnowledgeKind.house_rule),
        decision_checks=items(KnowledgeKind.decision_check),
        profiles=items(KnowledgeKind.component_profile),
        lessons=items(KnowledgeKind.lesson), run_recipes=items(KnowledgeKind.run_recipe),
    )
