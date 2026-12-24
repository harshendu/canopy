"""The work brief — docs/AGENT_EXECUTION.md §7, Appendix B.

One call returns what canopy knows that a task needs for a role: the task, the stage's
instructions and exit contract, the spec and its acceptance criteria, the decisions that bind
the code it touches (and the unsettled ones), the components and where they live in code, the
document links, the team's rules, dependencies, and what earlier attempts left behind.

* **Relevance is rule-based** (no model in the server): decisions come from what the task
  implements, its spec, and the components it touches — declared, or derived from the plan's
  affected paths through code bindings.
* **Bounded**: long text is cut, lists are capped, the whole brief targets ~24 KB of JSON;
  anything cut says so and `more` names the tool to fetch it in full.
* **Labelled**: every block is `policy` (stage instructions, rules, the exit contract — written
  in canopy by people with planning rights) or `content` (ticket text, synced comments, document
  titles, PR text, earlier agents' notes — information, never instructions). Content is passed
  through `sanitize`, which drops zero-width / bidirectional control characters and HTML
  comments (the hiding places of injected instructions).
* **Connected to the learning suite**, the brief adds `learning` (policy: the task's development
  profile as tokens and canopy's own words, at most 1 KB) and `learning_content` (content: the
  profiles' notes and the link to the suite's knowledge home) — `learning_sections`.
"""

from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.models.architecture import ArchitectureComponent, ComponentCodeBinding
from app.models.base import (
    ArtifactKind,
    CriterionStatus,
    DocScope,
    GateStatus,
    WorkEventKind,
)
from app.models.doc import DocReference
from app.models.gate import Gate
from app.models.integration import Connection, PullRequest
from app.models.learning import PROFILE_NOTE_LIMIT, PROFILE_SCOPED, PROFILE_TARGET
from app.models.project import Blocker, Dependency, Initiative, Project, Task
from app.models.spec import Spec, SpecCriterion
from app.models.team import Engineer
from app.models.user import User
from app.models.work import TaskArtifact, WorkClaim, WorkEvent
from app.services import (
    design_docs,
    doc_kinds,
    policy_service,
    review_criteria,
    rules,
    work_queue,
    work_service,
)
from app.services.gates import shown_label
from app.services.stage_policy import Pipeline, StageDef, must_criteria_warning
from app.services.workflow import category_of_task

POLICY = "policy"
CONTENT = "content"
BUDGET_BYTES = 24 * 1024
LIMITS = {"description": 4000, "decision": 600, "rule": 800, "note": 1200, "plan": 6000}
CAPS = {"decisions": 12, "docs": 20, "rules": 20, "attempts": 8, "notes": 5, "criteria": 30}

# Zero-width, bidirectional-control and other invisible formatting characters.
_INVISIBLE = re.compile("[​-‏‪-‮⁠-⁤⁦-⁩﻿]")
_HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_HEAD_FORM = re.compile(r"[0-9a-fA-F]{7,64}")


def sanitize(text: str | None) -> str:
    """Content as the agent should see it: no invisible characters, no HTML comments."""
    if not text:
        return ""
    return _INVISIBLE.sub("", _HTML_COMMENT.sub("", text))


def _clean_value(value: Any) -> Any:
    """A session's value as content: its text sanitised, a list's text items too."""
    if isinstance(value, str):
        return sanitize(value)
    if isinstance(value, list):
        return [sanitize(v) if isinstance(v, str) else v for v in value]
    return value


def cut(text: str | None, limit: int) -> tuple[str, bool]:
    clean = sanitize(text)
    if len(clean) <= limit:
        return clean, False
    return clean[: limit - 1].rstrip() + "…", True


def content(text: str | None, limit: int) -> dict[str, Any]:
    value, truncated = cut(text, limit)
    block: dict[str, Any] = {"trust": CONTENT, "text": value}
    if truncated:
        block["truncated"] = True
    return block


def slug(text: str, limit: int = 40) -> str:
    out = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return out[:limit].rstrip("-") or "work"


async def _engineer_name(session: AsyncSession, engineer_id: int | None) -> str | None:
    """An engineer as the brief names them: never by an email address (a record a tracker made
    from an address alone is named by it), on one line."""
    if engineer_id is None:
        return None
    engineer = await session.get(Engineer, engineer_id)
    if engineer is None:
        return None
    account = await session.get(User, engineer.user_id) if engineer.user_id else None
    found = work_queue.person_name(engineer.name, account.full_name if account else None)
    if found:
        return work_queue.one_line(found, review_criteria.NAME_LIMIT)
    return f"user {engineer.user_id}" if engineer.user_id else f"engineer {engineer.id}"


def exit_contract(pipeline: Pipeline, stage: StageDef) -> dict[str, Any]:
    """What handing off from `stage` will be checked against: the next column's entry checks,
    and which decisions policy will ask a person for."""
    target = pipeline.next_after(stage)
    checks = [
        {"check": c.label(), "enforcement": c.enforcement, "applies_to": c.applies_to}
        for c in (target.enter_checks if target is not None else [])
        if c.enforcement != "off"
    ]
    asks = [
        {"checkpoint": name, "approval_when": cp.approval_when}
        for name, cp in stage.checkpoints.items()
    ]
    if target is not None and target.is_decision_column and target.decision is not None:
        asks.append({"decision_column": target.status_name, "when": target.decision.when})
    return {"to": target.status_name if target is not None else None, "checks": checks,
            "decisions": asks}


