"""Change proposals: agents stage canopy writes; a human reviews and commits them in the UI.

The bounded-agency posture (§A6) is structural here: **staging** is a reversible
two-way-door action open to contributors and agent tokens, while **apply / reject /
per-item review** are a person's planner actions (`ProposalReviewHuman`) — an agent token
gets 403 `human_only` with a `what_to_do` that names the way on (revise or withdraw it, and
tell the user it waits for their review), so the change can only land through a person in
the review queue. Withdraw and **revise** stay
open to the author (the agent cleaning up after itself, or amending its own staged set
while the human reviews it, is reversible — nothing lands until a person applies).

The review itself is plan-first: `GET …/preview` simulates the apply and returns the plan
as a whole, current vs proposed (`app/services/proposal_preview.py`).
"""

from typing import Any

from fastapi import APIRouter, HTTPException, status
from sqlmodel import col, select

from app.api.deps import (
    ContributorWriter,
    CurrentUser,
    ProposalReviewHuman,
    SessionDep,
    is_planner,
)
from app.core.events import publish
from app.models.base import (
    ProposalAction,
    ProposalScope,
    ProposalStatus,
    utcnow,
)
from app.models.doc import DocReference
from app.models.project import Initiative, Project
from app.models.proposal import Proposal, ProposalItem
from app.models.user import User
from app.schemas.proposal import (
    HeldItem,
    ProposalApplyResult,
    ProposalCreate,
    ProposalDetail,
    ProposalItemDetail,
    ProposalItemPatch,
    ProposalItemRead,
    ProposalItemsBulkPatch,
    ProposalPreview,
    ProposalRead,
    ProposalRejectRequest,
    ProposalReviseRequest,
    ProposalSourceDoc,
)
from app.services import access, wbs
from app.services import proposals as svc
from app.services.proposal_preview import build_proposal_preview
from app.services.scheduling import CycleError

router = APIRouter()


async def _get_proposal(session: SessionDep, proposal_id: int) -> Proposal:
    proposal = await session.get(Proposal, proposal_id)
    if proposal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Proposal not found")
    return proposal


def _items_refused(issues: list[svc.ItemIssue], *, with_item_id: bool) -> HTTPException:
    """Item errors as an answer: 422 with the first coded refusal's code (`ItemRefusedError`:
    `duplicate_binding`, `binding_exists`, …), else 400 `invalid_items`; `errors` lists every
    item either way."""
    errors: list[dict[str, Any]] = []
    for i in issues:
        error: dict[str, Any] = {"index": i.index, "error": i.error}
        if with_item_id:
            error["item_id"] = i.item_id
        if i.code is not None:
            error["code"] = i.code
        errors.append(error)
    coded = next((i for i in issues if i.code is not None), None)
    if coded is not None:
        return HTTPException(status_code=422, detail={
            "code": coded.code, "message": f"Item {coded.index + 1}: {coded.error}",
            "errors": errors})
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                         detail={"code": "invalid_items", "errors": errors})


async def _ensure_scope_editable(session: SessionDep, user: User, proposal: Proposal) -> None:
    """Reviewing, applying and rejecting are planning writes on the proposal's scope: a project's
    by who may plan it (its owner included), an initiative's by a planner who may edit it (403
    `not_initiative_lead`)."""
    if proposal.scope_level == ProposalScope.project:
        await access.ensure_project_planner(session, user, proposal.scope_id)
        return
    if not is_planner(user):  # `ensure_initiative_editable` leaves other roles to the route
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={
            "code": "planner_role_needed",
            "message": "An initiative's proposal is reviewed by an architect or engineering "
            "manager who may plan the initiative.",
        })
    await access.ensure_initiative_editable(session, user, proposal.scope_id)


def _held_items(user: User, items: list[ProposalItem]) -> list[HeldItem]:
    """The included items this user may review but not apply (`svc.planner_only`)."""
    if is_planner(user):
        return []
    return [HeldItem(item_id=item.id or 0, title=svc.planner_only_title(item), what=what)
            for item in items
            if not item.excluded and (what := svc.planner_only(item)) is not None]


