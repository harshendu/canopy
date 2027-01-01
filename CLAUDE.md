# CLAUDE.md

Guidance for Claude Code working in this repo.

## Keeping USER_FLOWS.md in sync (required)
`docs/USER_FLOWS.md` documents every user-facing flow and **must be updated in the same change** that
adds, changes, or removes a flow. When you add/modify an endpoint, page, tab, MCP tool, skill, or
subagent that a user (architect or Claude) interacts with: add or revise the matching flow there,
note the UI path + API endpoint + MCP tool, and keep its "Known UI gaps" / "Not built" sections
honest. Treat a flow change without a USER_FLOWS.md update as incomplete.

## What canopy is
A tool for a **software architect** to manage architecture + delivery of a codebase: projects,
milestones, WBS/Gantt scheduling (critical path), teams, ADRs — with **sync from Jira** and reads
from **GitHub** and **Google Drive**. One FastAPI backend with two front doors: a React dashboard
and a Claude Code plugin (FastMCP server + skills + subagents).

## Source-of-truth boundaries (do not violate)
- **The status owner owns status.** Every task has one `status_owner`: `canopy` (a native
  project's tasks, and canopy-only work in a mirrored one) or the tracker it is mirrored from.
  canopy moves only canopy-owned tasks and **never writes status to a tracker**; a mirrored
  task's status is read-only in canopy. **`workflow.record_transition` is the only writer of
  `Task.status`** (moves, proposal apply, draft finalise and every inbound sync end there, so
  history, categories and progress stay consistent — `tests/test_status_single_writer.py`).
- **Jira** owns the epics/stories it mirrors and their **status**. canopy syncs *from* Jira and
  **never writes status back**. Mirrored status on canopy tasks is read-only. **Scoped exception:** from an
  architect-reviewed **draft plan** (see Draft plans below) canopy may *create* tickets and *update
  ticket content* (summary/description/story points + epic→story parent) via
  `JiraConnector.create_item`/`update_item` — but **status is still never written**, and canopy
  does not create local tasks on push (the normal Jira sync pulls the new issues back). The same
  holds for any tracker through `WorkTracker.create_item`/`update_item` (draft finalise, and
  "publish" when a project switches to a tracker — §C12).
- **GitHub** owns code + some architecture docs. **Google Drive** holds design docs. canopy reads
  these; it does not own them. **Scoped write:** canopy can upload an *export snapshot* (a generated
  PDF/CSV, see Exports below) into a connected Drive via `GoogleDriveConnector.upload_file`.
- **Scoped write (comments):** when a person approves an agent's plan in canopy on a mirrored
  ticket, canopy posts the plan as a comment through `WorkTracker.add_comment` (trackers with the
  `comments` capability; queued in the outbox) — content only, never status, and only a person's
  decision in canopy triggers it (with `write_strategy=mcp` the session posts it instead).
- **The learning suite** owns its kits, lenses, commands and review store (packs and items, in
  its knowledge sheet). canopy keeps only the names its handshakes brought (the last one's
  lists, and each kit until no handshake has carried it for 30 days — a kit may be bound in
  some sessions only; to check profiles against), the link to the suite's knowledge home it
  never reads, and the suite's knowledge index: the titles, levels, states, counts and links the
  suite pushes, never a rule's text. canopy owns the repository map and the development profiles
  the suite reads.
- **Claude** (claude.ai) owns the Claude Docs and artifacts a session publishes. canopy keeps one
  record per document (link, identity, kind, version, summary, review state, links to the work)
  and **never receives the content** — only an optional SHA-256 the MCP server computes locally.
  A Claude doc joins shared work only once it is **shared in Claude** (`visibility` users | org |
  public; else 409 `doc_not_shared`); a **personal** doc (`private_to_user_id`) is seen by its
  owner alone — not by admins, not under impersonation (`design_docs.visible_clause`).
  **Scoped read:** the optional organization artifact sync (an admin's Compliance API key, a
  `claude` connection) calls only the **list** endpoint — metadata for docs canopy already
  tracks, never content, never a delete, never an automatic registration.

## Layout
```
backend/   FastAPI + SQLModel + Alembic + arq. API in app/api/v1, models in app/models,
           business logic in app/services, integrations in app/connectors + app/webhooks.
frontend/  Vite + React + TS + Tailwind v4 + TanStack Query. Pages in src/pages
           (Portfolio dashboard, Initiatives + InitiativeView cockpit, Projects, ProjectView cockpit
           — an Overview entry + Schedule/Execution/Architecture/Governance/Integrations workspaces
           that group the detail views; two-level nav model in lib/projectNav.ts, Connectors). Views in
           src/components:
           GanttChart (custom SVG, with zoom + baseline/variance overlay), DependencyGraph +
           ArchitectureView (React Flow), CapacityHeatmap + RoadmapView (custom),
           BurndownChart + Portfolio (Recharts). Heavy libs (React Flow / Recharts) are
           React.lazy code-split. API client + types in src/api.
plugin/    Claude Code plugin. FastMCP server in mcp_server/ (thin client of the REST API),
           skills/, agents/. Manifests: plugin/.claude-plugin/plugin.json, plugin/.mcp.json,
           and .claude-plugin/marketplace.json at repo root.
```

## Commands
Backend (run from `backend/`, venv at `backend/.venv`):
```bash
pip install -e ".[dev]"           # add ".[dev,mysql]" to include the MySQL/MariaDB driver
# Prod runs on Postgres or MySQL/MariaDB; SQLite is dev/local only. All three must work.
export DATABASE_URL="sqlite+aiosqlite:///./canopy.db"   # postgresql+asyncpg://… | mysql+aiomysql://…
python3 ../scripts/init.py --defaults --no-start  # once: writes ../.env with a strong SECRET_KEY
                                                  # (startup refuses a missing/placeholder key)
alembic upgrade head
uvicorn app.main:app --reload
ruff check .         # lint (strict ruleset incl. ANN — every def must be typed)
ruff check --fix .   # autofix
mypy app             # static type check (must pass clean)
pytest -q
```
Frontend (run from `frontend/`; Node 22+ — Vite 7 needs >=20.19):
```bash
npm install
npm run dev          # proxies /api -> :8000
npm run lint         # eslint (typescript-eslint + react-hooks), --max-warnings 0
npm run test         # vitest unit tests
npm run build        # tsc typecheck + vite build
```
Plugin (run from `plugin/`, venv at `plugin/.venv`):
```bash
pip install -r mcp_server/requirements.txt
(cd mcp_server && python -m pytest -q tests)   # unit tests: a fake canopy and MCP, no network
```
Reference runner (run from `runners/sdk/`; its unit tests fake canopy, git and the session):
```bash
python -m pytest -q          # the backend venv has what the tests need
```
Whole stack: `docker compose up --build` (postgres, redis, backend, worker, frontend).
Production (single machine): `docker compose -f compose.prod.yml up -d --build` — Caddy terminates
TLS and serves the built frontend + routes `/api`+`/webhooks`→backend and `/mcp`→MCP server
(streamable HTTP); optional `--profile ngrok` adds a public tunnel. Guide: `docs/PRODUCTION.md`.

## Conventions / where logic lives
- A `Task` is the Gantt unit; a `summary` task is a phase/workstream (WBS tree via `parent_id`).
  Dependencies are typed FS/SS/FF/SF with `lag`.
- **CPM is computed backend-side** in `app/services/scheduling.py` (pure forward/backward pass over
  a `networkx` DAG). The CPM works in working-day offsets; a `WorkingCalendar` maps them to dates
  (skips weekends when `Project.skip_weekends` + project `Holiday`s). `app/services/planner.py`
  `reschedule_project` loads the graph, runs CPM with the calendar, optionally applies duration
  overrides (what-if) and/or persists, and reports `deadline` violations. The CPM pin is a task's
  **`constraint_start`** (a user "start no earlier than" input), kept **separate** from the computed
  `start`/`end` output — never pin from the computed start, or the schedule ratchets forward-only
  and what-if goes inert. Endpoints:
  `POST /projects/{id}/replan` (persist), `POST /projects/{id}/whatif` (no persist, duration overrides),
  `POST /projects/{id}/baseline` (snapshot start/end → `baseline_*`; logs a reasoned `Baseline`
  event — `GET .../baselines`; the Gantt overlays current-vs-baseline as **schedule variance**, and
  "drift" is reserved for architecture drift §N). A Jira sync that creates tasks auto-replans the
  project. Keep the scheduler/planner pure-ish and unit-tested.
- **Draft plans (plan → tickets or tasks):** `DraftPlan`/`DraftTask` (`app/models/draft.py`) are a
  staging area the architect reviews **before** any real work exists — kept out of the live
  Gantt/CPM/board. CRUD + finalise live in `app/api/v1/drafts.py` (who may plan the project; finalise
  human-only); the orchestration is `app/services/draft_sync.py`. `POST /draft-plans/{id}/finalize`
  follows the project's tracking mode: a **native** project gets canopy tasks (keys, first statuses,
  parents, replan — `materialize_native`); a **mirrored** one pushes epics before stories to its
  bound tracker through `WorkTracker.create_item`/`update_item`, stamping each draft task with
  `external_provider/_id/_key` so a re-push updates not duplicates (only
  an item `WorkTracker.find_in_scope` shows in the binding's scope, never another project's) — it
  writes **content only** (story points via the binding's estimate field, item types from its mapping); an integration
  policy that routes writes via MCP answers 403 and Claude records what it created
  (`record-push`). A draft task names the spec **story** it delivers (one per story in a plan) and
  a **profile** (kept only while the learning suite is connected); `DraftDependency` joins draft
  tasks (FS/SS/FF/SF + lag, no cycle). Once a draft task has its task — at once natively, at the
  sync that brings its item back when mirrored (`draft_sync.reconcile_synced_plans`, run by
  `tracker_sync.reconcile_plans` in its own session after a sync commits) —
  `app/services/plan_links.py` links it: the story's `task_id` (never overwriting a live one),
  the spec, the dependencies as canopy `Dependency` rows (never tracker links), the profile, and
  — `delegate`/`open_intake`, gate `ai.work_queue` — the delegation as the person who finalised
  (a mirrored plan keeps `delegate_on_link`/`finalized_by_user_id` until then; the intake opens
  at the finalise itself). **A person's deferred acts apply only to what they approved:**
  finalise stamps each pushed draft task (`finalise_approved_at`/`finalise_digest` over its id,
  external id, story and profile); an edit, a dependency, a recorded item or a deletion around
  it withdraws the stamp. Reconciliation links only tasks whose task and `ExternalRef` were made
  after the draft task, applies a profile or the delegation only for a stamped draft task on a
  task made after the stamp, and delegates only while the gate is on and the person may still
  (active; a planner who may edit the project, or the assignee); a record-push carries no acts
  (`tests/test_draft_finalize_links.py`). What it cannot do is a note in `links`, never a failed
  finalise; the latest notes stay on the plan (`DraftPlan.link_notes`, capped), as does a note
  for a recorded item whose task is older than its draft task (never linked). A draft task's
  profile reads null while the suite is unlinked, and a write is refused only for the problems
  it adds (`drafts.check_profile`, as a task's own); its floor (`minimum`, `required`) is a
  person's — an agent token setting or clearing it, or deleting a draft task (or a plan) that
  carries one, gets 403 `human_only` (`drafts.check_floor`, `drafts.check_delete`) — and the
  finalise lists the profiles it wrote
  (`links.applied_profiles`). MCP:
  `create_draft_plan`/`add_draft_task`/`add_draft_dependency`/`finalize_draft_plan`/
  `record_draft_push` (skill: `drafting-tickets`). USER_FLOWS §C10.
- **Change proposals (agent → human review queue):** `Proposal`/`ProposalItem`
  (`app/models/proposal.py`) stage **inbound canopy writes** an agent inferred (from
  Slack/email/meetings/docs) for a human to review and apply in the UI — the inbound twin of
  draft plans. Items are whitelisted per entity×action (task/dependency/milestone/blocker/
  risk/outcome/decision/doc_reference/doc_link/rule/dev_profile/feature/code_binding — a `rule`
  is a project delivery rule, a `code_binding` where a component lives in code; task
  `status` stageable only on canopy-owned tasks, never on a mirrored one), scope-contained
  to one project/initiative, may reference each other via `ref`/`*_ref` handles, and carry
  provenance (`source_kind/label/url`) + a stage-time `before` snapshot. Apply is
  **all-or-nothing** + auto-replan (`app/services/proposals.py`); staging/withdraw/**revise**
  are open to agent tokens, review/apply/reject are by who may plan the scope + `HumanOnly`
  (`app/api/v1/proposals.py`, gate `ai.proposals`). **Applying needs what each change's own route
  needs** (`app/services/proposal_rights.py`: `NEEDS` per entity×action, `FIELD_NEEDS` per field;
  a new one needs its entry and its row in `tests/test_proposal_rights.py`). The review is **plan-first**:
  `GET /proposals/{id}/preview` returns the plan as a whole, current vs proposed —
  `app/services/proposal_preview.py` replays the included items (reviewer overrides applied)
  onto an in-memory copy of the plan and runs the **same scheduler apply uses**
  (`compute_schedule` + the shared `rollup_summaries`/`infer_project_start` in `planner.py`),
  classifying each task `added | edited | shifted`. It is pure and must stay faithful to
  apply — `tests/test_proposal_preview.py` pins preview == post-apply Gantt, so a new
  schedule-affecting field/entity in `_apply_item` needs its twin in `stage_items`. The
  **co-review loop**: `POST /proposals/{id}/revise` amends an open proposal in place
  (merge/add/remove items, bump `revision` + `revision_note`, SSE) under a
  *don't-make-it-worse* validation rule, so a human reviews in the UI while asking Claude
  for changes. To move staged work in time use `duration`/dependencies/`constraint_start`
  (a staged `start` is computed output). UI: `/reviews` queue → `/reviews/:id` workspace
  (`ReviewWorkspace.tsx` + `components/review/`: impact strip, Current ⇄ Proposed Gantt,
  grouped plain-language change cards with typed inline edit; wording/field catalog in the
  pure `lib/proposals.ts`) (+ nav badge, project-cockpit banner). MCP:
  `propose_changes`/`preview_proposal`/`revise_proposal`/`list_proposals`/`get_proposal`/
  `withdraw_proposal` + `get_workspace_context` (session orientation: persona, token scope,
  features, open proposals). Skills: `updating-canopy` (the write-ladder contract + the
  reviewing-together loop), `harvesting-signals`, `persona-playbooks`; subagent
  `signal-harvester`. USER_FLOWS §AA.
- **Agent work queue (delegated execution):** a person **delegates** a task (`Task.delegation`)
  and a planner switches the project's **intake** on (`Project.agent_intake` off|on|paused — off
  is the kill switch); Claude sessions **claim** it (`WorkClaim`, a lease renewed by every call),
  read its **brief** (`app/services/work_brief.py`: `trust` policy|content sections, sanitised,
  24 KB), record a plan / hand-off (`TaskArtifact`, append-only revisions) and hand off — canopy
  evaluates the next column's entry checks (pure `stage_policy.py`) and moves the card, or holds
  it with a **gate** a person decides (`app/models/gate.py`, human-only `POST /gates/{id}/decide`,
  no MCP tool). Readiness is computed, never stored (pure `work_queue.py`). **Stage policy**
  (gate `ai.stage_policy`): a column's policy document (who works it — an agent role, `human` =
  a decision column, or none; the artifact it hands off; entry checks off|warn|block, each
  observed or attested; plan/hand-off checkpoints; sign-off; `max_rework`) is a `StagePolicy`
  row per workflow column (`policy_store.py`, carried over on column renames), resolved with the
  workflow (`policy_service.py`; no rows = the built-in default: the first in-progress column is
  the implementer's); every policy write is human-only, and so is a workflow edit once it has
  policies. Two templates (`stage_policy.TEMPLATES`: Appendix A's `agentic-delivery` and
  `feature-stories`, a feature's stories: Build with a plan first, Review, Verify, Sign-off) are
  applied by `policy_template.py` (`apply-template {template}`, API + demo seed); only
  `feature-stories` opens Review and Verify to contributors (`claimants`). On a **mirrored**
  project a template writes policies alone, on the binding: pure `tracker_template.plan` matches
  its stages to the tracker's statuses (whole names; review, QA and sign-off never guessed: a
  person picks a status or "no status", which drops the checks that need it), preview and apply
  share it, and applying needs the preview's `digest` (409 `preview_stale`; `tests/test_tracker_template.py`).
  `distinct_actor` compares claims `by` token (default, observed) or session — one person's
  separate sessions are distinct, on the sessions' word (attested; the plugin stamps a claim from
  its own environment, and `WorkClaim.session_refs` keeps every session that worked under it, all
  compared), and with everyone whose hand-off is in the work, in any round
  (`policy_service.stage_builders`, a hand-off a person approved included), the weakest deciding;
  a refusal says who can claim (`stage_policy.claim_refusal`), and `pr_approved` counts
  no GitHub approval of theirs, whatever `exclude_requester` says; a held claim goes back to a
  session only once its stage's claim-time checks pass; pure `stage_policy.distinctness` labels
  how distinct two actors were, shown on reviews, QA reports and gates as the weakest over every hand-off before them (`handoff_id` the latest's;
  the gate page with the claim it holds, `GateDetail.claim`). A hand-off's `pr_url` links its `PullRequest`
  (`ingest.link_pull_request`: the cached row by repository and number, else one from the
  address, state `unknown` until the sync; only in one of the project's repositories; never
  another task's; `kept` false in the dry run and in a refusal) with `link_basis` `named` — the
  session's word, which satisfies a bare `pr_linked` and no check that reads the pull request,
  never moves a card and never counts as a merge — until the sync's key match
  (`ingest.settle_link`) makes it `keys` or moves it to the task its key names
  (`pull_request_moved`); the checks read `policy_service.checked_pull_request`. A QA report's
  cases set the criteria they name (by id or `criterion_ref`) through
  `specs.set_criterion_status` (`source` `qa_report`; `work_service.criteria_from_qa`; a pass
  never overturns another task's failed verdict), with the first deciding case's
  `evidence_url` (checked by `specs.check_evidence_url`, as the evidence route checks it). Both happen before the checks, are undone by
  a refusal (`kept` false), and work standalone too.
  **Who may claim** (`StagePolicy.claimants`, migration `a7c31e9b4d20`, only on a column handing
  off `review`|`qa_report`, human-only; default: the assignee or a planner): contributors or named
  engineers with an engineer record may claim a task assigned to someone else
  (`work_queue.claimant_admits`; the `not_permitted` refusal says who may and who can widen it);
  `GET /work/available` (`services/available_work.py`, readiness in bulk through
  `policy_service.evaluation_contexts` and `work_service.judge`, never a query per task) lists what
  the setting opens to the caller, on My work and in `get_workspace_context.agent.can_take`. A
  claim only the setting admits moves the card to the next column or back (422
  `to_status_not_allowed`) and, on those columns, can neither write the plan nor rewrite its steps
  (`work_service.may_write_plan`); replacing a task's components is a planner's or the
  assignee's. **Separation:** column gates and `handoff_approval` exclude everyone who handed off
  work on the task (`gates.excluded_users`, a ladder that keeps someone able to decide, set when the
  gate opens, under the column's `exclude_requester`, on by default; off, nobody is excluded from
  deciding in canopy, though a GitHub approval by whoever's session asked still does not count; on a
  gate that excludes someone, a reassign that leaves nobody outside the set able to decide is 422
  `no_eligible_decider`). It blocks no merge and no move: a merge moves the card to done whatever
  done asks (`merged_ahead_of_stage` keeps the skipped stages and the `unmet` checks), and an
  excluded author's own move past an undecided decision column is recorded and alerted
  (`gates.note_own_move`, `moved_past_decision`), on the board and through a proposal's status
  change (its reviewer's own move). A review may keep a verdict per criterion (`submit_review` `criteria`,
  `services/review_criteria.py`): it writes no criterion status, and unmet or missing must criteria
  are advisories only. Claim, artifact and gate reads carry display names, never emails.
  The suite (0.39.0, its own repository) sends those verdicts, counts a canopy review for a story's
  review checks and takes a story built elsewhere from canopy's hand-off, so canopy's records are
  the state it reads (`docs/LEARNING_SUITE.md` §16.23).
  **Rules** (`DeliveryRule`, pure `rules.py` merge: workspace → team → project, nearest wins
  unless locked, stricter attestation wins) are guidance in the brief or Definition-of-Done
  attestations a hand-off must carry. `agent_flow.py` (pure) + `agent_flow_service.py` compute the
  team-level measures (`/projects|initiatives|teams/{id}/agent-flow`), never per person.
  **Learning loop** (Phase 4): a checkpoint's `pre_approved` change classes (`tag:<tag>`) skip a
  person except at the safety floor (`stage_policy.PRE_APPROVAL_FLOOR`: one-way doors, high
  criticality, unsettled decisions, low confidence — and a condition naming another tag),
  suggested from evidence by pure
  `autonomy.py` (`/projects/{id}/autonomy`; changing one is human-only); retros gain an
  agent-work section (`retro.agent_work_lines`); recurring request-changes notes and review
  findings cluster into rule suggestions (pure `rule_suggestions.py`,
  `/projects/{id}/rule-suggestions`) a session stages as a `rule` proposal item.
  **Mirrored projects** (§17): policies live on the tracker binding (`StagePolicy.owner_type =
  "binding"`); a claim's pull, a hand-off or a gate approval *clears* the move
  (`Task.clearance_status`, written only by `work_service`; responses carry `tracker_transition`)
  and the inbound sync's `work_service.on_tracker_move` consumes it — any other tracker move is
  `moved_without_clearance` (claim ends, alert). **Outbound notifications** go through a
  transactional outbox (`models/notify.py`, `services/notify.py`: queued in the change's own
  transaction, drained by the worker's `deliver_outbox` with backoff, SSRF-guarded, HMAC-signed;
  gate `integrations.outbound`; webhooks managed in `api/v1/outbound.py`). Runners:
  `docs/AGENT_RUNNERS.md` and the reference Agent SDK daemon in `runners/sdk/`. **`work_service.py` is the only writer of a
  claim's state and `Task.active_claim_id`; `gates.py` of `Gate.status/decision`**
  (`tests/test_work_invariants.py`). Claiming is a portable compare-and-swap (reserve the task
  with a conditional UPDATE, *then* insert the claim — inserting first deadlocks on MySQL);
  `tests/test_claim_race.py` runs it on PostgreSQL/MySQL/MariaDB in CI
  (`CANOPY_TEST_DATABASE_URL`). Every claim-bound write renews the lease first (fencing → `409
  claim_lost`); the reaper cron expires lapsed claims; 3 unfinished attempts park a task, and
  once reserved a claim re-reads the task's claims and gates with locking reads, so a parked
  task is never claimed (a claim keeps `attempt`, its nth on the task; its `column_attempt`, its
  nth at its column, is counted per read by `work_queue.column_attempts`, never stored). A
  hand-off leaving a must criterion of its story open is warned (`must_criteria_unmet`, never
  blocking, never in `results`; its detail in `evaluation.advisories`;
  `stage_policy.with_must_criteria_warning`), and once a hand-off is recorded the brief says so. An agent
  token moving a delegated card gets `409 use_work_claim`; a person's move ends the claim.
  `WorkEvent` is the audit trail. API `app/api/v1/work.py` + `gates.py` (gate `ai.work_queue`);
  MCP `plugin/mcp_server/tools/work.py` (+ hook tools for `plugin/hooks/hooks.json`); skills
  `working-the-queue`, `implementing-tasks`, `reviewing-changes`, `verifying-changes`; subagents
  `task-implementer`, `change-reviewer`, `qa-verifier` (the last two without edit tools). Design +
  later phases: `docs/AGENT_EXECUTION.md`. USER_FLOWS §AE.
- **Learning suite (connected mode):** canopy works standalone or connected to the learning
  suite — the Claude Code plugins that review and verify a change inside the session (design
  `docs/LEARNING_SUITE.md`, USER_FLOWS §LS; gate `integrations.learning_suite`). The link is one
  `SuiteLink` row (`app/models/learning.py`; none = standalone): `learning_suite.set_mode` (an
  admin, human-only) is the only writer of its mode and `record_handshake` of the handshake's
  fields, `kits_seen` too (`tests/test_learning_suite_link.py`). The handshake (`POST
  /integrations/learning-suite/handshake`, MCP `connect_learning_suite`) answers standalone and
  stores nothing with the link off or another contract major (`suite_vocabulary.CONTRACT_VERSION`);
  connected, it merges the suite's vocabulary (names only, ≤16 KB as sent; pure
  `learning_suite.merge_vocabulary`: the lists replaced, a kit left out kept until unseen for
  `KIT_KEEP_DAYS` = 30, `SuiteLink.kits_seen`, the oldest kept kits dropped past 16 KB unless the
  handshake's own checked vocabulary is over it already; every reader reads the merge through
  `learning_suite.vocabulary`, the window applied at the read by pure `current_vocabulary`,
  nothing written) and answers with the repository's projects, the person's rights and canopy's
  own vocabulary; its `rulebook` is the knowledge home's link, shown, never read. The
  **repository map** (`ProjectRepository`, core, `services/repositories.py`) is what
  `work_service.projects_for_repo` reads before code bindings. **Development profiles**
  (`DevProfile`, project | task scope)
  resolve through pure `services/dev_profile.py`, which must pass every case in
  `backend/tests/data/profile_cases.json` — the suite runs the same file, so never change a
  case's answer to make a test pass; `dev_profile_service.py` writes with the floor's checks (a
  project's profile and every floor are people-only — an agent token stages a `dev_profile`
  proposal item; 422 `below_floor`); every value of a profile is a token (`models/learning.py`
  forms). Connected, the work brief carries a `learning` block (`work_brief.learning_sections`:
  policy, tokens only, capped at 1 KB; `run` is the role's suite command,
  `suite_vocabulary.role_commands`, under the hub's name the last handshake sent (`deep-context`,
  or `review-context` from a suite before 0.37.0) — QA's, the feature's protocol then the story's
  verify, only on a feature's story, else null: `work_brief._suite_command`) and `learning_content`
  (content: notes, the knowledge home's link); with the link or the gate off nothing shows or is stored
  (`tests/test_learning_suite_isolation.py`). MCP: `connect_learning_suite`/
  `find_projects_for_repo`/`link_repository`/`get_dev_profile`/`set_dev_profile`/
  `record_profile_waiver`; skill `working-with-the-learning-suite`. **The queue, connected**
  (C4, USER_FLOWS §LS5a): connected, a claim keeps the profile it was made under
  (`WorkClaim.profile`, `work_brief.claim_profile`: stage, effort, effective tokens, violations,
  ≤ 2 KB), and a plan, hand-off, review or QA report keeps the suite's `provenance` and
  `citations` (`learning_suite.artifact_fields`, shape-checked by pure
  `suite_vocabulary.check_provenance`/`check_citations`, 422 `invalid_provenance`; the
  citations stay in their own field, never in `checked`, and the traceability ledger reads them
  on every artifact only while connected — `traceability_service`, `ProjectContext.connected`);
  standalone neither is stored, and stored ones are hidden (`hide_artifact_fields`,
  `claim_read`). **The knowledge index** (C5, USER_FLOWS §LS5b, as built §16.10, reviewed
  §16.12): what the suite knows as titles and links, never content — `KnowledgeEntry` (house
  rules, decision checks, component profiles, lessons, run recipes with their targets) and
  `KnowledgeComponentLink`, and a person's `KnowledgeShare`; an index belongs to its scope and its home, so an entry is one per
  (source, scope, home, reference), the reference case-folded (`entry_key`, a SHA-256, unique);
  `knowledge_index.apply_push` is the only writer of entries, `share_index` and `_end_share` the
  only writers of `KnowledgeShare` (migration `c9e53fbd6f42`, after `a7c31e9b4d20`, with
  `KnowledgeEntry.index_key`), and `knowledge_index.py` the only module in `app/` naming the three
  tables (pinned in `tests/test_knowledge_index.py`); visibility is worked out on each read from
  the home document and the owner's share (shared while either is, else personal to the pusher,
  never under impersonation), and a share shows only while its owner could still make it
  (`_publishing`, the share route's rule in one batch; else **paused**, nothing written, the push
  answering `share_paused`). Sharing is the owner's act, of a project scope only, human-only, by
  `POST /knowledge/shares` with the digest of what was listed; no MCP tool; a push answers
  `shared_through`. Pushing from a shared home needs a writer of it and a
  planner; a workspace entry keeps names, matched per project on read; `complete` needs a
  `source_version` and retires only what no push at it listed; every bound answers with its
  own code; stale is computed per read; the summary's `rule_counts_sent` says whether any live
  house rule or decision check carries a citation or waiver count (suite 0.34.1 sends none,
  0.34.2 both, from a team-wide read only); a project's delete goes through
  `knowledge_index.drop_for_project`, a home document's through `drop_for_doc`. The suite's
  0.34.1, 0.34.2 and 0.36.0 pushes are pinned (`tests/data/suite-knowledge-pushes-<v>.json`, each
  replayed by `test_the_suites_own_pushes_are_taken_as_sent` with its release's expectations,
  `SUITE_RELEASES`); its `tools/canopy/live_check.py` drives canopy through
  `tests/conftest.py`'s `client`/`db_session`, a few models, pure helpers (citations, rule
  suggestions, repository paths) and the login, link, knowledge, rules, project-create and
  repository-map routes (`docs/LEARNING_SUITE.md` §16.18 lists them), so a change there moves
  that test and is told to the suite. Routes `api/v1/knowledge.py` (gates `governance.docs` +
  `integrations.learning_suite`, link connected); MCP `push_knowledge_index`/`list_knowledge`.
  Connected, rule suggestions leave out notes citing a rule already held (`[ORG:…]`: the suite's
  house rules, or canopy's own as the suite cites them, `[ORG:canopy.<project>.<slug>]`) and class
  each theme `code` (a proposal for one of the suite's knowledge packs; only a theme naming the
  suite's kits or lenses, or a kit's finding id `<kit>.F-<n>`/`<kit>.P-<n>`) or `process`;
  `/rules/effective` reports guidance's `enforcement` as `off` (canopy checks only attestations;
  the suite reads `list_rules` as its pack `canopy.<project>`); a `code_binding` proposal item
  brings learned paths (`services/code_bindings.py`, shared with the direct route: compared in
  Python, a GitHub connection or a repository, 409 `binding_exists`); applying any proposal is a
  planning write on its scope. canopy speaks contract 2.5 (`suite_vocabulary.CONTRACT_VERSION`;
  a suite at 2.0, 2.1, 2.2, 2.3 or 2.4 still connects): `plugin/mcp_server/tests/test_contract_pin.py`
  pins all 61 calls of 2.5 (2.4's and 2.3's calls; 2.5 adds one argument, a review's `criteria`)
  against the tools beside 2.4's 61, 2.3's 61, 2.2's 58 and 2.1's 48
  (`tests/data/contract-<v>-calls.json`, from the suite's `tools/canopy/contract.json`), and
  `backend/tests/test_learning_suite_contract.py` holds the version equal to the newest pin, the
  profile cases' major, the handshake tool and this line — raising it means a new pin and each
  of these in one change; what 2.2 adds for the suite's L-8 is `docs/LEARNING_SUITE.md` §16.7,
  §16.10 and §16.13; the review of C4 and its fixes are §16.9; what 2.3 adds for the suite's
  L-9 (the close, the trace, the measures, `check_at`, `record_activity`'s `occurred_at`),
  with the M3 and M4 trials' canopy fixes, is §16.17; what canopy changed at 2.3 to follow the
  suite's 0.29 to 0.34.1 (bound kits kept, draft profiles refused only for what a write adds,
  guidance's `enforcement`, QA's command, the review store's words, the pinned pushes) is §16.18,
  and to follow its 0.34.2, which answers canopy's asks 1 to 12 still at 2.3 (the knowledge
  sheet's link, rule counts, `DR:<key>` citations, profiles by pack id, a theme's paths), is
  §16.19, with the asks of the suite in §18; what 2.4 adds, the suite's run ledger's `run`, `packs`
  and `items` in an artifact's provenance, is §16.20; canopy's half of the five high gaps, which
  raised the contract to 2.5, is §16.22, and the suite's half (a second machine taking a story over,
  a canopy review counting, a hand-over file; suite 0.39.0) is §16.23. What canopy followed of the suite's
  0.41 to 0.54, still at 2.5, is §16.25: a finding that depends on an answer (its question ends the
  note: `rule_suggestions.lesson` leaves it out of a theme, `findingsOf` shows it on the gate page)
  and `feature_url` on every plugin answer about a feature. Features are C2 (below);
  stories are C3; the measures and a feature's traceability are C6 (as built §16.14).
- **Feature lifecycle (idea → learn):** a **feature** (`ProductFeature`, `app/models/lifecycle.py`;
  "Feature" on screen, keyed `<PROJECT>-F<n>` with the whole project key) is the unit between a
  project and its tasks: nine stages (idea, requirements, design, plan, build, review, verify,
  release, learn) and a state (active | paused | closed | abandoned). Gate `planning.lifecycle`;
  design `docs/LEARNING_SUITE.md` §4, as built §16.3; USER_FLOWS §FL. Each stage's **exit
  checks** are computed, never stored, by pure `app/services/lifecycle.py`: a check is a
  `record`, an `approval` or a `door`, and acts by its stage's effort (medium standalone, the
  feature's development profile when connected) — a record blocks only at heavy, an approval is
  answered by `go_on` at medium only, a door is never waived; waiving a blocking check, abandoning
  and deleting are human-only. **`lifecycle_service.record_stage` is the only writer of a
  feature's stage, state, `stage_entered_at` and `closed_at`** (`tests/test_lifecycle_single_writer.py`;
  `retime` re-dates the demo seed's moves alone). canopy **follows the stories** (plan → build →
  review → verify) as the system: `workflow.record_transition`, `work_service.add_artifact`,
  ingest, the tracker sync and a mirrored plan's reconciliation note a story in `session.info`
  (`lifecycle.queue_story_event`) and `follow_stories` runs at the end of the operation, so
  `Task.status` keeps its one writer; after
  a reopen only evidence newer than it counts, and time paused is not time in a stage. A
  feature's tasks are its specs' tasks, its stories' tasks, the tasks its finalised plans made
  and its epic's descendants (`epic_task_id` is a plain id, not a foreign key, so the table sort
  of a full delete has no cycle); where its specs have stories, the story checks count the
  stories through their tasks (a story with no task stands in) — as built §16.5. Specs, draft
  plans and ADRs carry a `feature_id`; `DocLink` takes `feature`; a `feature` proposal item
  stages an idea.
  A feature's decisions reach its stories without a link: `work_service.decisions_for` reads
  them (`lifecycle_service.decision_ids_for`; `feature_only` ones ask nobody at a checkpoint
  unless unsettled and not `two_way`) and the traceability ledger counts its stories as their
  work. What waits on a person, for My work (`GET /me/features`) and a session's
  `waiting_for_you` alike, is `lifecycle_service.steps_for` over pure `lifecycle.person_steps`;
  the alerts, notices and measures keep `lifecycle.waits`.
  Alerts `feature_waiting` (an approval's wait counts from `DocReference.review_requested_at`,
  written only by `design_docs.request_review` — `tests/test_doc_review_single_writer.py`),
  `feature_stalled` (the team's P85 per stage) and `criteria_unmet_at_release`; the
  `feature.waiting` notice. API `app/api/v1/lifecycle.py`; MCP `create_feature`/`list_features`/
  `get_feature`/`update_feature`/`advance_feature`/`reopen_feature`/`set_feature_state` (and
  `feature` on `create_spec`/`create_draft_plan`/`propose_adr`/the dev-profile tools); skill
  `working-a-feature`. **Measures and traceability** (C6, USER_FLOWS §X3/§FL6a, as built
  §16.14, reviewed §16.16), computed per read, never stored: pure `lifecycle_metrics.py` over
  `lifecycle.stays` (time per stage P50 from 3 / P85 from 5 distinct features over all the
  stays — the stalled alert's threshold counts the same, `lifecycle.features_among` — paused
  time out; waits from the request an approval answered (`DocReference.answered_request_at`,
  written only by `design_docs.approve`, no backfill) or a gate's opening to a person's
  decision, median from 3 answers / P85 from 5, per kind and overall; reopens and stories sent
  back; waivers by check; the trend at each ISO week's end, UTC) —
  `/projects|initiatives|teams/{id}/lifecycle/metrics`, **team-level only, never a person**,
  waiting counted as the cockpit counts it (with the feature's profile); pure
  `lifecycle_trace.py` (each story's verdict, its PRs, reviews, QA cases' refs and results —
  never a case's text — and criteria; a spec without stories gives each of its tasks as a unit,
  `spec_tasks`, with the spec's criteria; the decisions' ledger verdict; the suite's citations
  and decision checks only while connected) — `/lifecycle/features/{ref}/traceability`; MCP
  `get_lifecycle_metrics`/`get_feature_traceability`. The retro seeds a "Feature lifecycle"
  section (`retro.lifecycle_lines`) and the initiative digest lists the waiting and stalled
  features (`lifecycle_service.features_attention`).
- **Kanban board + native tracking:** a project is `tracking_mode` native|mirrored. Board columns
  are a **workflow** (`app/models/workflow.py`: ordered statuses, each with a **category**
  todo|in_progress|done|cancelled + optional WIP limit, enforcement off|warn|block), resolved
  project override → team → workspace template → built-in default (`app/services/workflow.py`,
  nothing written on read); a **mirrored** project whose binding holds the tracker's status map
  shows the tracker's statuses instead (`scope="tracker"`, edits 409
  `workflow_externally_owned`). **Metrics read categories, never status names** (stamped on the task
  and on each `TaskStatusHistory` row). `GET /projects/{id}/board` shows every column (empty ones
  too) with ranked cards, WIP vs limit and **aging** (in-status age > cycle-time P85, cycle =
  first start → last done); pure logic in `app/services/flow.py`, assembly in
  `app/services/board.py`. A column's WIP limit counts its **WIP scope** — every project sharing
  those columns (`wip_scope_project_ids`) — on the board (`scope_wip`) and in the move check alike.
  `POST /tasks/{id}/move` changes a canopy-owned card's status/rank (a planner who may edit the
  project; anyone else contributing moves own cards or pulls an unassigned one *into another
  column*; 409 for a mirrored card), gated by `tracking.native`; workflows: `GET/PUT /teams|projects/{id}/workflow`, `/workflows/template`.
  Native tasks get keys `<prefix>-<n>`. MCP: `get_board`/`move_task`/`get_workflow`/
  `set_workflow`. USER_FLOWS §C9.
- **Delivery methods + sprints (per team):** `Team.delivery_method` kanban|sprint|both (+ sprint
  length, estimate unit points|days|count) applies to every project the team runs (a team-less
  project is Kanban-only; gate `tracking.sprints`, off = everyone Kanban). `Sprint`
  (`app/models/sprint.py`) belongs to a team (optional pod), is canopy-owned or mirrored from a
  tracker (read-only), state planned→active→completed; `Task.sprint_id` is membership, written
  ONLY by `sprint_service.record_membership` (appends `TaskSprintHistory` — commitment, scope
  change, carry-over derive from it). Pure maths (burndown, totals, velocity, per-sprint
  Monte-Carlo, capacity) in `app/services/sprints.py`; DB side in `app/services/sprint_service.py`;
  API `app/api/v1/sprints.py` (`/teams/{id}/delivery|board|sprints|velocity`, `/sprints/{id}/…`).
  Sprints never pin the CPM schedule (`sprint_overrun` alert instead). Team-level only, never
  per engineer. MCP: `get_team_delivery`/`set_team_delivery`/`list_sprints`/`get_sprint`/
  `plan_sprint`/`start_sprint`/`complete_sprint`/`get_velocity`; skill `planning-sprints`.
  USER_FLOWS §C11.
- **Probabilistic forecast:** `GET /projects/{id}/forecast` and `GET /initiatives/{id}/forecast`
  run a Monte-Carlo simulation (`app/services/forecast.py`, pure) — burn down the remaining items by
  sampling historical weekly throughput (from `TaskStatusHistory`, incl. zero weeks) to report
  P50/P85 completion dates next to the deterministic CPM date. Needs ~3 weeks of throughput;
  reports `sufficient=false` with a reason otherwise. MCP: `get_forecast`.
- **Alerts/digest:** `GET /projects/{id}/alerts` turns project state into actionable alerts
  (deadline misses, overdue milestones, over-allocations, open blockers, unscheduled work) via
  `app/services/alerts.py` (pure). Slack/email *delivery* is a future hook over this output.
- **Blockers** (`app/api/v1/blockers.py`, `Blocker` model) are flagged impediments on a task — the
  leading "work has stalled" signal. Any contributor raises one (`POST /tasks/{id}/blockers`);
  open blockers surface in the `/me` workspace and the alerts digest. Folding blocked-time into the
  composite risk score is a follow-up.
- **Live refresh (SSE):** mutations `publish()` small events (`app/core/events.py`);
  `GET /api/v1/events/stream?token=` streams them; the frontend `useEventStream` invalidates query
  caches. `EVENTS_BACKEND=memory` (default) is in-process; `redis` (the compose files) also
  publishes on the `canopy:events` channel and each API process's listener (started in the app
  lifespan) fans the *other* processes' events out — so the arq worker's syncs, webhook
  processing and claim reaper reach open pages. Each event carries its process's origin (no
  double delivery); a Redis failure degrades to in-process delivery, never a failed request.
- **Initiatives** (`app/api/v1/initiatives.py`) are the program layer above projects: a `Project`
  carries `initiative_id`, and `GET /initiatives/{id}/rollup` aggregates health across sub-projects
  (worst risk/drift, progress, open-decision backlog, on-track vs target). The per-project summary
  is `app/api/v1/projects.py:summarize_project`, shared with `GET /projects/portfolio` so a
  project's headline numbers are computed in exactly one place. **Cross-project dependencies** (a
  hand-off between teams) are allowed only within one initiative (enforced in
  `app/api/v1/dependencies.py`); `GET /initiatives/{id}/critical-path` runs the same `compute_cpm`
  over the union of the initiative's tasks + deps (`app/services/cross_project.py`, pure) to find
  the cross-project critical path + hand-offs. Per-project replan stays project-local (ignores
  cross-project edges).
- Aggregation for the visibility views is also backend-side and pure-where-possible:
  `GET /projects/portfolio` (per-project rollups), `GET /team/capacity?project_id=` (engineer×week
  allocation via `app/services/capacity.py:weekly_capacity`), and `GET /projects/{id}/burndown`
  (remaining/completed per week from `TaskStatusHistory` via `app/services/burndown.py`). Architecture
  topology is `ArchitectureComponent` + `ComponentLink` (system-map edges) + ADRs. Keep new
  aggregations pure and unit-tested.
- **Export snapshots (view outside canopy):** `app/api/v1/exports.py` assembles a point-in-time
  snapshot of a project / initiative / portfolio by **reusing** `summarize_project` + the rollups
  (so numbers match the live views), then renders it to **PDF** (`app/services/export_pdf.py` —
  reportlab, pure Python, no headless browser; includes a vector Gantt `Flowable`) or **CSV**
  (`app/services/export_csv.py`). Snapshot shapes are in `app/services/snapshot.py` (pure holders).
  Delivered as a download (`GET …/export?fmt=pdf|csv`) or saved to Drive
  (`POST …/export/to-drive` → `GoogleDriveConnector.upload_file`). UI: a reusable `ExportMenu`
  in the project / initiative / portfolio headers. USER_FLOWS §S.
- **Document graph (link, don't store):** `DocReference` (`app/models/doc.py`) holds typed *links*
  to docs that live elsewhere (Jira epic fields/remote-links, Drive, Figma, repo) — canopy never
  stores the bytes. Scope is polymorphic (project/initiative/task, like the risk register); dedup
  is in the service (no DB unique on the `url` TEXT column — not portable to MySQL). The AI-driven
  one-time setup samples a Jira connection's epics, an agent proposes a field→kind mapping (stored
  in the connection's `config["doc_field_mappings"]`), and `app/services/doc_graph.py` (pure
  URL/ADF extraction + harvest + coverage roll-up) attaches references to the entity each epic maps
  to. MCP: `sample_epic_doc_fields`/`set_epic_doc_field_mapping`/`harvest_epic_docs`/`get_doc_coverage`
  (skill: `mapping-epic-docs`). USER_FLOWS §V.
- **Design docs (Claude docs + artifacts) over the doc graph:** a `DocReference` row is one
  *document* — `provider` + `external_id` from the pure classifier `app/services/doc_urls.py`
  (exact-host match; claude.ai artifact ids, Drive ids, repo paths…), `format`, `visibility`,
  `review_status` (NULL = an untracked plain link), versions, `summary`. **Register-or-link**
  (`design_docs.register_core`) is the one dedupe path — the API, the Jira harvest and proposal
  apply all use it, so a document already tracked gains a **`DocLink`** (relation basis | gate |
  reference; basis pins a version) instead of a copy. **Kinds are an open slug** backed by the
  `DocKindDef` catalog (label + lifecycle stage + expected flag): reports read the *stage*, never
  the kind name. Writes are ownership-scoped in `app/services/design_docs.py` (planner on the
  doc's home; a contributor on a doc they registered, linking their own tasks; a link's target
  must be editable by the caller). Deleting an entity drops its links and re-homes docs filed
  there (`release_docs_homed_at`, used by `cascade.py`). Views assemble in `doc_views.py`.
  **Review:** `request-review` (writers, agents too) → `approve` (**human-only**, a planner on the
  home; `design_docs.approve` is the single writer of the approved state —
  `tests/test_doc_review_single_writer.py`); a check (`POST /docs/{id}/revisions`) appends new
  versions to `DocRevision` and stamps `last_checked_at`/`link_health`. **Health** flags are
  pure in `app/services/doc_health.py` (never stored) and feed the project alerts
  (`doc_*` kinds), the initiative digest, coverage's `needs_attention`, `/me` approvals and the
  session worklist (`DOC_CHECK_DAYS`, `DOC_GATE_WINDOW_DAYS`).
  **Lifecycle:** accepting an ADR, approving a spec and capturing a baseline pin basis links
  (`design_docs.pin_basis_links`); ADR review + spec bundle report advisory `docs_ready`;
  `POST /architecture/adrs/import-text` makes an ADR from a doc's markdown; proposals stage
  `doc_link` items (`proposalitem.entity_type` is VARCHAR) and carry a `source_doc_id`; draft
  plans carry one too (finalise links it to native tasks / cites it in tickets); exports and the
  retro seeder list design docs; frozen copies are recorded as `DocRevision.snapshot_url`
  (`User.doc_snapshot_store` = repo | drive).
  **Automation:** the `doc-sentinel` subagent works the worklist with the session's own access
  and stages what a doc change implies; `/docs` is the workspace library (`GET /docs?team_id=`,
  `design_docs.team_clause`). The **organization artifact sync** (`app/connectors/
  claude_artifacts.py` + `app/services/claude_sync.py`, worker `claude_artifact_sync` /
  nightly `claude_artifact_full_sync`) pairs listed artifacts with tracked docs through
  `ExternalRef` (`entity_type` "doc"; owners as "user") and writes only through
  `design_docs.apply_source_metadata` (version log `source="sync"`, visibility,
  `source_updated_at` for Claude Docs/Sheets) and `mark_source_missing` (complete, unfiltered
  listings only). `GET /docs/suggestions` lists the caller's own untracked artifacts, live and
  never stored; `POST /docs/register {source_artifact_id}` pairs one explicitly.
  MCP: `register_design_doc`/`link_design_doc`/`promote_design_doc`/`get_design_doc`/
  `list_design_docs`/`list_doc_kinds`/`record_design_doc_version`/`request_design_doc_review`/
  `get_doc_worklist`/`import_adr_from_markdown`/`list_my_untracked_artifacts`/
  `get_artifact_sync_status` (skill `tracking-design-docs`). USER_FLOWS §V5-§V12.
- **Specs (spec-driven development):** `Spec` + `SpecCriterion` (`app/models/spec.py`) capture
  *intent as the source of truth* — a problem statement + explicit, checkable **acceptance
  criteria** — before work begins. Tasks implement a spec via `Task.spec_id`; an agent self-audits
  each criterion (met|unmet) against the implementation and leaves the waiver to a person (a note
  on why it might be waived): an agent token that sets `waived`, changes a criterion a person
  waived or deletes it (or a story or a spec that holds one) gets 403 `human_only`
  (`specs.check_waiver`, inside the one writer, so every path holds; `check_waived_edit`, the
  edit rolled back; `check_delete`, before anything is deleted), and the refusal leaves nothing
  behind. `GET /specs/{id}` returns the audit bundle (stories + criteria + linked tasks +
  readiness from pure `app/services/specs.py`). Criterion verdicts, evidence and text are
  contributor-writable (the engineer/agent records them, a waiver excepted); every
  **structural** spec write — a spec's or a story's create/update/delete (a story's task set or
  cleared included), a criterion's create, structural fields and delete — is a planning write
  on the spec's project and on the project of a task it links or unlinks
  (`ensure_project_editable`, `api/v1/specs.py:_plan_spec`). **Requirements as records** (`docs/LEARNING_SUITE.md` §5, as built §16.5): a
  spec holds `SpecStory` rows (`S-<n>`, a narrative, a priority, its task once it exists); a
  criterion is a story's or feature-wide, with a reference (`AC-2.1`/`AC-0.1`/`AC-4`, unique per
  spec), a kind, a priority, a `design_ref` (`criteria_mapped` reads it) and its evidence.
  **`specs.set_criterion_status` is the only writer of `SpecCriterion.status`** (the PATCH, the
  evidence route, a QA report's cases and the seed all end there) and appends a
  `CriterionEvent` whenever the verdict or its evidence changes
  (`tests/test_criterion_single_writer.py`; `POST /criteria/{id}/evidence`,
  `GET /criteria/{id}/history`, the whole spec's `GET /specs/{id}/history`, both paged by
  `limit` ≤ 1000 and `cursor`; the bundle shows each criterion's last 5 events and
  `history_omitted`, its evidence in short — notes cut to 280 characters, case refs as a
  count, links kept: `specs.cut_note`/`event_summary`). Evidence is bounded: an http(s)
  `evidence_url` ≤ 2048, a note ≤ 4000, ≤ 100 case refs of ≤ 128 characters. A story's task is
  a task of the spec's project. A task's sign-off
  reads `specs.criteria_for_task` (its story's criteria where the spec has stories). **Client
  references** (`ClientRef`, `app/services/client_refs.py`): the spec/story/criterion/evidence/
  draft/feature/ADR creates and an ADR comment take `client_ref` — a resend answers the first record (`existing:
  true`), another person's is `409 client_ref_taken`. MCP: `create_spec`/`add_spec_story`/
  `update_spec_story`/`add_spec_criterion`/`get_spec` (with the latest history)/`update_spec_criterion`/
  `record_criterion_evidence`/`link_task_to_spec` (skill: `spec-driven-development`). Vision +
  roadmap in `docs/AI_NATIVE_EXECUTION.md`; USER_FLOWS §W.
- **Delivery metrics (DORA + flow):** `GET /projects|initiatives/{id}/delivery` computes DORA
  (deploy freq, change-fail rate, recovery time from the §J8 activity feed, each event at the
  time it happened: its optional `occurred_at`, else `created_at`, read only through
  `services.activity.event_time`/`event_time_column`, as a feature's `deployed` check and the
  feed's order read it) + flow (throughput,
  cycle time started→done, lead time, WIP = in-progress category, aging from
  `TaskStatusHistory` + the board) — pure in `app/services/flow_metrics.py`, reusing
  `build_board`/`weekly_throughput` and the stamped status categories.
  **Team-level only — never per-engineer** (Goodhart); reports `sufficient=false`/`null` instead of
  faking thin data. MCP: `get_delivery_metrics`. USER_FLOWS §X; roadmap gap #3 in AI_NATIVE_EXECUTION.md.
- **Outcomes (outcomes over output):** `Outcome` (`app/models/outcome.py`) makes a project/
  initiative a measurable **bet** — a hypothesis + success metric tracked baseline→target→current
  with a verdict (pending|on_track|at_risk|validated|invalidated). Polymorphic scope
  (project|initiative, like the risk register); `current_value` is a manual signal (no KPI
  pipeline). The verdict (`status`) is a person's: an agent token that sets or changes it gets
  403 `human_only`, and a verdict is never cleared (an explicit null `status` is 422
  `invalid_status` for everyone); the numbers, statement, metric and target stay a planner's,
  a planner's session's too (any other session stages them as a proposal's `outcome` item).
  `progress_ratio` is computed (pure `app/services/outcomes.py`); the retro seeder opens
  with an outcomes section so retros evaluate the bet. A **check date** (`check_at`, a
  planner's session may set it; learn's `outcome_check_set` passes on it or the target date)
  raises `outcome_check_due` (pure `alerts.outcome_alerts`; facts and the UTC day from
  `app/services/outcomes_service.py`, nothing while `portfolio.outcomes` is off) once it has
  come while the verdict is unsettled — in the project's alerts (its own outcomes) and the
  initiative digest (the initiative's and its projects'). MCP: `list_outcomes`/`add_outcome`/
  `update_outcome`. USER_FLOWS §Y; roadmap gap #2 in AI_NATIVE_EXECUTION.md.
- **Cross-functional persona + initiative digest:** `User.function` (engineering | product |
  design | architecture | management | leadership) is **orthogonal to `role`** — it makes
  PM/UX/staff/director/exec first-class and drives the **default landing** (`frontend/src/lib/persona.ts`),
  not CRUD (reads stay open; writes gated by `role`). `GET /initiatives/{id}/digest` synthesizes a
  **manage-by-exception** weekly roll-up (pure `app/services/digest.py`, reusing the rollup +
  forecast + blockers + outcomes (the initiative's and its projects', each named with its
  scope, `outcomes_service.digest_outcomes`) + the feature and outcome-check alerts; leads with the
  `attention` exception list) — MCP
  `get_initiative_digest`, skill `daily-standup`. Slack/email **delivery is a hook** over the digest
  (not built, like the alerts digest §I). USER_FLOWS §A7/§R5; roadmap gap #6 in AI_NATIVE_EXECUTION.md.
- **Bounded agency (scoped tokens):** access tokens carry a `scope` claim — `full` (human) or
  `agent`. An `agent` token (minted via `POST /auth/agent-token` by **any signed-in user** — it
  only carries the issuer's own permissions; `HumanOnly` blocks an agent token from minting another;
  gated by `ai.agent_tokens`) acts as its issuer but is blocked (403) from **one-way-door /
  external-write** actions: accepting a `one_way` ADR, finalising a draft plan, `apply_scenario`;
  and from **a person's judgment** (403 `human_only`, with `what_to_do`): a decision's formal
  review (approve / request_changes / reject — it posts plain comments, as its issuer), an
  outcome's verdict, waiving a criterion, changing a waived one or deleting it (or a story or a
  spec holding one), and deleting a draft task with a floor (or a plan holding one).
  Two-way-door actions stay open — the reversibility distinction is the human-in-the-loop
  policy.
  Enforced via `require_human`/`HumanOnly` in `app/api/deps.py` (scope in `app/core/security.py`),
  a person's judgment at its route or its writer. Every such refusal is 403 `{code: human_only,
  message, what_to_do}`: `human_only(what_to_do)` gives a route its own way on (a proposal's
  review/apply/reject `ProposalReviewHuman`, a gate's `GateHuman`, a rule's `RuleHuman`, a
  draft's finalise, a doc's approval), the rest `HumanOnly`'s general one.
  Minted tokens are **persisted as metadata** (`AgentTokenRecord`, `app/services/agent_tokens.py` —
  never the secret) so they can be listed (`GET /auth/agent-tokens`) and revoked
  (`DELETE /auth/agent-tokens/{id}`): the JWT carries a `jti` and `get_current_user` rejects it once
  revoked. UI: the **Agent Setup** tab (`/agent-setup`, all users — mint/list/revoke + plugin & MCP
  setup instructions). USER_FLOWS §A6/§A11; roadmap gap #4 in AI_NATIVE_EXECUTION.md (the
  webhook that auto-runs guardrails on agent PRs stays agent-driven — the server can't crawl code, §N).
- **Teams, pods, owners + leadership notes:** a **team** owns a product/platform and holds
  **pods**; directors/managers sit in `TeamMember` seats (`app/models/org.py`). An initiative
  belongs to a team and has **one or more owners** (`InitiativeLead`: technical / product /
  design / manager; one person may own several); every **project has exactly one owner**
  (`Project.owner_engineer_id`) and a pod; an initiative spans its projects' pods (derived).
  Ownership scopes *planning writes* — initiative owners plan the initiative, team directors plan
  their team's initiatives, a project owner plans their project; everyone else reads; admins
  exempt; no owners + no team = plain role rules — enforced centrally in
  `app/services/access.py`; 403 `{code:"not_initiative_lead"}`. Initiative seats need a planner's
  role; **a project's owner plans it as an engineer too** (never a viewer): tasks, board,
  milestones, dependencies (both ends), replan, baseline, specs, drafts and finalise, delegation,
  intake, gate decisions, profiles and floors, features, the project's proposals and docs. Such a
  route takes `ContributorWriter` + **`ensure_project_planner`**/`ensure_task_planner`;
  `ensure_project_editable` passes an engineer through, so it stands only behind `PlannerWriter`.
  **`project_can_govern`** (a planner's role as well) guards what controls the owner's own work:
  stage policies, pre-approvals, workflow, rules, reassigning a gate; tracking, connectors, ADR
  status moves, the project's own PATCH/DELETE and initiative/team/sprint/scenario/risk/outcome
  writes stay on their role gates, and so do the same changes in a proposal
  (`proposals.planner_only`). `project_can_edit`, `plannable_project_ids` and `planners_of` must agree, and every
  route opened or withheld is in `tests/test_project_owner_plans.py`: add a new one there.
  **Nobody makes themselves an owner:** a project's PATCH (its owner and initiative included) needs
  the right to plan it as it is now, and changing its owner a person (an agent token gets `human_only`);
  changing an engineer record's login is an admin's, in person (`admin_only`/`human_only`);
  creating a record with a login stays a planner's.
  `GET /teams`, `/initiatives/access`, `/projects/{id}/access` (`can_edit`, `can_govern`, and who
  may plan with the reason, by display name, never an email),
  rollup `can_edit`/`leads`/`team_name`/`pods`. **Leadership notes** (`LeadershipNote`,
  polymorphic initiative|project scope + optional decision/risk/outcome/milestone target, kind
  watch|priority|feedback) are leadership's one write (`function=leadership`, team directors, or
  admin); owners acknowledge/resolve with a response; `GET /leadership/review` is the
  business-review roll-up grouped by team (gate `portfolio.leadership`, UI `/review`, the
  leadership persona's landing). USER_FLOWS §R6 / §BR.
- **Feature gates (admin on/off per surface):** two-level catalog (group → feature, e.g.
  `tracking` → `tracking.board`) in `app/services/features.py`; overrides are `FeatureFlag` rows
  (missing row = enabled; effective = own AND group). Enforced via `require_feature`/`FeatureGate`
  (`app/api/deps.py`) attached per-router in `app/api/v1/__init__.py` or per-endpoint
  (gantt/team/auth) → 403 `{code:"feature_disabled", feature}`; webhook intake ACKs-but-ignores
  when `integrations.webhooks` is off. Clients read `GET /features` (admin CRUD `/admin/features`);
  each toggle publishes an SSE `features` event so the React nav/tabs (`useFeatures`,
  `TAB_FEATURES` in `lib/projectNav`) update live. Core flows (auth/projects/tasks/gantt/team/me) are
  deliberately ungated. **When adding a feature, pick its gate (or call it core)** and gate new
  routers at include time. USER_FLOWS §A10.
- Connectors implement the ABC in `app/connectors/base.py` and self-register via `@register`. Sync is
  idempotent through the `ExternalRef` table (`app/services/mapping.py`; a ref names its
  `connection_id` — legacy NULL rows still match any connection — and a `detached_at`). Connector
  tokens are encrypted at rest with Fernet (`app/core/crypto.py`). All outbound HTTP goes through
  `app/connectors/http.py:request_with_retry` (Retry-After + backoff/jitter on 429/5xx).
- **Work trackers are pluggable** (USER_FLOWS §J0): a tracker is a `WorkTracker`
  (`app/connectors/tracker.py`, `@register_tracker`) that declares `capabilities` +
  `config_schema`/`scope_schema` and only **fetches/normalizes** into
  `app/services/tracker_types.py` and writes item **content** — it has **no status write**. The
  engine `app/services/tracker_sync.py` is its only caller (upsert, parents, epic → project,
  watermarks, status map, changelog backfill, sprints, replan) and never imports a concrete
  tracker (`tests/test_tracker_layer.py` pins this + a per-tracker contract). What a connection
  feeds is a **`TrackerBinding`** (project | subtree = a tracker link | query scope, with its
  watermark, mapping, status map, backfill cursor) — a tracker connection created with a
  `project_id` (beside its config; `config.project_id` is refused) binds that project.
  `EngineerIdentity` maps tracker accounts onto engineers. Provider columns are VARCHAR(32), so a new tracker is an enum member + one module
  (CONTRIBUTING "Adding a work tracker"). Shipped: **Jira**, **Linear** (`connectors/linear.py`,
  GraphQL; cycles → sprints; `Linear-Signature` webhooks) and a **generic** ingest/webhook-only
  tracker (`connectors/generic.py`, `direct_read=False`); Linear/generic are opt-in via
  `TRACKERS_ENABLED`, and the admin integration policy lists only trackers in use.
  Neutral surfaces: `/tracker-links`, ingest/file ingest for any
  tracker connection, `/webhooks/{provider}`, `GET /meta/trackers`, `TaskExternalLinksRead.tracker`,
  PR → task matching by any key (`ingest.issue_keys`). Config: `TRACKERS_ENABLED`,
  `TRACKING_DEFAULT_MODE`, `TRACKER_POLL_MINUTES`, `<PROVIDER>_WEBHOOK_SECRET`.
  A project's tracking (`/projects/{id}/tracking`, `app/services/tracking.py`, USER_FLOWS §C12)
  is read/adjusted in place and **switched** native ⇄ mirrored ⇄ another tracker through a plan:
  `plan_switch` (read-only, per-task keep|adopt|publish|release|remap) → `apply_switch` (one
  transaction: detach old binding keeping refs as history, release + remap, new binding, adopt,
  flip mode) → publish (content only, idempotent) → first sync. Preview == apply is pinned by
  `tests/test_tracking_switch.py`; applying is human-only.
- Jira (`app/connectors/jira.py`) is a `WorkTracker`: enhanced JQL search + Agile API (sprints
  mirrored when the binding syncs iterations) + changelog → `TaskStatusHistory`, project statuses →
  the binding's status map. Jira status stays read-only. **Assignee → ownership:** sync maps the
  issue assignee to an `Engineer` (match the tracker identity, then email, then exact name,
  recording the identity, else auto-create — `resolve_assignee_engineer` in
  `app/services/ingest.py`) and sets `Task.assignee_engineer_id`; an issue unassigned in the
  tracker leaves a locally-set owner alone.
- **Decision fitness functions:** an ADR can carry machine-checkable dependency rules
  (`ADRFitnessFunction`: forbid|require between two components). The drift scan evaluates accepted
  ADRs' rules against the observed edges (`FitnessRule` in `app/services/drift.py`); a violation is a
  `fitness_violation` drift event (heaviest weight) that auto-resolves when fixed; the same rule
  twice (ADR, kind, source, target) answers the one there, `existing: true`. MCP:
  `add_adr_fitness`. **Traceability ledger** (USER_FLOWS §G8): `GET /architecture/traceability?
  project_id=` + `/architecture/adrs/{id}/traceability` join a decision to the tasks that implement
  it (`Task.implements_adr_id`, same project only) or touch its components, their PRs and reviews,
  its fitness rules and open drift, with a verdict computed per read (pure
  `app/services/traceability.py`, never stored). MCP: `get_decision_traceability`,
  `link_task_to_decision`.
- **Architecture depth:** `POST /architecture/adrs/import` reads a markdown doc from a GitHub/Drive
  connection and parses it into an ADR (`app/services/markdown_adr.py`, pure). `GET /architecture/adrs/{id}/impact`
  returns directly-affected components plus everything that transitively depends on them
  (`app/services/impact.py` reverse-walks `ComponentLink` edges, pure).
- Webhooks (`app/webhooks/`) verify HMAC **before** parsing, match the repo/project to active
  connections (trackers: the payload's scope hint against each connection's bindings —
  `app/webhooks/trackers.py`), then enqueue `process_webhook` (arq) — never process inline. Intake
  **fails closed**: `require_valid_signature` (or the tracker's `verify_webhook` on the generic
  `/webhooks/{provider}`) answers 403 while the endpoint's `*_WEBHOOK_SECRET` is unset and 401 on a
  missing/forged signature — never accept an unsigned payload. `GitHubConnector.handle_webhook`
  upserts the `PullRequest` cache; a tracker's `handle_webhook` upserts the task via the engine.
- **OAuth 2.0 (3LO)** lives in `app/connectors/oauth.py` (provider configs, authorize-URL, code
  exchange, refresh). Flow: create a `Connection` (no token) → `GET /connectors/oauth/{id}/authorize`
  returns the provider URL (CSRF `state` is a signed short-lived JWT carrying the connection id) →
  provider redirects to `GET /connectors/oauth/callback` (unauthenticated; trust comes from `state`)
  → tokens are exchanged, encrypted, and stored; for Jira the cloudId is resolved and `base_url` set
  to `https://api.atlassian.com/ex/jira/{cloudId}` with `auth_type=oauth`. `Connector.ensure_fresh_token`
  (called by `open_client`) refreshes expired access tokens and persists rotated refresh tokens.
  Set client creds via `*_OAUTH_CLIENT_ID/SECRET` env vars (see `.env.example`).
- **Migrations are real autogenerated Alembic revisions** (no more `create_all` baseline). To change
  schema: edit models, then `alembic revision --autogenerate -m "..."`, review the file, commit.
  Generated files under `alembic/versions/` are excluded from ruff.
- **Three dialects must stay supported: PostgreSQL and MySQL/MariaDB (production) + SQLite
  (dev/local).** Every schema patch (migration) and query must run forward on all three — validate
  against real Postgres and MySQL, not just SQLite. Keep these portability rules intact:
  - **No forced table rebuilds on the server DBs.** Use `op.batch_alter_table(...)` with the default
    `recreate='auto'` (SQLite rebuilds; Postgres/MySQL get a native `ALTER`). `recreate='always'`
    breaks Postgres (drops a PK that FKs depend on) and MySQL (duplicate FK constraint names in the
    temp table).
  - **Enum changes are dialect-branched** (see `_alter_enum_column` in the migrations): recreate the
    native TYPE on Postgres, `MODIFY` the column on MySQL, CHECK-swap via batch on SQLite. Adding an
    enum *column* via `ALTER` needs the Postgres TYPE created first (`enum.create(bind, checkfirst=True)`).
  - **Naive UTC datetimes only** (`utcnow()` in `models/base.py` is tz-naive) — asyncpg rejects
    tz-aware values for `TIMESTAMP WITHOUT TIME ZONE`. MySQL keeps sub-second precision via the
    `DATETIME(6)` compiler hook in `models/_dialects.py`.
  - **Long free-text columns use `Text`, not bare `str`** — unbounded `str` becomes `VARCHAR(255)` on
    MySQL and truncates/errors. Short/identifier/indexed columns stay `str` (VARCHAR).
  - **Postgres/MySQL enforce foreign keys; SQLite does not by default.** Don't rely on SQLite's lax
    enforcement — handle cascade/ordering explicitly (e.g. clear self-references before bulk-deleting).
    Deleting a `Task`/`Project` goes through `app/services/cascade.py` (`delete_task_cascade` /
    `delete_project_cascade`), which clears FK-referencing rows in child→parent order — a bare
    `session.delete()` 500s on PG/MySQL and silently orphans on SQLite. `tests/test_cascade_delete.py`
    verifies it under `PRAGMA foreign_keys=ON` over the full demo graph, so a missed table fails CI.
    A live dependency, milestone, allocation or time off is deleted through
    `cascade.delete_planning_row` (it marks the scenario copies removed, so a scenario apply never
    brings it back), and a new DELETE route or foreign key must be covered by
    `test_every_delete_route_answers_and_leaves_no_reference` (`tests/test_delete_portability.py`).
  - **No `UPDATE` or `DELETE` whose subquery reads the table it changes:** MySQL refuses it (error
    1093) though SQLite, PostgreSQL and MariaDB accept it. Read the ids first or filter directly
    (`tests/test_delete_portability.py`).
  - **A loop that rolls back its session** (a long poll, a retry) refreshes `caller.user` and
    `caller.token` before reading them again: the rollback expires them.
  - **MariaDB 11.6.2+** turns `innodb_snapshot_isolation` on, so a locking read or update of a row
    committed since the transaction's snapshot fails (1020) where MySQL reads it: every engine goes
    through `app/core/db.configure`, which turns it off on each connection (`tests/test_db_engine.py`;
    CI runs the concurrent claims and shares on 11.8).
- MCP tools (`plugin/mcp_server/tools/`) are curated — one per architect intent, not a 1:1 mirror of
  REST routes (~200 across projects/planning/proposals/work queue/connectors/tracking/team/architecture/
  scenarios/specs/docs/delivery/outcomes/sprints/learning suite/lifecycle; tracker tools are neutral — `sync_tracker`,
  `link_tracker_item`, `ingest_work_items`, `finalize_draft_plan`, `*_project_tracking`). Skills
  are runbooks (`updating-canopy` — the
  session operating guide every canopy session starts from, `harvesting-signals`,
  `persona-playbooks`, `planning-roadmaps`, `writing-adrs`, `syncing-trackers`, `mcp-ingest`,
  `capacity-planning`, `decision-deadline-nudger`, `pr-to-adr-linker`, `drafting-tickets`,
  `mapping-epic-docs`, `tracking-design-docs`, `planning-sprints`, `working-the-board`,
  `spec-driven-development`, `daily-standup`, `working-the-queue`, `implementing-tasks`,
  `reviewing-changes`, `verifying-changes`, `working-with-the-learning-suite`,
  `working-a-feature`); subagents do
  isolated multi-step work
  (`tracker-sync`, `gantt-planner`, `risk-analyst`, `drift-sentinel`, `scenario-architect`,
  `delivery-enricher`, `signal-harvester`, `doc-sentinel`, `task-implementer`, `change-reviewer`,
  `qa-verifier`). Add a tool when Claude needs a new verb; register it
  in `mcp_server/server.py`, through `refusals.Answering`: a refusal a tool does not read itself is
  answered as `{ok: false, status_code, error, what_to_do}`, and canopy not answering stays a tool
  error in plain words (a write may have been made) — never a bare HTTP error
  (`tests/test_refusals.py` calls every tool).
- **Background schedules (arq worker):** `app/workers/worker.py` runs cron jobs — the agent work
  queue's reaper (`reap_work_claims`: lapsed claims expire, waiting gates escalate), the tracker
  reconciliation poll (`tracker_incremental_sync` over every enabled direct-read tracker), a
  **nightly changelog backfill**
  (`tracker_history_backfill`, bounded per binding via its cursor) and a **nightly risk-snapshot sweep** (`capture_risk_snapshots` → `run_risk_snapshots`)
  so the risk timeline is a real trend; with a `claude` connection, the organization artifact
  sync (`claude_artifact_sync` every `CLAUDE_SYNC_MINUTES`, `claude_artifact_full_sync` nightly). Drift carries a **scan log** (`DriftScan`): `GET .../drift`
  returns `last_scanned_at` + `scan_due` (true when code bindings exist but the scan is missing or
  >7 days old), surfacing staleness so the Drift Sentinel re-scans (the server can't crawl code).
- **Startup refuses guessable secrets** (`app/core/startup_checks.py`): the API lifespan and the
  worker's `on_startup` stop on an empty, published-placeholder or <32-byte `SECRET_KEY`; seeding
  refuses to create the first admin with a placeholder or <8-char password; the MCP server refuses
  HTTP beyond loopback without `CANOPY_MCP_AUTH_TOKEN` — unless `CANOPY_MCP_AUTH_MODE=per_caller`,
  where every request must carry the caller's own canopy token, validated with the API. The checks run at startup, not import, so
  tests/Alembic/scripts are unaffected — keep it that way, and don't add an "allow insecure" switch.
- **Observability:** `GET /api/v1/health` (liveness, also reports `demo_mode`) and
  `/api/v1/health/ready` (DB check) for orchestration; structured logging via `app/core/logging.py`.
- **Demo / seeded-data mode (`DEMO_MODE`, local/dev only):** a repo-resident dataset in
  `app/services/seed/` (`catalog.py` = declarative schema, `ecommerce.py` +
  `ecommerce_projects.py` = data, `loader.py` = build/reset engine) that fills
  every UI surface; an admin loads/resets it from the UI (`/admin/demo`, `app/api/v1/admin_demo.py`,
  double-gated on admin **and** `DEMO_MODE` via `require_demo_mode`). `clear_all_data` wipes by
  iterating `SQLModel.metadata.sorted_tables` in reverse (nulling self-FKs first — portability rule),
  keeping the acting admin + superuser. Demo connectors (`config.demo=true`) are served by an offline
  HTTP mock (`app/connectors/demo.py`) injected at `Connector.open_client`, so Jira/GitHub/Drive
  sync + reads work without credentials. Extend the seed as features grow (it backs e2e). The
  narrative is a fictional **online retailer** (generic e-commerce, `example.com` placeholders):
  Checkout Modernization / Search & Discovery / Delivery Promise / Marketplace Launch / Holiday
  Peak Readiness over 10 projects, organised into two teams with pods, directors and managers,
  owned via `InitiativeLead` seats, every project with one owner, and a CTO / CPO with seeded
  leadership notes. The loader is generic: datasets are `Dataset` holders registered in
  `seed/__init__.py:DATASETS`, picked by `DEMO_DATASET` (default `ecommerce`; an unknown value
  falls back to the default) or per reseed (`?dataset=`). The loader silently skips unresolvable
  names, so `tests/test_demo_seed.py` pins every cross-reference. USER_FLOWS §Z/§Z1a.
- **Frontend tests:** Vitest (`npm run test`) covers pure helpers (e.g. `src/lib/horizon.ts`); CI
  runs it between lint and build. Extract pure logic out of components to keep it testable.

## Code standards (enforced by CI — keep them green)
- **Python is strictly typed.** Every function/method is annotated (ruff `ANN`), and `mypy app` must
  pass with no errors (configured in `pyproject.toml`: `disallow_untyped_defs`, `no_implicit_optional`,
  `warn_return_any`, pydantic plugin). New code must keep mypy clean.
- **Use Pydantic models at API boundaries.** Request/response shapes live in `app/schemas/` as Pydantic
  models (DB models are SQLModel). Don't return bare dicts from routes where a schema fits.
- **SQLModel + mypy patterns:** wrap model columns in `col(...)` for `order_by`/`where` so they
  type-check; a model `id` is `int | None`, so guard/assert it's set (it is after `flush`) before
  using it as a non-optional value. Coerce `Any` from `dict`/`resp.json()` with `str(...)`/`list(...)`.
- **Frontend is TypeScript + ESLint** (`typescript-eslint` + `react-hooks`), lint runs with
  `--max-warnings 0`. `tsconfig` is strict (`noUnusedLocals`/`noUnusedParameters`). No `any`.
- Ruff/mypy/eslint configs are the source of truth; tune them in `pyproject.toml` / `eslint.config.js`
  rather than scattering inline ignores.

## Gotchas (decisions already made — don't "fix" these back)
- Auth uses **`bcrypt` directly**, not `passlib` (passlib is unmaintained and breaks with bcrypt 4.x).
- GitHub/Drive connectors use **`httpx`**, not `githubkit`/google SDKs (fewer deps, stable REST).
- The Gantt is a **custom SVG component**, not a third-party Gantt lib (so it builds/typechecks in CI
  without a browser). SVAR/frappe are a possible upgrade.
- The `User` table is named `app_user` (`user` is reserved in Postgres).
- **`sqlmodel` is capped `<0.0.45`**: 0.0.45 maps `datetime` to a tz-aware `UTCDateTime` that rejects
  the naive UTC datetimes canopy stores (see the portability rules) — lifting the cap means migrating
  every datetime field, not bumping a version. **`fastmcp` is capped below its next major**, and
  **`ruff`/`mypy` are pinned exactly**, so a fresh clone's CI can't go red on an upstream release;
  bump them deliberately (Dependabot opens the PRs).

## Setup, CI, and git hooks
- `scripts/setup.sh` — idempotent environment bootstrap: creates `backend/.venv`, installs Python +
  Node deps, and only reinstalls when something is missing or a lockfile changed. Works on a vanilla
  VM with just the repo checked out (requires `python3` and `node`/`npm` on PATH).
- `scripts/ci.sh` — basic CI: runs `setup.sh`, then backend `ruff` + `mypy` + `pytest` and frontend
  `eslint` + `test` (vitest) + `build`.
- **pre-commit** hook (`.githooks/pre-commit`): backend `ruff`+`mypy`+`pytest` (if `backend/` changed)
  and frontend `eslint`+`test`+`build` (if `frontend/` changed). `RUN_ALL=1` forces both.
- **pre-push** hook (`.githooks/pre-push`): runs `scripts/ci.sh` (full CI, self-bootstrapping) before
  every push; a failure aborts the push.
- Install both hooks once per clone: `scripts/install-hooks.sh` (sets `core.hooksPath=.githooks`).
- Don't bypass with `--no-verify` — fix the failure.
- **GitHub Actions** (`.github/workflows/ci.yml`) runs the same gate on every PR and push to `main`,
  plus what the hooks can't: backend tests on Python 3.11/3.12/3.13, `alembic upgrade head` on SQLite +
  real PostgreSQL/MySQL/MariaDB with an `alembic check` drift test (skipped on SQLite, where the
  VARCHAR→TEXT widenings are deliberate no-ops), and an MCP-server import smoke test after the
  plugin's unit tests (`plugin/mcp_server/tests/`).
  `.github/dependabot.yml` proposes weekly dependency PRs.
- Open-source hygiene: Apache-2.0 (`LICENSE` + `NOTICE`); `CONTRIBUTING.md`, `SECURITY.md`
  (private vulnerability reporting) and `CODE_OF_CONDUCT.md` at the root; issue/PR templates in
  `.github/`. Demo/seed data must stay fictional.
