"""The feature lifecycle — docs/LEARNING_SUITE.md §4 and §12.

A **feature** (`PAY-F3`) is one idea and what became of it, through nine stages: idea,
requirements, design, plan, build, review, verify, release, learn. Each stage has **exit
checks** canopy computes (`get_feature` shows them with their evidence and the next step):
a `record` check (a record exists or is complete), an `approval` (a person's approval of a
document, or a sign-off) and a `door` (a one-way decision). What a failing check does depends
on its stage's effort — medium standalone; the feature's development profile when the
learning suite is connected:

- light: a record shows; an approval is not asked; a door blocks.
- medium: a record shows; an approval waits for the approval or a "go on"; a door blocks.
- heavy: a record blocks until a person waives it; an approval blocks until approved; a door
  blocks (never waived).

`advance_feature` moves a feature forward when nothing blocks; build, review and verify also
follow its stories on their own (canopy's moves). Waiving a check that blocks, abandoning and
deleting are a person's decisions: an agent token gets `human_only` — tell the user what
blocks and let them decide in canopy. The skill `working-a-feature` is the runbook.
"""

from __future__ import annotations

from urllib.parse import quote

import httpx

from tools.proposals import _dashboard_base

FEATURE_FIELDS = ("title", "idea", "for_whom", "why_now", "size", "owner_engineer_id",
                  "outcome_id", "no_outcome", "epic_task_id", "source_kind", "source_label",
                  "source_url")
STAGES = ("idea", "requirements", "design", "plan", "build", "review", "verify", "release",
          "learn")

# What to do about each refusal — appended to the error the tool returns.
HINTS: dict[str, str] = {
    "exit_checks_failing": "Checks block the move (`checks` lists each with `todo`, what to "
    "do). Do what each `todo` says and advance again. A check with `people_only` is waived by "
    "a person only: tell the user which check blocks and why, and let them decide in canopy "
    "(the feature cockpit). An approval at medium also passes with go_on=true, if the user "
    "said in this chat to go on without it.",
    "human_only": "That is a person's decision (waiving a check that blocks, abandoning or "
    "deleting a feature). Tell the user what you found and let them do it in canopy, in the "
    "feature cockpit.",
    "not_permitted": "Only the feature's owner or a planner of its project changes or moves "
    "it (and sessions acting for them); a viewer adds no ideas; a token scoped to some "
    "projects works in those alone. Tell the user who can.",
    "feature_not_active": "The feature is paused: resume it first (set_feature_state "
    "action=resume), if its owner agrees.",
    "feature_not_paused": "The feature is not paused.",
    "feature_closed": "The feature is closed or abandoned, which is final. Start a new idea "
    "with create_feature if the work comes back.",
    "feature_in_progress": "A feature past its idea stage is abandoned (a person's decision), "
    "not deleted.",
    "not_in_learn": "A feature closes from its learn stage: advance it there first.",
    "invalid_target": "Name a stage: idea, requirements, design, plan, build, review, verify, "
    "release or learn — ahead of the current one to advance, behind it to reopen.",
    "invalid_waiver": "Waive only checks of the stages the move leaves or skips, by their key "
    "(get_feature lists them).",
    "reason_required": "Say why, in a line: the move keeps it in the feature's history.",
    "invalid_field": "A field is wrong (`field` names it): sizes are xs, s, m, l or xl; an "
    "outcome must be a bet of the project or its initiative; an epic a summary task of the "
    "project; a source_url an http(s) link.",
    "epic_taken": "That epic is already another feature's (`feature` names it).",
    "not_found": "No such feature: list_features shows a project's features and their keys.",
    "feature_disabled": "An admin switched that part of canopy off (`error.feature` names its "
    "gate): carry on without it, and tell the user if the work needs it.",
    "learning_suite_off": "A feature's development profile exists only while the learning "
    "suite is connected; standalone, every stage runs at medium.",
    "below_floor": "That goes below a floor set above it (`violations` names it). Choose at "
    "or above the floor; a person changes the floor itself in canopy.",
    "floor_planners_only": "Only a planner of the project changes a floor (minimum, "
    "required). Stage it with propose_changes (a dev_profile item) for a person to apply.",
    "client_ref_taken": "That client_ref already names another record (another person's, or "
    "one somewhere else): choose another reference, or leave it out.",
    "invalid_client_ref": "A client_ref is at most 128 characters: shorten it.",
}


# The namespace of the client references this plugin's creates send (docs/LEARNING_SUITE.md
# §5.4). The learning suite's sessions reach canopy through these tools, so a reference a
# session sends twice answers the record it made the first time (`existing: true`).
CLIENT_NAMESPACE = "learning-suite"


