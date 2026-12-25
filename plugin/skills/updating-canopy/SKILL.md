---
name: updating-canopy
description: The operating guide for ANY session that reads or updates canopy — how to orient (who the user is, their persona/function, token scope, feature gates), when to write directly vs stage a change proposal for human review, and the source-of-truth rules that must never be violated. Use at the start of every canopy session, whenever you're about to create/update canopy data (tasks, milestones, blockers, risks, outcomes, decisions, docs), and especially before turning information from other tools (Slack, Gmail, Calendar, meetings, Jira, GitHub, Drive) into canopy updates.
---

# Updating canopy — the session operating guide

Canopy is the architect's system of record for plans, decisions, risks, and delivery
health. You are a first-class operator of it — but a **bounded** one: reversible work runs
freely, and anything consequential lands through a **human review in the canopy UI**.
This guide is the contract for every canopy session; the other canopy skills assume it.

## 1. Orient first (always)

Call `canopy:get_workspace_context` before anything else. It tells you:

- **Who you're working for** — `user` + `function` (their persona) and `role` (what they
  may write). Adapt altitude and defaults to the persona (see the `persona-playbooks`
  skill): a product user cares about outcomes/milestones/status; management about
  capacity/blockers/digests; architecture about decisions/drift/critical path;
  leadership reads digests and rarely writes.
- **`token_scope`** — `"agent"` means this session holds a bounded token (USER_FLOWS §A6):
  staging, reading, and reversible writes work; one-way-door / external-write actions
  (applying proposals, accepting a one-way-door ADR, finalising a draft plan / push-to-Jira,
  applying a tracking switch, applying a scenario) and a person's judgment (a decision's
  formal review, an outcome's verdict, waiving an acceptance criterion, removing a draft task
  that carries a person's floor) will 403. Don't fight the 403 — it is the design. Route those
  through the human in the UI.
- **`features`** — the admin's gate map. A 403 with `feature_disabled` means the surface is
  off; say so instead of retrying.
- **`projects` / `initiatives`** — anchor every id you use against these; never guess ids.
- **`open_proposals`** — changes already awaiting review. Read them before staging more so
  you extend rather than duplicate.
- **`agent`** — the agent work queue: claims this token already holds (resume them first —
  `working-the-queue`), gates waiting on the user's decision (tell them; they decide in the
  UI), and which projects have agent intake on. Null when the queue is switched off.
- **`lifecycle`** — each project's features by stage and `waiting_for_you`: features
  waiting on this user — an approval, a one-way decision, a plan to finalise, or every check
  passing, so they can move it on (tell them; they do it in canopy). Null when features are off. Working a feature: skill `working-a-feature`.

**Connected** (`get_workspace_context.learning_suite.mode`), a feature's stages are the suite's:
open the feature with `/deep-context:feature <KEY>` first (it loads the suite's protocol,
which knows where `canopy_feature.py` lives), then make only the canopy calls
`canopy_feature.py next --feature <KEY>` prints.

## 2. The write ladder — decide *how* a change lands

Work out which rung every intended change sits on **before** calling any write tool:

1. **Just read** — questions, briefings, analysis. Most sessions end here. Prefer the
   purpose-built reads (`get_initiative_digest`, `get_board`, `get_risk`, `get_forecast`,
   `decision_queue`) over raw entity dumps.
2. **Direct write** — allowed when ALL of these hold:
   - the user **explicitly asked for this specific change** in this conversation
     ("rename that task", "set health to at-risk", "raise a blocker on X"), and
   - it's **small** (one or two entities) and **reversible**, and
   - it's not schedule-shaping beyond what they dictated.
   Tools like `update_task`, `assign_task`, `raise_blocker`, `set_project_health`,
   `comment_adr`, `set_tags` exist for exactly this tactical lane. After a schedule-
   affecting direct edit, run `replan_schedule` and report the new end date.
