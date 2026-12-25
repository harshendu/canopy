from typing import Any

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, func, select

from app.api import refs
from app.api.deps import (
    ContributorWriter,
    CurrentUser,
    PlannerWriter,
    SessionDep,
    TokenScopeDep,
    current_engineer,
    is_planner,
)
from app.api.v1.work import CallerDep
from app.connectors import get_connector
from app.connectors.gdrive import GoogleDriveConnector
from app.connectors.github import GitHubConnector
from app.models.architecture import (
    ADRComment,
    ADRComponentLink,
    ADRFitnessFunction,
    ADRStakeholder,
    ArchitectureComponent,
    ArchitectureDecision,
    ComponentCodeBinding,
    ComponentLink,
)
from app.models.base import (
    ADRCommentKind,
    ADRStatus,
    ClientRefEntity,
    DecisionRule,
    DocLinkEntity,
    DocRelation,
    Reversibility,
    TokenScope,
)
from app.models.integration import Connection
from app.models.project import Project
from app.models.user import User
from app.schemas.entities import (
    CLIENT_REF_FIELDS,
    ADRCommentCreate,
    ADRCommentRead,
    ADRCreate,
    ADRDetail,
    ADRImportRequest,
    ADRImportTextRequest,
    ADRRead,
    ADRUpdate,
    CodeBindingCreate,
    CodeBindingRead,
    ComponentCreate,
    ComponentLinkCreate,
    ComponentLinkRead,
    ComponentRead,
    FitnessFunctionCreate,
    FitnessFunctionRead,
    ImpactResponse,
    ReviewSummaryRead,
)
from app.schemas.traceability import (
    DecisionTraceRead,
    LedgerRow,
    TracedCitation,
    TracedDrift,
    TracedFitness,
    TracedPullRequest,
    TracedReview,
    TracedTask,
)
from app.services import client_refs, design_docs, lifecycle_service, traceability
from app.services.access import ensure_project_editable
from app.services.decisions import review_summary, valid_transition
from app.services.impact import downstream_components
from app.services.markdown_adr import parse_markdown_adr
from app.services.work_service import Caller

router = APIRouter()


# --- Components ---
@router.get("/components", response_model=list[ComponentRead])
async def list_components(
    session: SessionDep, _: CurrentUser, project_id: int | None = None
) -> list[ArchitectureComponent]:
    stmt = select(ArchitectureComponent)
    if project_id is not None:
        stmt = stmt.where(ArchitectureComponent.project_id == project_id)
    result = await session.execute(stmt.order_by(ArchitectureComponent.name))
    return list(result.scalars().all())


@router.post("/components", response_model=ComponentRead, status_code=status.HTTP_201_CREATED)
async def create_component(
    session: SessionDep, _: PlannerWriter, payload: ComponentCreate
) -> ArchitectureComponent:
    component = ArchitectureComponent(**payload.model_dump())
    session.add(component)
    await session.commit()
    await session.refresh(component)
    return component


# --- Component links (system-map edges) ---
@router.get("/component-links", response_model=list[ComponentLinkRead])
async def list_component_links(
    session: SessionDep, _: CurrentUser, project_id: int | None = None
) -> list[ComponentLink]:
    if project_id is None:
        result = await session.execute(select(ComponentLink))
        return list(result.scalars().all())
    component_ids = set(
        (
            await session.execute(
                select(ArchitectureComponent.id).where(
                    ArchitectureComponent.project_id == project_id
                )
            )
        ).scalars().all()
    )
    result = await session.execute(select(ComponentLink))
    return [
        link
        for link in result.scalars().all()
        if link.source_id in component_ids or link.target_id in component_ids
    ]


@router.post(
    "/component-links", response_model=ComponentLinkRead, status_code=status.HTTP_201_CREATED
)
async def create_component_link(
    session: SessionDep, _: PlannerWriter, payload: ComponentLinkCreate
) -> ComponentLink:
    if payload.source_id == payload.target_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Self-link")
    link = ComponentLink(**payload.model_dump())
    session.add(link)
    await session.commit()
    await session.refresh(link)
    return link