def with_client_ref(body: dict, client_ref: str | None) -> dict:
    """A create's body with its client reference, when one is given."""
    if client_ref:
        body["client_ref"] = client_ref
        body["client_namespace"] = CLIENT_NAMESPACE
    return body


def _refusal(exc: httpx.HTTPStatusError, hints: dict[str, str] | None = None,
             fallback: str | None = None) -> dict:
    try:
        detail = exc.response.json().get("detail")
    except ValueError:
        detail = exc.response.text
    out: dict = {"ok": False, "status_code": exc.response.status_code, "error": detail}
    code = detail.get("code") if isinstance(detail, dict) else None
    table = {**HINTS, **(hints or {})}
    if code == "feature_disabled" and isinstance(detail, dict) and detail.get("feature"):
        out["what_to_do"] = gate_hint(str(detail["feature"]))
    elif code == "human_only" and isinstance(detail, dict) and detail.get("what_to_do"):
        # A person's act: canopy says what to do for the route it refused (a proposal's
        # review, a gate, a draft's finalise...), which a tool's own hint cannot know.
        out["what_to_do"] = str(detail["what_to_do"])
    elif code in table:
        out["what_to_do"] = table[code]
    elif fallback:
        out["what_to_do"] = fallback
    return out


def gate_hint(gate: str) -> str:
    """What to do when the gate the route reported is off: named, since the same tools reach
    several gates (a spec's `governance.specs`, a decision's `architecture`, a feature's
    `planning.lifecycle`)."""
    return (f"An admin switched {gate} off in canopy, and only an admin switches it back on "
            "(Admin, Features): carry on without it, and tell the user if the work needs it.")


async def answer(coro, hints: dict[str, str] | None = None,
                 fallback: str | None = None) -> dict | list:
    """A call's answer, or canopy's refusal (400, 403, 404, 409, 422) in the plugin's form:
    `ok` false, the `error`, and `what_to_do` from the hints (or `fallback`)."""
    try:
        return await coro
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in (400, 403, 404, 409, 422):
            return _refusal(exc, hints, fallback)
        raise


async def feature_id_for(client, feature: str | int | None) -> int | dict | None:
    """A feature's id from its key (`PAY-F3`) or id, for the tools whose records name a
    feature (create_spec, create_draft_plan, propose_adr); a refusal dict when it is not
    found or features are off."""
    if feature is None or str(feature).strip() == "":
        return None
    text = str(feature).strip()
    if text.isdigit():
        return int(text)
    try:
        found = await client.get(f"/lifecycle/features/{text}")
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in (403, 404):
            return _refusal(exc)
        raise
    return int(found["id"])


def with_page(told: dict | list) -> dict | list:
    """An answer with each feature it carries linked to its page on the dashboard
    (`feature_url`), where people read it and decide: a feature itself, a move's `feature`, a
    list's `features`."""
    if isinstance(told, dict) and told.get("ok") is not False:
        listed = told.get("features")
        for feature in (told, told.get("feature"), *(listed if isinstance(listed, list) else [])):
            if (isinstance(feature, dict) and feature.get("key")
                    and feature.get("project_id") is not None):
                feature["feature_url"] = (f"{_dashboard_base()}/projects/{feature['project_id']}"
                                          f"/features/{quote(str(feature['key']), safe='')}")
    return told


def _waivers(waive: dict | None) -> list[dict]:
    return [{"check": str(check), "reason": str(reason)}
            for check, reason in (waive or {}).items()]


# The measures' scope is a project, an initiative or a team, never a feature.
METRICS_HINTS: dict[str, str] = {
    "not_found": ("No such project, initiative or team: list_projects and list_initiatives "
                  "show their ids, and an initiative its team_id."),
}


