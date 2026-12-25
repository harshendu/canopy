"""Change-proposal tools + session orientation.

These are the plugin's **review-first write lane**: instead of mutating canopy directly,
a session stages a `propose_changes` batch (with per-item provenance — which Slack
thread / email / meeting / ticket the fact came from) and hands the human a review URL.
Applying is deliberately **not** exposed as a tool and the API endpoint is human-only,
so the change can only land when a person reviews and commits it in the canopy UI.

The review is a **conversation**, not a one-shot hand-off: while the human looks at the
proposal in the UI they can ask this session for changes ("push the pentest a week, drop
the vendor risk"). `revise_proposal` amends the open proposal in place — their page
updates live — and `preview_proposal` tells you what it does to the plan as a whole, so
you can answer "what does that do to the finish date?" before they click Apply.

`get_workspace_context` is the orientation verb every canopy session should start with:
who am I, what's my persona (function) and token scope, which projects/initiatives exist,
what's already awaiting review, and where the dashboard lives.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import httpx

if TYPE_CHECKING:
    from client import CanopyClient


def _dashboard_base() -> str:
    """Where the canopy React dashboard lives (for review links shown to the user).

    CANOPY_DASHBOARD_URL wins; otherwise fall back to the API origin (correct in
    production, where one origin serves both the app and /api)."""
    base = (
        os.environ.get("CANOPY_DASHBOARD_URL")
        or os.environ.get("CANOPY_API_BASE_URL")
        or "http://localhost:8000"
    )
    return base.rstrip("/")


def _review_url(proposal_id: int | None = None) -> str:
    return f"{_dashboard_base()}/reviews" + (f"/{proposal_id}" if proposal_id else "")


async def _agent_context(client: CanopyClient, session: dict, context: dict) -> dict | None:
    """The agent work queue at a glance (docs/AGENT_EXECUTION.md §14.1): this token's scope,
    the claims it holds — each marked `this_session` (resume those first; a person's sessions
    share their token, so the others are another session's; None when this server cannot tell)
    — the reviews and QA checks on other people's tasks this token may take, the gates the
    person may decide, and the projects whose intake is on. None when the `ai.work_queue`
    feature is off."""
    from tools.work import split_claims  # here: tools.work imports this module

    features = context.get("features") or {}
    if isinstance(features, dict) and features.get("ai.work_queue") is False:
        return None
    try:
        claims = await client.get("/work/claims", params={"mine": "true", "state": "active"})
    except httpx.HTTPStatusError:
        return None
    try:
        gates = await client.get("/gates", params={"mine": "true"})
    except httpx.HTTPStatusError:
        gates = []
    try:
        available = await client.get("/work/available", params={"limit": 5})
    except httpx.HTTPStatusError:
        available = {}  # an older backend
    token = session.get("agent_token") or {}
    mine, _others, known = split_claims(client, claims)
    return {
        "token_roles": token.get("roles") or [],
        "token_project_ids": token.get("project_ids") or [],
        "max_active_claims": token.get("max_active_claims", 1),
        "active_claims": [
            {"claim_id": c.get("id"), "task_id": c.get("task_id"), "role": c.get("role"),
             "stage": c.get("stage"), "lease_expires_at": c.get("lease_expires_at"),
             "this_session": (c in mine) if known else None}
            for c in claims
        ],
        "can_take": {
            "total": available.get("total", 0),
            "items": [
                {"task_id": i.get("task_id"), "key": i.get("key"), "name": i.get("name"),
                 "project_key": i.get("project_key"), "stage": i.get("stage"),
                 "role": i.get("role"), "built_by": i.get("built_by"),
                 "waiting_since": i.get("waiting_since"), "named": i.get("named")}
                for i in available.get("items", [])
            ],
            **({"at_claim_limit": True} if available.get("at_claim_limit") else {}),
        },
        "gates_waiting_on_user": [
            {"gate_id": g.get("id"), "kind": g.get("kind"), "task_key": g.get("task_key"),
             "title": g.get("title"), "age_hours": g.get("age_hours"),
             "review_url": f"{_dashboard_base()}/reviews/gates/{g.get('id')}"}
            for g in gates[:20]
        ],
        "intake_on": [
            {"id": p.get("id"), "key": p.get("key"), "intake": p.get("agent_intake")}
            for p in context.get("projects", [])
            if p.get("agent_intake") in ("on", "paused")
        ],
        "how": "Resume this session's active claim first (`this_session: true`: get_work_brief, "
        "then continue); a claim with `this_session: false` is another of your sessions' — leave "
        "it; `null` means this server cannot tell, so continue one only if this conversation "
        "claimed it. Otherwise find_work / claim_work for a role — see the working-the-queue "
        "skill. `can_take`: reviews and checks on other people's tasks that are open to this "
        "person; offer them, and take one (claim_work with its role and task_id) only when "
        "asked.",
    }


async def _learning_suite(client: CanopyClient, context: dict) -> dict:
    """Whether canopy works with the learning suite (docs/LEARNING_SUITE.md §10.4): the mode,
    the reason when standalone (link_off | gate_off | not_available), the contract's version
    and the link to the suite's knowledge home."""
    features = context.get("features") or {}
    if isinstance(features, dict) and features.get("integrations.learning_suite") is False:
        return {"mode": "standalone", "reason": "gate_off"}
    try:
        link = await client.get("/integrations/learning-suite")
    except httpx.HTTPStatusError as exc:
        reason = "gate_off" if exc.response.status_code == 403 else "not_available"
        return {"mode": "standalone", "reason": reason}
    out: dict = {"mode": link.get("mode", "standalone"), "contract": link.get("contract")}
    if link.get("reason"):
        out["reason"] = link.get("reason")
    if link.get("rulebook_url"):
        out["rulebook"] = link.get("rulebook_url")
    if out["mode"] == "connected":
        out["how"] = ("A brief's learning block names the suite's command for your role; "
                      "see the skill working-with-the-learning-suite.")
    return out


async def _features(client: CanopyClient, context: dict) -> dict | None:
    """The feature lifecycle at a glance (docs/LEARNING_SUITE.md §10.4): each project's live
    features by stage with the number waiting on a person, and the features that wait on
    this user. None when features (planning.lifecycle) are off."""
    gates = context.get("features") or {}
    if isinstance(gates, dict) and gates.get("planning.lifecycle") is False:
        return None
    try:
        summary = await client.get("/lifecycle/summary")
    except httpx.HTTPStatusError:
        return None  # gated off, or an older backend without features
    return {
        "projects": summary.get("projects", []),
        "waiting_for_you": summary.get("waiting_for_you", []),
        "how": "get_feature shows a feature's exit checks and next step; see the skill "
               "working-a-feature.",
    }


def _compact_impact(preview: dict) -> dict:
    """The preview minus the two full Gantt payloads — everything needed to *narrate* the
    change (finish-date movement, which tasks are added / edited / pushed, apply-readiness)
    without flooding the context with every task row."""
    projects = []
    for project in preview.get("projects", []):
        slim = {k: v for k, v in project.items() if k not in ("current", "proposed")}
        slim["milestones"] = [
            m for m in project.get("milestones", []) if m.get("kind") != "unchanged"
        ]
        projects.append(slim)
    return {
        "can_apply": preview.get("can_apply"),
        "issues": preview.get("issues", []),
        "included": preview.get("included"),
        "excluded": preview.get("excluded"),
        "counts": preview.get("counts", {}),
        "projects": projects,
    }


# What to do about a refused stage — appended to the refusal `propose_changes` returns.
STAGE_HINTS: dict[str, str] = {
    "invalid_items": "`errors` names each item that failed (by index) and why: fix those and "
    "stage again.",
    "duplicate_binding": "Two items bind the same code (component, repository, connection and "
    "glob, once normalised): list each binding once.",
    "binding_exists": "The component is bound there already: leave the item out. To change "
    "its module prefix, a person removes the binding first.",
    "not_a_code_connection": "A binding names code: give the repository (owner/name) or a "
    "GitHub connection, not a tracker's.",
}


def _stage_refused(exc: httpx.HTTPStatusError) -> dict:
    """canopy's refusal, as the other tools return one: its status, its detail (code and
    message, or each item's error) and what to do."""
    try:
        detail = exc.response.json().get("detail")
    except ValueError:
        detail = exc.response.text
    out: dict = {"ok": False, "status_code": exc.response.status_code, "error": detail}
    code = detail.get("code") if isinstance(detail, dict) else None
    if code in STAGE_HINTS:
        out["what_to_do"] = STAGE_HINTS[code]
    return out


def register(mcp, client) -> None:
    @mcp.tool
    async def propose_changes(
        scope_level: str,
        scope_id: int,
        title: str,
        items: list[dict],
        summary: str | None = None,
        origin: str | None = None,
        source_doc_id: int | None = None,
        source_doc_version: str | None = None,
    ) -> dict:
        """Stage a batch of canopy changes for **human review** — the default way to write
        anything you inferred (from Slack/email/meetings/Jira/GitHub/docs) rather than were
        explicitly told, and for any multi-entity or schedule-shaping edit. Nothing touches
        the live plan until a person applies it in the canopy UI; always show the returned
        `review_url` to the user.

        `scope_level` is "project" or "initiative"; every item must stay inside that scope.
        Each item: `{"entity_type": ..., "action": ..., "payload": {...}}` plus optional
        `entity_id` (required for update/resolve), `ref`, `reason`, `source_kind`,
        `source_label`, `source_url`.

        - `entity_type`: task | dependency | milestone | blocker | risk | outcome |
          decision | doc_reference | doc_link | rule | dev_profile | feature | code_binding.
          `action`: create | update | resolve (blockers only).
        - `code_binding` (create only): where a component lives in code, as the learning
          suite learnt it — `{"component_id": 4, "repo": "acme/pay" (or "connection_id"),
          "path_glob": "services/refunds/**", "module_prefix": "app.refunds" (optional)}`; a
          person applies it, and a component already bound there is refused.
        - `dev_profile` (update only; the learning suite connected): a project's or a task's
          development profile — `entity_id` is the project's or the task's id, and the payload
          `{"scope_level": "project" | "task", <the fields to set: effort, stages, kits,
          skip, lead, minimum, required, verify_on, note; null clears one>}`. How a session
          changes a project's profile or any floor, which are people-only.
        - `rule` (create only, project scope): a working agreement suggested by recurring
          review notes (`suggest_rules`) — key, title, body, kind (guidance | attestation),
          enforcement, roles, tags, paths; a person accepts it.
        - `doc_link` (create): link a tracked design doc to the work it serves —
          `{"doc_id": 12 | "doc_ref": "<a doc_reference item's ref>", "entity_type": "task" |
          "decision" | "milestone" | "spec" | "risk" | "outcome" | …, "entity_id": 7 |
          "entity_ref": "<a ref created in this proposal>", "relation": "basis" | "gate" |
          "reference"}`. A `doc_reference` item takes `visibility` (users | org | public — a
          Claude doc must be shared in Claude).
        - Payload fields mirror the create/update APIs (task: name, duration, type,
          parent_id, constraint_start, deadline, assignee_engineer_id, tags, estimate_*;
          dependency: predecessor_id, successor_id, type, lag; blocker: task_id, reason,
          category, severity, needed_by; risk/outcome/doc_reference: their usual fields —
          scope defaults to the proposal's scope). A task `status` (a column of the
          project's workflow) is stageable only on canopy-owned tasks; a task mirrored from a
          tracker (`status_owner` is not "canopy") is refused — its status belongs there.
        - **Moving work in time:** a task's dates are *computed* by the scheduler from
          durations + dependencies, so to move it change `duration`, add a `dependency`,
          or set `constraint_start` ("start no earlier than", YYYY-MM-DD). Staging `start`
          has no lasting effect — the replan overwrites it.
        - People fields (`assignee_engineer_id`, `owner_engineer_id`, …) must be real
          engineer ids (`list_engineers`).
        - **Refs:** give a create item `"ref": "t1"`, then point later items at it with
          `parent_ref` / `predecessor_ref` / `successor_ref` / `task_ref` — so one proposal
          can stage "create phase → create tasks under it → wire dependencies".
        - **Provenance:** set `source_kind` (slack | email | calendar | meeting | jira |
          github | drive | document | chat), `source_label`, and `source_url` on every item
          you derived from an external source — the reviewer sees where each change came from.
        - `reason`: one line on *why* this change (shown beside the diff).
        - **From a design doc:** pass `source_doc_id` + `source_doc_version` (the version you
          read) when the batch comes from a tracked design doc; the reviewer sees "from <doc>,
          <version>" and a warning if the doc moved on before they apply.

        Validation is strict: a refusal comes back as `{"ok": false, "status_code", "error"}`
        with canopy's detail — 400 `invalid_items` lists each item's error, a 422 names a
        code (`duplicate_binding`, `binding_exists`, …) — fix and restage. Returns the
        staged proposal (id, items) plus `review_url`. Follow up with `preview_proposal`
        to tell the user what the batch does to the plan (finish date, knock-on shifts),
        and use `revise_proposal` — not a second proposal — when they ask for changes.
        """
        try:
            proposal = await client.post(
                "/proposals",
                {
                    "scope_level": scope_level,
                    "scope_id": scope_id,
                    "title": title,
                    "summary": summary,
                    "origin": origin or "claude-session",
                    "items": items,
                    "source_doc_id": source_doc_id,
                    "source_doc_version": source_doc_version,
                },
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (400, 403, 404, 409, 422):
                return _stage_refused(exc)
            raise
        proposal["review_url"] = _review_url(proposal.get("id"))
        return proposal

    @mcp.tool
    async def list_proposals(
        scope_level: str | None = None,
        scope_id: int | None = None,
        status: str | None = None,
    ) -> list[dict]:
        """List change proposals, newest first (filter by scope and/or status:
        open | applied | rejected | withdrawn). Use status="open" to see what still awaits
        human review; a `rejected` proposal's `review_note` says why — read it before
        restaging."""
        params: dict = {}
        if scope_level is not None:
            params["scope_level"] = scope_level
        if scope_id is not None:
            params["scope_id"] = scope_id
        if status is not None:
            params["status"] = status
        rows = await client.get("/proposals", params=params or None)
        for row in rows:
            row["review_url"] = _review_url(row.get("id"))
        return rows

    @mcp.tool
    async def get_proposal(proposal_id: int) -> dict:
        """A proposal's full review state: status, items (payload, provenance, stage-time
        `before` snapshot, live `current` values, `stale` flag, per-item errors), the
        reviewer's `review_note`, the `review_url`, and `lookups` (display names for the
        ids the items mention — say "Dana Lee", not "engineer 14").

        It also shows what the **reviewer has done so far** in the UI: `excluded: true`
        items are ones they vetoed, and `overrides` are values they hand-edited (layered
        over your `payload`). Read this before revising so you build on their edits rather
        than fighting them. `revision` / `revision_note` track in-place revisions.

        Check this after staging to learn the human's verdict: `applied` (done — items carry
        `applied_entity_id`), `rejected` (read `review_note`, adjust, restage), or still
        `open` (remind the user where to review). There is deliberately no apply tool —
        committing a proposal happens in the canopy UI, by a person.
        """
        proposal = await client.get(f"/proposals/{proposal_id}")
        proposal["review_url"] = _review_url(proposal_id)
        return proposal

    @mcp.tool
    async def preview_proposal(proposal_id: int, include_plan: bool = False) -> dict:
        """What the plan looks like **before vs after** an open proposal — the same
        current/proposed picture the reviewer toggles in the UI, as data you can narrate.
        A pure simulation (nothing is written) that honours the reviewer's exclusions and
        inline edits, using the same scheduler an apply would.

        Returns, per affected project: `end_current` → `end_proposed` and
        `end_delta_days` (calendar days the finish moves), critical-path task counts,
        `task_changes` (each task `added` by the proposal, `edited` by an item, or
        `shifted` as a knock-on — with before/after dates and the `item_ids` behind it),
        changed `milestones`, `new_deadline_misses`, plus overall `counts` and
        `can_apply` / `issues` (whether Apply would succeed right now, and why not — e.g.
        an item depends on one the reviewer excluded, or a dependency cycle).

        Use it to answer "what does this do to my plan?" in plain language (lead with the
        finish date and the biggest pushes) and to check a revision landed as intended.
        Staged tasks that don't exist yet have negative ids. `include_plan=True` adds the
        full current and proposed Gantt (every task) — only when you need task-level detail.
        """
        preview = await client.get(f"/proposals/{proposal_id}/preview")
        result = preview if include_plan else _compact_impact(preview)
        result["review_url"] = _review_url(proposal_id)
        return result

    @mcp.tool
    async def revise_proposal(
        proposal_id: int,
        note: str,
        update_items: list[dict] | None = None,
        add_items: list[dict] | None = None,
        remove_item_ids: list[int] | None = None,
        title: str | None = None,
        summary: str | None = None,
    ) -> dict:
        """Amend an **open** proposal in place — the conversational half of a review. When
        the user is looking at a proposal in the canopy UI and asks for changes ("make the
        pentest 5 days", "drop the vendor risk", "also add a load test after it", "assign
        that to Dana"), call this instead of staging a new proposal: their open page
        updates live and flags what you changed. Still staging — nothing touches the live
        plan, and applying stays a human click in the UI.

        - `note` (required): one line on what this revision changed, in the user's terms —
          it is shown on their screen as the revision lands.
        - `update_items`: `[{"item_id": 12, "payload": {...}, "remove_fields": [...],
          "reason": ...}]`. `payload` is **merged** into the staged payload (pass only what
          changes); `remove_fields` drops keys; `reason` / `source_*` replace the item's.
          An item's entity type, action, and target can't change — remove it and add a
          new one.
        - `add_items`: new items, same shape as `propose_changes` items (refs to handles
          declared anywhere in the proposal work; order is fixed up for you).
        - `remove_item_ids`: drop items entirely. If something else points at a removed
          item's `ref`, remove or re-point that too in the same call.
        - `title` / `summary`: rewrite the header when the proposal's intent shifted.

        Get item ids from `get_proposal` first — and respect what the reviewer already
        did there: a value you rewrite replaces their inline edit of that same field, but
        their other edits and exclusions are kept. Only the proposal's author or a planner
        may revise. A revision that would introduce a validation problem is refused whole
        (400 with per-item errors by `item_id` / `add_index`) and changes nothing.

        Returns the revised proposal plus `impact` — the before/after plan summary
        (see `preview_proposal`) — so you can immediately tell the user what the change
        does, e.g. "Done — that pulls the finish back from Mar 12 to Mar 5."
        """
        body: dict = {"note": note}
        if update_items:
            body["update_items"] = update_items
        if add_items:
            body["add_items"] = add_items
        if remove_item_ids:
            body["remove_item_ids"] = remove_item_ids
        if title is not None:
            body["title"] = title
        if summary is not None:
            body["summary"] = summary
        proposal = await client.post(f"/proposals/{proposal_id}/revise", body)
        proposal["review_url"] = _review_url(proposal_id)
        try:
            preview = await client.get(f"/proposals/{proposal_id}/preview")
            proposal["impact"] = _compact_impact(preview)
        except httpx.HTTPStatusError:
            proposal["impact"] = None  # the revision landed; the impact read did not
        return proposal

    @mcp.tool
    async def withdraw_proposal(proposal_id: int) -> dict:
        """Withdraw an open proposal you staged (e.g. it was superseded or you found an
        error). Only the author or a planner may withdraw; applied/rejected proposals are
        immutable history."""
        return await client.post(f"/proposals/{proposal_id}/withdraw")

    @mcp.tool
    async def get_workspace_context() -> dict:
        """Orient a canopy session — **call this first** in any session that reads or
        writes canopy. Returns:

        - `user` + `function` (their cross-functional persona: engineering | product |
          design | architecture | management | leadership — adapt your altitude to it) and
          `role` (what they may write).
        - `token_scope`: "agent" means this session runs on a bounded token — it can stage
          proposals and do reversible work, but one-way-door/external-write actions
          (applying proposals, accepting one-way-door ADRs, finalising draft plans /
          push-to-Jira, applying a tracking switch, applying scenarios) will 403; route them
          through the human in the UI.
        - `features`: the admin's feature-gate map (skip surfaces that are off).
        - `initiatives` + `projects`: the portfolio to anchor ids against; each project's
          `tracking_mode` says who owns its statuses (native: canopy — `move_task`;
          mirrored: its tracker — read-only here).
        - `trackers`: the work trackers enabled here and what each supports.
        - `open_proposals`: staged changes already awaiting review (don't duplicate them —
          `revise_proposal` an open one instead of staging a near-copy).
        - `agent`: the work queue — this token's roles / project scope, the claims it already
          holds (**resume those before claiming anything new**), `can_take` (how many reviews
          and QA checks on other people's tasks are open to this user, and the first five:
          offer them), the gates waiting on the
          user's decision (tell them; only they can decide, in the UI) and the projects whose
          agent intake is on (null when the queue is switched off).
        - `learning_suite`: whether canopy works with the learning suite (`mode`
          connected) or alone (standalone, with its `reason`), the contract's version and the
          link to the suite's knowledge home (skill `working-with-the-learning-suite`).
        - `lifecycle`: each project's live features by stage and how many wait on a person,
          and `waiting_for_you` (the features waiting on this user: an approval, a one-way
          decision, a plan to finalise, or every check passing so they can move it on — tell
          them; approvals, decisions and plans are only theirs, in canopy). Null when features are off (skill
          `working-a-feature`).
        - `design_docs.checks_due`: tracked design docs a session should open and re-check
          (`get_doc_worklist`; skill `tracking-design-docs`). `design_docs.artifact_sync`:
          whether the organization artifact sync keeps versions/sharing current server-side.
        - `dashboard_url` / `reviews_url`: where to send the user to look and to commit.
        """
        context: dict = {
            "dashboard_url": _dashboard_base(),
            "reviews_url": _review_url(),
        }
        session = await client.get("/auth/session")
        context["user"] = session.get("user")
        context["token_scope"] = session.get("scope", "full")
        features = await client.get("/features")
        context["features"] = features.get("features", features)
        context["projects"] = [
            {
                "id": p.get("id"),
                "key": p.get("key"),
                "name": p.get("name"),
                "initiative_id": p.get("initiative_id"),
                "health": p.get("health"),
                "target_date": p.get("target_date"),
                # native = canopy owns every status (move cards with move_task); mirrored = a
                # tracker owns its tasks' status (read-only here — see get_project_tracking).
                "tracking_mode": p.get("tracking_mode", "native"),
                # off | on | paused — whether delegated tasks here are offered to agents.
                "agent_intake": p.get("agent_intake", "off"),
            }
            for p in await client.get("/projects")
        ]
        try:
            trackers = await client.get("/meta/trackers")
            context["trackers"] = [
                {"provider": t.get("provider"), "label": t.get("label"),
                 "capabilities": t.get("capabilities")}
                for t in trackers.get("trackers", [])
                if t.get("enabled")
            ]
        except Exception:  # an older backend without the tracker catalog
            context["trackers"] = []
        try:
            context["initiatives"] = [
                {
                    "id": i.get("id"),
                    "key": i.get("key"),
                    "name": i.get("name"),
                    "health": i.get("health"),
                    "target_date": i.get("target_date"),
                }
                for i in await client.get("/initiatives")
            ]
        except httpx.HTTPStatusError:
            context["initiatives"] = []  # portfolio.initiatives gated off
        try:
            worklist = await client.get("/docs/worklist", params={"limit": 5})
            context["design_docs"] = {
                # docs a session should open and re-check (`get_doc_worklist`, skill
                # `tracking-design-docs`)
                "checks_due": worklist.get("total", 0),
                "oldest": [
                    {"id": d.get("id"), "title": d.get("title"), "url": d.get("url")}
                    for d in worklist.get("docs", [])
                ],
            }
            try:
                sync = await client.get("/docs/artifact-sync")
                context["design_docs"]["artifact_sync"] = bool(sync.get("available"))
            except httpx.HTTPStatusError:  # an older backend without the sync
                context["design_docs"]["artifact_sync"] = False
        except httpx.HTTPStatusError:
            context["design_docs"] = None  # governance.docs gated off (or an older backend)
        try:
            open_rows = await client.get("/proposals", params={"status": "open"})
            context["open_proposals"] = [
                {
                    "id": r.get("id"),
                    "title": r.get("title"),
                    "scope_label": r.get("scope_label"),
                    "item_count": r.get("item_count"),
                    "review_url": _review_url(r.get("id")),
                }
                for r in open_rows
            ]
        except httpx.HTTPStatusError:
            context["open_proposals"] = []  # ai.proposals gated off
        context["agent"] = await _agent_context(client, session, context)
        context["learning_suite"] = await _learning_suite(client, context)
        context["lifecycle"] = await _features(client, context)
        return context
