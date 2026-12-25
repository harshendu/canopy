"""Specs — spec-driven development: intent as the source of truth.

A `Spec` captures the problem and explicit, checkable **acceptance criteria** before work
begins; tasks implement it (`Task.spec_id`); an agent self-audits each criterion against the
implementation and records met/unmet. `GET /specs/{id}` returns the audit bundle (stories,
criteria, linked tasks, computed readiness). See `docs/AI_NATIVE_EXECUTION.md`.

C3 (docs/LEARNING_SUITE.md §5) makes requirements records: **stories** on a spec (`S-2`, each
with its task), criteria with their story, reference (`AC-2.1`), kind, priority and design
reference, and a verdict's **evidence and history** — `specs.set_criterion_status` is the one
writer of a verdict, whichever route sets it. The creates take a `client_ref`, so a create sent
twice makes one record.

**Structural writes are planning writes on the spec's project** (docs/LEARNING_SUITE.md §16.5):
creating, changing or deleting a spec or a story (setting or clearing its task included), a
criterion's structural fields (its story, reference, kind, priority, design reference) and
deleting a criterion each call `access.ensure_project_planner` on the spec's project, and on
the project of a task they link or unlink (`_plan_spec`; 403 `not_initiative_lead`). A
task's sign-off reads its story's criteria, so these writes decide what a hand-off must show.
Verdicts, evidence and a criterion's text stay any contributor's, but `waived` is a person's
verdict: an agent token that waives a criterion, or changes one a person waived, gets 403
`human_only` (`specs.check_waiver`, in the one writer; `specs.check_waived_edit`), and so does
one that deletes it, or a story or a spec that holds it (`specs.check_delete`, before anything
is deleted). A project with no owners and no team keeps the plain role rules;
a project's owner plans it whatever their role.
"""

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import ColumnElement
from sqlmodel import col, select

from app.api import refs
from app.api.deps import ContributorWriter, CurrentUser, SessionDep, is_planner
from app.api.v1.work import CallerDep
from app.models.base import ClientRefEntity, CriterionSource, DocLinkEntity, SpecStatus
from app.models.project import Project, Task
from app.models.spec import CriterionEvent, Spec, SpecCriterion, SpecStory
from app.models.user import User
from app.schemas.entities import (
    CLIENT_REF_FIELDS,
    CriterionEventPage,
    CriterionEventRead,
    CriterionEventSummary,
    CriterionEvidenceCreate,
    CriterionEvidenceResult,
    SpecCreate,
    SpecCriterionCreate,
    SpecCriterionRead,
    SpecCriterionUpdate,
    SpecDetail,
    SpecLinkedTask,
    SpecRead,
    SpecStoryCreate,
    SpecStoryRead,
    SpecStoryUpdate,
    SpecUpdate,
)
from app.services import client_refs, design_docs, lifecycle_service
from app.services import specs as spec_service
from app.services.access import ensure_project_planner, project_can_edit
from app.services.work_service import Caller

router = APIRouter()

# The criterion fields that shape a spec (its stories, its references): a planner's.
_STRUCTURAL = frozenset({"story_id", "ref", "kind", "priority", "design_ref"})


def _http(exc: spec_service.SpecError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail())


async def _get_spec(session: SessionDep, spec_id: int) -> Spec:
    spec = await session.get(Spec, spec_id)
    if spec is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Spec not found")
    return spec


async def _get_criterion(session: SessionDep, criterion_id: int) -> SpecCriterion:
    criterion = await session.get(SpecCriterion, criterion_id)
    if criterion is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Criterion not found")
    return criterion


async def _get_story(session: SessionDep, story_id: int) -> SpecStory:
    story = await session.get(SpecStory, story_id)
    if story is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Story not found")
    return story


async def _plan_spec(
    session: SessionDep, user: User, project_id: int, task_ids: list[int | None] | None = None
) -> None:
    """A structural spec write is a planning write on the spec's project, and on the project of
    each task it links or unlinks (see the module docstring): `ensure_project_planner` on
    each (403 `not_initiative_lead`). A story's task in another project than the spec's is the
    service's 422."""
    await ensure_project_planner(session, user, project_id)
    others: set[int] = set()
    for task_id in task_ids or []:
        task = await session.get(Task, task_id) if task_id is not None else None
        if task is not None and task.project_id != project_id:
            others.add(task.project_id)
    for other in sorted(others):
        await ensure_project_planner(session, user, other)


