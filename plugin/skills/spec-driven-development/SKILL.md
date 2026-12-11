---
name: spec-driven-development
description: Turns intent into a reviewable spec with explicit, checkable acceptance criteria before work begins, links the implementing work, and self-audits each criterion against the implementation afterward. Use when starting a new slice of work, when an architect/PM wants to capture "what done looks like", when converting a PRD/design doc into engineering intent, or when verifying that completed work actually met its acceptance criteria.
---

# Spec-driven development

**Intent is the source of truth.** In the age of AI, the spec — not the code — is the
bottleneck and the artifact that aligns everyone: the agent that struggles is almost always
working from a weak spec. A canopy `Spec` captures the *problem* and explicit, checkable
*acceptance criteria* up front; tasks implement it (`Task.spec_id`); and afterward each criterion
is **self-audited** (met / unmet) against the implementation. Waiving a criterion is a person's
call. See `docs/AI_NATIVE_EXECUTION.md`.

If `get_workspace_context.learning_suite.mode` is `connected` and this work is a feature's
(`get_feature`), the learning suite does this step: run its `feature` command for the feature
(`/review-context:feature next <KEY>`), and follow `working-with-the-learning-suite`. A suite
without that command leaves the step to this skill.

**A feature's requirements.** When the spec states a feature's requirements (skill
`working-a-feature`), create it with `feature="PAY-F3"` (or `feature_id`): the feature's
requirements checks read its stories and criteria (each story needs a criterion of its own,
each criterion must say how it is verified) and its approval, the design's check reads each
criterion's `design_ref`, and link the PRD to the feature
(`link_design_doc(doc_id, "feature", <id>)`).

**Requirements are records.** A spec holds **stories** (`S-1`, `S-2`: a slice a person can
use) and each criterion belongs to a story or, for performance, security or accessibility, to
none (feature-wide, `AC-0.<n>`). Each has a reference, a kind, a priority, a design reference
and, once checked, a verdict with its evidence and history. Every create takes a `client_ref`
of yours (e.g. `acme/pay:PAY-F3:AC-2.1`): a create you send twice — after a timeout, say —
answers the first record with `existing: true` instead of making a second.

## Workflow

### 1. Draft the spec from intent
Gather the inputs: the PRD / design doc (via the document graph — `list_design_docs` for the
project, or a `source_url`), the governing decision (`list_adrs` → an `adr_id`), and the codebase
context (`read_repo_file`). Then `create_spec(project_id, title, problem, context, out_of_scope,
source_url, adr_id)`. **Link the PRD/design doc as the spec's basis** —
`link_design_doc(doc_id, "spec", spec_id, "basis")` (register it first with the
`tracking-design-docs` skill if it lives in Claude). Write `problem` as *what + why*, and use `out_of_scope` to bound it — a
spec that doesn't say what it is *not* invites scope creep.

### 2. Write the stories, then checkable acceptance criteria
Split the spec into **stories**: `add_spec_story(spec_id, title, as_a, i_want, so_that)` — the
role, the capability and the reason ("As a finance lead, I want a daily refund export, so that
I reconcile in a day"), with `priority` must, should or could. Each story gets the next `S-<n>`
unless you give `ref`.

For each thing that must be true for "done", `add_spec_criterion(spec_id, text, verification,
story_id=…)` — the story it belongs to; leave `story_id` out for a feature-wide criterion
(performance, security, accessibility), which the feature's verify stage checks rather than
each story's sign-off. Set `kind="non_functional"` where it is one, and `design_ref` once the
design says where it is met (a section, a decision `D-1`). Good criteria are **observable and
singular** — "P85 forecast renders within 300ms for a 200-task project", not "it's fast". Put
*how it will be checked* in `verification` (a test name, a fitness function, a demo step).
These criteria are the contract the agent self-audits against: a task delivers its story's
criteria. A spec without stories still works: all its criteria are every task's.

### 3. Review and approve
Refine with the architect/PM. `get_spec` reports `docs_ready` (advisory): are its source docs
approved? If not, say which (`docs_pending`) before approving. When the spec is ready to build,
`set_spec_status(spec_id, "approved")` — approving **pins** each source doc to its current
version, so a later edit to the PRD flags the spec for a re-check.

### 4. Plan and link the work
Generate the tickets from the spec using the **`drafting-tickets`** skill (a draft plan whose
`source` references this spec — and `source_doc_id` the PRD it came from): give each draft task
the story it delivers (`add_draft_task(…, story_id=…)`). Finalising gives each story its task
and links the task to the spec (a mirrored project's once the sync brings the items back), so
there is nothing to link by hand. For a task made elsewhere, give the story its task
(`update_spec_story(story_id, task_id=…)`), or `link_task_to_spec` on a spec without stories.
Move the spec to `in_progress`. Keep batches small — a criterion that needs a 2,000-line change
is a criterion that needs splitting.

### 5. Self-audit when the work lands
Call `get_spec(spec_id)` — it returns the criteria, the linked tasks (with status / percent
complete), and the computed `acceptance_ratio`. For **each** criterion, judge it against the
actual implementation (read the code/PR, check the test or fitness function named in
`verification`) and record the verdict with what showed it:
`record_criterion_evidence(criterion_id, verdict, evidence_url=…, note="how I checked",
case_refs=[…])` (an http(s) link; a note up to 4,000 characters; up to 100 case references
of 128 characters each). The criterion keeps each verdict in its history, with who set it
(`get_spec` shows each criterion's latest five changes in short — notes cut to 280 characters,
case references counted, links kept — and `history_omitted` counts the earlier ones; canopy's
history keeps them whole):
- `met` — verified true.
- `unmet` — not satisfied yet (mint follow-up work). If you think it should be dropped
  instead, record `unmet` with a note saying why it might be waived, and tell the user.
- `waived` — consciously dropped, and excluded from readiness: a **person's** call, made in
  canopy. A session (an agent token) that waives a criterion, changes one a person waived
  (its verdict, its evidence, its text or fields) or deletes it, or a story or a spec that
  holds one, gets `human_only`.
When every effective criterion is `met`, `set_spec_status(spec_id, "verified")`.

## Notes
- The self-audit is a **judgment** step — actually verify against the implementation; don't mark
  `met` from the spec text alone (that's how "cognitive debt" accumulates).
- Pair criteria with **fitness functions** (`add_adr_fitness`, §G7) where the criterion is a
  machine-checkable architecture rule — then the criterion defends itself continuously.
- canopy stores the spec, stories, criteria, verdicts and links; Jira still owns ticket status
  (never written back).
- Stories and criteria are written by a planner who plans the spec's project (and the project
  of a task a story gains or loses), since they decide a task's sign-off; a contributor (and
  their session) records verdicts, evidence and a criterion's text, except that a waiver is
  the person's own. A refusal answers `ok: false` with `what_to_do`.
