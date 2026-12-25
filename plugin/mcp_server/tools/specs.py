"""Spec-driven development tools: capture intent as stories and acceptance criteria, link the
work, and record each criterion's verdict with its evidence.

Requirements are records (docs/LEARNING_SUITE.md §5). A spec holds **stories** (`S-1`: a
title and "As a …, I want …, so that …"); each acceptance criterion belongs to a story, or to
none (feature-wide: performance, security, accessibility), and carries a reference
(`AC-2.1`), a kind, a priority and where the design meets it (`design_ref`, which the
feature's `criteria_mapped` check reads). A verdict is recorded with its evidence and kept in
the criterion's history; get_spec shows each criterion's latest changes. Finalising a draft
plan gives each story its task. The creates take `client_ref`: a create sent twice makes one record, and the
second answer says `existing: true`.
"""

from __future__ import annotations

from tools.lifecycle import answer, feature_id_for, with_client_ref

# What to do about each refusal of the spec tools (beside the lifecycle's hints).
HINTS: dict[str, str] = {
    "ref_taken": "That reference is already used on this spec (get_spec lists them): leave "
    "`ref` out to get the next one, or choose another.",
    "invalid_ref": "A reference is letters, digits, '.', '_', ':', '/' or '-' (S-2, AC-2.1).",
    "invalid_story": "Name a story of this spec: get_spec lists its stories with their ids.",
    "invalid_task": "A story's task is a leaf task of the spec's project that implements no "
    "other spec.",
    "invalid_field": "A field is wrong (`field` names it): a priority is must, should or "
    "could; a kind functional or non_functional; evidence_url an http(s) link of up to 2048 "
    "characters, a note up to 4000 characters, up to 100 case references of 1 to 128 "
    "characters each.",
    "planner_only": "Only a planner changes a criterion's story, reference, kind, priority or "
    "design reference. Record the verdict with record_criterion_evidence, and tell the user "
    "what should change.",
    "human_only": "Waiving a criterion, or changing one a person waived, is a person's "
    "decision: record met or unmet with what showed it, and tell the user why it might be "
    "waived (a note on the criterion, or in the chat). They waive it in canopy.",
    "nothing_to_change": "Pass a field to change (the tool's description lists them).",
    "not_initiative_lead": "A spec's stories, a story's task and its criteria' structure are "
    "planned by whoever plans the spec's project (its owner, its initiative's owners, its "
    "team's directors), and the project of a task linked or unlinked. Verdicts, evidence and "
    "a criterion's text stay yours: record them, and tell the user what should change.",
}

_CLEARABLE = {"story_id", "priority", "design_ref", "verification", "ref"}
_STORY_NOTHING = ("Pass what changes: title, as_a/i_want/so_that or narrative, ref, priority, "
                  "sort_order, task_id, or clear_task=true. get_spec shows the story as it "
                  "is.")
_CRITERION_NOTHING = ("Pass what changes: status, text, verification, story_id, ref, kind, "
                      "priority or design_ref, or `clear`. To record a verdict with what "
                      "showed it, use record_criterion_evidence.")
_CRITERION_CLEAR = (f"`clear` takes only {', '.join(sorted(_CLEARABLE))}; to change another "
                    "field, pass its new value.")


def _given(body: dict) -> dict:
    return {k: v for k, v in body.items() if v is not None}


def _local_refusal(code: str, message: str, what_to_do: str, **extra: object) -> dict:
    """A refusal the tool makes before calling canopy, in the form canopy's own take (a 422
    with the route's kind of detail), so a session reads both the same way."""
    return {"ok": False, "status_code": 422,
            "error": {"code": code, "message": message, **extra}, "what_to_do": what_to_do}