def _verdictor(caller: Caller) -> spec_service.Verdictor:
    return spec_service.Verdictor(
        kind=caller.actor_kind, user_id=caller.user_id, agent_token_id=caller.token_id
    )


async def _check_delete(session: SessionDep, caller: Caller, held: ColumnElement[bool]) -> None:
    """Before a story or a spec is deleted: the criteria it holds (`held`, a condition on
    `SpecCriterion`) may not include one a person waived when the caller is an agent token
    (`specs.check_delete`; 403 `human_only`). Reads only, so a refusal leaves nothing."""
    if not caller.is_agent:
        return
    criteria = (await session.execute(select(SpecCriterion).where(held))).scalars().all()
    try:
        spec_service.check_delete(_verdictor(caller), criteria)
    except spec_service.SpecError as exc:
        raise _http(exc) from exc


async def _criterion_read(
    session: SessionDep, criterion: SpecCriterion, *, existing: bool = False
) -> SpecCriterionRead:
    story = await session.get(SpecStory, criterion.story_id) if criterion.story_id else None
    read = SpecCriterionRead.model_validate(criterion)
    read.effective_priority = spec_service.effective_priority(criterion, story)
    read.existing = existing
    return read


async def _story_read(
    session: SessionDep, story: SpecStory, *, existing: bool = False
) -> SpecStoryRead:
    read = SpecStoryRead.model_validate(story)
    if story.task_id is not None:
        task = await session.get(Task, story.task_id)
        read.task_key = task.key if task is not None else None
    read.existing = existing
    return read


@router.get("/specs", response_model=list[SpecRead])
async def list_specs(
    session: SessionDep,
    _: CurrentUser,
    project_id: int | None = None,
    status: SpecStatus | None = None,
) -> list[Spec]:
    """Specs, newest first. Filter by project and/or status."""
    stmt = select(Spec)
    if project_id is not None:
        stmt = stmt.where(Spec.project_id == project_id)
    if status is not None:
        stmt = stmt.where(Spec.status == status)
    rows = await session.execute(stmt.order_by(col(Spec.id).desc()))
    return list(rows.scalars().all())


async def _check_feature(session: SessionDep, project_id: int, feature_id: int | None) -> None:
    """A spec names a feature of its own project (docs/LEARNING_SUITE.md §4.2)."""
    try:
        await lifecycle_service.check_link(session, project_id, feature_id)
    except lifecycle_service.LifecycleError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail()) from exc


@router.post("/specs", response_model=SpecRead, status_code=status.HTTP_201_CREATED)
async def create_spec(
    session: SessionDep, user: ContributorWriter, caller: CallerDep, payload: SpecCreate,
    response: Response,
) -> SpecRead:
    if await session.get(Project, payload.project_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"Project {payload.project_id} not found"
        )
    await _plan_spec(session, user, payload.project_id)
    ref_key, found = await refs.lookup(
        session, ClientRefEntity.spec, payload.client_ref, payload.client_namespace,
        caller.user_id, parent=("project_id", payload.project_id),
    )
    if found is not None:
        refs.answered(response)
        return SpecRead.model_validate(found).model_copy(update={"existing": True})
    await _check_feature(session, payload.project_id, payload.feature_id)
    spec = Spec(**payload.model_dump(exclude=CLIENT_REF_FIELDS))
    session.add(spec)
    await session.flush()
    client_refs.remember(session, ref_key, spec.id, caller.user_id, caller.token_id)
    winner = await refs.commit(
        session, ref_key, caller.user_id, parent=("project_id", payload.project_id),
    )
    if winner is not None:
        refs.answered(response)
        return SpecRead.model_validate(winner).model_copy(update={"existing": True})
    await session.refresh(spec)
    return SpecRead.model_validate(spec)