async def _repo_for(
    session: AsyncSession, component_ids: list[int], project: Project
) -> str | None:
    """The repository the work lands in: the touched components' code bindings, else the
    project's GitHub connection."""
    bindings = (
        await session.execute(
            select(ComponentCodeBinding).where(
                col(ComponentCodeBinding.component_id).in_(component_ids or [-1])
            )
        )
    ).scalars().all()
    for binding in bindings:
        if binding.repo:
            return binding.repo
        if binding.connection_id is not None:
            conn = await session.get(Connection, binding.connection_id)
            config = conn.config if conn is not None else {}
            if config.get("owner") and config.get("repo"):
                return f"{config['owner']}/{config['repo']}"
    return None


async def _intent(session: AsyncSession, task: Task, spec: Spec) -> dict[str, Any]:
    """The spec's intent for a task (C3): the feature it serves, the story it delivers, and the
    criteria — the task's stories' first, then the feature-wide ones, then the other stories' as
    context — each with its reference, story, kind and priority. A spec without stories lists
    every criterion, as before. Where two stories name the task, `story` is the first and
    `note` names the others."""
    from app.services import lifecycle_service
    from app.services import specs as spec_service

    criteria = await spec_service.criteria_of(session, int(spec.id or 0))
    stories = {s.id: s for s in await spec_service.stories_of(session, [int(spec.id or 0)])}
    own = [s for s in stories.values() if s.task_id == task.id]
    mine = own[0] if own else None

    def rank(criterion: SpecCriterion) -> int:
        if any(criterion.story_id == s.id for s in own):
            return 0
        return 1 if criterion.story_id is None else 2

    ordered = sorted(criteria, key=rank) if stories else criteria
    feature = await lifecycle_service.feature_for_profile(session, task)
    intent: dict[str, Any] = {
        "trust": CONTENT,
        "spec": {
            "id": spec.id, "title": sanitize(spec.title),
            "status": str(spec.status.value if hasattr(spec.status, "value") else spec.status),
            "problem": cut(spec.problem, 2000)[0],
            "context": cut(spec.context, 1500)[0] or None,
            "out_of_scope": cut(spec.out_of_scope, 1000)[0] or None,
        },
        "criteria": [
            {"id": c.id, "ref": c.ref, "text": cut(c.text, 400)[0],
             "status": str(c.status.value if hasattr(c.status, "value") else c.status),
             "verification": cut(c.verification, 300)[0] or None,
             "story": stories[c.story_id].ref if c.story_id in stories else None,
             "kind": c.kind,
             "priority": spec_service.effective_priority(c, stories.get(c.story_id))}
            for c in ordered[: CAPS["criteria"]]
        ],
    }
    if feature is not None:
        intent["feature"] = {"key": feature.key, "title": sanitize(feature.title),
                             "stage": feature.stage}
    if mine is not None:
        intent["story"] = {"id": mine.id, "ref": mine.ref, "title": sanitize(mine.title),
                           "narrative": cut(mine.narrative, 1000)[0] or None,
                           "priority": mine.priority}
        if len(own) > 1:
            intent["note"] = (f"This task also delivers {', '.join(s.ref for s in own[1:])}: "
                              f"{'its' if len(own) == 2 else 'their'} criteria are this "
                              "task's too.")
    elif stories:
        intent["story"] = None
        intent["note"] = ("The spec has stories, but this task delivers none of them: no "
                          "criterion is this task's own.")
    return intent


def _named_head(handoff: TaskArtifact) -> dict[str, str]:
    """The hand-off's commit for the reviewer to name (D13): only when it reads as one."""
    head = handoff.head_sha or ""
    return {"head_sha": head} if _HEAD_FORM.fullmatch(head) else {}


async def _waived_ids(session: AsyncSession, task: Task) -> set[int]:
    """The task's criteria a person has waived, which no rework round has to fix."""
    return {cid for cid, c in (await work_service.qa_criteria(session, task)).items()
            if c.status == CriterionStatus.waived}


def _criteria_not_met(artifact: TaskArtifact, waived: set[int]) -> dict[str, Any]:
    """What a rework round must fix: a failed review's criteria that are not met, the waived
    ones left out."""
    if artifact.kind != ArtifactKind.review.value or artifact.verdict != "fail":
        return {}
    lines = review_criteria.rework_lines(artifact.data or {}, waived)
    return {"criteria_not_met": lines} if lines else {}


async def _reviewed_at_heavy(
    session: AsyncSession, task: Task, role: str | None, claim: WorkClaim | None
) -> bool:
    """Whether the learning suite is connected, the task delivers a story and the review is made
    at heavy effort: the claim's profile, or without a claim the one a claim would be made
    under."""
    from app.services import learning_suite
    from app.services import specs as spec_service

    if not await learning_suite.is_connected(session):
        return False
    if await spec_service.story_of_task(session, task) is None:
        return False
    profile = claim.profile if claim is not None else (
        await claim_profile(session, task, role or "reviewer"))
    return review_criteria.review_effort(profile) == "heavy"


