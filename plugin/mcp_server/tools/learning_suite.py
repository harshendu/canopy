"""The learning suite, from canopy's side — docs/LEARNING_SUITE.md §2, §3 and §12.

canopy works **standalone** (alone) or **connected** to the learning suite (the
`review-context` plugin and its kits), which then does a stage's reviewing, building and
verifying while canopy keeps the records. An admin switches the link on; a session finds out
which mode it is in with `connect_learning_suite` (the handshake), and
`get_workspace_context.learning_suite` says the same at a glance.

- **The repository map** (core, either mode): `find_projects_for_repo` answers which canopy
  projects a checkout belongs to; `link_repository` adds a repository (and, in a monorepo, its
  path prefixes) to a project.
- **Development profiles** (connected only): which of the suite's kits review a scope's work,
  how hard (effort light | medium | heavy, per stage if need be), what is left out, a floor
  (`minimum`, `required`) and where verify starts the application. `get_dev_profile` reads a
  project's or a task's (a task's comes resolved, with the layers the suite resolves with its
  own); `set_dev_profile` writes one. A project's profile and every floor are people-only: a
  session stages them with `propose_changes` (a `dev_profile` item) and a person applies it.

The skill `working-with-the-learning-suite` is the runbook.
"""

from __future__ import annotations

import httpx

from tools.work import HINTS as WORK_HINTS
from tools.work import SESSION_REF_LIMIT, session_ref

PROFILE_FIELDS = ("effort", "stages", "kits", "skip", "lead", "minimum", "required",
                  "verify_on", "note")

# What to do about each refusal — appended to the error the tool returns.
HINTS: dict[str, str] = {
    **WORK_HINTS,
    "learning_suite_off": "canopy works alone (standalone): the learning-suite link is off, so "
    "there are no development profiles to read or write. Carry on with canopy's own skills; "
    "an admin connects the suite in canopy (Admin → Integrations → Learning suite).",
    "feature_disabled": "An admin switched this surface off in canopy, so canopy works alone "
    "here: carry on without it.",
    "below_floor": "That goes below a floor set above it (`violations` names the floor and the "
    "level that set it). Choose at or above the floor. For one run only, the suite waives it "
    "with --below-floor \"<reason>\"; a person changes the floor itself in canopy.",
    "floor_planners_only": "Only a planner of the project changes a floor (minimum, required). "
    "Stage it with propose_changes (a dev_profile item) for a person to apply.",
    "human_only": "Only a person can do this. For a development profile, stage the change with "
    "propose_changes: an item {\"entity_type\": \"dev_profile\", \"action\": \"update\", "
    "\"entity_id\": <the project's or task's id>, \"payload\": {\"scope_level\": \"project\" | "
    "\"task\", <the fields>}} — a person applies it in canopy.",
    "not_permitted": "Only a planner of the project, or the task's assignee, sets a task's "
    "profile: stage it with propose_changes instead. A waiver is recorded by a planner, the "
    "assignee or the session holding the task's claim, and a token scoped to some projects "
    "works in those alone.",
    "not_project_planner": "Only a planner of the project changes its repositories or applies "
    "its profile changes. Tell the user; the project's owner does it in canopy.",
    "invalid_profile": "The profile has problems (`problems` lists each with its field and "
    "value). Fix them and send it again; `names_checked: false` means canopy checked the form "
    "only, since no handshake has told it the suite's names yet.",
    "invalid_repository": "Name the repository as owner/name (or its git URL).",
    "invalid_paths": "Path prefixes are relative to the repository's root, without `..`; at "
    "most 50.",
    "invalid_vocabulary": "The vocabulary holds names only (letters, digits, - and _), at most "
    "16 KB. Send the suite's names as its catalog lists them.",
    "invalid_rulebook": "The rulebook's link must be an https URL.",
}


def _refusal(exc: httpx.HTTPStatusError) -> dict:
    try:
        detail = exc.response.json().get("detail")
    except ValueError:
        detail = exc.response.text
    out: dict = {"ok": False, "status_code": exc.response.status_code, "error": detail}
    code = detail.get("code") if isinstance(detail, dict) else None
    if code in HINTS:
        out["what_to_do"] = HINTS[code]
    return out


