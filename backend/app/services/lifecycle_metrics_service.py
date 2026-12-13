"""The feature lifecycle's measures, database side (docs/LEARNING_SUITE.md §8): gather what the
pure `lifecycle_metrics` computes for a project, an initiative or a team — their features, the
features' moves, their documents' approvals and the gates, reviews and QA reports on their
tasks. Team-level only: nothing gathered here names a person in the answer."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.models.base import ArtifactKind, utcnow
from app.models.gate import Gate
from app.models.lifecycle import FeatureStageEvent, ProductFeature
from app.models.work import TaskArtifact
from app.services import agent_flow_service, lifecycle, lifecycle_metrics, lifecycle_service

# The lifecycle stage a document approval belongs to: the first stage reading its kind's
# document stage (a build document's approval is the build's).
_STAGE_OF_DOC: dict[str, str] = {}
for _stage, _doc_stage in lifecycle.DOC_STAGE.items():
    _STAGE_OF_DOC.setdefault(_doc_stage, _stage)


async def inputs_for(
    session: AsyncSession, project_ids: list[int]
) -> lifecycle_metrics.MetricsInputs:
    """Everything the measures read for the features of these projects."""
    if not project_ids:
        return lifecycle_metrics.MetricsInputs()
    features = list((await session.execute(
        select(ProductFeature).where(col(ProductFeature.project_id).in_(project_ids))
        .order_by(col(ProductFeature.id))
    )).scalars().all())
    if not features:
        return lifecycle_metrics.MetricsInputs()
    loaded = await lifecycle_service.load_many(session, features, with_profiles=False)
    now = utcnow()
    nows: list[lifecycle_metrics.FeatureNow] = []
    approvals: list[lifecycle_metrics.Approval] = []
    seen_docs: set[int] = set()
    task_ids: set[int] = set()
    for item in loaded:
        pending = lifecycle.waits(item.inputs)
        nows.append(lifecycle_metrics.FeatureNow(
            id=int(item.feature.id or 0), stage=item.feature.stage, state=item.feature.state,
            created_at=item.feature.created_at,
            waiting_hours=((now - pending[0].since).total_seconds() / 3600) if pending else None,
        ))
        stages = {d.id: d.stage for d in item.inputs.docs}
        for doc in item.docs:
            if doc.id is None or doc.id in seen_docs or doc.review_requested_at is None:
                continue
            seen_docs.add(doc.id)
            approvals.append(lifecycle_metrics.Approval(
                kind="doc_approval", stage=_STAGE_OF_DOC.get(stages.get(doc.id, "")),
                asked_at=doc.review_requested_at, answered_at=doc.approved_at,
            ))
        task_ids.update(int(t.id) for t in item.tasks if t.id is not None)
    fids = [int(f.id) for f in features if f.id is not None]
    events = (await session.execute(
        select(FeatureStageEvent).where(col(FeatureStageEvent.feature_id).in_(fids))
        .order_by(col(FeatureStageEvent.at), col(FeatureStageEvent.id))
    )).scalars().all()
    moves = [lifecycle_metrics.MetricMove(
        feature_id=e.feature_id, at=e.at, move=e.move, from_stage=e.from_stage,
        to_stage=e.to_stage, from_state=e.from_state, to_state=e.to_state,
        waived=[w for w in (e.waived or []) if isinstance(w, dict)],
    ) for e in events]
    verdicts: list[lifecycle_metrics.StoryVerdict] = []
    if task_ids:
        for gate in (await session.execute(
            select(Gate).where(col(Gate.task_id).in_(sorted(task_ids)))
        )).scalars().all():
            approvals.append(lifecycle_metrics.Approval(
                kind=str(gate.kind), stage=None, asked_at=gate.created_at,
                answered_at=gate.decided_at,
            ))
        for artifact in (await session.execute(
            select(TaskArtifact).where(
                col(TaskArtifact.task_id).in_(sorted(task_ids)),
                col(TaskArtifact.kind).in_([ArtifactKind.review.value,
                                            ArtifactKind.qa_report.value]))
        )).scalars().all():
            verdicts.append(lifecycle_metrics.StoryVerdict(
                task_id=artifact.task_id, kind=artifact.kind, verdict=artifact.verdict,
                at=artifact.created_at,
            ))
    return lifecycle_metrics.MetricsInputs(
        features=nows, moves=moves, approvals=approvals, verdicts=verdicts,
        story_task_ids=sorted(task_ids),
    )


async def metrics_for(
    session: AsyncSession, scope: str, scope_id: int, weeks: int
) -> dict[str, Any]:
    """The measures of a project's, an initiative's or a team's features."""
    project_ids = await agent_flow_service.scope_project_ids(session, scope, scope_id)
    inputs = await inputs_for(session, project_ids)
    out = lifecycle_metrics.compute(inputs, utcnow(), weeks)
    return {"scope": scope, "scope_id": scope_id, "project_ids": project_ids, **out}