@router.get("/specs/{spec_id}", response_model=SpecDetail)
async def get_spec(
    session: SessionDep, _: CurrentUser, spec_id: int, history: bool = True
) -> SpecDetail:
    """The self-audit bundle: the spec, its stories (each with its task), its acceptance
    criteria, the tasks implementing it, and the computed readiness. Each criterion carries
    its latest verdict and evidence changes (`history`, the last 5, oldest first) and how many
    earlier ones are left out (`history_omitted`); `history=false` leaves them out. Evidence is
    a summary here, so the bundle stays small: notes cut to 280 characters, case references as
    a count, links kept (an event's, when it is not the criterion's current one). The history
    routes keep the whole events."""
    spec = await _get_spec(session, spec_id)
    criteria = await spec_service.criteria_of(session, spec_id)
    latest, counts = (
        await spec_service.recent_history(session, [int(c.id or 0) for c in criteria])
        if history else ({}, {})
    )
    stories = await spec_service.stories_of(session, [spec_id])
    tasks = list(
        (
            await session.execute(
                select(Task).where(Task.spec_id == spec_id).order_by(col(Task.id))
            )
        ).scalars()
    )
    keys = {t.id: t.key for t in tasks}
    by_id = {s.id: s for s in stories}
    met, total, ratio = spec_service.readiness(criteria)
    detail = SpecDetail.model_validate(spec)
    detail.criteria = []
    for c in criteria:
        read = SpecCriterionRead.model_validate(c)
        read.effective_priority = spec_service.effective_priority(
            c, by_id.get(c.story_id) if c.story_id is not None else None
        )
        read.evidence_note, read.evidence_note_cut = spec_service.cut_note(c.evidence_note)
        read.case_refs_count, read.case_refs = len(c.case_refs or []), None
        if history:
            shown = latest.get(int(c.id or 0), [])
            read.history = [
                CriterionEventSummary(**spec_service.event_summary(e, c.evidence_url))
                for e in shown
            ]
            read.history_omitted = counts.get(int(c.id or 0), 0) - len(shown)
        detail.criteria.append(read)
    detail.stories = []
    for s in stories:
        story_read = SpecStoryRead.model_validate(s)
        if s.task_id is not None:
            story_read.task_key = keys.get(s.task_id)
            if story_read.task_key is None:  # its task implements another spec now
                task = await session.get(Task, s.task_id)
                story_read.task_key = task.key if task is not None else None
        detail.stories.append(story_read)
    detail.linked_tasks = [SpecLinkedTask.model_validate(t) for t in tasks]
    detail.criteria_met = met
    detail.criteria_total = total
    detail.acceptance_ratio = ratio
    detail.docs_ready, detail.docs_pending = await design_docs.docs_readiness(
        session, DocLinkEntity.spec, spec_id
    )
    return detail


@router.patch("/specs/{spec_id}", response_model=SpecRead)
async def update_spec(
    session: SessionDep, user: ContributorWriter, spec_id: int, payload: SpecUpdate
) -> Spec:
    spec = await _get_spec(session, spec_id)
    await _plan_spec(session, user, spec.project_id)
    changes = payload.model_dump(exclude_unset=True)
    if "feature_id" in changes:
        await _check_feature(session, spec.project_id, changes["feature_id"])
    approving = changes.get("status") == SpecStatus.approved and spec.status != SpecStatus.approved
    for field, value in changes.items():
        setattr(spec, field, value)
    if approving:
        # Pin the source docs to the version the spec was approved on (§V9).
        await design_docs.pin_basis_links(session, DocLinkEntity.spec, [spec_id])
    await session.commit()
    await session.refresh(spec)
    return spec


@router.delete("/specs/{spec_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_spec(
    session: SessionDep, user: ContributorWriter, caller: CallerDep, spec_id: int
) -> None:
    """The spec with its stories, criteria and their history; its tasks stay, implementing
    nothing. Child rows go first: PostgreSQL and MySQL enforce the foreign keys. A spec that
    holds a criterion a person waived is a person's to delete (403 `human_only` for an agent
    token, `specs.check_delete`)."""
    spec = await session.get(Spec, spec_id)
    if spec is None:
        return
    linked = (await session.execute(select(Task).where(Task.spec_id == spec_id))).scalars().all()
    stories = await spec_service.stories_of(session, [spec_id])
    await _plan_spec(session, user, spec.project_id,
                     [t.id for t in linked] + [s.task_id for s in stories])
    await _check_delete(session, caller, col(SpecCriterion.spec_id) == spec_id)
    for task in linked:
        task.spec_id = None
    await spec_service.delete_records(session, [spec_id])
    await design_docs.drop_links_to(session, DocLinkEntity.spec, [spec_id])
    await session.delete(spec)
    await session.commit()


