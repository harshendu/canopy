"""Outcome tools: outcomes over output — a project/initiative as a measurable bet.

An outcome's verdict (its `status`: on_track, at_risk, validated, invalidated) is a person's: a
session (an agent token) that sets or changes it gets `human_only`. Its numbers, statement,
metric and target stay a planner's, a session acting for one too.
"""

from __future__ import annotations

from tools.lifecycle import answer

# What to do about each refusal of the outcome tools (beside the lifecycle's hints).
HINTS: dict[str, str] = {
    "human_only": "An outcome's verdict (its status) is a person's: record what you measured "
    "(current_value) and tell the user what it shows. They set on_track, at_risk, validated "
    "or invalidated in canopy.",
}


def register(mcp, client) -> None:
    @mcp.tool
    async def list_outcomes(
        scope_level: str, scope_id: int, status: str | None = None
    ) -> list[dict]:
        """Outcomes on a project/initiative. scope_level: project | initiative. Optionally filter
        by status (pending | on_track | at_risk | validated | invalidated). Each carries
        baseline/target/current + a computed progress_ratio."""
        params: dict = {"scope_level": scope_level, "scope_id": scope_id}
        if status:
            params["status"] = status
        return await client.get("/outcomes", params=params)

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
        `check_at` (YYYY-MM-DD) is when to measure the bet and decide its verdict: past it,
        the project alerts and the initiative digest say the check is due. It starts
        `pending`."""
        return await answer(client.post(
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
                **({"check_at": check_at} if check_at else {}),
            },
        ), HINTS)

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
        """Record progress on an outcome — the observed `current_value`, and its target
        (`target_value`, `target_date` as YYYY-MM-DD), statement or metric when the bet itself
        changes. `check_at` (YYYY-MM-DD) sets when to measure the bet again and decide its
        verdict (a session may set it; "none" clears it): past it with no settled verdict,
        canopy raises `outcome_check_due`. `status` (pending | on_track | at_risk | validated | invalidated) is the
        verdict on the bet, which a retro evaluates: a person's. A session (an agent token)
        that sets or changes it gets `human_only`: record the value and tell the user what it
        shows."""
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
            payload["check_at"] = None if check_at.strip().lower() in ("", "none") else check_at
        return await answer(client.patch(f"/outcomes/{outcome_id}", payload), HINTS)