async def _ensure_may_apply(session: SessionDep, user: User, proposal: Proposal) -> None:
    """An included item that writes what a project's owner may not without a planner's role — a
    delivery rule, a risk, a task's sprint — takes it here too (403 `planner_role_needed`)."""
    held = [f"“{h.title}” ({h.what})"
            for h in _held_items(user, await svc.load_items(session, proposal))]
    if held:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={
            "code": "planner_role_needed",
            "message": "An architect or engineering manager who can plan this project must apply "
            f"{', '.join(held)}. Exclude {'it' if len(held) == 1 else 'them'} to apply the rest, "
            "or ask one of them to apply the plan.",
        })


def _require_open(proposal: Proposal) -> None:
    if proposal.status != ProposalStatus.open:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Proposal is already {proposal.status.value}",
        )


async def _scope_label(session: SessionDep, proposal: Proposal) -> str | None:
    if proposal.scope_level == ProposalScope.project:
        project = await session.get(Project, proposal.scope_id)
        return f"{project.key} · {project.name}" if project else None
    initiative = await session.get(Initiative, proposal.scope_id)
    return f"{initiative.key} · {initiative.name}" if initiative else None


def _action_counts(items: list[ProposalItem]) -> dict[str, int]:
    """Per-action tally (create/update/resolve) for the collapsed-card shape chip. Pure."""
    counts: dict[str, int] = {}
    for item in items:
        counts[item.action.value] = counts.get(item.action.value, 0) + 1
    return counts


async def _item_needs_attention(
    session: SessionDep, proposal: Proposal, item: ProposalItem
) -> bool:
    """An item a reviewer should look at before applying: it carries a stored validation error,
    or (while open, for a non-create) its live target has drifted from the stage-time snapshot."""
    if item.error:
        return True
    if proposal.status != ProposalStatus.open or item.action == ProposalAction.create:
        return False
    current = await svc.snapshot_target(session, item)
    return svc.drifted(item.before, current)


async def _read(session: SessionDep, proposal: Proposal) -> ProposalRead:
    items = await svc.load_items(session, proposal)
    view = ProposalRead.model_validate(proposal)
    view.item_count = len(items)
    view.excluded_count = sum(1 for i in items if i.excluded)
    view.action_counts = _action_counts(items)
    attention = 0
    for item in items:
        if await _item_needs_attention(session, proposal, item):
            attention += 1
    view.attention_count = attention
    view.scope_label = await _scope_label(session, proposal)
    if proposal.source_doc_id is not None:
        doc = await session.get(DocReference, proposal.source_doc_id)
        if doc is not None and doc.private_to_user_id is None and doc.id is not None:
            view.source_doc = ProposalSourceDoc(
                id=doc.id,
                title=doc.title,
                url=doc.url,
                provider=doc.provider,
                current_version=doc.current_version,
                moved_on=bool(
                    proposal.source_doc_version
                    and doc.current_version
                    and doc.current_version != proposal.source_doc_version
                ),
            )
    if proposal.created_by_user_id is not None:
        author = await session.get(User, proposal.created_by_user_id)
        view.created_by = (author.full_name or author.email) if author else None
    return view


@router.get("", response_model=list[ProposalRead])
async def list_proposals(
    session: SessionDep,
    user: CurrentUser,
    scope_level: ProposalScope | None = None,
    scope_id: int | None = None,
    status: ProposalStatus | None = None,
    mine: bool = False,
) -> list[ProposalRead]:
    """Every proposal, newest first; `mine` keeps those the caller may review and apply."""
    stmt = select(Proposal)
    if scope_level is not None:
        stmt = stmt.where(Proposal.scope_level == scope_level)
    if scope_id is not None:
        stmt = stmt.where(Proposal.scope_id == scope_id)
    if status is not None:
        stmt = stmt.where(Proposal.status == status)
    rows = list((await session.execute(stmt.order_by(col(Proposal.id).desc()))).scalars().all())
    if mine:
        rows = await _reviewable(session, user, rows)
    return [await _read(session, p) for p in rows]