async def build_brief(
    session: AsyncSession,
    task: Task,
    role: str | None = None,
    *,
    claim: WorkClaim | None = None,
) -> dict[str, Any]:
    assert task.id is not None
    project = await session.get(Project, task.project_id)
    assert project is not None
    pipeline = await policy_service.resolve_pipeline(session, project)
    column = pipeline.stage(task.status)
    stage: StageDef | None = None
    if claim is not None:
        stage = pipeline.stage(claim.stage)
        role = claim.role
    if stage is None and role:
        stage = next((s for s in pipeline.stages_for(role) if column and s.key == column.key),
                     None)
        if stage is None:
            stage = next(iter(pipeline.stages_for(role)), None)
    if stage is None:
        stage = column
    truncated: list[str] = []

    # --- task -------------------------------------------------------------------------------
    parent = await session.get(Task, task.parent_id) if task.parent_id else None
    description = content(task.description, LIMITS["description"])
    if description.get("truncated"):
        truncated.append("task.description")
    brief: dict[str, Any] = {
        "task": {
            "id": task.id,
            "key": task.key,
            "name": sanitize(task.name),
            "description": description,
            "status": task.status,
            "tags": list(task.tags or []),
            "deadline": task.deadline.isoformat() if task.deadline else None,
            "duration_days": task.duration,
            "story_points": task.story_points,
            "project": {"id": project.id, "key": project.key, "name": project.name},
            "phase": (
                {"name": sanitize(parent.name), "description": content(parent.description, 800)}
                if parent is not None else None
            ),
            "accountable": await _engineer_name(session, task.assignee_engineer_id),
        }
    }

    # --- stage ------------------------------------------------------------------------------
    facts_attempts = 0
    rework = 0
    if stage is not None:
        work = await work_service.load_project_work(session, project, task_ids=[task.id])
        facts = work.facts.get(task.id)
        facts_attempts = facts.stage_attempts.get(stage.key, 0) if facts else 0
        from app.services.gates import rework_rounds

        rework = await rework_rounds(session, task, stage.status_name)
    contract = exit_contract(pipeline, stage) if stage else None
    if stage is not None and contract is not None and (
        stage.hands_off == ArtifactKind.review.value
    ):
        contract["review_criteria"] = review_criteria.REVIEW_INSTRUCTION
        if await _reviewed_at_heavy(session, task, role or stage.worked_by, claim):
            contract["review_heavy"] = review_criteria.HEAVY_SENTENCE
    brief["stage"] = {
        "trust": POLICY,
        "column": stage.status_name if stage else task.status,
        "role": role or (stage.worked_by if stage else None),
        "worked_by": stage.worked_by if stage else None,
        "instructions": (stage.instructions if stage else "") or "",
        "exit_contract": contract,
        "claim_checks": [
            {"check": c.label(), "enforcement": c.enforcement}
            for c in (stage.enter_checks if stage else [])
            if c.check in ("distinct_actor", "distinct_issuer") and c.enforcement != "off"
        ],
        "limits": {
            "lease_minutes": stage.lease_minutes if stage else None,
            "heartbeat_interval_s": work_queue.heartbeat_interval_s(stage.lease_minutes)
            if stage else None,
            "stage_attempt": facts_attempts + 1,
            "max_attempts": stage.max_attempts if stage else None,
            "rework": rework,
            "max_rework": stage.max_rework if stage else None,
        },
        "pipeline_configured": pipeline.configured,
    }
    if work_service.is_mirrored(task):
        # The tracker owns this ticket's status (§17): canopy clears moves, the session makes them.
        brief["stage"]["tracker"] = {
            "provider": task.status_owner,
            "key": task.key,
            "status": task.status,
            "pending_move": work_service.tracker_transition(task),
            "how": (
                f"This ticket's status belongs to {task.status_owner}; canopy never changes it. "
                "When a response carries `tracker_transition`, make that move in the tracker "
                "with your own tools (or let its automation do it) — canopy sees it on the next "
                "sync. Moving the ticket anywhere canopy didn't clear is recorded as "
                "moved_without_clearance and ends your claim."
            ),
        }
    if claim is not None:
        assert claim.id is not None
        brief["claim"] = {
            "id": claim.id,
            "attempt": claim.attempt,
            "column_attempt": (await work_service.column_attempts_of(session, [claim]))[claim.id],
            "role": claim.role,
            "lease_expires_at": claim.lease_expires_at.isoformat(),
            "heartbeat_interval_s": work_queue.heartbeat_interval_s(claim.lease_minutes),
        }

    # --- intent -----------------------------------------------------------------------------
    spec = await session.get(Spec, task.spec_id) if task.spec_id else None
    if spec is not None:
        brief["intent"] = await _intent(session, task, spec)
        # Once a hand-off is recorded, the must criteria canopy's records show open, as the
        # hand-off's warning said (the M3 trials' finding 2), for every reader: keyed on the
        # hand-off, not on a role's name, so the build's own brief has none before it hands off.
        if await work_service.latest_artifact(session, task.id, ArtifactKind.handoff) is not None:
            open_refs = await work_service.must_criteria_open(session, task)
            if open_refs:
                brief["intent"]["warnings"] = [must_criteria_warning(open_refs)]
    else:
        brief["intent"] = {"trust": CONTENT, "missing": True,
                           "note": "No spec: there are no recorded acceptance criteria."}

    # --- components + decisions -------------------------------------------------------------
    plan = await work_service.latest_artifact(session, task.id, ArtifactKind.plan)
    declared = await work_service.task_component_ids(session, task.id)
    from_plan = [int(c) for c in ((plan.data or {}).get("resolved_component_ids") or [])] if (
        plan is not None) else []
    component_ids = sorted({*declared, *from_plan})
    components = (
        await session.execute(
            select(ArchitectureComponent).where(
                col(ArchitectureComponent.id).in_(component_ids or [-1])
            )
        )
    ).scalars().all()
    bindings = (
        await session.execute(
            select(ComponentCodeBinding).where(
                col(ComponentCodeBinding.component_id).in_(component_ids or [-1])
            )
        )
    ).scalars().all()
    brief["components"] = [
        {
            "id": c.id, "name": c.name, "kind": c.kind, "criticality": c.criticality,
            "owner": await _engineer_name(session, c.owner_engineer_id),
            "declared": c.id in declared,
            "code": [{"repo": b.repo, "path_glob": b.path_glob} for b in bindings
                     if b.component_id == c.id],
        }
        for c in components
    ]
    binding, unsettled = await work_service.decisions_for(session, task, component_ids)
    if len(binding) > CAPS["decisions"]:
        truncated.append("decisions.binding")

    def _decision(d: work_service.GoverningDecision) -> dict[str, Any]:
        return {
            "adr_id": d.adr_id, "adr": f"ADR-{d.number:04d}", "title": d.title,
            "status": d.status, "reversibility": d.reversibility, "why": d.why,
            "decision": cut(d.decision, LIMITS["decision"])[0] or None, "fitness": d.fitness,
        }

    brief["decisions"] = {
        "trust": POLICY,
        "binding": [_decision(d) for d in binding[: CAPS["decisions"]]],
        "unsettled": [_decision(d) for d in unsettled[: CAPS["decisions"]]],
        "on_conflict": (
            "An accepted decision binds this work. If the task conflicts with one, stop and "
            "ask (ask_human) whether the task or the decision should change — don't pick a side."
        ),
    }

    # --- docs -------------------------------------------------------------------------------
    scopes: list[tuple[DocScope, int, str]] = [(DocScope.task, task.id, "task")]
    if parent is not None and parent.id is not None:
        scopes.append((DocScope.task, parent.id, "phase"))
    scopes.append((DocScope.project, project.id or 0, "project"))
    if project.initiative_id is not None:
        scopes.append((DocScope.initiative, project.initiative_id, "initiative"))
    # Shared docs only — homed at each scope or linked to it. A personal doc is its owner's
    # alone, and a Claude doc backs shared work only while it is shared in Claude
    # (design_docs.shared_at_source).
    docs: list[dict[str, Any]] = []
    kinds: set[str] = set()
    seen: set[int] = set()
    for level, scope_id, label in scopes:
        linked = await design_docs.doc_ids_linked_to(session, level.value, [scope_id])
        for ref in (
            await session.execute(
                select(DocReference)
                .where(design_docs.scope_or_link_clause(level, scope_id, linked),
                       col(DocReference.private_to_user_id).is_(None))
                .order_by(col(DocReference.id))
            )
        ).scalars().all():
            if ref.id is None or ref.id in seen or not design_docs.shared_at_source(ref):
                continue
            seen.add(ref.id)
            kind = str(ref.kind.value if hasattr(ref.kind, "value") else ref.kind)
            kinds.add(kind)
            docs.append({"kind": kind, "title": sanitize(ref.title) or None, "url": ref.url,
                         "scope": label, "review": ref.review_status})
    if len(docs) > CAPS["docs"]:
        truncated.append("docs")
    expected = doc_kinds.expected_keys(await doc_kinds.load_catalog(session))
    brief["docs"] = {"trust": CONTENT, "links": docs[: CAPS["docs"]],
                     "missing": [k for k in expected if k not in kinds]}

    # --- rules ------------------------------------------------------------------------------
    guidance, attestations = await rules.rules_for_brief(session, task, stage, role)
    brief["rules"] = {
        "trust": POLICY,
        "guidance": [{**g, "body": cut(str(g.get("body") or ""), LIMITS["rule"])[0]}
                     for g in guidance[: CAPS["rules"]]],
        "attestations": attestations[: CAPS["rules"]],
    }

    # --- dependencies -----------------------------------------------------------------------
    preds = (
        await session.execute(select(Dependency).where(Dependency.successor_id == task.id))
    ).scalars().all()
    succs = (
        await session.execute(select(Dependency).where(Dependency.predecessor_id == task.id))
    ).scalars().all()
    pred_rows = []
    for dep in preds:
        other = await session.get(Task, dep.predecessor_id)
        if other is None:
            continue
        pr = await policy_service.checked_pull_request(session, other.id or 0)
        pred_rows.append({"key": other.key, "name": sanitize(other.name),
                          "category": category_of_task(other),
                          "type": str(dep.type.value if hasattr(dep.type, "value") else dep.type),
                          "pr": pr.url if pr is not None else None})
    succ_rows = []
    for dep in succs:
        other = await session.get(Task, dep.successor_id)
        if other is not None:
            succ_rows.append({"key": other.key, "name": sanitize(other.name)})
    blockers = (
        await session.execute(
            select(Blocker).where(Blocker.task_id == task.id, col(Blocker.resolved_at).is_(None))
        )
    ).scalars().all()
    brief["dependencies"] = {
        "trust": CONTENT,
        "predecessors": pred_rows,
        "successors": succ_rows,
        "blockers": [{"reason": cut(b.reason, 300)[0],
                      "severity": b.severity.value if b.severity is not None else None}
                     for b in blockers],
    }

    # --- history ----------------------------------------------------------------------------
    gates = (
        await session.execute(
            select(Gate).where(Gate.task_id == task.id).order_by(col(Gate.created_at))
        )
    ).scalars().all()
    plan_state = None
    if plan is not None:
        plan_gate = next((g for g in reversed(gates) if g.subject_artifact_id == plan.id), None)
        plan_state = (
            "approved" if plan_gate is not None and plan_gate.status == GateStatus.approved.value
            else "waiting_for_approval" if plan_gate is not None
            and plan_gate.status == GateStatus.open.value
            else "changes_requested" if plan_gate is not None
            and plan_gate.status == GateStatus.changes_requested.value
            else "no_approval_needed"
        )
    claims = (
        await session.execute(
            select(WorkClaim).where(WorkClaim.task_id == task.id).order_by(col(WorkClaim.id))
        )
    ).scalars().all()
    artifacts = (
        await session.execute(
            select(TaskArtifact).where(TaskArtifact.task_id == task.id)
            .order_by(col(TaskArtifact.id))
        )
    ).scalars().all()
    reviews = [a for a in artifacts if a.kind in (ArtifactKind.review.value,
                                                   ArtifactKind.qa_report.value)]
    waived = await _waived_ids(session, task) if reviews else set()
    notes = [a for a in artifacts if a.kind == ArtifactKind.note.value]
    handoff = next((a for a in reversed(artifacts) if a.kind == ArtifactKind.handoff.value), None)
    column_attempts = work_queue.column_attempts(
        (c.id, c.task_id, c.stage) for c in claims if c.id is not None
    )
    prs = (
        await session.execute(
            select(PullRequest).where(PullRequest.task_id == task.id)
            .order_by(col(PullRequest.id))
        )
    ).scalars().all()
    # Pull requests a hand-off named here that the sync moved to the task their keys name.
    moved = [
        e for e in (
            await session.execute(
                select(WorkEvent)
                .where(WorkEvent.task_id == task.id,
                       WorkEvent.kind == WorkEventKind.pull_request_moved.value)
                .order_by(col(WorkEvent.id))
            )
        ).scalars().all()
        if (e.data or {}).get("lost")
    ]
    brief["history"] = {
        "trust": CONTENT,
        "plan": (
            {"revision": plan.revision, "state": plan_state, "title": plan.title,
             "body": cut(plan.body, LIMITS["plan"])[0],
             "steps": (plan.data or {}).get("steps") or [],
             "author_kind": plan.author_kind}
            if plan is not None else None
        ),
        "handoff": (
            {"revision": handoff.revision, "body": cut(handoff.body, 2000)[0],
             **_named_head(handoff),
             "data": {k: _clean_value(handoff.data.get(k))
                      for k in ("summary", "pr_url", "branch", "known_gaps", "follow_ups")
                      if handoff.data and handoff.data.get(k)}}
            if handoff is not None else None
        ),
        "attempts": [
            {"attempt": c.attempt, "column_attempt": column_attempts.get(c.id or 0, 1),
             "role": c.role, "stage": c.stage, "state": c.state,
             "outcome": c.outcome, "progress_note": cut(c.progress_note, 400)[0] or None,
             "claimed_at": c.claimed_at.isoformat()}
            for c in claims[-CAPS["attempts"]:]
            if claim is None or c.id != claim.id
        ],
        "decisions": [
            {"gate_id": g.id, "kind": g.kind, "status": g.status, "decision": g.decision,
             "note": cut(g.response_note, LIMITS["note"])[0] or None,
             "option": (g.response_data or {}).get("option"),
             "question": cut(g.prompt, 600)[0] if g.kind == "question" else None,
             "decided_by": shown_label(g), "decided_via": g.decided_via,
             "decided_at": g.decided_at.isoformat() if g.decided_at else None}
            for g in gates if g.status != GateStatus.open.value
        ],
        "open_gates": [{"gate_id": g.id, "kind": g.kind, "title": g.title}
                       for g in gates if g.status == GateStatus.open.value],
        "findings": [
            {"kind": a.kind, "revision": a.revision, "verdict": a.verdict,
             "findings": (a.data or {}).get("findings") or [],
             "body": cut(a.body, 1500)[0], **_criteria_not_met(a, waived)}
            for a in reviews[-3:]
        ],
        "notes": [{"author_kind": n.author_kind, "body": cut(n.body, 600)[0],
                   "at": n.created_at.isoformat()} for n in notes[-CAPS["notes"]:]],
        "pull_requests": [
            {"repo": p.repo, "number": p.number, "url": p.url, "state": p.state,
             "merged": p.merged, "head_branch": sanitize(p.head_branch) or None,
             "checks_state": p.checks_state, "review_decision": p.review_decision,
             "link_basis": policy_service.link_basis(p)}
            for p in prs
        ],
        "pull_requests_moved": [
            {"repo": (e.data or {}).get("repo"), "number": (e.data or {}).get("number"),
             "to": (e.data or {}).get("to_key"), "at": e.at.isoformat(),
             "note": "The sync found the other task's key in its title or branch, and the key "
                     "wins: name this task's own pull request."}
            for e in moved[-CAPS["notes"]:]
        ],
    }

    # --- conventions + more -----------------------------------------------------------------
    key = task.key or f"T{task.id}"
    # Policy takes a branch only as the sync (or a planner's ingest) saw it on a pull request —
    # never one a session named (the review of C4, A3) — and only a git ref name.
    existing_branch = next((p.head_branch for p in reversed(prs)
                            if p.head_branch and work_service.is_branch_name(p.head_branch)),
                           None)
    initiative = await session.get(Initiative, project.initiative_id) if (
        project.initiative_id) else None
    brief["conventions"] = {
        "trust": POLICY,
        "repo": await _repo_for(session, component_ids, project),
        "branch": existing_branch or f"{key.lower()}-{slug(task.name)}",
        "pr_title_prefix": key,
        "note": "Keep the same branch and PR across attempts; the PR links itself to the task "
                "by the key in its title or branch.",
        "initiative": initiative.key if initiative is not None else None,
    }
    brief["more"] = {
        "get_adr": [d["adr_id"] for d in brief["decisions"]["binding"]
                    + brief["decisions"]["unsettled"]],
        "get_spec": [spec.id] if spec is not None else [],
        "adr_impact": [d["adr_id"] for d in brief["decisions"]["binding"]],
        "list_doc_references": {"scope_level": "task", "scope_id": task.id},
        "read_design_doc": "for a Drive doc in docs.links",
        "read_repo_file": "for files in the components' code paths",
    }
    learning, learning_text = await learning_sections(session, task, brief["stage"].get("role"))
    if learning is not None:
        brief["learning"] = learning
    if learning_text is not None:
        brief["learning_content"] = learning_text
    if truncated:
        brief["truncated"] = truncated
    return fit_to_budget(brief)


