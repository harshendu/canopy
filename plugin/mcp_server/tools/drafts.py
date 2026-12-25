"""Draft-plan tools: stage a reviewable plan, then finalise it into real work.

Finalising follows the project's tracking mode: a native project gets canopy tasks; a
mirrored one gets items in its tracker — ticket *content* (summary, description, story points)
and the epic→story parent link, never status — which the next sync pulls back as canopy tasks.

A draft task can deliver a story of the project's specs (`story_id`) and carry the development
profile of the task it becomes (`profile`, kept only while the learning suite is connected);
draft tasks depend on each other (add_draft_dependency). Finalising gives each story its task,
makes the dependencies and applies the profiles — a mirrored plan's when the sync brings its
items back (docs/LEARNING_SUITE.md §5.3), and then only for the draft tasks as the person
finalised them: a change to a draft task after the finalise (an edit, a dependency, a recorded
push) leaves its profile and delegation to the next finalise, with a note on the plan.
"""

from __future__ import annotations

from tools.lifecycle import answer, feature_id_for, with_client_ref

# What to do about each refusal of the draft-plan tools (beside the lifecycle's hints).
HINTS: dict[str, str] = {
    "invalid_story": "Name a story of a spec of the plan's project: get_spec lists a spec's "
    "stories with their ids.",
    "story_in_plan": "Another draft task of this plan already delivers that story: one draft "
    "task per story.",
    "invalid_profile": "The profile has problems (`problems` names each): use the names the "
    "learning suite's handshakes gave, at or above the floors. Only problems the write adds are "
    "refused: a profile sent back unchanged is kept.",
    "learning_suite_off": "A draft task's profile is kept only while the learning suite is "
    "connected; standalone, leave `profile` out.",
    "invalid_dependency": "Join two draft tasks of this plan, never a task to itself: type FS, "
    "SS, FF or SF, a lag of at most a year of working days.",
    "dependency_exists": "These two draft tasks are already joined: get_draft_plan lists the "
    "plan's dependencies.",
    "dependency_cycle": "That would close a cycle: the successor already leads to the "
    "predecessor. Join them the other way, or not at all.",
    "invalid_source_doc": "The source doc must be a shared, tracked design doc "
    "(register_design_doc), not a personal one.",
    "human_only": "A draft task's floor (`minimum`, `required`) is a person's: finalising "
    "writes it as them. Send the profile with its floor as it is (get_draft_plan shows it) to "
    "change the rest, and ask the user to set or clear the floor in canopy's draft plan; once "
    "the task exists, a `dev_profile` proposal item (propose_changes) stages a change to it. "
    "A draft task with a floor, and a plan holding one, is removed by a person too: ask the "
    "user to remove it in canopy.",
}

_CLEAR = ("`clear` takes only profile or story_id; to change another field, pass its new "
          "value.")

FINALISE_IS_A_PERSONS = ("Finalising a draft plan is a person's decision: tell the user the "
                         "plan is ready and let them finalise it in canopy (the project's "
                         "draft plans), with delegation if they want agents to take the "
                         "stories.")

_CLEARABLE = {"story_id", "profile"}