# --------------------------------------------------------------------------- #
# Stories (docs/LEARNING_SUITE.md §5.1)
# --------------------------------------------------------------------------- #


@router.post(
    "/specs/{spec_id}/stories", response_model=SpecStoryRead, status_code=status.HTTP_201_CREATED
)
async def add_story(
    session: SessionDep, user: ContributorWriter, caller: CallerDep, spec_id: int,
    payload: SpecStoryCreate, response: Response,
) -> SpecStoryRead:
    """A story on the spec: its reference (`S-3`, the next when unset), title, narrative (or
    its three parts), priority and, when it exists, its task (a leaf task of the spec's
    project, by a planner who may edit that project)."""
    spec = await _get_spec(session, spec_id)
    await _plan_spec(session, user, spec.project_id, [payload.task_id])
    ref_key, found = await refs.lookup(
        session, ClientRefEntity.spec_story, payload.client_ref, payload.client_namespace,
        caller.user_id, parent=("spec_id", spec_id),
    )
    if found is not None:
        refs.answered(response)
        return await _story_read(session, found, existing=True)
    text = payload.narrative or spec_service.narrative(payload.as_a, payload.i_want,
                                                       payload.so_that)
    try:
        story = await spec_service.add_story(
            session, spec, title=payload.title, narrative_text=text, ref=payload.ref,
            priority=payload.priority, sort_order=payload.sort_order, task_id=payload.task_id,
        )
    except spec_service.SpecError as exc:
        raise _http(exc) from exc
    client_refs.remember(session, ref_key, story.id, caller.user_id, caller.token_id)
    winner = await refs.commit(
        session, ref_key, caller.user_id, parent=("spec_id", spec_id),
    )
    if winner is not None:
        refs.answered(response)
        return await _story_read(session, winner, existing=True)
    await session.refresh(story)
    return await _story_read(session, story)


@router.patch("/spec-stories/{story_id}", response_model=SpecStoryRead)
async def update_story(
    session: SessionDep, user: ContributorWriter, story_id: int, payload: SpecStoryUpdate
) -> SpecStoryRead:
    """A story's reference, title, narrative (or its three parts), priority, order or task
    (null takes it away; a task, by a planner who may edit its project)."""
    story = await _get_story(session, story_id)
    spec = await _get_spec(session, story.spec_id)
    parts = {"as_a", "i_want", "so_that"}
    changes = payload.model_dump(exclude_unset=True, exclude=parts)
    # Setting or clearing its task touches both the task it had and the one it gets.
    await _plan_spec(session, user, spec.project_id,
                     [story.task_id, changes.get("task_id")] if "task_id" in changes else [])
    if "narrative" not in changes and parts & payload.model_fields_set:
        changes["narrative"] = spec_service.narrative(payload.as_a, payload.i_want,
                                                      payload.so_that)
    try:
        await spec_service.update_story(session, story, changes)
    except spec_service.SpecError as exc:
        raise _http(exc) from exc
    await session.commit()
    await session.refresh(story)
    return await _story_read(session, story)


@router.delete("/spec-stories/{story_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_story(
    session: SessionDep, user: ContributorWriter, caller: CallerDep, story_id: int
) -> None:
    """The story with its criteria and their history; its task stays. A story that holds a
    criterion a person waived is a person's to delete (403 `human_only` for an agent token,
    `specs.check_delete`)."""
    story = await session.get(SpecStory, story_id)
    if story is None:
        return
    spec = await _get_spec(session, story.spec_id)
    await _plan_spec(session, user, spec.project_id, [story.task_id])
    await _check_delete(session, caller, col(SpecCriterion.story_id) == story_id)
    await spec_service.delete_story(session, story)
    await session.commit()


