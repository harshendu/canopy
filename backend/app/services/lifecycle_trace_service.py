"""A feature's traceability, database side (docs/LEARNING_SUITE.md §8): gather what the pure
`lifecycle_trace` reads — the feature's specs, stories, criteria, tasks and pull requests
(`lifecycle_service.load_many`), the reviews and QA reports on its tasks, its decisions as the
decision ledger sees them (`traceability_service`) and, while the learning suite is connected
and the knowledge index's gates are on, the decision checks the caller may see
(`knowledge_index.list_entries`, its visibility worked out on this read)."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.models.base import ArtifactKind, KnowledgeKind
from app.models.lifecycle import ProductFeature
from app.models.user import User
from app.models.work import TaskArtifact
from app.services import (
    flow,
    knowledge_index,
    learning_suite,
    lifecycle_service,
    lifecycle_trace,
    traceability,
    traceability_service,
)
from app.services.features import feature_enabled
from app.services.work_brief import sanitize
from app.services.workflow import category_of_task

# The gates the knowledge index's routes sit behind: the trace shows decision checks only
# where `list_knowledge` would.
CHECK_GATES = ("integrations.learning_suite", "governance.docs")


def _value(raw: Any) -> str:
    return str(getattr(raw, "value", raw) or "")


def _strings(raw: Any) -> list[str]:
    return [str(x) for x in raw if isinstance(x, str | int)] if isinstance(raw, list) else []


def _cases(raw: Any) -> list[lifecycle_trace.TraceCase]:
    out: list[lifecycle_trace.TraceCase] = []
    for case in raw if isinstance(raw, list) else []:
        if not isinstance(case, dict):
            continue
        cid = case.get("criterion_id")
        out.append(lifecycle_trace.TraceCase(
            ref=str(case["ref"]) if case.get("ref") else None,
            criterion_ref=str(case["criterion_ref"]) if case.get("criterion_ref") else None,
            criterion_id=int(cid) if isinstance(cid, int) else None,
            result=str(case.get("result") or "pass"),
        ))
    return out


async def _checks(
    session: AsyncSession, user: User, impersonator: User | None, project_id: int
) -> dict[int, list[dict[str, Any]]] | None:
    """The decision checks the caller may see, by decision; None when they are not shown."""
    if not await learning_suite.is_connected(session):
        return None
    for gate in CHECK_GATES:
        if not await feature_enabled(session, gate):
            return None
    out: dict[int, list[dict[str, Any]]] = {}
    for shown in await knowledge_index.list_entries(
            session, user, impersonator, project_id=project_id,
            kind=KnowledgeKind.decision_check.value):
        if shown.adr_id is None:
            continue
        entry = shown.entry
        out.setdefault(shown.adr_id, []).append({
            "id": entry.id, "ref": sanitize(entry.ref), "title": sanitize(entry.title),
            "level": entry.level, "shown_state": shown.shown_state,
            "home_url": entry.home_url, "personal": shown.personal,
        })
    return out


async def trace_for(
    session: AsyncSession, feature: ProductFeature, user: User, impersonator: User | None
) -> dict[str, Any]:
    """The feature's trace, as `GET /lifecycle/features/{ref}/traceability` answers it."""
    loaded = (await lifecycle_service.load_many(session, [feature], with_profiles=False))[0]
    connected = await learning_suite.is_connected(session)
    task_ids = [int(t.id) for t in loaded.tasks if t.id is not None]
    artifacts = list((await session.execute(
        select(TaskArtifact).where(
            col(TaskArtifact.task_id).in_(task_ids),
            col(TaskArtifact.kind).in_([ArtifactKind.review.value,
                                        ArtifactKind.qa_report.value]))
        .order_by(col(TaskArtifact.id))
    )).scalars().all()) if task_ids else []
    reviews = [lifecycle_trace.TraceReview(
        task_id=a.task_id, artifact_id=int(a.id or 0), kind=a.kind, revision=a.revision,
        verdict=a.verdict, at=a.created_at,
        checked=len(_strings((a.data or {}).get("checked"))),
        citations=[sanitize(c) for c in _strings((a.data or {}).get("citations"))]
        if connected else [],
        cases=_cases((a.data or {}).get("cases")) if a.kind == ArtifactKind.qa_report.value
        else [],
    ) for a in artifacts if a.id is not None]

    specs = [lifecycle_trace.TraceSpec(int(s.id or 0), s.title, _value(s.status))
             for s in loaded.specs]
    stories = [lifecycle_trace.TraceStory(int(st.id or 0), st.spec_id, st.ref, st.title,
                                          st.priority, st.task_id)
               for s in loaded.specs for st in loaded.stories.get(int(s.id or 0), [])]
    criteria = [lifecycle_trace.TraceCriterion(
        id=int(c.id or 0), spec_id=c.spec_id, story_id=c.story_id, ref=c.ref, text=c.text,
        kind=c.kind, status=_value(c.status), evidence_url=c.evidence_url,
        evidence_note=c.evidence_note, case_refs=_strings(c.case_refs),
        verified_at=c.verified_at,
    ) for s in loaded.specs for c in loaded.criteria.get(int(s.id or 0), [])]
    tasks = [lifecycle_trace.TraceTask(int(t.id or 0), t.key, t.name, t.status,
                                       category_of_task(t) == flow.DONE)
             for t in loaded.tasks]
    prs = [lifecycle_trace.TracePr(int(p.task_id or 0), p.repo, p.number, p.url, p.state,
                                   bool(p.merged))
           for rows in loaded.prs.values() for p in rows]

    checks = await _checks(session, user, impersonator, feature.project_id)
    decisions: list[lifecycle_trace.TraceDecision] = []
    if loaded.decisions:
        ctx = await traceability_service.project_context(session, feature.project_id)
        for adr in loaded.decisions:
            facts = await traceability_service.decision_facts(session, adr, ctx)
            decisions.append(lifecycle_trace.TraceDecision(
                summary=traceability.summary(facts),
                fitness=[{"id": f.fitness_id, "kind": f.kind, "source": f.source,
                          "target": f.target, "violated": f.violated} for f in facts.fitness],
                checks=(checks or {}).get(int(adr.id or 0), []),
            ))
    out = lifecycle_trace.trace(lifecycle_trace.TraceInputs(
        specs=specs, stories=stories, criteria=criteria, tasks=tasks, prs=prs,
        reviews=reviews, decisions=decisions, connected=connected,
        checks_shown=checks is not None,
    ))
    return {"feature_id": feature.id, "key": feature.key, "title": feature.title,
            "stage": feature.stage, "state": feature.state, **out}