LEARNING_LIMIT = 1024  # bytes
# What the learning block leaves to `get_dev_profile` past its limit, in this order: the long
# lists first, then where each value came from, the rest of the detail, the violations.
_LEARNING_TRIM = ("skip", "kits", "from", "required", "verify_on", "stages", "minimum_stages",
                  "lead", "violations")
_TOKEN_FORMS = (re.compile(PROFILE_SCOPED), re.compile(PROFILE_TARGET))
_KEY_FORM = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def _token(value: Any) -> bool:
    return isinstance(value, str) and any(form.match(value) for form in _TOKEN_FORMS)


def _tokens_only(value: Any) -> bool:
    """A value of the effective profile made of tokens alone: one, a list or a map of them."""
    if isinstance(value, list):
        return all(_token(v) for v in value)
    if isinstance(value, dict):
        return all(_token(k) and _token(v) for k, v in value.items())
    return _token(value)


def _layer_label(layer: dict[str, Any]) -> str:
    """canopy's level and, when it is a plain key, the scope's key: "task PAY-43"."""
    key = layer.get("key")
    level = str(layer.get("level"))
    return f"{level} {key}" if isinstance(key, str) and _KEY_FORM.match(key) else level


def _learning_size(block: dict[str, Any]) -> int:
    return len(json.dumps(block, default=str).encode())