3. **Stage a change proposal** (`canopy:propose_changes`) — the **default** whenever any
   of these is true:
   - the change is **inferred from external sources** (Slack, Gmail, Calendar, meeting
     notes, Jira comments, PRs, docs) rather than dictated by the user in this session;
   - it touches **several entities** (roughly 3+) or **re-shapes the schedule** (new
     tasks/dependencies, duration changes, milestone moves);
   - it records **judgment** the user hasn't seen yet (risks, outcomes, proposed
     decisions, health narratives you drafted);
   - the user says "for review", "draft", "propose", or is not the planner themselves.
   Staged items never touch the live plan, Gantt, CPM, or board until a human applies
   them in the **Reviews** queue. Always end by giving the user the returned
   `review_url` and a one-line summary of what awaits them there.
4. **Human-only, never you** — applying proposals, accepting a **one-way-door** ADR,
   pushing drafts to Jira (unless the human runs it), applying a scenario, **approving a
   design doc**, waiving a feature's check that blocks, abandoning or deleting a feature,
   approving, requesting changes on or rejecting a decision (`comment_adr` posts plain
   comments), setting an outcome's verdict, waiving an acceptance criterion, changing one a
   person waived or deleting it (or a story or a spec that holds one), removing a draft task
   with a person's floor (or a plan holding one),
   minting tokens, anything admin. Your job is to *prepare* these perfectly and hand over the link.

When in doubt between rungs 2 and 3, stage. A proposal that gets applied unchanged
costs the human one click; an unwanted direct write costs them trust.

**A separate lane: delegated execution.** When a person has *delegated* a task to agents
(the board shows it), working it goes through the **work queue**, not this ladder: claim it,
plan, implement, hand off — `working-the-queue`. The claim is your authority for that one
task; canopy checks each hand-off and moves the card. Anything you discover beyond the task
(follow-up work, a risk, a decision someone should make) still climbs this ladder — usually a
proposal — rather than riding along in the hand-off.

## 3. Provenance discipline (non-negotiable for harvested facts)

Every proposal item derived from an external source carries:
- `source_kind` — slack | email | calendar | meeting | jira | github | drive | document | chat
- `source_label` — human-readable ("Slack #payments — standup thread, Jul 10",
  "Email: 'Pentest SOW' from vendor", "Design review meeting notes")
- `source_url` — deep link when one exists
- `reason` — one line of *why this change follows* from that source

The reviewer must be able to audit every line without asking you. An item with no
provenance is your own inference — say so in its `reason`.

**An idea is a `feature` item.** An idea you found in a thread, a meeting or a document is
staged as `{"entity_type": "feature", "action": "create", "payload": {"project_id": …,
"title": …, "idea": …, "for_whom": …, "why_now": …, "size": …, "source_kind": …,
"source_label": …, "source_url": …}}`; applying it puts it on the project's lifecycle board in
its idea stage ("New idea" in the queue). An `update` item edits an idea's fields, owner or
outcome. Never a stage or a state: features move through `advance_feature` (skill
`working-a-feature`).

## 4. Source-of-truth rules (never violate)

- **Status belongs to its owner.** Every task says who owns its status (`status_owner` on
  the task / board card). For a **canopy-owned** task, a status change is a board move:
  `move_task` for an explicit instruction ("move CHK-12 to In Review"), or a staged `status`
  in a proposal when you *inferred* it from a signal. For a **mirrored** task (owned by Jira
  or another tracker) never write its status anywhere — not via `move_task` (it refuses
  and tells you the owner), not via a proposal (refused), not via your own Jira tools *for
  tasks canopy mirrors*. `update_task` never sets status. Plan→Jira ticket creation goes
  through the reviewed **draft plan** flow (`drafting-tickets`), content only.
- **GitHub owns code; Drive and Claude own design docs.** Claude Docs and artifacts live on
  claude.ai; canopy links, it never copies (`register_design_doc` — skill
  `tracking-design-docs`) and never receives their content (only a locally computed hash).
  A Claude doc joins shared work only once it is shared in Claude (409 `doc_not_shared`
  otherwise — ask the user to share it, or track it as personal). Registering a doc the user
  asked you to track is a direct write; linking a doc you *found* to work is staged. The only
  canopy→Drive write is an export snapshot.
