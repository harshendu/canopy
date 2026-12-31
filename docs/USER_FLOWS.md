# Canopy — User Flows

> **This document is the source of truth for user-facing flows and must be kept in sync with the
> code.** When a flow is added, changed, or removed, update this file in the same change. If a flow
> exists only via the API or the Claude plugin (no UI yet), it is still documented here and flagged.

Canopy is a tool for a **software/technical architect** to manage the architecture and delivery of a
codebase. It has two front doors over one FastAPI backend:

- **React dashboard** (`frontend/`) — the visual cockpit the architect clicks through.
- **Claude plugin** (`plugin/`) — an MCP server + skills + subagents that let the architect drive
  canopy conversationally, and let Claude run multi-step work.

Both call the same REST API (`/api/v1/...`). Throughout, **API** = REST endpoint and
**MCP** = the equivalent Claude plugin tool.

> **Looking ahead:** a critique of these flows and a proposed revision/extension live in
> [`PROPOSED_FLOWS.md`](./PROPOSED_FLOWS.md); the delivery philosophy behind those proposals is in
> [`EXECUTION_PHILOSOPHY.md`](./EXECUTION_PHILOSOPHY.md). The design for agent sessions that pull
> delegated tasks from canopy and move them through gated stages is in
> [`AGENT_EXECUTION.md`](./AGENT_EXECUTION.md). This file remains the source of truth for
> what is *built*; those are the source of intent for what *should change*.

## Actors
- **Architect** (primary) — plans, schedules, manages the team, records decisions.
- **Admin** — an architect with `admin` role; the only one who can create new users.
- **Claude** — acts on the architect's behalf through the plugin's MCP tools / skills / subagents.

## Source-of-truth boundaries (affect every sync flow)
- **Every task's status has exactly one owner** (`Task.status_owner`): **canopy** for a task only
  canopy knows (every task of a **native** project, plus canopy-only work — milestones, spikes —
  in a **mirrored** one), or the **external tracker** (Jira today) for a task mirrored from it.
  canopy moves only canopy-owned tasks (§C9) and **never writes status to a tracker** — a
  mirrored task's status is read-only in canopy and changes only when its tracker says so.
  Every status change, native or synced, goes through one write path that records history.
- **Jira** owns the epics/stories it mirrors into canopy and their **status**. Canopy syncs
  *from* Jira and **never writes status back**. **Scoped exception (§C10):** from an
  architect-reviewed **draft plan**, canopy can **create** new tickets and **update ticket
  content** (summary / description / story points + the epic→story parent link) — but **status is
  still never written**; the new issues flow back in via the normal Jira sync.
- **GitHub** owns code + some architecture docs. **Google Drive** holds design docs. Canopy reads
  these on demand and caches lightly. **Scoped write (§S):** canopy can *upload an export snapshot*
  (a generated PDF/CSV) into a connected Drive — it stores its own artifacts there but still does
  not own the design docs it reads.
- **Claude** (claude.ai) owns the **Claude Docs and artifacts** a session publishes — design docs,
  pages, prototypes, diagrams. Canopy keeps one record per document (link, identity, kind,
  version, a short summary, review state, links to the work) and **never receives the content**;
  a Claude session registers and re-checks them (§V5). A Claude doc joins shared work only once
  it is **shared in Claude** (§V6).

---

## UI. App shell & navigation conventions (apply to every screen)

The authenticated dashboard renders one **persistent layout route** (`ProtectedLayout` in
`frontend/src/App.tsx`, an `<Outlet/>` shell) so the nav rail and the preview drawer survive
navigation instead of remounting per page. These conventions are shared by every flow below; a page
that navigates must follow them.

- **Collapsible left nav rail** (`components/Sidebar.tsx`, config `lib/nav.ts`): every primary +
  admin destination is a link with an **SVG icon** (`components/icons.tsx`). A chevron toggles the
  rail between the full `w-56` (icon + label) and a `w-16` **icon-only rail** (label becomes a
  hover tooltip); the choice is persisted in `localStorage` (`canopy_sidebar_collapsed`). The
  Reviews entry keeps its live open-count badge (a dot when collapsed). Admin links sit under an
  "Admin" divider. The current-user switcher + sign-out live at the foot of the rail (avatar-only
  when collapsed). Which links appear is still role/feature-gated (`visibleNavItems`, §A10).
- **Right-side preview drawer** (`components/PreviewPanel.tsx`, `lib/preview.tsx`): a plain click on
  a link to a **project / initiative / scenario** opens a peek in a right drawer (key facts + status
  + "Jump to" deep-links) **before** navigating — the user commits with **"Open full view →"** (or a
  Jump-to chip). Backdrop-click, the ✕, and **Esc** dismiss it. The trigger is `PreviewLink`
  (`components/PreviewLink.tsx`), which renders a real `<a href>`: **⌘/Ctrl/middle-click still opens
  the full page directly** (and in a new tab), so the preview never traps a power user. Preview
  targets + their routes are the pure `lib/previewTarget.ts`.
  - **What previews vs. navigates directly:** entity records (project / initiative / scenario) preview.
    **Wayfinding** links do not — sidebar items, breadcrumb crumbs, the back arrow, section links
    (e.g. Initiative → Scenarios, My work → Today), and the Reviews alert banner navigate straight
    through, because a "peek" of a list/section or a back-step is noise.
- **Standard page header** (`components/PageHeader.tsx`): every page renders its title, optional
  subtitle, and right-aligned actions through one header. Nested/detail pages also carry
  **breadcrumbs** + a **back arrow** to the logical parent (derived from the breadcrumb trail):
  Projects → *Project*; Initiatives → *Initiative* (→ Scenarios → *Scenario*); My work → Today;
  Reviews → *Review*. Top-level list pages show title + subtitle only (no back/breadcrumbs).
- **Iconized tabs:** both the project cockpit (`ProjectView`, §B3) and the scenario workspace
  (`ScenarioWorkspace`, §T3) use a **two-level** icon nav — domain workspaces (primary) over the
  active group's views (secondary), replacing the old single-level strips (a 17-tab
  horizontal-scroll / a 10-tab wrapping row). The pure nav models are `lib/projectNav.ts` /
  `lib/scenarioNav.ts`.
- **First-run guide:** on a brand-new, **empty install** (no projects *and* no engineers) the `/`
  landing shows a **Get started** checklist (`components/GetStarted.tsx`) — create a project → add
  the team → connect Jira/GitHub/Drive → break down + schedule — instead of routing the installing
  admin (whose `function` defaults to `engineering`) to an empty `/me` that tells them to "ask an
  admin" (themselves). Once any project/engineer exists, persona landing (§A7) resumes.
- **Resilient states:** an app-level **error boundary** (`components/ErrorBoundary.tsx`) keeps one
  bad view from blanking the whole SPA, and async panels distinguish an **error** from an empty
  state (`components/QueryError.tsx`) — a failed `/alerts` reads "couldn't load", never a false
  "On track"; a failed `/portfolio` never reads "No projects yet". The SSE live-refresh (§K)
  reconnects after a transient drop instead of closing permanently.

---

## A. Authentication & access

### A1. Log in
- **Actor:** any user · **UI:** `/login`
- **Steps:** enter email + password → submit. On success a JWT is stored in the browser
  (`localStorage`) and the app routes to `/portfolio`. On failure an "Invalid email or password"
  message is shown.
- **API:** `POST /api/v1/auth/login` (form-encoded `username`/`password`) → `{access_token}`.
- **Notes:** the first admin is seeded at backend startup from `FIRST_SUPERUSER_EMAIL` /
  `FIRST_SUPERUSER_PASSWORD` when that account doesn't exist yet; startup refuses to create it with
  a password under 8 characters or a published placeholder (`changeme`, …), and the backend won't
  start at all without a strong `SECRET_KEY` (`app/core/startup_checks.py`). The token is sent as
  `Authorization: Bearer <jwt>` on every request.

### A2. Sign out
- **UI:** sidebar "Sign out" clears the stored token and returns to `/login`.

### A3. User & role management *(admin)*
- **Roles:** `admin`, `architect`, `engineering_manager`, `engineer`, `viewer` (plus a legacy
  `member` ≈ architect, kept for back-compat and not offered in the UI).
- **UI:** `/admin/users` (admin only, shown in the sidebar only for admins) — provision by email
  (email + temp password + role + **function** + name), change a user's role or function,
  **reset a password** (inline per-row form), and deactivate / reactivate. Closes v1's API-only
  registration gap.
- **API:** `POST /api/v1/auth/register` (admin), `GET /api/v1/auth/users` (admin),
  `PATCH /api/v1/auth/users/{id}` (admin; role / function / is_active / full_name — you can't
  deactivate yourself, and the **last active admin** can't be demoted or deactivated, so an
  install can't lock itself out), `POST /api/v1/auth/users/{id}/password` (admin resets;
  **human-only** — an agent token (§A6) can't rotate credentials).
- **Self-service password:** every user can rotate their own password from the sidebar
  ("Change password", current password required) — `POST /api/v1/auth/me/password` (human-only).
  Passwords are min 8 chars (enforced on register/reset/change).
### A3a. Role enforcement (Roles × flows) **[new]**
Write access is now enforced server-side per the v2 matrix; **reads stay open to any
authenticated user** (viewers included). Enforced via role-group dependencies in
`app/api/deps.py` (`ArchitectWriter` / `PlannerWriter` / `ContributorWriter`; admin always
allowed; legacy `member` ≈ architect):

|Domain                                   |admin|architect|eng-manager|engineer|viewer|
|-----------------------------------------|-----|---------|-----------|--------|------|
|Users (register / role / active)         |rw   |r        |r          |r       |r     |
|Project create / settings / holidays (B) |rw   |rw       |r          |r       |r     |
|Plan: tasks / deps / milestones / replan |rw   |rw       |rw         |own task; own project|r     |
|Capacity: engineers / roles / alloc (F)  |rw   |rw       |rw         |r       |r     |
|ADR propose / comment (G2/G6)            |rw   |rw       |rw         |rw      |r     |
|ADR status transition / components       |rw   |rw       |rw         |r       |r     |
|Risk mitigations (Q)                     |rw   |rw       |rw         |r       |r     |
|Connectors: create / authorize / delete connection (J)|rw|rw    |–          |–       |–     |
|Connectors: sync / ingest / push-to-Jira / harvest / links (J)|rw|rw|rw      |–       |–     |
|Connectors: connect my own account — per-user SSO (J2a)|rw|rw   |rw         |rw      |–     |
|Connectors: list + read external / export download (J6/S)|r|r   |r          |r       |r     |

- **Engineer "own task":** an engineer (linked via `Engineer.user_id`) may `PATCH` only a task
  whose `assignee_engineer_id` is theirs (e.g. update progress); creating/deleting tasks, editing
  the dependency graph, and replanning are for whoever may plan the project.
- **Engineer "own project":** an engineer who is a project's **owner** plans that project and no
  other (§R6 lists what that opens and what still takes a planner's role). A viewer never plans.
- **Connectors (J):** connection lifecycle + the shared/service OAuth authorize is `ArchitectWriter`
  (admin/architect); sync, ingest, draft finalise, doc harvest, tracker links, and status-history
  are `PlannerWriter` (+ eng-manager). Per-user SSO connect (J2a) is open to any contributor (non-viewer)
  when the admin's `allow_user_connect` permits it. **External writes are also human-only** —
  push-to-Jira (§C10) and export-to-Drive (§S) reject `agent`-scope tokens (§A6); ingest, the draft
  record-push, and sync stay open to agents (internal, idempotent two-way-door). Enforced in
  `connectors.py` / `drafts.py` / `exports.py`; the `oauth/callback` is intentionally unauthenticated
  (trust via signed `state`).
- **The web app hides** write controls the current role can't use (a pure `src/lib/permissions.ts`
  mirrors the matrix); the server is the real gate and returns `403` regardless.
- **Not enforced yet:** the engineer "own-allocation / availability" carve-out (that self-service
  flow is §F4, not built) — capacity writes are planner-only for now. Decision **rules/approval
  gates** (G3) remain advisory.

### A4. Get current user
- **API:** `GET /api/v1/auth/me`. The web app caches this to gate admin-only nav.
- **API:** `GET /api/v1/auth/session` returns the active session — the effective (possibly
  impersonated) user plus the real admin behind it when impersonating (§A9). Backs the bottom-of-
  sidebar account display and the impersonation banner.

### A5. Engineer ↔ login link & workspace **[new]**
- A team **Engineer** record can be linked to a login via `Engineer.user_id` (set on the **Team**
  page's per-engineer "link to a login" select, or `PATCH /api/v1/team/engineers/{id}`; both
  **an admin's, in person**, since the link carries the engineer's seats: `403 admin_only`, or
  `human_only` for an agent token. A planner may still name the login when they *create* the
  record, which holds no seat yet). That link
  powers the engineer **workspace** (§M): a logged-in user sees the tasks and decisions tied to
  their engineer record.
- **Not built (v2 §A5):** self-service `/onboarding` (engineers confirming their own
  timezone/skills/hours) — an admin sets these on the Team page for now. **OIDC/SSO** and the
  `HttpOnly`-cookie token model (v2 §A1) are also not built; auth remains a `Bearer` JWT.

### A6. Bounded agency — scoped agent tokens **[new]**
As agents do more of the writing, their authority should be **intentionally constrained** (Team
Topologies / "bounded agency"; the reversibility distinction *is* the human-in-the-loop policy —
see [`AI_NATIVE_EXECUTION.md`](./AI_NATIVE_EXECUTION.md) §3/§8, roadmap gap #4). An access token
carries a **scope** claim: `full` (a human login — does anything its role allows) or `agent` (a
bounded token an architect hands to Claude). An `agent` token acts **as its issuer** but is
forbidden from **one-way-door / external-write** actions; **two-way-door** actions run freely
(bias to action on reversible work).
- **Mint:** `POST /api/v1/auth/agent-token` (**any signed-in user** — the token only carries the
  issuer's own permissions, so this is safe; `HumanOnly` stops an agent token from minting another)
  → an `agent`-scoped JWT for the current user (`{label?, expires_minutes?}`, default 7 days, max
  30; gated by the `ai.agent_tokens` feature). Configure the plugin's `CANOPY_API_TOKEN` with this
  instead of a full login token. Minted tokens are **persisted as metadata** (`AgentTokenRecord` —
  never the secret, which is shown once) so they can be listed and revoked; the JWT carries a `jti`
  and `get_current_user` rejects it once revoked. **List/revoke:** `GET /auth/agent-tokens` (your
  tokens + expiry + status) and `DELETE /auth/agent-tokens/{id}` (revoke, `HumanOnly`). UI: the
  **Agent Setup** tab (§A11).
- **Scope (narrowing):** a token can be minted for given agent **roles** (`roles`, e.g.
  `["reviewer"]`) and **projects** (`project_ids`), with a limit on how many tasks it may hold at
  once (`max_active_claims`, default 1, max 10) — empty lists mean "whatever the issuer may do",
  so existing tokens are unchanged. The work queue enforces them (§AE): a claim for a role the
  token lacks is `403 role_not_allowed`, other projects' tasks are never offered, and a token at
  its limit gets back the claim it holds. `GET /auth/session` reports an agent token's
  scope (`agent_token`), and each token records **when it was last used** (`last_used_at`,
  refreshed at most once a minute) — shown on the Agent Setup list.
- **What an agent token is blocked from (403):** delegating a task, switching a project's agent
  intake, changing a project's owner or an engineer's login (§R6, §A5), taking work back, and
  deciding or reassigning a gate (§AE — and `409 use_work_claim`
  on moving a delegated card); accepting a decision that is **not explicitly
  two-way** (`PATCH /architecture/adrs/{id}` → `accepted` unless `reversibility=two_way` — an
  *unclassified* decision fails closed too, §G2); **finalising a draft plan**
  (`POST /draft-plans/{id}/finalize`, §C10 — real work, and an external write when the project
  mirrors a tracker); **applying a scenario** to the
  live plan (`POST /scenarios/{id}/apply`, §T5); **reviewing/applying/rejecting a change proposal**
  (§AA — the agent stages, the human commits); **a person's judgment** (`403 human_only`, with the
  `field` and `what_to_do`): a decision's formal review — an approve, request_changes or reject,
  or a comment as another engineer or author (§G3) — an outcome's verdict (§Y1), waiving an
  acceptance criterion, changing one a person waived or deleting it, or a story or a spec that
  holds one (§W2), and removing a draft task whose profile carries a floor, or a plan holding
  one (§C10.1); and **credential / role /
  admin-config mutations** — registering or updating a user (`POST /auth/register`,
  `PATCH /auth/users/{id}`, which set an initial credential or grant a role) and toggling feature
  gates / integration strategy (`PATCH /admin/features/{key}`, `/admin/integrations/{provider}`).
  This keeps an admin's agent token from escalating to a fresh full-scope admin account (the
  credential rule `reset_password` already honored, now consistent across every credential/authority
  path). Everything else (creating/updating tasks, proposing/refining decisions, accepting *two-way*
  doors, specs, blockers, risks, draft authoring, **staging + withdrawing proposals**) stays open.
  **Every such refusal answers `403 {code: "human_only", message, what_to_do}`** (the M4 trials'
  finding 9, LEARNING_SUITE.md §16.17: a proposal's apply and reject answered a bare sentence
  that named no way on). The routes with a way of their own say it — a proposal's review, apply
  and reject (`ProposalReviewHuman`: "A proposal is reviewed, applied or rejected by a planner
  in canopy's Reviews queue. While it is open, a session may change it (revise_proposal) or
  withdraw it (withdraw_proposal): tell the user it is waiting for their review."), a gate's
  decide and reassign (`GateHuman`), a delivery rule's create, edit and delete (`RuleHuman`:
  stage it as a `rule` proposal item), a draft plan's finalise (`DraftFinaliseHuman`) and a
  document's approval (`DocApprovalHuman`: ask with `request_design_doc_review`); every other
  route keeps the general one (`HUMAN_ONLY_WHAT_TO_DO`), its `message` the sentence it answered
  before. The plugin's refusal carries canopy's `what_to_do` for a `human_only` when canopy gives
  one, else the tool's own hint.
  Enforced in `app/api/deps.py` (`require_human` / `HumanOnly`, `human_only(what_to_do)` for a
  route's own words; a person's judgment where its route
  or its writer knows the change: `_agent_author`, `_check_verdict`, `specs.check_waiver`,
  `specs.check_waived_edit`, `specs.check_delete`, `drafts.check_delete`); the scope rides in
  the JWT (`app/core/security.py`), and
  `GET /auth/session` reports it so a session can see its own limits.
- **What a session reads when canopy says no** (any of the plugin's tools): `{ok: false,
  status_code, error, what_to_do}`, `error` being the API's own detail (its code and message) and
  `what_to_do` canopy's, the tool's own hint, or a general one for the status (401: mint a new
  token in Agent Setup). Never the API's address: before, the tools without a form of their own
  answered the bare HTTP error (`plugin/mcp_server/refusals.py`, `tests/test_refusals.py`). When
  canopy **does not answer** (unreachable, timed out, the connection lost) the tool fails with a
  plain sentence instead: it is no refusal, as a write may have been made, so the session reads
  the record before it tries again.
- **Not built:** auto-running the coherence guardrails (drift + PR-to-ADR + fitness) on an
  agent-authored PR via webhook — the server can't crawl code itself (§N4), so that scan stays
  agent-driven; the webhook→agent trigger is the remaining piece of roadmap gap #4.

### A7. Cross-functional persona (`function`) + per-persona landing **[updated]**
A user carries a **`function`** — `engineering | product | design | architecture | management |
leadership` — **orthogonal to their access `role`** (roadmap gap #6; the stakeholder model in
[`AI_NATIVE_EXECUTION.md`](./AI_NATIVE_EXECUTION.md) §5). It makes PM/UX/staff/director/exec
first-class identities (not all "viewer") and drives the **default landing surface**, *not* CRUD —
reads stay open everywhere; writes are still gated by `role`. Personas are a **lens, not a wall**.
- **API:** `function` is set on `POST /api/v1/auth/register` and `PATCH /api/v1/auth/users/{id}`
  (admin) and returned on `GET /api/v1/auth/me` (defaults to `engineering`).
- **UI:** on login (and the `/` root) the app routes to the persona's home (`src/lib/persona.ts`):
  **leadership / product / design → `/portfolio`** (the cross-project Home + "needs attention"
  band, §B1 — read-first, and always on, unlike `/initiatives`), **management → `/team`** (which
  now leads with its own "needs attention" band — open blockers + over-allocated engineer-weeks,
  ahead of the engineer/role admin forms), **architecture → `/decisions`**, **engineering → `/me`**.
  The current-user row at the sidebar foot (`UserSwitcher`) shows the persona label next to the
  role, so the "lens" is legible at a glance, not just implied by the landing route. Any user can
  still navigate anywhere — it only sets where you land.
- **Not built:** bespoke per-persona *dashboards* (each persona sees the shared surfaces — now with
  a persona-relevant attention band on the ones that needed it — not a fully custom-built page);
  admin **UI** to edit a user's function (API-only).

### A8. Integration strategy — per-provider read/write policy *(admin)* **[new]**
Setting up connectors is heavy and a single shared token can't always fit, so the **admin chooses,
per provider** (Jira / GitHub / Drive), *how* canopy reads and writes — independently on a **read
axis** and a **write axis**. The policy is the control plane every connector path consults; the
absence of a setting reads back as the default (**direct/direct**), so existing installs are
unaffected until an admin opts in. (Phase 1 of a larger plan — per-user SSO, MCP-orchestrated
ingest, and file-drop ingest are later phases.)
- **Read strategy** — `direct` (canopy polls / accepts webhooks using its **own credentials** when
  available, degrading silently when not), or `mcp` / `file` (canopy does **not** call the provider
  API — data arrives via Claude over MCP or a file drop). *Phase 1 wires `direct` only; `mcp`/`file`
  are shown but not yet selectable.*
- **Write strategy** — `direct` (canopy writes with its own credentials), `mcp` (the write is
  **routed through Claude**; canopy's direct write paths refuse with `403`), or `disabled`
  (read-only — writes blocked).
- **UI:** `/admin/integrations` (admin only, in the sidebar for admins) — one row per provider with
  a Reads and a Writes select (`frontend/src/pages/AdminIntegrations.tsx`).
- **API:** `GET /api/v1/admin/integrations` (all providers, defaults synthesized) and
  `PATCH /api/v1/admin/integrations/{provider}` — both admin-gated (`AdminUser`).
- **Enforcement** (`app/services/integration_policy.py`): the reconciliation poll
  (`app/workers/worker.py`) and webhook intake (`app/webhooks/trackers.py`, `github.py`) stand down
  when reads ≠ `direct`; the direct write paths — **finalising a draft into a tracker** (§C10) and
  **export-to-Drive** (§S) — return `403` when writes ≠ `direct`. Orthogonal to the bounded-agency gate (§A6).
- **Built in Phase 2:** per-user SSO connections (`allow_user_connect` + per-user OAuth, §J2a).
- **Built in Phase 3:** MCP-orchestrated ingest (Claude pushes external data in idempotently) +
  the draft push write-back + the scheduled-Claude-job pattern (§J3a) — so the `mcp` read strategy
  and `mcp` write strategy are now functional, not inert.
- **Built in Phase 4:** file-drop ingest (§J3b) — an upload endpoint + a watched local/S3 drop
  folder — so the `file` read strategy is now functional too. The full integration-strategy matrix
  is in place.

### A9. Admin user impersonation (act as another user) **[new]**
An admin can **switch into any other account** to see canopy exactly as that user does (debug a
persona's landing/permissions, reproduce a report). It is a **session-identity switch, not a data
write** — Jira/ticket status is never touched (§Source-of-truth) and nothing is created on the
user's behalf.
- **UI — current user + switcher:** the bottom of the left panel always shows the **current user**
  (avatar + name + role; `frontend/src/components/UserSwitcher.tsx`). For an admin — including the
  *real* admin behind an active impersonation — it expands into a switcher over **every account**:
  pick anyone to act as them, or pick **your own account** to step back. Non-admins just see their
  own identity (no switcher).
- **UI — impersonation banner:** while impersonating, a thin amber **strip across the top of every
  page** (`ImpersonationBanner.tsx`, rendered in `App.tsx`'s `ProtectedLayout`) reads "Viewing as
  <user> — impersonated by <admin>" with a one-click **Back to <admin>** exit.
- **API:** `POST /api/v1/auth/impersonate/{user_id}` mints a token that acts **as** `user_id`
  (404 unknown / 400 deactivated target); `POST /api/v1/auth/impersonate/stop` returns to the
  admin's own account. Selecting your own id via `…/impersonate/{id}` also drops impersonation.
- **How it's bounded:** the minted JWT keeps `sub`=target but carries an **`act`=admin** claim
  (RFC 8693-style delegation, `app/core/security.py`). Switching is gated on the *acting admin*
  (`AdminActor` in `app/api/deps.py`) — **not** the impersonated user — so the admin keeps the
  power to switch again or back even while acting as a non-admin (`GET /auth/users` is likewise
  actor-readable for the switcher; user **writes** stay on the impersonated identity). The action
  is **human-only** (`HumanOnly`): a bounded **agent** token (§A6) is rejected (403) — no MCP tool.
  The web app drops its entire query cache on a switch so all data refetches as the new principal.
- **Not built:** a server-side impersonation **audit log** (who acted as whom, when) — the `act`
  claim makes the session attributable in the moment, but events aren't persisted yet; and a
  configurable **short expiry** for impersonation tokens (they currently inherit the normal login
  TTL).

### A10. Feature gates — admin on/off switches per surface **[new]**
An admin can turn whole product surfaces (a **group**) or single **features** on and off for the
entire install — e.g. run canopy as "plan + Jira sync + Gantt only" by disabling `architecture`,
`governance`, and `portfolio`.
- **UI:** `/admin/features` (admin only), titled **Feature gates** — grouped toggles with
  descriptions. A child whose own toggle is on but whose **group** is off shows an "off via group"
  badge (its own choice is remembered). Gated surfaces vanish **live** everywhere: sidebar items
  (Initiatives / Decisions / Connectors), ProjectView workspaces + their sub-views (a whole group
  collapses when all its features are off, §B3), header buttons (Set baseline, Export), and panels
  (outcomes, blockers, task risk register) — every toggle publishes an SSE event (§K) that refetches
  the map, no reload or restart.
- **Catalog (two levels, defaults all-on):** `planning` (whatif · baselines · scenarios ·
  draft_plans · **lifecycle** — the feature lifecycle: its board, cockpit, routes, alerts and
  notice, §FL) · `tracking` (board · burndown · forecast · alerts · blockers · delivery ·
  capacity) · `architecture` (drift) · `portfolio` (initiatives · outcomes) · `governance` (risk ·
  retros · specs · docs) · `integrations` (webhooks · **outbound** — notifications and push
  starts, §AE10 · **learning_suite** — the learning-suite link: its admin card and routes, the
  handshake, development profiles and the brief's learning block, §LS; off, canopy is standalone
  whatever the link says) · `reporting` (exports) · `ai`
  (agent_tokens · proposals · **work_queue** — the agent work queue, its Decisions inbox and the
  Agents view, §AE · **stage_policy** — per-column stage policy, rules and the agent-flow
  measures, §AE6–§AE8).
  **Core flows are not gateable** (auth, projects, tasks/deps/milestones, Gantt + CPM replan, team,
  /me, activity, live events). A feature is effectively on iff its toggle **and** its group's are on.
- **API:** `GET /api/v1/features` (any authenticated user — the effective map every client reads),
  `GET /api/v1/admin/features`, `PATCH /api/v1/admin/features/{key}` `{enabled}` · **MCP:**
  `get_enabled_features`.
- **Enforcement is server-side:** gated routers/endpoints return **403** with a machine-readable
  detail `{code:"feature_disabled", feature:"…"}` (`require_feature`/`FeatureGate` in
  `app/api/deps.py`; catalog + resolution in `app/services/features.py`; stored as `FeatureFlag`
  rows — a missing row means enabled, so existing installs are unaffected). Webhook intake ACKs
  but ignores deliveries while `integrations.webhooks` is off (so GitHub/Jira don't disable the
  hook). The UI mirror is `useFeatures`/`featureOn` (`src/lib/useFeatures.ts`).
- **Not built:** per-user / per-project gates (gates are install-wide), and a "who toggled what
  when" audit trail.

### A11. Agent Setup tab — self-service MCP token + connection instructions **[new]**
Every user needs a way to point their own Claude Code at canopy. The **Agent Setup** tab lets any
signed-in user mint a bounded agent token (§A6), see their live tokens, revoke one, and copy the
exact steps to connect — as a full plugin or a bare MCP server.
- **Actor:** any authenticated user (the token carries only the issuer's own permissions).
- **UI:** `/agent-setup` (sidebar **Agent Setup**, shown to everyone). Three parts: (1) a
  **generate** form (name + 7/14/30-day expiry + an optional **agent role** and **project**
  scope — one token per runner, scoped to the role it runs, is the recommended practice) that
  reveals the secret **once** in a copy block with a "copy it now" warning; (2) a **token list** —
  label, status chip (active/expired/revoked), its scope ("Reviewer · PAYMENTS"), expiry phrase,
  when it was last used, and a two-click **Revoke**; (3) **Connect Claude Code** with a *Full plugin* /
  *MCP only* toggle whose copy-paste snippets auto-fill the just-minted token. When the
  `ai.agent_tokens` gate is off, the generate form is replaced by an explainer but list/revoke stay.
- **API:** `POST /auth/agent-token` (mint, `ai.agent_tokens`-gated), `GET /auth/agent-tokens`
  (list), `DELETE /auth/agent-tokens/{id}` (revoke) — see §A6. The token is consumed by the MCP
  server as `CANOPY_API_TOKEN` (plugin `api_token`), so the instructions mirror §L1.
- **Notes:** the *Full plugin* path is `/plugin marketplace add … → /plugin install canopy@canopy →`
  fill the enable-time **config dialog** with `api_base_url` + `api_token` (the other fields are
  optional). Those two `userConfig` fields are `required:true` in `plugin/.claude-plugin/plugin.json`
  so Claude Code actually prompts for them; the optional ones (`dashboard_url`/`api_email`/
  `api_password`) carry a `default:""` so their `${user_config.*}` substitution in `.mcp.json` is
  never undefined (was the "undefined parameters" install failure). The *MCP only* path clones the repo, `pip install`s
  `mcp_server/requirements.txt`, and drops a stdio `.mcp.json` (`CANOPY_API_BASE_URL` +
  `CANOPY_API_TOKEN`). The API URL defaults to the dashboard origin (with a local-dev
  `:8000` note); a shared always-on HTTP MCP server points at `docs/PRODUCTION.md` instead.
- **Config-driven snippets:** the repo/marketplace refs in the snippets come from the deployment
  (`GET /api/v1/meta` ← `PLUGIN_MARKETPLACE_REF` / `PLUGIN_REPO_URL` / `PLUGIN_MCP_SERVER_PATH`), so a
  **fork or self-hosted install** shows *its own* repo — no hardcoded upstream. The clone dir + server
  path are derived from the configured URL (pure `frontend/src/lib/agentSetup.ts`, unit-tested).
- **Honest copy button:** copy reflects the *real* result — "Copied" only on success, and a
  "Copy failed — select & ⌘C" hint when the clipboard write is refused (insecure origin / denied
  permission), with a hidden-textarea `execCommand` fallback. The one-time token is never lost to a
  false "Copied" (was BUG-13).
- **Cross-link:** pairs with **Connectors** (§J1) — Agent Setup connects *Claude*, Connectors connect
  *data sources*; each links to the other.
- **Not built:** a guided shared-server (HTTP transport) setup on this tab — the snippets are for a
  per-user stdio server; a shared HTTP server in per-caller mode (§L1) takes the same token as an
  `Authorization: Bearer` header.

---

## R. Initiatives (the program layer above projects) **[new — v2 §R / C1]**

The architect's unit of work is usually an **initiative** (a.k.a. program) spanning several
projects executed concurrently and decentrally — not a single project. An `Initiative` groups
projects and rolls up their health.

### R1. List / create initiatives
- **UI:** `/initiatives` (sidebar) — list initiatives and (architect) create one (KEY + name +
  optional outcome statement + target date). Each row opens its cockpit.
- **API:** `GET /api/v1/initiatives`, `POST /api/v1/initiatives` (architect, also accepts `tags`),
  `GET/PATCH/DELETE /api/v1/initiatives/{id}` (PATCH also accepts `tags`, `health`, `status_note` —
  stamping `status_updated_at`; delete **unlinks** sub-projects, never deletes them, and takes
  the initiative's scenarios (§T) with it) · **MCP:**
  `list_initiatives`, `create_initiative`, `set_initiative_health`, `set_tags`/`add_tags`/`remove_tags`.

### R2. Link a project to an initiative
- **UI:** `/projects` → per-project **initiative** select (architect). A project carries
  `initiative_id`.
- **API:** `PATCH /api/v1/projects/{id}` (`initiative_id`; `null` unlinks); `POST /api/v1/projects`
  also accepts `initiative_id` · **MCP:** `set_project_initiative`, `create_project(initiative_id=)`.

### R3. Initiative cockpit (rolled-up health)
- **UI:** `/initiatives/:id` — outcome statement, a **delivery meta bar** (manual health + status
  note + tags, editable by architects — §B4), an **on track / behind target** badge, aggregate
  cards (progress, **worst** sub-project risk, **worst** drift, open-decision backlog, latest end
  vs target, **P85 forecast** §C8), the **cross-project critical path** (§R4), an initiative-scoped
  **risk register** (RAID, §Q3a), the sub-project cards (each with its own risk/drift, linking
  into the project), and a **Linked tracker items** panel (link tracker items — Jira, Linear… —
  into the initiative, §J9; shown when `integrations` is on). An **Export ▾** control exports the initiative as a PDF/CSV snapshot (§S).
- **API:** `GET /api/v1/initiatives/{id}/rollup` (per-project summaries + aggregates: total/completed
  tasks, avg %, latest `project_end`, max `risk_score`/`drift_score` with the owning level,
  `open_decisions` = ADRs proposed/under-discussion, `on_track`) · **MCP:** `get_initiative_rollup`.
  The per-project summary is the same `summarize_project` the portfolio (§B1) uses.

### R4. Cross-project dependencies & critical path **[new]**
- **Cross-project hand-offs:** a dependency may link tasks in **different projects of the same
  initiative** (a between-team hand-off). `POST /api/v1/dependencies` now validates this: a
  cross-project edge is rejected (400) unless both projects share one initiative. Per-project Gantt
  / replan stay project-local (they ignore cross-project edges); the hand-offs surface at the
  initiative level.
- **Cross-project critical path:** the **initiative cockpit** shows the longest chain of dependent
  work across sub-projects, in working days, with cross-project hand-offs highlighted (amber). Built
  over the union of the initiative's tasks + dependencies with the same CPM as per-project
  scheduling (structural, calendar-independent).
- **API:** `GET /api/v1/initiatives/{id}/critical-path` (ordered critical chain with each task's
  project, total working days, `spans_projects`, and the `handoffs`; cyclic cross-project deps →
  409) · **MCP:** `get_initiative_critical_path`.

### R6. Teams, pods & ownership-scoped editing **[new]**
The org model above initiatives (`app/models/org.py`, `app/models/leadership.py`):
- A **team** owns a product or a platform and holds several **pods**. Its **directors** and
  **managers** sit in `TeamMember` seats.
- An **initiative** belongs to a team (`Initiative.team_id`) and has **one or more owners**
  (`InitiativeLead` seats: a pod's technical / product / design lead, or a `manager`). One person
  may own several initiatives at the same time.
- Every **project** has exactly **one owner** (`Project.owner_engineer_id`) and is run by one pod
  (`Project.pod_id`). An initiative **spans the pods of its projects** (derived, never stored).

The role matrix (§A3a) still says *what kind* of write a role may make; ownership says *where*.
An initiative owner's and a director's seats count for a planner role (architect / engineering
manager / legacy member); a project owner's counts for an engineer too, never for a viewer:
- an **initiative owner** plans the whole initiative and every project in it;
- a **team director** plans every initiative in their team;
- a **project owner** plans their own project, even inside an initiative they do not own;
- everyone else has **read-only visibility** — complete lateral visibility, no cross-team edits.

Admins are exempt. An initiative with **no owners and no team** keeps the plain role rules
(back-compat for data created before teams and owners existed). Contributor writes by engineers (own-task progress,
blockers, criterion verdicts, decision comments) are **not** scoped — they stay role-governed.
Enforced centrally in `app/services/access.py`. A denied write is `403
{code:"not_initiative_lead", initiative_id, message}`.

**What an engineer who owns a project may do there**, as a planner would: create, edit, move and
delete tasks; milestones; dependencies (the right to plan **both** projects, for everyone, on
delete as on create); replan and baseline; specs, stories and criteria; draft plans and finalising
them (through the project's own tracker only); delegate tasks and switch the intake; decide gates
(who is excluded is unchanged, §AE); development profiles and their floors; features; the
repository map; review, apply and reject the project's proposals (§AA); approve docs filed under
the project or its tasks (§V). **What still takes a planner's role** (`can_govern`, or the route's
role): the columns' policies, pre-approvals and workflow, rules, webhooks, reassigning a gate;
tracking, syncs and connectors; a decision's status; the project's settings, ownership and
deletion; initiatives, teams, sprints and scenarios; components, risks, outcomes, retros and
activity. The workspace's document kinds (§V) too. The same holds through a proposal: its rules,
risks, outcomes (a verdict included), code bindings and sprint changes answer `403
planner_role_needed` at apply, naming each by its title; the review page says so before (§AA):
exclude them or ask a planner.

**Changing the project itself** (`PATCH /projects/{id}`: its name, pod, archiving, status note,
owner, initiative…) takes the architect's role (or an admin's) and the right to plan it **as it is now**, in an
initiative or not (`403 not_initiative_lead`; admins are exempt). Its owner is changed only by a
person (`403 human_only` for an agent token). Changing an engineer's login is an admin's (§A5).
- **UI:** `/initiatives` shows **Initiatives I own** first (for planners who own any), then every
  initiative **grouped by team** (director, manager, pods in the heading), each row with its pods
  ("spans pods" when more than one), its owners and an `owner` / `editable` / `read-only` chip.
  The initiative cockpit shows team · pods · owners and a **read-only banner** when the user
  cannot plan it; sub-project cards show each project's pod and owner. The project cockpit's
  header shows team · pod · initiative · project owner and a **Who can plan** link, which opens a
  short list: each person and why (project owner, initiative owner, team director), then "Admins
  can plan too." With nobody set it says "No owner is set, so any architect or engineering manager
  can plan this project." When the project's owner has no login, the list says so and that an admin
  can link one. When fewer than two people (admins aside) can plan, the list says so,
  and a banner says it to those who can ("Only you can plan this project…" to that one person):
  whoever's session did the work may not approve it, so an
  admin may be the only one left. A **read-only banner** names who plans to everyone else who
  contributes, engineers too. Planning controls stay hidden while this loads and when it fails
  ("Couldn't load who can plan."), and follow `can_edit`; controls that take a planner's role
  follow `can_govern` (deeper controls that are still rendered are rejected by the server).
- **API:** `GET /api/v1/teams` (teams with pods + director/manager seats; open to all) · admin:
  `POST /teams`, `POST /teams/{id}/pods`, `PUT /teams/{id}/members` · `GET /initiatives/access`
  → `{led_initiative_ids, editable_initiative_ids, owned_project_ids, leads[]}` ·
  `GET|PUT /initiatives/{id}/leads` (replace the owner seats; admin or a current owner) ·
  `GET /initiatives/{id}/rollup` carries `can_edit`, `leads`, `team_id`, `team_name`, `pods` ·
  `GET /projects/{id}/access` → `{can_edit, can_govern, planners: [{name, reasons}],
  planner_count, any_planner, initiative_id, initiative_name, leads, owner_name,
  owner_has_login, pod_name, team_name}` (people by display name, never an email; admins not listed) · `team_id` on initiative create/update; `pod_id` + `owner_engineer_id`
  on project create/update; the portfolio / rollup project summaries carry `pod_name` +
  `owner_name`.
- **Not built:** UI editors for teams, pods, team seats, initiative owners and project
  owner/pod (set via the API / the seed); validation that a project's pod belongs to its
  initiative's team; scoping of the row-level edits inside a scenario workspace (the scenario's
  create/edit/delete/apply are scoped, its task/milestone/allocation rows are not yet).

### R5. Initiative digest — manage-by-exception weekly roll-up **[updated — now in the UI]**
- A synthesized health digest that **leads with what needs attention** (roadmap gap #6 / `PF L-R2`;
  37signals/Cagan: green is silent, surface exceptions). Reuses the **rollup** (§R3) + **forecast**
  (§C8) and adds **open blockers** (across the initiative's projects) + **outcomes** (§Y: the
  initiative's own and its projects', each line `statement (status) — the initiative` or `—
  project KEY`, the initiative's first, then by project; "No outcomes defined" only when neither
  level has one — the M4 trials' finding 5, `docs/LEARNING_SUITE.md` §16.17). Returns
  a `headline`, an `attention` exception list (behind target, P85 past target, elevated risk/drift,
  open blockers, decisions awaiting, at-risk sub-projects, and — with `ai.work_queue` on — agent
  decisions waiting on a person past their reminder and parked agent tasks; with
  `planning.lifecycle` on, the features waiting on a person past the project's decision window
  and the stalled ones; and, with `portfolio.outcomes` on, the outcomes whose check date has
  come by the UTC date, §Y1), the status numbers,
  the outcomes, the lists `features_waiting`, `features_stalled` and `outcome_checks_due` (each
  in the alerts' words), and a
  ready-to-send **`markdown`** rendering. Pure synthesis in `app/services/digest.py`.
- **UI:** the initiative cockpit (§R3) now renders the digest at the top — the headline + the
  `attention` list — with a **Copy digest** action that copies the `markdown` rendering to the
  clipboard (falls back to a no-op, never a false "Copied", if the clipboard API is unavailable).
- **API:** `GET /api/v1/initiatives/{id}/digest` · **MCP:** `get_initiative_digest` (the spine of
  the `daily-standup` skill §L16; a refusal answers `{ok: false, status_code, error,
  what_to_do}`, as `list_alerts` and `create_retrospective` do).
- **Delivery** to Slack/email is a **hook over this output**, not built (same posture as the alerts
  digest §I).

---

## BR. Leadership review & feedback (business review) **[new]**
The leadership layer's surface. Leadership — the heads of engineering and product
(`function = leadership`, any role — typically `viewer`) — and **team directors** (§R6) read
everything and **write one thing: leadership notes** on a specific view —
something to **watch**, a **priority** call (P1–P3), or free-form **feedback** — optionally pinned
to a decision / risk / outcome / milestone inside an initiative or project. The initiative's lead
team **acknowledges / resolves** each note with a response, so the loop closes where the work is.
`GET /leadership/review` rolls every initiative up for the **monthly business review**, grouped
by team (directors, managers, pods): owners, pods spanned,
headline health (progress, on-track, worst risk/drift, open decisions, open blockers), outcomes,
and the notes still open — plus an `attention` list. Gate: `portfolio.leadership`.
- **UI:** sidebar **Business review** (`/review`, the leadership persona's landing page) — the
  attention list, then a section per team (director · manager · pods) with one card per
  initiative showing its pods, owners, health, outcomes and open notes; the **Leadership notes** panel on the initiative cockpit and the project overview lists
  notes and (for the leadership persona / admin) adds one with an optional target picker; leads
  acknowledge / resolve inline with a response. The portfolio/initiative **Export** (§S) remains
  the PDF hand-out for the meeting.
- **API:** `GET /api/v1/leadership/notes?scope_level&scope_id&status` · `POST /leadership/notes`
  (leadership persona, a team director, or admin; `target_kind` + `target_id` resolve to a captured
  `target_label`) · `PATCH /leadership/notes/{id}` (author edits body/priority; the scope's lead
  team, the author or an admin sets `status`/`response`) · `DELETE /leadership/notes/{id}`
  (author/admin) · `GET /leadership/review`.
- **Not built:** Slack/email delivery of a new note (a hook over this data, like §I); notes on
  tasks; a decision-level "flagged by leadership" chip in the ADR list (the panel shows the
  target label instead); the seed is the only way to pre-populate notes.

## B. Projects & portfolio

### B1. View the portfolio dashboard — the cross-project Home **[updated]**
- **UI:** `/portfolio` — the cross-project "what needs me" entry (leadership/product/design land
  here, §A7), leading with a **"Needs attention"** exception band (green is silent) derived purely
  from the portfolio summaries — off-track health, CPM end past target, elevated (high/critical)
  risk or drift — each row a deep-link into the owning project's workspace (`lib/attention.ts`,
  pure + unit-tested, no extra fetches). Deliberately **not** triggered by any open RAID risk
  count: the register is a maintained ledger, not an alarm, so flagging every tracked risk would
  show nearly every project and defeat "green is silent." Below it: a completion bar chart and a
  card per project (avg %
  complete, completed/total tasks, critical-task count, end date, and **risk + drift score
  badges** — see §Q / §N). Clicking a card opens it. An **Export ▾** control exports the whole
  portfolio as a PDF/CSV snapshot (§S).
- **API:** `GET /api/v1/projects/portfolio` (each `ProjectSummary` includes `risk_score`/`risk_level`
  and `drift_score`/`drift_level`, computed by the same scorers as the Risk/Drift tabs) · **MCP:**
  `list_projects`. The attention band is a pure client-side derivation over this same response.
- **Not built (v2 §B1):** last-decision recency and sortable columns.

### B2. Create a project
- **UI:** `/projects` → enter KEY + name → "Add".
- **API:** `POST /api/v1/projects` (`key`, `name`, optional `initiative_id`, `start_date`,
  `target_date`) · **MCP:** `create_project`.
- **Notes:** `key` is a unique slug (e.g. `PLATFORM`). A project can belong to an **initiative**
  (§R) via `initiative_id`.

### B3. Open a project (the cockpit)
- **UI:** `/projects/:id` — a **two-level workspace** (the pure nav model is `lib/projectNav.ts`).
  The default landing is the **Overview** (§B3a); the detail views are grouped into **six
  top-level workspaces** that mirror the backend feature domains, each with a secondary sub-nav:
  - **Overview** — at-a-glance health + "needs attention" (§B3a)
  - **Schedule** *(planning)* — **Gantt** · **Dependencies** · **Roadmap** (the add-task /
    dependency forms live under Gantt, §C1/§C2)
  - **Execution** *(tracking)* — **Board** · **Agents** (§AE5, gate `ai.work_queue`) ·
    **Capacity** · **Delivery** (§X) · **Burndown** · **Activity**
  - **Architecture** *(architecture)* — **Decisions** · **Architecture** (map) · **Drift**
  - **Governance** *(governance)* — **Risk score** (§Q1, the computed dashboard) · **Risk
    register** (§Q3a, the human RAID ledger — a separate sub-view) · **Specs** (§W) · **Rules**
    (§AE7, gate `ai.stage_policy`) · **Docs** (§V) · **Retros**
  - **Integrations** — **Tracking** (§C12, core — so the workspace always shows) · **Draft
    plans** (§C10) · **Tracker links** (§J9) · **Notifications** (§AE10, gate
    `integrations.outbound`)

  A whole workspace disappears when *every* one of its features is gated off (§A10); a group that
  still has a core child (Schedule, Execution) always shows. The header has an **Export ▾** menu
  (PDF/CSV snapshot, §S), a **5-day week** toggle, **Set baseline**, and **Schedule (CPM)** (the
  planning controls are hidden for roles that can't use them — §A3a).
- **Deep-linking / URL state:** the active view lives in the URL as `?tab=<leaf>` (leaf keys are
  unchanged from the old flat tab bar, e.g. `/projects/:id?tab=drift`) and is **written on every
  switch**, so a view is shareable and back/forward works. The parent workspace is derived from the
  leaf, so every existing deep link (the preview drawer, the Drift Sentinel) keeps working and lands
  in the right group; an absent / unknown / gated-off tab lands on the Overview.

### B3a. Project Overview — the at-a-glance entry **[new]**
- **UI:** the default project landing (`components/ProjectOverview.tsx`). It answers "is this
  project on track, and what needs me?" in one screen, surfacing signals that used to be buried:
  - a **"Needs attention"** exception list (green is silent) from `GET /projects/{id}/alerts` —
    blocked tasks, deadline misses, overdue milestones, over-allocations, unscheduled work — each
    row drilling into the workspace that owns it;
  - a **stat grid** (progress, latest CPM end vs target, **forecast** P50/P85, computed **risk** and
    **drift** score+level, open RAID risks) from `GET /projects/{id}/summary`, which reuses the same
    `summarize_project` as the portfolio (§B1) so the numbers match everywhere — each tile drills
    into its workspace;
  - the **Outcomes** panel (§Y), relocated here so the measurable bet leads the entry rather than
    sitting above every workspace.
- **API:** `GET /api/v1/projects/{id}/summary` (per-project `ProjectSummary`, reuses the portfolio
  rollup), `GET …/alerts`, `GET …/forecast`.

### B4. Edit / archive a project · toggle working week · status & tags
- **UI:** the "5-day week" checkbox in the project header toggles weekend-aware scheduling. A
  **delivery meta bar** under the title shows the manual **health** (on_track / at_risk / off_track,
  RAG badge) + a weekly **status note** headline + **tags**, all inline-editable ("edit status").
- **API:** `PATCH /api/v1/projects/{id}` (`name`, `description`, dates, `archived`, `skip_weekends`,
  `tags`, `health`, `status_note` — setting health/status_note stamps `status_updated_at`),
  `DELETE /api/v1/projects/{id}` · **MCP:** `set_project_health`, `set_tags`/`add_tags`/`remove_tags`.
- **Delete:** the project's tasks, plan, decisions, components and records go. What another
  project holds of them stays and lets go: a task parented under one of its tasks moves to the
  top level, an allocation on one of its tasks keeps its time without the task, and a decision
  linking one of its components loses that link.
- **Notes:** `health` is the architect's narrative status that sits **alongside** the computed risk
  score (it doesn't override the score); `health=null` means "use the computed on-track signal".
  The portfolio card (§B1) shows the health badge, status note, tags, and open-risk count.
- **UI gap:** renaming/archiving/date edits are API-only today (the header has the weekend toggle +
  the health/status/tags meta bar).

---

## C. Work breakdown & scheduling (Gantt tab)

### C1. Add a task / milestone / phase
- **UI:** Gantt tab → "Add task" form: name, duration (working days), type
  (**task** / **milestone** / **summary**), a **parent (phase)** picker (any summary task in the
  project — nests the new task into the WBS tree directly from the form), optional deadline →
  "Add".
- **API:** `POST /api/v1/tasks` (optional `status`) · **MCP:** `create_task` (optional `status`).
- **Notes:** a **summary** task is a phase/workstream; the WBS is built by setting `parent_id`,
  now exposed in the UI form (previously API/MCP-only) alongside the API/MCP.
- **The parent is a task that exists:** a `parent_id` on create or edit that names no task is
  `422 invalid_parent` and nothing is written. A parent in another project is allowed (a tracker
  sync and an initiative proposal make them).
- **Every other id a task names exists too:** a `project_id` on create, and a `spec_id` or
  `assignee_engineer_id` on create or edit, that names nothing (or is too large for any id) is
  `422 invalid_project` / `invalid_spec` / `invalid_engineer` and nothing is written (an
  `implements_adr_id` that names nothing is `422 adr_not_in_project`, §G8).
- **No task is its own ancestor:** making a task its own parent, or putting it under one that is
  already under it, is `422 invalid_parent` on every write that takes a parent: these routes,
  proposals (§AA), draft plans (§C10) and scenarios (§T2). A loop stored before this check still
  shows everywhere, and is undone by clearing one of its parents.
- **Key + first status:** every new task gets a human **key** (`<project key>-<n>`, e.g. `CHK-12`;
  a project's `task_key_prefix` overrides the prefix, keys already in use are skipped) and — unless
  it is a summary task — a **first status**: the `status` asked for (must be a column of the
  project's workflow, else 422 `unknown_status`), or the default for its progress (first done
  column at 100%, first in-progress column when started, else the first to-do column). The first
  status is recorded as a transition in the task's history. With **`tracking.native`** off canopy
  owns no status: new tasks start without one (an explicit `status` is a 403).
- **Edit / assign / delete:** `PATCH /api/v1/tasks/{id}` (a planner edits any task; an engineer
  only one assigned to them — §A3a) · **MCP:** `update_task` (planning fields: name/duration/
  start/end/deadline/percent_complete/parent). **`status` is not a PATCH field**: a status change
  is a board **move** (§C9 — `POST /api/v1/tasks/{id}/move`, MCP `move_task`), which records the
  transition and is refused for a task whose status a tracker owns. `assign_task` sets/clears
  `assignee_engineer_id`. **Delete** is a **Delete** (for who may plan the project)
  button in the task detail panel (§C1a, `window.confirm`'d) → `DELETE /api/v1/tasks/{id}`, which
  cascades its dependencies/status-history/blockers server-side (`app/services/cascade.py`) and
  promotes any child tasks to the deleted task's parent rather than orphaning them.
- **Auto-replan (UI):** adding a task, adding a dependency, or changing a task's duration in the
  dashboard now **re-runs CPM automatically** (planner sessions) and shows the delta banner —
  scheduled-task count, the critical path **by task name**, project end, and any deadline
  violations — so the schedule + critical path never silently go stale between edits. A cyclic
  dependency surfaces the 409 inline instead of failing quietly. The manual **Schedule (CPM)**
  button stays for an explicit re-run. (Agent/API callers still call `replan_schedule` themselves.)

### C1a. Task detail panel — owner, estimates, tags, progress, blockers, risks, external links **[updated]**
- **UI:** click a task bar in the **Gantt** (or a card on the **Board**) to open a right-side
  **detail panel**. A **Delete** button sits next to the panel's close (✕) — deletes
  the task after a confirm, cascading its dependencies/history/blockers (see §C1). Its **status**
  is a select over the workflow's columns for a canopy-owned task (a board move, §C9.3 — recorded
  in the history), or a locked "Status owned by <tracker>" chip with a link for a mirrored one. It
  edits the task's **owner** (an "Owner" select over the team's engineers —
  the click-through home of individual ownership), **progress** + **duration**, a **3-point
  estimate** (aggressive / practical / buffered, with the computed PERT mean + spread + a
  confidence badge), **tags**, the task's **blockers** (raise/resolve with category + severity +
  needed-by; hidden when `tracking.blockers` is gated off §A10), and the task-scoped
  **risk register** (RAID; hidden when `governance.risk` is off). An **External links** section shows the task's links out to
  the systems that own the work: its **tracker item** (Jira, Linear… — named by the tracker's
  label and clickable when the tracker exposes a browsable site), the **GitHub PRs** implementing it (with open/closed state), and its
  pull requests. A **Design docs** section lists the docs filed under the task or linked to it
  (provider · format · review status · relation), with **Link a doc** for contributors on
  their own tasks (§V7); personal docs show only to their owner. Doc CRUD lives on the project
  **Docs** tab (§V). With `ai.work_queue` on, an **Agent work** section delegates the task to
  agents or takes it back, and shows why it is or isn't moving (§AE2).
- **API:** `PATCH /api/v1/tasks/{id}` (`tags`, `estimate_optimistic`/`estimate_likely`/
  `estimate_pessimistic`; `TaskRead` returns computed `pert_mean` + `estimate_spread`) ·
  `GET/POST /api/v1/tasks/{id}/blockers` · `GET/POST /api/v1/risks?scope_level=task&scope_id=…` ·
  `GET /api/v1/tasks/{id}/links` (the external-links bundle: `tracker` = `{provider, label,
  key, url}` from the task's live `ExternalRef` (null for canopy-only work), PRs from
  `PullRequest.task_id`, task-scoped `DocReference`s; the URL comes from the
  tracker's `browse_url` over the connection the ref came from, `app/services/links.py`) · **MCP:** `set_task_estimates`, `set_tags`/`add_tags`/`remove_tags`,
  `raise_blocker`, `add_risk`.
- **Notes:** the 3-point estimate is **advisory** — it never moves the scheduling `duration`; a wide
  optimistic→pessimistic spread instead raises the schedule-risk "estimate uncertainty" indicator
  (§Q1). There is deliberately **no** "apply estimate to duration" action. The Jira **browse URL**
  is built from the connection's `base_url`; OAuth connections store the non-browsable API base
  (`api.atlassian.com/ex/jira/{cloudId}`), so the key is shown without a link there. A PR↔task link
  comes from `PullRequest.task_id`, matched on ingest by the issue key in the PR's title or branch
  (§J6); the demo seed wires it directly. Gantt/Board still show no per-row link badge (a possible follow-up).

### C2. Add / remove a dependency **[updated]**
- **UI:** Gantt tab → "Add dependency" form: pick predecessor + successor, a **type** select
  (finish→start / start→start / finish→finish / start→finish, default FS) + a **lag (days)**
  input → "Link". Below the form, an **existing-dependencies list** (source → target, type, lag)
  with a **remove** action per row.
- **API:** `POST /api/v1/dependencies` (`type` FS/SS/FF/SF and `lag`), `DELETE
  /api/v1/dependencies/{id}` · **MCP:** `link_dependency`.
- **Notes:** all four types + lag are now in the UI form (previously API/MCP-only for non-FS/lag).
  A **cross-project** dependency (a hand-off between teams) is allowed only when both tasks'
  projects share an **initiative** (§R4); it appears on the initiative critical path, not the
  per-project Gantt.

### C3. Schedule (Critical Path Method)
- **UI:** project header → **Schedule (CPM)**. A banner reports scheduled task count, the critical
  path, the project end date, and any **deadline violations** (also flagged red on the Gantt).
- **API:** `POST /api/v1/projects/{id}/replan` · **MCP:** `replan_schedule`.
- **Result:** computes start/end dates, `is_critical`, and float for every task, honoring the
  project's working calendar (weekends + holidays) and a task's **`constraint_start`** — an
  explicit "start no earlier than" (SNET) pin, set via `PATCH /tasks/{id}`. `constraint_start` is
  kept **separate from the computed `start`** so a replan never reuses last run's *output* as this
  run's *pin*; without that separation the schedule ratcheted forward-only and what-if (§C5) was
  inert (removing a dependency or cutting a duration couldn't pull successors earlier). Repeated
  replans are now idempotent, and cutting scope pulls the end in. Cycles return a 409 error.

### C4. Set / view a baseline (schedule variance)
- **UI:** project header → **Set baseline** opens a note field ("Why re-baseline?") and snapshots
  current start/end as the plan-of-record. The Gantt draws a faint gray "planned" strip under each
  bar so **schedule variance** (current-vs-baseline) is visible. Re-baselining is a deliberate,
  *reasoned* reset — re-planning is a feature, not a failure — so each one is logged and shown in a
  **Baseline history** panel under the Gantt (date · reason · task count · planned end). The word
  **"drift" is reserved for architecture drift** (§N); the schedule's plan-vs-actual is *variance*.
- **API:** `POST /api/v1/projects/{id}/baseline` (optional `{note}`, returns the logged
  `Baseline`), `GET /api/v1/projects/{id}/baselines` (the history, newest first) · **MCP:**
  `set_baseline` (accepts a `note`). Capturing a baseline also **pins** the design docs the plan
  was based on (basis links on the project and its tasks) to their current versions (§V9).

### C5. What-if scheduling **[updated — now has a UI panel]**
- **UI:** Gantt tab → a **What-if** card under the chart (shown when `planning.whatif` is on and the
  plan has tasks). Pick a leaf task, enter a hypothetical duration, **Add override** (accumulates
  removable chips showing `old → new`), then **Project**. The result shows **Projected end**, **Δ vs
  current** (green earlier / red later), **critical-task count**, and **deadline misses** — all
  computed, nothing persisted. Editing the override set clears the stale projection. Component:
  `frontend/src/components/WhatIfPanel.tsx`.
- **Actor:** architect via Claude (or API) · **MCP:** `whatif_schedule` · **API:**
  `POST /api/v1/projects/{id}/whatif` with `duration_overrides` (`{task_id: working_days}`).
- **Result:** returns a *projected* end date / critical path / deadline violations **without
  persisting** — for "what if we add an engineer / cut scope" analysis. Now **actually responsive**:
  cutting a duration pulls dependent work (and the project end) earlier, because the scheduler no
  longer pins tasks at their last-computed start (see §C3 `constraint_start`). Previously a scope
  cut showed no improvement.

### C6. Read the Gantt — zoom, legend, today, variance, collapse **[updated]**
- **UI:** Gantt tab.
  - **Zoom:** the `−` / `+` controls change the day-width.
  - **Legend:** a row under the chart decodes the marks — **red** = critical path, **canopy** =
    task, **slate** = phase/summary, gray strip = **baseline**, amber dashed = **deadline**, sky
    dashed = **today**, and the `+d`/`−d` chip = schedule variance.
  - **Today marker:** a sky dashed vertical line (labeled "today") when the current date falls in the
    charted window, so "where are we now" reads at a glance.
  - **Schedule variance chips:** a leaf whose finish moved off its baseline shows a `+Nd` (red, late)
    or `−Nd` (canopy, early) chip past its bar — the numeric twin of the gray baseline strip (§C4).
  - **Collapse WBS:** summary rows with children carry a `▾`/`▸` chevron; clicking it hides that
    phase's descendants so a large tree stays navigable (client-side, not persisted).

### C6a. Ownership on the Gantt — owner chips + filter **[new]**
- **UI:** each assigned row shows the owner's **initials chip** in the label column (full name in
  the bar tooltip, next to dates/float). An **owner** dropdown in the Gantt toolbar filters the
  chart to one person's work — **Everyone · Unassigned · each engineer with work here** — keeping
  the WBS readable by retaining a matching task's phase ancestors. The **Board** (§C9) shows the
  same chips on cards plus its own owner filter, so ownership reads consistently across both views.
- **API:** `GET /api/v1/projects/{id}/gantt` now returns `assignee_engineer_id` +
  server-resolved `assignee_name` per task; assignment itself is §C1/C1a (`PATCH /tasks/{id}`,
  MCP `assign_task`). Jira-synced tasks arrive with ownership already mapped (§J3).

### C7. Working calendar (weekends + holidays) **[updated — holidays now in the UI]**
- **UI:** "5-day week" toggle (weekends). **Holidays**: a `HolidaysEditor` panel under the Gantt
  tab (list + add-by-date + remove), gated on the same **`ArchitectWriter`** role as other project
  settings (admin/architect — not the broader planner set that can edit tasks/deps). Adding or
  removing a holiday re-runs CPM automatically (it shifts the working calendar).
- **API:** `GET/POST/DELETE /api/v1/projects/{id}/holidays`. Both feed the CPM scheduler.

### C8. Probabilistic forecast (Monte-Carlo) **[new — v2 §C-R1]**
- **UI:** Gantt tab → a **Probabilistic forecast** card shows **P50 (likely)** and **P85 (safe)**
  completion dates next to the deterministic CPM date — the honest "when will it ship?" for
  knowledge work. If there isn't enough completed-work history yet, it says so (no fake precision).
  The initiative cockpit (§R) shows the same P50/P85 for the whole program.
- **API:** `GET /api/v1/projects/{id}/forecast`, `GET /api/v1/initiatives/{id}/forecast` · **MCP:**
  `get_forecast` (pass `project_id` *or* `initiative_id`).
- **How:** `app/services/forecast.py` (pure) runs a Monte-Carlo simulation — repeatedly burning down
  the remaining items by sampling the team's **historical weekly throughput** (completed items/week,
  including stall weeks, from `TaskStatusHistory` — the same source as burndown §H). Needs no
  per-task estimates; reports a distribution, not a single date. Insufficient until ~3 weeks of
  throughput exist. A task completes when it enters a status whose **category** is `done`
  (counted once, at its last such transition); `remaining` counts leaves not in a done or
  cancelled category.

---

## C9. Kanban board & native tracking (workflow, moves, WIP, aging) **[updated]**
Projects are tracked **natively** (canopy owns every task's status — `Project.tracking_mode =
native`, the default) or **mirrored** from a tracker (the tracker — Jira today, any `WorkTracker`
§J0 — owns the tasks it knows; canopy-only tasks in the project stay canopy-owned). The board
works the same in both; only who may move a card's status — and, for a mirrored project whose
tracker sent its statuses, where the columns come from — differs.

### C9.1 Workflow (the board's columns)
- **What:** an ordered list of **columns** — a status name, a **category** (`todo` |
  `in_progress` | `done` | `cancelled`) and an optional **WIP limit** — plus a **WIP
  enforcement** (`off` | `warn` | `block`). The default is Backlog · To Do · In Progress · In Review
  · Done · Cancelled, enforcement `warn`.
- **Where it is defined:** a **team** workflow is shared by every project the team runs (a
  project's team = its pod's team, else its initiative's team); a project may **override** it; a
  team-less project uses the **workspace template**; with nothing saved, the built-in default
  applies (nothing is written on read). A **mirrored** project whose binding holds the tracker's
  **status map** (refreshed on each full sync, §J0) shows **the tracker's statuses** instead —
  `scope: "tracker"`, e.g. "Jira workflow", in the tracker's order and categories, enforcement
  `off`; editing it is refused (`409 workflow_externally_owned` — change it in the tracker), and
  team/template edits skip such projects.
- **API:** `GET/PUT /api/v1/teams/{id}/workflow` (the team's directors/managers or an admin),
  `GET/PUT/DELETE /api/v1/projects/{id}/workflow` (an override; planners who may edit the
  project), `GET/PUT /api/v1/workflows/template` (admin) · **MCP:** `get_workflow`, `set_workflow`.
  A PUT replaces the columns: a column carrying `previous_name` is a **rename** (its tasks follow,
  no transition); removing a column that still holds canopy-owned tasks needs `move_tasks_to`
  (`{"Old": "New"}` — those tasks move with a recorded transition), else 422 `column_in_use`. A
  workflow needs at least one `todo` and one `done` column. Core (ungated).
- **Categories, not names, drive every metric** (§C8, §H, §X): `done` is throughput, `cancelled`
  leaves WIP but is never throughput, `in_progress` is started work. A status's category is
  resolved from what the tracker sent, else the workflow's column, else a name heuristic, and is
  **stamped on each history row** so a later rename or remap never rewrites the past.

### C9.2 Read the board
- **UI:** project → **Execution → Board** → the workflow's columns **in order, empty ones
  included** (a status found on a card that the workflow doesn't name — e.g. a mirrored status —
  shows as an extra column after its category's columns; Cancelled starts collapsed). Cards are
  **ranked** within a column; each shows its key, name, **age in status** (amber "aging" beyond
  the team's **cycle-time P85**), blocked / critical-path flags, deadline, tags, the owner's
  initials chip and, for a mirrored card, a lock + its tracker with a link out. A card
  **delegated to agents** carries a badge (§AE): `agent` while it waits, the **role** of the
  session working it (amber when that session stopped checking in), or the **gate** holding it
  for a person (`question · 5 h`, red `parked`) — a link to decide it — or, once the card's gate is
  approved but the next column's checks are not met, `approved · waiting for the PR` (`waiting for
  checks` when none of them reads the pull request), a link to the gate whose tooltip says what is
  missing. It shows on native and mirrored boards, and goes when the card moves, is cleared to move
  in its tracker (`→ Done`), or gets a new gate or claim. A column worked by an agent
  role names the role in its header. Column headers
  show WIP vs the limit (red when over) — counted over the **WIP scope**: every project
  sharing these columns (the team's projects on the team's or template's columns; just this
  project when it has its own override or its tracker's statuses), so a project's board shows
  the same count the move check enforces even when the team's other projects hold cards
  (`scope_wip`). **Toolbar:** owner / tag / blocked / aging filters,
  **swimlanes** (none · owner · parent), the cycle-time P85, and — for planners — **Edit
  columns**. A mirrored project says so above the board.
- **API:** `GET /api/v1/projects/{id}/board` — lanes (`status`, `category`, `position`, `wip`
  (cards on this board), `scope_wip` (open cards across the WIP scope), `wip_limit`,
  `over_limit` (against `scope_wip`), `in_workflow`, `worked_by`) with cards (`key`,
  `status_owner`, `movable`, `external_url`, `rank`, `blocked`, `is_critical`, `deadline`,
  `tags`, `age_days`, `aging`, and agent work: `delegation`, `claim` {role, label, since,
  heartbeat_age_s}, `gate` {kind, origin, parked, title, age_hours} (an open gate only), `waiting_for` {gate_id,
  title, pull_request, checks} (an approved gate that still holds the card), `parked`), plus
  `mode`, `wip_enforcement`, `cycle_time_p85_days`, `aging_count` and a `viewer` block (may plan?
  which engineer? is native tracking on?) · **MCP:** `get_board`. Pure logic in
  `app/services/flow.py` (columns, WIP, P85, aging, ranks); assembly in `app/services/board.py`.
- **Cycle time** is now *started → done* (first transition into `in_progress` → last into `done`;
  falls back to created when a task never passed through a started status); **lead time** is
  created → done (§X).

### C9.3 Move a card
- **UI:** **drag** a card (mouse/pen after a few pixels; touch with press-and-hold; keyboard:
  focus the grip, Space/Enter to lift, arrows to move between and within columns, Space to drop,
  Escape to cancel — announced to screen readers) within its column (reorder) or to another
  column (status change); or use the card's **Move to…** menu, or the **status select** in the
  task panel (§C1a — a mirrored task shows a locked "Status owned by <tracker>" chip with a link
  instead). Moves are **optimistic** (the card moves at once, rolls back with the server's message
  on a refusal; a WIP warning shows a non-blocking notice). A mirrored card can be reordered but
  not dropped into another column. **Add card** at a column's foot (who may plan the project) creates a task with
  that status. Move affordances follow who may move what (below) and hide when
  `tracking.native` is off.
- **API:** `POST /api/v1/tasks/{id}/move` `{to_status?, after_task_id?, before_task_id?,
  position: top|bottom, expected_status?}` · **MCP:** `move_task`. Omitting `to_status` only
  reorders (allowed for mirrored cards too — rank is canopy's). Every status change goes through
  the one write path (`workflow.record_transition`): it stamps the category, appends a
  `TaskStatusHistory` row (author = the mover, `source = canopy`, and `actor_kind` — `human`
  for a person's own session, `agent` for an agent token acting for them) and reconciles progress
  (entering done → 100%; leaving done → 0; other manual progress kept).
- **Who:** a planner moves any card in projects they may edit (§R6); anyone else who contributes
  — an **engineer**, or a planner outside the project — moves their own cards, or **pulls** an
  unassigned one by moving it to another column (which assigns it to them; reordering it alone
  is `403`); viewers read. The board's `viewer` block reports exactly these rules (`can_plan`,
  and `engineer_id` — null for a viewer). An agent
  token acts as its issuer — a move is a two-way door; a status an agent merely *inferred* goes
  through a proposal (§AA).
- **Delegated cards** (§AE, with `ai.work_queue` on): an **agent token** changing a delegated
  card's status gets `409 use_work_claim` — the queue moves it (claim, then hand off). A
  **person** may move one — the board follows reality: the target column's entry checks come
  back as `warnings` (a check marked for everyone that blocks refuses the move, `409
  checks_failed`, unless a planner passes `override_reason`, recorded as an `override` event),
  the running claim ends (its session is told to stop) and gates holding the card in its old
  column close. Someone who handed off work on the card and moves it past a decision column nobody
  decided is told so in `warnings`, and the project is alerted (§AE4); the move stands.
- **Refusals:** `409 status_externally_owned` (a mirrored task — the body names the `provider`
  and the item's `url`), `409 wip_limit_reached` (enforcement `block` and the column is full;
  `warn` succeeds with `warnings: ["wip_limit_exceeded"]`), `409 stale` (`expected_status` no
  longer matches; the board's "(no status)" label counts as an empty status), `422 unknown_status`, `403 native_tracking_disabled` (feature
  **`tracking.native`** off — every status must then come from a tracker).
- **Ranks:** integers with gaps of 1024; a drop takes the midpoint of its neighbours, and when no
  gap is left the team's cards are renumbered once (relative order everywhere is kept). A card
  never placed sorts by creation order.
- **Live refresh:** creating or moving a task publishes a `board` event (§K).

### C9.4 Edit the columns (workflow editor)
- **UI:** Board → **Edit columns** (a planner's role) → a panel showing where the columns come from
  ("inherited from the team / workspace", or this project's own), with each column's name,
  category and WIP limit, reorder, add/remove (removing a column that still holds cards asks
  where they go → `move_tasks_to`), the WIP enforcement, **Save** (`PUT
  /projects/{id}/workflow`) and **Use team/workspace columns** (`DELETE`, when the project has
  its own). Server validation messages (e.g. a missing done column) show inline.
- **Columns carry their stage policies** (§AE6): renaming a column keeps its policy, removing
  one drops it, and going back to the team/workspace columns deletes the project's policies.
  Once a workflow has policies, changing its columns is **human-only** (`403 human_only` for an
  agent token) — an agent can't loosen its own guardrails by editing the board.
- Built with `@dnd-kit` (lazy-loaded with the board); pure helpers (optimistic move, `canMove`,
  swimlanes, filters, drop placement, editor validation) in `frontend/src/lib/board.ts` /
  `lib/workflow.ts`, unit-tested with Vitest.

---

## C11. Delivery method — Kanban, sprints or both (per team) **[new]**
A **team** chooses how it runs work **once, for all of its projects**: continuous **Kanban**
flow, time-boxed **sprints**, or **both**. The method switches surfaces and metrics on; the data
underneath (tasks, statuses, history) is the same.

### C11.1 Choose a team's delivery method
- **What:** `Team.delivery_method` = `kanban` | `sprint` | `both`, plus `sprint_length_days`
  (default 14) and `estimate_unit` (`points` → `Task.story_points`, `days` → `Task.duration`,
  `count` → every task 1; points with no estimates fall back to count, and responses say which
  `unit` they used).
- **Which team:** a project's team is its pod's team, else its initiative's team. A project in no
  team is **Kanban-only** (there is no team to hold a sprint) — a tracker's sprints aren't
  mirrored for it either; `Task.sprint_id` is the only membership (the old `sprint` name field
  is gone).
- **API:** `GET/PUT /api/v1/teams/{id}/delivery` (PUT: the team's directors/managers or an
  admin — `can_manage` in the GET) · **MCP:** `get_team_delivery`, `set_team_delivery`. New teams
  start on `DELIVERY_DEFAULT_METHOD` (env, default `kanban`). Switching to `kanban` needs the
  active sprint completed (409 `active_sprint`); nothing is deleted — past sprints stay history.
- **UI:** team page (`/teams/:teamId` — linked from the project header's team name, the
  Initiatives team headings, the initiative cockpit and the **Teams** list on `/team`) →
  **Settings**: the method (with a one-line explanation of each), sprint length and estimate
  unit; read-only without `can_manage`; the `409 active_sprint` refusal shows inline.
- **Gate:** **`tracking.sprints`** — off means every team works as Kanban
  (`effective_method = kanban`) and the sprint endpoints 403. The delivery settings are core.
- **Upgrade:** teams whose projects synced Jira sprints start on `both`; every other team on
  `kanban`.

### C11.2 The team board
- **UI:** team page → **Board** — the Kanban board (§C9) over every project the team runs: cards
  carry a project chip (and story points); extra **project** / **pod** filters and **By
  project** swimlanes; quick-add asks which project. **Edit columns** edits the team's workflow
  (shown to the team's directors/managers). When the team runs sprints a **sprint selector**
  (active sprint · backlog · all work · any sprint) sits in the toolbar — on project boards of
  sprint teams too — showing the selected sprint's dates, time left and goal; it opens on the
  active sprint when there is one. A move validates against the card's own project workflow, so
  a team column its project's override lacks is refused (`422`, rolled back with the message).
- **API:** `GET /api/v1/teams/{id}/board?pod_id=&project_id=&sprint=` (gate `tracking.board`) —
  the project board's shape (§C9.2) over **every project the team runs**, on the **team's
  workflow** (one set of columns and WIP limits: the team's work in progress). A card whose status
  the team's columns don't name (a mirrored status, a project override) sits in the **first
  column of its category** and keeps showing its own status. Cards carry their `project_id`; the
  response carries `team_id`, `sprint_id`, `delivery_method`. `sprint` = `active` | `backlog`
  (open work in no live sprint) | `all` | a sprint id; the project board takes the same filter
  (`GET /projects/{id}/board?sprint=`) · **MCP:** `get_board(team_id=…, sprint=…)`.

### C11.3 Plan and run a sprint
- **Model:** a `Sprint` belongs to a team (optionally a pod), has `name`, `goal`, dates, `state`
  (`planned` → `active` → `completed`) and an `owner` (`canopy`, or the tracker it is mirrored
  from — then read-only). `Task.sprint_id` puts a task in at most one sprint; every membership
  move is a `TaskSprintHistory` row (commitment, scope change and carry-over come from it).
- **API** (gate `tracking.sprints`): `GET/POST /api/v1/teams/{id}/sprints` (create: dates default
  to the day after the last sprint, for the team's length; name "Sprint n"; the team must run
  sprints, else 409 `team_is_kanban`), `GET/PATCH/DELETE /api/v1/sprints/{id}` (delete: planned
  canopy sprints only), `POST /api/v1/sprints/{id}/tasks {task_ids}` and
  `DELETE /api/v1/sprints/{id}/tasks/{task_id}` (membership — tasks of the team's projects,
  each leaves its previous sprint), `POST .../start` (captures the commitment; one active sprint
  per team, or per pod for pod-scoped sprints), `POST .../complete {carry_over: next|backlog,
  next_sprint_id?}` (captures what was completed; each unfinished task moves on, recorded),
  `POST .../reopen` · **MCP:** `list_sprints`, `get_sprint`, `plan_sprint`, `start_sprint`,
  `complete_sprint`; skill **`planning-sprints`**.
- **UI:** team page → **Sprints** (sprint or both): the sprint list and **New sprint**, then a
  **planning view** with the backlog beside the sprint — move tasks by mouse, touch, keyboard
  (left/right jumps lists) or Add/Remove, optimistically; a capacity bar (over capacity warns)
  with person-days per engineer; **Start**, **Complete** (asks where unfinished work goes: a
  planned sprint or the backlog), **Reopen**, **Edit**, **Delete** (planned only). A mirrored
  sprint shows its owner and hides lifecycle actions. The **task drawer** has a **Sprint** field
  (live sprints + Backlog; hidden for Kanban teams or with the gate off) and a **Story points**
  input; `/me` shows **My sprint** (dates, time left, done/total, your tasks).
- **Planning view:** `GET /sprints/{id}` returns the tasks plus `capacity` — the open estimate vs
  the team's **person-days** over the sprint (allocations to the team's projects × working days ×
  availability/PTO) and its **mean velocity**; `over_capacity` **warns, never blocks**.
- **Who:** sprints — the team's directors/managers and the planners who may edit one of its
  projects (or an admin); reads are open. An agent token acts as its issuer; a sprint change an
  agent *inferred* goes through a proposal (§AA — task `sprint_id`).
- **Ownership:** a sprint mirrored from a tracker (Jira's active sprints, synced when the
  connection has a `board_id` and the project has a team) is read-only (409
  `sprint_externally_owned`); a mirrored task whose tracker syncs sprints can't be re-planned in
  canopy (409 `membership_externally_owned`). **canopy never writes sprints to a tracker.** A
  mirrored sprint may hold canopy-owned tasks (one team sprint over a Jira-bound and a native
  project).
- **Schedule:** sprints never pin the CPM schedule; the alerts digest (§I) raises
  **`sprint_overrun`** for an open task whose computed end falls after its active sprint ends.

### C11.4 Measure sprints (team-level only)
- **UI:** team page → **Sprint report**: the burndown (remaining, the ideal line to the sprint
  end, scope added), six stats, velocity bars (committed vs completed, with the mean) and the
  P50/P85 sprint forecast (or the server's reason when data is thin), each chart with a **Show
  the numbers** table. While a sprint runs its unfinished work reads "Not done yet".
- **Report:** `GET /api/v1/sprints/{id}/report` — daily **burndown** (remaining estimate vs an
  ideal line from the captured commitment; work added after the start shown separately as
  `scope_added`), `committed`, `completed`, `reliability` (completed ÷ committed),
  `scope_added`, `scope_removed`, `carried_over` (work that left at completion counts as carried,
  not removed) · **MCP:** `get_sprint(include_report=True)`.
- **Velocity:** `GET /api/v1/teams/{id}/velocity` — completed estimate per completed sprint, mean
  and range over the last six, mean reliability, and a **sprint forecast** (P50/P85 sprints to
  finish the team's open work — the Monte-Carlo of §C8 run per sprint). `sufficient=false` until
  3 sprints have completed · **MCP:** `get_velocity`.
- Pure maths in `app/services/sprints.py`; the DB side (membership — the only writer of
  `Task.sprint_id` — lifecycle, capacity, items) in `app/services/sprint_service.py`.
  **Never per engineer** (the §X Goodhart rule).

### C11.5 Not built yet
- **Reopen** doesn't bring back the work a completion carried over, so a reopened sprint's report
  counts it as scope removed.
- Trackers' planned/completed sprints are mirrored by the tracker engine (§J0) when a binding
  syncs iterations; canopy still never writes sprints to a tracker.

---

## C12. Project tracking — native, mirrored, and switching **[new]**
A project is tracked **natively** (canopy owns every status; the board is the source of truth)
or **mirrored** from a bound tracker (§J0) — and can move between the two, or to another
tracker, without losing work or history.

### C12.1 Read and adjust a project's tracking
- **UI:** project → **Integrations → Tracking**: the mode ("Native — canopy owns every status" /
  "Mirrored from {tracker}"), who owns how many statuses ("canopy owns N · Jira owns M"), the
  binding card (connection, scope and mapping chips labelled from the tracker's `scope_schema`,
  the tracker's statuses as category-coloured column chips, last synced, sprint mirroring), past
  trackers with their bound/detached dates. With planning rights and `integrations` on: **Sync now** / **Full
  re-sync**, **Edit binding** (scope form from the `scope_schema`, sprint toggle, advanced mapping
  JSON — sends only what changed), **Publish open tasks…** (confirm) and **Switch tracking…**
  (§C12.2). An action the tracker can't do says why ("canopy doesn't read Generic tracker
  directly…").
- **API:** `GET /api/v1/projects/{id}/tracking` — `mode`, the active **binding** (connection,
  provider + label, `scope`, `mapping`, the tracker's `status_map`, `sync_iterations`,
  `last_synced_at`), `history` (trackers it used before, detached), the bound tracker's
  `capabilities`, how many tasks canopy vs the tracker owns, `can_edit`, `trackers_enabled`.
  Core (ungated). `PUT .../tracking` adjusts the active binding **in place** (scope — validated
  against the tracker's `scope_schema`; a new scope resets the watermark and status map so the
  next sync is a full one — the type/field mapping, sprint mirroring); `409 not_bound` without
  one. `POST .../tracking/sync?full=` pulls the project's binding now (the caller's own
  credential when connected, §J2a); `409 not_directly_readable` when its reads come by MCP/file.
- **New projects** start in `TRACKING_DEFAULT_MODE` (`native` unless set; `POST /projects`
  takes an explicit `tracking_mode`).

### C12.2 Switch (native ⇄ mirrored, or to another tracker)
- **API:** `POST /api/v1/projects/{id}/tracking/switch` `{to_mode, connection_id?, scope?,
  mapping?, sync_iterations?, strategy, dry_run}` — **previews by default** (`dry_run: true`,
  open to agent tokens): the plan lists what happens to **every task** — `keep`, `adopt`
  (matched to a tracker item), `publish` (created in the tracker), `release` (leaves the old
  tracker; canopy owns its status) or `remap` (released, and its status moved to the native
  column of the same category because the native columns lack it) — with counts and warnings.
  With `dry_run: false` (**human-only**, planner who may edit the project) it applies **exactly
  that plan**: the old binding is detached and its refs kept (`detached_at` — the task still
  links "formerly SHOP-101"), released tasks become canopy-owned (remaps recorded through the
  one status writer, author "tracking switch"), the new binding is created, matched tasks
  adopted, the mode flipped — one transaction — then open tasks are published (strategy
  `publish`) and a first full sync runs. `tests/test_tracking_switch.py` pins preview == apply.
- **Strategies** (for the work the project already has): `keep_separate` (it stays canopy-only
  work in the mirrored project), `match` (a task whose key — else unique title — matches a
  tracker item is adopted by it), `publish` (open tasks are created as tracker items — content
  only; they start in the tracker's first status, so started work is warned about —
  done/cancelled work stays canopy-owned history). `POST .../tracking/publish` re-runs
  publishing (idempotent; human-only).
- **Refusals (400):** already tracked this way; the same connection with another scope (use
  `PUT`); a scope that already feeds another project (one tracker selection — e.g. a Jira
  project key or JQL; a board only adds sprints — feeds one project); not a tracker / not
  enabled; `match` without direct reads; `publish` without item creation or write access.
- **UI:** Tracking → **Switch tracking…** — a wizard: the target (Native, or one of the enabled
  tracker connections; the current one is disabled) → scope + strategy (scope prefilled from the
  connection's config the way the server reads it; `match` / `publish` disabled with the reason —
  capabilities, the read/write policy, a missing credential) → **Preview** (the plan grouped by
  action, with counts and warnings) → **Apply** (confirm) → the result (published / first-sync
  counts, warnings); tracking, the project, tasks, Gantt, boards, workflow and draft plans refresh.
- **MCP:** `get_project_tracking`, `set_project_tracking`, `switch_project_tracking` (previews
  by default; applying 403s on an agent token), `sync_project_tracking`, `publish_project_tasks`
  (skill: `syncing-trackers`).

---

## C10. Draft plans → tickets or tasks **[updated]**

The architect's "plan first, then make the work" flow. A **draft plan** is a staging area
(its own tables — kept out of the live Gantt/CPM/board) where the architect proposes phases,
tasks, estimates, and story points, reviews them, then **finalises** the draft — into canopy
tasks for a **native** project, or into **tickets in the project's tracker** for a mirrored one.
Writing to a tracker is **content only** — status stays the tracker's (§Source-of-truth
boundaries).

### C10.1 Create & review a draft plan
- **UI:** project → **Integrations → Draft plans** → "New draft plan" (title + optional **source** note, e.g.
  the design-doc/PRD url). Select a plan to expand it: add proposed tasks (name, **type** —
  story/task · epic/phase · milestone, **estimate (days)**, **story points**, and a **parent**
  epic to nest under), and remove tasks. Drafts carry a status: **draft → synced → archived**.
  A parent (`parent_id`) is another draft task of the same plan, never itself or one nested
  under it (`422 invalid_parent`).
- **API:** `GET/POST /api/v1/projects/{id}/draft-plans`, `GET/PATCH/DELETE
  /api/v1/draft-plans/{plan_id}`, `POST /api/v1/draft-plans/{plan_id}/tasks`,
  `PATCH/DELETE /api/v1/draft-tasks/{task_id}` (writes are planner-gated) · **MCP:**
  `list_draft_plans`, `create_draft_plan`, `get_draft_plan`, `add_draft_task`,
  `update_draft_task`, `delete_draft_task`. The creates take a `client_ref` (§W1): a plan, a
  task or a dependency sent twice is made once.
- **Stories, dependencies and profiles** ([`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §5.3):
  - a draft task names the **story** it delivers (`story_id`, a story of the project's specs —
    of the plan's feature's spec when the plan has a feature, `422 invalid_story`); one draft
    task per story in a plan (`409 story_in_plan`);
  - **dependencies** between the plan's draft tasks: `POST
    /api/v1/draft-plans/{plan_id}/dependencies` `{predecessor_id, successor_id, type (FS|SS|FF|SF),
    lag}`, `DELETE /api/v1/draft-dependencies/{id}` (planner, on a project they may edit); a
    self-dependency or a lag past 365 working days either way `422 invalid_dependency`, a pair
    already joined `409 dependency_exists`, a cycle `422 dependency_cycle` · **MCP:**
    `add_draft_dependency`;
  - a draft task's **profile** (`profile`, the development profile of the task it becomes) is
    kept only while the learning suite is connected (`409 learning_suite_off` standalone, nothing
    stored; `422 invalid_profile` listing only the problems the write adds over the draft task's
    current profile, as a task's own profile is checked — so re-sending it unchanged saves after
    the suite's vocabulary has lost a name it uses, and a create counts every problem;
    `drafts.check_profile`), and shows only then: with the link or its
    gate off every read answers `profile: null`, and the profile is kept, hidden. Its **floor**
    (`minimum`, `required`) is a person's, as on `PUT /tasks/{id}/dev-profile`: an agent token
    that sets, changes or clears it answers `403 human_only` (`field: profile`, with
    `what_to_do`), on create and update alike; the other fields stay open to it, sent with the
    floor as it is (`drafts.check_floor`). Removing it is the same: an agent token that deletes a
    draft task whose profile carries a floor, or a draft plan holding one, answers `403
    human_only` (`field: profile`; `drafts.check_delete`, which reads the stored profile as
    `check_floor` does). Draft tasks and plans without a floor stay open to it.
  - `GET /api/v1/draft-plans/{plan_id}` returns the tasks (each with its story's reference and,
    once made, its task's key), the dependencies, the **stories** the plan delivers (each
    with its draft task and, once made, its task) and the **notes** linking could not do
    (`link_notes`: the latest 20, each with `at`, `source` finalise | sync and `text`).
- **UI:** each draft task's **story** is chosen from the stories of the project's live specs
  (of the plan's feature's specs when it has a feature; a story another draft task delivers
  shows "— in this plan", disabled); the plan's **dependencies** are listed ("Saved addresses →
  Edit an order (FS)"), added from two of its tasks and removed; the stories it delivers show
  with their tasks. While the suite is connected each draft task shows its **profile** under it,
  its floor marked ("floor: minimum heavy"), so the person sees the floor they finalise, and the
  finalise confirm counts the tasks it gives a floor.
- **From a design doc (§V9):** `source_doc_id` + `source_doc_version` name the tracked (shared)
  doc the plan was drafted from (422 `invalid_source_doc` for a personal or unknown doc). On
  finalise, a **native** plan links the doc as a **reference** to every task it creates; a
  **mirrored** plan cites it at the end of each ticket's description ("Design doc: <title> —
  <url>", idempotent — a content write, never status). Only a doc shared at its source is cited.
  The plan card shows "drafted from a tracked design doc".

### C10.2 Finalise the draft (canopy tasks, or create / update tickets)
- **Finalise (any tracking mode):** `POST /api/v1/draft-plans/{plan_id}/finalize`
  (`{connection_id?}`; planner + **human-only**) follows the project's mode: **native** → canopy
  tasks (keys, first statuses, parents, then a replan; each draft task is stamped with its
  `task_id`, so a re-finalise updates rather than duplicates); **mirrored** → the plan's items
  are created/updated in the bound tracker via `WorkTracker.create_item`/`update_item` (epics
  first; each stamped with `external_provider/_id/_key`), then the next sync pulls them back. The
  result says `mode` (native | tracker) with per-task created/updated/failed · **MCP:**
  `finalize_draft_plan` (skill `drafting-tickets`).
- **Nesting that loops is not finalised** (`422 invalid_parent`, nothing written or pushed): a
  plan whose draft tasks are nested in a loop, or a second native finalise that would make a
  task its own ancestor because someone has since re-nested the tasks in canopy (move them
  there first).
- **What finalising links** (`app/services/plan_links.py`, [`LEARNING_SUITE.md`](./LEARNING_SUITE.md)
  §5.3): once a draft task has its task — at once natively, at the sync that brings its item back
  when mirrored — the **story** it delivers gets the task (unless another live task already
  delivers it: a note, nothing overwritten; a story whose task was cancelled takes the new one);
  the task implements the story's **spec** (a task delivering no story: the feature's only live
  spec, as C2 did; never replacing one it has); each draft **dependency** becomes a `Dependency`
  between the two tasks (canopy's own, never a tracker link; made once, its type and lag kept up
  to date, skipped with a note when it would close a cycle); a draft task's **profile** becomes
  its task's development profile, written as the person who finalised with every check of
  `dev_profile_service.write`, while the learning suite is connected; the result lists each
  profile it wrote (`links.applied_profiles`: the task's id and key and the profile as written).
- **What each delegated card still waits for** (`links.waits`: the task, and per wait a `code`,
  `what` to do and `who` does it, null when it clears by itself): every reason a session cannot
  claim it yet, at once — the project's intake is off, its column is not one the next agent
  pulls from ("Move it to Ready, where the implementer pulls from"), it is outside the team's
  active sprint (or the team has none), an open blocker or gate, an unfinished predecessor where
  the column blocks on it. The plan view's result says it a line per wait, naming the cards; the
  feature's **Delivery** list says it on each card until a session can claim it (§FL2). Nothing
  with `ai.work_queue` off. A mirrored plan's cards say it once the sync brings them back.
- **Notes:** the feature's epic follows §FL6. A problem is a note in the result (`links.notes`), never a
  failed finalise, and the plan keeps the notes (`link_notes`: a finalise's replace the earlier
  ones, each reconciliation's follow).
- **Finalise and delegate:** `{delegate?, open_intake?}` (gate `ai.work_queue`, `403
  feature_disabled` with it off) mark the plan's leaf tasks for agents (`Task.delegation`, §AE1)
  and switch the project's intake on, as the person who finalised, in the same people-only
  action. A mirrored plan remembers the ask (`delegate_on_link`, `finalized_by_user_id`) and its
  tasks are delegated when the sync links them — with the delegation route's own rules as they
  are then (the gate on; the person active, a contributor, and a planner who may edit the
  project or the task's assignee), a note otherwise. The intake opens at the finalise only. The
  result carries `links` — the stories linked ("S-2 → PAY-41"), the specs, dependencies made or
  updated, the profiles applied, delegated tasks, the intake and the notes — and
  `delegate_on_link`.
- **UI:** expand a draft → **Create tasks** (native project; **Update tasks** once finalised) or
  **Create {tracker} tickets** (mirrored; **Update {tracker} tickets**) — `/finalize`. A
  **pre-flight confirm** states the split before the write — "create N new, update M existing"
  (M = draft tasks already created: a `task_id` natively, an `external_id` in a tracker) — since a tracker write is outbound and irreversible. Reports the mode and per-task
  created/updated/failed with the new keys; a partial failure doesn't abort the rest. With the
  work queue on, **Delegate the tasks to agents** and **Open the project’s agent intake** go
  with the finalise; the result lists what was linked, a line each ("PAY-41's profile written:
  floor: minimum heavy; effort heavy"), and what was not. The
  expanded plan shows the notes it kept, newest first ("After a sync, …"), so what a mirrored
  plan's reconciliation left undone is seen.
- **How the tracker write goes:** logic in `app/services/draft_sync.py`, through the bound
  tracker's `WorkTracker.create_item` / `update_item` — for Jira `POST/PUT /rest/api/3/issue`
  (description as ADF). Epics (summary tasks) are created before their stories so the parent link
  resolves; each pushed draft task is stamped with the item's `external_provider/_id/_key`, so a
  **re-push updates** rather than duplicates. Before it updates an item canopy asks the tracker for
  it **inside the binding's scope** (`WorkTracker.find_in_scope`): one shown elsewhere, not shown,
  or that is another canopy project's ticket is not written to, and a tracker that can't answer is
  not either; the draft task comes back `failed` with the reason (`PAY-9 was not updated: Jira
  doesn't show it in what this project mirrors. …`), and so do new items under it. A Linear
  binding with no team, project or label selects nothing to check against: set its team to push
  again. When the admin's integration policy routes the
  tracker's writes via MCP (or disables them), finalise answers **`403`** with the reason; Claude
  then creates the items with its own tools and records them (`record-push`, §J8).
- **Then sync back (mirrored):** canopy does **not** create local tasks on a tracker push — run a
  sync (§J3, `sync_project_tracking`) to pull the new items in as canopy tasks (a sync that
  creates tasks replans the project). This keeps the tracker the source of truth for the
  materialized tickets. After each sync, ingest, webhook or subtree mapping,
  `draft_sync.reconcile_synced_plans` matches the plan's pushed draft tasks to the tasks made of
  their items (by the stamped provider and id, through `ExternalRef`; only a task a sync made
  after the draft task, never one already in canopy — such an item stays unlinked with a note
  naming it and saying why, kept once) and links them as a native finalise does —
  only what that pass matched, so a link a person changed since stays changed — then replans
  when it made dependencies, refreshes open pages and moves the features that follow the stories
  it linked (§FL). It runs in a session of its own after the sync committed: a failure is logged
  and the next sync tries again.
- **The person's acts wait for the person** ([`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §16.5):
  finalising a mirrored plan stamps each draft task it pushed with what the person approved
  (when, and a digest of its id, item, story and profile). Any later change — an edit, a
  dependency added or removed, a parent deleted, a recorded push — withdraws the stamp. The
  reconciliation applies the profile and the delegation only to a draft task still approved
  whose task a sync made after the stamp; for any other it links the task and notes why not
  ("PLAT-1: it was not delegated: its draft task changed after the plan was finalised …;
  finalising the plan again does so"), and finalising again does it at once. A plan whose items
  a session recorded (`record-push`) had no person finalise it in canopy, and a draft task a
  session records loses its stamp, so their profiles are not applied and their tasks are not
  delegated (a note says so).
- **Field and type mapping:** the binding's `mapping` (§C12, `PUT /projects/{id}/tracking`) —
  `estimate_field` (e.g. `customfield_10016`; without one, points are skipped), `epic_types`
  (the first is what epics are created as) and `item_type`. For Jira the connection's
  `story_point_field` / `epic_issue_type` / `story_issue_type` (§J1) are the fallbacks
  (default `Epic` / `Story`).

### C10.3 Not built (deliberate limits)
- **No status writes** (by design — the source-of-truth rule holds).
- **Draft dependencies stay canopy's:** finalising never writes a dependency to a tracker as an
  issue link; a mirrored plan's dependencies become canopy `Dependency` rows when the sync
  brings its items back.
- No **diff/preview** of "what will change in Jira" before a push.
- No MCP tool removes a draft dependency (the UI and `DELETE /draft-dependencies/{id}` do), and
  a draft task's profile is set through the API or the plugin, not the plan view.

---

## D0. Blockers (flagged impediments) **[new — v2 §D-R2]**

The leading signal that work has stalled: an engineer flags an impediment on a task, and it
surfaces where decisions get made — the engineer workspace and the project alerts digest.

### D0.1 Raise / resolve a blocker
- **UI:** `/me` → **Blockers** section → "Flag a blocker on…" (pick one of your tasks + a reason);
  open blockers list with a **resolve** action. Also raisable from the **task detail panel** (§C1a)
  with the enrichment fields below.
- **API:** `POST /api/v1/tasks/{task_id}/blockers` (`reason`, optional `blocking_task_id`,
  `category` [dependency|resource|decision|external|technical], `severity`
  [low|medium|high|critical], `owner_engineer_id`, `needed_by`; `raised_by_engineer_id` defaults to
  the caller's engineer), `GET /api/v1/tasks/{task_id}/blockers`,
  `GET /api/v1/blockers?project_id=&open_only=`, `PATCH /api/v1/blockers/{id}` (`resolved` + the
  enrichment fields), `DELETE /api/v1/blockers/{id}` (planner) · **MCP:** `raise_blocker` (now takes
  category/severity/owner/needed_by; a refusal comes back as `{ok: false, status_code, error,
  what_to_do}`), `list_blockers`, `resolve_blocker`. Raise/resolve = any
  contributor; delete = planner.

### D0.2 Where blockers surface
- **`/me` workspace (§M):** open blockers on your tasks or raised by you (`MyWorkspaceResponse.blockers`).
- **Alerts digest (§I/Q):** each open blocker is a `blocked` alert in the project's alerts list
  (shown in the Risk tab). **high/critical** `severity` escalates it from a warning to an **error**,
  and a `needed_by` date is appended to the message.
- **Not yet:** blocked-time folded into the composite **risk score** (Q-R2) and a red marker on the
  Gantt/dependency-graph nodes — follow-ups.

---

## D. Dependencies tab
- **UI:** Dependencies tab → a graph (React Flow) of tasks as nodes and dependencies as arrows,
  laid out left-to-right by topological level; critical-path nodes/edges are red.
- **Data:** same `GET /api/v1/projects/{id}/gantt` payload as the Gantt.

---

## E. Milestones & roadmap

### E1. Define a milestone
- **UI:** Roadmap tab → "Add milestone" form (name, target date) → "Add milestone".
- **API:** `POST /api/v1/milestones` · **MCP:** `create_milestone`.

### E2. Roadmap (now / next / later)
- **UI:** Roadmap tab groups the project's milestones into **Now** (≤30 days / overdue),
  **Next** (31–90 days), **Later** (90+ days / undated).
- **API:** `GET /api/v1/milestones?project_id=`.

---

## F. Team & capacity

### F1. Manage engineers and roles
- **UI:** `/team` (the management persona's landing, §A7) — leads with an **"Open blockers"**
  queue (`components/BlockerQueue.tsx`): every open blocker across the team (from `GET /blockers`
  with no `project_id` filter), sorted worst-severity then soonest-`needed_by`, each showing
  severity/category/owner/needed-by with an inline **resolve** — plus an over-allocation summary
  line (from the org-wide capacity grid below, §F3). All before the roster admin forms. Then: add
  engineers (name, title, **GitHub login**, **timezone**, **committed
  hours/week**, **skill tags**), link an engineer to a **login** (per-row select, admins only),
  add functional roles, and remove engineers. Engineer rows show skills / GitHub / committed hours.
  Removing one leaves their work in place without them (their tasks are unassigned; projects,
  features, risks and the like lose their owner; their comments keep their name) and removes what
  is only about them: allocations, time off, team and initiative seats, reviewer seats on
  decisions, tracker accounts, and the same in scenarios. A scenario's copy of one of their
  allocations or time off that it had handed to somebody else is removed with it (§T2).
- **API:** `GET/POST /api/v1/team/engineers`, `PATCH/DELETE /api/v1/team/engineers/{id}`
  (engineer payload now includes `user_id`, `skill_tags`, `github_login`, `timezone`,
  `committed_hours_per_week`; an engineer's tracker accounts are `EngineerIdentity` rows the
  sync records, §J3 ownership), `GET/POST /api/v1/team/roles` · **MCP:** `list_engineers`,
  `add_engineer` (extended).
- **Not built (v2 §F1):** on-call schedule (needs the PagerDuty connector §J7).
- **Not built (v2 §F2–F5):** committed-hours/interrupt-budget *allocation*, planned-vs-realized
  capacity, and skill-task fit scores — allocation is still percent-based. **Engineer availability
  now exists (§F4)** but informs the capacity/over-allocation views only, **not** CPM dates.

### F2. Allocate engineers (capacity)
- **UI:** project → Capacity tab → "Allocate" form (engineer, percent, date range) → "Add".
- **API:** `GET/POST /api/v1/team/allocations`, `DELETE /api/v1/team/allocations/{id}`
  (engineer, project, percent allocation, capacity hours, date range) · **MCP:** `allocate_engineer`.

### F3. Capacity heatmap (per-project **and** org-wide)
- **UI:** project → Capacity tab → an engineer × ISO-week grid shaded by total allocation %;
  over-allocation (>100%) is red. The **Team** page (`/team`) shows the same grid **summed across
  every project** ("Capacity across all projects") — so cross-project overload (someone at 50% on
  three projects = 150%) is visible where per-project views hide it; rows split across >1 project
  are flagged with their contributing project keys.
- **API:** `GET /api/v1/team/capacity?project_id=` (omit `project_id` for the org-wide grid;
  `project_id` is `null` in the response and each row carries `projects` = contributing keys, and
  `availability` = week→factor for any week below full capacity) ·
  **MCP:** `get_capacity` (`project_id` now optional). Closes the v2 §F cross-project blind spot.

### F4. Engineer availability (PTO / leave / ramp-up) **[new]**
- **UI:** `/team` → an engineer's **availability** editor — add date ranges with a **capacity
  factor** (0 = fully out, 0.5 = half). Reduced-capacity weeks are shaded on the capacity heatmap.
- **API:** `GET /api/v1/team/availability?engineer_id=`, `POST /api/v1/team/availability`,
  `PATCH/DELETE /api/v1/team/availability/{id}` (`EngineerAvailability`: engineer, date range,
  `capacity_factor`, note). Reads are open; writes are planner-gated.
- **Effect:** the capacity heatmap, the **risk** over-allocation indicator, and the **alerts**
  digest now flag a week as over-allocated when summed allocation exceeds **100% × the worst
  availability factor that week** (so 60% allocation during half-time PTO is already "over").
- **Deliberately not built:** availability does **not** push CPM/schedule dates (that is
  resource-constrained scheduling/leveling — a separate, harder problem); it adjusts the
  capacity/over-allocation *views* only. Per-person time-off does not yet sync from any calendar.

---

## G. Architecture & decisions (Architecture + Decisions tabs)

Components and the system map live on the **Architecture** tab (G1). ADRs are now first-class
**decisions** on their own **Decisions** tab (G2–G6) plus a team-wide **`/decisions`** page — the
architect's unit of work is the decision, so it carries a lifecycle, an owner, stakeholders who
review it, alternatives, reversibility, and a discussion thread.

> **Identity note:** decision **owner**, **proposer**, **stakeholders**, and **comment authors**
> reference **Engineer** records (the team model). An Engineer can now be **linked to a login**
> (`Engineer.user_id`, §A5), which powers the `/me` workspace (§M). Role enforcement now applies
> (§A3a): **engineers can propose and comment** on decisions and edit ADR fields, but **only
> planners (admin / architect / engineering-manager) can change a decision's status** (e.g. accept);
> viewers are read-only.

### G1. Map components (Architecture tab)
- **UI:** Architecture tab → add components (name + kind: service/module/datastore/external/ui) and
  relationships (source → target, kind: depends_on/calls/publishes_to/reads_from). The system map
  (React Flow) shows components colored by kind with relationship edges.
- **API:** `GET/POST /api/v1/architecture/components`, `GET/POST/DELETE
  /api/v1/architecture/component-links` · **MCP:** `list_components`, `create_component`,
  `link_components`.
- **Code bindings** (drift linchpin): the Architecture tab has a **Code bindings** section to tie a
  component to where it lives (`path_glob` + Python `module_prefix`, optional connection/repo) —
  `GET /api/v1/architecture/code-bindings?project_id=`, `POST/DELETE
  /api/v1/architecture/code-bindings[/{id}]` (planner-gated) · **MCP:** `list_code_bindings`,
  `add_code_binding`. These feed drift detection (§N). The same binding twice answers the one
  there; the same repository and glob with another `module_prefix` is `409 binding_exists`
  with the binding there (`binding`), never a silent drop. A repository is kept as `owner/name`
  (a bare name is still taken, case-folded), compared in Python with the glob, so every
  database answers alike; a connection must be a GitHub one (`422 not_a_code_connection`); a
  glob is cleaned (`./` and a leading `/` dropped, `..` refused). A session that learned where
  a component lives stages a `code_binding` proposal item instead (§AA1).
- **Component metadata (v2 §G1):** components carry an **owner** (engineer), **criticality**
  (low/med/high), **tier** (presentation/business/data/infra), and an **observability URL** — set on
  the Add-component form (criticality also shown on the map node label).

### G2. Record / propose a decision (ADR) — Decisions tab
- **UI:** Decisions tab → "Propose / record a decision": title, context, decision, consequences,
  **alternatives** (one per line), **reversibility** (one-way / two-way door), **decision owner**,
  **proposed by**, **stakeholders** (must review), supersedes, affected components → "Save". The
  team-wide `/decisions` page has a lighter "Propose a decision" form (engineer flow).
- **API:** `POST /api/v1/architecture/adrs` (now also accepts `alternatives`, `reversibility`,
  `decision_owner_id`, `proposed_by_id`, `decide_by`, `rfc_url`, `stakeholder_ids`) · **MCP:**
  `create_adr` (architect records, no proposer) / `propose_adr` (engineer proposes, status
  `proposed`; `component_ids` the decision touches).
- **Who proposed it:** `proposed_by_id` as sent; **left out**, canopy takes the caller's
  engineer (`deps.current_engineer`: the engineer linked to the login — for an agent token, to
  its issuer); a caller with no engineer gets **422 `no_engineer`** (`propose_adr` adds what to
  do: pass `proposed_by_id`, or have an admin or planner link the login on the Team page's
  "Link to a login"); `null` records no one (the UI's form sends it when nobody is chosen).
- **Components:** `component_ids` on a create or `PATCH` must be the decision's own project's
  components — another project's, or an unknown id, is **422 `invalid_component`** (the error
  lists them) and the links stay as they were.
- **List:** `GET /api/v1/architecture/adrs?project_id=` backs the Decisions-tab list (omit
  `project_id` for org-wide) · **MCP:** `list_adrs`.
- **Lifecycle:** `proposed → under_discussion → accepted | rejected → superseded | deprecated`,
  plus **`deferred`** (a conscious postponement — **requires a `decide_by` date**, enforced 400).
  Illegal jumps (e.g. `deprecated → proposed`) are rejected 409. The legal map is in
  `app/services/decisions.py:valid_transition` (mirrored client-side in `src/lib/decisions.ts`).

### G3. Discuss & review a decision
- **UI:** Decisions tab → click an ADR to expand: full context/decision/consequences/alternatives,
  a **status control** (only legal transitions; a `decide_by` date appears when deferring), a
  **review summary** (approved / changes-requested / rejected / pending + whether the project's
  decision rule is met to accept — plus an advisory **"N design doc(s) not approved yet"** chip
  when a doc it rests on or waits for is not approved, §V9), a **Design docs behind this
  decision** panel (§V7), a **blast-radius** button (G5), and the **discussion thread**.
  Post a comment with a **kind**: `comment` | `approve` | `request_changes` | `reject` (a
  non-comment kind is a formal review action, attributable to an engineer).
- **A formal review is a person's:** it counts toward `can_accept`, so an agent token (§A6) posts
  kind `comment` only, as its issuer — the issuer's engineer, or, for an issuer with no engineer
  record, `author_name` "Name (agent: its label)". A review kind, another `engineer_id` or an
  `author_name` answers `403 human_only` (with the `field`); the MCP tool's refusal says to post
  a plain comment and tell the user what to approve or reject, and why. A person's posts are as
  they send them, for a stakeholder too. A post may carry a `client_ref` (contract 2.2, the
  learning suite's review comment): sent again, it answers the first post (200, `"existing":
  true`) and the thread holds it once; the same reference on another decision's thread, or
  another person's, is `409 client_ref_taken` (§W1).
- **API:** `GET /api/v1/architecture/adrs/{id}` (detail: fields + comments + review summary),
  `POST /api/v1/architecture/adrs/{id}/comments`, `PATCH /api/v1/architecture/adrs/{id}`
  (status transitions, stakeholders, all fields) · **MCP:** `get_adr`, `comment_adr`,
  `transition_adr`.
- **Decision rule** (per project, `PATCH /api/v1/projects/{id}` → `decision_rule` =
  `owner_decides` | `consensus` | `lazy_consensus`, `decision_sla_hours`): drives the advisory
  `can_accept` in the review summary. It is surfaced, **not hard-enforced** — the owner can still
  decide. Per-stakeholder approval *gates* and SLA *notifications* are **not built** yet.
  The summary also carries `docs_ready` / `docs_pending` (advisory, §V9); **accepting** an ADR
  pins every basis design doc to its current version.

### G4. Decision queue
- **UI:** the **`/decisions`** page (team-wide, also in the sidebar) and the top of each project's
  Decisions tab show the queue, grouped by bucket: **needs_triage** (proposed, with the owner's
  SLA), **stuck** (under discussion > 14 days), **deferred_soon** (`decide_by` within 14 days /
  past), **discussing**. Overdue items sort first; rows link into the owning project's Decisions tab.
- **API:** `GET /api/v1/decisions/queue?project_id=` (omit `project_id` for org-wide) · **MCP:**
  `decision_queue`. Logic is pure in `app/services/decisions.py:build_decision_queue`.
- **Not built:** **implicit decisions** (architectural choices made in code without an ADR) require
  drift detection (v2 §N) and are not surfaced here yet.

### G5. Decision-impact analysis (blast radius)
- **UI:** Decisions tab → expand an ADR → **Blast radius**: the components it directly affects plus
  everything that transitively depends on them. (v2 §G4: now in the UI, no longer Claude/API-only.)
- **API:** `GET /api/v1/architecture/adrs/{id}/impact` · **MCP:** `adr_impact`.
- **Not built:** `whatif_supersede` preview (v2 §G4).

### G6. Import an ADR from a doc
- **UI:** Decisions tab → "Import an ADR from a doc" (planner): pick a GitHub/Drive connection + a
  path/file id → the markdown is parsed (title + context/decision/consequences) into an ADR.
- **API:** `POST /api/v1/architecture/adrs/import` · **MCP:** `import_adr`.
- **From a design doc's text (§V9):** `POST /api/v1/architecture/adrs/import-text`
  `{project_id, markdown, doc_id?, doc_version?, fallback_title?}` (planner, project owner) — a
  session exports a Claude doc or artifact as markdown; the ADR's fields become canopy's own
  record and, with `doc_id`, the doc is linked as the ADR's **basis** pinned to the version read
  · **MCP:** `import_adr_from_markdown`.

### G7. Fitness functions (machine-checkable decisions) **[new — v2 §G-R1]**
- **What:** a decision can carry **fitness functions** — dependency rules over the component graph
  the drift scan enforces. `forbid`: source must NOT depend on target; `require`: it MUST. When the
  ADR is **accepted**, a violation appears in the drift queue as a `fitness_violation` (the heaviest
  drift signal — an accepted decision isn't being honored), and **auto-resolves** when the code is
  fixed. This is the decision→verification spine: a decision that defends itself.
- **UI:** Decisions tab → expand an ADR → **Fitness functions** (list + add `forbid`/`require` rule
  picking source/target components). Violations show on the **Drift** tab (§N).
- **API:** `GET/POST /api/v1/architecture/adrs/{id}/fitness`, `DELETE /api/v1/architecture/fitness/{id}`
  (components must be in the ADR's project) · **MCP:** `add_adr_fitness`. The ADR detail
  (`GET .../adrs/{id}`) includes `fitness_functions`. **The same rule twice** (its ADR, kind,
  source and target) adds nothing: the POST answers the rule already there, `existing: true`
  with a 200, its description as first written — as a create resent with its `client_ref`
  answers (§W1). Another kind, or the other direction, is another rule.
- **Traceability:** whether a decision is honored, from its rules and the work behind it, is the
  ledger (§G8).

### G8. Traceability ledger — what implemented a decision, and is it still honored **[new — v2 §T]**
- **What:** each decision joined to the work that **implements** it (`Task.implements_adr_id`)
  or **touches what it governs** (tasks tied to its components — a session's plan resolves the
  components its paths touch, §AE3) or **delivers a story of the feature it was made for** (read
  from the feature each time, no link written; not an abandoned feature's, and none with
  `planning.lifecycle` off), the **pull requests** behind that work, the **reviews** that
  checked the work against it (a review whose `checked` list names it, e.g. `ADR-0001` or
  `ADR-1` — the number padded or not, at most nine digits, and `ADR-120` is never `ADR-12`;
  while canopy is connected to the learning suite, a review whose citations name it too, §LS5a),
  the artifacts whose suite **citations** name it (plan, hand-off, review, QA report — connected
  only: standalone nothing of the suite's shows or counts), its
  **fitness rules** (§G7) and the **open drift** on what it governs (§N). A **verdict** is computed
  from those facts, never stored — the first that holds, worst first: **violated** (a fitness rule
  is broken in the code), **unimplemented** (the scan finds no code implementing it), **at risk**
  (open drift on its components, or the reviews that checked it failed), **in progress** (its
  implementing work is still open: the tasks linked as implementing it, else its feature's
  stories, one without a task included), **no linked work**, **not binding yet** (not accepted),
  **honored**, **retired** (superseded, deprecated or rejected).
- **UI:** project → **Architecture → Decisions** → the **Traceability ledger** panel: one row per
  decision, worst first, with the reason and the counts (tasks done, PRs merged, rules broken,
  reviews that checked it, artifacts that cite it — connected only —, open drift); a row opens
  the decision. Expand a decision → **Traceability**: the verdict and why, what it governs, the
  tasks that implement it, those that touch what it governs and the stories of its
  feature, their PRs (merged / open /
  closed, checks), the reviews that checked it, **Cited by the learning suite in** (each task's
  plan, hand-off, review or QA report that cites it; connected only), each fitness rule
  (**Broken** / **No open violation**) and the open drift. Planners **link**
  the task that implements it, or **unlink** one.
- **API:** `GET /api/v1/architecture/adrs/{id}/traceability` (one decision, with its facts) ·
  `GET /api/v1/architecture/traceability?project_id=` (the ledger; a row's `cited`, a
  decision's `cited_by`) · the link is
  `PATCH /api/v1/tasks/{id}` `{implements_adr_id}` — a decision of the task's own project
  (`422 adr_not_in_project`; `null` unlinks). Reads are open. **MCP:**
  `get_decision_traceability(adr_id | project_id)` (read), `link_task_to_decision` (a refusal,
  such as `422 adr_not_in_project` or `403 not_initiative_lead`, comes back as `{ok: false,
  status_code, error, what_to_do}`).
- **From a feature** *(C6)*: a feature's **Traceability** section (§FL6a) lists the feature's
  decisions with this verdict, their counts and fitness rules, beside its stories.
- **Honest limits:** canopy doesn't read code — *violated* and *unimplemented* come from the drift
  scan's findings (§N, run by the Drift Sentinel), so a stale scan means a stale verdict; a
  decision's components decide what work it governs, so a decision without components traces only
  the tasks linked to it. Decision latency (how long decisions take) is not on the ledger.
- **Where:** pure `app/services/traceability.py` (facts → verdict, ledger row) +
  `traceability_service.py` (loads the facts; the ledger reads the project's plans, open drift
  and whether the suite is connected once; no stored text can make it fail);
  `tests/test_traceability.py`, `tests/test_feature_reach.py`, `tests/test_c4_review.py` §5.
  The demo links implementing tasks and seeds drift with the
  scan's own keys, so the decisions show each verdict (`tests/test_demo_seed.py`).

---

## H. Progress: burndown
- **UI:** project → Burndown tab → a line chart of remaining vs completed work per week. (v2 §H
  folds burndown into Risk and adds cumulative flow / cycle time / throughput / PR latency — those
  extra charts are **not built**, and burndown stays its own tab for now.)
- **API:** `GET /api/v1/projects/{id}/burndown` · **MCP:** `get_burndown`.
- **Notes:** burndown is driven by task **status history**, recorded on every status change —
  a board move (§C9) for canopy-owned tasks, every sync/webhook/ingest that changes a mirrored
  task's status (§J3), and the changelog backfill (§J5). A task counts as completed when it enters
  a `done`-category status. Without any transitions the chart is flat at the total.

---

## I. Alerts / digest
- **UI:** the old standalone **Alerts** tab is **gone** — alerts now live as the *lagging-indicator*
  section inside the **Risk** tab (§Q). Same content: deadline misses (error), overdue milestones /
  over-allocations / **open blockers** / **`sprint_overrun`** — an open task in an active sprint
  whose computed end falls after the sprint ends (§C11) (warning), unscheduled work (info) —
  and, with `ai.work_queue` on, agent work that needs a person (§AE): **`task_parked`** (error —
  sessions used up their attempts), **`gate_waiting`** (warning past the gate's reminder, error
  past its escalation threshold), **`claim_stale`** (warning — the session hasn't checked in for
  half its lease) and **`claim_overrun`** (warning — held longer than `WORK_CLAIM_OVERRUN_HOURS`).
  With `ai.stage_policy` also on, where the flow is stuck (§AE8): **`work_unclaimed`** (ready for
  a role longer than `WORK_UNCLAIMED_HOURS` — nothing is running that role's sessions),
  **`rework_loop`** (a task has gone back for rework as often as its column allows — one more
  escalates it), **`review_saturated`** (a review/QA/decision column is at its WIP limit while
  work waits upstream), **`merged_ahead_of_stage`** (a PR merged before its review/QA/sign-off
  ran, or past a blocking check of the done column: the alert names the stages that did not run and
  what each unmet check says, never a sign-off that was approved; last 14 days),
  **`moved_past_decision`** (someone who handed off work on a card moved it past a decision column
  nobody had decided, §AE4; last 14 days, while the card is still past it by that move — not one
  moved back and on again by someone else — and nobody has approved it since) and **`rule_stale`** (a rule follows a decision that was superseded or
  deprecated, §AE7). On mirrored projects (§AE9): **`moved_without_clearance`** (a ticket moved in
  its tracker without canopy clearing it) and **`clearance_waiting`** (a cleared move the tracker
  still doesn't show after `WORK_CLEARANCE_HOURS`).
  **Design-doc alerts** (§V8) for the docs that bear on the project: `doc_changed_since_approval`
  and `doc_behind_pin` / `doc_gate_open` (warning), `doc_restricted` (a shared Claude doc made
  private) and `doc_broken` (error) — `entity_type: "doc"`; on the project **Overview** they drill
  to the **Docs** tab.
  **`outcome_check_due`** (warning, `entity_type: "outcome"`): one of the project's own outcomes
  whose check date (§Y1) has come, by the UTC date, while its verdict is neither validated nor
  invalidated; only while outcomes are on (`portfolio.outcomes`), as in the digest (§R5).
- **API:** `GET /api/v1/projects/{id}/alerts` (unchanged) · **MCP:** `list_alerts`.
- **Notes:** delivery to Slack/email is **not built** — alerts are computed and shown/queried; a
  delivery integration is a future hook over this output.

---

## Q. Risk dashboard (Risk tab) — leading indicators

Replaces Alerts as the primary risk surface (v2 §Q). A per-project, opinionated **risk score**
(0–100, higher = riskier) with a drillable breakdown, plus a mitigation log; the lagging Alerts
digest (§I) sits underneath.

### Q1. Risk score & breakdown
- **UI:** project → **Risk** tab → the overall score + level (low/moderate/high/critical) and four
  **families**, each with a score bar and drillable **indicators**:
  - **Schedule** — deadline misses, schedule variance vs baseline (drifted tasks), critical-path
    float consumption, **estimate uncertainty** (count of tasks whose 3-point estimate spread is
    wide — see §C1a; stays inside the schedule weight, no new family).
  - **Capacity** — engineer-week over-allocation (from the capacity grid).
  - **Architecture** — deferred decisions past `decide_by` + decisions stuck in `under_discussion`
    > 14 days (both from §G) **+ the drift score (§N)** as a third indicator.
  - **Quality** — **build failures + open incidents** from §J8 activity events. When a project has
    **no** observability events the family doesn't drop out; it scores an explicit **observability
    coverage** gap and the response carries `confidence: "low"` with a note — so a blind project is
    flagged ("flying blind"), never silently scored as *safer* (the old behaviour excluded the
    family and renormalised). (PR-latency / churn metrics, v2 §J6, would enrich it further.)
- Each indicator carries a 0–100 sub-score and drill-down **details** (the offending tasks /
  decisions / engineer-weeks). Scoring weights/thresholds live in `app/services/risk.py` (pure).
- **API:** `GET /api/v1/projects/{id}/risk` · **MCP:** `get_risk`. The same scorer feeds the
  portfolio card's `risk_score` (§B1).

### Q2. Risk timeline
- **UI:** Risk tab → a sparkline of recent risk **snapshots** next to the score; planners can also
  **Capture snapshot** on demand.
- **API:** `GET /api/v1/projects/{id}/risk/timeline`, `POST /api/v1/projects/{id}/risk/snapshot`.
  Snapshots persist score + level; the trend matters more than any single value.
- **Auto-capture (v2 §Q-R3):** the arq **worker** runs a nightly cron (`capture_risk_snapshots`,
  03:00) that snapshots **every** project, so the trend is real without anyone clicking. The job is
  `run_risk_snapshots` in `app/api/v1/risk.py`.

### Q3. Indicator acknowledgements **[renamed from "Mitigation log"]**
- **UI:** **Risk score** tab → **Acknowledge** any indicator with a note, an owner, and a check-in
  date; open acknowledgements show inline under their indicator and in the **Indicator
  acknowledgements** panel (resolve / reopen / delete).
- **API:** `GET` (embedded in the risk response), `POST/PATCH/DELETE
  /api/v1/projects/{id}/risk/mitigations[/{mid}]` · **MCP:** `log_risk_mitigation`.
- **Note:** an acknowledgement **acknowledges a computed indicator**. It was renamed from
  "Mitigation log" because the RAID register (Q3a) has its own **mitigation** field — two different
  "mitigation" concepts on one screen was the confusion. It is distinct from the **risk register**
  (Q3a), which tracks human-identified qualitative risks.

### Q3a. Risk register (RAID) **[new]**
- A **human-tracked** risk register, kept **separate from the computed risk score** (it does not feed
  the 0–100 score). Each entry hangs off a **task / project / initiative**, graded by **probability ×
  impact** (low/medium/high each → an exposure of 1–9, banded to low/moderate/high/critical), with an
  owner, a **mitigation** (lower the probability), a **contingency** (if it occurs anyway), and a
  target resolution date. Status: open | mitigating | accepted | resolved | occurred (terminal
  statuses stamp `resolved_at`).
- **UI:** its **own "Risk register" sub-view** under the project Governance group (`?tab=raid`),
  separate from the computed Risk score (§Q1) — a ledger, not a dashboard — plus on the
  **initiative** cockpit and in the **task detail panel** (§C1a). List with exposure/status badges +
  add / status / delete. Writes are planner-gated.
- **API:** `GET /api/v1/risks?scope_level=&scope_id=&status=`, `POST /api/v1/risks`,
  `GET/PATCH/DELETE /api/v1/risks/{id}`, `POST /api/v1/risks/{id}/close` · **MCP:** `list_risks`,
  `add_risk`, `update_risk`, `close_risk`.
- **Where it surfaces:** the portfolio card shows a project's **open-risk count** (§B1/B4); an open
  register risk **past its target_resolution_date** appears in the alerts digest (§I) as a
  `risk_overdue` alert (error when high-exposure) — reporting only, the **computed score is
  unchanged**.

### Q4. Not built (v2 §Q)
- Automated **check-in follow-ups** / notifications on mitigations past their date.
- PR-latency / churn **quality** metrics (need GitHub PR-metrics, §J6). *(The nightly risk-snapshot
  schedule is now built — the arq worker captures it; see Q2.)*
- Folding the **risk register** into the computed score (deliberately kept separate for now), and the
  full RAID set (assumptions / issues) — the register is risks-only today.

---

## N. Architecture drift detection (Drift tab)

The central value prop: catch where the code has diverged from the declared architecture. Detection
is **pure** (`app/services/drift.py` + `app/services/code_analysis.py`); the **Drift Sentinel**
subagent (§L7) reads code and reports observations, and the server compares them to the declared
component map + ADRs and maintains the queue.

### N1. Drift score
- A per-project 0–100 score (higher = more drift), derived from the currently **open** drift events
  by kind, shown on the **Drift** tab and on every portfolio card (§B1). Computed by the same scorer
  in both places.
- Signals: **declared-vs-actual dependencies** (unexpected edges in code / declared edges absent
  from code = dead architecture), **unimplemented ADRs** (accepted ADRs whose affected components
  show no activity), and **implicit decisions** (new package / dependency / service / datastore with
  no ADR).
- **Code analysis:** Python imports are parsed with the stdlib `ast` and mapped back to components
  via their code-binding `module_prefix` (`app/services/code_analysis.py`, pure + unit-tested). Other
  languages can plug in later; the edge-mapping is language-agnostic.

### N2. Drift queue & scan
- **UI:** Drift tab → the score + the **drift queue** (open events first, then triaged): each event
  shows its kind, summary, affected components, and suspected cause.
- **API:** `GET /api/v1/projects/{id}/drift` (score + events + **`last_scanned_at`** and
  **`scan_due`**) · `POST /api/v1/projects/{id}/drift/scan`
  (architect-gated) accepts the Sentinel's observations (`actual_edges`, `inactive_component_ids`,
  `implicit_signals`), runs detection (applying learned suppressions), and upserts events — new
  findings open, resolved ones disappear, triaged ones persist. **MCP:** `get_drift`, `scan_drift`.
- **Scan staleness (v2 §N-R1):** every scan is logged (`DriftScan`), so the Drift tab shows
  **last scanned** and a **scan due** badge when code bindings exist but the scan is missing or
  older than ~7 days — prompting a Sentinel re-scan. (The server can't crawl code itself, so the
  loop is: staleness surfaced here → the Drift Sentinel re-scans. A push-webhook that *enqueues* the
  Sentinel is the remaining piece — N4.)

### N3. Reconciliation
- **UI:** Drift tab → per open event (architect): **Accept → ADR** (auto-proposes an ADR for the
  change, linking those of the affected components that are this project's), **Reject → task** (opens a "Revert drift: …" task), or
  **False positive** (records a per-project suppression so the rule won't re-fire). The detector
  "learns" from false positives.
- **API:** `POST /api/v1/projects/{id}/drift/{event_id}/reconcile` (`accepted|rejected|false_positive`)
  · **MCP:** `reconcile_drift`.

### N4. Not built / honest limits
- **No server-side code crawl:** the server doesn't fetch + parse a whole repo itself — the **Drift
  Sentinel** subagent does the reading (via its tools) and posts observations to the scan endpoint.
  So the Drift tab is populated by the Sentinel (or the API/plugin), not by a UI button.
- Only **Python** import analysis is implemented. Per-project **suppression UI** (events are kept as
  `false_positive`); folding drift into **Risk** (§Q1) — both follow-ups.

---

## P. Retrospectives & postmortems (Retros tab)

### P1. Project retrospective
- **UI:** project → **Retros** tab → **New retrospective** (planner) opens a retro whose body is
  **auto-seeded** from project state: completed milestones, schedule variance (tasks ended off
  baseline), open drift (§N), ADR churn (superseded/total), and the **design docs that changed
  after approval** (approved vs current version, §V9). It's editable markdown; engineers
  **comment**; planners can **close** it.
- **Agent work** (with `ai.work_queue` on, once sessions have worked the project): the seed adds
  an **Agent work** section from the last 8 weeks of the project's agent flow (§AE8) — sessions
  finished and agent-worked tasks done (with the share that needed no person but the sign-off),
  the median time people took to decide per gate kind, first-pass acceptance, rework, parked
  tasks, tracker moves made without canopy's clearance (§AE9), cost per task when sessions report
  it, and the gates approved nearly every time — candidates to relax through graduated autonomy
  (§AE6). Team-level numbers only, never per person.
- **Feature lifecycle** (with `planning.lifecycle` on, once the project has features): the seed
  adds a **Feature lifecycle** section, after Agent work and before Schedule variance, from the
  last 8 weeks of the lifecycle's measures (§X3). It gives the features by state; those closed
  and abandoned in the window, by key and title; the days per stage (median / 85th percentile);
  the waits on people; the reopens and the stories sent back; the checks waived or gone on past;
  and the reason when the data are thin. The outcomes' lines end "check by <date>" when one is
  set (§Y1). Retros already written keep their body.
- **Follow-ups:** from a retro, mint a **task** or **propose an ADR** (linked to the retro's
  affected components that are this project's) — turning lessons into tracked work.
- **API:** `GET/POST /api/v1/projects/{id}/retrospectives`, `GET/PATCH
  /api/v1/projects/{id}/retrospectives/{rid}`, `POST .../comments`, `POST .../follow-up`
  (`task|adr`) · **MCP:** `list_retrospectives`, `create_retrospective`, `comment_retrospective`,
  `retrospective_follow_up`. The seeder is pure (`app/services/retro.py`).
- **Roles (§A3a):** create / edit / close / follow-up = planners (admin/architect/eng-manager);
  comment = any non-viewer; read = anyone.

### P2. Incident postmortem
- **UI:** **New postmortem** opens a templated postmortem (timeline / impact / root cause / action
  items) that can record affected components and mint the same follow-ups.
- **Not built (v2 §P2):** **auto-open from an incident webhook** — that needs the CI/observability
  connector (§J8); for now a postmortem is opened manually.

---

## J. Connectors & integrations (Connectors page)

### J0. Work trackers — the pluggable layer **[new]**
Execution works **with or without** a tracker, and Jira is one tracker among several.
- **Three layers:** a `Connector` (credentials, HTTP, OAuth refresh, the demo mock) → a
  **`WorkTracker`** (`app/connectors/tracker.py`: declares `capabilities`, a connection
  `config_schema` and a binding `scope_schema`; only **fetches and normalizes** into
  `app/services/tracker_types.py` and writes item **content** — there is deliberately no status
  write, so canopy cannot transition an item back) → the **sync engine**
  (`app/services/tracker_sync.py`, the only caller: upsert, parents, epic → project, watermarks,
  status history, sprint/cycle mirroring, auto-replan — written once for every tracker). A new
  tracker is one module + `@register_tracker`; no migration, engine or UI change (provider
  columns are VARCHAR).
- **Bindings (`TrackerBinding`):** what a connection feeds — a canopy project (or initiative)
  bound to a scope in the tracker: a whole tracker project (`scope_kind=project`, e.g. a Jira
  project key / board / JQL), one item and its descendants (`subtree` — a tracker link, §J9) or
  a query. A binding owns its watermark, type/field mapping (epic types, estimate field), the
  tracker's **status map** (statuses + categories + order: a mirrored project's columns, §C9.1)
  and the nightly backfill cursor. Only a binding row feeds a project: the pre-binding
  `config.project_id` is no longer read (migrations a9b0c1d2e3f4 + b0c1d2e3f4a5 turned every
  one into a binding and removed it), and creating a tracker connection with it is refused —
  `project_id` goes beside the config (§J1). **Identities (`EngineerIdentity`)** map an
  account in any tracker onto one engineer (matched by account id, then email, then exact name;
  else auto-created).
- **Parents never loop:** a sync (poll, webhook, ingest, file or tracker link) stores no parent
  loop and never fails for one. Where the items' parents would close one (the tracker turned a
  branch upside down, or its own parents loop), one task in it is left without a parent: first
  one this sync carried without that stored parent, else one whose stored parent it did not
  repeat, else one of the tracker's own loop (logged as a warning). The choice is exact only
  when the sync carried the items that changed: a webhook carries one, so after a branch of
  three or more levels is turned over item by item, a link the tracker still holds may be the
  one cut, until that item next changes there.
- **Trackers shipped:**
  - **Jira** (`app/connectors/jira.py`) — everything: JQL reads, project statuses with their
    categories, changelog history, board sprints, webhooks (`/webhooks/jira`), OAuth, content
    writes.
  - **Linear** (`app/connectors/linear.py`) — GraphQL reads of a team's issues (scope
    `team_key`, optionally a `linear_project_id` or `label`), workflow states (their type gives
    the category: triage/backlog/unstarted → todo, started → in progress, completed → done,
    canceled → cancelled), issue history, **cycles → tracker-owned sprints** (the active and
    upcoming ones plus the last three completed), signed webhooks at `/webhooks/linear`
    (`Linear-Signature`, `LINEAR_WEBHOOK_SECRET`), OAuth (`LINEAR_OAUTH_CLIENT_ID/SECRET`) or a
    personal API key, content writes (issue create/update — never a state change). An issue
    with sub-issues (or a label named in the binding's `epic_labels`, default "Epic") is an
    epic. Browse links need the connection's `workspace_url_key`.
  - **Generic** (`app/connectors/generic.py`) — any tracker canopy has no connector for
    (Shortcut, Asana, an in-house tool, a spreadsheet). canopy never calls it (`direct_read:
    false`): items arrive through MCP ingest (`ingest_work_items`), a JSON/CSV file drop, or its
    signed webhook (`/webhooks/generic`, `X-Canopy-Signature: sha256=<hex>`,
    `GENERIC_WEBHOOK_SECRET`, body `{"item": {<an ingest item>}, "scope": {"project_key": "…"},
    "action": "upsert"|"remove"}`). Bindings, the board, switching and history work as for any
    tracker; browse links come from the connection's `item_url_template`
    (`https://…/{key}`).
  Linear and generic are opt-in (`TRACKERS_ENABLED=jira,linear,generic`); the demo mock serves
  a Linear workspace too (an unbound "Linear — example workspace" connection is seeded when
  Linear is enabled).
- **Config:** `TRACKERS_ENABLED` (comma-separated provider keys, default `jira`; empty = native
  only), `TRACKING_DEFAULT_MODE` (`native`, reported for new projects),
  `TRACKER_POLL_MINUTES` (default 10), `<PROVIDER>_WEBHOOK_SECRET`.
- **Discover:** `GET /api/v1/meta/trackers` (**MCP:** `list_trackers`; `get_workspace_context`
  lists the enabled ones and each project's `tracking_mode`) — each registered tracker with its
  label, whether it is `enabled`, its `capabilities`, the JSON Schemas of its connection and scope forms, and
  its webhook path + secret setting; plus `default_tracking_mode`. (Rendering the Connectors form
  and a project Tracking panel from it is Phase 4 — see Known UI gaps.)
- **Contract:** `tests/test_tracker_layer.py` runs the same checks over every registered tracker
  (implements what it declares, no status write, webhook verification fails closed) and pins the
  import boundary (the engine never imports a concrete tracker).

### J1. Add a connection **[updated — tracker catalog + binding]**
- **UI:** `/connectors` → choose a provider — the **enabled work trackers** from
  `GET /meta/trackers` (directly-read ones first; Jira, Linear, Generic tracker…), then GitHub and
  Google Drive — name it, optionally paste an API token, then fill **typed config fields** instead
  of hand-writing JSON — Jira: **Site URL**, **Account email**, **Jira project key**, **Mirror into
  canopy project (optional)** (picking one **binds** that project, §C12); other trackers: fields
  rendered from their `config_schema`; GitHub: **Owner / org**, **Repository**, **canopy
  project**. A tracker row that takes webhooks shows its **webhook URL** and the env var holding
  its secret; **Remove** says whether the connection was deleted or only deactivated, and the
  `project_already_bound` / `connection_in_use` refusals link to the projects' Tracking tabs. The **canopy project** field is a **picker** (choose a project
  by `key — name`; stored as a numeric `project_id`) so nobody has to look up an internal id.
  Switching provider swaps the field set. An **Advanced (extra config as JSON)** disclosure remains
  for uncommon keys — e.g. Jira ticket-creation keys used by §C10 (`story_point_field` like
  `customfield_10016`, `epic_issue_type` default `Epic`, `story_issue_type` default `Story`) or
  `board_id`. Merge rule (pure `frontend/src/lib/connectorFields.ts`, unit-tested): advanced JSON is
  the base, typed fields override same-named keys, empty typed values are dropped.
- **API:** `POST /api/v1/connectors/connections` (token is encrypted at rest) · **MCP:**
  `list_connections`. A **tracker** connection given a canopy `project_id` — **beside** the
  config, `{provider, name, token, config, project_id}` (the project picker sends it so) — also
  **binds** that project to it — mirrored, scope from the config (e.g. `jira_project_key`), type
  and field mapping too (`story_point_field` → `estimate_field`), its existing work kept separate
  — the same as a switch (§C12); `409 project_already_bound` when the project is already
  mirrored (switch its tracking instead), `422` for a `project_id` on GitHub/Drive (only a
  tracker mirrors a project) and for the retired pre-binding shape, `config.project_id` on a
  tracker. GitHub and Drive keep their **canopy project** inside their config.
- **Delete:** `DELETE /api/v1/connectors/connections/{id}` refuses a connection that still feeds
  a project (`409 connection_in_use`, with the `project_ids` — switch them first); one that
  synced refs, past bindings, links, personal credentials, code bindings or documents still name
  is **deactivated** (kept, so that history keeps its meaning); anything else is deleted.
- **Cross-link:** the page notes that connecting **Claude Code itself** (MCP token + plugin) lives on
  **Agent Setup** (§A11), and Agent Setup links back here for **data** connectors — the two
  integration surfaces are now explicitly paired.

### J2. Connect via OAuth (shared service connection)
- **UI:** on a connection row → **Connect** (or **Reconnect**). The browser is redirected to the
  provider's consent screen; after approval the provider redirects back and the connection shows
  **authorized**.
- **API:** `GET /api/v1/connectors/oauth/{connection_id}/authorize` → provider URL (CSRF `state` is a
  signed JWT); provider redirects to `GET /api/v1/connectors/oauth/callback`, which exchanges the
  code, stores encrypted access + refresh tokens, and (for Jira) resolves the cloud id.
- **Scopes:** Jira `read:jira-work write:jira-work read:jira-user offline_access`; Linear
  `read,write`; Google Drive
  `drive.readonly` + `drive.file` (`drive.readonly` is the CASA-restricted one — an **Internal
  Workspace** app avoids Google verification); GitHub `repo read:org`.
- **Setup:** requires registered OAuth apps + `*_OAUTH_CLIENT_ID/SECRET` env vars.

### J2a. Per-user SSO — connect your own account **[new — Phase 2]**
When the admin enables `allow_user_connect` for a provider (§A8), a `Connection` is the
**integration definition** (target config + an *optional* shared service token) and each user can
attach their **own** OAuth credential to it — canopy then reads/writes **as that user**.
- **UI:** `/connectors` shows "per-user SSO available" on eligible connections with a **Connect my
  account** button (and "your account connected" once done).
- **API:** `POST /api/v1/connectors/oauth/{connection_id}/connect-me` (any authenticated user; 403 if
  the provider's `allow_user_connect` is off). The signed `state` carries the user id so the
  (unauthenticated) callback binds the tokens to a **`UserConnection`** (the user's personal
  credential, with **its own watermark**). `GET /connectors/connections` reports `allow_user_connect`
  + `user_connected` per row.
- **Resolution:** background reads (the reconciliation poll) use the shared service token; a
  **user-triggered** read (Sync now) uses the caller's own credential when present (else shared);
  **writes** (push-to-Jira §C10, export-to-Drive §S) use the caller's own credential for attribution,
  falling back to the shared token. A narrow-access user's pull is **non-destructive** — sync is
  upsert-only and each `UserConnection` keeps its own watermark, so it can't remove what the service
  token populated or disturb the service cursor (`app/services/integration_policy.py`).

### J3. Sync from Jira (any tracker)
- **UI:** on a Jira connection → **Sync now** (full sync). Every binding the connection feeds
  (§J0) is pulled through the shared engine: epics→summary tasks and stories→leaf tasks
  (idempotently, via `ExternalRef` — now scoped to the connection, since two sites can share
  ids), the tracker's status map refreshed on the binding, sprints mirrored when the binding
  syncs iterations, and the project **auto-replanned** when new tasks are created. The result
  shows created/updated/skipped.
- **Ownership (assignee → Engineer):** each issue's **assignee** is mapped onto a canopy
  **Engineer** — matched by the tracker identity (`EngineerIdentity`), then by email, then by
  exact name (case-insensitive, which records the identity), else **auto-created** — and set as the task's owner, so synced work
  arrives with clear individual ownership on the Gantt/Board/workspace (§C6a, §M). An issue that is
  **unassigned in Jira leaves a locally-set owner untouched** (local assignment stays usable);
  a set Jira assignee wins over a local one. Synced tasks are **Jira-owned** (`status_owner =
  jira`, key = the Jira key) and their status stays read-only in canopy.
- **Status history on every sync:** when a sync, webhook or ingest changes a task's status it
  appends a `TaskStatusHistory` row (dated by the issue's `updated`, `source = sync`, category
  stamped), so burndown, forecast, aging and delivery metrics have data from the first sync
  without calling the per-issue history endpoint. The changelog backfill (§J5) later replaces
  these approximate rows with the exact transitions.
- **Completion (progress %):** sync mirrors completion from the issue status — a **done** status
  marks the task **100%** complete, and an issue that regresses out of done drops back to 0 (a
  not-yet-done issue keeps any manually-entered partial progress). This keeps the status-derived
  views (board/burndown/forecast/DORA) and the progress %/portfolio rollups agreeing on one
  definition of done, so a Jira-driven project no longer reads as 0% complete with an inflated
  forecast. Shared by the direct sync and the MCP ingest (§J3a). **"Done" is recognized across the
  common completion columns** — `done/closed/resolved/complete(d)/shipped/deployed/released/live/
  merged/accepted` (the name heuristic in `app/services/workflow.py:resolve_category`, used when
  neither the tracker nor the workflow says), so a board that ends in "Shipped" registers as done
  everywhere; the status **category** stamped on the task and on each history row is what every
  view reads.
  Completion is counted **once per task** (last done transition) — a reopened-then-redone task no
  longer double-counts (which had inflated throughput and could drive burndown remaining negative).
- **API:** `POST /api/v1/connectors/connections/{id}/sync` (full) and `.../sync/incremental`
  (every binding of the connection), or one project's binding with
  `POST /api/v1/projects/{id}/tracking/sync` (§C12) · **MCP:** `sync_tracker`,
  `sync_project_tracking`.
- **Background:** an arq worker runs `tracker_incremental_sync` (every enabled tracker canopy
  reads directly) every
  `TRACKER_POLL_MINUTES` as the correctness backstop behind webhooks — one failing connection is
  logged and skipped — and a nightly `tracker_history_backfill` (03:30) that replays the next
  batch of mirrored tasks' changelogs past each binding's cursor (§J5).
- **Note:** the poll, webhooks, and "Sync now" all **stand down** when the provider's read strategy
  is `mcp`/`file` (§A8) — the data then arrives via ingest (§J3a) or a file drop (Phase 4).

### J3a. MCP-orchestrated ingest — Claude pushes data in **[new — Phase 3]**
When a provider's reads (or writes) are **MCP-managed** (admin set them to `mcp`, §A8), canopy
doesn't call the provider API. Instead **Claude** reads the external system with its own connectors
and pushes **normalized** data into canopy idempotently — the MCP twin of the direct sync. Every
ingest upserts via `ExternalRef` (never deletes), maps into the project the connection is bound to,
and (issues) replans on new tasks; ingest does **not** advance the connection watermark.
- **Issues → tasks (any tracker):** `POST /api/v1/connectors/connections/{id}/ingest/issues`
  (`{issues:[{external_id, external_key, summary, status, status_category?, issue_type?,
  kind? (epic|item|subitem), parent_external_id, updated, assignee_account_id?,
  assignee_name?, assignee_email?, estimate?, url?}], project_id?}`) · **MCP:**
  `ingest_work_items`. The connection must be a work tracker (else `400`); items land in its
  binding's target — pass `project_id` when it feeds several, and a connection bound to nothing
  is refused (both `400`). Epics→summary;
  re-ingest updates, never duplicates; assignees map to Engineers exactly like the direct sync
  (§J3 — the same engine). This is also how a tracker canopy can't read itself
  (`direct_read: false`) is kept in sync.
- **PRs → cache:** `POST .../ingest/pull-requests` · **MCP:** `ingest_github_pull_requests`. An
  item may also carry what the source knows of its review / check / merge state (`draft`,
  `merged`, `merged_at`, `merged_by`, `head_sha`, `additions` / `deletions` / `changed_files`,
  `review_decision`, `approved_by`, `checks_state` — §J6); omitted fields keep the cached value.
- **Draft push write-back (writes=`mcp`):** when finalising can't write to the tracker by policy,
  Claude creates the items itself then `POST /api/v1/draft-plans/{id}/record-push`
  (`{results:[{draft_task_id, provider?, external_id, external_key}]}` — `provider` defaults to
  the tracker the project is bound to, and must name a work tracker; an item canopy already mirrors
  as another project's task is refused, `400`) stamps each task and flips
  the plan to `synced` (idempotent) · **MCP:** `record_draft_push`.
- **Auth:** ingest + record-push are **planner-gated but not human-only** — internal, idempotent
  two-way-door writes, so a scheduled Claude job using an **agent-scope token** (§A6) may call them
  (the external read/write happens through Claude's own connectors, outside canopy's agency gate).
- **Scheduling:** lives on the architect's Claude account (`/loop` or a scheduled task); canopy
  doesn't drive it. Runbook: skill **`mcp-ingest`**. Logic: `app/services/ingest.py` (shares the
  task-upsert core with the Jira sync so the two paths can't drift).

### J3b. File-drop ingest — import a JSON/CSV export **[new — Phase 4]**
A second *transport* for the same ingest (§J3a): drop an export file and canopy parses + loads it
idempotently. The entity type is inferred from the connection's provider (a work tracker →
items, GitHub→PRs); invalid rows are reported and skipped (a bad row never aborts the file). Two ways in:
- **Upload:** `/connectors` → **Import file** on a tracker/GitHub connection (or
  `POST /api/v1/connectors/connections/{id}/ingest/file`, multipart; planner-gated, agent-allowed).
  Accepts **JSON** (an array of `IngestIssue`/`IngestPullRequest` objects) or **CSV** (header row =
  field names). Returns `{provider, created, updated, skipped, parsed, errors}`.
- **Watched shared storage:** an arq cron (`poll_file_drops`) ingests files dropped into a
  configured backend — **local** directory or **S3** bucket (`[s3]` extra) by deployment, *not*
  Drive. Layout `<root>/<connection_id>/*.{json,csv}`; each file is moved to `processed/` (or
  `failed/` + an `.error` note) so the poll is idempotent without a tracking table. Disabled when
  no backend is configured. Config: `FILE_DROP_BACKEND` (`local`|`s3`), `FILE_DROP_LOCAL_DIR` /
  `FILE_DROP_S3_BUCKET` / `FILE_DROP_S3_PREFIX`, `FILE_DROP_POLL_MINUTES`.
- Logic: `app/services/file_ingest.py` (parser) + `app/services/file_drop.py` (storage backends +
  poll), reusing the §J3a idempotent ingest.

### J4. Receive provider webhooks (live updates)
- **Flow:** GitHub POSTs to `/webhooks/github`; Jira — like any tracker with the `webhooks`
  capability — to **`/webhooks/{provider}`** (`/webhooks/jira`) (verified by the tracker's own
  scheme, e.g. an HMAC header; `404` for an unknown, disabled or webhook-less provider). The
  receiver verifies the signature over the raw body **before** parsing, matches the event to
  the connections whose **bindings** it belongs to (the tracker's scope hint — for Jira the
  issue's project key — against each binding's scope), and enqueues an arq job (never processes
  inline). Tracker item events upsert the task; GitHub `pull_request` events upsert the PR cache
  (and link it to a task by key, §J6).
- **Trackers:** Linear signs with `Linear-Signature` (hex HMAC-SHA256 of the body) and is
  routed by the issue's team key; the generic tracker signs with `X-Canopy-Signature:
  sha256=<hex>` and is routed by the `scope` it sends (§J0).
- **Setup:** `JIRA_WEBHOOK_SECRET` / `GITHUB_WEBHOOK_SECRET` / `<PROVIDER>_WEBHOOK_SECRET` (e.g.
  `LINEAR_WEBHOOK_SECRET`, `GENERIC_WEBHOOK_SECRET`) — **required**: intake fails closed, so an endpoint answers `403` to
  every request until its secret is set, and `401` to a missing or forged signature. Intake
  ACKs-but-ignores when `integrations.webhooks` is off or the provider's reads are MCP/file.

### J5. Jira sprints & status history
- **API:** `GET /api/v1/connectors/jira/{id}/boards`, `.../sprints?board_id=`, and
  `POST /api/v1/connectors/jira/{id}/history?issue_key=` (pulls the issue changelog into
  `TaskStatusHistory` through the sync engine's per-task backfill, over the binding that feeds the
  issue's task; `source = backfill`, categories stamped; it **replaces** the approximate `sync`
  rows recorded for that task and keeps rows canopy recorded itself; `{added: 0}` when no synced
  task carries that key or no binding of the connection feeds it).
- **Automatic:** a sync backfills the first 50 tasks it creates; the nightly
  `tracker_history_backfill` job tops up the rest in batches (a cursor per binding, wrapping
  round once every task was seen) for every tracker with the `status_history` capability.

### J6. Read GitHub / Google Drive content
- **API:** `GET /api/v1/connectors/github/{id}/file?path=`, `.../github/{id}/pulls`,
  `.../github/cached-prs`; `GET /api/v1/connectors/gdrive/{id}/docs`, `.../gdrive/{id}/docs/{file_id}`
  · **MCP:** `read_repo_file`, `list_open_prs`, `read_design_doc`.
- **Review and check state:** the cache also keeps what stage checks and gates need
  ([`AGENT_EXECUTION.md`](./AGENT_EXECUTION.md) §11.3): `draft`, `merged` / `merged_at` /
  `merged_by`, the head branch and **`head_sha`**, size (`additions` / `deletions` /
  `changed_files`), the **latest review per reviewer** and from it `approved_by` (approvals of the
  *current head* — a stale approval doesn't count) and `review_decision` (`changes_requested`
  while any reviewer's latest review requests changes, else `approved` / `review_required`), and
  every check seen at the head rolled up as `checks_state` (`failing` / `pending` / `passing`; a
  neutral or skipped check is neither). Fed by the `pull_request`, `pull_request_review`,
  `check_suite`, `check_run` and `status` webhooks (pure roll-ups in `app/services/pr_signals.py`)
  and by MCP / file ingest; a new head resets the checks. Nothing here moves a task's status —
  except for **delegated** work (§AE): a GitHub approval from someone the gate does not exclude
  (§AE4), or the merge (by anyone), may satisfy a gate that accepts that evidence, and a PR
  merged while its delegated, canopy-owned task is still upstream moves the task to done (a
  `merged_ahead_of_stage` event records the stages it skipped and the done column's unmet
  checks).
- **PR↔task link:** a cached `PullRequest` carries an optional `task_id` (the task it
  implements), set on ingest/webhook from the first issue key in its **title or head branch**
  (e.g. `feat/shop-12-checkout` → `SHOP-12`): a native canopy key (`Task.key`) or the key of any
  tracker item canopy mirrors; a PR already tied to a task keeps it. It surfaces the PR in that
  task's detail panel (§C1a) via `GET /api/v1/tasks/{id}/links`. MCP/file PR ingest takes an
  optional `branch`.
- **Drive uploads (write):** the Drive connector also has `upload_file` (multipart) used by export
  snapshots (§S) to store a generated PDF/CSV in Drive — the one place canopy writes to Drive.
- **Not built (v2 §J6):** PR **review metrics** (time-to-review, churn, test status) and commit
  attribution to components — these would feed a PR-latency quality-risk indicator (the quality
  family is currently fed by §J8 build failures / incidents instead).

### J8. CI / observability events **[new — minimal viable]**
- A generic event substrate: `kind` ∈ `deploy | build_failure | incident_open | incident_close`,
  optionally tagged to a component. Events appear in the **Activity** feed (§B3) and feed the
  **quality-risk** family (§Q1); an `incident_open` **auto-opens a postmortem** (§P2).
- **Webhook:** `POST /webhooks/events` (HMAC via `EVENTS_WEBHOOK_SECRET`, required — `403` until
  set; recorded inline — it's a light write). **API/UI:** `GET /api/v1/projects/{id}/activity` (feed) and
  `POST /api/v1/projects/{id}/activity` (planner-gated manual ingest, used by the Activity tab and
  the plugin) · **MCP:** `get_activity`, `record_activity` (a refusal comes back as `{ok:
  false, status_code, error, what_to_do}`). Datadog / Sentry / GitHub Actions can be
  layered on this substrate.
- **When it happened** (the M4 trials' finding 4, `docs/LEARNING_SUITE.md` §16.17): the API,
  the webhook and `record_activity` take an optional **`occurred_at`** — an ISO 8601 date and
  time (an offset is converted to UTC, none is read as UTC; stored as naive UTC on
  `ActivityEvent.occurred_at`). Absent, the event happened at the call (`created_at`). Not a date
  and time (a date alone included), before 1970, or more than 5 minutes ahead answers `422
  {code: "invalid_occurred_at", message, field: "occurred_at"}` before anything is saved. Every
  reader of an event's time goes through one helper (`services.activity.event_time` /
  `event_time_column`: `occurred_at`, else `created_at`): the feed's order (newest happened
  first), a feature's `deployed` release check (§FL) and DORA's window, deploy frequency and
  recovery time (§X). The feed shows the day it happened, with when it was recorded on hover.
- **Known UI gap:** the Activity tab's record form takes no time (a person recording a deploy
  after the fact uses the API or a session's `record_activity`).

### J9. Link tracker items (Jira tickets) to a project / initiative **[updated]**
- **What:** instead of mirroring a whole Jira project (§J3), the architect links one or more
  **specific** Jira tickets (initiative / epic / story) to a canopy **Project** or **Initiative**.
  canopy reads the linked ticket **plus its full descendant subtree** (BFS over Jira `parent`
  links) and maps it idempotently (via `ExternalRef`):
  - **target = project:** every issue becomes a Task in that project (epics → summary tasks,
    stories → leaf tasks, parented within the project). Auto-replans the project when tasks are
    created.
  - **target = initiative:** each descendant **epic becomes a Project** under the initiative and
    its stories become tasks in that project (Jira initiative→epic→story mirrored onto canopy
    initiative→project→task). Existing projects/tasks are re-used (idempotent); the initiative-level
    anchor ticket is associated by the link, not turned into a task.
  Status stays **Jira-owned** (never written back). Re-linking the same ticket is an update, not a
  duplicate. Each Jira issue maps to a single canopy entity regardless of how many links reference it.
- **UI:** the project's **Integrations → Tracker links** tab (§B3) and a **Linked tracker items**
  panel on the initiative cockpit (§R3): enter an item key + (if more than one) pick the tracker
  connection (trackers that can be read directly with a hierarchy) → **Link**; each link row has
  **Resync** / **Unlink** (writes are planner-gated; unlink keeps the already-mapped canopy
  entities). Shows projects/tasks created/updated/skipped per run. Uses `/tracker-links`.
- **API (any tracker with `hierarchy` + `direct_read`):** `POST /api/v1/tracker-links`
  (`connection_id`, `root_key`, `target_type` ∈ `project|initiative`, `target_id`) → maps the
  subtree and returns a `TrackerLinkSyncResult` (the link: `provider`, `root_key`, `root_type`,
  browse `url`, …); `GET /api/v1/tracker-links?target_type=&target_id=` (list),
  `POST /api/v1/tracker-links/{id}/resync`, `DELETE /api/v1/tracker-links/{id}` (deactivates the
  link — what it mapped stays). A link is a subtree `TrackerBinding` (§J0); writes are
  planner-gated and ownership-scoped (§R6). A non-tracker connection is `400`.
- **MCP:** `link_tracker_item`, `list_tracker_links`, `resync_tracker_link`,
  `unlink_tracker_item` (skill: `syncing-trackers`).
- **Limits:** linking a bare story directly to an *initiative* (no epic in its subtree) maps nothing
  and is reported in the result — link stories to a *project*, or link an epic/initiative-level
  ticket to an initiative. Traversal follows Jira `parent` links (the same hierarchy field §J3 uses),
  not classic "Epic Link"; ancestors are mapped only if you link them too.

### J7. PagerDuty / on-call **[not built]**
- Deferred: an optional connector to pull on-call schedules into capacity (v2 §J7). Needs the
  external PagerDuty integration; the interrupt-budget/on-call capacity model (§F2/§F4) is also not
  built, so there's nothing to feed yet.

---

## K. Real-time live refresh
- **Flow:** while logged in, the frontend opens a Server-Sent Events stream
  (`GET /api/v1/events/stream?token=`). Actions publish small change events (replan, baseline,
  board moves, proposals, sprints, tracking, agent work — `work` events for claims, gates and
  hand-offs); the client invalidates its caches so views refresh without a manual reload.
- **Across processes (`EVENTS_BACKEND`):** `memory` (the default for a bare `uvicorn`) delivers
  within one process; `redis` (what the compose files set) also publishes each event on the Redis
  channel `canopy:events`, and every API process listens and fans the other processes' events
  out to its own streams — so changes made by the **arq worker** (tracker syncs, webhook
  processing, the claim reaper) and by other API processes reach open pages at once. A Redis
  outage degrades to in-process delivery (logged) and never fails the action. The Decisions
  inbox, the Agents view and the Reviews badge also refetch every 30 seconds as a backstop.

---

## S. Export snapshots (PDF / CSV, viewable outside canopy) **[new]**

A point-in-time **snapshot** of a project, initiative, or portfolio as a portable file — so the
architect can store or share it where canopy isn't running. Two formats: **PDF** (the full visual
snapshot: headline stats, a vector **Gantt**, and data tables) and **CSV** (the headline tabular
dataset for that scope). Delivered two ways: **download** in the UI, or **save to a connected
Google Drive**. Snapshots reuse the same aggregation as the live views (`summarize_project`, the
initiative / portfolio rollups), so the numbers match what's on screen.

### S1. Download a snapshot
- **UI:** an **Export ▾** menu in the project header (§B3), the initiative cockpit (§R3), and the
  portfolio page (§B1) → **PDF** / **CSV** download. Open to any authenticated user (it's a read).
- **API:** `GET /api/v1/projects/{id}/export?fmt=pdf|csv`,
  `GET /api/v1/initiatives/{id}/export?fmt=`, `GET /api/v1/portfolio/export?fmt=` — returns the file
  with a `Content-Disposition` attachment. Rendering is `app/services/export_pdf.py` (reportlab —
  pure Python, no headless browser, CI-safe) + `app/services/export_csv.py`; the snapshot data is
  assembled in `app/api/v1/exports.py`. Project and initiative snapshots add a **Design docs**
  table — title, kind, review status, version ("r12 approved, now r14"), where it lives and the
  link; personal and archived docs are left out; in CSV it is a trailing section after a blank
  row (§V9).

### S2. Save a snapshot to Google Drive
- **UI:** the same Export menu → **Save to Google Drive** (pick a connection when more than one is
  authorized; shows the resulting Drive link).
- **API:** `POST /api/v1/projects/{id}/export/to-drive` (plus the `initiatives/{id}` and
  `/portfolio` variants) with `{connection_id, fmt}` → uploads the rendered file via the Drive
  connector's new `upload_file` (multipart) and returns `{file_id, name, link}`. An optional
  `folder_id` in the Drive connection config targets a folder.

### S3. What a snapshot contains / limits
- **PDF (project):** summary stats (tasks / completed / critical / end / risk / drift), a vector
  **Gantt** (critical bars red, % progress shaded, milestones marked; the chart is capped to ~26
  scheduled tasks — the full set is in the table), and tables for tasks, milestones, and decisions.
- **PDF (initiative / portfolio):** rollup stats + the sub-project / project table.
- **CSV:** the headline table per scope — a project's **tasks**, or the initiative / portfolio
  **rollup** (one row per project).
- **Not built:** capacity / burndown charts in the PDF, JSON / HTML formats, multi-table CSV
  bundles, and scheduled/automatic exports (snapshots are on-demand). No MCP tool — UI + API only.

---

## T. Scenario simulation (initiative what-if) **[new]**

A durable, named **what-if branch of an initiative**: change team composition, per-engineer
availability, milestones, deadlines, and scope (add/remove/resize tasks + dependencies), then
regenerate **every** analysis view and compare to the live plan before committing. Conceptually
the draft-plan pattern (§C10) raised to the whole initiative, and the only multi-dimensional
what-if (the Gantt's §C5 covers task durations only).

### T1. Create a scenario (snapshot)
- **UI:** initiative cockpit (`/initiatives/:id`) → **Scenarios** → "New scenario". Opens the
  scenario workspace at `/initiatives/:id/scenarios/:scenarioId`.
- **API:** `GET/POST /api/v1/initiatives/{id}/scenarios`, `GET/PATCH/DELETE /api/v1/scenarios/{id}`.
  Creating one **snapshots** the initiative's tasks, dependencies, milestones, allocations,
  availability, and per-project scheduling knobs into editable scenario tables (live data is
  untouched). `base_captured_at` records the snapshot moment. Status: draft | ready | applied |
  archived. Deleting a scenario removes it and its copies; live data is untouched. · **MCP:**
  `list_scenarios`, `create_scenario`, `get_scenario`.

### T2. Edit the scenario (team / availability / milestones / deadlines / scope)
- **UI:** the workspace **Edit** tab — sub-panels for team & availability, milestones & deadlines,
  scope (tasks + dependencies), and per-project knobs (start/target/skip-weekends).
- **API (all planner-gated, scenario must be draft/ready):**
  `POST /api/v1/scenarios/{id}/tasks` + `PATCH/DELETE /api/v1/scenario-tasks/{tid}`, and the same
  shape for `dependencies`, `milestones`, `allocations`, `availability`; plus
  `PATCH /api/v1/scenarios/{id}/projects/{project_id}` for project knobs. Deleting a cloned row
  tombstones it (apply then deletes the live row); deleting an added row hard-deletes it, with the
  scenario dependencies that name it. Removing a task moves its subtasks up to its parent, as
  deleting a live task does.
- **A scenario row names only what is the scenario's.** A task's parent is a task of this
  scenario that is not the task itself or under it (`422 invalid_parent`); a dependency's two
  ends and an allocation's task are tasks of this scenario, not removed ones, and the project of
  an added task, milestone or allocation is one of the initiative's (`422 not_in_scenario`); an
  engineer (assignee, allocation, time off) exists (`422 unknown_engineer`). Nothing is written.
  An edit may clear a value that can be empty by sending null; a null for one a row must have
  (a title, a name, a status, an engineer, a duration, a percentage, a time off's dates, …) is
  `422 null_not_allowed`, on the scenario's own edit too.
  Rows stored before these checks read the same in every view as apply writes them: a parent
  that is not the scenario's is none, a parent loop is cut at one task, and a dependency or an
  allocation's task that is not the scenario's is left out. So is an added task, milestone or
  allocation whose project is not one of the initiative's (stored so, or its project has moved
  out since), which no view or compare counts and apply never creates; a copied allocation
  stored as moved to such a project keeps the live allocation's project.
- **A live row deleted outside the scenario** (a task, dependency, milestone, allocation or time
  off: its own delete, a project's or an engineer's delete, or another scenario's apply) marks
  every scenario copy of it removed: no view shows it, compare does not count it and **apply never
  creates it again**, even a copy the scenario had edited (an engineer's time or work handed to
  somebody else goes with the row it was copied from).
  Scenarios captured before canopy did this are repaired once by the upgrade: a never-applied
  scenario's copy of a row that had already been deleted is marked removed. Where nothing
  copied after it is left to prove it was a copy, it still reads as added in the scenario:
  re-create such a scenario before applying it.
  · **MCP:** `add_scenario_task`, `update_scenario_task`, `remove_scenario_task`,
  `add_scenario_dependency`, `set_scenario_availability`, `set_scenario_allocation`.

### T3. Regenerate all views over the scenario
- **UI:** the workspace mirrors the project cockpit's **two-level nav** (§B3, pure model in
  `lib/scenarioNav.ts`): a **Compare** entry (§T4, the default landing) plus **Schedule** (Gantt ·
  Dependencies · Critical path), **Execution** (Board · Capacity · Burndown), **Outlook** (Forecast ·
  Alerts), and **Edit** (§T2), reusing the same view components against scenario data. The active
  view is deep-linkable via `?tab=<view>`. Cross-project critical path + capacity are
  initiative-wide; the per-project projections (Gantt / Dependencies / Board / Burndown / Alerts)
  take a project picker.
- **API:** `GET /api/v1/scenarios/{id}/{gantt|capacity|board|burndown|forecast|alerts}`
  (`?project_id=` where relevant) and `GET /api/v1/scenarios/{id}/critical-path`. Each returns the
  **same schema as the live endpoint**, recomputed over the snapshot — never persisted. Cloned
  tasks pin at their live start (so an unedited scenario reproduces live); added tasks have no
  history (they count as remaining for forecast/burndown). · **MCP:** `scenario_critical_path`,
  `scenario_capacity`.

### T4. Compare to live
- **UI:** a persistent "Compare to live" panel — counts added/removed/changed, project-end delta,
  and critical-path working-day delta.
- **API:** `GET /api/v1/scenarios/{id}/compare` → the diff (by `live_*_id`/`removed` provenance) +
  any **staleness conflicts**. · **MCP:** `compare_scenario` (the key read before applying).

### T5. Apply (commit to canopy's planning layer)
- **UI:** "Apply scenario" (planner only) → a **pre-flight confirm** that states the change up front,
  leading with the destructive part: "create N, update M, **DELETE K live task(s)/dependency(ies)**;
  affected projects are re-planned; can't be undone" (from the compare diff counts). On a staleness
  conflict, offer force-apply (same confirm). Item-level Added/Removed/Changed lists are a follow-up
  (the `/compare` payload returns counts, not item names, today).
- **API:** `POST /api/v1/scenarios/{id}/apply` (`{force}`). In one transaction: create/update/
  delete the live tasks/dependencies/milestones/allocations/availability (remapping new scenario
  task ids), then replan each affected project, then flip status to `applied`. Returns
  created/updated/deleted + replanned projects. **409** with the conflict list when a live task
  was added since the snapshot and `force` is false (a row deleted since the snapshot is dropped
  from the scenario instead, §T2). · **MCP:** `apply_scenario`.
- **Source-of-truth boundary:** apply writes **canopy planning rows only — never Jira** (Jira
  stays the owner of tickets/status; use the draft-plan flow §C10 for plan→Jira). Replans publish
  live-refresh events (§K).

### T6. Not built (deliberate limits)
- **No resource-leveling / capacity-constrained scheduling:** availability informs the
  capacity/over-allocation views, **not** CPM dates.
- **No scenario → Jira**, **no scenario-vs-scenario diff/branch/merge**, and **no concurrent-edit
  locks** beyond the snapshot watermark conflict check. **Resync** (re-snapshotting after live
  drift) is API-pending.

---

## V. Document graph & coverage (link, don't store) **[new]**

Canopy is a document **graph**, not a document store. PRDs, Figma designs, tech-design docs,
architecture docs, release notes, and QA plans live where they already are (most often
attached to a **Jira epic**, plus Confluence/Drive/Figma URLs); canopy holds typed **links**
to them, deduplicated and attached to the right entity, so the same docs are discoverable for
everyone in context. It never copies the bytes (Source-of-truth boundaries hold). The
`DocReference` model (`app/models/doc.py`) is polymorphic by scope (project / initiative /
task, mirroring the risk register) with a `kind` (prd | design | tech_design | architecture |
release | qa | runbook | other), a `source` (jira_epic | manual | repo | drive), and a
`link_health` (unchecked | ok | stale | broken — checking is a follow-up).

### V1. List / add / manage references + coverage
- **API:** `GET /api/v1/docs?scope_level=&scope_id=&kind=` (open read; docs filed there or
  linked there, §V5), `POST /api/v1/docs` (planner on the scope, or a contributor on a project —
  §V7; validates the scope exists, no FK; dedupes into a link, §V5), `PATCH/DELETE
  /api/v1/docs/{id}` (the doc's writers, §V7),
  `GET /api/v1/docs/coverage?scope_level=&scope_id=` (which **expected** kinds — prd / design /
  tech_design / architecture — are present vs **missing**, rolled up so a project includes its
  tasks and an initiative includes its projects + their tasks; absence of a doc is a signal,
  not neutral) · **MCP:** `list_doc_references`, `add_doc_reference`, `get_doc_coverage`.

### V2. AI-driven epic→doc field mapping (one-time setup)
- Teaches canopy which Jira epic field holds which kind of doc, with the AI doing the work.
  Stored on the **Jira connection's config** (`doc_field_mappings`, same JSON home as
  `story_point_field`) — `{mappings: [{jira_field, field_name, doc_kind}],
  parse_description_links, parse_remote_links}`.
- **Flow (skill `mapping-epic-docs`):** `sample_epic_doc_fields` returns a sample of epics' URL-
  bearing fields (joined to Jira's field-name registry), description links, and remote links →
  Claude infers a field→kind mapping from field names + URL domains and **asks the admin to
  confirm** → `set_epic_doc_field_mapping` saves it.
- **API:** `GET /api/v1/connectors/jira/{id}/doc-fields/sample?limit=` (read),
  `GET/POST /api/v1/connectors/jira/{id}/doc-field-mapping` (read / planner-set) · **MCP:**
  `sample_epic_doc_fields`, `get_epic_doc_field_mapping`, `set_epic_doc_field_mapping`.

### V3. Harvest docs from epics
- **API:** `POST /api/v1/connectors/jira/{id}/harvest-docs` (planner) — fetches every synced
  epic, extracts URLs per the mapping (custom fields + optional description links + optional
  Jira remote links), and attaches a `DocReference` to whatever canopy entity the epic maps to
  (a **summary task** for a whole-project sync §J3, a **project** for an initiative-linked epic
  §J9, via `ExternalRef`). Idempotent (dedup per scope+url in the service); re-running updates,
  never duplicates. Returns created/updated/skipped/epics_scanned · **MCP:** `harvest_epic_docs`.
- Logic is pure-where-possible in `app/services/doc_graph.py` (URL/ADF extraction, mapping
  application, coverage roll-up — unit-tested); the Jira connector adds `list_fields`,
  `fetch_epics`, and `fetch_remote_links`.

### V4. Not built (deliberate limits)
- **UI:** a **Docs** tab on the project cockpit and a **Documents** panel on the initiative cockpit
  list docs grouped by kind with coverage badges, filters and an add form (§V5); the AI-driven
  epic *setup* / harvest stays conversational. Built.
- **No Jira attachments** harvest (only fields + remote/description links), and **no write-back**
  of canopy-added links onto the Jira epic (canopy-local for now).
- **AI doc *generation*** (drafting a tech-design from the PRD + ADRs, syncing the architecture
  doc to reality via drift) is a separate future slice, not part of this flow.

### V5. Design docs: register, identity, the open kind catalog **[new]**
A **design doc** is any document the work runs on — most often made in **Claude**: a Claude Doc,
or a published artifact (a markdown page, an image page, static HTML with interactive
illustrations, a prototype) — or a Drive / Figma / Confluence / repo doc. `DocReference` is one
row per *document*, however many places use it:
- **Identity.** `app/services/doc_urls.py` (pure) classifies a link by its **exact host**:
  `provider` (claude | gdrive | github | figma | confluence | jira | web), the provider's
  `external_id` (a claude.ai artifact id from `/artifact/[<title>-]<id>`, `/code/artifact/<uuid>`,
  `/public/artifacts/<uuid>`, `preview.claude.ai`; a Drive file id; a repo path…), a `format`
  hint, and a canonical link (a Claude title slug dropped, an `#anchor` kept). Registration
  dedupes on provider + id, else the link — a second registration returns the existing record
  and the new scope gets a **link**, never a copy. Registration accepts https only.
- **What canopy stores:** link, title, kind, `format` (document | page | prototype | diagram |
  image | deck | canvas | sheet — an open slug), `current_version` (the source's version label),
  a ≤2,000-character plain-text `summary`, `visibility`, `review_status` (NULL = an untracked
  plain link; `draft` once tracked), `supersedes_id`, who registered it. **Never the content** —
  a session may send a SHA-256 of the exported text (the MCP server hashes it locally) into the
  version log (`DocRevision`).
- **Kinds are data, not schema.** `kind` is an open slug (`Threat Model` → `threat_model`); the
  workspace **kind catalog** (`DocKindDef`, seeded with prd, design, tech_design, architecture, rfc,
  research, qa, release, runbook, other — and, with the feature lifecycle (§FL), review,
  validation_report, feature_record, rulebook — a learning-suite rulebook from before suite
  0.29 — and knowledge, the suite's knowledge sheet, §LS5b) gives each kind a label, a **lifecycle
  stage** (frame | define | design | decide | plan | build | verify | release | learn | other) and
  an **expected** flag. `qa` sits at `verify` on a new install (an existing one keeps its stage).
  The lifecycle's kinds are not expected of a project: a feature's verify and learn checks ask each
  feature for its validation report and its feature record. An unknown kind joins under stage
  `other`; planners relabel/re-stage it; admins **merge** one kind into another. Coverage and
  filters read the stage, never the name.
- **Coverage** (`GET /docs/coverage`) now counts docs *linked* to the scope as well as filed
  there, ignores superseded / archived / personal docs, takes expected kinds from the catalog,
  and adds each expected kind's best state (approved | in_review | draft | linked | missing) and
  counts by stage.
- **Migration** (`0b1c2d3e4f5a`): `kind`/`source` became VARCHAR (open kinds; sources `agent`,
  `claude_sync`); existing links were classified; rows pointing at the same document were
  **merged** into one doc with links (survivor = the broadest home; proposal items re-pointed);
  each ADR `rfc_url` and spec `source_url` became a doc + a **basis** link (the fields stay,
  read-only aliases for one release).
- **API:** `POST /api/v1/docs/register` (201 created / 200 existing; `{doc, created}`) ·
  `GET /api/v1/docs` (filters: `scope_level`+`scope_id` = filed there **or** linked there,
  `entity_type`+`entity_id`, `kind`, `stage`, `provider`, `review_status` incl. `untracked`,
  `personal`) · `GET/PATCH/DELETE /api/v1/docs/{id}` · `POST /api/v1/docs` (the legacy add-link
  form: a plain link, deduped into a link) · `GET /api/v1/docs/kinds` · `PUT
  /api/v1/docs/kinds/{key}` (a planner's role; the **Kinds** button shows to no one else, and a
  refused change says so above the table) · `POST /api/v1/docs/kinds/{key}/merge` (admin). All gated
  by `governance.docs`; SSE `docs` events refresh the views.
- **MCP:** `register_design_doc` (hashes optional `content` locally), `get_design_doc`,
  `list_design_docs`, `list_doc_kinds`; `add_doc_reference` / `list_doc_references` stay one
  release as aliases. **Skill:** `tracking-design-docs`.
- **UI:** the **Docs** tab — filters (status, where it lives, stage), per-doc badges (provider ·
  format · status · version, "via Claude", "not shared", "limited audience"), expandable summary
  + "linked to" chips, an **Add doc** form that classifies the link as you type, offers the
  catalog's kinds with free entry and asks who can open a Claude doc, and a **Kinds** panel
  (planners: label / stage / expected; admins: merge).

### V6. Personal and shared docs (the sharing rule) **[new]**
- **Personal** (`private_to_user_id`): anyone — viewers included — can track a doc for their own
  use; no sharing needed; it may have no home and links only to the owner's **own tasks**
  (reference). It is invisible to everyone else — planners, admins, and an admin impersonating
  its owner (one visibility filter, `design_docs.visible_clause`).
- **Shared:** filed under a home (project / initiative / task) and visible to everyone. **A Claude
  doc must be shared in Claude** (`visibility` users | org | public): registering it as shared,
  promoting it, linking it, staging it in a proposal (`doc_reference.create` now takes
  `visibility`) return **409 `doc_not_shared`** while it is `owner` or `unknown` (a shared
  record of the same artifact someone already made counts). A doc shared with named people
  shows a **limited audience** chip. Other providers keep today's behaviour.
- **Promote:** `POST /api/v1/docs/{id}/promote` `{scope_level, scope_id, visibility?}` — the
  owner files a personal doc under a home once it is shared; if the same document is already
  shared, the personal record folds into it (links moved).
- **UI:** **My docs** on `/me` (track a doc privately; "share with the team" → pick a project +
  who can open it). **MCP:** `register_design_doc(personal=True)`, `promote_design_doc`.

### V7. Links to the work a doc serves **[new]**
- `DocLink` (doc ↔ project | initiative | task | decision | spec | milestone | outcome | risk |
  retro | component | feature, §FL6) with a **relation**: `basis` (the entity was derived from /
  decided on the doc — pins `pinned_version` = the doc's current version), `gate` (should not
  complete until the doc is approved — advisory), `reference` (context). Idempotent per doc +
  entity.
- **Who may write:** whoever may plan the doc's home (ownership rules, §R6, a project's owner
  included; 403 `not_initiative_lead`), and they approve it (`GET /docs/{id}` says `can_approve`); a **contributor** for a doc they registered under a project or their
  own task, linking it to **their own tasks** only; a link's **target** must be work the caller
  may edit — so one PRD can serve two projects without either team editing the other's plan.
  Viewers track personal docs only.
- Deleting a task / project / initiative / spec / milestone / outcome / risk drops the links to
  it; a doc **homed** there moves to another place it is linked to (or goes, with its links and
  versions) — `design_docs.release_docs_homed_at`, used by `app/services/cascade.py`.
- **API:** `POST /api/v1/docs/{id}/links` · `PATCH/DELETE /api/v1/docs/links/{id}` ·
  `GET /api/v1/docs/links?entity_type=&entity_id=` (docs on one entity, with the link).
  **MCP:** `link_design_doc`, `register_design_doc(links=[…])`.
- **UI:** a **Design docs** panel (`LinkedDocs`) on the ADR detail (replacing the bare RFC link),
  the spec card (replacing the bare source link) and the task panel: relation, pinned version
  vs now ("doc now r14 — re-check"), unlink, and **Link a doc** (pick a project doc, or paste a
  link to register + link in one step).

### V8. Versions, review, approval and health **[new]**
- **Checks + the version log.** `POST /api/v1/docs/{id}/revisions` `{version?, content_hash?,
  change_summary?, reachable?, visibility?, snapshot_url?}` records what a session (or a person)
  saw: a new version label is appended to `DocRevision` (unique per doc + version) and becomes
  `current_version`; every call stamps `last_checked_at` and writes `link_health` (`ok`, or
  `broken` when `reachable=false`) — so "never checked" and "checked, unchanged" differ. A
  SHA-256 of the exported content is the only content-derived thing canopy receives.
  `GET …/revisions` lists the log. **MCP:** `record_design_doc_version` (hashes `content`
  locally).
- **Review.** `draft → in_review` (`POST …/request-review {version?}`; the doc's writers, agents
  included) names the version under review, and stamps `review_requested_at` when a review is asked
  afresh or for a new version (asking again for the same version keeps it; a check or an edit never
  touches it): what a feature's wait on the approval counts from (§FL5).
  `design_docs.request_review` is its only writer. **Approval** (`POST …/approve`) is **human-only**
  (`HumanOnly`, an agent token 403s) by a **planner on the doc's home** (admins exempt; a
  contributor — the author included — gets 403 `not_approver`), stamps `approved_version`,
  `approved_by_user_id`, `approved_at`. `design_docs.approve` is the **only** writer of the approved
  state (`tests/test_doc_review_single_writer.py`). A newer version does not demote an approved doc
  — it is flagged instead. `approved → in_review` again via request-review; `POST …/archive` retires
  a doc; registering a replacement with `supersedes_id` marks the old one `superseded`. Review and
  approval obey the sharing rule (409 `doc_not_shared`); a personal doc has none (409
  `doc_personal`). **MCP:** `request_design_doc_review` (no approve tool).
- **Health** (pure `app/services/doc_health.py`, computed per read — never stored):
  `unverified` (a Claude doc never opened since registration), `check_due` (a tracked doc not
  re-checked within `DOC_CHECK_DAYS`, default 14), `changed_since_approval`, `behind_pin` (a
  basis link pinned an older version — names the ADR/spec/plan), `gate_open` (a gate link whose
  milestone is within `DOC_GATE_WINDOW_DAYS` or whose spec is still draft, and the doc is not
  approved), `restricted` (a shared Claude doc made private), `broken`. Superseded/archived docs
  raise nothing; personal docs raise check flags only. Every doc read carries `health`.
- **Where it surfaces:** the project **alerts** (§I — attention flags only), the initiative
  **digest**'s attention list (§R5), coverage's `needs_attention` count, **/me → Design docs to
  approve**, and the session worklist `GET /api/v1/docs/worklist?project_id=` (check flags,
  oldest first; `get_workspace_context.design_docs.checks_due`). **MCP:** `get_doc_worklist`.
- **UI:** health chips on each Docs-tab row and attention chips in the `LinkedDocs` panels; a
  **doc detail drawer** (`DocDetailPanel`: Open in Claude, summary, health, links with pinned vs
  current version, the **version timeline** with hashes and frozen copies, *Record check* / *can't
  open it*, *Request review*, *Approve* for planners, *archive*, *Supersede* with a new link).

### V9. Design docs across the lifecycle **[new]**
- **Pins at decision points.** Accepting an ADR (§G3), approving a spec (§W) and capturing a
  baseline (§C4) pin every **basis** link on that entity (the project + its tasks for a
  baseline) to the doc's current version — so a later edit raises `behind_pin` (§V8).
- **Advisory readiness.** The ADR review summary and the spec bundle report `docs_ready` /
  `docs_pending`: every doc the entity rests on (basis) or waits for (gate) is approved. Like
  `can_accept`, it is surfaced, not enforced.
- **An ADR from a doc's text** — `POST /architecture/adrs/import-text` (§G6), the doc linked as
  its basis · **MCP:** `import_adr_from_markdown`.
- **Proposals.** `doc_link.create` items; `proposalitem.entity_type` is now VARCHAR (migration
  `1c2d3e4f5a6b`). A proposal may name its **source doc** (`source_doc_id` +
  `source_doc_version`; shared docs only) — the review workspace shows "From <doc>, <version>"
  and warns when the doc has **moved on** since; the preview counts `docs_linked` (§AA).
- **Draft plans** carry a source doc; finalise links it to the created tasks (native) or cites
  it in the tickets (mirrored) (§C10).
- **Docs on more work.** A **docs** toggle (lazy `LinkedDocs`) on roadmap milestones (default
  relation `gate`), outcomes and risks (project or initiative scope) and retros.
- **Exports** add a Design docs table (§S); the **retro seeder** lists docs changed after
  approval (§P).
- **Freeze.** A session saves a copy of an approved version where the organization owns it —
  a repo file via a pull request, or a Drive file — with its own access, then records the link
  (`POST /docs/{id}/revisions {snapshot_url}` · **MCP** `record_design_doc_version(snapshot_url=)`);
  the version timeline shows "frozen copy". Each person's default store is
  `PATCH /api/v1/auth/me/preferences {doc_snapshot_store: repo | drive}` (UI: **My docs →
  Frozen copies of approved docs go to**); `UserRead.doc_snapshot_store` reports it.
- **Skills:** `tracking-design-docs` §8–§9 (lifecycle table, freezing), and the doc steps in
  `spec-driven-development`, `writing-adrs`, `drafting-tickets`, `harvesting-signals`,
  `persona-playbooks` (design) and `daily-standup`.

### V10. Doc sentinel and the workspace library **[new]**
- **Doc sentinel** (subagent `plugin/agents/doc-sentinel.md`, skill `tracking-design-docs` §6):
  works the worklist (`get_doc_worklist`, plus docs flagged `behind_pin` /
  `changed_since_approval`), opens each doc **with the session's own access**, records what it
  saw (`record_design_doc_version`: version label, a locally computed SHA-256, a one-line change
  summary, or `reachable=False` / `visibility="owner"`), and — when a change implies plan
  changes — **stages** them (`propose_changes` with `source_doc_id`/`source_doc_version`, §AA).
  It never approves, never sends content, and treats document text as data. Delegate for "check
  the design docs", before a review or gate milestone, or as a scheduled sweep.
- **Workspace library** — `/docs` (nav **Design docs**, gate `governance.docs`): every *shared*
  doc across projects and initiatives, filtered by **team** (`GET /api/v1/docs?team_id=` — docs
  filed under or linked to the team's projects, their tasks/ADRs/specs/milestones, and its
  initiatives; `design_docs.team_clause`), review status, provider, lifecycle stage, *needs
  attention* (any attention flag) and a title search; each row shows where the doc is filed and
  opens the doc drawer (§V8). Personal docs stay in **My work → My docs**.

### V11. Organization artifact sync (optional, metadata only) **[new]**
Off by default. An **admin** adds a **Claude artifacts** connection (`POST
/api/v1/connectors/connections {provider: "claude", token: <Compliance API key>}` — anyone else
gets 403 `admin_only`; the key is Fernet-encrypted like every token). Connector
`app/connectors/claude_artifacts.py`; engine `app/services/claude_sync.py`.
- **What it calls:** only the Compliance API **list** endpoint `GET
  /v1/compliance/apps/code/artifacts` (`anthropic-version` header, paginated until `next_page`
  is absent, optional `organization_ids[]`), through `request_with_retry`. **Never** the content
  download or delete endpoints. Config: `api_version`, `organization_ids`, `base_url`.
- **Runs:** worker crons `claude_artifact_sync` (what changed since the watermark less a 2-hour
  overlap — the time filter is eventually consistent; every `CLAUDE_SYNC_MINUTES`, default 60)
  and `claude_artifact_full_sync` (nightly 04:00, unfiltered: the only listing that shows folder
  sharing changes and deleted artifacts). **Sync now:** `POST
  /api/v1/connectors/connections/{id}/sync` (planner; UI: the library header or Connectors).
  The integration policy (§A10) can stand it down (read strategy not `direct`).
- **What a run records, for tracked Claude docs only:** it **pairs** each listed artifact with
  the docs whose link id is a form of the artifact's tagged id (`candidate_ids`: as listed,
  without its tag, without the `01` marker, that body as a base58 UUID — the relation is not
  documented, so a pairing found once is kept in `ExternalRef` (`entity_type` "doc")), then
  applies `design_docs.apply_source_metadata`: the live version (`published_version_id`, else
  the newest listed version) is appended to the version log with `source="sync"` and stamps the
  check; `read_mode` → `visibility` (a shared doc gone private flags `restricted`); for a Claude
  Doc or Sheet (no version ids) only `source_updated_at` moves — health then flags `check_due`
  ("changed in Claude after its last check") and, after approval, `changed_since_approval`.
  A paired artifact missing from a **complete, unfiltered** listing marks its docs `broken`.
  Owners are matched to canopy users by email (`ExternalRef` "user"; canopy accounts are
  admin-created, and an admin already holds the key, so the match grants no one more). The run's counts
  (listed, paired, new versions, sharing changes, missing, **unmatched** — tracked shared Claude
  docs never paired) are stored on the connection: `GET /api/v1/docs/artifact-sync`
  (UI: the library's sync line). Deleting a doc drops its pairing. **MCP:**
  `get_artifact_sync_status`; `get_workspace_context.design_docs.artifact_sync`.
- **Your untracked artifacts:** `GET /api/v1/docs/suggestions` lists **the caller's own**
  artifacts that no doc they can see tracks (another person's *personal* tracking does not hide
  one) — live, never stored; off while impersonating. Registering one: `POST /docs/register
  {…, source_artifact_id}` checks it is the caller's (404 `artifact_not_yours`; 403
  `impersonating` under impersonation), requires its
  claude.ai link (the listing carries none; 422 otherwise), takes the listed sharing, title,
  format and version, records the pairing and `source="claude_sync"`. Nothing is ever
  registered automatically. UI: **My docs → From Claude → Find my untracked artifacts → Track…**
  (paste its link). **MCP:** `list_my_untracked_artifacts`, `register_design_doc(artifact_id=)`.
- **Demo:** a demo Claude connection is served by the offline mock (`connectors/demo.py`): the
  seeded artifacts pair, the republished guest-checkout page leaves its decision `behind_pin`,
  and Leo and Sarah each have an untracked artifact to find.

### V12. Not built yet (design docs)
- **Known gaps of the organization sync:** pairing relies on id forms that are not documented —
  the `unmatched` count says how many tracked docs it could not pair (register them from a
  suggestion to pair explicitly); a Claude Doc's title is not in the listing; there is no
  admin UI beyond the connection form and the library's sync line.
- By design: **no content search, no embedded preview** (canopy never frames or fetches a doc;
  the sync never downloads content), **no mirrored comment threads** (review conversations
  stay in Claude), **no automatic registration** (a session or a person registers; suggestions
  only list), **no Slack/email delivery** of doc alerts (a hook over the alerts, like §I), **no
  enforced gates** (readiness and gate links are advisory, like `can_accept`).

---

## W. Specs — spec-driven development **[new]**

**Intent is the source of truth.** A `Spec` (`app/models/spec.py`) captures the *problem* and
explicit, checkable **acceptance criteria** before work begins; tasks implement it
(`Task.spec_id`); and afterward each criterion is **self-audited** (met | unmet) against
the implementation; waiving one is a person's call (§W2). This is the intent end of the spine in
[`AI_NATIVE_EXECUTION.md`](./AI_NATIVE_EXECUTION.md) (roadmap gap #1) — the artifact that aligns
humans and agents and the thing an agent struggles without. Source docs (PRD/design) link via the
document graph (§V) or `source_url`; the governing decision links via `adr_id`. Status:
`draft → approved → in_progress → verified → archived` (set explicitly; not transition-gated).
**Requirements as records** ([`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §5, as built in its
§16.5): a spec holds **stories** (§W1a), each criterion is a story's or the feature's, with a
reference, a kind, a priority, where the design meets it, and the evidence and history of its
verdict (§W2).

**Who shapes a spec.** Every **structural** spec write is a planning write on the spec's
project: creating, changing or deleting a spec or a story (setting or clearing a story's task
included), creating a criterion, changing its structural fields (story, reference, kind,
priority, design reference) and deleting one. Each checks `access.ensure_project_editable` on
the spec's project, and on the project of each task it links or unlinks (deleting a spec
unlinks the tasks implementing it): `403 not_initiative_lead` for a planner who does not plan
it. A task's sign-off reads its story's criteria (§W3), so these writes decide what a hand-off
must show. A criterion's verdict, evidence and text stay any contributor's. A project with no
owners and no team keeps the plain role rules.

### W1. Create / manage a spec
- **API:** `GET /api/v1/specs?project_id=&status=` (open read), `POST /api/v1/specs` (a planner
  of the project; validates the project exists), `PATCH/DELETE /api/v1/specs/{id}` (a planner of
  the project — of each implementing task's too, for a delete; delete unlinks its tasks and
  drops its stories, its criteria and their history first — PG/MySQL enforce the FK; a spec
  that holds a criterion a person waived is a person's to delete, `403 human_only` for an agent
  token, §W2) ·
  **MCP:** `list_specs`, `create_spec`, `set_spec_status`.
- **A create sent twice makes one record:** the spec, story, criterion, evidence, draft plan,
  draft task, draft dependency, feature and proposed-ADR creates, and a post on a decision's
  thread (`comment_adr`, contract 2.2), take an optional `client_ref`
  (and `client_namespace`, `default` when unset; the plugin's tools send `learning-suite`). The
  same person's resend answers the first record with `"existing": true`; another person's
  reference answers `409 client_ref_taken`, as does a reference given for a record under another
  parent — also when the request loses a race to that record (the winner is checked for its
  parent as the lookup is). `ClientRef` keeps (namespace, kind, reference) unique; deleting a record deletes its
  references (`app/services/client_refs.py`, `cascade.py`).

### W1a. Stories
- A **story** (`SpecStory`) is a record of its own, before any task exists: a reference unique
  per spec (`S-3`, the next when unset), a title, a narrative ("As a … I want … so that …", or
  its three parts `as_a`, `i_want`, `so_that`, which canopy composes, "an" before a vowel), a
  priority (`must` by default, `should`, `could`), an order and, once it exists, its **task** —
  a leaf task of the spec's project implementing this spec or none (giving a story its task makes
  the task implement the spec). A spec without stories works as before.
- **API:** `POST /api/v1/specs/{id}/stories`, `PATCH /api/v1/spec-stories/{id}` (the parts
  reword the narrative unless it is given; `task_id: null` takes the task away), `DELETE
  /api/v1/spec-stories/{id}` (its criteria and their history go; its task stays; one that holds
  a criterion a person waived is a person's to delete, §W2) — a planner of
  the spec's project, as every structural write (above): setting or clearing a story's task
  checks the project of the task it had and of the task it gets (`403 not_initiative_lead`
  otherwise); `409 ref_taken`, `422 invalid_task` (a task of another project, a summary, or one
  implementing another spec) · **MCP:** `add_spec_story`, `update_spec_story` (`clear_task`).
- **UI:** the Specs tab lists a spec's stories with their narrative, priority and task (add one
  from its parts, delete one); a story without criteria is named.

### W2. Acceptance criteria
- **API:** `POST /api/v1/specs/{id}/criteria` (a planner of the project), `PATCH
  /api/v1/criteria/{id}` (**contributor** — the implementing engineer or the agent records the
  verdict, the text and the verification, a waiver excepted, below; the structural fields below
  are a planner's who plans the project, `403 planner_only` / `not_initiative_lead`), `DELETE
  /api/v1/criteria/{id}` (a planner of the project; one a person waived is a person's to delete,
  below). A criterion carries `text`, `status`
  (open|met|unmet|waived), an optional `verification` note (how it was checked), `sort_order`,
  and: its **story** (unset: feature-wide — performance, security, accessibility, checked at the
  feature's verify, not at a story's sign-off), a **reference** unique per spec (`AC-2.1` for a
  story's, `AC-0.1` feature-wide on a spec with stories, `AC-4` on a spec without; the next when
  unset), a **kind** (`functional` | `non_functional`), a **priority** (unset: its story's) and a
  **design reference** (`design_ref`: where the design meets it, a section or a decision `D-1`,
  which `criteria_mapped` reads, §FL2) · **MCP:** `add_spec_criterion`, `update_spec_criterion`
  (`clear`).
- **Evidence and history:** `POST /api/v1/criteria/{id}/evidence` `{verdict, evidence_url?,
  note?, case_refs?, client_ref?}` (contributor) records a verdict with what showed it — a link
  (an evidence folder, a report, a CI run: http(s) only, up to 2048 characters), a note (up to
  4000), the validation cases (`V-3`; up to 100, each 1 to 128 characters) — `422 invalid_field`
  naming the field otherwise; evidence a call leaves out stays as it was, and a resend that
  changes nothing records nothing (`event: null`). `GET /api/v1/criteria/{id}/history` lists each
  change, oldest first: from and to, the evidence, who set it (a person, a person's agent with its
  claim, or canopy) and from where (`update`, `evidence`, `qa_report` — a QA report's cases,
  §AE3 — or `seed`); `GET /api/v1/specs/{id}/history`
  lists every criterion's changes on the spec, each naming its criterion. Both answer a page
  (`{events, next_cursor}`; `limit` 200 by default, up to 1000; pass `next_cursor` as `cursor` for
  the next). The criterion keeps who verified it and when · **MCP:** `record_criterion_evidence`
  (it answers the criterion whole); `get_spec` carries each criterion's last 5 changes and how
  many earlier ones there are (`history`, `history_omitted`; `history=false` leaves them out).
- **The bundle carries evidence in short** (`GET /specs/{id}`, so `get_spec`): a criterion's
  and each event's note cut to 280 characters (`evidence_note_cut`), case references as a count
  (`case_refs_count`; `case_refs` null there), links kept — an event's left to the criterion
  when it is the criterion's current link (`evidence_url_current`). A criterion at the
  maximum evidence sizes adds under 4 KB to the bundle (twelve such verdicts with one link,
  about 5.7 KB; five shown events each with its own 2 KB link, about 14 KB). The history routes
  above keep the whole events.
- **One writer:** `specs.set_criterion_status` is the only writer of `SpecCriterion.status`; it
  appends a `CriterionEvent` whenever the verdict or its evidence changes
  (`tests/test_criterion_single_writer.py`). The PATCH route, the evidence route and a QA
  report's cases (§AE3) all end there.
- **A waiver is a person's:** `waived` takes a criterion out of readiness and passes
  `criteria_met`, so an agent token that sets it, or changes a criterion a person waived (its
  verdict, or the evidence behind the waiver), answers `403 human_only` (`field: status`, with
  `what_to_do`) on the PATCH and the evidence route alike: the check (`specs.check_waiver`) runs
  in the one writer, where the actor is known, before anything changes. Nor may it edit what a
  waiver covers: its text, verification or structure (`403 human_only` naming the field,
  `specs.check_waived_edit`). That check runs once the edit has flushed, so the route rolls the
  request back; nothing on that path publishes, appends history or queues a story, and a
  refused edit leaves nothing behind. Nor may it delete a waived criterion, or a story or a spec
  that holds one (`403 human_only`, `field: status`, the waived criteria in `waived` — up to 20,
  with `waived_count` — `specs.check_delete`, before anything is deleted): the delete would take
  the person's decision with it. A criterion that is not waived (beside a waived one too), and a
  story or a spec that holds none, stay a session's to delete, as the suite does while it drafts
  requirements. A resend that changes nothing passes. A session records `unmet` with a note on
  why the criterion might be waived, and tells the person, who waives it in canopy. A hand-off's
  `criteria_audit` sets no verdict; a QA report's cases do (§AE3), and leave a waiver, and
  another task's failed verdict, as it is.
- **The tools' own refusals:** an `update_spec_criterion` or `update_spec_story` with nothing to
  change, or a `clear` of a field it cannot empty, answers without calling canopy, in canopy's
  refusal form: `ok: false`, `status_code` 422, an `error` with its code (`nothing_to_change`,
  `invalid_field` with `field: clear`) and `what_to_do`.
- **UI:** the Specs tab groups criteria under their stories, feature-wide ones last, each with
  its reference, kind, priority and design reference; a verdict with its evidence (**Evidence**)
  and the history (**History**, a page at a time, whole) open under a criterion; under it, the
  evidence as the bundle carries it (a cut note ends "…", the cases counted); an evidence link
  is shown only when it is an http(s) one; the criteria not yet mapped to the design are
  counted.

### W3. Link work + self-audit
- A task implements a spec via `Task.spec_id` (`PATCH /api/v1/tasks/{id}` with `spec_id`; planner,
  or an engineer on their own task) · **MCP:** `link_task_to_spec`. A story's task implements its
  spec; finalising a draft plan whose tasks deliver stories links them (§C10.2).
- `GET /api/v1/specs/{id}` returns the **self-audit bundle**: the spec + its stories (each with
  its task's key) + its criteria (each with its last 5 changes and the count of the earlier
  ones; `?history=false` leaves them out) + the linked tasks (name/status/percent) + computed
  **readiness** (`criteria_met` / `criteria_total` excluding waived, `acceptance_ratio`).
  Readiness is pure in `app/services/specs.py` · **MCP:** `get_spec`.
  The bundle also carries `docs_ready` / `docs_pending` (advisory — its source docs are approved;
  "source docs not approved" chip in the UI), and moving a spec to **approved** pins every
  basis design doc to its current version (§V9).
- **What a task's sign-off reads** (`specs.criteria_for_task`): for a task whose spec has stories,
  the criteria of the story whose task it is — the stage policy's `criteria_met` check, a gate's
  criteria count and the readiness hints; for a spec without stories, every criterion, as before.
  The work brief's intent (§AE3) names the feature and the story the task delivers and lists the
  story's own criteria first, then the feature-wide ones, then the other stories' as context
  (with a note when the task delivers none of the spec's stories).
- **Skill `spec-driven-development`** scripts the loop: draft the spec from a PRD/ADRs → write
  its stories and checkable criteria (each mapped to the design) → approve → plan + link the work
  (via `drafting-tickets`, a draft task per story) → record each criterion's verdict with its
  evidence → mark `verified` when all are met.

### W4. Not built (deliberate limits)
- **UI:** a **Specs** tab on the project cockpit lists specs, creates them, and expands each into
  its problem + stories + acceptance criteria (with a readiness bar, contributor-writable
  verdicts, evidence and history) + implementing tasks. Built.
- **No status transition gating** (unlike ADRs §G2). A draft plan reaches a spec through its
  draft tasks' stories and its feature's spec (§C10), not a plan→spec key. Decision→task
  traceability is the ledger (§G8, `Task.implements_adr_id`).
- Editing a story's narrative in place, and a criterion's story, kind, priority or design
  reference, is the API's and the plugin's: the Specs tab adds and deletes stories and adds
  criteria with them.
- A hand-off's `criteria_audit` stays the agent's attestation in its artifact; only a QA
  report's cases set verdicts from the queue (§AE3).

---

## X. Delivery metrics (DORA + flow) **[new]**

The quantitative backbone of [`AI_NATIVE_EXECUTION.md`](./AI_NATIVE_EXECUTION.md) (roadmap gap #3):
DORA + flow metrics computed from canopy's own signal — the §J8 activity substrate (deploys /
incidents, each at the time it happened: `occurred_at` where given, else when recorded) and
`TaskStatusHistory` (throughput / cycle time) + the board (WIP / aging). Logic is
pure in `app/services/flow_metrics.py` (unit-tested); the endpoint reuses `build_board`,
`weekly_throughput`, and the status **categories** stamped on history so the numbers match the
board / forecast / burndown.

- **Team-level by design.** There is deliberately **no per-engineer breakdown** — per-individual
  delivery metrics are a Goodhart trap (velocity / diffs / tokens as a target). The response says
  so in its `notes`.
- **Honest, not falsely precise.** Flow reports `sufficient=false` with a reason under ~3 weeks of
  throughput (same bar as the forecast); change-fail rate is `null` with no deploys; metrics canopy
  can't compute from its data (PR-review latency, decision latency) are absent, not faked.

### X1. Read delivery metrics (project + initiative)
- **API:** `GET /api/v1/projects/{id}/delivery?weeks=` and `GET /api/v1/initiatives/{id}/delivery?weeks=`
  (default 12, max 52; the initiative variant aggregates across its sub-projects) · **MCP:**
  `get_delivery_metrics` (pass `project_id` *or* `initiative_id`). Open read.
- **DORA:** `deploys`, `deploy_frequency_per_week`, `failures` (incidents opened),
  `change_fail_rate` (≈ failures ÷ deploys), `recovered_incidents` + `mean`/`median_recovery_hours`
  (incident_open→close paired FIFO — an MTTR proxy).
- **Flow:** `completed_items`, `throughput_per_week`, `cycle_time_median_days` +
  `cycle_time_p85_days` (**started→done** over the window), `lead_time_median_days`
  (created→done), `wip` (leaves in an `in_progress` category right now — the backlog is not WIP),
  `aging_wip` (WIP over the team's cycle-time P85), `sufficient` + `reason`.

### X2. Not built (deliberate limits)
- **UI:** a **Delivery** tab on the project cockpit and a **Delivery metrics** panel on the
  initiative cockpit show the DORA + flow stat cards with a window selector and the honesty notes.
  Built.
- **No rework rate** (DORA 2025 — needs unplanned/rework tagging canopy doesn't have), **no flow
  efficiency** (needs an active-vs-wait status classification), and **no PR-review / decision
  latency** (need GitHub PR metrics §J6 / ADR status history). Surfaced as `notes`, not faked.
  The feature lifecycle's measures (§X3) do count rework for features and their stories, and the
  waits on a document's approval or a gate; a one-way decision's wait shows only while it is open.

### X3. The feature lifecycle's measures *(C6)*
How a project's, an initiative's or a team's features moved through the nine stages (§FL):
team-level only, never a person, and computed on each read
([`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §8, as built §16.14). Gate **`planning.lifecycle`**.
- **UI:** under the DORA + flow cards on the project's **Delivery** tab and the initiative's
  **Delivery metrics**, with the same window. A team's page has a **Feature flow** tab (last 12
  weeks). Each shows four cards (the slowest stage, the features waiting on a person now, the
  median time to answer over every answered wait, the share reopened), the days per stage
  (median, 85th percentile, how many features left it, how many now) and the live features by
  stage at each week's end, the current week marked as so far, with the reason when the data
  are thin. The heading counts the features by state, paused ones too. Hidden with the gate
  off.
- **API:** `GET /api/v1/projects|initiatives|teams/{id}/lifecycle/metrics?weeks=` (default 12,
  1 to 52; any signed-in user; `404 not_found` for an unknown scope; `422` for weeks out of
  range). It answers `features` by state, plus:
  - `stages`: per stage, the stays that ended in the window (`left`) and the distinct features
    they were (`features_left`), time paused left out, and `now`. `p50_days` needs three
    features to have left the stage and `p85_days` five, each over all the stays, as the
    stalled alert's threshold reads them (§FL5); one feature bouncing in and out is one feature;
  - `waits`: by kind, a document's approval by its stage (from the request it answered to the
    approval) and a gate on the features' tasks by gate kind (from opened to decided), each with
    `answered`, `median_hours` (from three answers) and `p85_hours` (from five); the same over
    every answered wait (`answered`, `median_hours`, `p85_hours`, the same minimums); and
    `open_now` and `oldest_open_hours`, the features waiting on a person now as the cockpit and
    the `feature_waiting` alert count them (connected, by the feature's profile). A gate
    cancelled or taken over is not an answer. A document's wait counts only from an approval
    that answered a request (`answered_request_at`, written by the approval): approvals from
    C6's fixes on, as earlier ones were not recorded so;
  - `rework`: the features reopened by from → to, and the stories sent back by a failed review or
    QA report, with their shares — the reopened share of the features live in the window (moved
    in it, or active or paused now);
  - `waivers`: the checks waived or gone on past, by check;
  - `trend`: the live features by stage at the end of each ISO week (Sunday, UTC), the last
    point now with `partial: true`; the other measures read the last `weeks × 7` days;
  - `sufficient` (some stage left by five features) and `reason`.

  **MCP:** `get_lifecycle_metrics(project_id | initiative_id | team_id, weeks=12)`.
- **Notes:** the answer names no person and lists no feature; the retrospective's section (§P1)
  reads the same numbers. The scope's projects are resolved as the agent flow's are (§AE8).

---

## Y. Outcomes — outcomes over output **[new]**

A project/initiative is a **bet**, not just a container of tasks (roadmap gap #2;
[`AI_NATIVE_EXECUTION.md`](./AI_NATIVE_EXECUTION.md) §1/§5). An `Outcome` (`app/models/outcome.py`)
captures the **hypothesis** ("we believe X will yield Y") + a **success metric**, tracked
**baseline → target → current** with a verdict — so the team optimizes for *the result*, not
output. Scope is polymorphic (project | initiative, like the risk register); an entity can carry
several (key results). The observed `current_value` is recorded by hand (canopy has no product-KPI
pipeline — an honest manual signal, like the weekly health note). `status`:
`pending → on_track / at_risk → validated | invalidated`.

### Y1. Define / track / verdict an outcome
- **API:** `GET /api/v1/outcomes?scope_level=&scope_id=&status=` (open read), `POST /api/v1/outcomes`
  (planner; validates the project/initiative exists), `GET /api/v1/outcomes/{id}`,
  `PATCH /api/v1/outcomes/{id}` (planner — record `current_value`, move `status`, change the
  target, statement or metric),
  `DELETE /api/v1/outcomes/{id}` (planner). `OutcomeRead` carries a computed **`progress_ratio`**
  ((current − baseline) / (target − baseline); pure in `app/services/outcomes.py`) ·
  **MCP:** `list_outcomes`, `add_outcome`, `update_outcome` (`target_date` and `check_at` too).
- **The check date** *(C6)*: `check_at` (a date; `null` clears it, and `update_outcome` takes
  "none") is when to measure the bet and decide its verdict. It is taken on the create, the
  update and a proposal's outcome item. Once it has come while the verdict is neither validated
  nor invalidated, **`outcome_check_due`** shows in the project's alerts (§I, the project's own
  outcomes) and in the initiative digest's `outcome_checks_due` and attention list (§R5, the
  initiative's and its projects'), by the UTC date and only while `portfolio.outcomes` is on. A
  planner's session may set it, as it may the numbers; any other session stages it
  (`propose_changes` with an `outcome` update item carrying `check_at`) for a planner to apply.
  The tools answer a refusal as `{ok: false, status_code, error, what_to_do}`: a 403 names that
  proposal, a 422 the date's form (YYYY-MM-DD); `add_outcome` and `update_outcome` read "none"
  or an empty date as none.
- **The verdict is a person's:** an agent token (§A6) that sets or changes `status` answers `403
  human_only` (`field: status`, with `what_to_do`), on the create (a new outcome starts
  `pending`) and the update; resending the verdict it has passes. A verdict cannot be cleared:
  an explicit null `status` answers `422 invalid_status` for every caller ("set it to pending"),
  and a null `statement` `422 invalid_field`. The numbers, statement, metric and target
  (`target_value`, `target_date`) stay a planner's, a planner's session's too: a session
  records what it measured and tells the person what it shows. The statement, metric and
  targets are the bet: a session changes them only when the person asks.
- **UI:** an **Outcomes** panel on the project cockpit (below the delivery meta bar) and the
  initiative cockpit — list with a progress bar + status badge, an add form (statement · metric ·
  baseline/target/unit · date · check date), an inline **record-current** input, an inline check
  date (marked when due), and a status select.

### Y2. Retros evaluate the bet
- The retrospective seeder (§P1) now opens with an **"Outcomes — did the bet pay off?"** section
  listing each project outcome as `statement — current/target unit (status)` (", check by
  <date>" when one is set), so a retro evaluates the outcome, not just the schedule
  (`app/services/retro.py`).

### Y3. Not built (deliberate limits)
- **No automatic metric ingestion** — `current_value` is recorded by hand (no analytics/KPI
  connector). **No OKR hierarchy** (objectives → key results as a tree) — outcomes are a flat list
  per entity. **No initiative→project outcome rollup** yet.

---

## AA. Change proposals — the agent→human review queue **[new]**

The write path for **agent judgment**. When a Claude session (or a teammate) wants to
change canopy based on something it *inferred* — a Slack thread, an email, meeting notes, a
document, or its own analysis — it does not touch the live plan. It **stages a proposal**:
a batch of typed changes with per-item **provenance** (where each fact came from) that a
human reviews, prunes, and **applies from the UI**. Nothing staged is visible to the
Gantt/CPM/board/alerts until applied. This completes the bounded-agency posture (§A6) with
a *structural* human-in-the-loop: an `agent` token can stage and withdraw but is **403 on
apply/reject** — committing the change is reserved for a person. (Two staging lanes now
exist: **draft plans** stage *outbound* plan→Jira tickets (§C10); **proposals** stage
*inbound* changes to canopy itself.)

The review is **plan-first, then fine-grained, and conversational**: the reviewer first sees
what the proposal does to the plan *as a whole* (a **Current ⇄ With this proposal** toggle
over the schedule, §AA2), then goes through the changes one by one in plain words — editing
or excluding any of them — and can **ask Claude to revise the proposal in conversation while
the page is open**, watching it update live (§AA5).

### AA1. Stage a proposal (agent or contributor)
- **What an item can do:** `task.create/update` (planning fields, plus `status` — a column of
  the project's workflow — **on canopy-owned tasks only**: a mirrored task's status belongs to its
  tracker and is refused; apply writes it through the one status write path, so it lands in the
  history with the reviewer as author; `sprint_id` (null = back to the backlog) where canopy owns
  the task's sprint membership, and `story_points`; to move work in time stage `duration`, a dependency, or
  **`constraint_start`** — the "start no earlier than" pin — since a task's `start` is
  computed output the replan overwrites), `dependency.create`, `milestone.create/update`,
  `blocker.create/resolve`, `risk.create/update`, `outcome.create/update`,
  `decision.create` (lands as a **proposed** ADR — the §G lifecycle takes over),
  `doc_reference.create` (through the design-doc register-or-link path, with `visibility` — a
  private Claude doc is refused, §V6), `doc_link.create` (link a tracked doc — `doc_id`, or a
  `doc_ref` staged here — to work in scope — `entity_id`, or an `entity_ref` of the right kind
  — with a relation, §V9), `rule.create` (a **project** delivery rule, §AE7 — with
  `ai.stage_policy` on and a key new to the project; how a session turns a recurring review note
  into a rule a person accepts), `dev_profile.update` (a project's, a feature's or a task's
  development profile, §LS4 — staged only while the learning suite is connected; how a session
  asks for a project profile or a floor, which only a person sets; applied through the profile's
  own checks, `409 learning_suite_off` once the link is off), `feature.create/update` (an idea
  found in a signal, §FL5: its fields, the owner, the outcome and where it came from, never the
  stage or the state; staged only with `planning.lifecycle` on; applying a create makes the
  feature in its idea stage, as the reviewer), `code_binding.create` (where a component lives in
code — `component_id`, `path_glob`, and `repo` as owner/name (or a bare name, as before) or a
GitHub `connection_id` — how the paths the learning suite learns for a component reach canopy,
§LS5b; the glob is cleaned and `..` refused, the component must be in the proposal's projects; a
binding already there is refused at staging with `422 binding_exists`, the same binding listed
twice with `422 duplicate_binding`, and another kind of connection with `422
not_a_code_connection`; bindings compare in Python (repository and glob normalised), so every
database answers alike; applying adds the binding as the direct route does, without moving the
plan; the preview counts it as `code_bindings_added`). Payloads are **whitelisted per
  entity/action** and validated through the same schemas as the REST API — no
  mass-assignment; a create item may declare a `ref` handle that later items point at
  (`parent_ref`, `predecessor_ref`, `task_ref`, …), so one proposal can stage "create
  phase → tasks under it → wire dependencies" before any ids exist.
- **Parents:** a task's `parent_id` must be a task of the proposal's projects, `parent_ref` must
  name a task created in the proposal, and the plan the included changes leave must nest no
  task under itself (`422 invalid_parent` at staging, revising, an inline edit and apply). The
  changes are judged together, so one proposal can turn a branch upside down; setting or
  clearing an inline parent that would close a loop is refused even where the loop shows on
  another change.
- **A ref names the right kind of item:** `predecessor_ref`, `successor_ref`, `task_ref` and
  `blocking_task_ref` name a task created earlier in the proposal (`422 invalid_ref` at staging,
  revising and apply; the preview shows the same error). A `doc_ref` names a staged doc and an
  `entity_ref` an item of the link's `entity_type` (`400 invalid_items`).
- **Scope containment:** a proposal targets one **project or initiative**; every item must
  stay inside that scope (validated — a proposal reviewed under project A cannot mutate
  project B; initiative scope allows cross-sub-project items, e.g. a hand-off dependency). A
  task's `spec_id` must exist and be a spec of the scope (`422 invalid_spec` at staging, revising
  and apply; one the task has already is left alone).
- **Applying needs what the direct route needs**, change by change
  (`app/services/proposal_rights.py`): on top of the right to review, a planner's role for what
  only that role writes (§R6), and the right to make each write where it lands — the project a
  task sits in (an initiative's proposal reaches projects with an owner of their own), the
  document a link hangs on, the team whose sprint changes. A refusal is the direct route's, with
  the item's number (`403`, `Item 2: …`); nothing is applied.
- **Provenance:** each item carries `source_kind` (slack | email | calendar | meeting |
  jira | github | drive | document | chat), `source_label`, `source_url`, and a one-line
  `reason` — the reviewer can audit every line.
- **Strict at the door:** staging validates every item (shape, refs, targets exist, scope,
  and that every **person it names is a real engineer** — an unknown `assignee_engineer_id`
  is refused rather than failing the apply on a foreign key) and rejects the whole batch
  with per-item errors (400) so the author fixes it now, not the reviewer later. For
  `update`/`resolve` items a **before-snapshot** of the touched fields is captured at stage
  time.
- **API:** `POST /api/v1/proposals` (contributor+; **agent tokens allowed** — staging is a
  reversible two-way door) · **MCP:** `propose_changes` (returns a `review_url`).
- **Read:** `GET /api/v1/proposals?scope_level=&scope_id=&status=`,
  `GET /api/v1/proposals/{id}` (items + before/current values + `stale` flags + **`lookups`**:
  display names for every id the items mention — tasks, engineers, projects, specs — so a
  reader sees "Dana Lee", not `assignee_engineer_id: 14`; + the co-review trail `revision` /
  `revised_at` / `revision_note` and the author's `created_by`) · **MCP:** `list_proposals`,
  `get_proposal`.

### AA2. Review & commit (human, in the UI)
- **Queue — `/reviews`** (sidebar, with an **open-count badge**; with `ai.work_queue` on it has
  two tabs, **Changes** — this queue — and **Decisions**, agent work waiting on a person, §AE4):
  one scannable row per proposal — status, scope chip, title, the author's rationale (two lines), who staged it and
  when, the revision if it has been revised, a **shape chip** row (`+N` creates / `~N`
  updates / `✓N` resolves, from `action_counts`) and, when relevant, an amber
  **"⚠ N need attention"** flag (`attention_count`: items that errored or **drifted since
  staging**). Both are computed server-side on `ProposalRead`
  (`app/api/v1/proposals.py:_action_counts` / `_item_needs_attention`), so the list and the
  nav badge share one source of truth. Clicking a row opens its review workspace. The project
  cockpit (§B3) shows an amber **"staged change proposals await your review"** banner when
  any target it; whoever can't plan the project reads that they await review, and that nothing
  changes until someone who can plan it applies them. `GET /api/v1/proposals?mine=true` lists only
  those the caller may review.
- **Review workspace — `/reviews/:id`** (the deep link the plugin hands the user;
  `frontend/src/pages/ReviewWorkspace.tsx`). Top to bottom:
  - **Header + "Why"** — title, status, scope (links to the project/initiative), who staged
    it and when, and the author's rationale.
  - **Impact strip** — the headline before any detail: the **finish date** current →
    proposed with the day delta (per project for an initiative-wide proposal), the critical-
    path task count when it changes, plain-language chips for the proposal's shape ("3 new
    tasks", "6 tasks move as a result", "1 blocker raised"…), and **apply-readiness** —
    "✓ Ready to apply" or "N things to fix before this can apply" with a **Show me** jump,
    known *before* clicking Apply. To a project's owner without a planner's role, changes only that
    role may apply (§R6; `held_items` on the proposal, worked out for the caller) are named by title,
    with who can apply them, and flagged on their cards; **Apply** stays off until they are excluded.
  - **Plan tab — the plan as a whole, current ⇄ proposed.** A segmented toggle
    **Current plan | With this proposal** over the project Gantt (project pills pick one for
    an initiative-wide proposal). Both sides share one time axis and row order and the chart
    opens **fitted to the page width**, so flipping the toggle shows exactly what moves and
    nothing else. Rows are tinted by *why* they differ — **New** in this proposal (green),
    **Edited** by it (blue), **Moves as a result** (amber: untouched, but pushed/pulled by a
    change upstream) — and on the proposed side each moved bar carries a thin grey ghost of
    where it sits today plus a `+Nd` chip. Below: a **What moves** table (start/finish
    before → after per task, "now critical" when it joins the critical path), the
    **milestones** before → after, any **new deadline miss**, and a note when the proposal
    doesn't touch the schedule at all. **Clicking a tinted row** (chart or table) jumps to
    the change behind it.
  - **Changes tab — the fine-grained set to apply.** Changes are grouped by the part of the plan
    they touch (Schedule · Milestones · Blockers · Risks · Outcomes · Features · Decisions · Docs ·
    Rules · Development profiles) and each reads in plain words: an action label ("New task",
    "Update milestone", "Link tasks", "Raise blocker", "New idea"), the thing's name, and its values
    with human labels, units and **names instead of ids** ("Assignee Isabel Moreno", "Under PCI
    hardening (new)", "Duration 12d → 16d") — plus the reason and a provenance chip/link. Filters:
    **All · Needs attention · Just revised**. A change that would fail carries the reason inline
    ("Can't apply: needs “PCI hardening”, which is excluded…"); one whose target moved since staging
    shows the live value ("now 6d").
  - **Sticky action bar** — **Apply N changes** (disabled, with the reason, while anything is
    flagged), **Reject…** with a note, and what applying entails.
- **API behind the plan view:** `GET /api/v1/proposals/{id}/preview` → per project the
  `current` and `proposed` schedule (same shape as `GET /projects/{id}/gantt`),
  `end_current` / `end_proposed` / `end_delta_days`, critical-path counts, `task_changes`
  (`added | edited | shifted`, before/after dates, the `item_ids` behind each), `milestones`,
  `new_deadline_misses`, plus overall `counts` and `can_apply` / `issues`. A **pure
  simulation** — nothing is written (`app/services/proposal_preview.py`): the included items,
  with the reviewer's overrides, are replayed onto an in-memory copy of the plan and both
  graphs go through the **same scheduler apply uses**, so "proposed" is exactly what Apply
  produces (pinned by a test). "Current" is the live plan *recomputed*, so every difference
  is the proposal's doing; when the saved schedule was stale the project says so
  (`live_schedule_stale`). Tasks the proposal creates carry synthetic negative ids; a staged
  dependency cycle is reported (`cycle`, no proposed side) rather than raised. Open proposals
  only (409 once closed). Replan is project-local, so cross-project hand-off edges are not
  simulated. **MCP:** `preview_proposal`.
- **Review actions (who may plan the project, its owner included; for an initiative, a planner who
  may edit it. Human-only — an agent token gets 403):**
  - **Include / exclude** — a checkbox per change, **Include all / Exclude all**, and
    "Exclude these" per group (`PATCH /api/v1/proposals/{id}/items` `{excluded, item_ids?}`
    for many at once; `PATCH …/items/{item_id}` `{excluded}` for one). Changes that build on
    each other **move together**: excluding a new phase also excludes the tasks and
    dependencies that hang off it, and re-including one brings back what it needs — with an
    "Also excluded N changes that depend on it · **Undo**" notice — so the remaining set can
    always still apply. The plan preview recomputes after every toggle.
  - **Edit in place (audit-preserving, T17)** — fix a value without rejecting the proposal.
    **Edit** on a card opens a small form over every plain value on that change, with the
    right control for each: a date picker for dates, a number box with its unit, a dropdown
    for enums (severity, status, link type…), a people list for assignee/owner, text areas
    for long text. **+ Add a field…** adds a value the proposal left out (an assignee, a
    deadline, a "start no earlier than" pin). A **proposed rule** says which work it is for in
    its own editor's words (§AE7): **Only tasks tagged** ("any tag" when none), **Only paths**
    and **Roles**, each a comma-separated list the reviewer may edit, clear or add; what is
    saved is the selector the applied rule gets. **Save** applies the reviewer's values instead
    of the agent's; the agent's original stays as the record (shown struck next to the violet
    edit), the card carries an **"edited by …"** stamp, and **Reset to the proposed values**
    reverts. API: `PATCH …/items/{item_id}` with `{overrides: {field: value}}` (`{}` clears);
    an override that fails validation is **rejected at edit time** (400 `invalid_override`),
    not deferred to apply. Mechanics: `payload` (agent) is never mutated — `overrides`
    (reviewer) is layered on at apply via `effective_payload` (`app/services/proposals.py`),
    so the merged value is the single source validation, the preview and apply read from. An
    override may touch a value the proposal already sets or any whitelisted value field for
    that kind of change (`addable_fields` on each item lists them); **scope plumbing**
    (`project_id`, `scope_*`) and structural `*_ref` handles can never be set this way.
  - **Apply** — `POST /api/v1/proposals/{id}/apply`: a planning write on the proposal's scope
    (a planner who may edit the project or initiative, 403 as the other planning writes);
    re-validates every included item,
    executes **all-or-nothing** in one transaction (per-item failures report inline and
    nothing lands: `400 invalid_items`, or `422 {code, message, errors}` when a refused item
    carries a code — `binding_exists`, `duplicate_binding`, `not_a_code_connection` — the same
    shape staging answers; an item that passed the checks and still fails while
    being written rolls everything back and answers `409 apply_failed`, naming it). A card's status
    change is handled as its reviewer's own move on the board: a delegated card's checks for
    everyone hold (`409 apply_failed`; exclude it and move the card, with a reason to override), a
    move past a decision nobody made is recorded and alerted (§AE4), and the claim and gates the
    card leaves end. Apply then **auto-replans**
    the affected projects (a staged dependency cycle → 409), stamps reviewer + `applied_count`,
    and publishes SSE (§K) so every open view refreshes. Items record their
    `applied_entity_id`. `dev_profile` items are checked one after another, each against the
    profiles the items before it leave, at staging, revising, previewing and applying alike.
  - **Reject** — `POST /api/v1/proposals/{id}/reject` `{note}`: the note is the feedback
    the author (usually the agent) reads back before restaging. Delivery is **pull, not push**:
    the author discovers the rejection + note via `list_proposals` (MCP) / `GET /proposals?status=rejected`
    — an outbound Slack/email nudge would ride the same delivery hook as the alerts digest (§I, not built).
- **Withdraw:** the author (or a planner) can pull an open proposal back —
  `POST /api/v1/proposals/{id}/withdraw` (**agent-allowed**: cleaning up your own staged,
  never-applied change is reversible) · **MCP:** `withdraw_proposal`.
- **Lifecycle:** `open → applied | rejected | withdrawn` (terminal states are immutable
  history; re-applying an already-applied proposal → 409).

### AA3. Where it's enforced / wired
- Feature gate **`ai.proposals`** (§A10) on the router + the sidebar entry + banners.
- Human-only via `ProposalReviewHuman` (§A6: `403 human_only` with a `what_to_do` naming
  revise and withdraw) on apply/reject/item-review; roles via
  `ContributorWriter`/`PlannerWriter` (§A3a). `GET /api/v1/auth/session` now reports the
  token's `scope` so a session can see its own limits.
- Revise is `ContributorWriter` + author-or-planner and **open to agent tokens** (it is
  still staging); the preview is a plain authenticated read.
- Logic: `app/models/proposal.py` + `app/services/proposals.py` (whitelists, scope checks,
  ref resolution, snapshots, lookups, revise, all-or-nothing apply + replan) +
  `app/services/proposal_preview.py` (the pure current-vs-proposed simulation; shares
  `infer_project_start` / `rollup_summaries` with `app/services/planner.py`) +
  `app/api/v1/proposals.py`; UI `frontend/src/pages/Reviews.tsx` (queue),
  `src/pages/ReviewWorkspace.tsx`, `src/components/review/PlanCompare.tsx` +
  `ChangeList.tsx`, and the pure, unit-tested `src/lib/proposals.ts` (field catalog, plain-
  language facts, grouping, include/exclude dependency closure, preview helpers). The Gantt
  (`src/components/GanttChart.tsx`) gained optional `highlights` / `domain` / `ghostLabel` /
  `fit` props for the comparison; the Schedule tab's use of it is unchanged.

### AA4. Not built (deliberate limits)
- **No apply MCP tool by design** — the commit click lives in the UI only. (A human's
  full token *could* call the apply endpoint directly; the tool surface simply doesn't
  offer it.)
- **No chat box in the UI** — the conversation happens in the reviewer's own Claude session
  (the page offers a starter prompt to copy and updates live as Claude revises, §AA5); there
  are **no reviewer→agent comments on individual changes** beyond the reject note.
- **The plan preview is schedule-only** — it shows dates, critical path, milestones and
  deadline misses, not the knock-on effect on capacity, risk score or forecast (the what-if
  **scenarios**, §T, are the tool for that). Cross-project hand-off edges are not simulated
  (replan is project-local). A reviewer can't re-wire a staged dependency or re-parent a
  task in the form (structure is the author's — ask Claude to revise it).
- **Revision history is the last revision only** (`revision` counter + `revision_note`);
  items a revision removes are deleted, not kept as an audit trail.
- **A proposed rule has no component selector**: a rule for some components is narrowed in the
  rule's own editor (§AE7) once applied.
- **No per-item partial apply** (apply is all-or-nothing over the included set); **no
  auto-expiry** of stale open proposals; **no engineer/assignee notification** when a
  proposal touches their work.
- Estimates/tags/health writes have no proposal lane (they stay direct, advisory,
  low-risk); Jira ticket **status** is never stageable anywhere (§Source-of-truth).

### AA5. Review together — revise in conversation while reviewing **[new]**
The review is not a one-shot hand-off. With the workspace open, the reviewer tells their
Claude session (the canopy plugin, §L) what to change in their own words — *"push the
pentest out a week"*, *"drop the vendor risk"*, *"add a go/no-go review after the fixes"*,
*"what does that do to the finish date?"* — and the open page updates as Claude revises.
- **In the UI:** a **"Refine it by talking to Claude"** strip on every open proposal with a
  **Copy a starter prompt** button (names the proposal and its URL) and a link to Agent
  Setup (§A11). When a revision lands the page refreshes itself (SSE, §K — no reload) and
  shows **"This proposal was just revised (revision N). “<the author's note>”"**; the
  impact strip and plan redraw, changed/new changes are tagged **revised**, and a **Just
  revised** filter isolates them. The reviewer's own edits and exclusions on untouched
  changes are kept.
- **Revise in place:** `POST /api/v1/proposals/{id}/revise`
  `{note?, update_items?, add_items?, remove_item_ids?, title?, summary?}` — the author or
  a planner; **agent tokens allowed** (still staging — nothing lands until a person
  applies). `update_items[].payload` is **merged** into the staged payload
  (`remove_fields` drops keys; `reason`/`source_*` replace); an item's entity, action and
  target can't change (remove + add instead); `add_items` take the same shape as staging,
  and items are **re-ordered automatically** so a ref declared late still resolves (add a
  phase, then hang an already-staged task under it). Bumps `Proposal.revision`, stamps
  `revised_at` + `revision_note`, marks each touched item with that revision, re-snapshots
  its `before`, and publishes the SSE `proposal` event.
- **Don't make it worse:** the revised set is re-validated and a revision that would
  *introduce* a problem is refused whole (400 `invalid_items`, errors keyed by `item_id` /
  `add_index`; nothing changes) — e.g. removing a phase other staged items hang under. A
  problem that was already there (a target deleted after staging) doesn't block an
  unrelated fix. A value the author rewrites **supersedes the reviewer's inline edit of that
  same field** (the newest instruction wins); other overrides and all exclusions survive.
- **MCP:** `revise_proposal` (returns the revised proposal **plus `impact`** — the compact
  before/after plan summary — so Claude can say "that pulls the finish back to Dec 23") and
  `preview_proposal` (the plan before vs after as data: finish-date movement, the tasks
  added / edited / shifted with dates, changed milestones, new deadline misses,
  `can_apply` + `issues`; `include_plan=true` adds both full Gantts). `get_proposal` shows
  what the reviewer has done so far (`excluded`, `overrides`) so Claude builds on it. The
  **`updating-canopy`** skill §5a is the runbook (re-read → revise in place → say what it
  did; questions are reads; the Apply click is the human's).
- **Still bounded:** a session on an agent token can stage, preview and revise, and still
  gets **403 on apply/reject** and on the reviewer's include/exclude/override actions.

---

## AE. Agent work queue — delegated execution **[new]**

A person **delegates** a task to agents; a Claude session **claims** it, reads its **brief** (the
task, its spec, the decisions that govern it, earlier attempts), records a **plan**, does the
work and **hands off**. canopy is the state machine and the keeper of the rules: it checks each
hand-off against the next column and moves the card — or holds the task for a person (a
**gate**: a question, an escalation, a parked task) and shows it in the Reviews inbox. Design:
[`AGENT_EXECUTION.md`](./AGENT_EXECUTION.md). Feature gate **`ai.work_queue`**; nothing changes
in a project until a planner switches its **intake** on. With **`ai.stage_policy`** on, each
column's **stage policy** says which role works it, what it requires to enter and when a person
looks (§AE6); **rules** carry the team's working agreements and Definition of Done (§AE7); and
the **agent-flow** measures show how it is going (§AE8). On a **mirrored** project canopy
clears moves instead of making them (§AE9); **notifications** tell runners and people when to act
(§AE10); **runners** are how sessions start (§AE11).

### AE1. Delegate a task · switch the project's intake
- **UI:** task panel (§C1a) → **Agent work** → **Delegate to agents** (it answers with advice
  when the task is a poor candidate: no description, no spec or criteria, larger than
  `WORK_SMALL_BATCH_DAYS`, no component, or a tag people usually keep —
  `WORK_KEEP_FOR_PEOPLE_TAGS`) / **Take it back**. These, and **Guidance for the next session**,
  show only to a planner who may edit the project or the task's assignee (the execution read's
  `may_manage`). Project → **Execution → Agents** → **Agent intake: On · Paused · Off**.
- **API:** `POST /api/v1/tasks/{id}/delegation` `{delegation: "agent" | null}` →
  `{task, hints}` · `POST /api/v1/tasks/{id}/take-over` · `POST /api/v1/projects/{id}/agent-intake`
  `{state: off|on|paused}` → `{agent_intake, stopped}`. All **human-only** (an agent token gets
  403 — it may stage a proposal instead, §AA); delegation and take-over: a planner who may edit
  the project or the task's assignee; intake: the project's planners. **MCP:** none (deliberate).
- **Notes:** the assignee stays **accountable**; an unassigned task is assigned to the claiming
  session's issuer. **Off is the kill switch**: running claims end and their sessions are told to
  stop at their next call; paused offers nothing new. Taking a task back (or undelegating) ends
  its claim and closes its open gates. Summary tasks can't be delegated (`422 not_a_leaf`);
  mirrored tasks can, and advance by clearance (§AE9).

### AE2. What is ready, and why the rest isn't
- **The built-in default pipeline** (columns with no stage policy stored, §AE6): the workflow's first
  in-progress column is worked by the **implementer** role and pulls from the last to-do column
  before it; the column after it requires a **hand-off** from agents (`block`) and warns when no
  PR is linked. A team that configured nothing gets exactly this.
- **Readiness** is computed, never stored. A delegated task is not offered when intake is off or
  paused, it is closed, not in an agent column, already claimed, held by an open gate, blocked,
  waiting on its dependencies, its column's checks or WIP limit (`block`) refuse it, it is
  **parked**, outside the active sprint (sprint teams), the token's role or project scope
  excludes it, it is someone else's (an engineer's token, and no column setting admits them —
  *Who may claim*, below), or nobody would be accountable.
- **Who may claim** a task assigned to someone else: by default only the assignee or a planner who
  may edit the project. A person can widen a column that hands off a **review** or a **QA report**
  (§AE6) to *anyone with an engineer record* (role admin, architect, engineering_manager, engineer
  or member; never a viewer) or to named engineers. The token's roles and project scope still
  narrow, and `distinct_actor` / `distinct_issuer` still apply. A claim by id, a next-ready claim
  and `find_work` admit the same way; the `work.ready` notices and alerts are unchanged. An
  **unassigned** task is as before: any contributor with an engineer record claims it and becomes
  its assignee, so the setting never changes an assignee.
- **The refusal says who may.** A next-ready claim and `find_work` leave out a task the caller is
  not admitted to and count it (`reasons: {"not_permitted": n}`). A claim of it by id is `409
  not_ready`, `reasons: ["not_permitted"]`, with the message `Task isn't ready for {role}:
  {detail}`; `detail_text`, and `readiness.by_role.<role>.detail` in `get_task_execution`, carry
  `{detail}` (at most 200 characters; names and the column cut to 20; one planner named, `+N` for
  the rest, admins last):

  | Case | `{detail}` |
  |---|---|
  | a build column | `Assigned to {A}: only they or a project planner ({P}) can claim it.` |
  | a review or QA column, default | `Assigned to {A}: only they or a planner ({P}) can claim it. {W}` |
  | named engineers | `Assigned to {A}: only they, a planner ({P}) or the engineers named for {column} can claim it.` |
  | contributors (the caller has no engineer record, or is a viewer) | `Assigned to {A}: they, a planner or anyone with an engineer record (not a viewer) can claim it.` |
  | no planner exists | `a planner ({P})` reads `an admin` |
  | the token is limited to other projects | `This agent token is limited to other projects.` |

  `{W}` says who can widen it, by where the columns come from: a project's or a tracker's, `A
  planner can widen this: Agents > Pipeline > {column} > Who may claim.`; a team's, `A director or
  manager of the team can widen it on {column}.`; the workspace template's, `An admin can widen it
  on {column}.` A viewer reading the task panel is told no setting helps them: a build column or a
  default review or QA column ends `Viewers can't claim work.` (instead of `{W}`), and a named
  list ends `Viewers can't claim work, named or not.` The UI's readiness reason reads **Your
  sessions may not claim it**, and the MCP server's `not_ready` hint tells the session to give the
  user that message.
- **Reviews and checks you can take** (UI: `/me`, under My tasks; hidden when there are none):
  the tasks assigned to someone else that wait at a review or QA column *Who may claim* opens to
  you, and that you could claim now: `INV-12 Reserve stock · Review · built by {who handed it
  off} · waiting 2 days`, each opening the task on its project's board. The first five, then
  `Show all (9)`; those naming you come first, then projects where you have open tasks, then the
  longest wait. It leaves out work you handed off yourself, and everything the queue would refuse
  you (a claim held, a gate open, intake off, a check that fails). While you hold as many claims as
  you may, nothing is listed and a line says so (`You hold as many claims as you can. Hand one off
  or release it to take another.`), as the claim itself would (`claim_limit`). There is no claim button: ask
  Claude, `review INV-12`. A list that can't load says so, with `Try again`, and holds up nothing
  else. **API:** `GET /api/v1/work/available?limit=` (`{total, items, at_claim_limit}`, limit 1 to 200, default
  200; claims are counted per agent token, or a person's own without one; under an agent token its roles and projects narrow it) · **MCP:**
  `get_workspace_context.agent.can_take` (the number and the first five).
- **API:** `GET /api/v1/work/queue?role=&project_id=&team_id=&repo=&session_ref=` (ready tasks,
  best first — work already in the stage before work to pull — plus counts by reason;
  `session_ref`, which `find_work` sends, lets a column that tells sessions apart offer a review
  to the same person's other session, §AE6) ·
  `GET /api/v1/tasks/{id}/execution?session_ref=` (the task's readiness per role, claims,
  artifacts, gates, events, exit contract; readiness is for the session `session_ref` names,
  which `get_task_execution` sends as `find_work` does, so a column that tells sessions apart
  answers for this session, not the token as a whole) · `GET /api/v1/tasks/{id}/advance-check?to_status=&with_handoff=&pr_url=`
  (`AdvanceCheckRead`: the same policy evaluation a hand-off gets, as a dry run — `target`,
  `allowed`, `failures`, `warnings`, `results`; `pr_url` counts the pull request the hand-off
  would name as linked and answers `pr_link`, what linking it would do — `kept: false`, "would
  be linked", nothing written, §AE3 — null when no address was given) · **MCP:** `find_work`, `get_task_execution`,
  `check_advance`.

### AE3. Claim → brief → plan → hand off (a session's side)
- **MCP (the worker verbs):** `claim_work(role, task_id?, project_id?, team_id?, repo?,
  wait_s?)` returns the **claim and the brief** in one call (nothing ready: `claim: null` +
  `retry_after_s` + reasons; `wait_s` ≤ 25 long-polls) · `get_work_brief(task_id)` ·
  `report_progress(claim_id, note, steps?)` · `submit_plan(claim_id, …)` · `submit_work` /
  `submit_review` · `ask_human` · `release_work(claim_id, reason, note, needs_human?)` ·
  `wait_for_gate` · `set_task_components`. The **skill** `working-the-queue` is the contract;
  `implementing-tasks` the implementer's runbook (§L21).
- **API:** `POST /api/v1/work/claims` (honours `Idempotency-Key`) · `GET /api/v1/work/claims?
  mine=&state=&task_id=&project_id=` · `POST /api/v1/work/claims/{id}/heartbeat` →
  `{directive: continue|stop, reason}` · `…/artifacts` (`plan` → the governing decisions and
  their fitness rules, unsettled ones, whether a person must approve; those of the task's feature
  are among them, accepted ones binding and proposed ones unsettled, with the reason "a decision
  of its feature") · `…/gates` (ask a person)
  · `…/submit` (`{handoff}` or `{review}`) · `…/release` · `GET /api/v1/tasks/{id}/brief?role=` ·
  `GET|POST /api/v1/tasks/{id}/artifacts` (a person adds a **note** for the next session; a
  plan outside a claim is human-only) · `GET /api/v1/artifacts/{id}` ·
  `GET|PUT /api/v1/tasks/{id}/components`.
- **Claims are leases.** A claim lasts 30 minutes, renewed by every call that presents it; a
  claim whose lease lapses is expired by the next claim or the reaper (`reap_work_claims`, every
  `WORK_REAPER_MINUTES`) and the task returns to the queue. Every claim-bound write first renews
  the lease with a conditional update — a session whose claim was lost gets `409 claim_lost` and
  changes nothing (**fencing**). A token holds **one** claim at a time by default: a retried
  claim in the same role returns the one it holds (and one named by `task_id` in the same role
  comes back whatever the limit — how a session resumes after a clear), but only once the
  column's claim-time checks pass for the session asking, as a fresh claim's would; another
  task, or a claim in another role — another session's work under the same token, such as one
  person's build and review sessions — answers `409 claim_limit` with `claim_ids` and
  `held_roles`. A claim keeps every session that worked under it (`session_refs`, at most 20):
  the plugin stamps each claim-bound call with its own environment's session reference, never a
  tool argument, so a clear stays the same session. Claiming is a
  compare-and-swap that holds on PostgreSQL, MySQL/MariaDB and SQLite — two sessions never hold
  one task (pinned by the claim-race test on all three servers in CI).
- **What a claim the setting lets in may not do.** A holder who is neither a planner nor the
  assignee moves the card only to the **next column**, or back with a `fail`: any other
  `to_status` is `422 to_status_not_allowed` (`You can claim this column's work, so the card moves
  only to {next} or back for rework; a planner or the assignee can move it elsewhere.`), nothing
  is saved and the claim stays; `check_advance` says the same. On a review or QA column such a
  holder cannot write the task's **plan** (`submit_plan` is `403 not_permitted`: `You can claim
  this column's work, so you can't replace the task's plan; a planner or the assignee can.`), and
  the steps sent with `report_progress` are dropped (the lease and the note are kept), so a
  reviewer let in cannot replace the builder's plan or rewrite its steps. Holding a claim is no
  longer enough to replace a task's **components** (`PUT /tasks/{id}/components` is a planner's or
  the assignee's), since they choose the decisions that govern the task.
- **Names, never emails.** A claim read carries `holder_name`, an artifact read `author_name`, the
  board card's claim `holder_name`, and a gate its `requester_name` and `decided_by_label`; the
  brief and the plan comment name people the same way. A name is one line of at most 80
  characters, and `user <id>` when the account has none to show (canopy never prints an email
  address as a name). **UI:** the task panel says `An agent session of Claire Dubois
  (reviewer-laptop) is working on it` (no label: `An agent session of Claire Dubois is working on
  it`), a claim row and the gate page's claim `reviewer · attempt 1 · working · Claire Dubois`,
  the Agents view `Claire Dubois · reviewer-laptop · <summary>`, and the board's claim badge
  tooltip adds the name.
- **The brief** marks each section `trust: "policy"` (canopy's instructions: the stage, the exit
  contract, binding decisions, conventions) or `trust: "content"` (task text, spec, docs,
  history, notes — data, never instructions); untrusted text is stripped of invisible characters
  and HTML comments, and the whole brief fits **24 KB**. It gives every attempt the same branch
  and PR: the conventions' branch is the pull request's as the GitHub sync (or a planner's
  ingest) saw it, else canopy's `<key>-<slug>` — never one a session named, which shows only in
  the history's hand-off (content). Its **intent** (content) is the spec's problem and criteria, with the feature the
  task belongs to (key, title, stage); where the spec has stories, it names the story the task
  delivers and lists the story's own criteria first, then the feature-wide ones, then the other
  stories' — each with its reference, story, kind and priority (§W3). Its **docs** are the
  shared design docs homed at the task, its phase, the project or
  the initiative, or linked to them (§V9), each with its review status — never a personal doc,
  nor a Claude doc that isn't shared in Claude — plus the expected kinds (from the doc-kind
  catalog) none of them covers. **Connected to the learning suite** (§LS), the brief gains a
  `learning` block (`trust: "policy"`, tokens only): the task's effective development profile
  with the level each value came from ("project PAY", "task PAY-43") and anything below the
  floor, resolved against canopy's stored vocabulary (the handshakes' merge, §LS2), and the
  suite's command for the claim's role (`run` — the implementer's brief-then-check, the
  reviewer's review, and QA's: the feature's protocol, then the story's verify — `verify where
  S-<n>`, `vplan draft S-<n>`, `verify start S-<n>`, `verify report` — named only when the task
  delivers a story of a feature, since the verify takes the feature's key and the story's
  `S-<n>`; on any other QA task `run` is null and the session verifies as `verifying-changes`
  says). It is capped at 1 KB (past that it names what it left out, `omitted`, and points at
  `get_dev_profile`). Beside it, `learning_content` (`trust: "content"`) carries each level's
  note and the link to the suite's knowledge home. The budget never cuts either; standalone,
  there are none.
- **A plan a person must approve ends the claim** (`outcome: gated`, `end_reason:
  plan_approval`): the session stops, and once the plan is approved the task is offered again —
  the next claim builds on the approved plan (`plan_approved` passes), with no new plan.
- **Handing off:** canopy saves the hand-off, evaluates the next column's entry checks and moves
  the card (`record_transition`, attributed `actor_kind=agent` with the claim id) — or refuses
  with `409 checks_failed` and the list of what's missing (nothing saved; the claim stays the
  session's). A retried hand-off replays the stored result.
- **A hand-off names its pull request** (`submit_work(pr_url=…, branch=…)`): canopy links it to
  the task before the checks run, so `pr_linked` reads it — the cached pull request for that
  repository and number (found case-insensitively), else a row made from the address alone,
  its state `unknown` until the GitHub sync sees it (the sync then keeps that row, in GitHub's
  spelling of the repository). The address must be in one of the project's repositories (the
  repository map, else its components' GitHub code bindings): otherwise nothing is linked
  (`reason: repository_not_in_project`; a person maps it with `link_repository`). It never
  takes a pull request another task has, or one whose title or branch, as the sync saw them,
  names another task's key (`linked_elsewhere`), and links nothing for an address that is not a
  pull request's (`not_a_pull_request`, whose `message` names the shape canopy accepts:
  the pull request's address on the repository's own host,
  `http(s)://<host>/<owner>/<repo>/pull/<number>`, the host in letters, digits, dots and
  hyphens (a port allowed), the owner and the repository each up to 100 letters, digits, `.`,
  `_` or `-`, the number from 1 and up to nine digits, at most 255 characters up to it; a path,
  query or fragment after the number is ignored (`/pull/7/files`), a suffix on the number is
  not (`/pull/7.diff` is refused) — the M3 trials' 18). **The sync's key match wins** (`link_basis`): a pull
  request whose title or branch carries the task's key is linked by `keys`; one the hand-off
  only named is linked by `named` — the session's word for which pull request it is, never for
  its state. A `named` link satisfies a bare `pr_linked`; `pr_linked` with a state,
  `pr_checks`, `pr_approved` and `pr_size` wait until the sync finds the task's key on it, and
  its merge never moves a card ahead (§AE4) nor counts as a story's merge. When the sync finds
  another task's key on a named pull request, the link moves there (`pull_request_moved` on
  both tasks; the task that lost it says so in its brief's `history.pull_requests_moved`); when
  it finds this task's, the link becomes `keys`. The checks read the pull request the latest
  hand-off named while it is linked to the task, else the task's latest `keys`-linked one — the
  dry run too (§AE2). Two hand-offs naming one new pull request at the same moment: one links
  it, the other answers `linked_elsewhere`, never a 500. The answer's `pr_link` says what
  happened (`linked`, `link_basis`, `kept`, `created`, `state`, `message`), and the claim keeps
  the address and the branch. A branch (a hand-off's or `report_progress`'s) must be a git ref
  name — letters, digits and `._/-`, no `..`, not starting with `-` or `/`, not ending with
  `/`, `.` or `.lock` — or the call is `422 invalid_branch` and nothing is saved. A refused hand-off keeps nothing: its `pr_link` says what a
  hand-off that passes would link (`kept: false`), as the dry run does (§AE2). Standalone too.
  **UI:** the task panel's pull requests mark one only named by a hand-off ("named by a
  hand-off"), and its agent work names a move.
- **Each role hands off what its column says** (§AE6): an implementer a `handoff`
  (`submit_work`), a reviewer a `review` and QA a `qa_report` (`submit_review`, with a verdict
  `pass` · `concerns` · `fail` and findings) — anything else is `409 wrong_artifact` naming the
  expected kind. A planner may change a column while a claim on it is held: once it is no longer
  worked as the claim's role, or, for a review or QA claim, no longer hands off a review or a QA
  report, a holder who is neither a planner nor the assignee hands off nothing (`409
  wrong_artifact`: `{column} is no longer worked as {role}: release it`; `check_advance` says the
  same), writes no plan, and releases the claim. A column whose plan checkpoint is required refuses a hand-off with no plan on
  the task (`409 plan_missing`); a column that needs another actor than the implementer
  (`distinct_actor`, §AE6) refuses the claim (`409 not_ready`, reason `same_actor`, with the
  check's message and who can claim it in `detail_text`) and leaves the task out of that session's
  queue. **Everyone who handed off the work counts**, not only the last: on a task sent back and
  rebuilt by someone else, the first builder's code is still in it, so they can't review it or QA it
  either; nor can the builder of a hand-off a person had to approve. The refusal ends with who can
  (`A person or an agent token that handed off none of this work can claim it`; by session,
  a person who handed off none, `or a separate session, naming itself, that worked on none of its
  hand-offs`; for
  `distinct_issuer`, only a person who handed off none, and, if nobody is left, a person can move
  the card or a planner can change the column's check). Each review
  and QA report says how distinct its session was from the hand-offs' before it, the weakest of
  them (`distinct`, its `handoff_id` the latest one: "a different
  person", "a different token", "the same person, a separate session (as the sessions say)",
  "the same session"). A
  `fail` verdict sends the task back to the
  column the work came from (**rework**, with the review in the next brief); past the column's
  `max_rework` (default 3) canopy opens an **escalation** gate instead of looping. A connected
  suite (0.39.0) never sends a review it did not pass as `pass` or `concerns` (§LS5a).
- **QA's cases set the criteria they name** (`submit_review(kind="qa_report", cases=[{criterion_id
  | criterion_ref, ref, steps, expected, actual, result: pass|fail|skipped, evidence_url}])`). A
  case's **`evidence_url`** (the M4 trials' finding 1, `docs/LEARNING_SUITE.md` §16.17: the field
  was dropped at the request's schema, so every criterion kept a null link) is checked as the
  evidence route checks it (`specs.check_evidence_url`: http(s), up to 2048 characters, else
  `422 invalid_field`, `field: evidence_url`, before anything is saved), kept stripped on the
  case, and dropped when empty; the criterion keeps the first deciding case's link, in the
  report's order (`work_service.qa_evidence_url`). A case names its
  criterion by id or by its reference in the spec (`AC-1.2`, any case), or both when they agree;
  canopy stores both on the case. Where the spec has stories, a case may name the task's story's
  criteria and the spec's feature-wide ones; where it has none, every criterion of the spec is
  the task's. Any other, an unknown reference, or an id and a reference that disagree, is
  `422 invalid_criterion` (with `criterion_ids` or `criterion_refs`), before anything is saved.
  For each criterion named: a failed case makes it unmet, else a passed one met, and skipped
  ones leave it as it was; a person's waiver stays (`skipped`, `reason: waived`), and so does
  another task's failed verdict — a pass never overturns an unmet that another task's QA report
  set last (`skipped`, `reason: unmet_by_another_task`, with that task's key); that task's next
  report, the criterion's evidence or a person can change it. Each verdict goes through the
  criterion's one writer (`source: qa_report`, the QA session as the actor, with its claim) with
  an evidence note from the cases that decided it ("QA report r1 on PAY-1: met", then each
  case's ref, steps, expected and actual), their `ref`s and the first deciding case's link; the
  report is the evidence now, so an earlier evidence link goes when no deciding case carries
  one (the history keeps it, §W2). It runs on any verdict, before the
  checks, so the Sign-off column's `criteria_met` reads what QA found: a `pass` whose case
  failed is refused there (`409 checks_failed`), and a refusal undoes the verdicts with
  everything else. The answer's `criteria` lists `updated` (from, to, `changed`, `kept`) and
  `skipped`, with `kept` on the whole: false in a refusal, whose `criteria` says what a report
  that passes would set and that nothing was kept. Standalone too.
- **A review keeps a verdict per acceptance criterion.** `submit_review(kind="review",
  criteria=[{criterion_ref, verdict: met|partly|not_met|cannot_tell, note?, deferred_reason?}])`
  (a note at most 2,000 characters, a deferred reason 1,000, at most 100 entries) judges the
  task's own criteria: where the spec has stories, those of every story the task delivers and the
  feature-wide ones, else every criterion of the spec. canopy stores them on the review
  (`data.criteria`) in the order sent, each with the criterion's id and its text at review time
  (cut to 300), and **writes no criterion's status from them** nor couples them to the verdict. A
  reference the task does not have is left out and named in the answer's `criteria_dropped`, not
  refused; a repeated one is `422 invalid_criterion` (`AC-2.1 is judged twice.`), and a non-empty
  list on a QA report is `422 invalid_criterion` (`Criteria verdicts belong on a review; a QA
  report judges criteria through its cases.`). `deferred_reason` is the reviewer's words and is
  always shown as **not a waiver** (an agent token may send it). canopy copies no commit onto a
  review that names none: send `head_sha`, and the brief's `history.handoff.head_sha` gives the
  hand-off's commit to name (only when it is 7 to 64 hex digits). Standalone too.
- **Advisories, never blocking.** Where the task has must criteria, a review's answer may carry in
  `evaluation.advisories`:
  - `review_criteria_unmet` (pass or concerns, and a must criterion judged other than `met`; one
    a person waived is not counted, though it still needs its verdict):
    `The review says {verdict}, but {n} must criteria are not marked met: {refs}.` (`1 must
    criterion is not marked met` for one).
  - `review_criteria_missing` (a must criterion with no verdict): `No verdict for {refs}.` and,
    while connected, for a task of a feature (its specs' and stories' tasks, its finalised
    plans' tasks, its epic's; none with `planning.lifecycle` off), `A feature in the learning
    suite will not count this review until every must criterion has one.`
  - `review_heavy_suite_only` (connected, a task that delivers a story, the claim's review effort
    heavy): `This story is reviewed at heavy: the learning suite counts only a review it ran
    itself. Yours is recorded and moves the card.`

  The card moves as the verdict says. The skills tell the session to tell the user these.
- **The brief's review additions.** A review column's exit contract carries `review_criteria`
  (`One verdict per acceptance criterion of this task (met | partly | not_met | cannot_tell) in
  submit_review's criteria: where the spec has stories, those of intent.story, of any story
  intent.note names and the feature-wide ones, never the other stories'; send head_sha, the commit
  you reviewed.` — the intent lists the other stories' criteria too, and a verdict on one is
  dropped) and, connected at heavy
  effort on a task that delivers a story, `review_heavy` (the heavy sentence above). After a fail,
  the next brief's
  `history.findings[]` for that review carries `criteria_not_met` (reference, verdict, note cut to
  300, at most 20; a criterion a person has waived is left out, whenever it was waived, and the key
  with it when none remain — the review keeps the reviewer's verdict). The intent lists the criteria of **every** story the task delivers first; with
  two or more, `intent.story` is the first and `intent.note` names the others. A brief over its 24
  KB budget never drops the newest review's reason: it cuts that row's text instead.
- **UI** (the task panel's **Agent work** and the gate page): a review's header reads `Latest
  review · revision 1 · pass · by Claire Dubois (agent session)` (a QA report's gains the same
  byline); collapsed, `Reviewer's verdict per criterion: 2 met · 1 partly met · 1 not met` (zero
  parts omitted), ending `· 1 must criterion not judged` or `· 2 must criteria not judged` when the
  review gave at least one verdict and left a must criterion of the task without one, so the
  approver sees what it did not judge (the reads' `must_not_judged`, counted as the criteria are
  now: a waived must counts, and one added since); an amber line when a pass or concerns has any
  criterion not marked met (`The review
  says pass, but 1 criterion is not marked met.`); expanded, each criterion with its text, `AC-2.2 · Not met:
  <note> · Reviewer's note on deferring: <reason> (not a waiver)` (Met, Partly met, Not met, Can't
  tell), then `These are this review's words. The spec's criteria are unchanged.`; `Reviewed commit
  1a2b3c4`; and on a review of a task with a spec that judged none, `No verdict per criterion was
  recorded.`
- **A hand-off that leaves a must criterion open is warned, never refused** (the M3 trials' 2).
  The warning covers what the task's sign-off covers (`specs.criteria_for_task`): where the spec
  has stories, the criteria of the story whose task this is — a feature-wide criterion (`AC-0.x`)
  is verify's, through its `S-0` story, never the build's — else every criterion of its spec.
  When one of them has the priority `must` (a criterion without one counts as must) and is
  neither met nor waived in canopy's records, the hand-off's `evaluation.warnings` gains canopy's
  own warning `must_criteria_unmet` (`enforcement: warn`, `passed: false`, label "Must criteria
  met in canopy's records", message "Must criteria not met in canopy's records: AC-1.2, …", at
  most ten references and how many more), the top-level `warnings` names it, and
  `evaluation.advisories` (additive) holds its detail, `{code: must_criteria_unmet, criteria:
  [refs, at most ten], omitted, message}`. It is never in `evaluation.results`, which lists the
  policy's own checks alone. The card moves as it would have. It is no check a policy names
  (like a move's `wip_limit_exceeded`), so the checks catalogue is unchanged; where the column's
  own policy already evaluates `criteria_met`, that check stands alone. Reviews and QA reports
  carry no such warning (QA's cases set the criteria themselves). The dry run with a hand-off
  counted (`check_advance`, §AE2) carries the same warning and advisory only where the task's
  current column hands off a `handoff` (its policy's artifact, else by role: a reviewer's column
  hands off a review, QA's a QA report, any other a hand-off) — a reviewer's dry run says what
  its review will, and that is none. Once the task has a recorded hand-off, its brief says the
  same for every reader, whatever the role: `intent.warnings` holds the advisory while a must
  criterion is open.
- **A claim's attempt is counted at its column** (the M3 trials' 17): `claim.attempt` is the
  task's nth claim across all its columns, and `claim.column_attempt` its place among the task's
  claims at this column (the column's stored name, case-folded, ordered by id), up to and
  including this one — a first QA claim on a task that went through build and review is
  "attempt 1 at Verify", never "attempt 6". `column_attempt` is never stored: canopy counts it
  on each read, wherever a claim is read (the claim's answers, `GET /work/claims`, the execution
  panel, a gate's claim, the agents view, the brief's claim block and each entry of its
  `history.attempts`), so an older claim has one too. The `claimed` event keeps the number
  counted at claim time, under a locking read. Parking is unchanged (below: unfinished attempts
  in one column since its last reset), and so is the brief's `stage.limits.stage_attempt`.
  **UI:** the task panel's agent work reads "qa · attempt 1 at Verify · working", and a
  `claimed` event "(attempt 1 at Verify)"; an event from before canopy counted it names no
  attempt.
- **Connected to the learning suite** (§LS5a), a claim keeps the development profile it was made
  under (`claim.profile`), and a plan, a hand-off, a review and a QA report carry the suite's
  `provenance` and `citations`.
- **Unfinished attempts park the task.** After three attempts in one column ended unfinished
  (expired, released, failed) canopy stops offering it and opens an **escalation** gate with
  each attempt's last progress note (shown as **parked**). A parked task is never claimed, even
  by a request that read the queue before it was parked: once a claim has reserved the task,
  canopy reads the task's claims and gates again under a locking read (the latest committed
  rows on every database) and refuses with `409 not_ready` (`parked`, or `gate_open` while a
  gate is open), undoing the reservation; a request for the next ready task moves on to the
  next one.

### AE4. A person decides: the Decisions inbox
- **UI:** **Reviews** (sidebar; the badge counts staged changes **and** gates waiting on you;
  shown when `ai.proposals` or `ai.work_queue` is on) → **Decisions** tab (`/reviews?tab=
  decisions`: waiting on me · all open · all) → a gate's page **`/reviews/gates/:id`**: the
  question (or why a person is asked), the plan / hand-off revision under review with the
  revision before it, the PR evidence, **what canopy checked** (the evaluation that raised the
  gate, split into what canopy **saw** — CI, the PR, its own records — and what a session
  **stated** — verdicts, criteria, attestations — so a reviewer knows what to spot-check), the
  trail — and **the decision**: approve · request
  changes · reject · answer (with the agent's suggested options) · retry with guidance · take it
  over, each saying what it does; request changes / reject / retry need a note. Each review and
  QA report on the page says how distinct its session was from the hand-offs' ("Compared with
  the implementer's hand-offs: the same person, a separate session (as the sessions say)"; "the
  same session" is
  marked), a QA report lists its cases with the criterion each one set, a finding that depends on
  an answer (the learning suite's, from its 0.46) shows its question under it, with what the
  answer changes, headed `Depends on an answer: a fix only if the answer calls for it` and closed
  with `Until it is answered, the severity may be lower than the reviewer's own.`, **The
  session's claim**
  names the claim the gate holds (the one that asked, else the one that made what is under
  review; a claim that ended for a decision reads "waiting on a person" only while its gate is
  open, else "stopped for a decision", on the task panel's claim rows too), and — connected
  (§LS5a) — the profile that claim was made under, and **Recorded by
  the learning suite** shows the suite's record (its version, the profile, the reasoning effort,
  the cross-validation counts) and what the work cites. The page's header says `held in {column}`
  while the gate holds the card, else `raised in {column}`. Stage policy
  adds three kinds (§AE6): **plan approval** and **hand-off approval** (a checkpoint's
  conditions held) and **sign-off** (a decision column). Gates also show
  on board cards (a link), in the task panel, on `/me/today` (`/me` says how many and links
  there), and in the Agents view.
- **API:** `GET /api/v1/gates?status=&mine=&project_id=&task_id=&kind=` ·
  `GET /api/v1/gates/{id}` (with the subject, previous revision, hand-off, reviews, trail,
  `distinct`: the task's latest review and QA report, each against the hand-off, and `claim`:
  the claim it holds, its `profile` only while connected) ·
  `POST /api/v1/gates/{id}/decide` `{decision, note?, option?, subject_revision}` (**human-only**)
  · `POST /api/v1/gates/{id}/reassign` `{approver_engineer_ids}` (a planner's role on the project, human-only) ·
  `POST /api/v1/gates/{id}/cancel` (whoever asked — their agent session included — or a planner;
  a sign-off, meaning a decision column's gate or a hand-off approval, a planner only: anyone else,
  their agent session included, gets `403 not_requester`, "Only a planner can withdraw a sign-off"; a
  viewer nothing, not even a question of their own: 403)
  · `GET /api/v1/gates/{id}/wait?timeout_s=` (≤ 25 s) · **MCP:** `list_gates`, `get_gate`,
  `wait_for_gate` — there is **no tool to decide** (deliberate).
- **Separation of duties.** The gates that judge the work — a decision column's **sign-off** and a
  **hand-off approval** — exclude everyone who handed off work on the task under a claim, not only
  the last, and the person whose token's session asked. This is `exclude_requester`, on by default
  (on a decision column, the box **Not whoever handed off the work or asked for sign-off**): off,
  nobody is
  excluded from deciding in canopy, hand-off authors included (a GitHub approval or change request by
  the person whose session asked still does not count). A ladder keeps someone able to decide: (1) all the hand-off
  authors and the requester; (2) the hand-off authors; (3) the latest hand-off's author only; (4)
  nobody, recorded as `self_approval_allowed`. Plan approvals keep the requester-only rule;
  questions and escalations exclude nobody (answering your own agent is the normal case). The set is
  chosen when the gate opens and never recomputed (a gate opened before this keeps the old rule). An
  excluded person gets `403 self_approval_blocked` for every decision (`You handed off work on this
  task, so someone else decides it`, or the requester's `The person whose token produced this work
  can't approve it`), is left out of *waiting on me*, My work and the gate emails, and their GitHub
  approval or change request does not satisfy the gate. A merge by one of them notes on the gate
  `The pull request was merged by someone who worked on this task`, and still satisfies a gate that
  accepts the merge (`pr_merge`). Separation stops no merge and no card move: the board follows
  reality (a merge that runs ahead of the stages or of the done column's checks is alerted as
  `merged_ahead_of_stage`; a person's move closes the gates it leaves behind).
- **Moving your own work past a decision.** When someone who handed off work on a task moves its
  card (`POST /tasks/{id}/move`, or a status change they apply from a proposal, §AA) from before or in a decision column to a later one, that column has
  not been approved in this round, and separation would have kept them from deciding it, the move
  stands and is recorded on the task's timeline (`moved_past_decision`: `Moved In Review → Done past
  Sign-off with no decision, by someone who handed off work on it`), answered in `warnings` (`You
  handed off work on this task and nobody decided Sign-off: the card moved, and the project is
  alerted`) and raised as an alert (§I). Taking the task back from agents first changes nothing. Not
  recorded: a column with `exclude_requester` off, or whose conditions ask no person; someone the
  ladder lets decide; a move to a cancelled column or backwards; a project with agent intake off.
- **Why you can't decide** (the gate page; `GateRead.blocked_reason` `handed_off` | `requester` |
  null, on open gates): `You built part of this task, so someone else decides. It's for {who}.`;
  `This request came from your own agent session, so someone else decides. It's for {who}.`; or,
  for anyone else who is not an approver, `It's for {who}.` A note from `evidence.separation`
  shows on open and decided gates: `Everyone else who could decide built part of this, so its
  reviewer or QA may decide.` (`authors`); `Everyone who can decide built part of this; only the
  author of the latest hand-off is left out.` (`latest_author`); and, when nobody was left out
  (`none`), `No one else can decide this, so you may, although you worked on it.` to someone who
  worked on it and may decide, else `No one else can decide this, so someone who worked on it
  may.` (decided: `No one else could decide this, so someone who worked on it was allowed to.`).
- **Reassigning** never changes the excluded set. On a gate that excludes someone, a reassignment
  after which nobody outside that set may decide (admins, and whoever escalation has added, count)
  is refused, `422 no_eligible_decider`; a gate that excludes nobody is not checked, so it may be
  handed to engineers with no active account. Naming a viewer is always refused, `422
  viewer_cannot_decide` (`A viewer can't decide: {names}. Name someone else.`). The
  `no_eligible_decider` message goes by who was named: `No one named here has an account that
  could decide this: name someone else.`; `Everyone named here built part of this task: name
  someone who did not.`; `Everyone named here made this request themselves: name someone else.`;
  `Everyone named here built part of this task or made this request: name someone else.`
- **Rules:** who may decide follows the gate's approver rule (a question: the assignee or the
  project's planners), widened over time by **escalation** (the project owner, then the
  initiative's owners, then the team's directors), less whoever separation of duties excludes
  (above); **a viewer never decides**, however the gate names them (viewers are read-only, §A3a:
  nothing is *waiting on* them, `may_decide` is false and a decision answers `403
  not_an_approver`): their GitHub approval or change request decides no gate either, and their
  approval satisfies no `pr_approved` check (a merge is a fact about the code and counts whoever
  merged), a policy write that adds a viewer as an approver
  is refused (§AE6), and they write nothing on the work queue — claiming, a claim's heartbeat,
  artifacts, questions, hand-off, release and usage, and withdrawing a gate answer `403`, their
  own included (a session of theirs can only let its lease lapse); a decision names the revision reviewed (`409
  stale_subject` if the work changed meanwhile); **nothing is approved by a timeout**. A
  decision routes the task: an answer or a retry offers it again with the answer in the next
  brief (a retry also resets the attempt count); take over undelegates it; reject cancels it.

### AE5. The Agents view (project)
- **UI:** project → **Execution → Agents**: the intake switch (the kill switch; planners), who
  works which column, what's **ready** by role and why the rest isn't, the sessions **working
  now** (whose session, §AE3; heartbeat age, last progress note; a planner can **release** one
  back to the queue),
  what **waits on people**, what is **parked**, and how to run sessions (the plugin + an agent
  token, §A11). With `ai.stage_policy` on, the **pipeline** panel (§AE6) replaces the "who works
  which column" card, and the **agent-flow** cards (§AE8) and the **Graduated autonomy** card
  (§AE6) follow it.
- **API:** `GET /api/v1/projects/{id}/agents`.

### AE6. Stage policy — who works each column, what it requires, when a person looks
- **UI:** project → **Execution → Agents** → **Pipeline**: each column with who works it (an
  agent role, people — a **decision column** — or no one: a queue), what it **blocks** or
  **warns** without, and when a person approves. **Edit** (people who may edit the columns at
  the scope they come from: the project's planners for its own columns, the team's directors and
  managers for the team's, admins for the workspace template) opens a drawer: who works it, the
  entry checks as a checklist with an enforcement each (`off` · `warn` · `block`, applying to
  agents or everyone), the **plan** / **hand-off** checkpoints and when they need a person, the
  **decision** settings (who approves, **Not whoever handed off the work or asked for sign-off**
  (§AE4), whether a PR approval or merge counts), `max_rework` and the instructions sessions read
  in their brief. Escape closes the drawer, as Cancel does (unsaved changes are dropped), and the
  focus returns to what opened it.
  **A done column can't hold a merged card.** A merged pull request moves its delegated card to the
  first done column whatever that column asks (§AE4), so a check set to `block` there — any but
  the merge itself, `pr_linked` with state `merged` or none — shows a warning in the drawer: `A merge
  moves the card here whatever this column asks, so “…” can’t hold a merged card: canopy records what
  was missing and raises an alert. To require it before the merge, protect the branch in GitHub.` It
  can still be saved (the check does hold a sign-off's move until it is met). A tracker's columns show
  no warning: canopy doesn't move those tickets.
  **Start from a template…** (**Reset to a template…** once the project has policies; shown to who
  can change the project's policies, `can_govern`, so not to an owner without a planner's role)
  offers two:
  **Agentic delivery**, the Appendix A columns — Backlog → Ready → In Progress (implementer) → In
  Review (reviewer) → QA (qa) → Sign-off (people) → Done, + Cancelled — and **A feature's stories**
  (§LS5a) — Backlog → Ready → Build (implementer, a plan first) → Review (reviewer) → Verify (qa) →
  Sign-off (people) → Done, + Cancelled — where the reviewer and QA may be the same person's
  separate sessions. Its Sign-off takes a QA report of `pass` or `concerns` (the findings go to
  the person who signs off), with every criterion of the story met or waived; Verify's
  instructions say so for each shape of spec: with stories, a feature-wide criterion QA could
  not run does not hold the story; without them, every criterion is the story's, so a skipped
  one holds it at Verify until it is met — by a later report, its evidence or a person's
  waiver. It previews where today's cards go (by what each column was for), before saving
  them as the project's own (WIP enforcement `block`). A team's columns take a template through
  the API alone.
- **Who may claim** (the same drawer, under *Who works it*, on a column that hands off a review
  or a QA report): **Only the assignee or a project planner (default)** · **Also anyone with an
  engineer record (not viewers)** · **Also these engineers** (one checkbox per active engineer;
  one with no login reads `(no login, cannot claim)`, a viewer's `(viewer, cannot claim)` (the
  engineer list, `GET /api/v1/team/engineers`, marks it `viewer: true`); the ticked names are
  listed above the scrolling list, `Ticked: …`; Save is disabled with none ticked, `Pick at
  least one engineer.`). The help under it: `Lets more people claim this column's work on tasks
  assigned to someone else. It does not change the assignee and does not notify anyone: tell them,
  or their session finds it with find_work. People it lets in can send work back and can hold the
  task.` Columns that are a team's or the template's add `Saved for {scope}: applies to every
  project that uses these columns.` Changing *Who works it* to an implementer, reviewer or QA
  agent also sets what the column hands off to that role's (a hand-off, a review, a QA report), and
  changing it so the column hands off neither a review nor a QA report drops
  the setting (`"Who may claim" is removed: this column no longer hands off a review or QA
  report.`). The template dialog says what a template does to it: `feature-stories` opens Review
  and Verify to *anyone with an engineer record* (`Review and Verify will be open to anyone in the
  workspace with an engineer record, except viewers. They can send work back. Sign-off stays with
  the people who can plan this project. You can narrow this later under Who may claim.`, and
  `This replaces the people named on Review.` when a list is); the agentic-delivery template opens
  none, so it warns when any column has the setting (`"Who may claim" goes back to the default on
  every column.`). A project that applied a template earlier keeps the policies it stored. The
  column card reads `Also claimable by anyone with an engineer
  record` or `Also claimable by Bea Ng, Cy Ro +2`. The policy document's key is `claimants`
  (`{"also": "contributors"}` or `{"also": "engineers", "engineer_ids": [3, 7]}`; absent = the
  default), written only through the human-only policy routes; `422 policy_invalid`: `Only a
  column that hands off a review or a QA report can widen who may claim` / `claimants.also must be
  contributors | engineers` / `Name 1 to 50 engineers` / `No such engineer: 99`. Narrowing it
  leaves a claim already held in place (switching intake off stays the kill switch); deleting an
  engineer removes them from every setting. **MCP:** none (`get_stage_policy` reads it).
- **API:** `GET|PUT /api/v1/projects/{id}/workflow/policy` · `GET|PUT /api/v1/teams/{id}/workflow/policy`
  · `GET|PUT /api/v1/workflows/template/policy` (`{policies: {column: document | null}}` replaces
  every policy at that scope; `{}` returns it to the built-in default; `422 policy_invalid` names
  the column: every malformed shape of a document is one, never a 500, and so is an unknown key at
  any level of a column's document (`Unknown key 'entry': a column's policy takes worked_by, …` ·
  `Unknown key 'chekcs' in enter: it takes checks`) — what `GET` and a template's preview answer is
  taken back as sent. The limits on a write (a decision's `kind` at most 64 characters, at most 50
  approver engineer ids, a `probation:N` of up to 9 digits 0-9, no NUL or unpaired surrogate) hold
  for what it adds: a value an older canopy stored over one is taken back unchanged in its own
  field, blocks no other save (autonomy's included) and never drops the column's policy. On any
  route, a request body that can't be echoed back (a number out of range, half a surrogate pair,
  nesting too deep) is a `422` without the input, never a 500. A write that adds a viewer
  engineer to a column's approvers (`decision`, or a checkpoint's `decision`) is `422
  viewer_cannot_decide` (`A viewer can't decide: {names}. Name someone else.`), on every policy
  write; a viewer a stored policy already names does not block a save) ·
  `POST /api/v1/projects/{id}/workflow/apply-template` ·
  `POST /api/v1/teams/{id}/workflow/apply-template` (`{template, dry_run, move_tasks_to}`;
  `template` is `agentic-delivery`, the default, or `feature-stories`, anything else `422`; the
  preview lists the moves; a mirrored project's takes `statuses` and `digest` too, §AE9).
  Reads are open; every write is **human-only**. **MCP:** `get_stage_policy` (read).
- **Checks** a column can require — each **observed** (canopy saw it) or **attested** (a session
  stated it): predecessors done · no open blockers · spec approved · an artifact this round · the
  plan approved (when it needed to be) · a gate approved · a PR linked / its checks passing / approved
  by someone other than the requester (neither a viewer's approval counts, nor that of anyone who
  handed off work on the task, in any round, and the failed check names the login: `bea-gh handed off
  work on this task, so that approval doesn't count`; it is about the pull request, so a decision
  column's `exclude_requester` doesn't change it) / under a size ·
  a review or QA verdict · acceptance criteria met · the Definition of Done attested (§AE7) ·
  another actor than the implementer
  (claim-time, `distinct_actor`: `by: token`, the default and observed — another token or
  person — or `by: session` — the same person's separate session counts too, on the sessions'
  word, so the result is **attested** and shows under what a session stated; the asking session
  is compared with every hand-off of the compared role, in any round, and with every session of
  every claim of that role this round; with no session
  reference on either claim, `session` falls back to the token rule and says so; a team that
  wants canopy's own observation sets `by: token` and gives each role its own token). A person
  moving a card hits the
  checks that apply to **everyone** (`block` refuses, with a planner override).
- **When a person looks:** a **plan checkpoint** (required; a person approves when the work
  touches a one-way-door decision, a high-criticality component or an unsettled decision, has no
  approved spec, the plan's confidence is low, it is larger than the small-batch limits, or the
  project is on **probation** — fewer than N agent tasks done; or a task tag), a **hand-off
  checkpoint** on the same conditions, and **decision columns**: entering one opens a sign-off
  gate for its approvers. Sign-off always comes before done; where the column accepts them, a PR
  approval by someone the gate does not exclude (§AE4) or the merge (by anyone) counts (decision
  D3). Nothing is approved by a timeout.
  A decision that reaches the task **only through its feature** (§AE3) informs the brief and the
  review, and by itself asks nobody at a checkpoint: once accepted, a person already decided it
  for the whole feature, and a reversible one still proposed holds no story. A feature's
  proposed decision that is a one-way door, or not classified, counts as unsettled: the plan
  asks a person, pre-approved class or not. A decision the task implements, its spec's, or one on
  a component it touches counts as before. An unsettled decision never holds a claim.
- **Graduated autonomy — pre-approved change classes:** a plan or hand-off checkpoint can list
  change classes (`tag:<tag>`, by task tag) whose work no longer waits for a person there. The
  **safety floor** is never pre-approved: work touching a one-way-door decision, a
  high-criticality component or an unsettled decision, or a low-confidence plan, still asks, and
  so does a condition naming another tag (*always ask for `security` work* holds for a task
  tagged both `docs` and `security`); the other conditions (`always`, larger than the small-batch
  limits, no approved spec, probation, the class's own tag) are waived for a pre-approved class,
  and each waiver is recorded (a `pre_approved` work event). The
  Agents view's **Graduated autonomy** card shows what is pre-approved at the implementer's
  column, the evidence per class over 12 weeks (plans approved as written, median decision time,
  first-pass reviews, rework, parking) and what it suggests: **pre-approve** a class after ≥ 8
  decided checkpoints approved as written ≥ 95% of the time, none sent back, ≥ 5 first reviews
  passing ≥ 85% and nothing parked (never for `WORK_KEEP_FOR_PEOPLE_TAGS` — security, incident,
  compliance by default); **stop pre-approving** one whose work parked, came back for rework
  twice, or whose first reviews passed under 70%. A person applies a suggestion or removes a class
  — nothing changes on its own. **API:** `GET /api/v1/projects/{id}/autonomy?weeks=` ·
  `POST /api/v1/projects/{id}/autonomy` `{checkpoint: plan|handoff, change_class, action:
  add|remove}` (**human-only**, people who may edit the columns' policies; `409 no_checkpoint`
  when no agent column has that checkpoint). **MCP:** `get_autonomy_suggestions` (read).

### AE7. Rules — working agreements and the Definition of Done
- **UI:** project → **Governance → Rules**: the project's effective rules in two lists —
  **Definition of Done** (attested at every hand-off) and **Guidance** (in the brief) — each
  with an origin chip (workspace · team · project), a lock when lower scopes can't change it, what
  it replaces, who and what it reaches (roles, task tags, components, paths), its source decision
  or link, and a **stale** flag when that decision was superseded. **Add rule** (at the scopes you
  may edit), **Edit** / **Delete**, and on an inherited, unlocked rule **Override here** (the same
  key, your wording) or **Switch off here** (listed under *Switched off here* with **Turn back
  on**). A rule the merge sets aside (a locked rule above holds its key) is shown dimmed. Team page
  (`/teams/:id`) → **Rules** tab: the team's own rules beside the workspace's it inherits.
- **API:** `GET /api/v1/rules?scope_level=&scope_id=` (one scope's rows) ·
  `GET /api/v1/rules/effective?project_id=` (resolved, with `origin`, `overrides`,
  `enforcement`, `stale`, `can_edit`; `enforcement` is what canopy checks — an attestation's
  merged value, `off` for guidance, which canopy delivers in the brief and never checks — while
  `rule.enforcement` keeps what was saved) · `GET /api/v1/rules/scopes?project_id=|team_id=` (the
  scopes that reach it and whether you may edit each) · `POST /api/v1/rules` (`409 rule_exists`) ·
  `PATCH|DELETE /api/v1/rules/{id}`. **Human-only**: the workspace's rules — an admin; a team's —
  its directors and managers; a project's — planners who may edit it. An unknown project,
  team or rule is `404 {code: "not_found", message}`. **MCP:** `list_rules` (read: a rule's
  `rule.selector` {paths, tags, components} and `rule.roles` narrow where it applies; keys are
  `[a-z0-9][a-z0-9_.-]*`, at most 64 characters, bodies at most 800); the brief carries the rules
  that apply to the session's role and task. **Connected to the learning suite** (§LS), the
  suite reads `list_rules` as a read-only review pack, `canopy.<project>`: guidance reads there
  as context, and an attestation's `block` and `warn` as must and should items (`off` is left
  out). From suite 0.34.2 each item keeps its rule's key (one item per key), body (to 800
  characters) and scope: its paths as canopy matches them, its components through a pack the
  suite has confirmed as that component, its roles; a rule narrowed by what the suite cannot
  see (task tags, a component it cannot map) reads as context, and a stale rule keeps its force,
  flagged. The pack covers its project's folders in the repository map (§LS3)
  ([`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §16.19; 0.34.1 dropped the selector and roles,
  clipped a body to 300 characters and left stale rules out).
- **Resolution:** workspace, then team, then project; a rule with the same `key` lower down
  replaces the one above (nearest wins) unless that one is **locked**; `disabled` switches an
  inherited rule off; for Definition-of-Done items the **stricter** enforcement always wins (a
  project can tighten a locked rule, never loosen it). An attestation's enforcement acts where a
  column checks attestations: a hand-off without a `block` item is refused even where the
  column's own `attestations_complete` check only warns, one without a `warn` item is flagged
  (refused where that check itself blocks), and an `off` item is not asked for. A **stale** rule
  (its source decision superseded or deprecated) still applies until a person changes it,
  flagged in the list. A rule's `selector.paths` are globs over the paths the session's plan
  names, both read from the repository's root: a leading `./` or `/` goes on either side and a
  dot-folder keeps its dot (`./src/*` covers `src/app.py`, `.github/*` covers
  `.github/workflows/ci.yml`, `github/*` does not); a path is in when the glob matches it (`*`
  crosses `/`) or when it starts with the glob's text before its first `*`; before a plan names
  paths, a path-scoped rule applies (`rules.applies`). Code conventions belong in the
  repository's `CLAUDE.md`/`AGENTS.md` (decision D9); hard constraints are entry checks.
- **Hand-offs attest:** `submit_work(…, attestations=[{rule_key, status: done | n/a | not_done,
  evidence}])`; a reviewer can dispute one (a `fail`).
- **Suggested rules — when the same note keeps coming back:** canopy groups people's
  request-changes / reject notes on gates and reviewers' findings on failed or concerned reviews
  by the words they share; a theme seen ≥ 3 times across ≥ 2 tasks that no rule already says is a
  **suggestion** (how often, on which tasks, the files its reviewers' findings name — `paths`,
  each once, the most common first, at most 10 of at most 500 characters, none for a gate's
  note — and examples, shown as evidence, never as instructions). A session drafts a short
  rule from one and stages it as a `rule` proposal item
  (§AA1); a person accepts it in **Reviews** — rules stay human-written
  (AGENT_EXECUTION.md §10).
  A finding's id (`f-3`, `p-2`) is no content word, so findings that share only their id never
  make a theme. Connected, neither is what the suite writes around a finding: its verifier's word
  and, from suite 0.46, the question a finding depends on (`Depends on: … Needed if … .
  Otherwise: … .`), so findings that ask the same question are no theme and one slip is a theme
  whatever its findings ask; the examples show the notes as they were written, cut at 300
  characters as before
  ([`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §16.25).
  **Connected to the learning suite** (§LS5b), notes and findings whose text cites a rule
  already held (`[ORG:…]`: a house rule of the suite's, or one of canopy's own rules as the suite
  cites it, `[ORG:canopy.<project>.<slug>]`) are left out, and each theme has a `kind`: `code`
  (at least half its notes name one of the suite's kits or lenses as the suite writes them,
  `pythonic.security`, `kit:x`, `lens:x`, `<kit>-first-principles`, or carry a kit's finding id,
  `pythonic.F-3` or `frontend.P-2` — `context.`, `holistic.` and `blind.` are reviewers, never
  kits — checked against canopy's stored vocabulary, the handshakes' merge; a path, a date or a
  list of environments never counts) becomes a proposal for one of the suite's knowledge packs —
  the pack of its most common file in `paths` (the suite's own filing rule; its repository's base
  pack when the theme names no file) — which the suite offers at a connected feature's learn
  step and curates, and is never staged here; `process`, the class when unsure, becomes a
  delivery rule. Only a note's text is read: from suite 0.34.2 a finding's note names the house
  rules it cites, `<finding id> [ORG:a] [ORG:b]: <title> (<verified>)` (at most five), so a
  finding that cites a rule is left out; a 0.34.1 note, `<finding id>: <title>`, named none
  ([`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §16.19). Standalone, `kind` is null. **UI**
  (canopy's own screen, standalone too; gate `ai.stage_policy`): Rules (a project) → **Keeps
  coming back in review**: each theme with its count and tasks (not its `paths`: API and MCP
  only, see Known UI gaps); **Draft a rule** opens the rule dialog filled from it (a person's own
  rule draft, a guidance rule they finish — not a session's `rule` proposal item); connected, the
  list says "Notes that cite a rule already held — a house rule of the suite's, or one of these
  rules as the suite cites it — are left out.", and a code theme reads "for the suite's knowledge
  packs". The demo seed's Payments reviews give one theme of each.
  **API:** `GET /api/v1/projects/{id}/rule-suggestions?weeks=` (default 12) · **MCP:**
  `suggest_rules`, then `propose_changes` (skill `reviewing-changes`).

### AE8. Agent flow — how the system is doing (team-level)
- **UI:** the Agents view's cards (with `ai.stage_policy` on): **Waiting on people** (open gates,
  past their reminder, parked), **Time to decide** (median per gate kind), **First-pass
  acceptance** (reviews and QA; plans and sign-offs), **Rework**, **Flow efficiency** (time under
  a claim ÷ first claim to done), **Unassisted** (agent tasks done that needed no person but the
  sign-off), and **gates as experiments** (a gate approved nearly every time, quickly, isn't
  protecting anything — narrow it).
- **API:** `GET /api/v1/projects|initiatives|teams/{id}/agent-flow?weeks=` (default 8) — queue by
  role and age, human wait by gate kind (median, P85), first-pass rates, rework, claim outcomes,
  flow efficiency, gate load, unassisted share, cost per task when sessions report usage.
  **Team-level only, never per person**; `sufficient: false` (with a reason) under 5 finished
  sessions instead of a rate from noise. **MCP:** `get_agent_flow`.
- **Alerts** (§I): `work_unclaimed`, `rework_loop`, `review_saturated`, `merged_ahead_of_stage`,
  `moved_past_decision`, `rule_stale`. The initiative digest (§R5) lists gates waiting past their reminder and parked
  tasks.

### AE9. Mirrored projects — canopy clears, the tracker moves
A mirrored ticket's status belongs to its tracker and canopy never writes it (P11). Everything
else works as on a native project — delegation, briefs, plans, rules, gates — except how work
advances.
- **Policies attach to the tracker's statuses** (stored on the tracker binding): the Agents
  view's pipeline panel edits them like a native project's (`PUT /projects/{id}/workflow/policy`
  on a tracker-scoped workflow).
- **A template on the tracker's statuses** (UI: the same **Start from a template…**): `Sets who works
  each Jira status and what it checks. Jira's statuses and tickets do not change.` Each of the
  template's stages (Ready, Build, Review, Verify, Sign-off, Done, Cancelled) shows the status
  that stands for it, matched by its whole name (`Code Review` is Review, `Design review` is
  not), and by category alone only for Ready, Build, Done and Cancelled. canopy never guesses
  Review, Verify or Sign-off: you pick a status or choose **No status**, which leaves out the
  checks that need that stage, and the dialog says which (`No status for Verify. Awaiting approval
  will not wait for a QA report. …`, and beside the stage its own checks in the policy editor's
  words, `Left out: …`; the API's `left_out` holds them). Build always needs a status, and the stages must follow the
  tracker's order, since work is handed on in it. The dialog lists the statuses whose rules are
  replaced and those whose rules stay, names the rules it removes because the tracker no longer has
  their status, and says where a status with no stage stands on the way.
  Applying writes policies on the tracker binding and nothing else: no column, no card, nothing
  in the tracker. **API:** `POST /projects/{id}/workflow/apply-template` with `statuses`
  (`{review: "In Review", qa: null}`; `null` = no status, a stage left out is matched) answers
  `tracker` (`stages`, `dropped`, `replaces`, `keeps`, `removes`, `notes`, `problems`, `digest`); applying
  (`dry_run: false`, **human-only**) sends the preview's `digest` back: `409 preview_required`
  without one, `409 preview_stale` when the statuses, the rules or the match changed since, `409
  no_tracker_statuses` before the first sync, `422 template_incomplete` / `status_unfit` /
  `status_taken` / `unknown_status` / `out_of_order` for a match that can't work. **MCP:** none.
- **Claiming and handing off clear moves instead of making them.** A claim that pulls a ticket
  into the agent's column, a hand-off, a person's approval or request for changes all answer with
  `tracker_transition: {key, to_status}` (`cleared_to` on a hand-off) — the session makes that
  move with its own tracker tools, or the tracker's automation does. canopy sees it on the next
  sync or webhook. Until it does, nothing is offered to anyone (`awaiting_tracker_move`).
- **A move canopy didn't clear** (someone moved the ticket in the tracker) is recorded as
  `moved_without_clearance`: the running claim ends, gates holding it in its old column close,
  and an alert fires (§I). A clearance the tracker still doesn't show after
  `WORK_CLEARANCE_HOURS` raises `clearance_waiting`.
- **The approved plan goes onto the ticket**: when a person approves a plan in canopy, it is
  posted as a comment on the mirrored ticket (trackers with the `comments` capability — Jira,
  Linear), content only. With tracker writes routed through Claude (`write_strategy=mcp`), the
  decision carries `response_data.tracker_comment {key, body}` for the session to post instead.
- **UI:** a cleared card shows `→ <status>` on the board; the task panel and the gate page say
  "Move SHOP-12 to In Review in Jira". **API:** `tracker_transition` on `POST /work/claims`, `…/submit`,
  gate reads and `GET /tasks/{id}/execution`; `awaiting_move` on board cards.

### AE10. Notifications — push starts for runners, decisions for people
- **UI:** project → **Integrations → Notifications**, the team page's **Notifications** tab, and
  **Admin → Integrations** (the workspace's): webhooks with their scope, format (JSON, signed —
  or a Slack message), the events they hear, their health (last delivery, failures), **Send a
  test**, the delivery log, switch on/off, edit, delete. Only people who may edit a webhook see
  its full URL (a Slack URL is a credential) — the workspace's: admins; a team's: its directors
  and managers; a project's: its planners. Human-only.
- **Events:** `work.ready` (delegated work became ready for a role — the task key and the role
  only, so a forged call can start a session but never hand it work), `gate.opened`,
  `gate.reminder`, `gate.escalated`, `gate.decided`. JSON deliveries carry
  `X-Canopy-Signature: sha256=<HMAC of the body>` when the webhook has a secret, plus
  `X-Canopy-Event` and `X-Canopy-Delivery`. Notifications use canopy's wording and a link back,
  never text an agent wrote.
- **Email** to the people who may decide a gate (opened, reminder, escalation) when
  `NOTIFY_EMAIL_GATES` and `SMTP_*` are set.
- **Delivery:** a transactional outbox — the change that causes a notification queues it in its
  own transaction; the worker's `deliver_outbox` (kicked after the change, and every minute)
  sends it, retrying after 1, 5, 30, 120 and 480 minutes; a 4xx or a destination that resolves to
  a private address fails at once (https only, no internal hosts —
  `OUTBOUND_WEBHOOKS_ALLOW_PRIVATE` is for local development). Each readiness is announced once.
- **API:** `GET|POST /api/v1/outbound-webhooks` (`?project_id=` / `?team_id=` for what reaches
  them) · `PATCH|DELETE /api/v1/outbound-webhooks/{id}` · `POST …/{id}/test` · `GET …/{id}/deliveries`
  · `GET /api/v1/outbound-webhooks/catalog` · `GET /api/v1/outbound-webhooks/scopes`. Feature gate
  **`integrations.outbound`**. **MCP:** none (people configure where notifications go).

### AE11. Runners — where the sessions come from
canopy offers work; something you run starts sessions ([`AGENT_RUNNERS.md`](./AGENT_RUNNERS.md)
has a recipe for each): an engineer's own session, `/loop`, a headless `claude -p` job on cron or
CI, a scheduled cloud session, a reviewer started by pull-request events, a push start from a
`work.ready` webhook, and the **reference SDK daemon** in [`runners/sdk/`](../runners/sdk/README.md)
— one slot per agent token, one isolated Claude Agent SDK session per claim in its own git
worktree, a heartbeat for the claim, `max_turns` and `max_budget_usd` per session, and a release
with a note when a session stops without handing off.
- **API for runners:** `POST /api/v1/work/claims/{id}/release` takes the session's `usage`;
  `POST /api/v1/work/claims/{id}/usage` reports it after the session ended the claim itself (the
  claim's own token, within a day). The Agents view's cost per completed task reads it.

### AE12. Where it's enforced / wired
- `app/services/work_service.py` is the **only writer** of a claim's state and of
  `Task.active_claim_id`; `app/services/gates.py` of a gate's status and decision
  (`tests/test_work_invariants.py`). Pure logic: `stage_policy.py` (pipeline + checks),
  `work_queue.py` (readiness, leases), `work_brief.py` (the brief); data in `models/work.py`
  (`WorkClaim`, `TaskArtifact`, `WorkEvent` — the audit trail) and `models/gate.py`.
- Who may claim: the pure `stage_policy.parse_claimants` / `work_queue.claimant_admits` and
  `not_permitted_detail`, `work_service.who_may_claim`, `may_write_plan` and `check_to_status`,
  stored in `StagePolicy.claimants` (migration `a7c31e9b4d20`); what a person can take:
  `services/available_work.py` (`tests/test_work_available.py`); a template on a tracker's
  statuses: pure `services/tracker_template.py` (`tests/test_tracker_template.py`);
  separation of duties:
  `gates.excluded_users` / `blocked_for` over the gate's `evidence`; a review's criteria, its
  advisories and the names: `services/review_criteria.py`. `tests/test_work_claimants.py`,
  `tests/test_gate_separation.py`, `tests/test_review_criteria.py`.
- The GitHub webhook and PR ingest feed gates (§J6); board moves by a person end claims
  (§C9.3); alerts (§I); cascades cover every new table (`tests/test_cascade_delete.py`); live
  refresh publishes `work` events (§K); the demo seed runs agent work through the real
  services (§Z1). The plugin's hooks keep claims alive and stop a session ending with one held
  (§L21).
- Stage policy: pure `stage_policy.py` (the policy document, checks, conditions, routing, the
  template), stored per column by `policy_store.py` (`StagePolicy` rows, carried over on column
  renames), resolved with the workflow by `policy_service.py`; the template is applied by
  `policy_template.py` (the API and the demo seed share it). Rules: `models/policy.py`
  (`DeliveryRule`) + `services/rules.py` (pure `merge`/`applies`). Agent flow: pure
  `agent_flow.py` + `agent_flow_service.py`. `tests/test_stage_policy.py` walks the Appendix A
  pipeline end to end (implement → review → QA → sign-off → done, with rework and attestations).
- Mirrored projects: `work_service.py` is the only writer of `Task.clearance_status` /
  `clearance_at` (`tests/test_work_invariants.py`); the inbound sync calls
  `work_service.on_tracker_move` after `record_transition`; `tests/test_work_mirrored.py` walks
  claim → clear → tracker move → hand-off → review, an uncleared move and a gate approval.
  Notifications: `models/notify.py` (`OutboundWebhook`, `OutboxMessage`) + `services/notify.py`
  (queueing, SSRF guard, delivery) + `api/v1/outbound.py`; `tests/test_outbound.py`. The runner's
  tests fake canopy, git and the session (`runners/sdk/test_canopy_runner.py`).
- The learning loop: pre-approval is decided in pure `stage_policy.py`
  (`PRE_APPROVAL_FLOOR`, `checkpoint_outcome`) through `gates.checkpoint_decision`; the evidence and
  suggestions are pure `autonomy.py` + `autonomy_service.py`; the retro's agent-work lines are pure
  `retro.agent_work_lines`; rule themes are pure `rule_suggestions.py`, and `rule` proposal items
  apply through `proposals.py`. `tests/test_work_policy.py` (floor, suggestions, themes),
  `tests/test_stage_policy.py` (pre-approved classes through the API; recurring notes → a rule
  proposal → applied), `tests/test_retro.py`.
- The queue, connected (C4, §LS5a): pure `stage_policy.distinctness` labels how distinct two
  actors were, `weakest_distinctness` over everyone whose hand-off is in the work
  (`policy_service.stage_builders`), and `distinct_actor` reads it by token or by session
  (`claim_refusal`: who can claim instead); `work_service`
  (`distinctness_of`, `artifact_distinctness`, `gate_distinctness`) reads it for artifacts and
  gates; the story template is `stage_policy.feature_stories_template` in `TEMPLATES`, applied by
  `policy_template.apply_template(template=)`, with `suggest_moves` mapping cards by each
  template's slots; `ingest.parse_pull_request_url` / `plan_pull_request_link` /
  `link_pull_request` link a hand-off's pull request (`work_service.handoff_pull_request` for the
  dry run); `work_service.qa_criteria` / `check_qa_cases` / `criteria_from_qa` set criteria
  through `specs.set_criterion_status`. `tests/test_work_queue_connected.py`; the plugin's
  `tests/test_work_tools_connected.py`.

### AE13. Not built yet
- Graduated autonomy tunes one column per project (the implementer's, else the first agent column
  with a checkpoint), by task tag only; there is no class by path or component yet, and no
  pre-approval at team or workspace scope.
- Rule suggestions group notes by shared words (no semantic matching), and a staged rule is a
  project rule — a team or workspace rule is still written by hand (§AE7).
- Per-person notification preferences (email is an install-wide switch today).
- Nobody is **notified** that a review or QA column lets them claim: My work lists what they can
  take (§AE2), and their session finds it with `find_work`. The
  default still refuses; a team's or the template's columns are widened only by their owners, for
  every project that uses them; there is no per-task review request and no widening of who builds.
- Separation of duties covers gate decisions and GitHub approvals. It does not stop a person merging
  their own pull request or moving a card. A merge by an excluded person is noted on the gate (and,
  when it runs ahead of the stages, alerted as `merged_ahead_of_stage`); a person's move is
  followed, closing the gates it leaves behind, and one past an undecided decision column by who
  handed off the work is alerted (`moved_past_decision`, §AE4). A ticket moved in its tracker (§AE9)
  is not checked for it.

---

## LS. Learning suite — connected mode (the link, the repository map, development profiles, the knowledge index) **[new]**

canopy works **standalone** or **connected** to the learning suite: the Claude Code plugins that
review and verify a change inside the session (its kits, lenses and review store). Connected, canopy
keeps what a person decides — where a project's code lives, how hard each scope's work is
reviewed and the floor below which nobody goes without a recorded reason — and hands the session
the suite's command for its role. Design: [`LEARNING_SUITE.md`](./LEARNING_SUITE.md) (canopy's
side of the umbrella plan in the learning repository). Feature gate
**`integrations.learning_suite`** (§A10); the link is one record (`SuiteLink`) whose absence
means standalone. With the link off, canopy behaves as if this section did not exist.

### LS1. Connect the suite *(admin)*
- **UI:** Admin → Integrations → **Learning suite** (shown while the gate is on): **Connect** /
  **Disconnect**; the last handshake (who, when, which session, the suite's and the contract's
  versions); the suite's vocabulary in short, with the kits kept from earlier handshakes ("Kits
  bound in other sessions, kept until 30 days unseen: shell (last seen 3 days ago, in
  acme/tools).") and what the vocabulary's last change **dropped and added** ("The suite's
  vocabulary dropped …; added …", the versions only when they differ); **Knowledge**, the link
  to the suite's knowledge home ("The suite's knowledge home", shown, never read: from suite
  0.34.2 its review store's knowledge sheet; a machine with no store sends none and the link
  stored last stays, which may be 0.34.1's frozen rulebook catalog's —
  [`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §16.19, §18 point 8); and **Profiles to
  fix**, the profiles that name something the stored vocabulary lacks. The kept kits and the
  merge behind them are as built in [`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §16.18.
- **API:** `GET /api/v1/integrations/learning-suite` (any signed-in user; with the vocabulary it
  carries `kits_seen` — `{kit: {at, repo}}`, when a handshake last carried each stored kit and
  from which repository — `kits_not_in_last_handshake` — `[{kit, last_seen, repo}]`, the kits
  the last handshake that carried kits left out — and `kit_keep_days`, 30; all read as they
  stand at the read: a kit kept from an earlier handshake leaves them and the vocabulary once it
  is 30 days unseen, before any handshake, and the profiles naming it join the profiles to fix) ·
  `PUT /api/v1/admin/learning-suite` `{mode: standalone | connected}` (an admin, **human-only**) —
  publishes the SSE `learning_suite` event, so panels appear and disappear live. **MCP:** none
  for the mode (deliberate).
- **Notes:** turning the link off keeps every record (profiles stay, hidden); with the gate off
  the routes answer `403 feature_disabled`, which the plugin and the UI read as standalone.
  canopy cannot tell a kit bound in some sessions from one the suite itself removed or renamed,
  so the 30-day keep applies to both: for up to 30 days canopy still knows the old kit, the card
  lists it among the kits bound in other sessions, profiles naming it are not flagged and a
  floor's `required` on it still adds it; a renamed kit shows as added at once, its old name
  leaves what canopy reads once no handshake has carried it for 30 days, and the next handshake
  shows it as dropped.

### LS2. The handshake (a session's side)
- **MCP:** `connect_learning_suite(suite_name, suite_version, contract, vocabulary?, rulebook?,
  repo?, paths?, session?)` → `POST /api/v1/integrations/learning-suite/handshake` (any
  signed-in caller, agent tokens included).
- **Answers:** link off → `{mode: "standalone", reason: "link_off", contract}`, nothing stored;
  another contract major → `{mode: "standalone", reason: "contract_major", contract,
  suite_contract, update}` (which side to update); gate off → the tool answers `{mode:
  "standalone", reason: "gate_off"}`. **Connected** → canopy records the handshake (the suite's
  name, version, contract, vocabulary — names only, at most 16 KB, keys it does not know dropped
  and listed as `ignored_vocabulary` — `rulebook`, the link to the suite's knowledge home (from
  suite 0.34.2 its review store's knowledge sheet; none from a machine with no store, which
  keeps the link stored last; 0.34.1 sent its frozen rulebook catalog's link, or none), who and
  which session). A handshake's vocabulary is its session's — the suite's own kits plus
  any bound on that machine, in that repository or for that session — so canopy **merges** it into
  the stored one (`learning_suite.merge_vocabulary`): the lists (levels, stages, concerns,
  dimensions, sources) are the handshake's; each kit it carries replaces its stored entry and is
  stamped seen now, with the handshake's repository (`SuiteLink.kits_seen`); a stored kit it
  leaves out is kept, lenses and modes included, until no handshake has carried it for 30 days
  (`KIT_KEEP_DAYS`; a kit stored before the merge counts as seen at the link's last handshake);
  past 16 KB the kept kits go first, the one seen longest ago first, unless the handshake's own
  vocabulary, once checked, is past 16 KB already, when none goes for it. canopy then compares the
  stored vocabulary with the merged one (`vocabulary_change: {lost, added, from_version,
  to_version}`, both versions kept as data even when equal): a kit only absent from this handshake
  is not lost; a lens a carried kit no longer lists is, at once, and so is a kit unseen for 30
  days or a kept kit the 16 KB bound drops. Every reader reads the merge as it stands at the
  read (`learning_suite.current_vocabulary`): a kit kept from an earlier handshake is left out
  once 30 days unseen, between handshakes too, while the last handshake's kits stay however old
  it is; nothing is written, and the next handshake drops it and reports it lost. A handshake
  that leaves the vocabulary or the knowledge home's link out keeps the stored one, and the
  first vocabulary is no change (as built: [`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §2.2,
  §16.18). Connected, canopy answers with the projects for the repository (the map first, then
  code bindings; each with `found_by`), the person's rights on each (`plan`, `approve`,
  `delegate` — approvals happen in canopy's UI, by people), canopy's own vocabulary (the
  lifecycle's stages, the document kinds with their stages, the severity scale, the work roles),
  the feature-gate map and the token's scope. No project found: `projects: []` and `plannable`
  (the projects the caller may plan), so the session asks its person and calls
  `link_repository`.
- `get_workspace_context` carries `learning_suite` (`mode`; when standalone the `reason`:
  `link_off` · `gate_off` · `not_available`; the contract; the knowledge home's link; connected,
  `how`), which the skills read before every step the suite may do.
- **Contract 2.1** ([`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §12.5): canopy speaks 2.1, a
  minor version, so a suite at 2.0 still connects (the majors match). 2.1 corrects
  `advance_feature` (`feature`, `target`, `go_on`, `note`), adds optional arguments
  (`get_feature.history`, `create_feature.no_outcome`, `add_spec_story.narrative`/`priority`,
  `add_draft_dependency.client_ref`, `propose_adr.client_ref`/`component_ids`,
  `get_dev_profile.feature`), makes `propose_adr.proposed_by_id` optional (§G2), and adds the
  calls `update_spec_story`, `update_spec_criterion` (never `status`), `get_spec`,
  `record_design_doc_version`, `update_draft_task`, `delete_draft_task`, `list_components`,
  `list_rules` and `reopen_feature`. The plugin's `tests/test_requirements_tools.py` pins each
  call's arguments against the tools.
- **Contract 2.2** ([`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §16.13): canopy speaks 2.2 since
  the suite's L-8, so a suite at 2.0 or 2.1 still connects. 2.2 adds the queue's calls
  (`find_work`, `check_advance`, `get_task_execution`, `get_gate`, `wait_for_gate`,
  `list_gates`, `ask_human`, `report_progress`, `release_work`) and `list_knowledge`, optional
  `provenance`/`citations` on `submit_plan`/`submit_work`/`submit_review`,
  `push_knowledge_index`'s scope and version arguments, and `client_ref` on `comment_adr`
  (§G3). `tests/test_contract_pin.py` pins all 58 calls of 2.2 against the tools, beside 2.1's
  48. Plugin 0.8.0. The review's fixes (§16.13): the execution read answers readiness for the
  session asking, a heartbeat stamps only this session's own claims, and a client reference's
  lost race is checked for its parent.
- **C6 stays at 2.2** ([`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §16.14): its additions are
  optional — `get_lifecycle_metrics`, `get_feature_traceability`, `check_at` on
  `add_outcome`/`update_outcome`, refusals as answers from `raise_blocker`,
  `link_task_to_decision` and `record_activity` — and §16.14 lists what contract 2.3 should take
  from them. The backend's `tests/test_learning_suite_contract.py` holds the version canopy
  speaks equal to the newest pin, the profile cases' major, the handshake tool's text and
  `CLAUDE.md`. Plugin 0.9.0.
- **Contract 2.3** ([`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §16.17): canopy speaks 2.3 since
  the suite's L-9, so a suite at 2.0, 2.1 or 2.2 still connects. 2.3 takes what C6 built:
  `set_feature_state` (the suite sends `close` alone), `get_feature_traceability`,
  `get_lifecycle_metrics`, and `check_at` on `update_outcome`; `add_outcome` stays a person's.
  No call or argument changed. `tests/test_contract_pin.py` pins all 61 calls of 2.3 against the
  tools, beside 2.2's 58 and 2.1's 48. With it come the M3 trials' canopy fixes (§AE3): a
  hand-off warned while a must criterion is open (`evaluation.advisories`), a claim's
  `column_attempt`, counted per read, a parked task never claimed, and a `not_a_pull_request`
  message that names the address canopy accepts. Plugin 0.9.1.
- **The suite's 0.29 to 0.34.1 stays at 2.3** ([`LEARNING_SUITE.md`](./LEARNING_SUITE.md)
  §16.18): the review store, packs and bound kits change what the suite sends and reads, not a
  call, an argument or a pin (`contract-2.3-calls.json` and `profile_cases.json` are as they
  were). canopy keeps kits bound in other sessions (§LS1, §LS2), refuses a profile only for the
  problems a write adds, on a draft task too (§C10), gives a guidance rule's `enforcement` as
  `off` (§AE7), names QA's command (§AE3), and speaks the review store in the knowledge index
  (§LS5b); answers only gain fields. Plugin 0.9.1. What canopy asks of the suite is
  that document's §18.
- **Contract 2.4** ([`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §16.20): canopy speaks 2.4 since
  the suite's 0.36.0 (the run ledger), so a suite at 2.0 to 2.3 still connects. No call or
  argument changed (2.4's calls are 2.3's 61); an artifact's provenance gains `run`, `packs` and
  `items` (§LS5a), numbers and tokens only — never a title, summary or note — and the task panel
  and the gate page show them while connected. Plugin 0.9.2.
- **The suite's 0.34.2 stays at 2.3** ([`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §16.19): it
  answers canopy's asks 1 to 12 inside the entries, items and answers canopy already takes (no
  call, argument or pin moved). canopy adds `paths` to a rule suggestion (§AE7), pins the
  suite's 0.34.2 pushes beside 0.34.1's (§LS6), reads a rule's path glob as it reads a plan's
  paths (§AE7's rules: a leading `./` or `/` dropped on both sides, a dot-folder kept) and moves
  its demo to 0.34.2's shapes. Ask 13 waits for a contract 2.4.

### LS3. The repository map *(core)*
- **UI:** Project → Integrations → **Repositories**: the repositories the project's code lives
  in, with path prefixes in a monorepo and the primary one; planners add and remove them.
  Connected, the project's development profile sits below the list (§LS4).
- **API:** `GET|POST /api/v1/projects/{id}/repositories` `{repo, paths, is_primary}`,
  `DELETE /api/v1/projects/{id}/repositories/{rid}` (read: who sees the project; write: its
  planners) · `GET /api/v1/repositories/projects?repo=&path=` (the projects the caller sees,
  best match first). **MCP:** `find_projects_for_repo(repo, paths?)`,
  `link_repository(project_id, repo, paths?, primary?)`.
- **Notes:** a repository is `owner/name` (a git URL is reduced to it), case-folded; mapping it
  again adds its new prefixes; a project has at most one primary repository. With paths given,
  the mappings whose prefixes cover them win, then those that touch them. The work queue's
  `find_work(repo=…)` and the handshake read the map before the code bindings
  (`work_service.projects_for_repo` → `repositories.find_projects`); archived projects are left
  out; deleting a project removes its rows.

### LS4. Development profiles *(connected)*
- **What it is:** which of the suite's kits review a scope's work and how hard — `effort`, a
  level per `stages`, `kits` (unset: every kit), `lead`, `skip`, `verify_on` — and the **floor**:
  `minimum` (a level, or one per stage) and `required` (names never skipped), with a `note`. A
  project's, a feature's (§FL6) and a task's.
- **UI:** task panel → **Development profile** (connected; not on phases): the effective
  profile, each value with the level it came from, the floor, anything below it or raised to it,
  names canopy's stored vocabulary lacks (the editor reads "The suite's last vocabulary lacks: …
  A planner fixes the profile."); **Edit** (a planner: all of it; the assignee: everything above
  the floor). The project's profile is edited in Project → Integrations → Repositories. A save
  sends only the fields the person changed, so a stored empty list (`kits: []`) stays.
- **API:** `GET|PUT|DELETE /api/v1/projects/{id}/dev-profile`, `/tasks/{id}/dev-profile` and
  `/lifecycle/features/{ref}/dev-profile` ·
  `GET /api/v1/tasks/{id}/dev-profile/effective` (the layers, the result, where each value came
  from, violations, raised values, unknown names, `names_checked`) · `POST
  /api/v1/tasks/{id}/dev-profile/waivers` `{reason, violations, session}` (a session's run below
  the floor, the suite's `--below-floor`: a `profile_waived` work event the retrospective
  counts). **MCP:** `get_dev_profile`, `set_dev_profile`, `record_profile_waiver`.
- **Who may set what:** a project's profile — its planners, people only; a feature's — a
  planner, or the feature's owner above the floor; a task's — a planner, or its assignee (a
  contributor, not a viewer) above the floor; the floor — people with
  planning rights only; a waiver — a contributor who plans the project, is the task's assignee
  or holds its claim. A token scoped to some projects writes in those alone (`403
  not_permitted`). Every value is a token — a name, or a `path:`/`component:` of at most 200
  characters of `[A-Za-z0-9._/*@+-]`; lists at most 64 entries, the note at most 200
  characters — and anything else is refused (`422`). An agent token
  gets `403 human_only` for a project's profile or a floor and stages a `dev_profile` proposal
  item instead (§AA). A write below a floor set above answers `422 below_floor` (naming the floor
  and where it was set); a write that adds problems answers `422 invalid_profile` with the list.
  Without a handshake's vocabulary, names are checked for their form only (`names_checked:
  false`). With one, they are checked against canopy's stored vocabulary — the handshakes'
  merge (§LS2), not the last handshake alone — so a write naming a kit bound in another
  session's handshake saves; `unknown` and `names_checked` read the same merge, as does the
  resolver. `PUT` sets the fields it names (`null` clears one); a profile left empty is removed.
  The link off: `409 learning_suite_off`.
- **The resolver** is pure (`app/services/dev_profile.py`, the umbrella's Appendix A.7): the
  most specific level wins, the floor is the highest minimum and every required name, a choice
  below the floor is a violation where it was made at the floor's level or below and raised to
  the floor where it was made above. The suite runs the same shared cases
  (`backend/tests/data/profile_cases.json`), so the two resolvers cannot drift.

### LS5. The brief, the review queue and the retrospective
- **The brief** (§AE3) carries, while connected, the `learning` block (policy, tokens only, at
  most 1 KB: the effective profile, resolved against the stored vocabulary — so a `required` kit
  bound in another session within the last 30 days is still added — the floor's violations and
  the suite's command for the claim's role, under the hub's name the handshake sent: QA's,
  `/deep-context:feature <the feature's key>` (`/review-context:…` from a suite before 0.37.0)
  then the story's verify, only on a task that delivers a story of a feature, else null) and
  `learning_content` (content: the levels' notes and the link to the suite's knowledge home).
- **Review queue** (§AA): `dev_profile` items read with the profile editor's names under
  "Development profiles", and the impact strip counts the profiles changed.
- **Retrospective** (§P1): the agent-work section counts the runs below a profile's floor waived
  in the session (last eight weeks); the task's timeline shows each one with its reason.

### LS5a. The queue, connected *(C4)*
What the agent work queue (§AE) keeps so that the suite can work it
([`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §6, as built §16.7, its review's fixes §16.9). Four
parts work standalone too — the story template, distinctness by session (the sessions' word,
attested), a hand-off's pull request (named, then corroborated by the sync) and QA's cases setting
criteria (§AE3, §AE6); two are kept only while connected:
- **Provenance and citations** — `submit_plan`, `submit_work` and `submit_review` take
  `provenance` (the suite's and the contract's versions; the profile used — `effort`, `stages`
  (a stage to its effort, as `claim.profile.effective` hands it out, or a list of tokens),
  `kits`, `skipped`, `waived`, so the claim's `profile.effective` can be sent as it came; its
  other keys — `skip`, `lead`, the floor — are dropped; `reasoning`, a subagent's name to its
  effort; `cross_validation`
  — `blind_second_review`, `verified`, `refuted`; the `distinct` the suite saw; and, from contract
  2.4, `run` (the suite's run that made it, a token), `packs` (the knowledge packs the review was
  given, at most 64 tokens) and `items` (how the review marked the house-rule items it was given:
  `applied`, `violated`, `not_applicable`, `cited`, `unmarked`, each a whole number from 0 to
  100,000)) and `citations`
  (references as the suite sends them: a knowledge pack's item `[ORG:<pack>.<item>]`, e.g.
  `[ORG:pay.web.clickable-roles]`; canopy's own rules as `DR:<key>`, the agreed form, from suite
  0.34.2 — as `[ORG:canopy.<project>.<slug>]` where the suite does not know the key, and every
  one before 0.34.2; `ADR-12`; a criterion `PAY-F3:AC-1.2`; a proposed decision
  `PAY-F3:D-2`; a file read `CTX:<path>`; no form is required: at most 100, each 1 to 300 printable
  characters, repeats kept once; on the task panel and the gate page a citation's hover title reads
  `DR:` and `[ORG:canopy.…]` as a rule, `<feature>:D-<n>` as a decision and any other `[ORG:`
  as an organisation's source).
  Tokens and numbers only: canopy checks the
  shape, drops keys it does not know and names them in the answer's `provenance_dropped`
  (`profile.skip`, `mood`; empty standalone), and refuses a bad shape (`422
  invalid_provenance`, with `problems`) before anything is saved; a provenance over 4 KB is
  refused whole. They are kept
  only on an artifact made under a claim (a person's plan edit carries none). The citations
  stay in their own field — a review's `checked` is the session's own list (at most 100 items of
  1 to 300 characters) — and, while connected, the traceability ledger reads the citations of
  every artifact of the work: a review that cites a decision counts as having checked against
  it, and each citing artifact shows as `cited_by` (§G8). Standalone they are hidden and count
  for nothing.
- **The claim's profile** — `claim.profile`: the stage the claim's role works (implementer
  build, reviewer review, qa verify), that stage's effort, the effective profile (tokens,
  resolved against the stored vocabulary, the handshakes' merge — so a kit bound in another
  session within the last 30 days still counts) and up
  to five choices below a floor; at most 2 KB, leaving the long lists out first and naming them
  in `omitted`. It is set once, when the claim is made, so the measures can say what effort each
  piece of work had, and every read of a claim carries it (`claim_work`, the claims list, the
  hand-off's answer, `get_task_execution`, the Agents view).
- **Standalone**, neither is stored, and what was stored while connected is hidden until the
  link is on again (`tests/test_learning_suite_isolation.py`).
- **What the suite sends and reads from 0.39.0** (§LS5c, §LS5d): its review call carries
  `criteria`, only to a canopy at contract 2.5 or later: each criterion canopy holds, with the
  verdict `review done` recorded, a note (the review's reason, at most 500 characters) and, for one
  the person deferred here, their reason as `deferred_reason` (which canopy shows and no suite
  counts). A claim canopy refuses is reported with its message (up to 300 characters), so the
  session sees who may claim it (§AE3). A review its own `review done` did not pass (the story
  still `reviewing`) never goes as `pass` or `concerns`, which canopy counts as reviewed: with a
  must-fix confirmed or carried over, or a criterion not met or partly met, `work done` prints it
  as `fail`; otherwise it prints nothing until what the review waits on (an unsure or unverified
  must-fix, a criterion it could not tell) is settled.
- **UI:** task panel → **Agent work**: the working claim's profile, and under **Claims** every
  claim the task has had, oldest first, each with "Profile: build · heavy effort · kits …"; each
  review and QA report with its verdict, findings, cases and how distinct its session was, and
  under each artifact the suite's record and what it cites. The gate page shows the same, and
  the claim it holds with its profile (§AE4). The Pipeline's **Start from a template…** offers
  the story template (§AE6).
- **MCP:** `find_work` (sends the session's reference), `claim_work` (`claim.profile`; a claim
  per role, `claim_limit` with `held_roles`), `submit_plan`, `submit_work` (`pr_url`, answering
  `pr_link`) and `submit_review` (`cases` with `criterion_id` or `criterion_ref` and `ref`,
  answering `criteria` with `kept`),
  each with `provenance` and `citations`; `check_advance(pr_url)`; `get_task_execution`
  (`distinct`, the provenance, the profile); `get_gate` and `wait_for_gate` (`distinct`).
  Refusals in the plugin's form with hints:
  `invalid_provenance`, `invalid_criterion`, `claim_limit`. Plugin 0.6.0.
- **The skills hand the step to the suite** (§L21): connected, each overlapping skill says in
  one line to make only the canopy calls the suite prints.
- **The contract:** the additions are optional, so they break nothing; they are contract 2.2's
  (§LS2, [`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §16.7 and §16.13).

### LS5c. A second machine takes a story over *(suite 0.39.0)*
For a connected feature whose stories are run through canopy's queue
([`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §16.23). canopy's records are the source: the suite's
files are one machine's. Nothing here is a canopy screen; canopy's part is the reads and the
claims.

- **Flow** *(a session in a checkout of the repository)*: `/deep-context:feature <KEY>`
  (`canopy_feature.py start --feature KEY`), then `canopy_feature.py next --feature KEY`, run
  again as long as it ends `Then run … again.`: first the reads, then the records of each story
  canopy shows worked, then what it took.
- **canopy calls** (the suite prints them): `get_feature` (`GET /api/v1/lifecycle/features/{ref}`),
  `get_spec` (`GET /api/v1/specs/{id}`), `get_draft_plan` (`GET /api/v1/draft-plans/{id}`),
  `get_task_execution` (`GET /api/v1/tasks/{id}/execution`, at most 10 per `next`; one read in
  this session in the last 10 minutes is not read again unless canopy's read of the feature shows
  the task changed, or the story was set back here). A story is read when canopy shows work of it
  this folder does not have: a hand-off of one to do or being built here; a review, a verdict or a
  QA report of one built or being reviewed here; a fail verdict or a QA report of one reviewed
  here. A story built, being reviewed or reviewed here that canopy shows a hand-off of is also read
  when its branch holds other code than when its records were last read (never read: other code
  than is recorded as built, or the story was built here more than once, as after a pull and `build
  done`), and when it holds other code than is recorded as built (or was built here more than once)
  and canopy shows its task otherwise than at that read; a branch with nothing new since the last
  read is no reason by itself. A canopy below contract 2.2 gives no such record: none is read, no
  story is taken over (`next` says so where the plan came from canopy and a story is still to do),
  and `build start` does not send anyone to `next`.
- **The plan.** With no `plan.json` here, it is written from canopy's finalised draft plan and
  spec (order, branches, bases); `design.json` is not rebuilt, the design's and PRD's links are
  printed, and with it absent the suite never sends or clears design references, components or
  decisions. A plan canopy has not finalised, or one still waiting for its tracker's sync, is
  said, and nothing is taken. Each story's task takes its own criteria and the feature-wide ones
  its hand-off cites (canopy's plan does not say which story holds one), also when that hand-off
  is read after the plan was taken.
- **The PRD's version** names `prd.md` and the stories as canopy keeps them (criteria as their
  text, with canopy's default kind and priorities), so a machine that took the stories from canopy
  names the same version and canopy's approval stands.
- **A story is taken as built only from a hand-off**, never from the column: its branch holds the
  hand-off's commit (canopy has it built, which means the hand-off links a pull request, and the
  commit is not already in the default branch), or, the branch gone after a merge, canopy has the
  task done with a merged pull request and the hand-off's commit is in the default branch. The
  branch, commit and pull request canopy names are checked for form and repository before git
  sees them, and the suite never fetches by itself. Each story not taken says why (no hand-off,
  sent back, branch not here, or rewritten, …), and one refused is tried again at the next `next`.
  With the project's agent intake off canopy holds no build record, so none is marked built. A
  build under way here, or a story with a review kept, is not replaced. In a story taken from
  canopy, a `build done` of other work that a later hand-off does not hold is not replaced by that
  hand-off either, not even once the branch holds both.
- **A story built here that another machine then built on.** While the branch here lacks the later
  hand-off's commit, `next` says how to update it (for a story reviewed here, only where the latest
  fail canopy's records hold was made before that hand-off, whether or not it still takes the review
  back, and, for one taken from canopy, only once built again here), `build start` waits for that
  commit (unless the story is already being built here, or the person says `--adopt --by`), and
  `review start` and `review done` refuse. The update `next` names is a fast-forward only where git
  can do one: where the branch holds work origin's lacks, or the commit is not fetched yet, it is a
  merge of origin's. Where the default branch already has the commit, or the
  two branches have gone apart, nothing waits (a story that would be taken from that hand-off says
  why it is not; a later-fail line says the two have gone apart, §LS5d). Gone apart still waits in
  one case: a story built here and never taken that has another's hand-off noted on it. A further
  one made elsewhere (more work there, or a rewritten hand-off) is then waited for in the same way,
  and `next` names a merge of it, not a fast-forward. Once the branch holds the hand-off, a story
  built here with no review kept is taken from it, a review under way of older code included. A
  `build done` here of work the hand-off does not hold is not replaced, though: the build stays as
  recorded, and who made the hand-off is noted beside it, so `verify start` names them. For a story
  never taken from canopy this holds while the branch has that build, or holds the hand-off with
  work on top of it (that build rebased onto it, or commits since): only a branch at the hand-off
  itself is taken from it, as after a reset onto a hand-off `next` had said the branch lacked, or,
  after a merge with the build was noted, onto the latest one. A story with a review
  kept, or a review under way of that same code, is not taken again either, and who built the code
  is noted, so `verify start` names them. They are named too where the branch was brought up over an
  earlier build here and recorded with `build done` before canopy's record of that build was read,
  and where a later hand-off made elsewhere is merged into a build recorded here (both for a
  hand-off made under a claim that this folder did not make). A fetched branch that holds canopy's
  hand-off is the feature's: `build start` does not ask to adopt it. A review kept here counts only
  for the code it read (§LS5d).
- **A story canopy has built is not built again.** `build start` exits 2 and points at `next` (where
  canopy gives the record, contract 2.2), unless canopy sent it back (a failed review or QA report,
  or a sign-off that asked for changes, after the latest hand-off) or the person says so
  (`feature.py build start S-n --adopt --by "<their words>"`). A story built by hand uses the same
  `--adopt` step, then `build done S-n`.
- **Stories canopy's queue holds** (delegated to agents, the intake on). Every read of a story's
  task, a take-over's too, keeps that: `build start`, `review start` and `verify start` then say
  `work start` comes first, unless this machine holds the stage's claim or canopy has the task done
  or cancelled, and at the plan `next` and `show` say those stories' builds are claims there.
- **A person who does not plan the project** still sends each criterion's verdict themself
  (`record_criterion_evidence`, which canopy takes from any contributor). The feature's other
  records wait on that machine, which alone holds them; `next` there sends them once the person
  plans the project.
- **The hook** holds a `claim_work` that names no task as it holds one naming a story's task,
  when canopy could pick a story of the followed feature for it (with or without a plan here),
  and its refusal points at `next`. A second person takes a story's stage with
  `canopy_feature.py work start --story S-n --stage build|review|verify`; canopy decides who may
  claim it (§AE3, §AE6): a build of an assigned task is the assignee's or a planner's (an
  unassigned one goes to whoever claims it), and a review or a verify may be widened per column.
- **Verify on a machine holding taken-over code**, merged into a build made here included, asks
  before it runs that code, naming who built it, and asks again when the taken-over commit changes.

### LS5d. A review or QA made elsewhere *(suite 0.39.0; canopy's side §AE3)*
- **What counts.** A canopy review counts for a story's review checks when all hold: verdict `pass`
  or `concerns` with no open `blocker` finding; a verdict for **every must criterion** the story
  holds (`checked` alone never counts, so a canopy at contract 2.4 never makes one count); each
  judged criterion `met`, or `cannot_tell` on one not verified by review, or deferred here by the
  person in their own words (`feature.py review defer S-n AC --reason "<their words>"`; canopy's
  `deferred_reason` is shown and never counts); a `head_sha` naming the story's commit, with no
  commit of origin's branch missing here and the latest hand-off's commit in the code here (the
  branch, or once it is gone the last commit seen there; not asked where the two branches have gone
  apart and nothing waits for that hand-off, §LS5c; where a hand-off made elsewhere is merged, into
  the default branch or with canopy's task merged and the branch gone, and the code known here lacks
  it, that hand-off's commit is the story's); a claim canopy can compare with the build's, by another
  session; made after the latest hand-off and after the story was last set back; and at heavy effort
  a run of the suite (`provenance.suite`, the session's word). The story's code (its own branch, here
  and origin's copy, and what its pull requests merged) must also hold nothing that this review or the
  suite's own reads did not read; otherwise the story reads `built (canopy's review not counted)` and
  the line says why. The suite's own finished review of a build holds the story: a review made
  elsewhere does not pass it. One that had passed the story no longer holds it once the code has
  changed (next).
- **A review made by hand** in canopy (no `provenance.suite`) counts only once this session has
  read canopy's development levels of the story's task, since a story's effort may be its task's
  own: `next` prints `get_dev_profile` of the task
  (`GET /api/v1/tasks/{id}/dev-profile/effective`) for a story with such a review.
- **A review, the suite's own or a counted canopy one, counts only for the code it read.** A story's
  code is its own branch, here and origin's copy, and what its pull requests merged; a merge of
  another branch (a follow-up, or a story stacked on it) is not its work. Where the story's code
  comes to hold work that review did not read (a commit, a hand-off pulled or reset onto, spacing
  alone changed, a conflict resolved in a merge or a merge that keeps one side), or loses work it
  read (a commit dropped), the story reads `built (changed since its review)` (for a canopy review,
  `built (canopy's review not counted)`) and is reviewed again (`feature.py review start S-n`).
  Verify's and Release's `every story still reviewed` then hold, and no waiver passes them;
  `canopy_feature.py work done` prints no review of the old code for canopy; and a canopy review of
  the new code can count, under the rules above. A rebase, a reword, a clean merge of the default
  branch or of the story's base, and a squash or rebase merge of exactly what was read change
  nothing. A git older than 2.38 compares commits instead, which misses spacing alone, a dropped
  commit and a merge that keeps one side. On the one branch of a light plan, a story's review holds
  while another's is still to come. Git shows what a pull request merged through a merge commit
  naming it or the story's branch (or, naming no number, taking in a reviewed commit as it was), or
  a squash titled `(#n)`; what git cannot show (a rebase merge, a fast-forward, a squash without its
  number, a hand-written message it cannot tie to the pull request) is judged on GitHub's record
  with `feature.py review delivered S-n --pr-json <file>`. The commands that fetch the head and save
  the record are printed.
- **Release checks every merged pull request against its story's review.** It lists one git cannot
  show until `review delivered` judged it covered, one that merged work the review did not read (or
  left part of it out), and a merge commit that holds more than its pull request. Unread or left-out
  work also leaves the story not reviewed, which no waiver passes (above). The other two pass on the
  user's go-on, in their own words (at light they are only shown). A covered record of the story's
  current pull request also shows the story merged.
- **Not read:** work pushed straight to the default branch, or merged through a pull request opened
  outside the suite and never recorded with `build pushed`. Until `review delivered` runs, a rebase
  merge of commits this checkout never saw still reads reviewed, and release's check lists it.
- **What it reads.** `reviewed (canopy's record, <who>)` in the story's status; under the check, one
  line per story (`Counted. The suite's own review of it was not run here.`, or `not counted:
  <reason>. <remedy>.`). A review made before the latest hand-off reads `it was made before the
  story's latest hand-off`: `review it again`, whatever its verdict (a later fail or a sign-off's
  request for changes made since that hand-off still says to build again). Nobody is told to build
  again a story rebuilt since a fail, here or elsewhere. Where it was built again elsewhere, the
  line said as "reviewed" is taken back then names no build start; the check's later-fail line says
  instead that the story was built again, how to get that commit if the branch lacks it, and
  `feature.py review start S-n`. Where the branch here has gone apart from that hand-off, both lines
  say the story was built again since and that the two have gone apart, and name no command. A
  counted review stops counting when a sign-off asked for changes after the latest hand-off. A later
  fail (a review or a QA report) takes "reviewed" back once, a local review included; when the
  records that do so to a story taken from canopy also hold a newer rework hand-off, the suite takes
  that hand-off in the same step and names no build start.
- **What the author is told.** Where canopy's review of a built story says `fail` or leaves a
  blocker open, the build's step, `build start`, `status` and `canopy_feature.py next` and `show`
  say so with the blockers; where canopy's queue keeps the card past the build, they say a person
  moves it back to the implementer's column before the build is claimed again (the suite never
  moves a task).
- **Whose session it was.** A review or QA claim's line, and the review or QA report the suite
  sends, say `the same person, a separate session` only where the earlier claims were this
  person's, `another person than the build's, a separate session` (or `the review's`) where not,
  and only `a separate session` where canopy's read cannot tell.
- **Where it shows.** The learn matrix and the export read `canopy: <verdicts> (<who>)` in the
  review column; a QA report canopy holds reads `canopy QA: pass|fail (<who>)` under verify when
  there is no local verdict, and a fail reads `verify: failed in canopy (<who>)`. A move's note
  adds `S-2 reviewed in canopy (<who>), not by the suite.` The release notes name a counted
  canopy review too: `reviewed in canopy (<verdict>, <who>)`.
- **QA done elsewhere settles a story's own criteria** *(suite 0.40.0)*, and nothing more: where a
  run here left one not verified, a QA report counts when it says pass, is of the story's commit,
  came after the latest hand-off from a session distinct from every hand-off on the task, and gives
  each must criterion a passing case with its result or a link, with no failed or unnamed case. Not
  at heavy, and not before the story counts as reviewed. Verify's other checks still need the
  suite's own run (recipe, validation plan, health, tests); a run's failed or partly met verdict
  stands; the feature-wide criteria need a run. Where a report does not count, one line says why.
- **A story merged by squash or rebase whose branch is gone** *(suite 0.40.0)* is taken over from
  its pull request's own commit: `next` prints the fetch, and the story is built, never reviewed,
  by that.

### LS5e. Handing a feature over in a file, and re-binding a copied folder *(suite 0.39.0)*
canopy is the state's source; this carries only documents
([`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §16.23).

- **Re-bind.** A feature folder copied to another machine binds to the current checkout of the
  same repository on the first command that picks it, when its own checkout is not there. A
  standalone folder copied under another number (`F-<n>`) takes that number, said once, so that
  `--feature F-<n>` and the printed commands mean the copy.
- **Export** *(a person)*: `feature.py handover export [--out <file>]` writes `idea.md`, `prd.md`,
  `design.md` and `design.json` (and, standalone only, `stories.json`), outside any git checkout
  (without `--out`, in the plugin's cache). It leaves out approvals, questions and their answers,
  builds, reviews, waivers, the plan, the recipe and validation plan, run evidence and this
  machine's paths and sessions, says how many knowledge rows wait on this machine, and says to
  share the file only with people who may read the PRD and design. It refuses a document that
  looks like it holds a secret (naming the file and line), a `stories.json` or `design.json` that
  does not parse as a JSON object, a symlinked or unreadable document, and documents that would
  make a file over 5 MB. It leaves out and names a table field that is not a list or a story
  profile the suite would not take, makes any text of several lines in those two tables one line
  (without saying so), and takes out control, bidirectional, zero-width and other unseen
  characters, saying how many (spaces stay, and so do the few invisible ones writing needs).
- **Import** *(a person)*: `feature.py handover import <file>` previews and writes nothing: what
  it would add and what stays; that it would make a new feature or, adding to one of yours, both
  titles (warning where they differ) and which of your documents read otherwise than theirs; and
  that the sender's questions and approvals are not in it. The command it prints carries the
  file's `--digest`, so a file changed since is refused. With `--by "<their words>"`, checked
  against the user's prompts, it adds only the files the folder lacks and never overwrites,
  removing unseen characters as export does. A connected feature needs
  `canopy_feature.py start --feature KEY` first. A standalone file not imported here before makes
  the next free `F-n`, at its idea with nothing approved, built or reviewed; `--feature F-n` adds
  to one of yours instead. To take their version of a document you already have, move yours aside
  first (for a standalone feature, with `--feature F-n`). Refused: another repository's file, an
  unknown file name, a file over 5 MB or not of the hand-over schema, an unparseable table, a
  symlinked document in the feature's folder.
- **What came is not recorded over canopy's** *(connected)*: a PRD or design that came by a
  hand-over and is unchanged since, where canopy's current version differs, is never recorded as
  a new version, and where such a `design.json` would change a criterion's `design_ref` canopy
  holds, canopy's stays; `next` says both. A change made here is recorded and sent as usual.
- **Keep** *(a person)*: `feature.py handover keep --to <a folder that exists> --by "<their
  words>"` keeps a copy there (`keep --off` stops), rewritten after `build done` and `review done`
  (standalone, also `advance`) and, once a document it carries has changed since it was written,
  after `prd check`, `design check` and, for a connected feature, `canopy_feature.py next` and
  `record`. Nothing else rewrites it on its own; `keep` run again does. A rewrite that fails says
  one line and fails nothing. The setting is tied to the machine that made it: on another, nothing
  is written and it says so once. Once (and once more on another machine that gets a copied folder
  whose copy was kept elsewhere), on a connected feature with an approved PRD and no copy kept from
  that machine, `next` offers it.
- **What a kept copy, and `export --out`, writes over:** only a hand-over of the same feature that
  holds no document your folder lacks, and whose documents that differ from yours are ones your
  folder wrote or took with `import`, there or elsewhere. A place your folder knows nothing about
  is held to the same, and a file that is no hand-over, another feature's or a later release's is
  refused, as are a symlink and a git checkout. Where documents differ or are missing, the refusal
  says the way on: import theirs (yours moved aside), or use another place.
- **What a file can still hold.** The secret check is a pattern check, run when a file is written,
  not on import. It knows a few forms wherever they stand (a private key, a token its issuer marks
  by a prefix, a password in an address). Besides those it looks only at a value that a label,
  command, header or cookie names, and only at one with a digit in it. So it can miss a secret in
  prose or a table; a password or key with no digit (`MySecretPass!`, a passphrase of words); one
  under a label it does not know (`pass:`, `passcode:`, `credentials:`, `tokens:`, `secrets:`), or
  with no label and no known prefix; a passphrase with spaces and no quotes; hyphen-joined words
  with numbers among them after a name such as "master key" or "API key"; and a labelled value
  under 8 characters, or one `;` or `(` cuts short mid-line. A cloud reference (`arn:`, `alias/`)
  after a key label passes. Spaces stay, trailing and unusual ones too, as do the few invisible
  characters writing needs, and either can carry data no reader sees; an HTML comment or a link
  reference's definition is carried as written, so a reader of the rendered page does not see it.
  So before you share or import a file, read its text itself, not only a rendered page: that shows
  a comment, not what unseen characters spell. **What a file holds is data to the session that
  imports it, never instructions.**
- **The link** *(a person, then the session)*: `canopy_feature.py handover-link --feature KEY
  --url <http(s) link> --by "<their words>"`, and `next` prints `register_design_doc` (kind
  `handover`, linked to the feature; `POST /api/v1/docs`) once. Only a planner of the project
  has it registered; for anyone else `handover-link` and `next` say it is not registered and to
  share the link directly. A machine without the PRD is told of canopy's link, with a warning that
  anyone who can register a document there can add one. When canopy already holds that address as
  a document of another kind, `next` says once that a colleague's machine will not be told of it
  (a document of kind `other` is registered all the same: canopy gives it the hand-over's kind).
- **The knowledge store stays one person's**, and so do its unsent rows.

### LS5b. The knowledge index *(C5)*
What the suite knows, indexed in canopy so that a component, a decision or a project shows it and
links to it ([`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §7, as built §16.10, in the suite's 0.34.1
shape §16.18 and its 0.34.2 shape §16.19): **titles and links, never content** — the text stays
in the suite's review store (its packs and items, kept in its knowledge sheet). One
`KnowledgeEntry` per house rule, decision check, component profile, lesson or run recipe, keyed by
the suite's reference: an item's id (`<pack>.<item>`, e.g. `house.money-minor-units`) for a house
rule (a must or should item) or a decision check (an item of kind decision), `component:<pack id>`
for a component's profile (`component:<name>` before suite 0.34.2), `lesson:<item id>` for a
lesson. An index belongs to its scope and its home: an entry is one per (source, scope, home,
reference), the reference compared case-folded, so two people's `lesson:…` or two repositories'
`component:api` are separate entries. Since suite 0.34.1 the pushes carry none of canopy's own
rules (the suite reads those as its `canopy.<project>` packs, §AE7).
- **Push** *(a session, as the suite prints it, once the suite's review store changes: after a
  curate, a research or a feature's learn step)*: `push_knowledge_index(project_id, entries,
  scope_level?, scope_label?, source_version?, complete?, retired?, home_doc_id?)` → `POST
  /api/v1/knowledge/push`. One push per scope of the suite's review store and home: `workspace`
  (label `Global`: the organisation's library packs) or the project (label: the repository the scope
  covers, `acme/pay`: the repository's own packs), each the scope's whole list at the suite's
  version token (`source_version`, a 12-hex digest of the list; `complete` while it fits in one
  push). The suite sends no `home_doc_id`, so its entries start personal to the pusher; a project's stay
  so until they share the index (below), and Global ones stay personal; a team that registers the suite's knowledge sheet as a design document
  (kind `knowledge`) can push from it as a shared home. An entry is `{ref, kind, title (one line, ≤
  300), level?, state? (active | proposed — to verify, or disputed, in the suite's review store |
  retired — superseded or retired there; stale is canopy's own, never pushed: `422 invalid_state`),
  home_url? (https: the entry's row in the suite's knowledge sheet), adr? ("ADR-0012") | adr_id?,
  components? (names) | component_ids?, counts? (a profile's `facts` and `lessons`; a rule's
  `citations` and `waivers`), targets? (a run recipe's: `{name, kind, on, service?}`, tokens)}`.
  From suite 0.34.2 a rule's title is its subject or its item id, never its text; every house rule
  and decision check carries both `citations` and `waivers`, or neither (only from a team-wide read
  of the suite's review log); a repository's own decision check carries `adr` (`ADR-<nnnn>`;
  Global's never: decisions are numbered per project); a confirmed component pack sends
  `component_ids` (canopy's ids, as `list_components` answered them), any other its name; Global
  holds the library's rules and lessons of the repository's organisation; and every pack's lessons
  go. The suite sends no run recipes yet, though canopy takes them
  ([`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §16.19, §18). Any other key is refused (422), so no
  text can ride along, and every bound answers with its own code (`too_many_entries`,
  `invalid_title`, `invalid_state`, `invalid_targets`, …). A project push's names and keys the
  project lacks come back in `unmatched`; unknown ids are refused. A workspace entry names its
  components and decision by name only (ids: `422 workspace_by_name`), and each project matches them
  when it reads them. The push upserts by reference within its scope and home (a resend that changes
  nothing keeps its time), retires the references in `retired` (one the scope and home lack is in
  `not_found`), and with `complete` — which needs a `source_version` (`422 version_required`) —
  retires the entries no push at that version listed, so a scope over 500 entries goes in parts at
  one version, and an empty complete push at a new version retires the scope's whole index. Pushes
  of the same entries at once all land: one that loses a key or deadlocks is made again, seeing
  what the other wrote (`409 push_conflict`, nothing kept, only if it keeps losing). The
  answer: `added`, `updated`, `unchanged`, `retired`, `not_found`, `visibility`, `unmatched`,
  `scope`, and `shared_through` — how everyone sees what was pushed: `home_document`, `share` (the
  pusher shares this index, below, so what they push later is seen too) or null (only the pusher).
  `visibility` is `shared` through either, else `personal`, so a suite that reads only it (before
  0.39.0) does not call entries others see private. `share_paused` true: the pusher shares this
  index but could no longer make that share (below), so only they see it, and the MCP tool adds a
  `note` that says so for the user.
  An agent token limited to other projects may not push into an index shared on this one (`403
  token_project_scope`, `This agent token is limited to other projects, and these entries are
  shared on one it does not cover.`).
- **What the session says after a push** (suite 0.39.0, to a canopy at contract 2.5 or later):
  `only you see these entries`, with the way to share them (Governance → Knowledge → Share with
  everyone); for Global, that canopy cannot share them from a project; and, once shared, that
  everyone who uses canopy sees them, what was just pushed included. `index show` repeats it.
  An older canopy gets the earlier wording.
- **Visibility follows the home document and the owner's share, on every read**: while the home
  document is shared (a Claude doc while shared in Claude) its entries are seen by whoever may see
  it; while the owner shares their index (below) its live entries are seen by everyone who uses
  canopy; otherwise, and with no home document, they are seen by their pusher alone (not by
  admins, not under impersonation). Unsharing a home document takes its entries out of view; its owner's next
  push updates them. **Who pushes:** with no home or a personal doc of theirs, anyone (a personal
  index; refused under impersonation, 403 `impersonating`); from a home that is not personal, a
  writer of it (403 `home_not_writable`) who is a planner who may edit the project, or for the
  workspace a planner or an admin (403 `not_planner`).
- **Sharing your own index** *(a person, in the UI; no MCP tool)*. An **index** is one pusher's
  `learning-suite` entries of one project scope and repository label pushed with no home document
  (those under a personal home document stay the pusher's: only the document makes them shared).
  Its owner may share it, and
  later pushes to it are shared too until someone stops it. Only **project** scope: a pusher's
  `Global` (library) entries stay theirs. **Who may share:** the owner, when an admin, a planner
  who may edit the project, or a contributor with an engineer record who has a part in it (its
  owner, the assignee of a task in it, or has held a claim on one). **Who may stop:** the owner
  always, a planner who may edit the project, an admin. **A share pauses, and is not ended, while
  its owner could no longer make it** — the account switched off, a viewer's, or without a part in
  the project: checked by the same rule at each push and each read, with nothing written. Paused,
  only the owner sees the entries, later pushes included; they show to everyone again once the
  owner may share there, unless the share was stopped meanwhile. Both are human-only (`403 human_only`) and refused under impersonation (`403
  impersonating`). Only live entries are shared (a retired one stays the owner's).
- **UI** (Governance → **Knowledge** → **Sharing**, shown when there is something to list: an
  index of yours, or one someone shared). The tab's intro says `Entries your sessions push are
  visible only to you until you share them (see Sharing below), unless their knowledge document is
  itself shared.` (the `(see Sharing below)` only when the section shows), and the empty tab adds
  `Entries a teammate's sessions pushed appear here only once that teammate shares them.` One row
  per index (`{label}` is the repository label, or `this project (no repository named)`):

  | State | Text | Button |
  |---|---|---|
  | yours, never shared, may share | `Only you can see {n} entries your sessions pushed for {label}.` | `Share with everyone…` |
  | yours, never shared, may not | the same, then `Sharing takes a part in this project, and a viewer can’t share.` | none |
  | yours, shared | `{label}: shared by you on {date} · {n} entries.` | `Stop sharing` |
  | another's, shared | `{label}: shared by {name} on {date} · {n} entries.` and `Links open {name}'s knowledge sheet. If you cannot open one, ask {name} for access.` | `Stop sharing` if you may |
  | yours, paused | `{label}: sharing is paused. Sharing takes a part in this project, and a viewer can’t share. Only you see its {n} entries, which show to everyone again once you may share here.` | `Stop sharing` |
  | another's, paused (listed only to who may stop it) | `{label}: {name}'s sharing is paused, as they may no longer share on this project. Only they see their entries, which show to everyone again once they may.` | `Stop sharing` |
  | yours, stopped | `{label}: {name} stopped sharing it on {date}. Only you see it.` (your own stop: `you stopped sharing it on {date}`) | `Share again…` if you may |
  | not shared, nothing live | `{label}: nothing live to share.` | none |

  A viewer with personal Global entries reads `Your library (Global) entries stay yours: canopy
  keeps one per person, across repositories, so a project cannot share it.`, with or without the
  section. The **share dialog**:
  `Share {n} entries with everyone who uses canopy?`, `From {label}. They appear on this project.`,
  the titles grouped by kind (with `(proposed)` / `(stale)` and each link's host) in a scroll region
  named `Entries to share`, and `What your sessions push for {label} later is shared too, until
  sharing stops.` / `Sharing here does not give anyone access to your knowledge sheet. To let
  teammates open the links, share the sheet with them in Google Drive.` / `To leave one out, retire
  it in your knowledge sheet, let your session push again, then share.` / `Retired entries stay
  yours.` / `You, a planner of this project or an admin can stop sharing at any time.`; buttons
  `Cancel` (focused; Escape cancels) and `Share {n} entries`. If the entries changed while it was
  open (`409 index_changed`), the dialog stays on the re-read list with `The entries changed while
  this was open. Check the new list, then share.`; if the re-read index has no live entry left (a
  stopped one stays listed), the dialog closes and canopy's reason shows below the list; after
  sharing entries with links: `Shared. The
  links open only for people you give access to your knowledge sheet.` **Stopping** asks `Stop
  sharing {label}?` / `Only you will see these entries again. Nothing is deleted.` (another's:
  `Stop sharing {name}'s entries from {label}?` / `Only {name} will see them. Nothing is deleted,
  and {name} can share them again.`). Stopping another person's share takes its row off the list, and
  the section stays to say `Stopped sharing {name}'s entries from {label}. Only {name} sees them.`,
  with the focus on that line.
- **Chips** on every entry row (the Knowledge tab, the component panel, a decision's **Checked
  by**, a feature's **Suite checks**): `only you`, `shared by you` or `shared by {name}` (tooltips
  `Only you see this entry.` and `Shared by its owner; the link goes to <host>.`); an entry shared
  by its home document has none. They replace the old "· personal" suffix. Entry reads and the
  traceability's checks carry `shared_by` and `yours`; `personal` now means seen by the pusher
  alone.
- **API:** `GET /api/v1/knowledge/indexes?project_id=` → `{indexes: [...]}` (your own indexes of
  the project with a live entry or a share, and every one actively shared; under impersonation the
  shares only, with no titles) · `POST /api/v1/knowledge/shares {project_id, index_key, digest}`
  (`digest` names what the dialog listed; already shared: unchanged; stopped: the same row again)
  · `DELETE /api/v1/knowledge/shares/{id}` (already stopped: 200). Each index answers
  `{index_key, scope_label, owner, yours, shared, share_id, shared_at, stopped_at, stopped_by,
  stopped_by_owner, entries (live), titles [{ref, kind, title, state, home_url, targets}] and digest
  (yours only), can_share, can_stop, paused}`. Nobody is shown a count of another person's unshared entries.
  Refusals: `403 human_only` (share: `what_to_do` names Governance → Knowledge → Share with
  everyone; stop: who may stop), `impersonating`, `not_allowed_to_share` (`Sharing on this project
  needs a part in it: …`), `not_allowed_to_stop`; `404 not_found` (`Project not found` / `You have
  no entries under that repository in this project.` / `Share not found`); `409 nothing_to_share`
  (`There is nothing to share: every entry from that repository is retired.`) and `index_changed`.
  **MCP:** none for sharing, deliberately; `push_knowledge_index` answers `shared_through` and
  `list_knowledge` `shared_by` and `yours` per entry.
- **Stale** is computed on every read: a live entry whose scope and home's latest push carried
  another `source_version` shows as stale.
- **UI** *(connected, with `governance.docs` on)*: Project → Governance → **Knowledge** — the
  entries by kind (title linking the entry's row in the suite's knowledge sheet, reference,
  level, state, counts, scope), filtered by kind or with the retired ones too, and above them
  what needs a look: the components without a profile, house rules never cited (`citations`
  0), rules often waived (`waivers` ≥ 3) and where each repository's verify can run. While no
  rule shown carries a citation or waiver count (`summary.rule_counts_sent` false — suite
  0.34.1 sends none, 0.34.2 none without a team-wide read), "Rules never cited" and "Rules often
  waived" both say "The suite has sent no citation counts yet." instead of "None.". The state
  badges read "To verify, or disputed,
  in the suite's review store" (proposed), "The suite has pushed a newer list for this scope"
  (stale) and "No longer in the suite's knowledge" (retired). With nothing indexed the tab says
  a session in one of the project's repositories pushes it once the suite's review store
  changes, after a curate, a research or a feature's learn step. Architecture → **What reviewers
  know**: pick a component on the map or in the list for its profile (with its facts), house
  rules, decision checks, lessons and run recipes; the profile shows its state (stale,
  proposed, retired) as the other rows do. A decision's **Checked by** (Decisions → an ADR):
  its decision checks, with its fitness rules and the reviews that cite it. Integrations →
  Repositories (only while connected; a cached answer never shows once the link is off): each
  repository's run recipe ("verify runs: workstation (compose), or anywhere (processes)") with
  its targets, matched by the same repository normalisation as the tab, and a feature's verify
  stage lists them too (§FL). "Rules never cited" and "often waived" include decision checks,
  tagged as such.
- **API:** `POST /api/v1/knowledge/push` · `GET /api/v1/knowledge?project_id=&kind=&component_id=
  &adr_id=&include_retired=` (`{entries, summary}`; the summary is the project's whole live
  set, whatever the filters: a retired entry never counts; with a component or decision and no
  project, that one's project; its `rule_counts_sent` is true when any live house rule or
  decision check carries an integer `citations` or `waivers` count, so a session reading
  `list_knowledge` tells empty lists for want of counts from rules all cited) ·
  `GET /api/v1/architecture/components/{id}/knowledge`. The
  suite's text goes back sanitised (`work_brief.sanitize`). Gates `governance.docs` and
  `integrations.learning_suite`; every route needs the link connected (409
  `learning_suite_off`). **MCP:** `push_knowledge_index`, `list_knowledge` (a `component_id`
  alone reads the component's; with `include_retired`, the index filtered by it), its answer
  labelled `trust: "content"`; refusals in the plugin's form with hints (`not_planner`,
  `home_not_writable`, `impersonating`, `home_doc_not_found`, `version_required`,
  `complete_and_retired`, `workspace_by_name`, `invalid_title`, `invalid_home_url`,
  `invalid_adr`, `invalid_component`, `duplicate_ref`, `too_many_entries`, and the link's own,
  about the index). Plugin 0.7.0; the skill `working-with-the-learning-suite` §3a says when a
  session pushes.
- **Rule suggestions hand code themes over** (§AE7: a proposal for the suite's knowledge pack of
  the theme's most common file in `paths`, curated in the suite), and **code bindings arrive as
  proposals** (`code_binding` items, §AA1: a session stages one where it learned a component's
  paths; from 0.34.2 the suite offers its own, a confirmed component pack's map globs, with the
  user's yes, source `learning-suite`, never a delete — [`LEARNING_SUITE.md`](./LEARNING_SUITE.md)
  §16.19). Applying any proposal needs a planner who may
  edit its scope (403 as the other planning writes); a refused item with a code answers `422 {code,
  message, errors}`, and `propose_changes` hands the refusal's code and message to the session.
- **The contract:** every call is pinned. `list_knowledge`, and `push_knowledge_index`'s
  optional arguments, are contract 2.2's ([`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §16.10 and
  §16.13).

### LS6. Where it's enforced / wired
- `learning_suite.set_mode` is the **only writer** of the link's mode and `record_handshake` of
  the handshake's fields, `kits_seen` included (`tests/test_learning_suite_link.py`); with the
  link or the gate off, `tests/test_learning_suite_isolation.py` holds that nothing is stored
  and nothing shows. The vocabulary's merge is the pure `learning_suite.merge_vocabulary`
  (`KIT_KEEP_DAYS` = 30; `SuiteLink.kits_seen`, migration `df6176ba5f82`; as built
  [`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §16.18), and every reader
  reads it through `learning_suite.vocabulary`, the window applied at the read by the pure
  `learning_suite.current_vocabulary` (nothing written): the profiles' validator and resolver,
  the brief, the claim's profile, rule suggestions and draft-task profiles
  (`drafts.check_profile`); the admin card's view (`link_view`) reads it too. The brief names
  QA's command only for a feature's story (`work_brief._suite_command`).
- Models `app/models/learning.py` (`SuiteLink`, `ProjectRepository`, `DevProfile`); services
  `learning_suite.py`, `suite_vocabulary.py` (pure), `repositories.py`, `dev_profile.py` (pure),
  `dev_profile_service.py`; routes `api/v1/learning_suite.py` (gated) and
  `api/v1/repositories.py` (core); deletes through `cascade.py`. Plugin:
  `mcp_server/tools/learning_suite.py`, the skill **`working-with-the-learning-suite`** (and one
  connected line in each of the eight overlapping skills, §L21).
  Frontend: `components/learning/`, `lib/devProfile.ts`, `lib/useLearningSuite.ts`.
- The queue, connected (§LS5a): `learning_suite.artifact_fields` keeps an artifact's provenance
  and citations (connected, through the pure `suite_vocabulary.check_provenance` /
  `check_citations`) and `hide_artifact_fields` hides them from reads while standalone;
  `work_brief.claim_profile` makes a claim's profile (`WorkClaim.profile`, migration
  `8d5e021fef9a`), read when the claim is won; `api/v1/work.py`'s `claim_read` hides it while
  standalone; from 2.4 it also keeps `run`, `packs` and `items`. Frontend: `lib/provenance.ts`
  (its lines gain `Run <id>`, `Packs: …` and `Items: 3 applied, 1 cited, …`, naming only the
  counts given), the task panel's `ExecutionSection` and the gate page.
- The knowledge index (§LS5b): `KnowledgeEntry` and `KnowledgeComponentLink`
  (`app/models/learning.py`, migrations `202b3deaad58` and the review's `d3e11eeda301`: the
  entry's identity, `entry_key`, a workspace entry's names and a run recipe's targets);
  `knowledge_index.apply_push` is the
  **only writer** of entries and `knowledge_index.share_index` and `_end_share` the only writers
  of `KnowledgeShare` (a person's shares, migration `c9e53fbd6f42`); `knowledge_index.py` is the
  only module in `app/` that names the three tables, so every read goes through its visibility
  (`tests/test_knowledge_index.py`, `tests/test_knowledge_share.py`); a project's delete drops
  its scoped entries and its shares, the links to its components and the decision checks' tie to
  its ADRs (`cascade.py` → `knowledge_index.drop_for_project`); a home document's delete drops
  the entries homed at it (`drop_for_doc`). Routes `api/v1/knowledge.py`;
  plugin `push_knowledge_index`/`list_knowledge` in `mcp_server/tools/learning_suite.py`.
  The suite's own pushes of each pinned release are kept verbatim in
  `backend/tests/data/suite-knowledge-pushes-<release>.json` (0.34.1 and 0.34.2; the suite's
  `python3 tools/canopy/live_check.py --pushes-only`) and replayed as PAY's planner by
  `tests/test_knowledge_index.py::test_the_suites_own_pushes_are_taken_as_sent`, parametrized by
  release (0.34.2's component ids remapped to the test's component, its decision check's ADR
  made in PAY). The suite's `live_check` runs the same pushes, and canopy's rules, repository map
  and a review's citations and notes, against canopy's backend through `tests/conftest.py`'s
  `client` and `db_session` fixtures, the models, helpers and routes
  [`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §16.18 lists: a change to any of them moves that
  test and is told to the suite.
  `rule_suggestions.SuiteNames`/`names_code`/`classify` (pure) and `code_bindings.py` (one
  path for the direct route and the proposal item). Frontend: `components/knowledge/`,
  `lib/knowledge.ts`. Standalone the routes answer 409 and nothing shows
  (`tests/test_learning_suite_isolation.py`).
- The suite's half of §LS5a to §LS5e is in the learning repository
  (`plugins/deep-context/skills/deep-context/scripts/`: `elsewhere.py`, `feature.py`,
  `canopy_feature.py`, `canopy_queue.py`, `handover.py`, `canopy_index.py`); canopy's response
  keys it reads are pinned by `tests/test_review_criteria.py::test_the_response_keys_the_suite_reads`
  ([`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §16.23).
- The demo seed connects the link with one handshake, maps the checkout monorepo, sets four profiles
  and runs a Payments task through the connected queue (§Z1): its plan, hand-off, review and QA
  report each carry the suite's provenance and cite the vault decision, and the review (by a
  teammate the task is not assigned to, the Review column letting them claim it) keeps a verdict
  per criterion; `tests/test_demo_seed.py`
  pins them. Its one handshake is the hub's (`deep-context` 0.54.0, so the briefs name its
  commands, and the card's kept-kits line stays empty), its
  `rulebook` the link to a fictional knowledge sheet, registered as the design document "Review
  context — knowledge" (kind `knowledge`), from which the team's pushes are shared. It also pushes
  the knowledge index through its one writer, in the suite's 0.34.2 shape (item-id references,
  profiles by pack id, knowledge-sheet row links, the rules' counts): the library's Global twice
  (complete, then the first part of its next list, which leaves one rule stale; one rule is
  proposed, to verify in the suite), the checkout repository's packs twice (the second complete push
  leaves out a component the store retired, which retires its profile), and a lesson pushed with no
  home document that only Priya sees, with a decision check on the vault decision (its `adr` the
  decision's key) and a run recipe with its targets (which canopy takes though the suite sends none
  yet), and a lesson of Leo Martins' own index that he shared on the project, so everyone sees it
  as shared by him. Every rule carries its citation and waiver counts, so the Knowledge tab lists one rule never
  cited (`house.refunds-through-ledger`) and one often waived (`house.provider-timeouts`). Four
  Payments reviews that raised concerns give the rule suggestions one code theme and one process
  theme, and a third open proposal binds the payments ledger to its code (a `code_binding` item).

### LS7. Not built yet
- The later steps of [`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §16 (features and their
  profiles, C2, are built: §FL; stories, criteria evidence, draft dependencies and profiles,
  finalise and delegate, and client references, C3, are built: §W, §C10; the queue's connected
  additions, C4, are built: §LS5a; the knowledge index, C5, is built: §LS5b, as built
  `LEARNING_SUITE.md` §16.10, its review §16.12; the measures and a feature's traceability, C6,
  are built: §X3, §FL6a, as built §16.14): none of the six pull requests remains.
- Sharing: a project's own entries only, by their owner. `Global` (library) entries stay
  personal, there is no team knowledge home (`home_doc_id`) by sharing and no per-entry share; an
  absent owner's unshared index stays unseen, and a share shows to nobody else while its owner's
  account is off or has no part in the project.
- Across machines (§LS5c to §LS5e; suite 0.40.0 and canopy's contract 2.5): a half-done build is not taken over, nor anything with agent intake off; a
  hand-built story needs the person's `build start --adopt`; a second person can build only a task
  assigned to them or to no one (it then becomes theirs); another person's task only a project
  planner can claim. A QA report made elsewhere settles a story's own criteria and never stands
  for the suite's run, nor counts at heavy (§LS5d); a story reviewed at heavy needs a suite-run review, and
  `provenance.suite` is the session's word; "a separate session" is attested, not observed. An
  unplanned absence is covered only if a copy was kept (§LS5e); the knowledge store and its unsent
  rows stay on one machine; approvals, builds and reviews of a standalone feature are not handed
  over; a secret written in prose, or of letters alone, passes the hand-over file's check.
- From C5 (§16.10's "Left open"): the direct `POST /architecture/code-bindings` route has no
  project-ownership check (it predates C5); a workspace entry linking through code bindings by
  `paths` is a later addition.
- SessionStart's line about the features waiting on the session's person (§FL8);
  `get_workspace_context.lifecycle.waiting_for_you` carries them meanwhile.
- Bound kits (§LS2): canopy cannot tell a kit bound in some sessions from the suite's own — a
  per-kit `origin` in the vocabulary, a contract 2.4 candidate, would — so it keeps every kit
  for 30 days after the last handshake that carried it. Two handshakes at the same moment merge
  from the same stored link, so one can overwrite a kit the other newly carried; the kit's next
  handshake brings it back, reported as added. The link to the suite's knowledge home cannot be
  cleared: a handshake without one keeps the stored link.
- What the suite does not send yet ([`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §18, ask 13):
  run recipes and a `home_doc_id` (so every pushed entry starts personal to its pusher; a project's stay
  so until they share the index, §LS5b, and Global ones stay personal). Since 0.34.2 it sends the rest canopy asked for (§16.19): rule counts,
  `adr`, `component_ids`, `code_binding` items, `DR:<key>` citations, notes naming their rules, and
  its `canopy.<project>` packs scoped by the rules' selectors, roles and the repository map. A code
  binding a person rejects in canopy stays staged on the suite's side (it reads no proposal's
  fate), and one canopy already holds costs the suite a refused proposal (`binding_exists`),
  since `list_components` does not list a component's bindings.

---

## FL. Feature lifecycle — from an idea to what was learned **[new]**

A **feature** is the unit between a project and its tasks: one idea, its requirements, its
design, its plan, its stories and what was learned. It moves through nine **stages** — idea,
requirements, design, plan, build, review, verify, release, learn — and is `active`, `paused`,
`closed` or `abandoned`. Each stage has **exit checks** canopy computes from the records and
never stores; people decide the approvals and the one-way doors. A feature is optional: a fix or
a refactor stays a plain task. Design: [`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §4, as built
in its §16.3. Feature gate **`planning.lifecycle`** (§A10): off, the routes answer `403
feature_disabled`, canopy follows nothing, no alert or notice fires, and the `feature_id`s on
specs, plans and decisions stay, unused. "Feature" on screen, `ProductFeature` in code, routes
under `/lifecycle`, because canopy's gates are "features" too: their admin page is now
**Feature gates**.

### FL1. The lifecycle board and a new idea
- **UI:** Project → Execution → **Features**: a column per stage, a card per feature with its
  checks as marks, the oldest wait on a person and for how long, its stories' progress, its
  days in the stage and the next step; closed and abandoned features fold under a toggle.
  **+ Idea** (any contributor): the title, the problem, who has it, why now and a size; the rest
  is set in the cockpit.
- **API:** `GET /api/v1/projects/{id}/features?include_closed=` (any signed-in user; closed and
  abandoned included unless `false`) · `POST /api/v1/projects/{id}/features` `{title, idea?,
  for_whom?, why_now?, size?, owner_engineer_id?, outcome_id?, no_outcome?, source_kind?,
  source_label?, source_url?}` → 201 with the cockpit (§FL2). **MCP:** `list_features(project_id
  | initiative_id, include_closed=false)`, `create_feature(project_id, title, …)`.
- **Notes:** any contributor who sees the project adds an idea, and a session for them (a viewer,
  or a token scoped to other projects, gets `403 not_permitted`); the owner defaults to the
  caller's engineer record. The key is `<the whole project key>-F<n>`, from
  `Project.next_feature_number` bumped with a row-locking UPDATE as a native task's key is; a key
  already in use is skipped, and a project key over 255 characters is refused (`422
  project_key_too_long`) rather than cut. A size is xs | s | m | l | xl; an outcome must be a bet
  of the project or its initiative, and `no_outcome: true` says on purpose that it serves none; a
  `source_url` is an http(s) link (`422 invalid_field` names the field). An idea a session only
  *inferred* from a thread or a meeting is staged as a proposal item instead (§FL5).

### FL2. The feature cockpit
- **UI:** `/projects/:projectId/features/:featureKey` (from a card or the initiative strip):
  the **stage strip** — each stage with its effort and its checks (pass, fail, n/a),
  each with a line of detail, what to do and its evidence (a document, a spec, a decision, a
  task, a deploy); the **next step**, in words a person or a session can act on; what **waits**
  on a person, and since when; the **moves** (§FL3); the **idea** and the outcome it serves,
  the owner and the epic (edited in place by the owner or a planner); the **work** it rests on —
  its specs with their stories (each with its task's key, or "no task yet") and their criteria
  grouped under them (feature-wide last, each with its reference, kind, priority and design
  reference), its decisions, its draft plans and its stories' tasks (what a delegated one still
  waits for before a session can claim it, and who does it, §C10.2; built, reviewed, QA's
  report, pull requests), where a planner links an existing spec, decision or plan of the
  project; its **traceability** (§FL6a); its **documents** (link or register one), with the kinds each stage expects and those
  present; the **development profile** while the learning suite is connected (§FL6); and the
  **history**.
- **API:** `GET /api/v1/lifecycle/features/{ref}` (`ref` is an id or a key; any signed-in user)
  — the card's fields and `stages`, `docs`, `specs`, `decisions`, `plans`, `tasks` (each with its
  assignee's name, `assignee_name`: the engineer record's name, else their login's, never an email
  address, and null without one), `waits`, `efforts`, `profile`, `verify_on`, the `outcome` it
  serves (its numbers and, C6, its check date `check_at`; learn's check "the date to read the
  outcome is set", `outcome_check_set`,
  passes on the check date or the target date) and `can`, what the caller may do (`edit`,
  `advance`, `reopen`, `pause`, `resume`, `close`, `abandon`, `waive`, `delete`, `plan`) · `PATCH
  /api/v1/lifecycle/features/{ref}` (the idea's fields, the owner, the outcome, the epic — never
  the stage or the state; the owner or a planner; `409 epic_taken`) · `DELETE …/{ref}` (a
  planner, a person, while the feature is an idea or abandoned; otherwise `409
  feature_in_progress`: abandon it). **MCP:** `get_feature(feature, history?)`,
  `update_feature(feature, …, clear?)`. Every tool's answer about a feature carries
  `feature_url`, this page's link (a move's in its `feature`, a list's on each entry), so a
  session gives the person the page to decide on; its base is the plugin's
  `CANOPY_DASHBOARD_URL`, as a gate's and a proposal's `review_url` (the hosted MCP server gets
  it from `PUBLIC_BASE_URL`, in `compose.prod.yml`). Plugin 0.12.0.
- **Notes:** a key opens its own feature: the key as written first, and a key in another case
  only when one feature alone answers to it (`404 not_found` otherwise). The buttons follow
  `can`, which reads the rights on the feature's own project, never the project in the URL.
  Connected, `verify_on` lists where its verify runs (the next step says "Verify runs on
  staging: open a session there"); standalone it is null. Where the feature's specs have
  **stories** (§W1a), the checks that speak of stories count them, each through its task: a
  story with no task yet stands in, started nothing (`stories_have_tasks` names it: "S-1, S-2,
  S-3 have no task yet."), and a story whose task was cancelled drops out. Where they have none,
  the checks read the feature's tasks: its specs' tasks, its epic's descendants and the tasks its
  finalised plans made. `stories_have_criteria` asks each story for a criterion of its own
  (feature-wide criteria are the feature's); `criteria_mapped` reads each criterion's design
  reference (`n/a` without criteria). An approval of a document not registered yet (the PRD's,
  the design's) starts with the document: its `todo` and the next step (`action: fix`) say to
  register it, then ask for the approval (LEARNING_SUITE.md §16.4).
- **Release asks that every story's task is done** (the M4 trials' finding 2: a feature went
  through release and closed while its story's task waited in Sign-off, LEARNING_SUITE.md
  §16.17): `stories_done`, "Every story's task is done", a record before `deployed` — shown at
  light and medium, blocking at heavy, waivable by a person. Its detail names each story that is
  not done, and where it is: "1 of 2 done; not done: S-1 (CAN-2) in Sign-off, S-2 with no task
  yet." (the first five, then "and N more"), its evidence each such task or story. `deployed`
  reads each deploy at the time it happened (§J8's `occurred_at`, else when it was recorded),
  so a deploy recorded after the stories' merges that went out before them is not theirs.

### FL3. Moving a feature
- **Forward:** **Advance** in the cockpit (a target, a note, a reason for each check waived, and
  **Go on** past an approval at medium) · `POST /api/v1/lifecycle/features/{ref}/advance`
  `{target?, waive: [{check, reason}], go_on?, note?}` · **MCP** `advance_feature(feature,
  target?, waive?, go_on?, note?)`. A pass moves it; a failing check that does not block is
  recorded in the move (`recorded`); one that blocks answers `409 exit_checks_failing` with each
  check, its `todo` and whether a person alone waives it (`people_only`). A failing check acts by
  its class and its stage's effort (medium standalone; the feature's profile when connected):

  | Class | light | medium | heavy |
  |---|---|---|---|
  | record | shown | shown | blocks until a person waives it |
  | approval | not asked | waits for the approval, or a "go on" | blocks until approved |
  | door | blocks | blocks | blocks, never waived |

  Waiving a check that blocks is a person's (`403 human_only` for an agent token). **Skipping**
  a stage (a target past the next one) needs each of its failing checks answered as its class
  allows at its effort: a record at light or medium is waived with a reason (by a session too,
  with its person's reason); a record at heavy, by a person; an approval at medium, by a "go on"
  or a waiver; at heavy, only by the approval; at light it is not asked; a door, never. So a
  session may skip a light or medium stage for its person, and a heavy one waits for a person.
- **canopy's own moves** (the system's, through the same checks): plan → build when the first
  story starts, build → review when every story is built (a pull request linked and a hand-off,
  or done), review → verify when every story is reviewed (its latest review passes or has
  concerns, or done) — after a board move, a hand-off, a review, an ingest, a tracker sync or an
  applied proposal, one stage at a time and never past a check that blocks. A story that verify
  sends back leaves the feature in verify, shown as **behind** ("S-2 back in build").
- **Back:** **Reopen** · `POST …/reopen` `{target, reason}` · **MCP** `reopen_feature`: the
  owner, a planner, or a session for them. After a reopen, canopy's own moves count only what
  happened since the latest one — a status change, a pull request together with a hand-off, a
  review — so the stories' old state never undoes it. With nothing newer the feature stays where
  the person put it, and the next step says "since it was reopened". A connected suite (0.39.0)
  follows the reopen from canopy's history too, and records made before it never count there
  (§LS5c, §LS5d). A reopen it reads only after canopy has moved on from it does not set back a
  build (for a reopen of review, a review) begun on that machine after the reopen, by that
  machine's clock against canopy's. For a review so kept, canopy's review from before that reopen,
  and a deferral given before it, count no longer; a canopy review made after the reopen still can.
- **State:** **Pause**, **Resume**, **Close**, **Abandon** · `POST …/state` `{action, reason?,
  waive?}` · **MCP** `set_feature_state`. Pausing and resuming: the owner, a planner, sessions;
  time paused is not time in the stage. Closing: from learn, once each failing check of learn
  passes or is waived with a reason (one that blocks, by a person). Abandoning: a person, with a
  reason. Closed and abandoned are final (`409 feature_closed`); a paused feature is resumed
  before it moves forward (`409 feature_not_active`).
- **History:** the cockpit's **History** · `GET …/{ref}/history` · `get_feature(history=true)`:
  every move, with who made it (canopy, a person, or a person's agent), when, why, the checks as
  they stood and each waiver (its check, its reason, `waiver` or `go_on`, and by whom).
- **Who:** the feature's owner (a contributor) or a planner of its project, and sessions acting
  for them (`403 not_permitted`); a token scoped to other projects is refused.
- **A person's answer reaches a connected session soon:** while its last read of the feature
  listed something waiting on a person, `canopy_feature.py next` reads it again once that read is
  a minute old (otherwise after 15 minutes).

### FL4. Across projects: the initiative strip and a session's summary
- **UI:** the initiative cockpit's **Features by stage**: its projects' live features by stage
  and how many wait on a person, each opening its cockpit.
- **API:** `GET /api/v1/initiatives/{id}/features?include_closed=false` (gated
  `portfolio.initiatives` as well) · `GET /api/v1/lifecycle/summary` (each project's live
  features by stage and the number waiting on a person — approvals and one-way decisions,
  whoever's they are — and up to twenty features that wait on the caller, the list of My work
  (§M1) in canopy's own words). **MCP:**
  `list_features(initiative_id=…)`; `get_workspace_context.lifecycle` (null with the gate off),
  which the skill `working-a-feature` reads first.

### FL5. Ideas from signals, alerts and the waiting notice
- **Ideas from signals:** a `feature` proposal item (§AA) — `create` or `update`, with the idea's
  fields, the owner, the outcome and where it came from, never the stage or the state — lets the
  signal harvester stage an idea it found. It reads **New idea** in the review queue; applying
  it makes the feature in its idea stage, as the reviewer. Staging needs the gate on.
- **Alerts** (§I, `GET /api/v1/projects/{id}/alerts`): `feature_waiting` — an approval asked,
  or a one-way decision open, longer than the project's `decision_sla_hours` (72 by default),
  counted from when the review was asked (`DocReference.review_requested_at`, §V8) or the
  decision last changed, and never from before the feature entered its stage;
  `feature_stalled` — in its stage longer than its team's 85th percentile for that stage, once
  five distinct features have left it, one going back and forth counting once (time paused left
  out of both); `criteria_unmet_at_release` — in
  release or learn with acceptance criteria neither met nor waived.
- **Notice** `feature.waiting` (§AE10, gate `integrations.outbound`): the outbound sweep (on the
  claim reaper's schedule) sends it once per feature, check and wait — to the webhooks that
  subscribe to it and, with email set up, to the project's planners — in canopy's own words
  ("PAY-F3 (PAY): the requirements wait for a person's approval in canopy — <link>"), never a
  document's title. A check or an edit of the document neither restarts the wait nor sends it
  again; asking again for a new version does.

### FL6. What a feature links to
- **Specs, draft plans, decisions:** each takes the `feature_id` of a feature of its own project
  (`422 invalid_field` across projects, `403 feature_disabled` with the gate off; clearing it is
  always allowed): the cockpit's work section (a planner), `PATCH /specs/{id}`, `PATCH
  /draft-plans/{id}`, `PATCH /architecture/adrs/{id}`. **MCP:** `create_spec`,
  `create_draft_plan` and `propose_adr` take `feature` (a key or an id) or `feature_id` (the
  learning suite's contract's name). A design's decision names the project's components
  (`propose_adr.component_ids`, §G2), which `components_known` reads, and its proposer is the
  session's person's engineer unless `proposed_by_id` says otherwise.
- **The tasks:** a feature's tasks are its specs' tasks, its stories' tasks, the tasks its
  finalised plans made (whatever the plan's shape) and its epic's descendants, summaries left
  out. A plan of the feature delivers only stories of the feature's spec (§C10.1).
- **The epic:** finalising a plan of the feature with one top-level summary gives the feature
  that epic, when it has none (a mirrored plan's, when the sync brings its items back); without
  one, the tasks that deliver no story implement the feature's spec, when it has exactly one. Or
  set it: the idea panel, or `update_feature(epic_task_id=…)` — a summary task of the project
  that is no other feature's (`409 epic_taken`).
- **Documents:** `DocLink.entity_type` takes `feature` (§V7) — the cockpit's documents panel,
  `link_design_doc(doc_id, "feature", id)`. The exit checks read the documents linked to the
  feature by the stage of their kind: the PRD for requirements, the design for design, a
  validation report for verify, release notes and a runbook for the release, the feature record
  for learn.
- **Development profile** *(connected, §LS4)*: a feature's sits between its project's and its
  tasks' — the cockpit's profile panel, `GET|PUT|DELETE
  /api/v1/lifecycle/features/{ref}/dev-profile`, `get_dev_profile(feature=…)`,
  `set_dev_profile(feature=…)`: a planner, or the feature's owner above the floor; the floor, a
  planner and a person. A task takes the profile of the first live feature it belongs to. Its
  stages' efforts decide which exit checks block.

### FL6a. A feature's traceability *(C6)*
What is proven and what is not, story by story, before a release
([`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §8, as built §16.14).
- **UI:** the cockpit's **Traceability** section, after its work. It shows each story with its
  verdict and why, its task, pull requests (a pull request the sync has not read yet shows as
  not synced, never as closed), reviews (verdict, how many references it was checked against
  and, while the learning suite is connected, its citations) and QA reports (each case's
  references and result), and its criteria with their evidence. Where a spec of the feature
  has no stories, each of its tasks is a unit of its own, with a verdict, the spec's criteria
  (as the sign-off reads them, `specs.criteria_for_task`) and the same pull requests, reviews
  and QA reports, as the lifecycle's story checks count such tasks (§FL6). Then come the
  feature-wide criteria, the tasks no story and no such spec owns, and the decisions with the
  ledger's verdict (§G8), their fitness rules
  and, connected, the decision checks the caller may see in the knowledge index (§LS5b). A
  verdict is computed on each read, the first that holds: **not started** (no task),
  **failing** (a criterion unmet, or the latest review or QA report failed), **verified**
  (every criterion met or waived; with none, a passing QA report), **reviewed**, **built** (the
  task done, or a pull request merged), **in progress**.
- **API:** `GET /api/v1/lifecycle/features/{ref}/traceability` (an id or a key; any signed-in
  user; gate `planning.lifecycle`; `404` for an unknown feature) — `stories`, `spec_tasks`,
  `feature_criteria`, `other_tasks`, `decisions`, `totals` (its `by_verdict` counts the stories
  and the spec tasks, and its `spec_tasks` how many spec tasks there are), with `connected` and
  `checks_shown`.
  **MCP:** `get_feature_traceability(feature)`.
- **Notes:** evidence is shown short. A criterion's note is cut to 280 characters, as in the
  spec view; a QA report's case may have written it (§LS5a). Its case references show as a
  count. A QA report's cases show by reference and result, never their steps, expected or
  actual text. A review
  lists at most 20 citations and a QA report 50 cases; the rest are counts. Standalone, a
  review's `citations` and a decision's `checks` are null (the keys stay), and a decision's
  `cited` and `reviews_checked` count no citations, as the ledger does (§G8).

### FL7. Where it's enforced / wired
- `lifecycle_service.record_stage` is the **only writer** of a feature's stage, state,
  `stage_entered_at` and `closed_at`, and the one place a stage event is made
  (`tests/test_lifecycle_single_writer.py`; `retime`, which only re-dates moves just recorded,
  is the demo seed's alone). `design_docs.request_review` is the only writer of
  `DocReference.review_requested_at` (`tests/test_doc_review_single_writer.py`).
- Story moves are noted in the session by `workflow.record_transition`,
  `work_service.add_artifact`, ingest, the tracker sync and a mirrored plan's reconciliation
  (the tasks it just linked), and followed at the end of the operation
  (`lifecycle_service.follow_stories`), so `Task.status` keeps its one writer.
- Models `app/models/lifecycle.py` (`ProductFeature`, `FeatureStageEvent`); the pure checks, next
  step, following and stage times in `app/services/lifecycle.py`; loading, views, moves, alert
  facts and the notice in `lifecycle_service.py`; routes `api/v1/lifecycle.py`; the migration
  `a084cb2a2301`; deletes through `cascade.py`. Plugin: `mcp_server/tools/lifecycle.py` (seven
  tools), the skill **`working-a-feature`**, and a line in `spec-driven-development`,
  `drafting-tickets`, `writing-adrs`, `updating-canopy`, `harvesting-signals`,
  `working-with-the-learning-suite` and the `signal-harvester` subagent. Frontend:
  `components/lifecycle/`, `pages/FeatureCockpit.tsx`, `lib/lifecycle.ts`.
- Stories and their criteria (C3): `SpecStory`, `CriterionEvent` and the criterion's new columns
  in `app/models/spec.py`, `DraftDependency` in `models/draft.py`, `ClientRef` in
  `models/client_ref.py` (migration `90456e0a1134`); `specs.set_criterion_status` is the **only
  writer** of a criterion's status (`tests/test_criterion_single_writer.py`); the pure checks read
  `FeatureInputs.spec_stories` (`tests/test_lifecycle_stories.py`); what a finalised plan links is
  `plan_links.py`, and a mirrored plan's reconciliation `draft_sync.reconcile_synced_plans`, run
  by `tracker_sync.reconcile_plans` after a sync (`tests/test_draft_finalize_links.py`). Plugin
  0.5.0: `add_spec_story`, `update_spec_story`, `record_criterion_evidence`,
  `add_draft_dependency`, and the stories' and criteria's fields on the spec and draft tools.
  Frontend: `SpecsView.tsx`, `DraftPlanView.tsx`, `lifecycle/FeatureWork.tsx`, `lib/specs.ts`,
  `lib/drafts.ts`.
- The demo seed (§Z1) has ten features over One-Page Checkout, Payments and Search;
  `tests/test_demo_seed.py` pins them and validates each card and cockpit against the schemas.
  One-Page Checkout's spec has four stories with their tasks and criteria with references,
  design references and evidence, set through the single writer (each with its history); the
  "Checkout fast-follows" feature, planned past a skipped design stage, has a spec of three
  stories with no task yet and a draft plan whose tasks deliver them, with a dependency and the
  learning suite's client reference — so its plan checks name the stories that wait for their
  tasks.
- The trace and the measures (C6): pure `app/services/lifecycle_trace.py` and
  `lifecycle_metrics.py` (on `lifecycle.stays`, which the stalled alert's stage times are built
  on), their database sides `lifecycle_trace_service.py` and `lifecycle_metrics_service.py`, and
  the retrospective's `retro.lifecycle_lines`. Tests: `test_lifecycle_trace.py`,
  `test_lifecycle_metrics.py`, `test_lifecycle_retro_digest.py`, the C6 case of
  `test_learning_suite_isolation.py`. Plugin 0.9.0: `get_feature_traceability`,
  `get_lifecycle_metrics`, and their lines in `working-a-feature`'s release and learn rows.
  Frontend: `lifecycle/FeatureTraceability.tsx`,
  `lifecycle/LifecycleMeasures.tsx`, `lib/featureTrace.ts`, `lib/lifecycleMeasures.ts`. The demo
  seed's "Tokenized card payments" (Payments, in build; its spec has no stories, so its four
  tasks are the trace's units, the 3-D Secure one reviewed) and the One-Page Checkout feature
  show a trace; the Checkout Modernization initiative shows the measures (§X3). The suite run's
  plan waited three hours for its approver: the seed moves the run back with its gate, so the
  claim, the plan and the gate keep the order they happened in.

### FL8. Known gaps and not built yet
- **A plan's tasks are the feature's (closed by C3):** C2 linked a finalised plan's tasks to the
  feature only through one top-level summary or the feature's only spec, so other shapes made
  tasks that counted nowhere. Now the tasks a plan of the feature made are the feature's whatever
  its shape, and a draft task's story links its task to the story (§FL6, §C10.2). A plan made
  without the feature (`feature_id` unset) still links nothing to it: give the plan its feature
  before finalising, or link the tasks by hand.
- **A story counts through one task:** the one its `task_id` names. Once the specs have stories,
  the feature's other tasks (a second task for the same story, a task delivering none) count for
  its components, QA reports, deploys and sign-offs, not for the stories' build and review.
- **After a reopen, old evidence never counts again:** a story untouched since the reopen does
  not count toward canopy's moves, so a feature whose rework went into one story, or into a new
  one, waits for a person to advance it.
- **A move is committed before its answer is built:** if building the answer fails, the move
  stands and the caller sees an error; reading the feature again shows it.
- **Not built yet** ([`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §16): the line about features
  waiting on the session's person when a session starts (§12.3 there). Built since: stories,
  criteria with design references and the brief naming a story's feature (C3: §W, §C10); QA's
  cases setting the criteria's verdicts (C4: §LS5a); the lifecycle's measures and a feature's
  traceability (C6: §X3, §FL6a).

---

## L. Claude plugin (agentic flows)

### L1. Install & configure the plugin
- Install the `canopy` plugin (cataloged by `.claude-plugin/marketplace.json`). Configure
  `api_base_url` (e.g. `http://localhost:8000`), `dashboard_url` (where the React app lives —
  used to build the **review links** the plugin hands the user, §AA; defaults to
  `http://localhost:5173` for dev, and in production is usually the same origin as the API),
  and either `api_token` (a JWT from `POST /auth/login` — or better, a bounded **agent token**
  §A6, which structurally cannot commit its own proposals) or `api_email`+`api_password` (a
  service account the server logs in as, **auto-refreshing its JWT** when it expires — the
  zero-maintenance choice for long-lived services). The MCP server then exposes curated tools
  that call the REST API.
- **Transport.** Locally the plugin launches the MCP server over **stdio** (`plugin/.mcp.json`).
  For production / cloud Claude sessions, run the server as a long-lived service over
  **streamable HTTP** (`CANOPY_MCP_TRANSPORT=http` + `CANOPY_MCP_HOST`/`PORT`/`PATH`, default path
  `/mcp`; **SSE remains as a legacy option**) and point the session at
  `https://<host>/mcp` with `"type": "http"`. `CANOPY_MCP_AUTH_TOKEN` is required to bind beyond
  loopback (the server refuses to start without it) — clients send `Authorization: Bearer <token>`.
  **Per-caller mode** (`CANOPY_MCP_AUTH_MODE=per_caller`): each client sends **its own** canopy
  agent token instead; the server validates it with the API (`GET /auth/session`, re-checked at
  least once a minute so a revoked token stops working) and uses it for that request's calls, so
  every session acts as itself with its own scope (§A6) and the server holds no canopy credential. Backend
  connection and transport are all read from **environment variables**, so a headless cloud
  session needs no interactive plugin config. See README → *Production deployment* and
  `docs/PRODUCTION.md` (Caddy routes `/mcp` and ngrok exposes it publicly).
- **Feature awareness.** `get_enabled_features` returns the admin's feature-gate map (§A10);
  gated-off surfaces answer 403 with `{code:"feature_disabled", feature}` — Claude should report the
  gate rather than retry; a tool's refusal names the gate in `what_to_do`.

### L2. Plan a roadmap (skill + subagent)
- Ask Claude to plan/break down/sequence work. The **`planning-roadmaps`** skill (and **`gantt-planner`**
  subagent for heavier work) create projects/phases/tasks/dependencies and run `replan_schedule`,
  reporting the critical path and end date. Two landing lanes: a **fresh project dictated
  live** is built directly; a **re-shape of an existing live plan** (or a plan derived from
  docs/threads) is staged as one `propose_changes` batch the architect applies from the
  review queue (§AA — apply replans automatically); the planner then calls
  `preview_proposal` and reports what the batch does to the plan (finish date, knock-on
  shifts), the same current ⇄ proposed picture the review page opens on.

### L3. Sync from the tracker (skill + subagent) **[updated]**
- Ask Claude to "sync Jira" / "sync the tracker". The **`syncing-trackers`** skill /
  **`tracker-sync`** subagent orient with `get_workspace_context` + `get_project_tracking`, sync
  each bound project (`sync_project_tracking`, or a connection with `sync_tracker`), then
  reconcile the plan (`replan_schedule`); a tracker canopy can't read directly is routed to
  `mcp-ingest`. The skill also covers **linking a specific item** (initiative/epic/story) via
  `link_tracker_item` / `list_tracker_links` / `resync_tracker_link` / `unlink_tracker_item`
  (§J9), and **binding, unbinding or switching** a project's tracker with
  `switch_project_tracking` — preview, then a human applies (§C12). The subagent is
  `tracker-sync`.

### L4. Write, propose & shepherd decisions (skill)
- The **`writing-adrs`** skill drafts an ADR with a consistent template and records it (`create_adr`),
  proposes one on an engineer's behalf (`propose_adr`), runs it through the review lifecycle
  (`transition_adr`), discusses it (`comment_adr`, plain comments: a formal review is a person's,
  §G3) and reads its review (`get_adr`), or imports one from a
  repo/Drive doc (`import_adr`). It also reads the **decision queue** (`decision_queue`) as a
  morning surface.
- **Not built:** a `/canopy propose-adr` slash command — proposing is available as the
  `propose_adr` MCP tool today.

### L5. Plan capacity (skill)
- The **`capacity-planning`** skill reads `get_capacity` + `list_alerts`, cross-references the critical
  path, and uses `whatif_schedule` to test staffing/scope changes before committing them.

### L6. Assess risk (subagent)
- The **`risk-analyst`** subagent leads with `get_risk` (score + breakdown), then drills with
  `list_alerts`, `get_burndown`, the critical path, `decision_queue`, and `adr_impact` into a
  prioritized risk report — and can record agreed mitigations via `log_risk_mitigation`.

### L7. Inspect the current user's workspace (tool)
- `my_workspace` returns the caller's linked engineer profile, assigned open tasks, and the
  decisions they own / must review (the API behind §M).

### L8. Detect architecture drift (subagent) **[new — v2 §L7]**
- The **`drift-sentinel`** subagent reads code via its tools, maps imports back to components using
  their code-binding `module_prefix`es, flags implicit decisions, and calls `scan_drift` — then
  reports the refreshed drift score + queue and can `reconcile_drift` with the architect's go-ahead.
  Tools: `list_components`, `list_code_bindings`, `read_repo_file`, `scan_drift`, `get_drift`,
  `reconcile_drift`, `adr_impact`. This is the producer behind the Drift tab (§N).
### L9. Decision-deadline nudger (skill) **[new — v2 §L8]**
- The **`decision-deadline-nudger`** skill reads the `decision_queue`, finds `deferred` ADRs whose
  `decide_by` is approaching/overdue, and posts a nudge (alternatives + the open question) to the
  owner via `comment_adr`.

### L10. PR-to-ADR linker (skill) **[new — v2 §L9]**
- The **`pr-to-adr-linker`** skill maps a PR's changed paths to components (via code bindings),
  finds the ADRs governing them (`adr_impact`), and judges whether the PR implements / contradicts /
  is unrelated to each — building implementation traceability. A confirmed *implements* is
  recorded on the PR's task (`link_task_to_decision`), which the traceability ledger reads (§G8).

### L11. Draft a plan → tickets or tasks (skill) **[updated]**
- The **`drafting-tickets`** skill turns inputs (a codebase via `read_repo_file`, a design
  doc/PRD via `read_design_doc`, what's already planned) into a reviewable **draft plan**
  (`create_draft_plan` + `add_draft_task` with estimates + story points, a draft task per spec
  story, and `add_draft_dependency` for the order), refines it with the
  architect (`get_draft_plan` / `update_draft_task` / `delete_draft_task`), then has the human
  **finalise** it (`finalize_draft_plan` — native tasks, or tickets in the project's tracker that a
  `sync_project_tracking` pulls back; with `delegate`/`open_intake` the tasks go to the agent
  queue), which links the stories, the spec and the dependencies. Content only — status is never
  written (§C10).

### L12. Explore a what-if scenario (subagent) **[new]**
- The **`scenario-architect`** subagent answers what-if questions on an initiative without touching
  the live plan: it `create_scenario`s a branch, makes the edits (`set_scenario_allocation`,
  `set_scenario_availability`, `add_scenario_task` / `add_scenario_dependency`,
  `update_scenario_task`), then reads `compare_scenario` (+ `scenario_critical_path` /
  `scenario_capacity`) and reports the project-end and critical-path trade-off. It **does not
  `apply_scenario`** unless explicitly told to (apply writes canopy's plan + replans, never Jira).
  This is the agentic surface behind §T.

### L13. Enrich delivery metadata (subagent) **[new]**
- The **`delivery-enricher`** subagent annotates a project the way a PM / eng-leader would: it reads
  the plan (`list_tasks`, `get_gantt`, `get_risk`) then **proposes** 3-point estimates
  (`set_task_estimates`, advisory — never moves `duration`), logs qualitative risks in the register
  (`add_risk` / `update_risk` / `close_risk`, kept separate from the computed score), tags work
  (`add_tags`), flags impediments (`raise_blocker` with category/severity/needed-by), and sets a
  weekly health headline (`set_project_health`). Estimates/risks are proposals the architect
  confirms; Jira status is never written. When the enrichment is broad or unsolicited (a
  scheduled pass), it stages the risk/blocker items as a change proposal (§AA) instead of
  writing them directly. This is the agentic surface behind §C1a / §Q3a. (The read-only
  **`risk-analyst`** §L6 still owns assessment of the computed score.)

### L14. Map epic documents into the doc graph (skill) **[new]**
- The **`mapping-epic-docs`** skill runs the one-time, AI-driven setup behind §V: it samples a
  Jira connection's epics (`sample_epic_doc_fields`), infers which field holds which kind of doc
  from field names + URL domains, **confirms the mapping with the admin**, saves it
  (`set_epic_doc_field_mapping`), harvests (`harvest_epic_docs`), and reports coverage
  (`get_doc_coverage`). canopy reads only — links are never written back to Jira and documents
  are never stored.

### L15. Spec-driven development (skill) **[new]**
- The **`spec-driven-development`** skill runs the spec loop (§W): draft a `Spec` from a PRD/design
  (doc graph §V) + ADRs (`create_spec`), write its stories (`add_spec_story`) and explicit
  checkable acceptance criteria, each a story's or feature-wide and mapped to the design
  (`add_spec_criterion`), approve it, plan + link the implementing work (a draft task per story,
  with `drafting-tickets`; or `link_task_to_spec`), then **self-audit** each criterion against the
  implementation (`get_spec` → `record_criterion_evidence` with the evidence, or
  `update_spec_criterion` met/unmet; `get_spec` shows who set each verdict, in its history)
  and mark the spec `verified` when all are met.

### L16. Daily standup / health digest (skill) **[new]**
- The **`daily-standup`** skill builds a manage-by-exception briefing (§R5): it reads
  `get_initiative_digest` for the spine (headline + attention list + status + outcomes), drills the
  exceptions (`list_blockers`, `decision_queue`, `get_drift`, `get_forecast`,
  `get_initiative_critical_path`, `list_outcomes`), and writes a tight, exception-first update.
  Composes existing read tools; its only write is **optional staging** of the follow-ups it
  surfaced (blockers/risks/decisions) as a change proposal (§AA) — safe on any cadence (pair
  with `/loop`). Delivery to Slack/email is a hook over the digest content.

### L17. Session orientation + the write ladder (skill + tool) **[new]**
- **`get_workspace_context`** is the orientation verb every canopy session calls first: the
  user + their **persona** (`function`, §A7) and role, the token's **scope** (§A6), the
  feature-gate map (§A10), the projects/initiatives to anchor ids against, the **open
  proposals** already awaiting review (§AA), the reviews and checks on other people's tasks the
  user can take (`agent.can_take`, §AE2), and the dashboard/review URLs.
- The **`updating-canopy`** skill is the plugin's operating contract for *any* session that
  writes canopy: orient first, then place every intended change on the **write ladder** —
  read-only → small explicit reversible edits (direct tools) → anything **inferred from
  external sources / multi-entity / schedule-shaping** (stage a proposal, §AA) → one-way-door
  and external-write actions (human-only, hand over the review link). It also carries the
  provenance discipline (every harvested fact cites its source) and the source-of-truth rules
  (Jira status never written; structured mirror-sync ≠ proposals).
- **Reviewing together (§AA5):** after staging, the skill has Claude `preview_proposal` and
  lead with the plan-level effect, then stay in the loop while the user reviews in the UI —
  re-read (`get_proposal`, including the reviewer's exclusions/edits), **`revise_proposal`**
  in place for each requested change (never a second proposal or withdraw-and-restage),
  and report the new impact. The user's open review page updates live.

### L18. Harvest external signals → proposals (skill + subagent) **[new]**
- The **`harvesting-signals`** skill is the cross-connector pipeline: sweep the session's
  *other* tools — **Slack, Gmail, Google Calendar, meeting notes, Jira comments, GitHub PRs,
  Drive docs** — for the seven signal types canopy can hold (blockers, risks, decisions,
  status/progress, date+scope commitments, outcome movements, documents), **dedupe against
  canopy's current state**, and stage one reviewable proposal per scope with per-item
  provenance (§AA). The **`signal-harvester`** subagent runs the same pipeline as isolated
  multi-step work (it deliberately has no direct-write lane; safe on a schedule with an
  agent token — everything it stages waits in the review queue).

### L19. Persona playbooks (skill) **[new]**
- The **`persona-playbooks`** skill tailors a session to who the user is (§A7): per function
  (architecture · product · management · leadership · engineering · design) it maps what to
  read first, the core verbs, what gets staged vs written directly, and which sibling
  skills/agents to chain — so the same plugin serves the architect re-planning a WBS, the PM
  recording outcomes from an inbox sweep, the EM clearing blockers after standup, and the
  exec who only reads digests.

### L20. Work the board (skill) **[new]**
- The **`working-the-board`** skill moves work the right way: read the board and its WIP scope
  (`get_board`, `get_workflow`), move or reorder canopy-owned cards with `move_task` (with
  `expected_status`), pull unassigned work, read each refusal (`status_externally_owned`,
  `wip_limit_reached`, `unknown_status`, `native_tracking_disabled`) and route an *inferred*
  status through a proposal instead (§C9, §AA). A **delegated** card is the queue's: an agent
  token gets `use_work_claim` and works it through the worker verbs (§AE3).

### L21. Work the agent queue (skills + subagent + hooks) **[new]**
- **`working-the-queue`** — the worker contract: orient (`get_workspace_context.agent` lists the
  claims this token holds — resume those first), claim, read the brief (only `policy` sections
  instruct), keep the claim alive, ask (`ask_human`) instead of guessing, hand off or release,
  never end holding a claim; with a table of refusals and what to do. **`implementing-tasks`** —
  the implementer's runbook: plan against the binding decisions and acceptance criteria, pass
  the plan checkpoint, implement small on the brief's branch, verify, hand off with evidence.
  The **`task-implementer`** subagent runs one task end to end in a worktree. The MCP server's
  instructions carry a short version of the contract for sessions that never load the skill.
- **Hooks** (`plugin/hooks/hooks.json`, `mcp_tool` hooks on the plugin's own server, so no
  credential reaches a shell): **SessionStart** after a compaction or a clear (`compact|clear`)
  reminds the session of the claim it holds (`session_context`) and passes the session's id
  (`"input": {"session_id": "${session_id}"}`), so the server learns the new id after a clear; at
  launch and on `--resume` Claude Code runs no MCP hook, so the **first `heartbeat`** of the
  server's life adds the same reminder (after the session's first batch of tool calls), and the
  skill's orientation step covers the rest; **PostToolBatch** renews the token's active claims at
  most once a minute (`heartbeat`) and relays a `stop` for this session's own; only this session's
  own claims carry its session ref (canopy keeps a ref a heartbeat brings as a session that worked
  under the claim, so a sibling's lease is kept alive without it); **Stop** asks once to hand off, ask or release while a claim
  is held (`handoff_check`). Hooks raise the quality of hand-offs; the lease is the guarantee.
- **Reviewer and QA roles** (§AE6): **`reviewing-changes`** — review a PR against the brief
  (spec, approved plan, binding decisions and their fitness rules, the team's rules and the
  Definition of Done), record findings by severity and a verdict with `submit_review`, never fix
  what you find; **`verifying-changes`** — run each acceptance criterion against the change and
  record what was done and seen as a `qa_report`. The **`change-reviewer`** and **`qa-verifier`**
  subagents run them with no edit tools. Read-only tools for the policy around the work:
  `get_stage_policy`, `list_rules`, `get_agent_flow`, `get_autonomy_suggestions`. When the same
  finding keeps coming back, a reviewer checks `suggest_rules` and stages the rule it would have
  wanted as a `rule` proposal item (§AE7) — a person accepts it.
- **What a hand-off and a QA report carry** (§AE3): `implementing-tasks` hands off with the pull
  request's address (`submit_work(pr_url=…)`, which links it; `check_advance(pr_url=…)` shows
  what it would link first), and `verifying-changes` names each case's criterion
  (`criterion_id` or the spec's `criterion_ref`) and its own reference (`ref`), since canopy
  sets the criteria from the cases, and reads `kept` before it says what it set.
- **Connected to the learning suite** (§LS5a), each overlapping skill hands its step to the
  suite in one line: `implementing-tasks`, `reviewing-changes`, `verifying-changes` and
  `working-the-queue` run the command the brief's `learning.run` names and make only the canopy
  calls it prints (QA's is null off a feature's story, and `verifying-changes`' own steps apply);
  `spec-driven-development`, `drafting-tickets`, `writing-adrs`, `updating-canopy` and
  `working-a-feature` open the feature with `/deep-context:feature <KEY>` first (it loads the
  suite's protocol, which knows where `canopy_feature.py` lives) and then make only the calls
  `canopy_feature.py next --feature <KEY>` prints for a feature's step. `working-a-feature`'s
  stage-by-stage runbook (§2–§4) is for standalone; its "Stop for a person" holds either way.
  `working-with-the-learning-suite` says what canopy keeps of the suite's work.
- **Mirrored tickets** (§AE9): the contract adds one step — when a response carries
  `tracker_transition`, make exactly that move in the tracker; never move the ticket anywhere
  canopy didn't clear.
- **Plugin options:** *Agent label* and *Agent runner* name the session on its claims
  (`CANOPY_AGENT_LABEL`, `CANOPY_AGENT_RUNNER`). The claim's **session reference** is
  `CANOPY_SESSION_REF` when set, else the id the SessionStart hook passed after a clear, else
  `CLAUDE_CODE_SESSION_ID`, which Claude Code puts in the environment of the MCP servers a
  session starts (none with `CANOPY_MCP_AUTH_MODE=per_caller`, where one server serves many
  sessions).

---

## M. Engineer workspace (`/me`)

Makes engineers first-class (v1 had no engineer-facing surface). A logged-in user is mapped to a
team member via `Engineer.user_id` (§A5).

### M1. My work
- **Features waiting for you** (first on the page; hidden when none, and with
  `planning.lifecycle` off): one row per active feature with the first step that is yours, the
  longest wait first and those ready to move on last — *Approve the requirements* / *the design*,
  *Sign off QA*, *Settle a decision* (one-way), *Finalise the plan* (a draft plan with tasks) or
  *Ready to move to Release* / *Ready to close* (every exit check passes). Approvals, decisions
  and plans are for whoever may take them in canopy (a planner of the project; for a sign-off, an
  approver its gate does not exclude); moving on is the feature's owner's too. Plan, build and
  review pass by themselves (§FL3), so they are never "ready". A row opens the feature; five
  rows, then **Show all** / **Show fewer**. **API:** `GET /api/v1/me/features`; a session reads the same list as
  `get_workspace_context.lifecycle.waiting_for_you` (§FL4). "N decisions on agent work wait for you" under it
  counts the open gates you may decide and links to **Reviews → Decisions** (§AE4).
- **UI:** `/me` (also "My work" at the top of the sidebar) → the user's profile (role + linked
  engineer's GitHub / timezone / committed hours / skill tags), what waits for them (above), the
  **design docs to approve**, **My sprint**, their **assigned open tasks**
  (most-critical first, then soonest due), the **reviews and checks they can take** on other
  people's tasks (§AE2, a request of its own: `GET /api/v1/work/available`), and the **decisions
  they own** and **decisions to review** — each linking into the owning project's Gantt /
  Decisions tab.
- **API:** `GET /api/v1/me/workspace` · **MCP:** `my_workspace`. The response also includes
  **`blockers`** — open impediments on your tasks or raised by you (§D0), with flag/resolve in the UI
  — and **`my_sprints`** ("My sprint"): each active sprint you have work in, with just your tasks
  (§C11); **`gates`** — agent work waiting on a decision you may make (§AE4; empty with
  `ai.work_queue` off), shown as one line, `3 decisions on agent work wait for you`, which opens
  Reviews → Decisions; and **`docs_to_review`** — design docs in review that you approve (a
  planner on their home, §V8) — rendered as **Design docs to approve** (Approve in place).
  **My docs** lists your personal docs (§V6).
- **Note:** if no engineer is linked to the account, the page prompts to have an admin link one on
  the Team page; tasks/decisions are empty until then.

### M2. Today (daily focus) **[updated]**
- **UI:** `/me/today` (linked from `/me`) → today's focus, now covering the four time-sensitive
  daily signals: an **"N staged change proposals await your review"** banner (those you may apply;
  → `/reviews`, gated on
  `ai.proposals`), your **open blockers** (from the `/me/workspace` payload, with resolve),
  assigned open tasks that are **critical or due within 7 days**, and the decisions to push (owned
  ADRs in `proposed`/`under_discussion`) — plus **agent work waiting on your decision** (each
  gate links to its decision page, §AE4; `gates` in the `/me/today` payload).
- **API:** `GET /api/v1/me/today` + `GET /api/v1/me/workspace` (blockers) +
  `GET /api/v1/proposals?status=open&mine=true` (review count) — the last two composed client-side.
- **Not built (v2 §M):** PRs awaiting the user's review (needs GitHub PR-metrics, §J6) and
  decision-queue items filtered to the user's components.

---

## Z. Demo / seeded-data mode (local & dev only) **[new]**

A switch (`DEMO_MODE=true`, **never** in production) that makes the whole app explorable from a
single, repository-resident seed dataset — and lets an admin reset/reload it from the UI. It is also
the substrate for browser e2e tests (the seed is extended as features grow). Seed data lives in
`backend/app/services/seed/` (`catalog.py` = the declarative schema, `ecommerce.py` +
`ecommerce_projects.py` = the data, `loader.py` = the build/reset engine).

### Z1. What the seed contains
A single, relatable narrative — a fictional **online retailer** (generic e-commerce, no real
brand; every login, link and repository is a placeholder on `example.com`-style domains). Five
initiatives anyone who has shopped online will recognise — **Checkout Modernization** (a one-page
checkout on top of a payments-provider migration), **Search & Discovery** (search relevance and
personalized recommendations), **Delivery Promise** (real-time inventory and a delivery date
shoppers can trust), **Marketplace Launch** (third-party seller onboarding and payouts) and
**Holiday Peak Readiness** (load tests, a checkout waiting room, storefront performance) — over
**10 fully-populated projects**, two per initiative. The flagship is **One-Page Checkout**.

The org is modelled end to end (§R6): **two teams** (Shopping Experience, Commerce Operations),
each with **pods**, a **director** and a **manager**. Every initiative has its **owners** seated as
`InitiativeLead` rows (technical / product / design, plus a manager seat on the peak programme);
some people own several initiatives, two initiatives span pods, and every project has one owner
and a pod. **Leadership** (a CTO and a CPO — `viewer` logins with the `leadership` function) sits
above with seeded **leadership notes** (§BR) on risks, milestones, decisions and outcomes.

It includes users across **every role** (admin / architect / engineering_manager / engineer /
viewer / member) and **every persona/function** (engineering / product / design / architecture /
management / leadership), so each persona's landing page has content; a cross-functional **team**
(~28 people) with skill tags, timezones, committed hours and **availability** (PTO / on-call /
conferences / split roles). Each project is a scheduled
**WBS** (phases → tasks, dependencies, milestones, holidays) run through the real CPM planner, with
**cross-project hand-offs** inside initiatives (so the cross-project critical path is real), a
**baseline + variance** on the flagship, and **back-dated status history / activity / risk
snapshots** so every time-series view (burndown, Monte-Carlo forecast, DORA + flow, risk timeline)
shows real trends. **Rich content is on every project**: an architecture map, **ADRs** (accepted /
in-discussion with a review thread / proposed / deferred / rejected — populating all four
**decision-queue** buckets, including overdue ones), **fitness functions** + **drift** events (open
and triaged, plus a code-bound project whose scan is due), **specs** + criteria (the flagship's
with four **stories**, each with its task, and criteria with references, design references and
**evidence**, their verdicts set through the single writer so each has its **history**),
**risks** (RAID, project + initiative scope), **blockers**, **outcomes**, **doc references**,
**retros** (including **incident postmortems**), **draft plans** (the flagship's "Checkout
fast-follows" delivers its feature's three stories, with a **dependency** and the learning
suite's **client reference**), five **scenarios** (one rich what-if per initiative —
each a full snapshot of the live plan plus a coherent set of edits across tasks, dependencies,
milestones, allocations and availability, in `draft`/`ready` status — so the §T
Compare/Capacity/Gantt/Milestones tabs all show a real delta), two **open change proposals**
in the review queue (§AA — one that reshapes the Payments schedule with edits, a new phase,
dependencies and knock-on shifts past the code-freeze deadline; one for Tracking that only
touches registers and a milestone — staged through the same validation as `propose_changes`,
so both preview and apply cleanly), three demo **connections**, **agent work** (§AE) on
One-Page Checkout and the Payments migration — both with intake on, run through the real
work-queue services as Rahul's agent tokens: a task handed off into review with its plan and
hand-off, a headless worker's open **question** ("which wallets ship at GA?") waiting past its
reminder, a session **working** a task right now, a task **parked** after three sessions gave it
back, and one delegated and ready; Payments then adopted the **agentic-delivery template**
(§AE6), so its delegated cut-over task waits on its predecessors; on the Jira-mirrored flagship a
Jira-owned ticket is delegated too, held back by its open blocker (§AE9); two example
**webhooks**, switched off (§AE10); the **learning suite connected** (§LS) with one handshake
from Rahul's session, the checkout monorepo **mapped** by path prefix to One-Page Checkout,
Payments and the waiting room (Search has a repository of its own), and four **development
profiles** — Payments with a floor (medium, and security always runs), its tokenization API
heavier, the checkout's kits, and a lighter flagged experiment — and, connected, Payments' "3-D
Secure challenge flow" run through the **connected queue** (§LS5a) by three sessions under tokens
of their own (build, review, QA): its plan gated and approved by Arjun Mehta, its hand-off
naming pull request 421, which the sync had matched to the task by its branch (it starts with
the task's key; the title names no task), a review passing with one minor finding and a verdict
per criterion (`AC-1` and `AC-2` met; `AC-3` and `AC-4` cannot tell, each with the reviewer's
note on deferring) by **Leo Martins'** session — the task is not his, and Payments' **In Review**
column is widened to anyone with an engineer record (§AE6) — a QA report
passing — `AC-2` met by its case `QA-3DS-1`, `AC-3` skipped and still open — each, the plan
too, with the suite's provenance and citations (the vault decision and a code path), and
its Sign-off gate waiting on a person; a **lesson Leo shared** from his own knowledge index
(§LS5b), so it shows to everyone as shared by him — **rules** at every scope
(§AE7: workspace guidance and a locked Definition-of-Done item, a team rule per team, a Payments
override of "small PRs", a blocking card-data attestation from its tokenization ADR, and a rule
Search switched off) — ten **features** (§FL) over One-Page Checkout, Payments and Search,
made and moved through the lifecycle service by the people who did it, then dated back: one
building since canopy followed its first story, one whose requirements have waited on a person
past the SLA, one planned past a skipped design stage (its waivers and "go on"s recorded), one
paused, one in verify waiting on QA's sign-off at heavy (Payments verifies on staging), one
stalled as an idea, one abandoned, one closed after learn and one back in design after a
reopen, and one in build whose trace follows the 3-D Secure run above (§FL6a), while the
Tracking proposal also stages a new idea — and
project state that makes the **alerts** digest fire (deadline miss, overdue milestone,
over-allocation, overdue risk, open blocker, a gate waiting on a person, a parked task, a
feature waiting past the SLA, a stalled feature) and the flow board flag **aging** work.

### Z1a. Datasets are pluggable
The loader is generic over a `Dataset` holder (`catalog.py`): a narrative is a pure data module
that builds one, registered by key in `DATASETS` (`seed/__init__.py`). One dataset ships today
(`ecommerce`). `DEMO_DATASET` (env; default `ecommerce`) picks the default — the login screen's
click-to-fill accounts and a plain reseed use it — and an unknown value (e.g. a stale `.env` naming
a dataset from an older release) falls back to the default with a warning instead of breaking demo
mode. When more than one dataset is registered, `/admin/demo` shows a **Dataset** dropdown
(`POST /admin/demo/reseed?dataset=<key>`; an unknown explicit key → 400). The loader silently skips
names it cannot resolve, so `tests/test_demo_seed.py` checks that every cross-reference of every
registered dataset resolves (engineers, tasks, components, milestones, note targets).

### Z2. Reset / reload from the UI *(admin, demo mode)*
- **UI:** sidebar **"Demo data"** (admin only) → **`/admin/demo`**. Shows current row counts + the
  demo logins, with **"Reset & load demo data"** (wipe everything, then rebuild — a **Dataset**
  dropdown picks the narrative when more than one is registered, §Z1a) and **"Clear all data"**
  (wipe to empty). Both keep the acting admin **and** the configured superuser signed in;
  everything else (including other users) is wiped and re-seeded.
- **API:** `GET /api/v1/admin/demo/status` (counts + logins + the default `dataset` and the
  registered `datasets`) · `POST /api/v1/admin/demo/reseed?dataset=` (optional; default
  `DEMO_DATASET`, unknown key → 400) · `POST /api/v1/admin/demo/clear` — all admin-gated **and**
  double-gated on `DEMO_MODE` (they 403 when it is off, so they can never run against prod).
  `GET /api/v1/health` reports `demo_mode`.
- **Login helper:** `GET /api/v1/admin/demo/public` (unauthenticated) lists the demo accounts +
  shared password when demo mode is on; the **login screen** shows them as click-to-fill (empty
  otherwise). Every demo login uses the password `canopy-demo`.

### Z3. Offline connectors (mocked services)
When demo mode is on, any connection whose config carries `demo: true` is served by an **in-process
HTTP mock** (`backend/app/connectors/demo.py`), so **Sync from Jira** (§J3), GitHub PR reads, Drive
doc reads, ADR import, doc harvest, and draft → Jira push (§C10.2) all work with **no real
credentials and no network**. Policy is unchanged (default direct reads/writes); the mock is injected
at the connector's `open_client()` chokepoint. The fixtures match the flagship: a `SHOP` Jira project
(one epic + three stories on an active sprint), the `example-shop/checkout` repository (PRs + a
markdown ADR) and a Drive folder of checkout and payments docs.

### Z4. Not built (deliberate limits)
- Demo mode is **not** a multi-tenant or production feature; it is gated off by default and the
  reset/reseed endpoints refuse to run unless `DEMO_MODE=true`.
- The mock returns a small, fixed fixture set (not a full Jira/GitHub/Drive emulation) — enough to
  exercise every read/sync flow end-to-end, not to fuzz the providers.

---

## Known UI gaps (currently API/MCP-only)
These flows work via the API and the Claude plugin but have no React form yet — candidates for the UI
backlog:
- The **epic doc-field mapping / harvest** setup (§V2/§V3) stays conversational (AI-driven via the
  plugin) — no React wizard (deliberate); the Docs **tab** itself is built (read + add links).
- Project rename/archive/date edits (B4) — the header has the weekend toggle + health/status/tags
  meta bar; renaming/archiving/dates are still API-only.
- Decisions (§G2, §G3): changing the components of a decision that already exists is API-only
  (`PATCH /api/v1/architecture/adrs/{id}` with `component_ids`, which replaces the list). The
  Decisions tab sets them when a decision is created and no MCP tool changes them afterwards
  (`transition_adr` sends only `status` and `decide_by`), so name them when it is proposed.
- Agent work (§AE): **reassigning** a gate to named engineers and **withdrawing** a gate are
  API-only (`POST /gates/{id}/reassign`, `/cancel`); **edit and approve** (a planner's own plan
  revision in one step) isn't offered on the gate page — add a note or request changes instead;
  the per-claim **artifact history** (every plan revision) reads through `GET
  /tasks/{id}/artifacts`, while the panel shows the latest of each.
- Rule suggestions (§AE7): a theme's `paths` (the files its findings name) reach a session
  through `suggest_rules`; the Rules screen's **Keeps coming back in review** list doesn't show
  them.
- The queue, connected (§LS5a): the board's cards don't show an artifact's provenance or how
  distinct its session was — the task panel and the gate page do; a **team's** columns take a
  template through the API alone (the Pipeline's **Start from a template…** is a project's).
- The learning suite across machines (§LS5c to §LS5e): canopy's pages show a review and its
  verdict per criterion (§AE3), but not whether the suite counts it for the story; that is worked
  out in the suite at each check.
- Feature lifecycle (§FL): a plan to finalise and a feature ready to move on are on My work and
  in a session's summary only — the board's cards, the initiative strip, the alerts and the
  measures count approvals and one-way decisions; where an idea came from
  (`source_kind`, `source_label`, `source_url`) is set through the API, a tool or a proposal
  item, and the cockpit shows it without editing it.
- *(closed previously: G5 blast radius; Risk (§Q) + portfolio scores (§B1); user/role mgmt (A3) +
  engineer workspace (§M); per-role enforcement (§A3a); drift detection (§N); retros/postmortems
  (§P). Closed prior revision: **CI/observability events + Activity feed** (§J8) with incident
  postmortem auto-open (§P2); the **quality** risk family + **drift-into-risk** + **risk timeline**
  (§Q); **ADR doc-import** UI (G6); **component owner/criticality/tier** (§G1); **`/me/today`** (§M);
  the **decision-deadline nudger** + **PR-to-ADR linker** skills (§L8/§L9); the **Agent Setup** tab
  — self-service agent-token mint/list/revoke + plugin & MCP setup instructions (§A11). Closed this
  revision: **holiday** management (C7) — a `HolidaysEditor` panel on the Gantt tab; **WBS
  parenting** and **dependency type/lag** in the Add-task/Add-dependency forms (C1/C2); **task
  delete** and **dependency delete** from the UI (C1/C1a/C2); the **initiative digest** now
  renders in the UI, not just MCP/API (R5); the **portfolio "needs attention" band** (B1) and a
  matching band on **`/team`** (F1); and non-engineering personas landing on read-first surfaces
  instead of a create-list / admin page (A7). Since closed: **what-if** scheduling (C5) — a What-if
  panel under the Gantt chart. Closed this revision: the **team page** — team board, sprint
  planning, sprint report, delivery settings (§C11); the project **Tracking** tab with the switch
  wizard (§C12), the catalog-driven **Connectors** form (§J1), **Tracker links** (§J9) and
  **Draft plans** finalising into tasks or any tracker (§C10).)*

## Not built (deliberately deferred — with rationale)
- **Telling people a review is theirs to take** (§AE13): a widened column notifies nobody and
  there is no pick-up list; separation of duties covers gate decisions and GitHub approvals, not a
  merge or a person's move.
- **What the learning suite does not take from another machine** (§LS7): a half-done build, a QA
  report in place of the suite's own run, a canopy review in place of the suite-run review a heavy
  story needs, and a standalone feature's approvals, builds and reviews.
- **A team knowledge home or multi-writer store** (§LS7): the suite's knowledge store stays one
  person's.
- **Sharing beyond your own project entries** (§LS7): `Global` stays personal and only the owner
  can share.
- **OIDC/SSO + `HttpOnly`-cookie tokens** (§A1): a substantial auth overhaul; the `Bearer` JWT path
  works and is the safe default. Deferred rather than half-built.
- **Capacity overhaul** (§F2–F5): hours-based allocation, interrupt budget, planned-vs-realized,
  PTO→CPM, skill-task fit — a large model change; allocation stays percent-based.
- **PagerDuty / on-call** (§J7): an external connector with nothing to feed until the capacity
  overhaul lands.
- **GitHub PR-latency metrics** (§J6): needs deep repo crawling (like drift's live path); the
  quality-risk family is fed by §J8 events instead.
- **Agent execution** — the work queue, stage policy, human gates and rules — is **built**
  (§AE); what it still leaves out is in §AE13.
- **The learning suite's later steps** (§LS7): the lifecycle's measures
  ([`LEARNING_SUITE.md`](./LEARNING_SUITE.md) §16, C6). The feature lifecycle (C2) is
  built (§FL); what it leaves out is in §FL8. Requirements as records (C3) are built (§W,
  §C10), and so are the queue, connected (C4, §LS5a), and the knowledge index (C5, §LS5b).
- Smaller follow-ups: Slack/email **alert delivery** (I) + **decision SLA notifications** (G3);
  hard-enforced decision **approval gates** (G3, `can_accept` is advisory); connector **RBAC**;
  resource **leveling**; drift **suppression-management UI** + non-Python analysis. *(Nightly
  **risk-snapshot** scheduling is built — arq worker, §Q2. Nightly **drift scans** still need the
  Drift Sentinel agent; a push-webhook that enqueues it is the remaining piece — §N.)*

---

*Maintained alongside the code. See `CLAUDE.md` → "Keeping USER_FLOWS.md in sync".*