@router.delete("/component-links/{link_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_component_link(session: SessionDep, _: PlannerWriter, link_id: int) -> None:
    link = await session.get(ComponentLink, link_id)
    if link is not None:
        await session.delete(link)
        await session.commit()


# --- Code bindings (where a component lives in code — drives drift detection) ---
@router.get("/code-bindings", response_model=list[CodeBindingRead])
async def list_project_code_bindings(
    session: SessionDep, _: CurrentUser, project_id: int
) -> list[ComponentCodeBinding]:
    component_ids = set(
        (
            await session.execute(
                select(ArchitectureComponent.id).where(
                    ArchitectureComponent.project_id == project_id
                )
            )
        ).scalars().all()
    )
    if not component_ids:
        return []
    result = await session.execute(
        select(ComponentCodeBinding).where(
            col(ComponentCodeBinding.component_id).in_(component_ids)
        )
    )
    return list(result.scalars().all())


@router.get("/components/{component_id}/code-bindings", response_model=list[CodeBindingRead])
async def list_code_bindings(
    session: SessionDep, _: CurrentUser, component_id: int
) -> list[ComponentCodeBinding]:
    result = await session.execute(
        select(ComponentCodeBinding).where(ComponentCodeBinding.component_id == component_id)
    )
    return list(result.scalars().all())


@router.post("/code-bindings", response_model=CodeBindingRead, status_code=status.HTTP_201_CREATED)
async def create_code_binding(
    session: SessionDep, _: PlannerWriter, payload: CodeBindingCreate
) -> ComponentCodeBinding:
    """Bind a component to a path in code. The one path a `code_binding` proposal's apply
    takes too (`code_bindings.add_binding`): checked, and the same binding twice answers the
    one already there; with another module prefix, 409 `binding_exists` names that one."""
    from app.services import code_bindings

    try:
        binding, _existing = await code_bindings.add_binding(session, **payload.model_dump())
    except code_bindings.CodeBindingError as exc:
        detail: dict[str, Any] = {"code": exc.code, "message": exc.message}
        if exc.existing is not None:
            detail["binding"] = CodeBindingRead.model_validate(exc.existing).model_dump(
                mode="json")
        await session.rollback()
        raise HTTPException(status_code=exc.status_code, detail=detail) from exc
    await session.commit()
    await session.refresh(binding)
    return binding


@router.delete("/code-bindings/{binding_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_code_binding(session: SessionDep, _: PlannerWriter, binding_id: int) -> None:
    binding = await session.get(ComponentCodeBinding, binding_id)
    if binding is not None:
        await session.delete(binding)
        await session.commit()


# --- ADRs ---
async def _set_component_links(
    session: AsyncSession, adr_id: int, component_ids: list[int]
) -> None:
    """Link a decision to components of its own project. Ids from elsewhere are left out: a
    create or update refuses them first (`_check_components`), but a retrospective's and a
    drift event's are stored unchecked."""
    adr = await session.get(ArchitectureDecision, adr_id)
    assert adr is not None
    own = set((await session.execute(
        select(col(ArchitectureComponent.id)).where(
            col(ArchitectureComponent.id).in_(component_ids),
            ArchitectureComponent.project_id == adr.project_id,
        )
    )).scalars().all())
    existing = await session.execute(
        select(ADRComponentLink).where(ADRComponentLink.adr_id == adr_id)
    )
    for link in existing.scalars().all():
        await session.delete(link)
    for cid in dict.fromkeys(component_ids):  # dedupe, keep order
        if cid not in own:
            continue
        session.add(ADRComponentLink(adr_id=adr_id, component_id=cid))


async def _set_stakeholders(
    session: AsyncSession, adr_id: int, engineer_ids: list[int]
) -> None:
    existing = await session.execute(
        select(ADRStakeholder).where(ADRStakeholder.adr_id == adr_id)
    )
    for row in existing.scalars().all():
        await session.delete(row)
    for eid in dict.fromkeys(engineer_ids):  # dedupe, keep order
        session.add(ADRStakeholder(adr_id=adr_id, engineer_id=eid))


async def _component_ids(session: AsyncSession, adr_id: int) -> list[int]:
    rows = await session.execute(
        select(ADRComponentLink.component_id).where(ADRComponentLink.adr_id == adr_id)
    )
    return list(rows.scalars().all())


async def _stakeholder_ids(session: AsyncSession, adr_id: int) -> list[int]:
    rows = await session.execute(
        select(ADRStakeholder.engineer_id).where(ADRStakeholder.adr_id == adr_id)
    )
    return list(rows.scalars().all())


def _adr_read(
    adr: ArchitectureDecision, component_ids: list[int], stakeholder_ids: list[int]
) -> ADRRead:
    assert adr.id is not None
    return ADRRead(
        id=adr.id,
        project_id=adr.project_id,
        number=adr.number,
        title=adr.title,
        status=adr.status,
        context=adr.context,
        decision=adr.decision,
        consequences=adr.consequences,
        alternatives=adr.alternatives,
        reversibility=adr.reversibility,
        decision_owner_id=adr.decision_owner_id,
        proposed_by_id=adr.proposed_by_id,
        decide_by=adr.decide_by,
        rfc_url=adr.rfc_url,
        supersedes_id=adr.supersedes_id,
        pr_links=adr.pr_links,
        component_ids=component_ids,
        stakeholder_ids=stakeholder_ids,
        feature_id=adr.feature_id,
    )


@router.get("/adrs", response_model=list[ADRRead])
async def list_adrs(
    session: SessionDep, _: CurrentUser, project_id: int | None = None
) -> list[ADRRead]:
    stmt = select(ArchitectureDecision)
    if project_id is not None:
        stmt = stmt.where(ArchitectureDecision.project_id == project_id)
    adrs = list(
        (await session.execute(stmt.order_by(col(ArchitectureDecision.number)))).scalars().all()
    )
    adr_ids = [a.id for a in adrs if a.id is not None]
    links_by_adr: dict[int, list[int]] = {}
    stakeholders_by_adr: dict[int, list[int]] = {}
    if adr_ids:
        links = (
            await session.execute(
                select(ADRComponentLink).where(col(ADRComponentLink.adr_id).in_(adr_ids))
            )
        ).scalars().all()
        for link in links:
            links_by_adr.setdefault(link.adr_id, []).append(link.component_id)
        stakeholders = (
            await session.execute(
                select(ADRStakeholder).where(col(ADRStakeholder.adr_id).in_(adr_ids))
            )
        ).scalars().all()
        for row in stakeholders:
            stakeholders_by_adr.setdefault(row.adr_id, []).append(row.engineer_id)

    return [
        _adr_read(a, links_by_adr.get(a.id, []), stakeholders_by_adr.get(a.id, []))
        for a in adrs
        if a.id is not None
    ]


async def _check_feature(session: AsyncSession, project_id: int, feature_id: int | None) -> None:
    """A decision names a feature of its own project (docs/LEARNING_SUITE.md §4.2)."""
    try:
        await lifecycle_service.check_link(session, project_id, feature_id)
    except lifecycle_service.LifecycleError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail()) from exc


async def _check_components(
    session: AsyncSession, project_id: int, component_ids: list[int]
) -> None:
    """A decision names components of its own project: another project's, or none at all, is
    422 `invalid_component` (`component_ids` lists them)."""
    wanted = set(component_ids)
    if not wanted:
        return
    rows = await session.execute(
        select(ArchitectureComponent.id).where(
            col(ArchitectureComponent.id).in_(wanted),
            ArchitectureComponent.project_id == project_id,
        )
    )
    missing = sorted(wanted - set(rows.scalars().all()))
    if missing:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "invalid_component",
                "message": "A decision names components of its own project; these are not.",
                "field": "component_ids",
                "component_ids": missing,
            },
        )


