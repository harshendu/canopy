"""Applying a template — the agentic-delivery one (docs/AGENT_EXECUTION.md Appendix A) or the
story template (docs/LEARNING_SUITE.md §6.1) — and recording policy changes, shared by the
stage-policy API and the demo seed.

The template's columns become the scope's own workflow (cards in columns it lacks move where
`suggest_moves` says, or where the planner chose) and its documents become the columns'
policies, in one transaction the caller commits.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.base import WipEnforcement, WorkEventKind
from app.models.user import User
from app.services import flow, policy_store, stage_policy, work_service
from app.services import workflow as workflow_service
from app.services.workflow import ColumnInput, WorkflowView


class UnknownStatusError(ValueError):
    """A `move_tasks_to` target that isn't a column of the template."""


def suggest_moves(
    current: list[flow.ColumnDef], template: list[tuple[str, str]], overrides: dict[str, str],
    slots: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Where each current column the template lacks sends its cards: the planner's choice,
    else by category (the last to-do column before work starts → the template's ready column,
    other to-do columns → its backlog; a review / QA / sign-off column by name; other started
    work → its work column). `slots` names those columns (the agentic-delivery template's
    when left out)."""
    slot = dict(slots or stage_policy.TEMPLATES[stage_policy.TEMPLATE_KEY].slots)
    names = {name.casefold(): name for name, _ in template}
    chosen = {k.strip().casefold(): v for k, v in overrides.items()}
    ordered = sorted(current, key=lambda c: c.position)
    first_started = next((c.position for c in ordered if c.category == flow.IN_PROGRESS), None)
    todos_before = [c for c in ordered if c.category == flow.TODO
                    and (first_started is None or c.position < first_started)]
    feeder = todos_before[-1].name.casefold() if todos_before else None
    moves: dict[str, str] = {}
    for column in ordered:
        key = column.name.casefold()
        if key in names:
            continue
        if key in chosen:
            target = names.get(chosen[key].strip().casefold())
            if target is None:
                raise UnknownStatusError(f"{chosen[key]!r} is not a column of the template")
            moves[column.name] = target
            continue
        lowered = column.name.lower()
        if column.category == flow.TODO:
            moves[column.name] = slot["ready"] if key == feeder else slot["backlog"]
        elif column.category == flow.DONE:
            moves[column.name] = slot["done"]
        elif column.category == flow.CANCELLED:
            moves[column.name] = slot["cancelled"]
        elif "review" in lowered:
            moves[column.name] = slot["review"]
        elif any(word in lowered for word in ("qa", "test", "verif")):
            moves[column.name] = slot["qa"]
        elif any(word in lowered for word in ("sign", "approv", "accept")):
            moves[column.name] = slot["signoff"]
        else:
            moves[column.name] = slot["work"]
    return moves


async def record_policy_change(
    session: AsyncSession, user: User, view: WorkflowView, pipeline: stage_policy.Pipeline,
    *, team_id: int | None, project_id: int | None, template: str | None = None,
) -> None:
    """A `policy_changed` work event on every project the scope's columns reach."""
    caller = await work_service.caller_for(session, user, None, is_agent=False)
    configured = [s.status_name for s in pipeline.stages if s.has_policy]
    for project in await workflow_service.projects_using_scope(
        session, team_id=team_id, project_id=project_id
    ):
        if project.id is None:
            continue
        work_service.record_event(
            session, kind=WorkEventKind.policy_changed, project_id=project.id, task_id=None,
            caller=caller, data={"scope": view.scope, "workflow_id": view.id,
                                 "columns": configured, "template": template},
        )


async def save_policies(
    session: AsyncSession, user: User, view: WorkflowView, policies: dict[str, Any],
    *, team_id: int | None, project_id: int | None, template: str | None = None,
) -> stage_policy.Pipeline:
    """Replace the policies of `view`'s columns — a workflow's, or a mirrored project's tracker
    binding's (raises `stage_policy.PolicyError`)."""
    owner = policy_store.owner_of(view)
    assert owner is not None
    pipeline = await policy_store.save(session, workflow_id=owner[1], owner_type=owner[0],
                                       columns=view.columns, policies=policies, user_id=user.id)
    await record_policy_change(session, user, view, pipeline, team_id=team_id,
                               project_id=project_id, template=template)
    return pipeline


async def apply_template(
    session: AsyncSession, user: User, *, actor: str, team_id: int | None,
    project_id: int | None, move_tasks_to: dict[str, str] | None = None,
    template: str = stage_policy.TEMPLATE_KEY,
) -> tuple[WorkflowView, stage_policy.Pipeline]:
    """Save the template's columns and policies as the scope's own (`template`: the
    agentic-delivery one, or `feature-stories`). Raises `UnknownStatusError`,
    `workflow.TrackingError` (a column change the board refuses) or
    `stage_policy.PolicyError`; the caller commits or rolls back."""
    chosen = stage_policy.template(template)
    columns, policies = chosen.build()
    current = await workflow_service.current_view(session, team_id=team_id,
                                                  project_id=project_id)
    moves = suggest_moves(current.columns, columns, move_tasks_to or {}, chosen.slots)
    limits = {c.name.casefold(): c.wip_limit for c in current.columns}
    view = await workflow_service.save_workflow(
        session, team_id=team_id, project_id=project_id,
        name=current.name if not current.inherited else chosen.name,
        wip_enforcement=WipEnforcement.block.value,
        columns=[ColumnInput(name=name, category=category, wip_limit=limits.get(name.casefold()))
                 for name, category in columns],
        move_tasks_to=moves, actor=actor,
    )
    pipeline = await save_policies(session, user, view, dict(policies), team_id=team_id,
                                   project_id=project_id, template=chosen.key)
    return view, pipeline
