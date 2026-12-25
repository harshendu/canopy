"""The traceability ledger, database side: gather what the pure `traceability.py` judges for one
decision — the tasks that implement it or touch its components, those that deliver the stories
of its feature (`lifecycle.FeatureInputs.live_stories`), their PRs and reviews, its
fitness functions and the open drift that concerns it."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.models.architecture import (
    ADRComponentLink,
    ADRFitnessFunction,
    ArchitectureComponent,
    ArchitectureDecision,
    DriftEvent,
    TaskComponentLink,
)
from app.models.base import ArtifactKind, FeatureState, TaskType
from app.models.integration import PullRequest
from app.models.lifecycle import ProductFeature
from app.models.project import Task
from app.models.work import TaskArtifact
from app.services import flow, lifecycle_service, traceability
from app.services.workflow import category_of_task


def _value(raw: Any) -> str:
    return str(raw.value if hasattr(raw, "value") else raw) if raw is not None else ""


# A decision as a review or a citation names it: ADR-0012 as canopy prints it, or the number
# unpadded (ADR-12), as a citation typed by hand has it (docs/LEARNING_SUITE.md §6.3). The whole
# number is read, so ADR-120 is never ADR-12, and it is at most nine digits: a longer one names
# no decision (and is never handed to `int`, which refuses past 4300 digits).
_ADR_REF = re.compile(r"^adr-?\s*0*(\d{1,9})\b")
# An item is at most 300 characters where canopy takes it (`checked`, citations); older rows
# are read up to this much.
_ITEM_READ = 300


def _mentions(items: Any, adr: ArchitectureDecision) -> bool:
    """Does a list — a review's `checked`, an artifact's citations — name this decision (by id,
    or as ADR-0012 or ADR-12)? Whatever a row holds, it answers and never raises."""
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, (str, int)) or isinstance(item, bool):
            continue
        text = str(item)[:_ITEM_READ].strip().lower()
        if text == str(adr.id) or f"#{adr.id}" == text:
            return True
        found = _ADR_REF.match(text)
        if found is not None and int(found.group(1)) == adr.number:
            return True
    return False


def _ids(raw: Any) -> set[int]:
    """The component ids a plan resolved — those a row holds as whole numbers, and no other."""
    found: set[int] = set()
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, int) and not isinstance(item, bool):
            found.add(item)
        elif isinstance(item, str) and item.isdigit() and len(item) <= 18:
            found.add(int(item))
    return found


# The artifacts of the work whose learning-suite citations the ledger reads while connected.
_CITING = (ArtifactKind.plan.value, ArtifactKind.handoff.value, ArtifactKind.review.value,
           ArtifactKind.qa_report.value)


@dataclass
class FeatureWork:
    """The stories of one feature, as its checks count them: their tasks, and how many have no
    task yet."""

    tasks: dict[int, Task] = field(default_factory=dict)
    without_task: int = 0


@dataclass
class ProjectContext:
    """What every decision of one project reads alike — loaded once for the whole ledger."""

    plan_components: dict[int, set[int]]  # task id -> components its plans resolved
    open_drift: list[DriftEvent]
    # The learning suite is connected: the ledger reads the artifacts' citations too. Standalone
    # it reads `checked` alone, so nothing of the suite's shows or counts (§6.3).
    connected: bool = False
    # Feature id -> its stories: the linked work of the decisions made for it.
    features: dict[int, FeatureWork] = field(default_factory=dict)


def feature_work(loaded: Sequence[lifecycle_service.Loaded]) -> dict[int, FeatureWork]:
    """Each feature's stories, an abandoned one's left out (as `decision_ids_for` leaves its
    decisions out of a brief)."""
    out: dict[int, FeatureWork] = {}
    for one in loaded:
        if one.feature.id is None or one.feature.state == FeatureState.abandoned.value:
            continue
        ids = [s.id for s in one.inputs.live_stories if s.has_task]
        tasks = {int(t.id or 0): t for t in one.tasks}
        out[one.feature.id] = FeatureWork(
            tasks={i: tasks[i] for i in ids if i in tasks},
            without_task=sum(1 for s in one.inputs.live_stories if not s.has_task))
    return out


async def _features_deciding(
    session: AsyncSession, project_id: int, adr: ArchitectureDecision | None
) -> list[lifecycle_service.Loaded]:
    """The features the project's decisions were made for (one decision's alone, given it), in a
    fixed number of queries; none with the lifecycle's gate off."""
    if adr is not None and adr.feature_id is None:
        return []
    if not await lifecycle_service.gate_on(session):
        return []
    ids = [adr.feature_id] if adr is not None else sorted({
        int(i) for i in (await session.execute(
            select(ArchitectureDecision.feature_id).where(
                ArchitectureDecision.project_id == project_id,
                col(ArchitectureDecision.feature_id).is_not(None))
        )).scalars().all() if i is not None
    })
    if not ids:
        return []
    features = (await session.execute(
        select(ProductFeature).where(col(ProductFeature.id).in_(ids))
    )).scalars().all()
    return await lifecycle_service.load_many(session, features, with_profiles=False)