async def _proposer(session: AsyncSession, user: User, payload: ADRCreate) -> int | None:
    """Who proposed the decision: `proposed_by_id` as sent (null records no one), or, when it
    is left out, the caller's engineer (`deps.current_engineer`; an agent token acts as its
    issuer, so its issuer's). A caller with no engineer record is 422 `no_engineer`."""
    if "proposed_by_id" in payload.model_fields_set:
        return payload.proposed_by_id
    engineer = await current_engineer(session, user)
    if engineer is None or engineer.id is None:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "no_engineer",
                "message": "Your login has no engineer record to propose the decision as: "
                "pass proposed_by_id, or link your login to an engineer.",
                "field": "proposed_by_id",
            },
        )
    return engineer.id


async def _next_number(session: AsyncSession, project_id: int) -> int:
    result = await session.execute(
        select(func.max(ArchitectureDecision.number)).where(
            ArchitectureDecision.project_id == project_id
        )
    )
    return (result.scalar() or 0) + 1


async def _existing_adr(session: SessionDep, adr: ArchitectureDecision) -> ADRRead:
    """An ADR a create's client reference already named (docs/LEARNING_SUITE.md §5.4)."""
    assert adr.id is not None
    read = _adr_read(adr, await _component_ids(session, adr.id),
                     await _stakeholder_ids(session, adr.id))
    read.existing = True
    return read