async def _reviewable(
    session: SessionDep, user: User, proposals: list[Proposal]
) -> list[Proposal]:
    """Those `_ensure_scope_editable` lets this user review."""
    ids = {level: {p.scope_id for p in proposals if p.scope_level == level}
           for level in ProposalScope}
    projects = (await session.execute(
        select(Project).where(col(Project.id).in_(ids[ProposalScope.project])))).scalars().all()
    may = {ProposalScope.project: await access.plannable_project_ids(
        session, user, list(projects)), ProposalScope.initiative: set()}
    if is_planner(user):
        may[ProposalScope.initiative] = {
            i for i in ids[ProposalScope.initiative]
            if await access.initiative_can_edit(session, user, i)}
    return [p for p in proposals if p.scope_id in may[p.scope_level]]


@router.post("", response_model=ProposalDetail, status_code=status.HTTP_201_CREATED)
async def create_proposal(
    session: SessionDep, user: ContributorWriter, payload: ProposalCreate
) -> ProposalDetail:
    """Stage a batch of changes for human review. Strict at the door: any invalid item
    rejects the whole proposal (400 with per-item errors) so the author fixes it now,
    not the reviewer later. Open to agent tokens — staging is reversible."""
    if not await svc.scope_exists(session, payload.scope_level, payload.scope_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"{payload.scope_level.value} {payload.scope_id} not found",
        )
    items = [
        ProposalItem(
            proposal_id=0,  # patched after flush
            sort_order=index,
            entity_type=item.entity_type,
            action=item.action,
            entity_id=item.entity_id,
            ref=item.ref,
            payload=dict(item.payload),
            reason=item.reason,
            source_kind=item.source_kind,
            source_label=item.source_label,
            source_url=item.source_url,
        )
        for index, item in enumerate(payload.items)
    ]
    if payload.source_doc_id is not None:
        source = await session.get(DocReference, payload.source_doc_id)
        if source is None or source.private_to_user_id is not None:
            # a proposal is shared work: its source must be a shared doc (§V6)
            raise HTTPException(
                status_code=422,  # (the starlette constant was renamed; keep the number)
                detail={"code": "invalid_source_doc",
                        "message": "The source doc must be a shared, tracked design doc."},
            )
    issues = await svc.check_items(session, payload.scope_level, payload.scope_id, items)
    if issues:
        raise _items_refused(issues, with_item_id=False)
    proposal = Proposal(
        scope_level=payload.scope_level,
        scope_id=payload.scope_id,
        title=payload.title,
        summary=payload.summary,
        origin=payload.origin,
        created_by_user_id=user.id,
        source_doc_id=payload.source_doc_id,
        source_doc_version=payload.source_doc_version,
    )
    session.add(proposal)
    await session.flush()
    assert proposal.id is not None
    for item in items:
        item.proposal_id = proposal.id
        item.before = await svc.snapshot_target(session, item)
        session.add(item)
    await session.commit()
    await session.refresh(proposal)
    await publish(
        {
            "type": "proposal",
            "proposal_id": proposal.id,
            "status": proposal.status.value,
            "scope_level": proposal.scope_level.value,
            "scope_id": proposal.scope_id,
        }
    )
    return await _detail(session, proposal, user)


