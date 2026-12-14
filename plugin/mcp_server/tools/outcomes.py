"""Outcome tools: outcomes over output — a project/initiative as a measurable bet.

An outcome's verdict (its `status`: on_track, at_risk, validated, invalidated) is a person's: a
session (an agent token) that sets or changes it gets `human_only`. The rest is a planner's
write: a planner's session may record the current value and set the check date; any other
session stages the change (`propose_changes`, an `outcome` update item) for a planner to apply.
The statement, metric and targets are the bet itself, changed only when the person asks.
"""

from __future__ import annotations

from tools.lifecycle import answer

# What to do about each refusal of the outcome tools (beside the lifecycle's hints).
HINTS: dict[str, str] = {
    "human_only": "An outcome's verdict (its status) is a person's: record what you measured "
    "(current_value) and tell the user what it shows. They set on_track, at_risk, validated "
    "or invalidated in canopy.",
    "invalid_status": "A verdict cannot be cleared: leave status out, or tell the user to set "
    "it to pending in canopy.",
}

# Refusals that carry no code, by status: a role refusal (a plain string) and the schema's.
NO_WRITE = ("Only a planner (architect, engineering manager or admin) writes an outcome: stage "
            "the change instead with propose_changes on the outcome's scope, an item "
            "{entity_type: \"outcome\", action: \"update\", entity_id: <id>, payload: "
            "{check_at: \"YYYY-MM-DD\", current_value: ...}}, for a planner to review and "
            "apply.")
BAD_INPUT = ("A field is not in canopy's form (the error's `loc` names it): dates are "
             "YYYY-MM-DD, as 2027-01-05; check_at \"none\" or \"\" means no date; values are "
             "numbers; scope_level is project or initiative.")
NOT_FOUND = ("No such outcome or scope: list_outcomes shows a project's or an initiative's "
             "outcomes and their ids; list_projects and list_initiatives show the scopes.")


def no_date(value: str | None) -> bool:
    """Whether a date argument means "no date": "none" or empty, as the tools read it."""
    return value is not None and value.strip().lower() in ("", "none")


async def outcome_answer(coro) -> dict | list:
    """A call's answer, or its refusal with what to do (by code, else by status)."""
    out = await answer(coro, HINTS)
    if isinstance(out, dict) and out.get("ok") is False and not out.get("what_to_do"):
        hint = {403: NO_WRITE, 404: NOT_FOUND, 422: BAD_INPUT}.get(out.get("status_code"))
        if hint:
            out["what_to_do"] = hint
    return out


def register(mcp, client) -> None:
    @mcp.tool
    async def list_outcomes(
        scope_level: str, scope_id: int, status: str | None = None
    ) -> list[dict] | dict:
        """Outcomes on a project/initiative. scope_level: project | initiative. Optionally filter
        by status (pending | on_track | at_risk | validated | invalidated). Each carries
        baseline/target/current, a computed progress_ratio and its check date (check_at). A
        refusal (outcomes switched off, a bad filter) answers {ok: false, status_code, error,
        what_to_do}."""
        params: dict = {"scope_level": scope_level, "scope_id": scope_id}
        if status:
            params["status"] = status
        return await outcome_answer(client.get("/outcomes", params=params))

    @mcp.tool
    async def add_outcome(
        scope_level: str,
        scope_id: int,
        statement: str,
        metric: str | None = None,
        unit: str | None = None,
        baseline_value: float | None = None,
        target_value: float | None = None,
        target_date: str | None = None,
        owner_engineer_id: int | None = None,
        check_at: str | None = None,
    ) -> dict:
        """Define an outcome — the *bet* a project/initiative is making. `statement` is the
        hypothesis ("we believe X will yield Y"); `metric` is how you'll know; set
        baseline/target (+ unit) so progress is measurable. scope_level: project | initiative.
        `check_at` (YYYY-MM-DD; "none" or "" for no date) is when to measure the bet and
        decide its verdict: past it, the project alerts and the initiative digest say the check
        is due. It starts `pending`. A planner's write: any other session gets 403, and its
        what_to_do says how to stage it instead."""
        return await outcome_answer(client.post(
            "/outcomes",
            {
                "scope_level": scope_level,
                "scope_id": scope_id,
                "statement": statement,
                "metric": metric,
                "unit": unit,
                "baseline_value": baseline_value,
                "target_value": target_value,
                "target_date": target_date,
                "owner_engineer_id": owner_engineer_id,
                **({"check_at": check_at} if check_at and not no_date(check_at) else {}),
            },
        ))

    @mcp.tool
    async def update_outcome(
        outcome_id: int,
        current_value: float | None = None,
        status: str | None = None,
        target_value: float | None = None,
        statement: str | None = None,
        metric: str | None = None,
        target_date: str | None = None,
        check_at: str | None = None,
    ) -> dict:
        """Record progress on an outcome: the observed `current_value`, and `check_at`
        (YYYY-MM-DD; "none" or "" clears it), when to measure the bet again and decide its
        verdict. Past it with no settled verdict, canopy raises `outcome_check_due`. A planner's
        session may set these; any other session gets 403, and its what_to_do says how to
        stage the change with propose_changes for a planner to apply.

        The statement, metric and targets (`target_value`, `target_date`) are the bet itself,
        the person's: change them only when the person asks you to. `status` (pending |
        on_track | at_risk | validated | invalidated) is the verdict on the bet, which a retro
        evaluates, and a person's: a session (an agent token) that sets or changes it gets
        `human_only`. Record the value and tell the user what it shows."""
        payload: dict = {}
        for key, value in (
            ("current_value", current_value),
            ("status", status),
            ("target_value", target_value),
            ("statement", statement),
            ("metric", metric),
            ("target_date", target_date),
        ):
            if value is not None:
                payload[key] = value
        if check_at is not None:
            payload["check_at"] = None if no_date(check_at) else check_at
        return await outcome_answer(client.patch(f"/outcomes/{outcome_id}", payload))