@router.post("/adrs", response_model=ADRRead, status_code=status.HTTP_201_CREATED)
async def create_adr(
    session: SessionDep, user: ContributorWriter, caller: CallerDep, payload: ADRCreate,
    response: Response,
) -> ADRRead:
    await ensure_project_editable(session, user, payload.project_id)
    ref_key, found = await refs.lookup(
        session, ClientRefEntity.adr, payload.client_ref, payload.client_namespace,
        caller.user_id, parent=("project_id", payload.project_id),
    )
    if found is not None:
        refs.answered(response)
        return await _existing_adr(session, found)
    await _check_feature(session, payload.project_id, payload.feature_id)
    if payload.status == ADRStatus.deferred and payload.decide_by is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A deferred ADR needs a decide_by date",
        )
    await _check_components(session, payload.project_id, payload.component_ids)
    data = payload.model_dump(exclude={"component_ids", "stakeholder_ids", *CLIENT_REF_FIELDS})
    data["proposed_by_id"] = await _proposer(session, user, payload)
    adr = ArchitectureDecision(number=await _next_number(session, payload.project_id), **data)
    session.add(adr)
    await session.flush()
    assert adr.id is not None  # guaranteed after flush
    await _set_component_links(session, adr.id, payload.component_ids)
    await _set_stakeholders(session, adr.id, payload.stakeholder_ids)
    client_refs.remember(session, ref_key, adr.id, caller.user_id, caller.token_id)
    winner = await refs.commit(
        session, ref_key, caller.user_id, parent=("project_id", payload.project_id),
    )
    if winner is not None:
        refs.answered(response)
        return await _existing_adr(session, winner)
    await session.refresh(adr)
    return _adr_read(
        adr,
        list(dict.fromkeys(payload.component_ids)),
        list(dict.fromkeys(payload.stakeholder_ids)),
    )


@router.post("/adrs/import", response_model=ADRRead, status_code=status.HTTP_201_CREATED)
async def import_adr(
    session: SessionDep, _: PlannerWriter, payload: ADRImportRequest
) -> ArchitectureDecision:
    """Read a markdown doc from GitHub/Drive and create an ADR from its sections."""
    connection = await session.get(Connection, payload.connection_id)
    if connection is None or connection.provider != payload.provider:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Bad connection")
    connector = get_connector(connection, session)
    if isinstance(connector, GitHubConnector):
        text = await connector.read_file(payload.ref)
    elif isinstance(connector, GoogleDriveConnector):
        text = await connector.export_doc(payload.ref)
    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported provider")

    fields = parse_markdown_adr(text, fallback_title=payload.ref.rsplit("/", 1)[-1])
    adr = ArchitectureDecision(
        project_id=payload.project_id,
        number=await _next_number(session, payload.project_id),
        title=fields["title"] or payload.ref,
        context=fields["context"],
        decision=fields["decision"],
        consequences=fields["consequences"],
    )
    session.add(adr)
    await session.commit()
    await session.refresh(adr)
    return adr