async def _detail(session: SessionDep, proposal: Proposal, user: User) -> ProposalDetail:
    items = await svc.load_items(session, proposal)
    detail_items: list[ProposalItemDetail] = []
    for item in items:
        view = ProposalItemDetail.model_validate(item)
        if proposal.status == ProposalStatus.open and item.action != ProposalAction.create:
            view.current = await svc.snapshot_target(session, item)
            view.stale = svc.drifted(item.before, view.current)
        if proposal.status == ProposalStatus.open:
            view.addable_fields = svc.addable_fields(item)
        if item.overridden_by_user_id is not None:
            editor = await session.get(User, item.overridden_by_user_id)
            view.overridden_by = editor.full_name or editor.email if editor else None
        detail_items.append(view)
    header = await _read(session, proposal)
    return ProposalDetail(
        **header.model_dump(),
        items=detail_items,
        held_items=(_held_items(user, items) if proposal.status == ProposalStatus.open else []),
        lookups=await svc.collect_lookups(session, items),
    )


@router.get("/{proposal_id}", response_model=ProposalDetail)
async def get_proposal(
    session: SessionDep, user: CurrentUser, proposal_id: int
) -> ProposalDetail:
    """The full review view: items with payloads, provenance, the stage-time `before`
    snapshot, and (while open) the live `current` values + a `stale` flag."""
    proposal = await _get_proposal(session, proposal_id)
    return await _detail(session, proposal, user)


@router.get("/{proposal_id}/preview", response_model=ProposalPreview)
async def preview_proposal(
    session: SessionDep, _: CurrentUser, proposal_id: int
) -> ProposalPreview:
    """The plan as a whole, **current vs proposed**: per project, the schedule as it stands
    and as it would be after applying the included items (same scheduler apply uses), which
    tasks are added / edited / pushed as a knock-on, how the finish date moves, and whether
    an apply would succeed right now (`can_apply` + `issues`). A pure simulation — nothing
    is written. Reflects the reviewer's exclusions and inline overrides, so the picture
    updates as they edit. Open proposals only (a closed one has no future state)."""
    proposal = await _get_proposal(session, proposal_id)
    _require_open(proposal)
    return await build_proposal_preview(session, proposal)


@router.post("/{proposal_id}/revise", response_model=ProposalDetail)
async def revise_proposal(
    session: SessionDep,
    user: ContributorWriter,
    proposal_id: int,
    payload: ProposalReviseRequest,
) -> ProposalDetail:
    """Amend an open proposal **in place** — add items, merge new values into staged ones,
    remove items — instead of withdrawing and restaging. This is the conversational
    co-review loop: the human reviews in the UI, asks their Claude session for changes, and
    the page updates live (SSE) with a bumped `revision` and the author's `note`.

    Open to the author or a planner, and to **agent tokens** — still staging, still
    reversible; applying stays human-only. Strict on what it introduces: a revision that
    would add a new validation problem is refused whole (400 `invalid_items`), though a
    problem that was already there doesn't block an unrelated fix."""
    proposal = await _get_proposal(session, proposal_id)
    _require_open(proposal)
    if proposal.created_by_user_id != user.id and not is_planner(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the proposal's author (or a planner) may revise it",
        )
    try:
        await svc.revise_proposal(session, proposal, payload)
    except svc.RevisionRejectedError as exc:
        errors = [
            {"item_id": i.item_id, "add_index": i.add_index, "error": i.error}
            for i in exc.issues
        ]
        coded = next((i for i in exc.issues
                      if i.code in (wbs.INVALID_PARENT, svc.INVALID_REF,
                                    svc.INVALID_SPEC)), None)
        if coded is not None:  # as staging and applying answer it
            raise HTTPException(status_code=422, detail={
                "code": coded.code, "message": coded.error, "errors": errors}) from exc
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "invalid_items", "errors": errors},
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return await _detail(session, proposal, user)