def register(mcp, client) -> None:
    async def _call(coro) -> dict:
        return await answer(coro, HINTS)

    @mcp.tool
    async def list_specs(project_id: int | None = None, status: str | None = None) -> list[dict]:
        """List specs. Filter by project_id and/or status (draft | approved | in_progress |
        verified | archived)."""
        params: dict = {}
        if project_id is not None:
            params["project_id"] = project_id
        if status:
            params["status"] = status
        return await client.get("/specs", params=params or None)

    @mcp.tool
    async def create_spec(
        project_id: int,
        title: str,
        problem: str,
        context: str | None = None,
        out_of_scope: str | None = None,
        source_url: str | None = None,
        adr_id: int | None = None,
        owner_engineer_id: int | None = None,
        feature: str | None = None,
        feature_id: int | None = None,
        client_ref: str | None = None,
    ) -> dict:
        """Create a spec — intent as the source of truth for a slice of work. `problem` states
        what/why; add its stories with add_spec_story and explicit, checkable acceptance
        criteria with add_spec_criterion. Link the governing decision via adr_id and the
        PRD/design via source_url (the doc graph holds the richer link set). `feature` (its
        key, e.g. PAY-F3, or id) or `feature_id` makes this the feature's requirements: its
        exit checks read the spec's stories and criteria. `client_ref`: a create sent twice
        makes one spec."""
        found = await feature_id_for(client, feature if feature is not None else feature_id)
        if isinstance(found, dict):
            return found
        body = {
            "project_id": project_id,
            "title": title,
            "problem": problem,
            "context": context,
            "out_of_scope": out_of_scope,
            "source_url": source_url,
            "adr_id": adr_id,
            "owner_engineer_id": owner_engineer_id,
            "feature_id": found,
        }
        return await _call(client.post("/specs", with_client_ref(body, client_ref)))

    @mcp.tool
    async def get_spec(spec_id: int, history: bool = True) -> dict:
        """The self-audit bundle for a spec: its stories (each with its task's key once the
        plan made it), its acceptance criteria (each with its story, reference, kind,
        effective priority, design reference, verdict and evidence, and its `history`: its
        latest 5 verdict and evidence changes, oldest first, with who set it — `actor_kind`
        agent is a session acting for the person `user_id` — when, and what showed it;
        `history_omitted` counts the earlier ones, which canopy keeps), the tasks
        implementing it (Task.spec_id), and computed readiness (criteria_met /
        criteria_total, acceptance_ratio). The evidence here is a summary, so the bundle
        stays small: a note is cut to 280 characters (`evidence_note_cut`), case references
        are a count (`case_refs_count`), and links are kept — an event's is left to the
        criterion when it is its current link (`evidence_url_current`). canopy keeps the
        whole evidence (the UI's history shows it). Read this to judge each criterion
        against the implementation, then record verdicts with record_criterion_evidence
        (evidence you leave out is kept). history=false leaves the histories out."""
        return await _call(client.get(f"/specs/{spec_id}",
                                      params=None if history else {"history": "false"}))

    @mcp.tool
    async def set_spec_status(spec_id: int, status: str) -> dict:
        """Set a spec's status: draft | approved | in_progress | verified | archived. Mark
        `verified` only once every acceptance criterion is met."""
        return await _call(client.patch(f"/specs/{spec_id}", {"status": status}))

    @mcp.tool
    async def add_spec_story(
        spec_id: int,
        title: str,
        as_a: str | None = None,
        i_want: str | None = None,
        so_that: str | None = None,
        narrative: str | None = None,
        ref: str | None = None,
        priority: str | None = None,
        task_id: int | None = None,
        client_ref: str | None = None,
    ) -> dict:
        """Add a story to a spec: a slice of the feature a person can use, with its title and
        its narrative from `as_a` (the role), `i_want` (the capability) and `so_that` (the
        reason) — or the whole `narrative` in your words. Its reference is the next `S-<n>`
        unless you give `ref`; priority is must (default), should or could. A story gets its
        task when its draft plan is finalised (add_draft_task with story_id), or name an
        existing leaf task with `task_id`. Then add its criteria with add_spec_criterion
        (story_id). For who may plan the project. `client_ref`: a create sent twice makes one
        story."""
        body = _given({"title": title, "as_a": as_a, "i_want": i_want, "so_that": so_that,
                       "narrative": narrative, "ref": ref, "priority": priority,
                       "task_id": task_id})
        return await _call(client.post(f"/specs/{spec_id}/stories",
                                       with_client_ref(body, client_ref)))

    @mcp.tool
    async def update_spec_story(
        story_id: int,
        title: str | None = None,
        as_a: str | None = None,
        i_want: str | None = None,
        so_that: str | None = None,
        narrative: str | None = None,
        ref: str | None = None,
        priority: str | None = None,
        sort_order: int | None = None,
        task_id: int | None = None,
        clear_task: bool = False,
    ) -> dict:
        """Change a story: its title, its narrative (from `as_a`/`i_want`/`so_that`, or the
        whole `narrative`), reference, priority, order, or its task (`task_id`, a leaf task of
        the spec's project; `clear_task=true` takes the task away — the task stays). Only the
        arguments you pass change. For who may plan the project."""
        body = _given({"title": title, "as_a": as_a, "i_want": i_want, "so_that": so_that,
                       "narrative": narrative, "ref": ref, "priority": priority,
                       "sort_order": sort_order, "task_id": task_id})
        if clear_task:
            body["task_id"] = None
        if not body:
            return _local_refusal("nothing_to_change",
                                  "Nothing to change: pass a field to change.", _STORY_NOTHING)
        return await _call(client.patch(f"/spec-stories/{story_id}", body))

    @mcp.tool
    async def add_spec_criterion(
        spec_id: int,
        text: str,
        verification: str | None = None,
        sort_order: int = 0,
        story_id: int | None = None,
        ref: str | None = None,
        kind: str | None = None,
        priority: str | None = None,
        design_ref: str | None = None,
        client_ref: str | None = None,
    ) -> dict:
        """Add one acceptance criterion to a spec — a single checkable statement of done.
        `story_id` makes it that story's (the story's sign-off checks it); without one it is
        feature-wide (performance, security, accessibility: checked at the feature's verify
        stage). Its reference is the next `AC-<story>.<n>` (`AC-0.<n>` feature-wide) unless you
        give `ref`; `kind` is functional (default) or non_functional; `priority` must, should
        or could (unset: the story's); `design_ref` names where the design meets it (a
        section, a decision `D-1`). `verification` notes how it will be checked (a test, a
        fitness function, a demo). For who may plan the project. `client_ref`: a create sent twice makes
        one criterion."""
        body = _given({"text": text, "verification": verification, "sort_order": sort_order,
                       "story_id": story_id, "ref": ref, "kind": kind, "priority": priority,
                       "design_ref": design_ref})
        return await _call(client.post(f"/specs/{spec_id}/criteria",
                                       with_client_ref(body, client_ref)))

    @mcp.tool
    async def update_spec_criterion(
        criterion_id: int,
        status: str | None = None,
        text: str | None = None,
        verification: str | None = None,
        story_id: int | None = None,
        ref: str | None = None,
        kind: str | None = None,
        priority: str | None = None,
        design_ref: str | None = None,
        clear: list[str] | None = None,
    ) -> dict:
        """Change a criterion, or record a bare verdict. status: open | met | unmet (with
        evidence, prefer record_criterion_evidence); `waived` is a person's: a session that
        waives a criterion, or changes one a person waived (its verdict, evidence, text or
        fields), gets `human_only`. Add a short `verification` note saying how you checked it
        (test name, fitness function, observed behavior). Its story, reference, kind, priority
        and design reference are a planner's to change; `clear` empties fields (story_id makes
        it feature-wide; priority falls back to the story's; design_ref, verification, ref).
        Only the arguments you pass change."""
        payload = _given({"status": status, "text": text, "verification": verification,
                          "story_id": story_id, "ref": ref, "kind": kind,
                          "priority": priority, "design_ref": design_ref})
        unknown = sorted(set(clear or []) - _CLEARABLE)
        if unknown:
            return _local_refusal(
                "invalid_field", f"Cannot clear {', '.join(unknown)}: clear only "
                f"{', '.join(sorted(_CLEARABLE))}.", _CRITERION_CLEAR, field="clear")
        for field in clear or []:
            payload[field] = None
        if not payload:
            return _local_refusal("nothing_to_change",
                                  "Nothing to change: pass a field to change.",
                                  _CRITERION_NOTHING)
        return await _call(client.patch(f"/criteria/{criterion_id}", payload))

    @mcp.tool
    async def record_criterion_evidence(
        criterion_id: int,
        verdict: str,
        evidence_url: str | None = None,
        note: str | None = None,
        case_refs: list[str] | None = None,
        client_ref: str | None = None,
    ) -> dict:
        """Record a criterion's verdict with what showed it: verdict met | unmet | open
        (`waived` is a person's: a session gets `human_only`, as it does for any change to a
        criterion a person waived); `evidence_url` an http(s) link (an evidence folder, a
        report, a CI run; up to 2048 characters), `note` a line on how it was checked (up to
        4000 characters), `case_refs` the validation cases (V-3; up to 100, each up to 128
        characters). The criterion keeps each change in its history, with who set it
        (get_spec shows the latest); evidence you leave out stays as it was.
        Contributors and their sessions may. `client_ref`: the same verdict sent twice is
        recorded once."""
        body = _given({"verdict": verdict, "evidence_url": evidence_url, "note": note,
                       "case_refs": case_refs})
        return await _call(client.post(f"/criteria/{criterion_id}/evidence",
                                       with_client_ref(body, client_ref)))

    @mcp.tool
    async def link_task_to_spec(task_id: int, spec_id: int) -> dict:
        """Link a task to the spec it implements (intent → work traceability). Sets Task.spec_id
        so the spec's self-audit can see the implementing work. For a spec with stories, give
        the story its task instead (update_spec_story task_id): a task delivers its story's
        criteria."""
        return await _call(client.patch(f"/tasks/{task_id}", {"spec_id": spec_id}))