@router.post(
    "/adrs/import-text", response_model=ADRRead, status_code=status.HTTP_201_CREATED
)
async def import_adr_text(
    session: SessionDep, user: PlannerWriter, payload: ADRImportTextRequest
) -> ADRRead:
    """Create an ADR from markdown a session exported from a design doc (`# title`, then
    context / decision / consequences sections). With `doc_id`, the doc becomes the ADR's
    **basis**, pinned to `doc_version` (or its current version) — USER_FLOWS §V9."""
    await ensure_project_editable(session, user, payload.project_id)
    if await session.get(Project, payload.project_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    doc = None
    if payload.doc_id is not None:
        try:
            doc = await design_docs.get_visible_doc(session, user, payload.doc_id)
        except design_docs.DocError as exc:
            raise HTTPException(
                status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}
            ) from exc
    fallback = payload.fallback_title or (doc.title if doc is not None else None) or "Imported"
    fields = parse_markdown_adr(payload.markdown, fallback_title=fallback)
    adr = ArchitectureDecision(
        project_id=payload.project_id,
        number=await _next_number(session, payload.project_id),
        title=(fields["title"] or fallback)[:255],
        context=fields["context"],
        decision=fields["decision"],
        consequences=fields["consequences"],
    )
    session.add(adr)
    await session.flush()
    assert adr.id is not None
    if doc is not None:
        try:
            await design_docs.link_doc(
                session, user, doc, DocLinkEntity.decision, adr.id, DocRelation.basis,
                payload.doc_version or doc.current_version,
            )
        except design_docs.DocError as exc:
            raise HTTPException(
                status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}
            ) from exc
    await session.commit()
    await session.refresh(adr)
    return _adr_read(adr, [], [])


@router.get("/adrs/{adr_id}/impact", response_model=ImpactResponse)
async def adr_impact(session: SessionDep, _: CurrentUser, adr_id: int) -> ImpactResponse:
    """Components an ADR directly affects, plus everything that transitively depends on them."""
    adr = await session.get(ArchitectureDecision, adr_id)
    if adr is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="ADR not found")
    direct = set(
        (
            await session.execute(
                select(ADRComponentLink.component_id).where(ADRComponentLink.adr_id == adr_id)
            )
        ).scalars().all()
    )
    project_components = set(
        (
            await session.execute(
                select(ArchitectureComponent.id).where(
                    ArchitectureComponent.project_id == adr.project_id
                )
            )
        ).scalars().all()
    )
    all_links = (await session.execute(select(ComponentLink))).scalars().all()
    edges = [
        (link.source_id, link.target_id)
        for link in all_links
        if link.source_id in project_components or link.target_id in project_components
    ]
    downstream = downstream_components(direct, edges)
    return ImpactResponse(
        adr_id=adr_id,
        direct_component_ids=sorted(direct),
        downstream_component_ids=sorted(downstream),
    )


@router.get("/adrs/{adr_id}", response_model=ADRDetail)
async def get_adr(session: SessionDep, _: CurrentUser, adr_id: int) -> ADRDetail:
    """Full ADR with its comment thread and a stakeholder-review summary."""
    adr = await session.get(ArchitectureDecision, adr_id)
    if adr is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="ADR not found")
    component_ids = await _component_ids(session, adr_id)
    stakeholder_ids = await _stakeholder_ids(session, adr_id)
    comments = list(
        (
            await session.execute(
                select(ADRComment)
                .where(ADRComment.adr_id == adr_id)
                .order_by(col(ADRComment.id))
            )
        ).scalars().all()
    )
    # Each stakeholder's most recent review action (plain comments don't count).
    latest: dict[int, ADRCommentKind] = {}
    for c in comments:
        if c.engineer_id is not None and c.kind != ADRCommentKind.comment:
            latest[c.engineer_id] = c.kind
    project = await session.get(Project, adr.project_id)
    rule = project.decision_rule if project else DecisionRule.owner_decides
    summary = review_summary(stakeholder_ids, latest, rule)
    docs_ready, docs_pending = await design_docs.docs_readiness(
        session, DocLinkEntity.decision, adr_id
    )
    base = _adr_read(adr, component_ids, stakeholder_ids)
    fitness = await _fitness_functions(session, adr_id)
    return ADRDetail(
        **base.model_dump(),
        comments=[ADRCommentRead.model_validate(c) for c in comments],
        review=ReviewSummaryRead(
            **vars(summary), docs_ready=docs_ready, docs_pending=docs_pending
        ),
        fitness_functions=[FitnessFunctionRead.model_validate(f) for f in fitness],
    )