@router.patch("/{proposal_id}/items", response_model=ProposalDetail)
async def review_items_bulk(
    session: SessionDep,
    user: ContributorWriter,
    __: ProposalReviewHuman,
    proposal_id: int,
    payload: ProposalItemsBulkPatch,
) -> ProposalDetail:
    """Include or exclude many items at once — "skip all the risks", "take everything".
    `item_ids` omitted means every item. Same human-only gate as the per-item veto."""
    proposal = await _get_proposal(session, proposal_id)
    _require_open(proposal)
    await _ensure_scope_editable(session, user, proposal)
    items = await svc.load_items(session, proposal)
    if payload.item_ids is not None:
        wanted = set(payload.item_ids)
        unknown = sorted(wanted - {i.id for i in items if i.id is not None})
        if unknown:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=f"Item(s) not found: {unknown}"
            )
        items = [i for i in items if i.id in wanted]
    for item in items:
        item.excluded = payload.excluded
    await session.commit()
    return await _detail(session, proposal, user)


async def _parent_issues(session: SessionDep, proposal: Proposal) -> dict[int | None, str]:
    """Each item whose parent the proposal cannot have, as its items now stand."""
    items = await svc.load_items(session, proposal)
    with session.no_autoflush:
        issues = await svc.check_items(session, proposal.scope_level, proposal.scope_id, items)
    return {i.item_id: i.error for i in issues if i.code == wbs.INVALID_PARENT}


async def _refuse_bad_parent(
    session: SessionDep, proposal: Proposal, known: dict[int | None, str]
) -> None:
    """422 `invalid_parent` (nothing kept) when an inline edit of a parent makes a problem
    that was not there, on whichever item it shows: a loop may close through another change."""
    for item_id, error in (await _parent_issues(session, proposal)).items():
        if known.get(item_id) != error:
            await session.rollback()
            raise HTTPException(status_code=422,
                                detail={"code": wbs.INVALID_PARENT, "message": error})


@router.patch("/{proposal_id}/items/{item_id}", response_model=ProposalItemRead)
async def review_item(
    session: SessionDep,
    user: ContributorWriter,
    __: ProposalReviewHuman,
    proposal_id: int,
    item_id: int,
    payload: ProposalItemPatch,
) -> ProposalItem:
    """Reviewer edits on one item before applying: include/exclude (the line-item veto), and/or
    an **audit-preserving field override** — edit a proposed value inline (or add a value the
    proposal left out: an assignee, a deadline) instead of rejecting the whole proposal. Only
    fields present in the request are touched; an empty `overrides` clears the override
    (reverts to the agent's values). The agent's original `payload` is never changed — the
    override is layered on at apply time (§AA2/T17)."""
    proposal = await _get_proposal(session, proposal_id)
    _require_open(proposal)
    await _ensure_scope_editable(session, user, proposal)
    item = await session.get(ProposalItem, item_id)
    if item is None or item.proposal_id != proposal_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Item not found")

    fields_set = payload.model_fields_set
    # An edit that sets or clears a parent is judged against what was wrong before it.
    parent_edit = "overrides" in fields_set and (
        "parent_id" in (payload.overrides or {}) or "parent_id" in (item.overrides or {}))
    known = await _parent_issues(session, proposal) if parent_edit else {}
    if "excluded" in fields_set and payload.excluded is not None:
        item.excluded = payload.excluded

    if "overrides" in fields_set:
        new_overrides = payload.overrides or {}
        if new_overrides:
            refs = {k for k in new_overrides if k.endswith("_ref")}
            if refs:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"structural refs can't be overridden inline: {sorted(refs)}",
                )
            unknown = set(new_overrides) - svc.overridable_fields(item)
            if unknown:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="override may only edit a value this kind of change can carry: "
                    f"unexpected {sorted(unknown)}",
                )
            item.overrides = dict(new_overrides)
            item.overridden_by_user_id = user.id
            item.overridden_at = utcnow()
            try:
                svc.validate_effective(item)  # reject a bad value now, not at apply
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={"code": "invalid_override", "error": str(exc)},
                ) from exc
            # A field the reviewer *added* has no stage-time baseline yet — capture the live
            # value now so the diff still reads "was → will be" (existing baselines are kept).
            if item.action != ProposalAction.create:
                with session.no_autoflush:
                    live = await svc.snapshot_target(session, item) or {}
                item.before = {**live, **(item.before or {})}
        else:
            item.overrides = None
            item.overridden_by_user_id = None
            item.overridden_at = None

    if parent_edit:
        await _refuse_bad_parent(session, proposal, known)

    await session.commit()
    await session.refresh(item)
    return item


