"""FK-safe cascading deletes: a task, a project, a feature, scenarios, an engineer, and the
live planning rows a scenario copies.

Postgres and MySQL **enforce** foreign keys; SQLite (dev/CI) does not by default. A bare
``session.delete(obj)`` therefore raises an ``IntegrityError`` (→ HTTP 500) in production for any
non-empty entity, while silently *orphaning* the referencing rows on SQLite — so tests pass and
prod breaks. These helpers clear every FK-referencing row in child→parent order first (the same
strategy as the demo ``clear_all_data``), so the delete is safe on all three dialects.

The ordering is verified against a fully-populated project under SQLite FK enforcement
(``tests/test_cascade_delete.py`` sets ``PRAGMA foreign_keys=ON``), which reproduces the
Postgres/MySQL behaviour and fails loudly if a referencing table is missed.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import delete, or_, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import SQLModel, col, select

from app.models.activity import ActivityEvent
from app.models.architecture import (
    ADRComment,
    ADRComponentLink,
    ADRFitnessFunction,
    ADRStakeholder,
    ArchitectureComponent,
    ArchitectureDecision,
    ComponentCodeBinding,
    ComponentLink,
    DriftEvent,
    DriftScan,
    DriftSuppression,
    TaskComponentLink,
)
from app.models.base import (
    ClientRefEntity,
    DevProfileScope,
    DocLinkEntity,
    DocScope,
    LeadershipScope,
    ProposalScope,
    RiskScope,
)
from app.models.draft import DraftDependency, DraftPlan, DraftTask
from app.models.gate import Gate
from app.models.integration import ExternalRef, PullRequest, TrackerBinding
from app.models.leadership import LeadershipNote
from app.models.learning import DevProfile, ProjectRepository
from app.models.lifecycle import FeatureStageEvent, ProductFeature
from app.models.notify import OutboundWebhook, OutboxMessage
from app.models.outcome import Outcome
from app.models.policy import DeliveryRule, StagePolicy
from app.models.project import (
    Baseline,
    Blocker,
    Dependency,
    Holiday,
    Milestone,
    Project,
    RiskMitigation,
    RiskSnapshot,
    Task,
    TaskStatusHistory,
)
from app.models.proposal import Proposal, ProposalItem
from app.models.retro import Retrospective, RetrospectiveComment
from app.models.risk_register import RiskItem
from app.models.scenario import (
    Scenario,
    ScenarioAllocation,
    ScenarioAvailability,
    ScenarioDependency,
    ScenarioMilestone,
    ScenarioProject,
    ScenarioTask,
)
from app.models.spec import CriterionEvent, Spec, SpecCriterion, SpecStory
from app.models.sprint import TaskSprintHistory
from app.models.team import Allocation, Engineer, EngineerAvailability
from app.models.work import TaskArtifact, WorkClaim, WorkEvent
from app.models.workflow import Workflow, WorkflowStatus
from app.services import client_refs, design_docs, knowledge_index, policy_store

#: The live planning rows a scenario copies (§T): the copy's table and its column naming the live
#: row. The column is a foreign key, so it is cleared before the live row goes.
_SCENARIO_COPIES: dict[type[SQLModel], tuple[type[SQLModel], str]] = {
    Task: (ScenarioTask, "live_task_id"),
    Dependency: (ScenarioDependency, "live_dep_id"),
    Milestone: (ScenarioMilestone, "live_milestone_id"),
    Allocation: (ScenarioAllocation, "live_allocation_id"),
    EngineerAvailability: (ScenarioAvailability, "live_availability_id"),
}


async def promote_children(session: AsyncSession, model: Any, node: Any) -> None:
    """`node` (a task, scenario task or draft task) is going: its children move up to its
    parent. Nothing stops a parent loop, so no child is made its own parent (and `node`, if it
    is its own, lets go): MySQL and MariaDB refuse to delete a row that names itself."""
    up = node.parent_id if node.parent_id != node.id else None
    children = col(model.parent_id) == node.id
    if up is not None:
        await session.execute(
            update(model).where(children, col(model.id) == up).values(parent_id=None)
        )
    await session.execute(update(model).where(children).values(parent_id=up))


async def detach_children(session: AsyncSession, model: Any, parent_ids: Any) -> None:
    """Rows whose parent is one of `parent_ids` (a subquery) are about to lose it. Call once the
    doomed rows' own parents are cleared: what is left is a stray from another project,
    scenario or plan. Read first, then updated by id: MySQL refuses an update that reads the
    table it changes (1093), and a list of every doomed id could pass PostgreSQL's limit on
    parameters."""
    strays = (await session.execute(
        select(col(model.id)).where(col(model.parent_id).in_(parent_ids))
    )).scalars().all()
    if strays:
        await session.execute(
            update(model).where(col(model.id).in_(strays)).values(parent_id=None)
        )


async def drop_scenario_copies(
    session: AsyncSession, live_model: type[SQLModel], live_ids: Any
) -> None:
    """Live rows about to be deleted (a list of ids or a subquery): every scenario copy of one
    forgets it **and is marked removed**, so no apply creates it again (a copy with no live id
    that is not removed reads as added in the scenario) and no scenario view or compare shows
    it. A task copy also leaves its scenario's plan as a removed task does
    (`leave_scenario_plan`)."""
    copy, link = _SCENARIO_COPIES[live_model]
    named = getattr(copy, link).in_(live_ids)
    if live_model is Task:
        rows = (await session.execute(select(ScenarioTask).where(named))).scalars().all()
        for row in rows:
            await leave_scenario_plan(session, row, gone=True)
            row.live_task_id, row.removed = None, True
        await session.flush()
        return
    await session.execute(update(copy).where(named).values({link: None, "removed": True}))


async def leave_scenario_plan(
    session: AsyncSession, task: ScenarioTask, *, gone: bool
) -> None:
    """A scenario task stops being part of its scenario's plan: its subtasks move up to its
    parent, as a live delete moves them. When the row is `gone` (hard-deleted, or its live task
    was deleted), the dependencies and allocations that name it let go of it too; a task only
    marked removed keeps them, as apply ignores them. The caller deletes or marks the row."""
    await promote_children(session, ScenarioTask, task)
    if not gone:
        return
    await session.execute(
        delete(ScenarioDependency).where(
            or_(col(ScenarioDependency.predecessor_id) == task.id,
                col(ScenarioDependency.successor_id) == task.id)
        )
    )
    await session.execute(
        update(ScenarioAllocation)
        .where(col(ScenarioAllocation.task_id) == task.id)
        .values(task_id=None)
    )


async def delete_planning_row(
    session: AsyncSession, row: Dependency | Milestone | Allocation | EngineerAvailability
) -> None:
    """Delete one live dependency, milestone, allocation or time off; the caller commits. Its
    scenario copies are marked removed (`drop_scenario_copies`), a milestone's document links
    go."""
    assert row.id is not None
    await drop_scenario_copies(session, type(row), [row.id])
    if isinstance(row, Milestone):
        await design_docs.drop_links_to(session, DocLinkEntity.milestone, [row.id])
    await session.delete(row)


async def delete_task_cascade(session: AsyncSession, task_id: int) -> None:
    """Delete one task and every row that FK-references it, so the delete is safe under enforced
    foreign keys. Child tasks are **promoted** to the deleted task's parent (hierarchy preserved);
    the caller commits."""
    task = await session.get(Task, task_id)
    if task is None:
        return
    # Promote children to the deleted node's parent (never leave a dangling parent_id).
    await promote_children(session, Task, task)
    # Nullable references from rows that outlive the task → SET NULL (keep the referrer).
    await session.execute(
        update(PullRequest).where(col(PullRequest.task_id) == task_id).values(task_id=None)
    )
    await session.execute(
        update(Blocker)
        .where(col(Blocker.blocking_task_id) == task_id)
        .values(blocking_task_id=None)
    )
    await session.execute(
        update(Allocation).where(col(Allocation.task_id) == task_id).values(task_id=None)
    )
    # A feature whose epic this was keeps its record and loses the epic (a plain id, no FK).
    await session.execute(
        update(ProductFeature)
        .where(col(ProductFeature.epic_task_id) == task_id)
        .values(epic_task_id=None)
    )
    # A story it delivered, and a draft task that became it, keep their records (C3).
    await session.execute(
        update(SpecStory).where(col(SpecStory.task_id) == task_id).values(task_id=None)
    )
    await session.execute(
        update(DraftTask).where(col(DraftTask.task_id) == task_id).values(task_id=None)
    )
    # Scenario copies of the task and its dependencies are marked removed (never re-created).
    dep_ids = select(col(Dependency.id)).where(
        or_(col(Dependency.predecessor_id) == task_id, col(Dependency.successor_id) == task_id)
    )
    await drop_scenario_copies(session, Dependency, dep_ids)
    await drop_scenario_copies(session, Task, [task_id])
    # Rows that only exist because of this task → delete. Agent work first: a gate references
    # the claim that asked and the artifact it judges; an artifact references its claim.
    await session.execute(delete(Gate).where(col(Gate.task_id) == task_id))
    await session.execute(delete(TaskArtifact).where(col(TaskArtifact.task_id) == task_id))
    await session.execute(delete(WorkClaim).where(col(WorkClaim.task_id) == task_id))
    await session.execute(delete(WorkEvent).where(col(WorkEvent.task_id) == task_id))
    await session.execute(
        delete(TaskComponentLink).where(col(TaskComponentLink.task_id) == task_id)
    )
    await session.execute(
        delete(Dependency).where(
            or_(col(Dependency.predecessor_id) == task_id, col(Dependency.successor_id) == task_id)
        )
    )
    await session.execute(delete(Blocker).where(col(Blocker.task_id) == task_id))
    await session.execute(
        delete(TaskStatusHistory).where(col(TaskStatusHistory.task_id) == task_id)
    )
    await session.execute(
        delete(TaskSprintHistory).where(col(TaskSprintHistory.task_id) == task_id)
    )
    await session.execute(
        delete(RiskItem).where(
            col(RiskItem.scope_level) == RiskScope.task, col(RiskItem.scope_id) == task_id
        )
    )
    await session.execute(
        delete(DevProfile).where(
            col(DevProfile.scope_level) == DevProfileScope.task.value,
            col(DevProfile.scope_id) == task_id,
        )
    )
    # Design docs: drop links to the task; a doc homed here moves to another place it serves.
    await design_docs.drop_links_to(session, DocLinkEntity.task, [task_id])
    await design_docs.release_docs_homed_at(session, DocScope.task, [task_id])
    await session.execute(
        delete(ExternalRef).where(
            col(ExternalRef.entity_type) == "task", col(ExternalRef.entity_id) == task_id
        )
    )
    await session.delete(task)


async def delete_project_cascade(session: AsyncSession, project_id: int) -> None:
    """Delete a project and its entire object graph in FK-safe order (tasks, schedule, decisions,
    architecture, governance, drafts, scenarios that referenced it, and the polymorphic
    risk/doc/outcome/proposal rows scoped to it). The caller commits."""
    pid = project_id
    # Scoping subqueries (evaluated by the DB inside each statement — no id materialization).
    # One is never used to change the table it reads: MySQL refuses that (error 1093).
    task_ids = select(col(Task.id)).where(col(Task.project_id) == pid)
    comp_ids = select(col(ArchitectureComponent.id)).where(
        col(ArchitectureComponent.project_id) == pid
    )
    adr_ids = select(col(ArchitectureDecision.id)).where(
        col(ArchitectureDecision.project_id) == pid
    )
    spec_ids = select(col(Spec.id)).where(col(Spec.project_id) == pid)
    retro_ids = select(col(Retrospective.id)).where(col(Retrospective.project_id) == pid)
    plan_ids = select(col(DraftPlan.id)).where(col(DraftPlan.project_id) == pid)
    prop_ids = select(col(Proposal.id)).where(
        col(Proposal.scope_level) == ProposalScope.project, col(Proposal.scope_id) == pid
    )
    stask_ids = select(col(ScenarioTask.id)).where(col(ScenarioTask.project_id) == pid)
    mile_ids = select(col(Milestone.id)).where(col(Milestone.project_id) == pid)
    dep_ids = select(col(Dependency.id)).where(
        or_(
            col(Dependency.predecessor_id).in_(task_ids),
            col(Dependency.successor_id).in_(task_ids),
        )
    )
    alloc_ids = select(col(Allocation.id)).where(
        or_(col(Allocation.project_id) == pid, col(Allocation.task_id).in_(task_ids))
    )
    workflow_ids = select(col(Workflow.id)).where(col(Workflow.project_id) == pid)
    feature_ids = select(col(ProductFeature.id)).where(col(ProductFeature.project_id) == pid)
    story_ids = select(col(SpecStory.id)).where(col(SpecStory.spec_id).in_(spec_ids))
    criterion_ids = select(col(SpecCriterion.id)).where(col(SpecCriterion.spec_id).in_(spec_ids))
    draft_ids = select(col(DraftTask.id)).where(col(DraftTask.plan_id).in_(plan_ids))

    # 0) The client references of every record deleted below (C3; no foreign key, so before
    # the rows their subqueries read).
    refs: list[tuple[ClientRefEntity, Any]] = [
        (ClientRefEntity.feature, feature_ids),
        (ClientRefEntity.spec, spec_ids),
        (ClientRefEntity.spec_story, story_ids),
        (ClientRefEntity.criterion, criterion_ids),
        (ClientRefEntity.criterion_evidence,
         select(col(CriterionEvent.id)).where(col(CriterionEvent.criterion_id).in_(criterion_ids))),
        (ClientRefEntity.adr, adr_ids),
        (ClientRefEntity.adr_comment,
         select(col(ADRComment.id)).where(col(ADRComment.adr_id).in_(adr_ids))),
        (ClientRefEntity.draft_plan, plan_ids),
        (ClientRefEntity.draft_task, draft_ids),
        (ClientRefEntity.draft_dependency,
         select(col(DraftDependency.id)).where(col(DraftDependency.plan_id).in_(plan_ids))),
    ]
    for ref_type, ref_ids in refs:
        await client_refs.forget(session, ref_type, ref_ids)

    # 1) Break self-references and cross-project references that would block the deletes below.
    # A spec, plan or decision (here or elsewhere) that names one of this project's features
    # forgets it, so the features can go before or after them.
    for model in (Spec, DraftPlan, ArchitectureDecision):
        await session.execute(
            update(model).where(col(model.feature_id).in_(feature_ids)).values(feature_id=None)
        )
    await session.execute(
        update(Task).where(col(Task.project_id) == pid).values(parent_id=None)
    )
    await detach_children(session, Task, task_ids)
    await session.execute(
        update(ScenarioTask).where(col(ScenarioTask.project_id) == pid).values(parent_id=None)
    )
    await detach_children(session, ScenarioTask, stask_ids)
    await session.execute(
        update(DraftTask).where(col(DraftTask.plan_id).in_(plan_ids)).values(parent_id=None)
    )
    await detach_children(session, DraftTask, draft_ids)
    # The ids, read first: this update changes the table they come from.
    decisions = [i for i in (await session.execute(adr_ids)).scalars().all() if i is not None]
    await session.execute(
        update(ArchitectureDecision)
        .where(col(ArchitectureDecision.supersedes_id).in_(decisions))
        .values(supersedes_id=None)
    )
    # Stories and draft tasks (C3) forget this project's tasks, and draft tasks its stories, so
    # stories, plans and tasks can go in any order.
    await session.execute(
        update(SpecStory).where(col(SpecStory.task_id).in_(task_ids)).values(task_id=None)
    )
    await session.execute(
        update(DraftTask).where(col(DraftTask.task_id).in_(task_ids)).values(task_id=None)
    )
    await session.execute(
        update(DraftTask).where(col(DraftTask.story_id).in_(story_ids)).values(story_id=None)
    )
    # References from rows in *other* projects/scenarios → SET NULL (keep those referrers).
    await session.execute(
        update(PullRequest).where(col(PullRequest.task_id).in_(task_ids)).values(task_id=None)
    )
    # Another project's allocation on one of these tasks keeps its record and loses the task,
    # as a task delete leaves it.
    await session.execute(
        update(Allocation)
        .where(col(Allocation.task_id).in_(task_ids), col(Allocation.project_id) != pid)
        .values(task_id=None)
    )
    await session.execute(
        update(Blocker)
        .where(col(Blocker.blocking_task_id).in_(task_ids))
        .values(blocking_task_id=None)
    )
    await session.execute(
        update(Spec).where(col(Spec.adr_id).in_(adr_ids)).values(adr_id=None)
    )
    # The knowledge index: the project's scoped entries with their component links, every link
    # to its components, and its decisions named by other entries (docs/LEARNING_SUITE.md §9.4).
    await knowledge_index.drop_for_project(session, pid)
    # A task (possibly in another project) may implement one of this project's specs — clear the
    # link so specs can be deleted regardless of the task-vs-spec delete order.
    await session.execute(
        update(Task).where(col(Task.spec_id).in_(spec_ids)).values(spec_id=None)
    )
    await session.execute(
        update(ActivityEvent)
        .where(col(ActivityEvent.component_id).in_(comp_ids))
        .values(component_id=None)
    )
    # Scenario rows that snapshot this project go first. A row of another project that names
    # one of them lets go of it; then every copy left of one of this project's live rows is
    # marked removed, so no apply creates it again.
    await session.execute(
        update(ScenarioAllocation)
        .where(col(ScenarioAllocation.task_id).in_(stask_ids))
        .values(task_id=None)
    )
    await session.execute(
        delete(ScenarioDependency).where(
            or_(
                col(ScenarioDependency.predecessor_id).in_(stask_ids),
                col(ScenarioDependency.successor_id).in_(stask_ids),
            )
        )
    )
    for copy in (ScenarioAllocation, ScenarioMilestone, ScenarioTask, ScenarioProject):
        await session.execute(delete(copy).where(col(copy.project_id) == pid))
    for live_model, live_ids in (
        (Task, task_ids), (Dependency, dep_ids), (Milestone, mile_ids), (Allocation, alloc_ids),
    ):
        await drop_scenario_copies(session, live_model, live_ids)
    await session.execute(
        delete(LeadershipNote).where(
            col(LeadershipNote.scope_level) == LeadershipScope.project,
            col(LeadershipNote.scope_id) == pid,
        )
    )

    # Design docs (polymorphic links, no FK): drop links to everything this project deletes,
    # then move docs homed here to another place they serve (or delete them).
    doomed: list[tuple[DocLinkEntity, Any]] = [
        (DocLinkEntity.task, task_ids),
        (DocLinkEntity.decision, adr_ids),
        (DocLinkEntity.spec, spec_ids),
        (DocLinkEntity.milestone, mile_ids),
        (DocLinkEntity.retro, retro_ids),
        (DocLinkEntity.component, comp_ids),
        (
            DocLinkEntity.risk,
            select(col(RiskItem.id)).where(
                or_(
                    (col(RiskItem.scope_level) == RiskScope.project)
                    & (col(RiskItem.scope_id) == pid),
                    (col(RiskItem.scope_level) == RiskScope.task)
                    & col(RiskItem.scope_id).in_(task_ids),
                )
            ),
        ),
        (
            DocLinkEntity.outcome,
            select(col(Outcome.id)).where(
                col(Outcome.scope_level) == "project", col(Outcome.scope_id) == pid
            ),
        ),
    ]
    doomed.append((DocLinkEntity.feature, feature_ids))
    for entity_type, ids_query in doomed:
        ids = [i for i in (await session.execute(ids_query)).scalars().all() if i is not None]
        await design_docs.drop_links_to(session, entity_type, ids)
    await design_docs.drop_links_to(session, DocLinkEntity.project, [pid])
    await design_docs.release_docs_homed_at(session, DocScope.project, [pid])
    task_list = [t for t in (await session.execute(task_ids)).scalars().all() if t is not None]
    await design_docs.release_docs_homed_at(session, DocScope.task, task_list)

    # 2) Delete grandchildren → children → the project row, each before what it references.
    stmts = [
        # architecture sub-tables
        delete(ADRComment).where(col(ADRComment.adr_id).in_(adr_ids)),
        delete(ADRStakeholder).where(col(ADRStakeholder.adr_id).in_(adr_ids)),
        # (by component too: another project's decision may name one of these)
        delete(ADRComponentLink).where(
            or_(
                col(ADRComponentLink.adr_id).in_(adr_ids),
                col(ADRComponentLink.component_id).in_(comp_ids),
            )
        ),
        delete(ADRFitnessFunction).where(
            or_(
                col(ADRFitnessFunction.adr_id).in_(adr_ids),
                col(ADRFitnessFunction.source_component_id).in_(comp_ids),
                col(ADRFitnessFunction.target_component_id).in_(comp_ids),
            )
        ),
        delete(ComponentLink).where(
            or_(
                col(ComponentLink.source_id).in_(comp_ids),
                col(ComponentLink.target_id).in_(comp_ids),
            )
        ),
        delete(ComponentCodeBinding).where(col(ComponentCodeBinding.component_id).in_(comp_ids)),
        # governance sub-tables: a criterion's history, the criteria, then the stories they
        # belong to (C3)
        delete(CriterionEvent).where(col(CriterionEvent.criterion_id).in_(criterion_ids)),
        delete(SpecCriterion).where(col(SpecCriterion.spec_id).in_(spec_ids)),
        delete(SpecStory).where(col(SpecStory.spec_id).in_(spec_ids)),
        delete(RetrospectiveComment).where(
            col(RetrospectiveComment.retrospective_id).in_(retro_ids)
        ),
        delete(ProposalItem).where(col(ProposalItem.proposal_id).in_(prop_ids)),
        delete(DraftDependency).where(col(DraftDependency.plan_id).in_(plan_ids)),
        delete(DraftTask).where(col(DraftTask.plan_id).in_(plan_ids)),
        # the project's own board workflow (override): its stage policies and columns first
        delete(StagePolicy).where(
            col(StagePolicy.owner_type) == "workflow", col(StagePolicy.owner_id).in_(workflow_ids)
        ),
        # a mirrored project's policies belong to its tracker bindings (deleted below)
        delete(StagePolicy).where(
            col(StagePolicy.owner_type) == "binding",
            col(StagePolicy.owner_id).in_(
                select(col(TrackerBinding.id)).where(
                    col(TrackerBinding.target_type) == "project",
                    col(TrackerBinding.target_id) == pid,
                )
            ),
        ),
        delete(DeliveryRule).where(
            col(DeliveryRule.scope_level) == "project", col(DeliveryRule.scope_id) == pid
        ),
        # outbound notifications: the project's webhooks and whatever it queued
        delete(OutboundWebhook).where(
            col(OutboundWebhook.scope_level) == "project", col(OutboundWebhook.scope_id) == pid
        ),
        delete(OutboxMessage).where(col(OutboxMessage.project_id) == pid),
        delete(WorkflowStatus).where(col(WorkflowStatus.workflow_id).in_(workflow_ids)),
        delete(Workflow).where(col(Workflow.project_id) == pid),
        # agent work: gates (→ claims, artifacts) → artifacts (→ claims) → claims, the event
        # log, and the task ↔ component links
        delete(Gate).where(or_(col(Gate.project_id) == pid, col(Gate.task_id).in_(task_ids))),
        delete(TaskArtifact).where(col(TaskArtifact.task_id).in_(task_ids)),
        delete(WorkClaim).where(col(WorkClaim.task_id).in_(task_ids)),
        delete(WorkEvent).where(
            or_(col(WorkEvent.project_id) == pid, col(WorkEvent.task_id).in_(task_ids))
        ),
        delete(TaskComponentLink).where(
            or_(
                col(TaskComponentLink.task_id).in_(task_ids),
                col(TaskComponentLink.component_id).in_(comp_ids),
            )
        ),
        # task-derived rows
        delete(TaskStatusHistory).where(col(TaskStatusHistory.task_id).in_(task_ids)),
        delete(TaskSprintHistory).where(col(TaskSprintHistory.task_id).in_(task_ids)),
        delete(Dependency).where(
            or_(
                col(Dependency.predecessor_id).in_(task_ids),
                col(Dependency.successor_id).in_(task_ids),
            )
        ),
        delete(Blocker).where(col(Blocker.task_id).in_(task_ids)),
        delete(Allocation).where(
            or_(col(Allocation.project_id) == pid, col(Allocation.task_id).in_(task_ids))
        ),
        # polymorphic (scope_level/scope_id) rows for this project + its tasks
        delete(RiskItem).where(
            or_(
                (col(RiskItem.scope_level) == RiskScope.project)
                & (col(RiskItem.scope_id) == pid),
                (col(RiskItem.scope_level) == RiskScope.task)
                & col(RiskItem.scope_id).in_(task_ids),
            )
        ),
        # the feature lifecycle: each feature's history and profile, then the features (they
        # name the project's outcomes, deleted next)
        delete(FeatureStageEvent).where(col(FeatureStageEvent.feature_id).in_(feature_ids)),
        delete(DevProfile).where(
            col(DevProfile.scope_level) == DevProfileScope.feature.value,
            col(DevProfile.scope_id).in_(feature_ids),
        ),
        delete(ProductFeature).where(col(ProductFeature.project_id) == pid),
        delete(Outcome).where(
            col(Outcome.scope_level) == "project", col(Outcome.scope_id) == pid
        ),
        # the learning suite's rows: the repository map, and the profiles of the project and
        # its tasks (docs/LEARNING_SUITE.md §9.4)
        delete(ProjectRepository).where(col(ProjectRepository.project_id) == pid),
        delete(DevProfile).where(
            or_(
                (col(DevProfile.scope_level) == DevProfileScope.project.value)
                & (col(DevProfile.scope_id) == pid),
                (col(DevProfile.scope_level) == DevProfileScope.task.value)
                & col(DevProfile.scope_id).in_(task_ids),
            )
        ),
        delete(Proposal).where(
            col(Proposal.scope_level) == ProposalScope.project, col(Proposal.scope_id) == pid
        ),
        # project-direct children
        delete(RiskMitigation).where(col(RiskMitigation.project_id) == pid),
        delete(RiskSnapshot).where(col(RiskSnapshot.project_id) == pid),
        delete(Baseline).where(col(Baseline.project_id) == pid),
        delete(Milestone).where(col(Milestone.project_id) == pid),
        delete(Holiday).where(col(Holiday.project_id) == pid),
        delete(DriftEvent).where(col(DriftEvent.project_id) == pid),
        delete(DriftSuppression).where(col(DriftSuppression.project_id) == pid),
        delete(DriftScan).where(col(DriftScan.project_id) == pid),
        delete(ActivityEvent).where(col(ActivityEvent.project_id) == pid),
        delete(Spec).where(col(Spec.project_id) == pid),
        delete(Retrospective).where(col(Retrospective.project_id) == pid),
        delete(DraftPlan).where(col(DraftPlan.project_id) == pid),
        delete(Task).where(col(Task.project_id) == pid),
        delete(ArchitectureDecision).where(col(ArchitectureDecision.project_id) == pid),
        delete(ArchitectureComponent).where(col(ArchitectureComponent.project_id) == pid),
        # idempotency/hygiene mappings (polymorphic, not FK-enforced) — clear so a re-created
        # project/key doesn't collide with stale external refs.
        delete(ExternalRef).where(
            or_(
                (col(ExternalRef.entity_type) == "project") & (col(ExternalRef.entity_id) == pid),
                (col(ExternalRef.entity_type) == "task") & col(ExternalRef.entity_id).in_(task_ids),
                (col(ExternalRef.entity_type) == "adr")
                & col(ExternalRef.entity_id).in_(adr_ids),
                (col(ExternalRef.entity_type) == "component")
                & col(ExternalRef.entity_id).in_(comp_ids),
                (col(ExternalRef.entity_type) == "milestone")
                & col(ExternalRef.entity_id).in_(mile_ids),
            )
        ),
        # The project's tracker bindings (and links into it) go with it.
        delete(TrackerBinding).where(
            col(TrackerBinding.target_type) == "project", col(TrackerBinding.target_id) == pid
        ),
    ]
    for stmt in stmts:
        await session.execute(stmt)

    project = await session.get(Project, pid)
    if project is not None:
        await session.delete(project)


async def delete_feature_cascade(session: AsyncSession, feature_id: int) -> None:
    """Delete one feature and what only it holds (docs/LEARNING_SUITE.md §9.4): its stage
    events, its profile and its document links; the specs, plans and decisions that name it
    forget it. Documents are homed at projects, initiatives and tasks, never at a feature, so
    none needs re-homing. The caller commits."""
    for model in (Spec, DraftPlan, ArchitectureDecision):
        await session.execute(
            update(model).where(col(model.feature_id) == feature_id).values(feature_id=None)
        )
    await session.execute(
        delete(FeatureStageEvent).where(col(FeatureStageEvent.feature_id) == feature_id)
    )
    await session.execute(
        delete(DevProfile).where(
            col(DevProfile.scope_level) == DevProfileScope.feature.value,
            col(DevProfile.scope_id) == feature_id,
        )
    )
    await design_docs.drop_links_to(session, DocLinkEntity.feature, [feature_id])
    await client_refs.forget(session, ClientRefEntity.feature, [feature_id])
    await session.execute(delete(ProductFeature).where(col(ProductFeature.id) == feature_id))


async def delete_scenarios(session: AsyncSession, scenario_ids: list[int]) -> None:
    """Delete scenarios and their rows; the caller commits. A scenario's dependencies and
    allocations name its tasks, and its tasks name their parents, so those go first; a row of
    another scenario naming one of these tasks lets go of it."""
    if not scenario_ids:
        return
    owned = col(ScenarioTask.scenario_id).in_(scenario_ids)
    # A subquery, never a list: there may be more tasks than PostgreSQL takes parameters.
    task_ids = select(col(ScenarioTask.id)).where(owned)
    await session.execute(
        delete(ScenarioDependency).where(
            or_(col(ScenarioDependency.predecessor_id).in_(task_ids),
                col(ScenarioDependency.successor_id).in_(task_ids))
        )
    )
    await session.execute(
        update(ScenarioAllocation)
        .where(col(ScenarioAllocation.task_id).in_(task_ids))
        .values(task_id=None)
    )
    for model in (
        ScenarioAllocation,
        ScenarioDependency,
        ScenarioMilestone,
        ScenarioAvailability,
        ScenarioProject,
    ):
        await session.execute(delete(model).where(col(model.scenario_id).in_(scenario_ids)))
    await session.execute(update(ScenarioTask).where(owned).values(parent_id=None))
    await detach_children(session, ScenarioTask, task_ids)
    await session.execute(delete(ScenarioTask).where(owned))
    await session.execute(delete(Scenario).where(col(Scenario.id).in_(scenario_ids)))


async def delete_engineer_cascade(session: AsyncSession, engineer: Engineer) -> None:
    """Delete an engineer; the caller commits. A row that may be without them stays and forgets
    them (their task is unassigned, their project has no owner); one that cannot goes with them
    (an allocation, time off, a seat, a tracker account)."""
    assert engineer.id is not None
    # What they wrote still says who wrote it.
    for comment in (ADRComment, RetrospectiveComment):
        await session.execute(
            update(comment)
            .where(col(comment.engineer_id) == engineer.id, col(comment.author_name).is_(None))
            .values(author_name=engineer.name)
        )
    # A scenario may have given a copy of their allocation or time off to somebody else: the
    # live row goes, so that copy is marked removed with it.
    allocations = select(col(Allocation.id)).where(col(Allocation.engineer_id) == engineer.id)
    await drop_scenario_copies(session, Allocation, allocations)
    time_off = select(col(EngineerAvailability.id)).where(
        col(EngineerAvailability.engineer_id) == engineer.id
    )
    await drop_scenario_copies(session, EngineerAvailability, time_off)
    # Every foreign key to an engineer, children first.
    for table in reversed(SQLModel.metadata.sorted_tables):
        for fk in table.foreign_keys:
            if fk.column.table.name != Engineer.__tablename__:
                continue
            named = fk.parent == engineer.id
            if fk.parent.nullable:
                await session.execute(
                    update(table).where(named).values({fk.parent.name: None})
                )
            else:
                await session.execute(delete(table).where(named))
    # And they are named by no board column any more (ids held as JSON, no foreign key).
    await policy_store.forget_engineer(session, engineer.id)
    await session.delete(engineer)