async def _fitness_functions(
    session: AsyncSession, adr_id: int
) -> list[ADRFitnessFunction]:
    rows = await session.execute(
        select(ADRFitnessFunction)
        .where(ADRFitnessFunction.adr_id == adr_id)
        .order_by(col(ADRFitnessFunction.id))
    )
    return list(rows.scalars().all())


@router.get("/adrs/{adr_id}/fitness", response_model=list[FitnessFunctionRead])
async def list_fitness_functions(
    session: SessionDep, _: CurrentUser, adr_id: int
) -> list[ADRFitnessFunction]:
    return await _fitness_functions(session, adr_id)


@router.post(
    "/adrs/{adr_id}/fitness",
    response_model=FitnessFunctionRead,
    status_code=status.HTTP_201_CREATED,
)
async def add_fitness_function(
    session: SessionDep, _: ContributorWriter, adr_id: int, payload: FitnessFunctionCreate,
    response: Response,
) -> FitnessFunctionRead:
    """Attach a dependency rule to an ADR. The same rule again (its ADR, kind, source and
    target) is not added twice: the answer is the rule already there, `existing: true` with a
    200, its description as first written — as a create resent with its client reference
    answers (docs/LEARNING_SUITE.md §5.4)."""
    adr = await session.get(ArchitectureDecision, adr_id)
    if adr is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="ADR not found")
    if payload.kind not in {"forbid", "require"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="kind must be forbid|require"
        )
    for cid in (payload.source_component_id, payload.target_component_id):
        comp = await session.get(ArchitectureComponent, cid)
        if comp is None or comp.project_id != adr.project_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Components must belong to the ADR's project",
            )
    same = (await session.execute(
        select(ADRFitnessFunction).where(
            col(ADRFitnessFunction.adr_id) == adr_id,
            col(ADRFitnessFunction.kind) == payload.kind,
            col(ADRFitnessFunction.source_component_id) == payload.source_component_id,
            col(ADRFitnessFunction.target_component_id) == payload.target_component_id,
        ).order_by(col(ADRFitnessFunction.id))
    )).scalars().first()
    if same is not None:
        refs.answered(response)
        return FitnessFunctionRead.model_validate(same).model_copy(update={"existing": True})
    ff = ADRFitnessFunction(adr_id=adr_id, **payload.model_dump())
    session.add(ff)
    await session.commit()
    await session.refresh(ff)
    return FitnessFunctionRead.model_validate(ff)


@router.delete("/fitness/{fitness_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_fitness_function(
    session: SessionDep, _: ContributorWriter, fitness_id: int
) -> None:
    ff = await session.get(ADRFitnessFunction, fitness_id)
    if ff is not None:
        await session.delete(ff)
        await session.commit()


AUTHOR_NAME_MAX = 255  # ADRComment.author_name, a VARCHAR
REVIEW_WHAT_TO_DO = (
    "Post a plain comment (kind comment, without engineer_id or author_name): it is the issuer's "
    "own. Tell the user what you would approve, change or reject, and why: they review the "
    "decision in canopy."
)


def _person_only(message: str, field: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={"code": "human_only", "message": message, "field": field,
                "what_to_do": REVIEW_WHAT_TO_DO},
    )