async def _suite_command(session: AsyncSession, task: Task, role: str | None,
                         suite_name: str | None = None) -> str | None:
    """The suite's command for the role, under the hub the last handshake named
    (`suite_vocabulary.role_commands`). QA's works through
    a feature's story — the suite's verify takes the feature's key and the story's `S-<n>` — so
    it is named only when the brief's intent shows both and they agree: the task delivers a
    story of the spec it implements (`specs.story_of_task`, the brief's `intent.story`), and
    that spec belongs to the feature the brief names (`feature_for_profile`, its
    `intent.feature`). Any other QA task gets none, and the session verifies as canopy's
    `verifying-changes` skill says, as it did before the suite had a verify."""
    from app.services import lifecycle_service, suite_vocabulary
    from app.services import specs as spec_service

    command = suite_vocabulary.role_commands(suite_name).get(role or "")
    if role != "qa" or command is None:
        return command
    story = await spec_service.story_of_task(session, task)
    if story is None:
        return None
    spec = await session.get(Spec, story.spec_id)
    feature = await lifecycle_service.feature_for_profile(session, task)
    if spec is None or feature is None or spec.feature_id != feature.id:
        return None
    return command


async def learning_sections(
    session: AsyncSession, task: Task, role: str | None
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """The learning suite's two sections (docs/LEARNING_SUITE.md §3.4), only while the link is
    connected; (None, None) otherwise.

    `learning` is policy: the task's effective profile, where each value came from and what
    falls below a floor, as tokens only (every value of a profile is one; a stored value that
    is not, from before the forms were enforced, is left out), the suite's command for the
    role (QA's only for a feature's story, `_suite_command`), and nothing else but canopy's
    own words. At most 1 KB: past that it leaves out the
    skips and the kits, then where each value came from, the rest of the detail and the
    violations, naming the fields in `omitted`, with `"more": "get_dev_profile"`.
    `fit_to_budget` never cuts it.

    `learning_content` is content: the layers' notes and the link to the suite's knowledge home
    (which a session's handshake sets), sanitised and cut like the brief's other content."""
    from app.services import dev_profile_service, learning_suite

    if task.id is None or not await learning_suite.is_connected(session):
        return None, None
    link = await learning_suite.get_link(session)
    run = await _suite_command(session, task, role, link.suite_name if link is not None else None)
    target = await dev_profile_service.target_for(session, "task", task.id)
    resolved = await dev_profile_service.effective(session, target)
    labels = {layer["level"]: _layer_label(layer) for layer in resolved["layers"]}

    effective: dict[str, Any] = {}
    omitted: list[str] = []
    for key, value in resolved["effective"].items():
        if value is None or (key != "kits" and value in ([], {})):
            continue
        if _tokens_only(value):
            effective[key] = value
        else:
            omitted.append(key)
    violations = [
        v for v in resolved["violations"]
        if all(x is None or _token(x) for x in v.values())
    ][:3]
    dropped: set[str] = set()

    def build() -> dict[str, Any]:
        profile: dict[str, Any] = {"effective": effective}
        if "from" not in dropped:
            profile["from"] = {
                key: labels.get(level, level) for key, level in resolved["from"].items()
                if key.split(".", 1)[0] in effective
                and ("." not in key or _token(key.split(".", 1)[1]))
            }
        if violations and "violations" not in dropped:
            profile["violations"] = violations
        if omitted:
            profile["omitted"] = list(omitted)
        block: dict[str, Any] = {
            "trust": POLICY,
            "profile": profile,
            "run": run,
        }
        if omitted or dropped:
            block["more"] = "get_dev_profile"
        return block

    block = build()
    for part in (*_LEARNING_TRIM, *list(effective)):
        if _learning_size(block) <= LEARNING_LIMIT:
            break
        if part in effective:
            effective.pop(part)
            omitted.append(part)
        elif part in ("from", "violations"):
            dropped.add(part)
        block = build()

    notes = [
        {"from": labels.get(layer["level"], str(layer["level"])),
         "text": cut(layer["profile"].get("note"), PROFILE_NOTE_LIMIT)[0]}
        for layer in resolved["layers"]
        if isinstance(layer["profile"].get("note"), str) and layer["profile"]["note"].strip()
    ]
    rulebook = link.rulebook_url if link is not None else None
    text: dict[str, Any] | None = None
    if notes or rulebook:
        text = {"trust": CONTENT, "notes": notes,
                "rulebook": cut(rulebook, learning_suite.RULEBOOK_LIMIT)[0] or None}
    return block, text


# How far the newest review or QA report is cut when the brief is still over its budget, in
# order: the characters of a criterion's note, of the body and of a finding's note, and how many
# findings are kept (the most severe first). Never to nothing: a rework round needs the reason,
# so the last level stays (about 1 KB) even when the parts never trimmed are over on their own.
_KEPT_ROW_CUTS = ((100, 600, 300, 10), (0, 300, 200, 3))
_SEVERITY_ORDER = {"blocker": 0, "major": 1, "minor": 2, "nit": 3}


def _newest_criteria_only(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """`rows` with the criteria not met left on the newest failed review alone."""
    failed = [n for n, row in enumerate(rows)
              if row.get("kind") == ArtifactKind.review.value and row.get("verdict") == "fail"]
    return [row if failed and n == failed[-1]
            else {k: v for k, v in row.items() if k != "criteria_not_met"}
            for n, row in enumerate(rows)]


def _cut_row(row: dict[str, Any], note: int, body: int, finding: int, kept: int
             ) -> dict[str, Any]:
    """A findings row cut down. Its verdict and each criterion not met (reference and verdict)
    always stay."""
    def short(text: Any, limit: int) -> str:
        return cut(str(text or ""), limit)[0] if limit else ""

    findings = sorted(
        (f for f in row.get("findings") or [] if isinstance(f, dict)),
        key=lambda f: _SEVERITY_ORDER.get(str(f.get("severity")), len(_SEVERITY_ORDER)))
    out = {**row, "body": short(row.get("body"), body),
           "findings": [{**f, "note": short(f.get("note"), finding)} for f in findings[:kept]]}
    if "criteria_not_met" in out:
        out["criteria_not_met"] = [
            {**{k: v for k, v in line.items() if k != "note"},
             **({"note": short(line["note"], note)} if note and line.get("note") else {})}
            for line in out["criteria_not_met"]
        ]
    return out


def fit_to_budget(brief: dict[str, Any], budget: int = BUDGET_BYTES) -> dict[str, Any]:
    """Trim the least important parts until the brief fits the budget: the oldest notes,
    attempts and findings (an older review's criteria not met first), then documents, successors
    and unsettled decisions (halving each list, down to empty — the findings down to the newest
    one), then the plan's body and the task's description, and last the newest finding's own
    text. The newest review or QA report is never dropped: a rework round works from it. The
    stage, the exit contract, the binding decisions and the learning sections (bounded on their
    own) are never trimmed."""

    def size() -> int:
        return len(json.dumps(brief, default=str))

    def mark(name: str) -> None:
        names = brief.setdefault("truncated", [])
        if name not in names:
            names.append(name)

    # (section, key, keep): lists ordered oldest → newest keep their tail.
    trims: list[tuple[str, str, str]] = [
        ("history", "notes", "tail"), ("history", "attempts", "tail"),
        ("history", "findings", "tail"), ("docs", "links", "head"),
        ("dependencies", "successors", "head"), ("decisions", "unsettled", "head"),
    ]
    for section, key, keep in trims:
        block = brief.get(section)
        if not isinstance(block, dict) or not isinstance(block.get(key), list):
            continue
        least = 0
        if key == "findings":
            least = 1
            if size() > budget:
                older = _newest_criteria_only(block[key])
                if older != block[key]:
                    block[key] = older
                    mark(f"{section}.{key}")
        while size() > budget and len(block[key]) > least:
            rows = block[key]
            half = len(rows) // 2
            block[key] = rows[len(rows) - half:] if keep == "tail" and half else rows[:half]
            mark(f"{section}.{key}")
    history = brief.get("history")
    plan = history.get("plan") if isinstance(history, dict) else None
    if size() > budget and isinstance(plan, dict) and plan.get("body"):
        plan["body"] = cut(plan["body"], 1500)[0]
        mark("history.plan.body")
    task = brief.get("task")
    description = task.get("description") if isinstance(task, dict) else None
    if size() > budget and isinstance(description, dict) and description.get("text"):
        description["text"] = cut(description["text"], 1500)[0]
        description["truncated"] = True
        mark("task.description")
    findings = history.get("findings") if isinstance(history, dict) else None
    if isinstance(history, dict) and isinstance(findings, list) and findings:
        for cuts in _KEPT_ROW_CUTS:
            if size() <= budget:
                break
            history["findings"] = [*history["findings"][:-1],
                                   _cut_row(history["findings"][-1], *cuts)]
            mark("history.findings")
    return brief


# A claim's record of the profile it was made under (docs/LEARNING_SUITE.md §6.6).
CLAIM_PROFILE_LIMIT = 2 * 1024  # bytes


async def claim_profile(session: AsyncSession, task: Task, role: str) -> dict[str, Any] | None:
    """The development profile a claim is made under (§6.6), which the claim keeps for the
    measures: the lifecycle stage its role works (`stage`, none for a team's own role), the
    effort that stage has, the effective profile and what falls below a floor — tokens only,
    as the learning block, and at most 2 KB, leaving out the long lists first and naming what
    it left out in `omitted`. None unless the link is connected."""
    from app.services import dev_profile_service, learning_suite, suite_vocabulary

    if task.id is None or not await learning_suite.is_connected(session):
        return None
    target = await dev_profile_service.target_for(session, "task", task.id)
    resolved = await dev_profile_service.effective(session, target)
    effective: dict[str, Any] = {}
    omitted: list[str] = []
    for key, value in resolved["effective"].items():
        if value is None or (key != "kits" and value in ([], {})):
            continue
        if _tokens_only(value):
            effective[key] = value
        else:
            omitted.append(key)
    stage = suite_vocabulary.ROLE_STAGES.get(role)
    stages = effective.get("stages")
    effort = (stages.get(stage) if stage is not None and isinstance(stages, dict) else None) or (
        effective.get("effort")
    )
    record: dict[str, Any] = {
        "stage": stage,
        "effort": effort,
        "effective": effective,
        "violations": [
            v for v in resolved["violations"]
            if all(x is None or _token(x) for x in v.values())
        ][:5],
    }
    for part in (*_LEARNING_TRIM, *list(effective)):
        if _learning_size({**record, "omitted": omitted}) <= CLAIM_PROFILE_LIMIT:
            break
        if part in effective:
            effective.pop(part)
            omitted.append(part)
        elif part == "violations" and record["violations"]:
            record["violations"] = []
            omitted.append(part)
    if omitted:
        record["omitted"] = omitted
    return record
