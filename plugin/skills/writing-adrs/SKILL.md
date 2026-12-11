---
name: writing-adrs
description: Captures and shepherds architecture decisions as ADRs (Architecture Decision Records) in canopy. Use when the architect makes or revisits a significant technical decision, asks to "write an ADR", proposes a decision for review, runs a decision through its review lifecycle, documents a tradeoff, or supersedes a previous decision.
---

# Writing & shepherding ADRs in canopy

An ADR records one architecturally significant decision: the context/forces, the
decision made, the alternatives weighed, and its consequences. In canopy the decision
(not the task) is the unit of work — an ADR carries an owner, stakeholders who review
it, a discussion thread, and a review lifecycle.

If `get_workspace_context.learning_suite.mode` is `connected` and this work is a feature's
(`get_feature`), the learning suite does this step: run its `feature` command for the feature
(`/review-context:feature next <KEY>`), and follow `working-with-the-learning-suite`. A suite
without that command leaves the step to this skill.

**A feature's decisions.** A decision a feature's design makes names the feature
(`propose_adr(..., feature="PAY-F3")`, or `feature_id` on create/update): a **one-way**
decision holds the feature's design stage (a door, at every effort) until a person accepts,
rejects or reclassifies it — never you.

## Recording a decision (architect)

1. Identify the `project_id` (`canopy:list_projects`).
2. Draft the ADR using the template in `reference/adr-template.md`. Keep each section
   tight — context (forces/constraints), decision (what we will do, active voice),
   consequences (what gets easier/harder), and the alternatives considered.
3. Record it with `canopy:create_adr` (project_id, title, context, decision,
   consequences, `alternatives`, `reversibility` = one_way|two_way, `decision_owner_id`,
   `stakeholder_ids`). The number is assigned automatically; status starts `proposed`.
4. If it replaces an earlier decision, say so in the context and move the prior ADR to
   `superseded` via `canopy:transition_adr` (the app tracks the supersession chain).
5. **From a design doc in Claude** (an RFC, an options page): export it as markdown and use
   `canopy:import_adr_from_markdown(project_id, markdown, doc_id, version)` — the doc becomes
   the ADR's **basis**, pinned to the version you read. For an ADR that already exists, link the
   doc with `canopy:link_design_doc(doc_id, "decision", adr_id, "basis")`.

## Proposing a decision (engineer)

- Use `canopy:propose_adr` to raise a decision for the owner to triage. It lands in
  `proposed`. Most decisions *should* originate this way. The proposer is your login's
  engineer (an agent token's issuer's) unless you pass `proposed_by_id`; a login with no
  engineer gets `no_engineer`, with what to do. Name the components it touches with
  `component_ids` — the project's own only (`list_components(project_id)`).

## Running the review lifecycle

- Lifecycle: `proposed → under_discussion → accepted | rejected → superseded | deprecated`,
  plus `deferred` (a conscious postponement — requires a `decide_by` date). Move between
  states with `canopy:transition_adr`; only legal transitions are accepted.
- Discuss with `canopy:comment_adr`. A `kind` of approve / request_changes / reject is a
  formal review action, and it counts toward accepting the decision, so it is a **person's**,
  given in canopy. A session (an agent token) posts plain `comment`s, as the person who issued
  its token: leave out `engineer_id` and `author_name`. A review kind, another engineer or
  another author gets `human_only`. Tell the user what you would approve or reject, and why.
  On a person's own full token, `engineer_id` attributes their review to a stakeholder.
- `canopy:get_adr` shows the thread and a review summary (who approved, what's pending,
  and whether the project's decision rule is satisfied to accept) — plus `docs_ready`
  (advisory): the design docs it rests on are approved. Accepting the ADR **pins** each basis
  doc to its current version; then freeze that version (skill `tracking-design-docs` §9).
- `canopy:decision_queue` is the morning surface: what needs triage, what's stuck in
  discussion, and which deferred decisions are coming due.

## Good ADRs
- One decision per ADR. Title states the decision, not the topic
  ("Use Postgres for the primary store", not "Database").
- Capture the alternatives considered and why they lost — that's the durable value.
- Set reversibility honestly: one-way doors deserve more scrutiny than two-way doors.
- Link the components and PRs the decision affects; tag the stakeholders who must review.