def _agent_author(caller: Caller, payload: ADRCommentCreate) -> tuple[int | None, str | None]:
    """Who an agent token's comment is from: its issuer. A formal review (approve,
    request_changes, reject) counts toward accepting the decision, so it is a person's (403
    `human_only`); so is speaking for someone else, by another `engineer_id` or an
    `author_name`. The comment is the issuer's engineer's, or, for an issuer with no engineer
    record, carries the issuer's name and the token's label."""
    if payload.kind != ADRCommentKind.comment:
        raise _person_only("A formal review of a decision (approve, request_changes, reject) is "
                           "a person's: a session posts plain comments.", "kind")
    if payload.engineer_id is not None and payload.engineer_id != caller.engineer_id:
        raise _person_only("A session's comment is its issuer's own: it is not posted as "
                           "another engineer.", "engineer_id")
    if payload.author_name is not None:
        raise _person_only("A session's comment is its issuer's own: it names no other author.",
                           "author_name")
    if caller.engineer_id is not None:
        return caller.engineer_id, None
    return None, caller.name[:AUTHOR_NAME_MAX]


@router.post(
    "/adrs/{adr_id}/comments",
    response_model=ADRCommentRead,
    status_code=status.HTTP_201_CREATED,
)
async def add_adr_comment(
    session: SessionDep, _: ContributorWriter, caller: CallerDep, adr_id: int,
    payload: ADRCommentCreate, response: Response,
) -> ADRCommentRead:
    """Post to an ADR's thread. A non-``comment`` kind is a formal review action
    (approve / request_changes / reject) that feeds the stakeholder-review summary, and so
    `can_accept`: a person's. An agent token posts plain comments, as its issuer (see
    `_agent_author`); a person's posts are as they send them. A post that names a
    `client_ref` is posted once: sent again, it answers the first post (200, `existing`), and
    a reference already used on another decision's thread is 409 `client_ref_taken`
    (docs/LEARNING_SUITE.md §5.4; contract 2.2)."""
    adr = await session.get(ArchitectureDecision, adr_id)
    if adr is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="ADR not found")
    engineer_id, author_name = payload.engineer_id, payload.author_name
    if caller.is_agent:
        engineer_id, author_name = _agent_author(caller, payload)
    ref_key, found = await refs.lookup(
        session, ClientRefEntity.adr_comment, payload.client_ref, payload.client_namespace,
        caller.user_id, parent=("adr_id", adr_id),
    )
    if found is not None:
        refs.answered(response)
        return _existing_comment(found)
    comment = ADRComment(
        adr_id=adr_id,
        body=payload.body,
        kind=payload.kind,
        engineer_id=engineer_id,
        author_name=author_name,
    )
    session.add(comment)
    await session.flush()
    client_refs.remember(session, ref_key, comment.id, caller.user_id, caller.token_id)
    winner = await refs.commit(
        session, ref_key, caller.user_id, parent=("adr_id", adr_id),
    )
    if winner is not None:
        refs.answered(response)
        return _existing_comment(winner)
    await session.refresh(comment)
    return ADRCommentRead.model_validate(comment)


def _existing_comment(comment: ADRComment) -> ADRCommentRead:
    """A post a client reference already named: answered, not posted again."""
    read = ADRCommentRead.model_validate(comment)
    read.existing = True
    return read