# --------------------------------------------------------------------------- #
# Criteria (docs/LEARNING_SUITE.md §5.2)
# --------------------------------------------------------------------------- #


@router.post(
    "/specs/{spec_id}/criteria",
    response_model=SpecCriterionRead,
    status_code=status.HTTP_201_CREATED,
)
async def add_criterion(
    session: SessionDep, user: ContributorWriter, caller: CallerDep, spec_id: int,
    payload: SpecCriterionCreate, response: Response,
) -> SpecCriterionRead:
    """A criterion, a story's or feature-wide; a new criterion is open."""
    spec = await _get_spec(session, spec_id)
    await _plan_spec(session, user, spec.project_id)
    ref_key, found = await refs.lookup(
        session, ClientRefEntity.criterion, payload.client_ref, payload.client_namespace,
        caller.user_id, parent=("spec_id", spec_id),
    )
    if found is not None:
        refs.answered(response)
        return await _criterion_read(session, found, existing=True)
    try:
        criterion = await spec_service.add_criterion(
            session, spec, text=payload.text, verification=payload.verification,
            sort_order=payload.sort_order, story_id=payload.story_id, ref=payload.ref,
            kind=payload.kind, priority=payload.priority, design_ref=payload.design_ref,
        )
    except spec_service.SpecError as exc:
        raise _http(exc) from exc
    client_refs.remember(session, ref_key, criterion.id, caller.user_id, caller.token_id)
    winner = await refs.commit(
        session, ref_key, caller.user_id, parent=("spec_id", spec_id),
    )
    if winner is not None:
        refs.answered(response)
        return await _criterion_read(session, winner, existing=True)
    await session.refresh(criterion)
    return await _criterion_read(session, criterion)


@router.patch("/criteria/{criterion_id}", response_model=SpecCriterionRead)
async def update_criterion(
    session: SessionDep, user: ContributorWriter, caller: CallerDep, criterion_id: int,
    payload: SpecCriterionUpdate,
) -> SpecCriterionRead:
    """Record the self-audit result for one criterion (met / unmet; waived is a person's), or
    edit its text and verification — open to any contributor, the implementing engineer or the
    agent. Its story, reference, kind, priority and design reference are a planner's who may
    edit the spec's project. A criterion a person waived is theirs as it stands: an agent
    token's change to it is refused (`specs.check_waiver`, `specs.check_waived_edit`)."""
    criterion = await _get_criterion(session, criterion_id)
    changes = payload.model_dump(exclude_unset=True)
    structural = sorted(_STRUCTURAL & changes.keys())
    if structural:
        spec = await _get_spec(session, criterion.spec_id)
        project = await session.get(Project, spec.project_id)
        if not is_planner(user) and (
            project is None or not await project_can_edit(session, user, project)
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "planner_only",
                    "message": f"A planner sets a criterion's {', '.join(structural)}.",
                },
            )
        await _plan_spec(session, user, spec.project_id)
    verdict = changes.pop("status", None)
    by = _verdictor(caller)
    try:
        if changes:
            before = spec_service.criterion_fields(criterion)
            await spec_service.update_criterion(session, criterion, changes)
            spec_service.check_waived_edit(by, criterion, before)
        if verdict is not None:
            await spec_service.set_criterion_status(
                session, criterion, verdict, by=by, source=CriterionSource.update
            )
    except spec_service.SpecError as exc:
        # What the edit flushed before a refusal goes with it, here and not at the session's
        # close; nothing on this path publishes or queues (tests/test_agent_person_only.py).
        await session.rollback()
        raise _http(exc) from exc
    await session.commit()
    await session.refresh(criterion)
    return await _criterion_read(session, criterion)


@router.delete("/criteria/{criterion_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_criterion(
    session: SessionDep, user: ContributorWriter, caller: CallerDep, criterion_id: int
) -> None:
    """The criterion with its history. One a person waived is a person's to delete (403
    `human_only` for an agent token, `specs.check_delete`); any other stays a session's to
    remove, as the suite does while it drafts requirements."""
    criterion = await session.get(SpecCriterion, criterion_id)
    if criterion is not None:
        spec = await _get_spec(session, criterion.spec_id)
        await _plan_spec(session, user, spec.project_id)
        try:
            spec_service.check_delete(_verdictor(caller), [criterion])
        except spec_service.SpecError as exc:
            raise _http(exc) from exc
        await spec_service.delete_criterion(session, criterion)
        await session.commit()