def _gate_off(exc: httpx.HTTPStatusError) -> bool:
    try:
        detail = exc.response.json().get("detail")
    except ValueError:
        return False
    return exc.response.status_code == 403 and isinstance(detail, dict) and (
        detail.get("code") == "feature_disabled"
    )


def register(mcp, client) -> None:
    async def _call(coro) -> dict | list:
        try:
            return await coro
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (400, 403, 404, 409, 422):
                return _refusal(exc)
            raise

    @mcp.tool
    async def connect_learning_suite(
        suite_name: str,
        suite_version: str,
        contract: str,
        vocabulary: dict | None = None,
        rulebook: str | None = None,
        repo: str | None = None,
        paths: list[str] | None = None,
        session: str | None = None,
    ) -> dict:
        """The handshake: is canopy connected to the learning suite, and for which projects?
        The suite's hub calls this first (any session may). Send the suite's name, version
        and contract version ("2.1"; a suite at 2.0 still connects), its vocabulary (names
        only: `levels`, `stages`, `concerns`, `dimensions`, `sources`, and `kits` as
        {kit: {"lenses": [...], "modes": [...]}}), the rulebook's https link, and the
        checkout's repository (`owner/name`) with the paths the work touches.

        Answers `{"mode": "standalone", "reason": ...}` — `link_off` (an admin has not
        connected the suite), `contract_major` (the two speak different major versions;
        `update` says which side to update) or `gate_off` — and nothing is stored; then work
        alone. Connected, it records the handshake and answers with the repository's
        `projects` (`found_by` repository | code_binding; empty with `plannable` when the
        repository maps to none — ask the user which, and `link_repository` it), the
        person's `rights` per project (plan, approve, delegate), canopy's `vocabulary`
        (stages, document kinds, severities, roles), the feature-gate map and the token's
        scope. `vocabulary_change` lists the names the suite lost or added since the last
        handshake."""
        body: dict = {
            "suite": {"name": suite_name, "version": suite_version},
            "contract": contract,
            "vocabulary": vocabulary,
            "rulebook": rulebook,
            "repo": repo,
            "paths": paths or [],
            "session": ((session or "").strip()[:SESSION_REF_LIMIT] or session_ref(client)
                        or None),
        }
        try:
            return await client.post("/integrations/learning-suite/handshake",
                                      {k: v for k, v in body.items() if v is not None})
        except httpx.HTTPStatusError as exc:
            if _gate_off(exc):
                return {"mode": "standalone", "reason": "gate_off"}
            if exc.response.status_code == 404:  # a canopy without the link
                return {"mode": "standalone", "reason": "not_available"}
            if exc.response.status_code in (400, 403, 409, 422):
                return _refusal(exc)
            raise

    @mcp.tool
    async def find_projects_for_repo(repo: str, paths: list[str] | None = None) -> list | dict:
        """Which canopy projects a repository's code belongs to (`owner/name`, or its git
        URL), among those you may see: the repository map first — with `paths` (the files
        the work touches), a mapping whose path prefixes cover them wins, the project's
        primary repository first — then the components' code bindings. Each with `found_by`
        (repository | code_binding). Empty: the repository is not mapped yet."""
        params: dict = {"repo": repo}
        if paths:
            params["path"] = list(paths)
        return await _call(client.get("/repositories/projects", params=params))

    @mcp.tool
    async def link_repository(
        project_id: int, repo: str, paths: list[str] | None = None, primary: bool | None = None
    ) -> dict:
        """Add a repository to a project's repository map (a planner of the project), so
        `find_work(repo=…)`, the handshake and `find_projects_for_repo` find the project
        from a checkout. `paths`: the project's path prefixes in a monorepo (none = the whole
        repository); linking a repository already mapped adds the new prefixes. `primary`
        marks the project's main repository."""
        body: dict = {"repo": repo, "paths": paths or []}
        if primary is not None:
            body["is_primary"] = primary
        return await _call(client.post(f"/projects/{project_id}/repositories", body))

    @mcp.tool
    async def get_dev_profile(
        task_id: int | None = None, project_id: int | None = None, feature: str | None = None
    ) -> dict:
        """A development profile (connected only). For a task: its profile resolved over the
        task, its feature and its project (`effective`, `from` each value's level,
        `violations` below a floor, `raised` up to one) with the `layers` themselves, which
        the suite resolves with its own (the command, the session, the repository, the
        install). For a project, or a feature (its key, e.g. PAY-F3, or id): its own profile.
        `unknown` lists names the suite's last vocabulary lacks; with `names_checked: false`
        no handshake has told canopy the suite's names yet."""
        if task_id is not None:
            return await _call(client.get(f"/tasks/{task_id}/dev-profile/effective"))
        if feature:
            return await _call(client.get(f"/lifecycle/features/{feature}/dev-profile"))
        if project_id is not None:
            return await _call(client.get(f"/projects/{project_id}/dev-profile"))
        return {"ok": False, "error": "Name a task_id, a feature or a project_id."}

    @mcp.tool
    async def set_dev_profile(
        task_id: int | None = None,
        project_id: int | None = None,
        feature: str | None = None,
        effort: str | None = None,
        stages: dict | None = None,
        kits: list[str] | None = None,
        skip: list[str] | None = None,
        lead: str | None = None,
        minimum: str | dict | None = None,
        required: list[str] | None = None,
        verify_on: list[str] | None = None,
        note: str | None = None,
        clear: list[str] | None = None,
        remove: bool = False,
    ) -> dict:
        """Set a task's, a feature's (its key or id) or a project's development profile;
        connected only. Each field you pass replaces that field whole; `clear` names fields
        to unset; `remove` deletes the profile. A feature's `stages` efforts also decide which
        of its exit checks block (heavy: a record blocks until a person waives it). Fields: `effort` (light | medium | heavy); `stages` ({"review": "heavy"});
        `kits` (the kits allowed; [] allows none); `skip` (kits, `<kit>.<lens>`, concerns,
        dimensions, `path:`, `component:`, `source:`, `stage:` names); `lead` (a kit);
        `minimum` (a level, or a level per stage) and `required` (names a lower level may not
        skip) — the floor; `verify_on` (target names, `anywhere`, `machine:<name>`, `url`);
        `note` (why, in a line).

        Who may: a task's planner or its assignee, a feature's planner or its owner, above
        the floor. A project's profile and any floor are people-only: an agent token gets
        `human_only` — stage it with propose_changes (a `dev_profile` item) instead. A choice
        below a floor set above it is refused (`below_floor`)."""
        named = [x for x in (task_id, project_id, feature) if x is not None and x != ""]
        if len(named) != 1:
            return {"ok": False,
                    "error": "Name exactly one of task_id, feature and project_id."}
        if task_id is not None:
            path = f"/tasks/{task_id}/dev-profile"
        elif feature:
            path = f"/lifecycle/features/{feature}/dev-profile"
        else:
            path = f"/projects/{project_id}/dev-profile"
        if remove:
            result = await _call(client.delete(path))
            return {"ok": True, "removed": True} if result == {} else result
        given = {"effort": effort, "stages": stages, "kits": kits, "skip": skip, "lead": lead,
                 "minimum": minimum, "required": required, "verify_on": verify_on,
                 "note": note}
        body: dict = {k: v for k, v in given.items() if v is not None}
        unknown = [name for name in (clear or []) if name not in PROFILE_FIELDS]
        if unknown:
            return {"ok": False, "error": f"Unknown fields to clear: {', '.join(unknown)}.",
                    "fields": list(PROFILE_FIELDS)}
        for name in clear or []:
            body[name] = None
        if not body:
            return {"ok": False, "error": "Nothing to set: pass a field, `clear` or `remove`."}
        return await _call(client.put(path, body))

    @mcp.tool
    async def record_profile_waiver(
        task_id: int, reason: str, violations: list[dict] | None = None
    ) -> dict:
        """Record that a run on this task went below its profile's floor, waived for that run
        (the suite's `--below-floor "<reason>"`); connected only. canopy keeps it on the
        task's timeline as a `profile_waived` event, and the retrospective counts it. Send the
        reason as given and the violations as the suite reported them (field, stage, value,
        floor). It records; it changes no profile."""
        body: dict = {"reason": reason, "violations": violations or []}
        ref = session_ref(client)
        if ref:
            body["session"] = ref
        return await _call(client.post(f"/tasks/{task_id}/dev-profile/waivers", body))