@router.patch("/adrs/{adr_id}", response_model=ADRRead)
async def update_adr(
    session: SessionDep, user: ContributorWriter, scope: TokenScopeDep, adr_id: int,
    payload: ADRUpdate,
) -> ADRRead:
    adr = await session.get(ArchitectureDecision, adr_id)
    if adr is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="ADR not found")
    await ensure_project_editable(session, user, adr.project_id)
    data = payload.model_dump(exclude_unset=True, exclude={"component_ids", "stakeholder_ids"})
    if "feature_id" in data:
        await _check_feature(session, adr.project_id, data["feature_id"])
    if payload.component_ids is not None:
        await _check_components(session, adr.project_id, payload.component_ids)

    new_status = data.get("status", adr.status)
    if "status" in data and new_status != adr.status:
        # Engineers propose and refine, but only planners move a decision's status
        # (e.g. accept/reject) per the v2 roles matrix.
        if not is_planner(user):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only architects / engineering managers can change a decision's status",
            )
        # Bounded agency: accepting a one-way (irreversible) door is reserved for a human. Fail
        # closed on an *unclassified* decision (reversibility is nullable) — an agent may accept
        # only a decision explicitly marked two-way (reversible), never an unlabeled one.
        if (
            scope == TokenScope.agent
            and new_status == ADRStatus.accepted
            and adr.reversibility != Reversibility.two_way
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    "Accepting a one-way-door (irreversible) decision requires a human; the "
                    "agent token is bounded to reversible decisions."
                ),
            )
        if not valid_transition(adr.status, new_status):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot move an ADR from {adr.status} to {new_status}",
            )
    new_decide_by = data.get("decide_by", adr.decide_by)
    if new_status == ADRStatus.deferred and new_decide_by is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A deferred ADR needs a decide_by date",
        )

    accepting = "status" in data and new_status == ADRStatus.accepted and adr.status != new_status
    for field, value in data.items():
        setattr(adr, field, value)
    if accepting:
        # Pin every design doc the decision rests on to the version it was accepted on (§V9).
        await design_docs.pin_basis_links(session, DocLinkEntity.decision, [adr_id])
    if payload.component_ids is not None:
        await _set_component_links(session, adr_id, payload.component_ids)
    if payload.stakeholder_ids is not None:
        await _set_stakeholders(session, adr_id, payload.stakeholder_ids)
    await session.commit()
    await session.refresh(adr)
    return _adr_read(
        adr,
        await _component_ids(session, adr_id),
        await _stakeholder_ids(session, adr_id),
    )


# --------------------------------------------------------------------------- #
# Decision-to-code traceability (PROPOSED_FLOWS §T)
# --------------------------------------------------------------------------- #


def _trace_read(facts: traceability.DecisionFacts) -> DecisionTraceRead:
    code, why = traceability.verdict(facts)
    return DecisionTraceRead(
        adr_id=facts.adr_id, number=facts.number, title=facts.title, status=facts.status,
        reversibility=facts.reversibility, verdict=code, reason=why,
        components=list(facts.components),
        tasks=[TracedTask(**vars(t)) for t in facts.tasks],
        pull_requests=[TracedPullRequest(**vars(p)) for p in facts.prs],
        reviews=[TracedReview(**vars(r)) for r in facts.reviews],
        cited_by=[TracedCitation(**vars(c)) for c in facts.citations],
        fitness=[TracedFitness(**vars(f)) for f in facts.fitness],
        drift=[TracedDrift(**vars(d)) for d in facts.drift],
    )


@router.get("/adrs/{adr_id}/traceability", response_model=DecisionTraceRead)
async def adr_traceability(
    session: SessionDep, _: CurrentUser, adr_id: int
) -> DecisionTraceRead:
    """For this decision: the tasks that implement it or touch what it governs, their pull
    requests and the reviews that checked them against it, its fitness rules and open drift —
    and whether it is honored, at risk, violated or not yet implemented."""
    from app.services import traceability_service

    adr = await session.get(ArchitectureDecision, adr_id)
    if adr is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="ADR not found")
    return _trace_read(await traceability_service.decision_facts(session, adr))


@router.get("/traceability", response_model=list[LedgerRow])
async def project_traceability(
    session: SessionDep, _: CurrentUser, project_id: int
) -> list[LedgerRow]:
    """The ledger: one row per decision of the project, worst verdicts first."""
    from app.services import traceability_service

    order = {"violated": 0, "unimplemented": 1, "at_risk": 2, "in_progress": 3,
             "no_linked_work": 4, "pending": 5, "honored": 6, "retired": 7}
    rows: list[LedgerRow] = []
    ctx = await traceability_service.project_context(session, project_id)
    for adr in (await session.execute(
        select(ArchitectureDecision).where(ArchitectureDecision.project_id == project_id)
        .order_by(col(ArchitectureDecision.number))
    )).scalars().all():
        facts = await traceability_service.decision_facts(session, adr, ctx)
        rows.append(LedgerRow.model_validate(traceability.summary(facts)))
    return sorted(rows, key=lambda r: (order.get(r.verdict, 9), r.number))