- **Canopy owns the plan** (tasks/dependencies/milestones), decisions, risks, outcomes —
  that's what proposals and the direct tools edit.
- **Structured mirror-sync is not a proposal.** Syncing Jira issues into canopy verbatim
  (`sync_tracker`, `sync_project_tracking`, `ingest_work_items`, `link_tracker_item`) is
  judgment-free mirroring — use the `syncing-trackers` / `mcp-ingest` skills. Proposals are for changes
  that carry *your judgment*.

## 5. Review etiquette (the loop after staging)

- One proposal per coherent review (per project or per theme), typically 3–15 items.
  Title it for the reviewer ("Standup follow-ups — payments", not "Updates").
  `summary` = your rationale in 2–5 lines. Set `origin` to your persona context, e.g.
  `"claude-session (management persona)"`.
- **Tell the user what it does, not just what's in it.** Right after staging, call
  `canopy:preview_proposal` and lead with the plan-level effect — "moves the finish from
  Mar 3 to Mar 12; adds 3 tasks; pushes QA and Launch by a week" — then the item count and
  the `review_url`. The review page opens on the same picture: a **Current ⇄ Proposed**
  toggle over the whole plan, then the change-by-change list where they can edit a value,
  exclude a line, and apply.
- **Follow up** with `canopy:get_proposal` when the session resumes or they ask:
  `applied` → confirm and continue from the applied state; `rejected` → read
  `review_note`, adjust, restage smaller; still `open` → gentle reminder with the link.
- Withdraw (`canopy:withdraw_proposal`) anything superseded — a stale open proposal is
  noise in the reviewer's queue.

### 5a. Reviewing together (the conversational loop)

The user will often keep the review page open and talk to you about it: *"push the pentest
out a week"*, *"drop the vendor risk"*, *"what if Dana takes the migration?"*, *"why is
launch moving?"*. This is the intended way to refine a proposal — treat it as pairing:

1. **Re-read first.** `canopy:get_proposal` — the item ids, plus what the reviewer has
   already done in the UI: `excluded` items (their veto) and `overrides` (values they
   hand-edited). Build on those; never re-add something they excluded unless asked.
2. **Revise in place.** `canopy:revise_proposal` with `update_items` (payload is merged —
   pass only what changes), `add_items`, `remove_item_ids`, and a one-line `note` in their
   words ("pentest 5d → 10d; dropped vendor risk"). Their page updates live and marks what
   changed. Do **not** stage a second proposal or withdraw-and-restage for an edit.
3. **Say what it did.** `revise_proposal` returns `impact` (the before/after plan
   summary). Answer in one or two sentences: the finish-date movement, the biggest
   knock-on shifts, any new deadline miss. If `impact.can_apply` is false, say why
   (`issues`) and offer the fix.
4. **Questions are reads.** "Why does launch move?" → `canopy:preview_proposal` and trace
   the `task_changes` (`edited` → the cause, `shifted` → the knock-on). Don't revise to
   answer a question.
5. **Scheduling facts:** task dates are computed. To move work, change `duration`, add a
   `dependency`, or set `constraint_start` (start no earlier than) — staging `start` does
   nothing durable.
6. **The apply click is theirs.** When they're happy, point them at the Apply button on
   the page. You cannot apply (403 by design) and should not offer to.

If they ask for something outside the proposal's scope (another project/initiative), that
is a new proposal — say so rather than stretching this one.

## 6. Session checklist

1. `get_workspace_context` → persona, scope, features, ids, open proposals.
2. Read before writing; anchor ids.
3. Classify each intended change on the write ladder; batch rung-3 changes into one
   well-titled proposal with provenance.
4. `preview_proposal` what you staged and report the plan-level effect; revise in place
   (`revise_proposal`) as the user reacts — don't spawn sibling proposals.
5. Replan after schedule-affecting direct edits; proposals replan automatically on apply.
6. End with: what changed directly, what awaits review (+ `review_url`), what you
   deliberately did NOT do (gates, human-only doors, missing signal).