async def project_context(
    session: AsyncSession, project_id: int, *, adr: ArchitectureDecision | None = None,
    loaded: Sequence[lifecycle_service.Loaded] | None = None,
) -> ProjectContext:
    """What every decision of the project reads alike. `adr` narrows the features to one
    decision's; `loaded` gives features already read."""
    plan_components: dict[int, set[int]] = {}
    for plan in (await session.execute(
        select(TaskArtifact).join(Task, col(Task.id) == col(TaskArtifact.task_id)).where(
            Task.project_id == project_id, TaskArtifact.kind == ArtifactKind.plan.value)
    )).scalars().all():
        resolved = _ids((plan.data or {}).get("resolved_component_ids"))
        if resolved:
            plan_components.setdefault(plan.task_id, set()).update(resolved)
    open_drift = list((await session.execute(
        select(DriftEvent).where(DriftEvent.project_id == project_id,
                                 DriftEvent.status == "open")
    )).scalars().all())
    from app.services import learning_suite

    return ProjectContext(plan_components=plan_components, open_drift=open_drift,
                          connected=await learning_suite.is_connected(session),
                          features=feature_work(
                              loaded if loaded is not None
                              else await _features_deciding(session, project_id, adr)))


async def decision_facts(
    session: AsyncSession, adr: ArchitectureDecision, ctx: ProjectContext | None = None
) -> traceability.DecisionFacts:
    assert adr.id is not None
    if ctx is None:
        ctx = await project_context(session, adr.project_id, adr=adr)
    comp_ids = sorted({
        int(c) for c in (await session.execute(
            select(ADRComponentLink.component_id).where(ADRComponentLink.adr_id == adr.id)
        )).scalars().all()
    })
    names = {c.id: c.name for c in (await session.execute(
        select(ArchitectureComponent).where(col(ArchitectureComponent.id).in_(comp_ids or [-1]))
    )).scalars().all()}
    implementing = {
        t.id: t for t in (await session.execute(
            select(Task).where(Task.implements_adr_id == adr.id)
        )).scalars().all() if t.id is not None
    }
    governed_ids = set((await session.execute(
        select(TaskComponentLink.task_id).where(
            col(TaskComponentLink.component_id).in_(comp_ids or [-1]))
    )).scalars().all())
    # Plans resolve the components their paths touch: work there is governed too.
    governed_ids |= {task_id for task_id, resolved in ctx.plan_components.items()
                     if resolved & set(comp_ids)}
    governed = {
        t.id: t for t in (await session.execute(
            select(Task).where(col(Task.id).in_(sorted(governed_ids) or [-1]))
        )).scalars().all() if t.id is not None and t.type != TaskType.summary
    }
    stories = ctx.features.get(adr.feature_id or -1, FeatureWork())
    tasks = {**stories.tasks, **governed, **implementing}
    task_ids = sorted(tasks)
    prs = (await session.execute(
        select(PullRequest).where(col(PullRequest.task_id).in_(task_ids or [-1]))
    )).scalars().all()
    artifacts = (await session.execute(
        select(TaskArtifact).where(col(TaskArtifact.task_id).in_(task_ids or [-1]),
                                   col(TaskArtifact.kind).in_(_CITING))
        .order_by(col(TaskArtifact.id))
    )).scalars().all()

    def cites(artifact: TaskArtifact) -> bool:
        return ctx.connected and _mentions((artifact.data or {}).get("citations"), adr)

    reviews = [a for a in artifacts if a.kind == ArtifactKind.review.value]
    open_drift = ctx.open_drift
    fitness = (await session.execute(
        select(ADRFitnessFunction).where(ADRFitnessFunction.adr_id == adr.id)
    )).scalars().all()
    broken = {e.rule_key for e in open_drift if e.kind == "fitness_violation"}
    comp_names = {c.id: c.name for c in (await session.execute(
        select(ArchitectureComponent).where(col(ArchitectureComponent.id).in_(
            [f.source_component_id for f in fitness] + [f.target_component_id for f in fitness]
            or [-1]))
    )).scalars().all()}
    drift = [
        traceability.DriftFact(e.id, e.kind, e.summary) for e in open_drift
        if e.id is not None and (
            (e.kind == "unimplemented_adr" and e.rule_key == f"adr_unimplemented:{adr.number}")
            or (e.kind not in ("fitness_violation", "unimplemented_adr")
                and set(e.affected_component_ids or []) & set(comp_ids))
        )
    ]
    return traceability.DecisionFacts(
        adr_id=adr.id, number=adr.number, title=adr.title, status=_value(adr.status),
        reversibility=_value(adr.reversibility) or None,
        components=[names[c] for c in comp_ids if c in names],
        tasks=[traceability.TaskFact(
            t.id, t.key, t.name, t.status, category_of_task(t) == flow.DONE,
            implements=t.id in implementing, governed=t.id in governed,
            feature=t.id in stories.tasks)
            for t in sorted(tasks.values(), key=lambda t: t.id or 0) if t.id is not None],
        stories_without_task=stories.without_task,
        prs=[traceability.PrFact(p.task_id, p.repo, p.number, p.url, p.state, bool(p.merged),
                                 p.checks_state, p.review_decision) for p in prs],
        reviews=[traceability.ReviewFact(
            r.task_id, r.id, r.verdict, _mentions((r.data or {}).get("checked"), adr) or cites(r))
            for r in reviews if r.id is not None],
        citations=[traceability.CitationFact(a.task_id, a.id, a.kind)
                   for a in artifacts if a.id is not None and cites(a)],
        fitness=[traceability.FitnessFact(
            f.id, f.kind, comp_names.get(f.source_component_id, "?"),
            comp_names.get(f.target_component_id, "?"), f.description,
            violated=f"fitness:{f.id}" in broken) for f in fitness if f.id is not None],
        drift=drift,
    )