@router.post("/criteria/{criterion_id}/evidence", response_model=CriterionEvidenceResult)
async def record_evidence(
    session: SessionDep, _: ContributorWriter, caller: CallerDep, criterion_id: int,
    payload: CriterionEvidenceCreate,
) -> CriterionEvidenceResult:
    """A verdict and what showed it: a link, a note, the validation cases. The history keeps
    each change (`GET /criteria/{id}/history`); a resend that changes nothing records nothing
    (`event: null`)."""
    criterion = await _get_criterion(session, criterion_id)
    ref_key, found = await refs.lookup(
        session, ClientRefEntity.criterion_evidence, payload.client_ref, payload.client_namespace,
        caller.user_id, parent=("criterion_id", criterion_id),
    )
    if found is not None:
        return CriterionEvidenceResult(
            criterion=await _criterion_read(session, criterion),
            event=CriterionEventRead.model_validate(found), existing=True,
        )
    given = payload.model_fields_set
    evidence: dict[str, Any] = {}
    if "evidence_url" in given:
        evidence["evidence_url"] = payload.evidence_url
    if "note" in given:
        evidence["evidence_note"] = payload.note
    if "case_refs" in given:
        evidence["case_refs"] = payload.case_refs
    try:
        event = await spec_service.set_criterion_status(
            session, criterion, payload.verdict, by=_verdictor(caller),
            source=CriterionSource.evidence, **evidence,
        )
    except spec_service.SpecError as exc:
        raise _http(exc) from exc
    if event is not None:
        client_refs.remember(session, ref_key, event.id, caller.user_id, caller.token_id)
    winner = await refs.commit(
        session, ref_key if event is not None else None, caller.user_id,
        parent=("criterion_id", criterion_id),
    )
    if winner is not None:
        await session.refresh(criterion)
        return CriterionEvidenceResult(
            criterion=await _criterion_read(session, criterion),
            event=CriterionEventRead.model_validate(winner), existing=True,
        )
    await session.refresh(criterion)
    if event is not None:
        await session.refresh(event)
    return CriterionEvidenceResult(
        criterion=await _criterion_read(session, criterion),
        event=CriterionEventRead.model_validate(event) if event is not None else None,
    )


_LIMIT = Query(default=spec_service.HISTORY_PAGE, ge=1, le=spec_service.HISTORY_PAGE_MAX)


def _page(events: list[CriterionEvent], next_cursor: int | None) -> CriterionEventPage:
    return CriterionEventPage(events=[CriterionEventRead.model_validate(e) for e in events],
                              next_cursor=next_cursor)


@router.get("/criteria/{criterion_id}/history", response_model=CriterionEventPage)
async def criterion_history(
    session: SessionDep, _: CurrentUser, criterion_id: int, limit: int = _LIMIT,
    cursor: int | None = None,
) -> CriterionEventPage:
    """Each verdict and evidence change, oldest first: who set it, when, and what showed it.
    A page of `limit` (200 by default, up to 1000); `next_cursor`, passed as `cursor`, reads
    the next."""
    await _get_criterion(session, criterion_id)
    return _page(*await spec_service.history_page(
        session, criterion_id=criterion_id, limit=limit, cursor=cursor))


@router.get("/specs/{spec_id}/history", response_model=CriterionEventPage)
async def spec_history(
    session: SessionDep, _: CurrentUser, spec_id: int, limit: int = _LIMIT,
    cursor: int | None = None,
) -> CriterionEventPage:
    """Every criterion's verdict and evidence changes on the spec, oldest first, each naming
    its criterion (`criterion_id`): the audit trail, a page of `limit` (200 by default, up to
    1000) at a time; `next_cursor`, passed as `cursor`, reads the next."""
    await _get_spec(session, spec_id)
    return _page(*await spec_service.history_page(
        session, spec_id=spec_id, limit=limit, cursor=cursor))
