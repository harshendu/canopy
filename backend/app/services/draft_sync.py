"""Finalise a reviewed draft plan (USER_FLOWS §C10): turn its proposed tasks into real work.

Where the work lands follows the project's tracking mode:

- **native** — canopy tasks are created in one transaction (summary tasks for epics, parents
  wired, `duration` from `estimate_days`, story points, a key and a first status), then the
  project is replanned. Each draft task is stamped with its `task_id`, so finalising again
  updates instead of duplicating.
- **mirrored** — the plan's content is pushed to the project's tracker through
  `WorkTracker.create_item` / `update_item` (parents first, so an epic exists before its
  stories). Content only: summary, description, story points and the epic→story parent —
  **never status**. canopy does not create local tasks here: the next sync pulls the new items
  back. Each draft task is stamped with the item's provider, id and key (`external_*`).
- `write_strategy=mcp` — Claude creates the items with its own connector and records the ids
  through `record_external_push`.

Once a draft task has its task — at once (native), or when a sync brings its item back and
`reconcile_synced_plans` matches it by the stamped external id (mirrored) — `plan_links.link_plan`
links it to its story, spec, dependencies and profile, and delegates it when the person asked
(docs/LEARNING_SUITE.md §5.3). `open_intake` switches the project's intake on at finalise, in
either mode.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.connectors import get_connector
from app.connectors.tracker import WorkTracker, is_tracker
from app.core.events import publish
from app.models.base import AgentIntake, DocLinkEntity, TaskType, TrackingMode, utcnow
from app.models.doc import DocReference
from app.models.draft import DraftPlan, DraftTask
from app.models.integration import Connection, ExternalRef
from app.models.project import Project, Task
from app.schemas.entities import (
    DraftFinalizeResult,
    DraftLinkResult,
    DraftPushRecord,
    DraftPushTaskResult,
    DraftRecordPushResult,
)
from app.services import design_docs, integration_policy, plan_links, tracker_sync, work_service
from app.services.features import feature_enabled
from app.services.tracker_types import KIND_EPIC, KIND_ITEM, ItemDraft, ItemPatch, ItemRef, Scope
from app.services.work_service import Caller, WorkError
from app.services.workflow import TrackingError, initialise_native_task

logger = logging.getLogger(__name__)


class DraftPushError(Exception):
    """A precondition for finalising a plan failed (no plan, no/ambiguous connection, etc.)."""


class DraftWriteBlockedError(DraftPushError):
    """The admin's integration policy doesn't let canopy write to this tracker directly
    (`write_strategy` mcp or disabled)."""


def _ordered_tasks(tasks: list[DraftTask]) -> list[DraftTask]:
    """Parents before children, so an epic exists (and has a key) before its stories push."""
    by_id = {t.id: t for t in tasks}

    def depth(task: DraftTask) -> int:
        d = 0
        seen: set[int] = set()
        cur = task.parent_id
        while cur is not None and cur in by_id and cur not in seen:
            seen.add(cur)
            d += 1
            cur = by_id[cur].parent_id
        return d

    return sorted(tasks, key=lambda t: (depth(t), t.sort_order, t.id or 0))


async def _plan_tasks(session: AsyncSession, plan_id: int) -> list[DraftTask]:
    rows = await session.execute(select(DraftTask).where(DraftTask.plan_id == plan_id))
    return _ordered_tasks(list(rows.scalars().all()))


def _mark_synced(plan: DraftPlan) -> None:
    plan.status = "synced"
    plan.synced_at = utcnow()


# --------------------------------------------------------------------------- #
# Tracker push (mirrored projects)
# --------------------------------------------------------------------------- #


async def _scope_for(session: AsyncSession, connection: Connection, project_id: int) -> Scope:
    """The project's binding scope when it is bound through this connection, else an empty
    scope (the tracker's own defaults apply)."""
    binding = await tracker_sync.binding_for_project(session, project_id)
    if binding is not None and binding.connection_id == connection.id:
        return binding.scope
    return Scope(kind="project")


def _existing_ref(task: DraftTask, provider: str) -> ItemRef | None:
    """The item a draft task was already created as in this tracker (a re-push updates it)."""
    if not task.external_id or task.external_provider != provider:
        return None
    return ItemRef(external_id=task.external_id, key=task.external_key)


def cite_doc(description: str | None, doc: DocReference | None) -> str | None:
    """A ticket's description with the design doc it was planned from cited at the end (a
    content write — never status). Idempotent: a description that already carries the link is
    left alone. Pure."""
    if doc is None:
        return description
    if description and doc.url in description:
        return description
    line = f"Design doc: {doc.title or doc.url} — {doc.url}"
    return f"{description.rstrip()}\n\n{line}" if description else line


async def plan_source_doc(session: AsyncSession, plan: DraftPlan) -> DocReference | None:
    """The plan's source doc, when it may be cited on shared work: tracked, not personal, and
    shared at its source (a Claude doc shared in Claude)."""
    if plan.source_doc_id is None:
        return None
    doc = await session.get(DocReference, plan.source_doc_id)
    if doc is None or doc.private_to_user_id is not None:
        return None
    return doc if design_docs.shared_at_source(doc) else None


async def push_plan_to_tracker(
    session: AsyncSession,
    plan: DraftPlan,
    connection: Connection,
    user_id: int | None,
) -> tuple[int, int, int, list[DraftPushTaskResult]]:
    """Create/update the plan's items in the connection's tracker. Returns counts + results."""
    credential, reason = await integration_policy.resolve_write_credential(
        session, connection, user_id
    )
    if credential is None:
        raise DraftPushError(reason)
    tracker = get_connector(credential, session)
    if not isinstance(tracker, WorkTracker) or not tracker.capabilities.create_items:
        raise DraftPushError(
            f"{connection.provider.value} can't create items — use record-push after creating "
            "them with your own connector"
        )
    scope = await _scope_for(session, connection, plan.project_id)
    tasks = await _plan_tasks(session, plan.id or 0)
    by_id = {t.id: t for t in tasks}
    source_doc = await plan_source_doc(session, plan)
    provider = str(connection.provider.value)
    results: list[DraftPushTaskResult] = []
    created = updated = failed = 0
    for task in tasks:
        assert task.id is not None
        parent = by_id.get(task.parent_id) if task.parent_id is not None else None
        try:
            ref = _existing_ref(task, provider)
            if ref is not None:
                await tracker.update_item(
                    scope,
                    ref,
                    ItemPatch(
                        title=task.name,
                        description=cite_doc(task.description, source_doc),
                        estimate=task.story_points,
                    ),
                )
                updated += 1
                action = "updated"
            else:
                ref = await tracker.create_item(
                    scope,
                    ItemDraft(
                        title=task.name,
                        kind=KIND_EPIC if task.type == TaskType.summary else KIND_ITEM,
                        description=cite_doc(task.description, source_doc),
                        estimate=task.story_points,
                        parent=_existing_ref(parent, provider) if parent is not None else None,
                    ),
                )
                task.external_provider = provider
                task.external_id = ref.external_id
                task.external_key = ref.key
                created += 1
                action = "created"
            results.append(
                DraftPushTaskResult(
                    draft_task_id=task.id,
                    name=task.name,
                    action=action,
                    external_key=task.external_key,
                )
            )
        except Exception as exc:  # surface per-task failure, keep pushing the rest
            failed += 1
            results.append(
                DraftPushTaskResult(
                    draft_task_id=task.id, name=task.name, action="failed", error=str(exc)
                )
            )
    return created, updated, failed, results


# --------------------------------------------------------------------------- #
# Native materialisation
# --------------------------------------------------------------------------- #


async def materialize_native(
    session: AsyncSession, plan: DraftPlan, *, author: str | None,
    person: Caller | None = None, delegate: bool = False,
) -> tuple[int, int, list[DraftPushTaskResult], plan_links.LinkReport]:
    """Create (or update) a canopy task per draft task, parents first, link them (their
    stories, specs, dependencies, profiles and, when asked, delegation), then replan."""
    tasks = await _plan_tasks(session, plan.id or 0)
    native = await feature_enabled(session, "tracking.native")
    task_for: dict[int, int] = {}
    results: list[DraftPushTaskResult] = []
    created = updated = 0
    for draft in tasks:
        assert draft.id is not None
        parent_task = task_for.get(draft.parent_id) if draft.parent_id is not None else None
        existing = await session.get(Task, draft.task_id) if draft.task_id is not None else None
        if existing is not None and existing.project_id == plan.project_id:
            existing.name = draft.name
            existing.description = draft.description
            existing.duration = max(draft.estimate_days, 0)
            existing.story_points = draft.story_points
            if parent_task is not None:
                existing.parent_id = parent_task
            task = existing
            updated += 1
            action = "updated"
        else:
            task = Task(
                project_id=plan.project_id,
                parent_id=parent_task,
                name=draft.name,
                description=draft.description,
                type=draft.type,
                duration=max(draft.estimate_days, 0 if draft.type == TaskType.summary else 1),
                story_points=draft.story_points,
            )
            session.add(task)
            await session.flush()
            try:
                await initialise_native_task(
                    session, task, status=None, native_enabled=native, author=author
                )
            except TrackingError as exc:
                raise DraftPushError(exc.message) from exc
            draft.task_id = task.id
            created += 1
            action = "created"
        assert task.id is not None
        task_for[draft.id] = task.id
        results.append(
            DraftPushTaskResult(
                draft_task_id=draft.id,
                name=draft.name,
                action=action,
                task_id=task.id,
                external_key=task.key,
            )
        )
    await session.flush()
    await _link_feature_epic(session, plan, tasks, task_for)
    report = await plan_links.link_plan(session, plan, task_for, person=person,
                                        delegate=delegate)
    # The doc the plan came from becomes context on every task it produced (§V9).
    source_doc = await plan_source_doc(session, plan)
    if source_doc is not None:
        for task_id in task_for.values():
            await design_docs.upsert_link(session, source_doc, DocLinkEntity.task, task_id)
    await tracker_sync.replan(session, {plan.project_id})
    return created, updated, results, report


async def _link_feature_epic(
    session: AsyncSession, plan: DraftPlan, drafts: list[DraftTask], task_for: dict[int, int]
) -> None:
    """A feature's plan (docs/LEARNING_SUITE.md §4.2): its one top-level summary becomes the
    feature's epic."""
    if plan.feature_id is None:
        return
    from app.services import lifecycle_service

    await lifecycle_service.link_finalised_plan(
        session, plan, task_for,
        top_level=[d.id for d in drafts if d.id is not None and d.parent_id is None],
        summaries={d.id for d in drafts if d.id is not None and d.type == TaskType.summary},
    )


def link_result(report: plan_links.LinkReport, intake: str | None = None) -> DraftLinkResult:
    return DraftLinkResult(
        stories=report.stories, specs=report.specs, dependencies=report.dependencies,
        dependencies_updated=report.dependencies_updated, profiles=report.profiles,
        delegated=report.delegated, intake=intake, notes=report.notes,
    )


async def _open_intake(
    session: AsyncSession, project: Project, person: Caller | None, report: plan_links.LinkReport
) -> str | None:
    """Switch the project's intake on as the person who finalised (a paused intake too: they
    asked for it in the same action)."""
    if person is None:
        report.note("The intake was not opened: no person to open it as.")
        return project.agent_intake
    if project.agent_intake != AgentIntake.on.value:
        try:
            await work_service.set_intake(session, project, person, AgentIntake.on.value)
        except WorkError as exc:
            report.note(f"The intake was not opened: {exc.message}")
    return project.agent_intake


async def finalize_plan(
    session: AsyncSession,
    plan_id: int,
    *,
    connection_id: int | None,
    user_id: int | None,
    author: str | None,
    person: Caller | None = None,
    delegate: bool = False,
    open_intake: bool = False,
) -> DraftFinalizeResult:
    """Finalise a plan into native tasks or the project's tracker (see the module docstring).
    `delegate` marks the plan's leaf tasks for agents and `open_intake` switches the project's
    intake on, as `person` (the route checks the `ai.work_queue` gate first)."""
    plan = await session.get(DraftPlan, plan_id)
    if plan is None:
        raise DraftPushError("Draft plan not found")
    project = await session.get(Project, plan.project_id)
    if project is None:
        raise DraftPushError("Project not found")

    connection: Connection | None = None
    if connection_id is not None:
        connection = await session.get(Connection, connection_id)
        if connection is None:
            raise DraftPushError("Connection not found")
    elif project.tracking_mode == TrackingMode.mirrored.value:
        binding = await tracker_sync.binding_for_project(session, project.id or 0)
        if binding is None:
            raise DraftPushError(
                "This mirrored project has no tracker binding — bind one, or pass connection_id"
            )
        connection = await session.get(Connection, binding.connection_id)
        if connection is None:
            raise DraftPushError("The project's tracker connection is gone")

    if connection is not None:
        write = await integration_policy.resolve_write(session, connection.provider)
        if not write.allowed:
            raise DraftWriteBlockedError(write.reason)
        created, updated, failed, results = await push_plan_to_tracker(
            session, plan, connection, user_id
        )
        if failed == 0 and (created or updated):
            _mark_synced(plan)
        # The items come back as tasks with the next sync: the reconciliation links them then,
        # and delegates them as this person when asked. Tasks a sync already brought back are
        # linked now, as a native re-finalise relinks.
        plan.delegate_on_link = delegate
        plan.finalized_by_user_id = user_id
        drafts = await _plan_tasks(session, plan.id or 0)
        task_for = {d.id: d.task_id for d in drafts if d.id is not None and d.task_id is not None}
        report = await plan_links.link_plan(session, plan, task_for, person=person,
                                            delegate=delegate)
        intake = await _open_intake(session, project, person, report) if open_intake else None
        if report.dependencies:
            await tracker_sync.replan(session, {plan.project_id})
        await session.commit()
        await publish({"type": "draft_push", "project_id": plan.project_id, "plan_id": plan_id})
        await _announce_work(plan.project_id, report, intake)
        return DraftFinalizeResult(
            plan_id=plan_id,
            mode="tracker",
            provider=connection.provider.value,
            connection_id=connection.id,
            created=created,
            updated=updated,
            failed=failed,
            results=results,
            links=link_result(report, intake),
            delegate_on_link=plan.delegate_on_link,
        )

    plan.finalized_by_user_id = user_id
    created, updated, results, report = await materialize_native(
        session, plan, author=author, person=person, delegate=delegate)
    intake = await _open_intake(session, project, person, report) if open_intake else None
    _mark_synced(plan)
    await session.commit()
    await publish({"type": "draft_push", "project_id": plan.project_id, "plan_id": plan_id})
    await publish({"type": "replan", "project_id": plan.project_id})
    await _announce_work(plan.project_id, report, intake)
    return DraftFinalizeResult(
        plan_id=plan_id,
        mode="native",
        created=created,
        updated=updated,
        failed=0,
        results=results,
        links=link_result(report, intake),
    )


async def _announce_work(project_id: int, report: plan_links.LinkReport,
                         intake: str | None) -> None:
    """Open pages refresh the queue when work was delegated or the intake opened."""
    if report.delegated or intake is not None:
        await work_service.notify(project_id)


# --------------------------------------------------------------------------- #
# MCP write-back
# --------------------------------------------------------------------------- #


async def record_external_push(
    session: AsyncSession, plan_id: int, records: list[DraftPushRecord]
) -> DraftRecordPushResult:
    """Write-back for `write_strategy=mcp`: Claude created the tracker items itself, so it
    records each draft task's resulting id/key here and we flip the plan to `synced`.
    Idempotent — re-recording the same ids stamps the same values, so a re-push won't
    duplicate tickets."""
    plan = await session.get(DraftPlan, plan_id)
    if plan is None:
        raise DraftPushError("Draft plan not found")

    rows = await session.execute(select(DraftTask).where(DraftTask.plan_id == plan_id))
    by_id = {t.id: t for t in rows.scalars().all()}
    bound = await tracker_sync.binding_for_project(session, plan.project_id)

    recorded = 0
    for record in records:
        task = by_id.get(record.draft_task_id)
        if task is None:
            raise DraftPushError(f"Draft task {record.draft_task_id} is not in plan {plan_id}")
        provider = record.provider or (bound.provider.value if bound is not None else None)
        if provider is None:
            raise DraftPushError(
                f"Draft task {record.draft_task_id}: name the tracker (provider) — the "
                "project is bound to none"
            )
        if not is_tracker(provider):
            raise DraftPushError(f"{provider} is not a work tracker")
        task.external_provider = provider
        task.external_id = record.external_id
        task.external_key = record.external_key
        recorded += 1

    if recorded:
        _mark_synced(plan)
    await session.commit()
    await publish({"type": "draft_push", "project_id": plan.project_id, "plan_id": plan_id})
    return DraftRecordPushResult(plan_id=plan_id, recorded=recorded, status=plan.status)


# --------------------------------------------------------------------------- #
# Reconciliation (mirrored plans, after a sync)
# --------------------------------------------------------------------------- #


async def _match_tasks(
    session: AsyncSession, drafts: list[DraftTask], project_id: int
) -> dict[int, int]:
    """Draft task id → the task a sync made of its item: through the item's `ExternalRef`
    (attached, of the stamped provider and id), in the plan's own project."""
    wanted: dict[tuple[str, str], list[int]] = {}
    for draft in drafts:
        if draft.id is None or not draft.external_id or not draft.external_provider:
            continue
        wanted.setdefault((draft.external_provider, draft.external_id), []).append(draft.id)
    if not wanted:
        return {}
    refs = (await session.execute(
        select(ExternalRef).where(
            col(ExternalRef.external_id).in_(sorted({external for _, external in wanted})),
            ExternalRef.entity_type == "task", col(ExternalRef.detached_at).is_(None),
        )
    )).scalars().all()
    candidates: dict[tuple[str, str], list[int]] = {}
    for ref in refs:
        candidates.setdefault((str(ref.provider), ref.external_id), []).append(ref.entity_id)
    task_ids = sorted({i for ids in candidates.values() for i in ids})
    in_project = set((await session.execute(
        select(Task.id).where(col(Task.id).in_(task_ids), Task.project_id == project_id)
    )).scalars().all()) if task_ids else set()
    out: dict[int, int] = {}
    for key, draft_ids in wanted.items():
        hits = [i for i in candidates.get(key, []) if i in in_project]
        if hits:
            for draft_id in draft_ids:
                out[draft_id] = min(hits)
    return out


async def reconcile_synced_plans(
    session: AsyncSession, project_ids: Iterable[int]
) -> plan_links.LinkReport:
    """Match the draft tasks a finalise pushed to the tasks a sync made of their items, and
    link them as a native finalise does (docs/LEARNING_SUITE.md §5.3): stories, specs, the
    feature's epic, dependencies and profiles, and delegation when the person asked — only for
    what this pass matched, so a link a person changed since stays changed. Idempotent; the
    caller commits."""
    total = plan_links.LinkReport()
    ids = sorted(set(project_ids))
    if not ids:
        return total
    pending = (await session.execute(
        select(DraftTask.plan_id).join(DraftPlan, col(DraftPlan.id) == col(DraftTask.plan_id))
        .where(col(DraftPlan.project_id).in_(ids), col(DraftTask.external_id).is_not(None),
               col(DraftTask.task_id).is_(None))
        .distinct()
    )).scalars().all()
    for plan_id in sorted(set(pending)):
        plan = await session.get(DraftPlan, plan_id)
        if plan is None:
            continue
        drafts = await _plan_tasks(session, plan_id)
        matched = await _match_tasks(
            session, [d for d in drafts if d.task_id is None], plan.project_id)
        if not matched:
            continue
        for draft in drafts:
            if draft.id in matched:
                draft.task_id = matched[draft.id]
        await session.flush()
        task_for = {d.id: d.task_id for d in drafts if d.id is not None and d.task_id is not None}
        await _link_feature_epic(session, plan, drafts, task_for)
        person = await plan_links.caller_of(session, plan.finalized_by_user_id)
        report = await plan_links.link_plan(session, plan, task_for, person=person,
                                            delegate=plan.delegate_on_link, only=matched)
        report.linked = len(matched)
        total.merge(report)
        logger.info("Plan %s: %d draft task(s) linked to their synced tasks", plan_id,
                    len(matched))
    return total
