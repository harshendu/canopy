---
name: drafting-tickets
description: Turn requirements / design docs (and the epics already planned) into a reviewable draft plan, then finalise it — into canopy tasks for a native project, or into tickets in the project's tracker (Jira, Linear…) for a mirrored one — with estimates and story points. Use when the architect wants to "plan then create the tickets/tasks", break a spec into epics/stories, or push a finalized plan into the tracker.
---

# Drafting a plan and finalising it into real work

canopy stages proposed work as a **draft plan** the architect reviews first, then **finalises**
it. Finalising follows the project's tracking mode (`canopy:get_project_tracking`):
- **native** — canopy creates the tasks itself (keys, first statuses, parents, then a replan);
- **mirrored** — canopy writes the plan's items to the bound tracker: **content** only
  (summary, description, story points, the epic→story parent) — **never status** — and the next
  sync pulls them back as canopy tasks.

**Two staging lanes — pick the right one.** A **draft plan** (this skill) stages *new work*
that will become tasks/tickets; finalising is the human-approved commit. A **change proposal**
(`propose_changes`, see `updating-canopy`) stages changes to *existing canopy data*, committed
from the Reviews queue. Don't route one through the other.

**Connected** (`get_workspace_context.learning_suite.mode`), a feature's plan is the suite's:
open the feature with `/deep-context:feature <KEY>` first (it loads the suite's protocol,
which knows where `canopy_feature.py` lives), then make only the canopy calls
`canopy_feature.py next --feature <KEY>` prints.

**A feature's plan.** When the plan delivers a feature (skill `working-a-feature`), create it
with `feature="PAY-F3"` (or `feature_id`): finalising it is the feature's plan check, and every
task it makes is the feature's. A native finalise with one top-level epic makes that epic the
feature's when it has none; a draft task that names its story (`story_id`) gives that story its
task and the task the story's spec, and one without a story implements the feature's only spec.

## Workflow
1. **Gather the inputs.** Design docs / PRDs (`canopy:read_design_doc`, `canopy:read_repo_file`);
   what already exists (`canopy:list_tasks`, and for a mirrored project a fresh
   `canopy:sync_project_tracking`). Note the numeric `project_id` (`canopy:list_projects`).
2. **Open a draft plan.** `canopy:create_draft_plan(project_id, title, source=…)` — put the
   doc reference in `source` so provenance is recorded. When the plan comes from a **tracked
   design doc**, also pass `source_doc_id` + `source_doc_version` (the version you read):
   finalising then links the doc to every task it creates (native) or cites it in each
   ticket's description (mirrored).
3. **Propose the work.** `canopy:add_draft_task` per chunk: `task_type="summary"` for an epic /
   phase, leaf tasks under it via `parent_id`, each with `estimate_days` and, where known,
   `story_points`. Keep names outcome-oriented ("Ship token refresh", not "auth work"). When the
   spec has stories (`canopy:get_spec`), give each leaf the story it delivers (`story_id`; one
   draft task per story in a plan). With the learning suite connected, a leaf may carry the
   profile of the task it becomes (`profile`, e.g. `{"effort": "heavy"}`); standalone, leave it
   out. Its floor (`minimum`, `required`) is a person's: on an agent token, send it as
   `get_draft_plan` shows it (a change answers `human_only`) and ask the user to set it in
   canopy's draft plan. Pass a `client_ref` of yours on each create, so a create you send twice
   makes one record.
4. **Order it.** `canopy:add_draft_dependency(plan_id, predecessor_id, successor_id, type, lag)`
   where one draft task waits on another (FS by default; SS, FF, SF; a lag in working days).
   Finalising makes them dependencies between the tasks, which the schedule reads. A cycle is
   refused.
5. **Review with the architect.** `canopy:get_draft_plan` (the tasks, each with its story, the
   dependencies, the stories the plan delivers); refine with `update_draft_task` /
   `delete_draft_task` (a draft task whose profile carries a floor, which a person set, is
   theirs to remove too). **Don't finalise until they approve.**
6. **Finalise — a human does it.** `canopy:finalize_draft_plan(plan_id)` is human-only: an agent
   token gets a refusal that says so, so ask the human to finalise in canopy (the draft plan
   view) unless this session runs on their full token and they asked you to. With
   `delegate=true` the plan's leaf tasks are marked for agents and `open_intake=true` opens the
   project's agent intake (the agent work queue) — the person's call, in the same act. A
   re-finalise updates what was created before instead of duplicating; `mode` in the result says
   native or tracker, and `links` what it linked (stories → tasks, dependencies, the profiles
   applied — `applied_profiles`, each task's key and profile — delegation), with a note for
   anything it did not. `links.waits` names what each delegated card still waits for before a
   session can claim it (move it to Ready, add it to the sprint…) and who does it: tell the
   person. Finalising records what the person
   approved, draft task by draft task: an edit, a dependency or a recorded item afterwards
   withdraws that draft task's approval, so its profile and delegation wait until a person
   finalises again. The delegation is made as the person who finalised, and only while the
   agent work queue is on and they may still delegate the task (a planner who may edit the
   project, or the task's assignee).
7. **Fold it in.** Native: the tasks are live and replanned. Mirrored: run
   `canopy:sync_project_tracking(project_id)` to pull the new items back — the sync then links
   them as a native finalise does (stories and dependencies; profiles and the delegation asked
   for, for the draft tasks as the person finalised them), and only to tasks made after their
   draft tasks — then `canopy:replan_schedule`. `canopy:get_draft_plan` shows each story's task
   and, in `link_notes`, what the latest finalise and syncs could not do.

## Conventions
- The draft is the review surface — iterate there, not in the tracker.
- Story points need the binding's estimate field — its `mapping.estimate_field` (e.g.
  `customfield_10016`, set with `canopy:set_project_tracking`; for Jira the connection's
  `story_point_field` is the fallback); without one only summary/description are written.
  New items take the mapping's types too (its first `epic_types` entry, its `item_type`).
- When the tracker's writes are MCP-managed, finalising can't write to it: create the items
  with your own tools and record them with `canopy:record_draft_push` (see `mcp-ingest`). The
  next sync links their stories and dependencies; their profiles and delegation, which only a
  person's finalise in canopy carries, are left to a person. Recording an item for a draft task
  a person had finalised withdraws that approval too.
- Report what was created/updated (with the new keys) and any failures — a failure doesn't
  abort the rest, and a re-finalise retries it.