@router.post("/{proposal_id}/apply", response_model=ProposalApplyResult)
async def apply_proposal(
    session: SessionDep, user: ContributorWriter, _: ProposalReviewHuman, proposal_id: int
) -> ProposalApplyResult:
    """Commit every included item to canopy (all-or-nothing), then replan the affected
    projects. Human-only: an agent token cannot apply its own staged changes."""
    proposal = await _get_proposal(session, proposal_id)
    _require_open(proposal)
    await _ensure_scope_editable(session, user, proposal)
    await _ensure_may_apply(session, user, proposal)
    await svc.ensure_reach(session, user, await svc.load_items(session, proposal))
    from app.services.learning_suite import SuiteError  # only for dev_profile items

    try:
        await svc.check_learning_items(session, proposal, user)
    except SuiteError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail()) from exc
    try:
        outcome = await svc.apply_proposal(session, proposal, user.id)
    except svc.ProposalValidationError as exc:
        raise _items_refused(exc.issues, with_item_id=True) from exc
    except svc.ProposalApplyError as exc:
        # The item passed the checks and failed while being written: nothing was kept.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "apply_failed",
                "message": f"Item {exc.issue.index + 1} could not be applied, so nothing was: "
                f"{exc.issue.error}",
                "errors": [
                    {"index": exc.issue.index, "item_id": exc.issue.item_id,
                     "error": exc.issue.error}
                ],
            },
        ) from exc
    except CycleError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Applying these changes would create a dependency cycle",
        ) from exc
    return ProposalApplyResult(
        proposal=await _read(session, proposal),
        applied=outcome.applied,
        skipped=outcome.skipped,
        replanned_projects=outcome.replanned_projects,
    )


@router.post("/{proposal_id}/reject", response_model=ProposalRead)
async def reject_proposal(
    session: SessionDep,
    user: ContributorWriter,
    _: ProposalReviewHuman,
    proposal_id: int,
    payload: ProposalRejectRequest,
) -> ProposalRead:
    """Turn a proposal down with an optional note — the author (often the agent) reads the
    note and stages a better one."""
    proposal = await _get_proposal(session, proposal_id)
    _require_open(proposal)
    await _ensure_scope_editable(session, user, proposal)
    proposal.status = ProposalStatus.rejected
    proposal.reviewed_by_user_id = user.id
    proposal.reviewed_at = utcnow()
    proposal.review_note = payload.note
    await session.commit()
    await publish(
        {
            "type": "proposal",
            "proposal_id": proposal.id,
            "status": proposal.status.value,
            "scope_level": proposal.scope_level.value,
            "scope_id": proposal.scope_id,
        }
    )
    return await _read(session, proposal)


@router.post("/{proposal_id}/withdraw", response_model=ProposalRead)
async def withdraw_proposal(
    session: SessionDep, user: ContributorWriter, proposal_id: int
) -> ProposalRead:
    """The author pulls an open proposal back (agents allowed — cleaning up your own
    staged, never-applied change is reversible). Planners may withdraw any proposal."""
    proposal = await _get_proposal(session, proposal_id)
    _require_open(proposal)
    if proposal.created_by_user_id != user.id and not is_planner(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the proposal's author (or a planner) may withdraw it",
        )
    proposal.status = ProposalStatus.withdrawn
    proposal.reviewed_at = utcnow()
    await session.commit()
    await publish(
        {
            "type": "proposal",
            "proposal_id": proposal.id,
            "status": proposal.status.value,
            "scope_level": proposal.scope_level.value,
            "scope_id": proposal.scope_id,
        }
    )
    return await _read(session, proposal)