def register(mcp, client) -> None:
    async def _call(coro) -> dict | list:
        return with_page(await answer(coro))

    @mcp.tool
    async def create_feature(
        project_id: int,
        title: str,
        idea: str | None = None,
        for_whom: str | None = None,
        why_now: str | None = None,
        size: str | None = None,
        owner_engineer_id: int | None = None,
        outcome_id: int | None = None,
        no_outcome: bool | None = None,
        source_kind: str | None = None,
        source_label: str | None = None,
        source_url: str | None = None,
        client_ref: str | None = None,
    ) -> dict:
        """Add an idea to a project's lifecycle board: a feature in its `idea` stage, keyed
        `<PROJECT>-F<n>`. Any contributor may (a session too). State the problem in `idea`
        and who has it in `for_whom`; `why_now` if it is urgent; `size` a guess (xs, s, m, l,
        xl). Name the bet it serves with `outcome_id` (list_outcomes), or `no_outcome=true`
        to say on purpose that it serves none. The owner defaults to the user. When the idea
        came from a thread, a meeting or a document, say so in `source_kind` / `source_label`
        / `source_url`. Ideas you only *inferred* from signals go through propose_changes (a
        `feature` item) for a person to accept instead. Answers the feature's cockpit, with
        `feature_url`, its page on the dashboard: give the user that link.
        `client_ref` (yours, e.g. `acme/pay:idea-7`) makes a create sent twice one feature:
        the second answers the first with `existing: true`."""
        body = {"title": title, "idea": idea, "for_whom": for_whom, "why_now": why_now,
                "size": size, "owner_engineer_id": owner_engineer_id, "outcome_id": outcome_id,
                "no_outcome": no_outcome, "source_kind": source_kind,
                "source_label": source_label, "source_url": source_url}
        return await _call(client.post(
            f"/projects/{project_id}/features",
            with_client_ref({k: v for k, v in body.items() if v is not None}, client_ref)))

    @mcp.tool
    async def list_features(
        project_id: int | None = None,
        initiative_id: int | None = None,
        include_closed: bool = False,
    ) -> dict:
        """The lifecycle board of a project (or the strip of an initiative's projects): each
        feature's key, stage and state, its checks at a glance (passing, failing, blocking),
        the oldest wait on a person (`waiting`), its stories' progress, the next step and its
        page on the dashboard (`feature_url`). Closed and abandoned features only with
        include_closed=true."""
        if project_id is not None:
            return await _call(client.get(f"/projects/{project_id}/features",
                                          params={"include_closed": include_closed}))
        if initiative_id is not None:
            return await _call(client.get(f"/initiatives/{initiative_id}/features",
                                          params={"include_closed": include_closed}))
        return {"ok": False, "error": "Name a project_id or an initiative_id."}

    @mcp.tool
    async def get_feature(feature: str, history: bool = False) -> dict:
        """A feature's cockpit, by its key (`PAY-F3`) or id: the stage it is in and each
        stage's exit checks with their status, detail, `todo` and evidence; the idea, the
        outcome, its documents, specs, decisions, plans and tasks (stories); what waits on a
        person (`waits`); the profile and efforts (connected); `next_step` in words to act on;
        `can`, what you may do; and `feature_url`, its page on the dashboard, to give the user
        when a person decides. history=true adds every move: who made it (`actor`;
        `actor_kind` agent is a session acting for the person, its waivers included), when,
        why, and what was waived."""
        cockpit = await _call(client.get(f"/lifecycle/features/{feature}"))
        if history and isinstance(cockpit, dict) and cockpit.get("ok") is not False:
            cockpit["history"] = await _call(client.get(f"/lifecycle/features/{feature}/history"))
        return cockpit

    @mcp.tool
    async def update_feature(
        feature: str,
        title: str | None = None,
        idea: str | None = None,
        for_whom: str | None = None,
        why_now: str | None = None,
        size: str | None = None,
        owner_engineer_id: int | None = None,
        outcome_id: int | None = None,
        no_outcome: bool | None = None,
        epic_task_id: int | None = None,
        source_kind: str | None = None,
        source_label: str | None = None,
        source_url: str | None = None,
        clear: list[str] | None = None,
    ) -> dict:
        """Edit a feature's idea, owner, outcome or epic (its owner or a planner of the
        project, and sessions acting for them). Each field you pass replaces it; `clear` names
        fields to unset. `epic_task_id` links the summary task its plan made (a finalised
        native plan sets it itself). Never the stage or the state: advance_feature,
        reopen_feature and set_feature_state move a feature."""
        given = {"title": title, "idea": idea, "for_whom": for_whom, "why_now": why_now,
                 "size": size, "owner_engineer_id": owner_engineer_id,
                 "outcome_id": outcome_id, "no_outcome": no_outcome,
                 "epic_task_id": epic_task_id, "source_kind": source_kind,
                 "source_label": source_label, "source_url": source_url}
        body: dict = {k: v for k, v in given.items() if v is not None}
        unknown = [name for name in (clear or []) if name not in FEATURE_FIELDS]
        if unknown:
            return {"ok": False, "error": f"Unknown fields to clear: {', '.join(unknown)}.",
                    "fields": list(FEATURE_FIELDS)}
        for name in clear or []:
            body[name] = None
        if not body:
            return {"ok": False, "error": "Nothing to change: pass a field or `clear`."}
        return await _call(client.patch(f"/lifecycle/features/{feature}", body))

    @mcp.tool
    async def advance_feature(
        feature: str,
        target: str | None = None,
        waive: dict | None = None,
        go_on: bool = False,
        note: str | None = None,
    ) -> dict:
        """Move a feature forward past its stage's exit checks (to the next stage, or to
        `target`). Read get_feature first. A failing check that does not block is recorded in
        the move (`recorded`); a blocking one answers `exit_checks_failing` with the checks and
        what to do. `go_on=true` answers an approval at medium — send it only when the user
        said in this chat to go on without the approval. `waive` ({check: reason}) waives a
        failing check that does not block, or a check of a stage you skip; waiving a check
        that blocks is a person's (`human_only`). `note` says why, in the history. Build,
        review and verify also follow the feature's stories on their own."""
        body: dict = {"waive": _waivers(waive), "go_on": go_on}
        if target:
            body["target"] = target
        if note:
            body["note"] = note
        return await _call(client.post(f"/lifecycle/features/{feature}/advance", body))

    @mcp.tool
    async def reopen_feature(feature: str, target: str, reason: str) -> dict:
        """Move a feature back to an earlier stage (`target`), with the reason — the design
        needs rework, the requirements changed. Its owner, a planner, or a session acting for
        them. A story that verify sends back does not move the feature: the cockpit shows it
        as `behind`."""
        return await _call(client.post(f"/lifecycle/features/{feature}/reopen",
                                       {"target": target, "reason": reason}))

    @mcp.tool
    async def set_feature_state(
        feature: str, action: str, reason: str | None = None, waive: dict | None = None
    ) -> dict:
        """Pause, resume, close or abandon a feature. `pause` / `resume`: its owner or a
        planner (sessions too). `close`: from the learn stage once its checks pass, or with
        each failing one waived in `waive` ({check: reason}); a check that blocks is waived by
        a person only. `abandon`: a person's decision, with a reason (`human_only` for a
        session: tell the user). Closed and abandoned are final."""
        body: dict = {"action": action, "waive": _waivers(waive)}
        if reason:
            body["reason"] = reason
        return await _call(client.post(f"/lifecycle/features/{feature}/state", body))

    @mcp.tool
    async def get_feature_traceability(feature: str) -> dict:
        """A feature's trace, by its key (`PAY-F3`) or id: each story with its `verdict`
        (not_started, failing, verified, reviewed, built or in_progress — computed on this
        read) and `reason`, its task, pull requests, reviews (`citations` only while the
        learning suite is connected), QA reports (each case's references and result, never
        its text) and criteria with their verdicts and evidence (a link, the note cut to 280
        characters, the case references as a count); `spec_tasks`, each task of a spec
        without stories as a unit with the same verdicts and the spec's criteria; the
        feature-wide criteria; the other tasks no story owns; the decisions with their ledger
        verdict, fitness rules and — connected —
        the decision checks you may see (titles and links); and `totals`. Use it to show what
        is proven and what is not before a release, or to find the story that holds a
        feature back."""
        return await _call(client.get(f"/lifecycle/features/{feature}/traceability"))

    @mcp.tool
    async def get_lifecycle_metrics(
        project_id: int | None = None,
        initiative_id: int | None = None,
        team_id: int | None = None,
        weeks: int = 12,
    ) -> dict:
        """How a project's, an initiative's or a team's features moved through the stages in
        the last `weeks` weeks (1 to 52) — team-level, never per person: `stages` (the days a
        feature spent in each stage it left, P50 and P85, time paused left out; and how many
        are in each now), `waits` (approvals answered, from asked to answered, by document
        stage or gate kind; the features waiting on a person now), `rework` (features
        reopened, and stories sent back by a failed review or QA report), `waivers` (the exit
        checks waived or gone on past, by check) and `trend` (the live features per stage at
        each week's end). `sufficient: false` with a `reason` means the times are too thin to
        read a percentile from: say so rather than draw a conclusion."""
        params = {"weeks": weeks}
        if team_id is not None:
            path = f"/teams/{team_id}/lifecycle/metrics"
        elif initiative_id is not None:
            path = f"/initiatives/{initiative_id}/lifecycle/metrics"
        elif project_id is not None:
            path = f"/projects/{project_id}/lifecycle/metrics"
        else:
            path = ""
        if path:
            return await answer(client.get(path, params=params), METRICS_HINTS,
                                fallback="`weeks` is 1 to 52 (12 by default).")
        return {"ok": False, "error": "Name a project_id, an initiative_id or a team_id."}