def register(mcp, client) -> None:
    async def _call(coro, fallback: str | None = None) -> dict:
        return await answer(coro, HINTS, fallback)

    @mcp.tool
    async def list_draft_plans(project_id: int) -> list[dict]:
        """List a project's draft plans (the staging area for proposed work)."""
        return await client.get(f"/projects/{project_id}/draft-plans")

    @mcp.tool
    async def create_draft_plan(
        project_id: int,
        title: str,
        description: str | None = None,
        source: str | None = None,
        source_doc_id: int | None = None,
        source_doc_version: str | None = None,
        feature: str | None = None,
        feature_id: int | None = None,
        client_ref: str | None = None,
    ) -> dict:
        """Create a draft plan the architect reviews before any Jira tickets are made.

        `source` is a free-text note on where the plan came from (e.g. a design-doc or PRD url).
        When the plan comes from a tracked design doc, pass `source_doc_id` (+ the version you
        read): finalising links the doc to every task it creates (native) or cites it in each
        ticket's description (mirrored) — content only. `feature` (its key, e.g. PAY-F3, or
        id) or `feature_id` makes this the feature's plan: finalising it is the plan stage's
        exit check, and every task it makes is the feature's. `client_ref`: a create sent
        twice makes one plan.
        """
        found = await feature_id_for(client, feature if feature is not None else feature_id)
        if isinstance(found, dict):
            return found
        body = {
            "title": title,
            "description": description,
            "source": source,
            "source_doc_id": source_doc_id,
            "source_doc_version": source_doc_version,
            "feature_id": found,
        }
        return await _call(client.post(f"/projects/{project_id}/draft-plans",
                                       with_client_ref(body, client_ref)))

    @mcp.tool
    async def get_draft_plan(plan_id: int) -> dict:
        """A draft plan with its proposed tasks (estimates, story points, each one's story and
        profile — the profile only while the learning suite is connected — tracker keys once
        pushed, the task it became once finalised), the dependencies between them, and the
        stories it delivers — after finalising, each story's task (`task_key`); a mirrored
        plan's once the sync brought its items back. `link_notes` are the latest things
        linking could not do (`at`, `source` finalise or sync, `text`): a mirrored plan's
        reconciliation after a sync says here what it left undone, and why."""
        return await _call(client.get(f"/draft-plans/{plan_id}"))

    @mcp.tool
    async def add_draft_task(
        plan_id: int,
        name: str,
        task_type: str = "task",
        estimate_days: int = 1,
        story_points: float | None = None,
        parent_id: int | None = None,
        description: str | None = None,
        story_id: int | None = None,
        profile: dict | None = None,
        client_ref: str | None = None,
    ) -> dict:
        """Add a proposed task to a draft plan.

        task_type: task | summary (epic/phase) | milestone. Set parent_id to a summary
        draft-task id to nest it (epic → story). story_points are pushed to Jira's
        story-point field; estimate_days is the canopy duration (working days).
        `story_id` names the spec story this task delivers (one draft task per story in a
        plan): finalising gives the story this task, so its criteria are the task's.
        `profile` is the development profile of the task it becomes (e.g. {"effort":
        "heavy"}); canopy keeps it only while the learning suite is connected and writes it
        when the plan is finalised. Its floor (`minimum`, `required`) is a person's: a session
        acting for one is refused (`human_only`). `client_ref`: a create sent twice makes one
        draft task.
        """
        body = {
            "name": name,
            "type": task_type,
            "estimate_days": estimate_days,
            "story_points": story_points,
            "parent_id": parent_id,
            "description": description,
        }
        if story_id is not None:
            body["story_id"] = story_id
        if profile is not None:
            body["profile"] = profile
        return await _call(client.post(f"/draft-plans/{plan_id}/tasks",
                                       with_client_ref(body, client_ref)))

    @mcp.tool
    async def update_draft_task(
        task_id: int,
        name: str | None = None,
        estimate_days: int | None = None,
        story_points: float | None = None,
        parent_id: int | None = None,
        description: str | None = None,
        story_id: int | None = None,
        profile: dict | None = None,
        clear: list[str] | None = None,
    ) -> dict:
        """Update a draft task's planning fields (only args you pass are changed). `profile`
        replaces its profile; send its floor (`minimum`, `required`) as it is: setting or
        clearing a floor is a person's (`human_only`). `clear` takes away its story
        (`story_id`) or its profile (`profile`; not one with a floor). Changing a draft task
        of a finalised mirrored plan withdraws the person's approval of it: its profile and
        delegation wait for a person to finalise the plan again."""
        body: dict = {}
        for field, value in (
            ("name", name),
            ("estimate_days", estimate_days),
            ("story_points", story_points),
            ("parent_id", parent_id),
            ("description", description),
            ("story_id", story_id),
            ("profile", profile),
        ):
            if value is not None:
                body[field] = value
        unknown = sorted(set(clear or []) - _CLEARABLE)
        if unknown:
            return {"ok": False, "error": f"Cannot clear {', '.join(unknown)}: clear only "
                    f"{', '.join(sorted(_CLEARABLE))}.", "what_to_do": _CLEAR}
        for field in clear or []:
            body[field] = None
        return await _call(client.patch(f"/draft-tasks/{task_id}", body))

    @mcp.tool
    async def delete_draft_task(task_id: int) -> dict:
        """Remove a proposed task from its draft plan, with its dependencies. A draft task
        whose profile carries a person's floor (`minimum`, `required`) is a person's to remove:
        a session gets `human_only`."""
        return await _call(client.delete(f"/draft-tasks/{task_id}"))

    @mcp.tool
    async def add_draft_dependency(
        plan_id: int,
        predecessor_id: int,
        successor_id: int,
        type: str = "FS",
        lag: int = 0,
        client_ref: str | None = None,
    ) -> dict:
        """Make one draft task of the plan wait on another: `type` FS (the successor starts
        when the predecessor finishes; default), SS, FF or SF, with a `lag` in working days.
        Finalising makes it a dependency between the tasks they become, which the schedule
        reads. A self-dependency, a pair already joined or a cycle is refused.
        `client_ref`: a create sent twice makes one dependency."""
        body = {"predecessor_id": predecessor_id, "successor_id": successor_id,
                "type": type, "lag": lag}
        return await _call(client.post(f"/draft-plans/{plan_id}/dependencies",
                                       with_client_ref(body, client_ref)))

    @mcp.tool
    async def finalize_draft_plan(
        plan_id: int,
        connection_id: int | None = None,
        delegate: bool = False,
        open_intake: bool = False,
    ) -> dict:
        """Turn a reviewed draft plan into real work — human-only (an agent token gets 403;
        ask the human to finalise it in canopy).

        A native project gets canopy tasks (keys, first statuses, parents, then a replan). A
        mirrored project gets the plan's items in its bound tracker (content only — never
        status; epics before their stories so the parent link resolves); the next sync
        (`sync_project_tracking`) pulls them back as tasks. Pass `connection_id` to push to a
        particular tracker connection instead. Re-finalising updates what was created before
        instead of duplicating; `mode` in the result says which happened.

        Either way each story gets its task, the dependencies are made and the profiles
        applied (`links` says what was linked — `applied_profiles` each task's key and the
        profile written, floor included — with notes on what was not; the plan keeps the
        notes, get_draft_plan's `link_notes`; `links.waits` what each delegated card still waits
        for before a session can claim it, and who does it — tell the user). `delegate` marks the plan's leaf tasks for
        agents and `open_intake` turns the project's agent intake on (the agent work queue; a
        mirrored plan's delegation at the sync, for the draft tasks as finalised)."""
        body: dict = {}
        if connection_id is not None:
            body["connection_id"] = connection_id
        if delegate:
            body["delegate"] = True
        if open_intake:
            body["open_intake"] = True
        return await _call(client.post(f"/draft-plans/{plan_id}/finalize", body),
                           fallback=FINALISE_IS_A_PERSONS)

    @mcp.tool
    async def record_draft_push(plan_id: int, results: list[dict]) -> dict:
        """Record tracker items you created **yourself** for a draft plan (use when the
        tracker's writes are MCP-managed, so finalising can't write to it).

        After you create the items with your own tracker tools, call this to stamp each draft
        task with its new id/key and flip the plan to `synced`. `results` is a list of dicts:
        {"draft_task_id": 12, "provider": "linear", "external_id": "<id>", "external_key":
        "ENG-42"} — `provider` may be left out when the project is bound to a tracker (it
        defaults to that one). Idempotent — re-recording the same ids won't create duplicates,
        so a re-push stays safe. The next sync links the stories and dependencies to the
        tasks it brings back — only tasks made after the draft task. No person finalised what
        you record, so no profile is applied and nothing is delegated for them: a person
        finalising the plan in canopy does that."""
        return await _call(client.post(f"/draft-plans/{plan_id}/record-push",
                                       {"results": results}))
