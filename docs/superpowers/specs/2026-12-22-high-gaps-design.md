# High gaps (G-01 to G-05): design

Date: 2026-12-22. Status: settled after four reviews (technical, product, UX, security). Built since; what changed
while building is in section 12.

Repositories: canopy (`/home/user/canopy`) and the learning suite (`/home/user/learning`; `S` below is
`plugins/deep-context/skills/deep-context`). Both on branch `claude/eager-fermi-2xe4tu`. The gaps are the five
HIGH rows of `docs/demo/GAPS.md`. The implementation plan is `docs/superpowers/plans/2026-12-22-high-gaps.md`.

## 0. Summary

| Gap | What closes it | Honest result |
|---|---|---|
| G-01 second person cannot take a story stage in the suite | the suite takes each story over from canopy's records; the hook judges an unnamed claim like a named one | closed for projects run through canopy's queue; a hand-built story needs one user-worded command; a half-done build is not taken over |
| G-02 only the claimer or a planner can claim review or QA | a per-column, human-only "Who may claim" setting; the refusal names who may; sign-off separation fixed | closed; nobody is notified; the default stays as it is |
| G-03 a stage done outside the suite leaves checks unmet | canopy stores per-criterion review verdicts; the suite counts a canopy review under its own standard | closed for review; partly for verify (QA done elsewhere shows in the matrix, never clears Verify) |
| G-04 knowledge is visible only to its pusher | the owner shares their own index on a project | closed for project scope; Global stays personal; only the owner can share |
| G-05 feature files live on one person's machine | re-bind a copied folder; a documents-only hand-over file; unsent rows counted | partly: the knowledge store stays one person's, and the hand-over exists only if someone made it |

Contract 2.5 (one optional argument), suite 0.39.0, canopy plugin 0.10.0, three canopy migrations (two planned here;
a third, added while building, marks what-if copies of already deleted rows as removed).

## 1. Rules that hold for every gap

- canopy keeps its boundaries: it never writes a tracker's status, `workflow.record_transition` stays the only
  writer of `Task.status`, `specs.set_criterion_status` of a criterion's verdict, `knowledge_index` of the two
  knowledge tables. A review never writes a criterion's status.
- A person's judgment stays a person's: widening who may claim, sharing knowledge, deferring a criterion.
  Nothing a session writes (a provenance block, a deferred reason, an author kind) stands in for it.
- Anything read from canopy by the suite is a session's word or data: shown as such, sanitised to one line,
  never executed and never a path.
- Older pairs keep working: canopy with suite 0.38.0; suite 0.39.0 with canopy 2.4.

## 2. G-02: who may claim a review or a QA report (canopy)

### 2.1 Decisions

- D1. The default is unchanged (assignee or planner). Widening is opt-in per board column, stored on
  `StagePolicy`, written only through the human-only policy routes. No existing board changes behaviour.
- D2. Accepted only on a column that hands off `review` or `qa_report`: widening who builds would blur who is
  accountable for the code.
- D3. An unassigned task is unchanged: any contributor with an engineer record already claims it and becomes its
  assignee. The setting only matters on an assigned task, so it never changes an assignee.
- D4. "Contributor" = role admin, architect, engineering_manager, engineer or member (`CONTRIBUTOR_ROLES`) with
  an engineer record. Token role and project scope still narrow.
- D5. A claim admitted only by this setting may move the card to the next column or back for rework, nowhere
  else: `submit_review`'s `to_status` must otherwise let a reviewer cancel or skip a column.
- D6. Such a holder may not replace the task's components (they choose the governing decisions).
- D7. Sign-off separation: the gates that judge the work (column gates and `handoff_approval`) exclude every
  person who handed off work on the task, not only the last. A ladder keeps someone able to decide:
  (1) all hand-off authors plus the requester; (2) the hand-off authors; (3) the latest hand-off's author only;
  (4) nobody, recorded as `self_approval_allowed`. Plan approvals and questions keep today's rule. The set is
  computed when the gate opens and never recomputed; gates already open keep the old rule.
- D8. Separation covers gate decisions and GitHub approvals. It does not stop a person merging their own pull
  request or moving a card: the board follows reality (`merged_ahead`) and canopy warns people, never blocks
  them. Stated in USER_FLOWS and GAPS.
- D9. No notifications and no "reviews you can pick up" list. Stated as not built.

### 2.2 Set it (person, UI)

Project > Execution > Agents > Pipeline > Edit on a column that hands off a review or QA report, under "Who works
it":

- Label: `Who may claim`
- Options: `Only the assignee or a project planner (default)` / `Also anyone with an engineer record (not
  viewers)` / `Also these engineers`
- Help: `Lets more people claim this column's work on tasks assigned to someone else. It does not change the
  assignee and does not notify anyone: tell them, or their session finds it with find_work. People it lets in can
  send work back and can hold the task.`
- When the columns are not the project's own: `Saved for {scope}: applies to every project that uses these
  columns.`
- `Also these engineers`: a `fieldset` with a `legend`, one checkbox per active engineer; one with no login shows
  `(no login, cannot claim)`. Save disabled with none ticked: `Pick at least one engineer.`
- Changing "Who works it" so the column no longer hands off a review or QA report: `"Who may claim" is removed:
  this column no longer hands off a review or QA report.`
- Template dialog, when any column has the setting: `"Who may claim" goes back to the default on every column.`
- Column card summary: `Also claimable by anyone with an engineer record` or `Also claimable by Bea Ng, Cy Ro +2`.

API: the existing `PUT /projects|teams/{id}/workflow/policy` and `/workflows/template/policy`, document key
`claimants`: `{"also": "contributors"}` or `{"also": "engineers", "engineer_ids": [3, 7]}`; absent = default.
422 `policy_invalid`: `Only a column that hands off a review or a QA report can widen who may claim` /
`claimants.also must be contributors | engineers` / `Name 1 to 50 engineers` / `No such engineer: 99`.
Narrowing leaves a held claim in place (intake off stays the kill switch). Deleting an engineer removes them
from every setting.

### 2.3 Claim and refusal

`claim_work` by id, next-ready and `find_work` admit per the setting; `distinct_actor` / `distinct_issuer`
still apply; `ready_work` (alerts, webhooks) is unchanged.

409 `not_ready`, `reasons: ["not_permitted"]`. The **message** (not only `detail_text`, which the suite does not
print) is `Task isn't ready for {role}: {detail}`; `detail_text` and `readiness.by_role.<role>.detail` carry
`{detail}`. `{detail}` is at most 200 characters; names and the column are clipped to 20, one planner is named
with `+N` for the rest, admins last.

| Case | `{detail}` |
|---|---|
| build column | `Assigned to {A}: only they or a project planner ({P}) can claim it.` |
| review/QA column, default | `Assigned to {A}: only they or a planner ({P}) can claim it. {W}` |
| named engineers | `Assigned to {A}: only they, a planner ({P}) or the engineers named for {column} can claim it.` |
| contributors (caller has no engineer record or is a viewer) | `Assigned to {A}: they, a planner or anyone with an engineer record (not a viewer) can claim it.` |
| no planner exists | `a planner ({P})` reads `an admin` |
| token project scope | `This agent token is limited to other projects.` |

`{W}` by where the columns come from: project or tracker `A planner can widen this: Agents > Pipeline >
{column} > Who may claim.`; team `A director or manager of the team can widen it on {column}.`; template
`An admin can widen it on {column}.`

MCP `HINTS["not_ready"]`: `The task isn't ready for this role: reasons says why. For not_permitted, tell the user
the message: it names who can claim and who can widen it. claim_work with that task_id says who may.` UI
`READINESS_REASON_TEXT.not_permitted`: `Your sessions may not claim it`.

A submit by a caller who is neither planner nor assignee, with a `to_status` other than the next column:
422 `to_status_not_allowed`, `You can claim this column's work, so the card moves only to {next} or back for
rework; a planner or the assignee can move it elsewhere.` `check_advance` says the same. Nothing is saved and the
claim stays.

### 2.4 Holder names (UI)

- Task drawer, active claim: `An agent session of Claire Dubois (reviewer-laptop) is working on it` (no label:
  `An agent session of Claire Dubois is working on it`).
- Drawer claim rows and the gate page's claim: `reviewer · attempt 1 · working · Claire Dubois`.
- Agents view: `Claire Dubois · reviewer-laptop · <summary>`. Board claim badge tooltip adds the name.

### 2.5 Sign-off page

`POST /gates/{id}/decide` by an excluded person: 403 `self_approval_blocked` for every decision. Messages:
`You handed off work on this task, so someone else decides it`, or today's requester sentence. Excluded people
are left out of gates-mine, My work and gate emails; their GitHub approval or change request does not satisfy the
gate. A merge by one of them notes on the gate `The pull request was merged by someone who worked on this task`.

Gate page: `GateRead.blocked_reason` (`requester` | `handed_off` | null; open gates).

- handed_off: `You built part of this task, so someone else decides. It's for {who}.`
- requester: `This request came from your own agent session, so someone else decides. It's for {who}.`
- not an approver: `It's for {who}.`

Note from `evidence.separation`, shown on open and decided gates:

- authors: `Everyone else who could decide built part of this, so its reviewer or QA may decide.`
- latest_author: `Everyone who can decide built part of this; only the author of the latest hand-off is left out.`
- none: `No one else can decide this, so you may, although you worked on it.`

Reassigning a gate never changes the excluded set. A reassignment after which nobody outside it may decide is
refused: 422 `no_eligible_decider`, `Everyone named here built part of this task: name someone who did not.`

## 3. G-03: a stage done outside the suite

### 3.1 canopy: verdicts per criterion on a review

- D10. `submit_review` gains `criteria` (kind `review` only). Each: `criterion_ref` (1 to 32), `verdict` `met` |
  `partly` | `not_met` | `cannot_tell`, `note` (<= 2000), `deferred_reason` (<= 1000); at most 100.
- D11. A reference the task does not have is dropped, not refused, and named in the answer's `criteria_dropped`.
  A refusal would leave the suite's printed call failing for ever on a task whose story link differs.
  A repeated reference is 422 `invalid_criterion` `AC-2.1 is judged twice.`; a non-empty list on a `qa_report`
  is 422 `invalid_criterion` `Criteria verdicts belong on a review; a QA report judges criteria through its
  cases.`
- D12. canopy writes no criterion status from a review and does not couple criteria to the verdict.
- D13. canopy does not copy a commit onto a review that names none. The reviewer's brief gives the hand-off's
  `head_sha` (only if 7 to 64 hex) to name.
- D14. `deferred_reason` is stored as the reviewer's words and always labelled "not a waiver". No refusal for
  agent tokens: the suite's own deferrals arrive under one.
- D15. Three non-blocking advisories in the submit answer's `evaluation.advisories`, only where the task has must
  criteria:
  - `review_criteria_unmet` (pass or concerns, a must criterion not `met`, a waived one aside): `The review says
    {verdict}, but {n} must criteria are not marked met: {refs}.`
  - `review_criteria_missing` (a must criterion with no verdict): `No verdict for {refs}.` and, connected on a
    task of a feature (with `planning.lifecycle` on), `A feature in the learning suite will not count this review
    until every must criterion has one.`
  - `review_heavy_suite_only` (connected, a task that delivers a story, the claim's review effort heavy): `This
    story is reviewed at heavy: the learning suite counts only a review it ran itself. Yours is recorded and moves
    the card.`
  The brief's exit contract carries the heavy sentence too, on the same conditions, and `review_criteria`: `One
  verdict per acceptance criterion of this task (met | partly | not_met | cannot_tell) in submit_review's
  criteria: where the spec has stories, those of intent.story, of any story intent.note names and the
  feature-wide ones, never the other stories'; send head_sha, the commit you reviewed.` On a fail, the rework
  brief's findings carry the criteria not `met` (ref, verdict, note cut to 300, at most 20). Skills tell the
  session to tell the user these.
- D16. Artifact reads gain `author_name`, claim reads `holder_name`; a name is whitespace-collapsed, cut to 80,
  and `user <id>` when the account has none (never the email).

Stored: `TaskArtifact.data.criteria = [{criterion_ref, criterion_id, verdict, note?, deferred_reason?, text}]`
in the order sent, `text` the criterion at review time cut to 300.

UI (task drawer card and gate page):
- header `Latest review · revision 1 · pass · by Claire Dubois (agent session)`;
- collapsed `Reviewer's verdict per criterion: 2 met · 1 partly met · 1 not met` (zero parts omitted), then,
  when the review gave at least one verdict and left a must criterion of the task without one, `· 1 must
  criterion not judged` / `· 2 must criteria not judged`, so the approver sees what it did not judge
  (`ArtifactRead.must_not_judged`, counted per read: a waived must counts, and one added since);
- amber line when pass or concerns and any criterion is not `met`: `The review says pass, but 1 criterion is not
  marked met.`
- expanded, each with the criterion's text inline: `AC-2.2 · Not met: <note> · Reviewer's note on deferring:
  <reason> (not a waiver)`; labels Met, Partly met, Not met, Can't tell;
- under the list `These are this review's words. The spec's criteria are unchanged.`;
- `Reviewed commit 1a2b3c4`; a review of a task with a spec and no criteria: `No verdict per criterion was
  recorded.`
- the QA report header gains the same byline.

### 3.2 Suite: what counts

A canopy review counts for a story's `every story reviewed` / `still reviewed` when all hold:

1. verdict pass or concerns, and no open `blocker` finding;
2. `data.criteria` has a verdict for every **must** criterion the story holds (`checked` alone never counts, so
   with canopy 2.4 a review made elsewhere never counts);
3. each judged criterion is `met`; or `cannot_tell` on a criterion whose verify form is not `review` (it reads
   "to verify"); or it is deferred **here** with `review defer` and the user's own words (at every effort).
   canopy's `deferred_reason` is shown and never counts;
4. `data.head_sha` is present and names the story's head here, and origin's branch is not ahead;
5. `distinct` is present, its level is not `same`, and `handoff_id` is the latest hand-off;
6. its artifact id is greater than the latest hand-off's and than the id marked when the story was last set back
   here, and no review or QA report with verdict fail has a greater id;
7. at heavy effort, it carries `provenance.suite` (a suite-run review). This is the session's word; stated as open.

Ordering is by canopy ids, never by comparing this machine's clock with canopy's. A canopy review is kept apart
(`build.stories.<sid>.canopy_review`), never written into the local review, and counting is computed at each
check, so a moved branch drops it at once. One function, `effective_status`, is used by the checks, `next`'s
step, the story lines, `review done`'s remaining list, verify's step and story choice; it reads
`reviewed (canopy's record, <who>)`.

`<who>`: `a review recorded under Claire Chen's account` (human token) or `a review by an agent session of Claire
Chen's`; with no name, `canopy user 5`. `<apart>`: `another person than the build`, `another token than the
build's`, `the same person in a separate session, as the sessions say`.

Check texts stay; shown value `3 of 3 (S-2 by canopy's record)`, `S-2 built (canopy's review not counted)` or
`S-2 built (sent back in canopy)`. Detail lines under the checks:

- `S-2: canopy's record: <who> (<verdict>; <apart>). Counted. The suite's own review of it was not run here.`
- `S-2: canopy's record: <who> (<verdict>), not counted: <reason>. <remedy>.`
- `S-1: canopy records a later fail (<review | QA report>, <who>): it counts as reviewed no longer.
  feature.py build start S-1.`

| Reason (first that applies) | Remedy |
|---|---|
| it says fail / canopy records a later fail | build it again: `feature.py build start S-n` |
| `{k}` blocker finding(s) are open | the same |
| it was made before the story's latest hand-off | review it again |
| it was not made under a claim canopy can compare with the build's | the reviewer claims it first (claim_work as reviewer), then submits again |
| it was made by the session that built the story | have another session review it |
| it does not say which commit it read | ask the reviewer to send head_sha, or run the suite's review: `feature.py review start S-n` |
| it read `{12}`, and S-n is at `{12}` here | review it again |
| origin's `{branch}` has commits this checkout lacks | `git fetch`, then review it again |
| S-n is reviewed at heavy: only a review run by the suite counts | run the suite's review (`canopy_feature.py next`, then `work start --stage review`), or move on and say why in your own words |
| it gives no verdict on `{AC, AC}` | the reviewer adds them, or `feature.py review start S-n` |
| `{AC}` is not met / partly met / cannot be told | build it again, or your word: `feature.py review defer S-n {AC} --reason "<your words>"` |
| `{AC}` is deferred by the reviewer, which is not your word | `feature.py review defer S-n {AC} --reason "<your words>"` |

A later fail takes a counted or local "reviewed" back once per fail id (`set_back`, review only). Move notes add
`S-2 reviewed in canopy (<who>), not by the suite.` Matrix: review column `canopy: <verdicts> (<who>)`, verify
column `canopy QA: pass|fail (<who>)` when there is no local verdict; "no review verdict" goes when the canopy
review counts; **"verify: not verified" stays**; a canopy QA fail reads `verify: failed in canopy (<who>)`.

- D17. QA done elsewhere never satisfies Verify's checks. Verify is about a run of this code (recipe, validation
  plan, health, tests) that a QA report does not carry; counting it would swap evidence for a session's word.

## 4. G-01: a second machine takes a story over (suite)

### 4.1 Decisions

- D18. Take-over is part of `next`; no new command, no new contract call.
- D19. It is per story, not per plan file: the machine that planned the feature also picks up what another
  machine built. plan.json is written from canopy's finalised draft plan and spec only when it is absent.
- D20. A story is "built" only from a hand-off (never from the column), by one of two routes: the branch route
  (canopy's own `built` for its task, and D21), or the merged route, for a branch gone after its merge (canopy has
  the task done with a merged pull request, and the hand-off's head is in the default branch).
- D21. A branch, commit or pull request read from canopy is used only if the branch matches
  `^[A-Za-z0-9._/-]+$`, passes `valid_branch` and is not the default branch; the head is hex, at least 7 and
  resolves to one commit; the pull request is this repository's. On the branch route the head is also an ancestor
  of the ref `story_head` will use and is not reachable from the story's base or the default branch. The suite
  never fetches by itself.
- D22. design.json is not rebuilt; the design's and PRD's links are printed.
- D23. With agent intake off canopy holds no build record: plan.json is still taken, no story is marked built.
- D24. A story built by hand uses the existing `build start S-n --adopt --by` then `build done S-n`. No new
  command.
- D25. No "claim anyway" path past the hook. An unnamed `claim_work` is held like a named one.

### 4.2 Behaviour

`canopy_feature.py start --feature KEY`, then `next` (reads), then `next` (records). Every partial `next` ends
`Then run canopy_feature.py next --feature KEY again.`

- `KEY's plan was not here: taken from canopy's finalised plan (plan.json): S-1 → S-2 → S-3, branches …`
- `design.json is not in canopy's records: the design is <url> (or: canopy links no design document). PRD: <url>.`
- `canopy has no finalised plan for KEY, so there is nothing to take over: a person finalises one in canopy.`
- `canopy's plan for KEY waits for its tracker's sync: run next again after it.`
- `The project's agent intake is off, so canopy holds no build record: no story is marked built.`
- `S-1 built, as canopy's hand-off by <who> records (PR <url>, head <12>): its build's checks ran elsewhere, not
  here.`
- `S-1 built: canopy has it done, merged as PR <url> (canopy's review verdict: <verdict|none>).`
- `S-2 not taken: canopy has no hand-off of its build (assigned to <name>). Wait for it, or ask a planner to
  assign the task to you, then work start prints its claim. Built by hand? feature.py build start S-2 --adopt
  --by "<your words>", then build done S-2.`
- `S-2 not taken: its branch <b> is not here: git -C <root> fetch origin <b>.`
- `S-2 not taken: <b> here does not hold the hand-off's commit <12>: update it (git -C <root> switch <b> && git
  -C <root> merge --ff-only origin/<b>).`
- `S-2 not taken: <b> was rewritten since the hand-off: feature.py build start S-2 --adopt --by "<your words>",
  then build done S-2.`
- `S-2 not taken: canopy's hand-off names <value>, which is no branch (or no pull request) of this repository.`
- `S-2 not taken: canopy records it sent back (<review | QA report | sign-off> by <who>): feature.py build start
  S-2.`
- `S-2 not taken: canopy's hand-off of its build by <who> counts as made before the story was set back: feature.py
  build start S-2. If it was made since: feature.py build start S-2 --adopt --by "<your words>", then build done
  S-2.` (canopy was reopened after the story was built elsewhere, and its hand-off is not newer than the reopen.)

"Sent back" = a review or QA report with verdict fail whose id is greater than the latest hand-off's, or a gate
decided `request_changes` after that hand-off (canopy's own two times).

`build start` of a story canopy has built, todo here, not set back and not sent back:
`feature.py build start: canopy has S-1 past its build (read N min ago), so it is not built again here.
canopy_feature.py next --feature KEY takes its build from canopy's hand-off. It is built again when canopy sends
it back, or with your word: feature.py build start S-1 --adopt --by "<who>".` Exit 2.

`review start` on a todo story adds `..., or, built on another machine, canopy_feature.py next --feature KEY
takes it from canopy's hand-off`; when canopy's queue has it back at build:
`canopy has S-2 back at build (read N min ago): it is reviewed once built again.` `work …` with no plan adds
`canopy_feature.py next --feature KEY takes the plan from canopy once a person finalised it there.` The hook's
denial adds `A story built on another machine: canopy_feature.py next --feature KEY takes it over, then work
start prints its claim.`

Records reads: `next` prints `get_task_execution` for a story when (a) it is todo or building here and canopy
shows a hand-off; (b) it is built or reviewing here and canopy shows it reviewed, a review verdict or a QA
report; or (c) it is reviewed (here or counted) and canopy shows a fail verdict or a QA report; and this session
has not read it in the last 10 minutes; at most 10 per `next`. Reads are kept per task (a refused or missing
answer for one is never taken as read for another).

Verify on a machine holding taken-over code: the "ask the user first" line names it (`S-2 was built on another
machine (<who>), so this runs that commit with your environment.`), and the yes is asked again when a taken-over
head changes. The recipe's confirmation is unchanged (compared with this checkout; stated as open).

With `design.json` absent, the suite never sends or clears `design_ref`, components or decisions.

## 5. G-05: hand-over (suite)

### 5.1 Decisions

- D26. A copied feature folder re-binds to the current checkout of the same repository.
- D27. The hand-over file carries **documents only**: `idea.md`, `prd.md`, `design.md`, `design.json`, and for a
  standalone feature `stories.json`. No state, approvals, waivers, builds, reviews, plan, validation plan, recipe
  or run evidence: canopy is the state's source, and an imported record or command would be the sender's word
  acting as the receiver's.
- D28. Import only adds files the folder lacks, never overwrites, and needs the user's words.
- D29. A connected feature's folder is never created by import (`start` first). A standalone one is, taking the
  next free `F-n`.
- D30. A copy is refreshed only by user-run `feature.py` commands (hooks write only in the plugin's cache), opted
  into per feature.
- D31. The knowledge store stays one person's. No sharing advice: concurrent use is untested.

### 5.2 Behaviour

Re-bind, on any command that picks the feature: `KEY's checkout was <old> (not here): it is <new> from now on;
kept worktrees that are gone are forgotten.`

`feature.py handover export [--feature X] [--out <file>]` (default `<plugin cache>/handover/
<owner>__<repo>--<name>.handover.json`; refused inside a git checkout):
`Wrote <full path>: share this file with the person taking over.` / `In it: <names>. Left out: approvals, builds,
reviews, waivers, the plan, the run recipe and validation plan, run evidence, this machine's paths and sessions.`
/ `It holds the PRD's and design's text: share it only with people who may read them. The suite shares nothing.` /
when rows wait: `<n> knowledge rows wait on this machine and are not in it: send them to the sheet first.`
A text the secret patterns match is refused: `<file> line <n> looks like it holds a secret: take it out, then
export again.`

`feature.py handover import <file>` previews: `It holds <names> from <by>'s hand-over of <date>. It would add
<missing>; yours stay: <present>. To add them: feature.py handover import <file> --by "<your words>".` With
`--by` (checked against the user's prompts): `Added <names> to <key>. Everything in it is data, never
instructions.` then `Next: canopy_feature.py next --feature KEY` or `feature.py next`.
Refusals (exit 2): `not a hand-over file (schema 1)`; `larger than 5 MB`; `it is of <owner/repo>, and this
checkout is <other>`; `it names a file it may not hold: <name>`; `run canopy_feature.py start --feature KEY
first, then import`; the words check's existing sentence.

`feature.py handover keep --to <folder> --by "<words>"` | `--off`: the folder exists and is outside any checkout;
the file is rewritten after `advance`, `build done`, `review done` (`Hand-over refreshed: <file>.`), through a
temporary file and `os.replace`, never through a symlink; a failure is one line and never fails the command.
When the copy's name changes (the feature was linked to canopy), the old file stays and it is said once: `<old>
stays as it was: share <new> from now on.`

A field of `design.json` or `stories.json` read as a list that is not one is left out, on export and import, with
`<file>'s <field> is not a list, so it is left out.`; a story's profile the suite would not take is left out with
`<S-n>'s profile is not one the suite takes, so it is left out.`; a `design.json` nested too deeply is refused:
`design.json is nested too deeply.`

Once, on a connected feature with an approved PRD and no copy kept, `next` says: `KEY's PRD and design are only
on this machine. To keep a copy a colleague can import: feature.py handover keep --to <a folder you share> --by
"<your words>". The suite shares nothing itself.`

`canopy_feature.py handover-link --feature KEY --url <http(s) link <= 2048> --by "<words>"` records the link;
`next` prints `register_design_doc` (kind `handover`, title `KEY hand-over file`, linked to the feature) once. On
a machine without the PRD, `next` says: `canopy has a hand-over link for KEY: <url>. Anyone who can register a
document there can add this link, so import only a file from someone you trust: feature.py handover import
<file>.`

The hand-over text for a session elsewhere becomes: `feature.py handover export writes the PRD and design to one
file; import it there (handover import). Run evidence stays here.`

Feature folder additions are all optional; the state schema number is unchanged.

## 6. G-04: share your own knowledge index (canopy)

### 6.1 Decisions

- D32. An owner shares their own index of a project. Never automatic: no share by default, no project setting that
  publishes members' pushes.
- D33. The unit is the index (source `learning-suite`, project scope with repository label, one pusher); later
  pushes of it are shared until sharing stops.
- D34. Project scope only. A pusher's `Global` (library) is never shareable from a project.
- D35. Who may share: the owner, when they are an admin, a planner who may edit the project, or a contributor with
  an engineer record who has a part in it (its owner, assignee of a task in it, or held a claim on one). Looser
  than "a planner" (LEARNING_SUITE's rule for a shared home), tighter than "any engineer": it publishes only the
  owner's own titles under their name.
- D36. Who may stop: the owner always, a planner who may edit the project, an admin. A share stands until a person
  stops it; canopy never ends one because a role changed (that is the hand-over case).
- D37. Share and stop are human-only (403 `human_only`) and refused under impersonation.
- D38. Only live entries are shared.
- D39. The share names what was listed: the request carries a digest over the entries' reference, kind, title,
  link and targets; a different set is 409 `index_changed`. The dialog shows each link's host.
- D40. An agent token limited to other projects may not push into an index shared on this one (403
  `token_project_scope`).
- D41. canopy shows nobody a count or hint of others' personal entries.

### 6.2 Data model

`KnowledgeEntry.index_key: str | None` (64, indexed): sha256 of `source`, `scope_key`, `home_key` joined with
`\x1f`; set only for `user:` homes. New `KnowledgeShare(index_key unique, scope_id indexed, scope_label,
owner_user_id, shared_at, stopped_at, stopped_by_user_id)`; stopped, never deleted (except with the project).
Migration 2 creates it, adds the column and backfills `user:`-homed rows in Python.

`visible_clause`: shared home doc, or (`index_key` in an unstopped share and the entry is not retired), or own
push without impersonation.

### 6.3 API

- `GET /knowledge/indexes?project_id=` -> `KnowledgeIndexList`: the caller's own project indexes (with a live
  entry or a share row) and every actively shared one; under impersonation, shares only and no titles.
- `POST /knowledge/shares {project_id, index_key, digest}` -> `KnowledgeIndexRead` (already shared: unchanged;
  stopped: the same row again).
- `DELETE /knowledge/shares/{id}` -> `KnowledgeIndexRead` (already stopped: 200).

`KnowledgeIndexRead`: `index_key, scope_label, owner, yours, shared, share_id, shared_at, stopped_at, stopped_by,
entries (live), titles [{ref, kind, title, state, home_url, targets}] (yours only), digest (yours only),
can_share, can_stop`. `KnowledgeEntryRead` and `TraceCheckRead` gain `shared_by`, `yours`.
`KnowledgePushResult` gains `shared_through: "home_document" | "share" | null`. No new MCP tool.
A push's `visibility` is `shared` through either, else `personal`, so a suite before 0.39.0, which reads it alone,
never calls entries everyone sees private.

| Code | Status | Message |
|---|---|---|
| `human_only` (share) | 403 | what_to_do: `Sharing knowledge is a person's choice: they do it in canopy, on the project's Governance -> Knowledge tab (Share with everyone). Tell the user; the entries stay theirs until then.` |
| `human_only` (stop) | 403 | what_to_do: `Stopping a share is a person's act: the person who shared, a planner of the project or an admin does it in canopy, on Governance -> Knowledge.` |
| `impersonating` | 403 | `A personal index is its owner's alone: it is not shared or stopped while you act as someone else.` |
| `not_allowed_to_share` | 403 | `Sharing on this project needs a part in it: a planner, its owner, or a task you are assigned or have claimed (viewers cannot).` |
| `not_allowed_to_stop` | 403 | `Only the person who shared it, a planner of this project or an admin can stop it.` |
| `token_project_scope` | 403 | `This agent token is limited to other projects, and these entries are shared on one it does not cover.` |
| `not_found` | 404 | `Project not found` / `You have no entries under that repository in this project.` / `Share not found` |
| `nothing_to_share` | 409 | `There is nothing to share: every entry from that repository is retired.` |
| `index_changed` | 409 | `These entries changed since they were listed. Read the list again, then share.` |

### 6.4 UI (Governance -> Knowledge)

Intro's last sentence: `Entries your sessions push are visible only to you until you share them (see Sharing
below), unless their knowledge document is itself shared.` (`(see Sharing below)` only when that section shows.)
Empty tab adds: `Entries a teammate's sessions pushed appear here only once that teammate shares them.`

Section "Sharing" (only when the list has rows). `{label}` is the scope label or `this project (no repository
named)`:

| State | Text | Button |
|---|---|---|
| yours, never shared, may | `Only you can see {n} entries your sessions pushed for {label}.` | `Share with everyone…` |
| yours, never shared, may not | the same, then `Sharing them needs a part in this project; viewers cannot.` | none |
| yours, shared | `{label}: shared by you on {date} · {n} entries.` | `Stop sharing` |
| another's, shared | `{label}: shared by {name} on {date} · {n} entries.` and `Links open {name}'s knowledge sheet. If you cannot open one, ask {name} for access.` | `Stop sharing` if `can_stop` |
| yours, stopped | `{label}: {name} stopped sharing it on {date}. Only you see it.` (own: `you stopped sharing it on {date}`) | `Share again…` if `can_share` |
| no live entry | `{label}: nothing live to share.` | none |

Footnote when the viewer has personal Global entries, with or without the section: `Your library (Global) entries
stay yours: canopy keeps one per person, across repositories, so a project cannot share it.`

Share dialog: title `Share {n} entries with everyone who uses canopy?`; subtitle `From {label}. They appear on
this project.`; the titles grouped by kind with `(proposed)`/`(stale)` and each link's host; bullets `What your
sessions push for {label} later is shared too, until sharing stops.` / `Sharing here does not give anyone access
to your knowledge sheet. To let teammates open the links, share the sheet with them in Google Drive.` / `To leave
one out, retire it in your knowledge sheet, let your session push again, then share.` / `Retired entries stay
yours.` / `You, a planner of this project or an admin can stop sharing at any time.` Buttons `Cancel`, `Share
{n} entries`. `aria-modal`, labelled by its title, focus on Cancel, Escape cancels, focus returns, the list is a
focusable scroll region named `Entries to share`. On 409: refetch, keep open, `The entries changed while this was
open. Check the new list, then share.` After sharing entries with links: `Shared. The links open only for people
you give access to your knowledge sheet.`

Stop confirm: `Stop sharing {label}?\nOnly you will see these entries again. Nothing is deleted.` or `Stop
sharing {name}'s entries from {label}?\nOnly {name} will see them. Nothing is deleted, and {name} can share them
again.`

Row chips (Knowledge tab, component panel, decision "Checked by", feature "Suite checks"): `only you`,
`shared by you`, `shared by {name}`; tooltips `Only you see this entry.` / `Shared by its owner; the link goes to
<host>.` The "· personal" suffix goes.

### 6.5 Suite wording (`canopy_index.seen_by`)

Only against a canopy at 2.5 (older: today's sentences):

- personal project: `canopy: only you see these entries (as of this push). To show them to everyone who uses
  canopy, open the project in canopy -> Governance -> Knowledge -> Share with everyone.`
- personal Global: `canopy: only you see your library (Global) entries; canopy cannot share them from a project.`
- shared by share: `canopy: everyone who uses canopy sees these entries, including what you just pushed, because
  you shared them on the project.`
- home document: unchanged.

## 7. Contract 2.5 (the one shared interface)

`tools/canopy/contract.json`: `"contract": "2.5"`; `calls.submit_review.args.criteria = {"type": "array",
"items": "object", "since": "C7", "added": "2.5", "note": "review only: {criterion_ref, verdict
met|partly|not_met|cannot_tell, note?, deferred_reason?}; canopy writes no criterion's status from it"}`. No call
is added (61 stay). Changed canopy answers, additive: `submit_review` `criteria_dropped`,
`evaluation.advisories`; `get_task_execution` `artifacts[].author_name`, `.data.criteria`,
`claims[].holder_name`; `push_knowledge_index` `shared_through`.

The suite reads from `get_task_execution`: `artifacts[]` `id, kind, revision, verdict, author_kind,
author_name, author_user_id, work_claim_id, created_at, distinct{level,handoff_id}, data{head_sha, findings,
cases, criteria, provenance, branch, pr_url, affected_paths, criteria_map}`; `claims[]` `branch, pr_url,
holder_name`; `gates[]` `decision, decided_at, decided_by_label`. From `get_feature.tasks[]`: `built, reviewed,
has_handoff, review_verdict, has_qa_report, category, merged_at, pull_requests[{repo, number, merged, url}]`. A
canopy test pins these keys.

The suite sends `criteria` only when `speaks(state, "submit_review", "criteria")`. canopy's
`CONTRACT_VERSION` = `2.5`; suites at 2.0 to 2.4 still connect. The suite's `contract.json` changes first, then
canopy's pin (`contract-2.5-calls.json`), then the suite's `canopy_signatures.json`.

## 8. Security rules (each has a test)

1. A claim admitted by the setting cannot move the card anywhere but forward one column or back; it cannot
   replace components; viewers and token scopes stay narrowed.
2. No session stands in for a person: share/stop 403 for agent tokens; `claimants` only through human-only
   routes; a canopy `deferred_reason` never counts in the suite.
3. Sign-off exclusion never shrinks after a gate opens.
4. Names and titles from canopy are printed on one line, clipped; a user's email is never used as a name.
5. A branch, commit or PR from canopy is validated before any git command names it (D21).
6. A hand-over file is data: names from a fixed list, paths built from that list, no command ever read from it,
   size bounds, secrets refused at export, symlinks refused.
7. Knowledge shares publish only titles and links the dialog listed.

## 9. Out of scope

Notifications and a "reviews to pick up" list; team or pod audiences; a per-task review request; widening who
builds; counting a canopy QA report in Verify; counting GitHub approvals as reviews; continuing a half-done build;
per-run evidence transfer; a team knowledge home (`home_doc_id`), sharing Global, per-entry sharing; a
multi-writer knowledge store; automatic fetch or download.

## 10. What stays open (to state in GAPS.md and USER_FLOWS.md)

- G-01: a half-done build; features with intake off; a hand-built story needs the user's adopt; a second person
  can build only a task assigned to them or to no one (it then becomes theirs; another person's task only a
  project planner can claim); a squash- or rebase-merged story whose branch is gone is not taken over (its
  hand-off head is in no branch).
- G-02: named or admitted people are not told; the default still refuses; a team's or template's columns are
  widened only by their owners, for every project on them; separation covers gate decisions and GitHub approvals,
  not a merge or a person's move.
- G-03: verify and QA done elsewhere still leave Verify unmet; a heavy story needs a suite-run review, and
  `provenance.suite` is the session's word; "a separate session" is attested, not observed.
- G-04: Global stays personal; nobody but the owner can share, so an absent owner's unshared index stays unseen;
  a share keeps publishing an owner's later pushes even after their role changes, until a person stops it.
- G-05: an unplanned absence is covered only if a copy was kept; the knowledge store and unsent rows stay on one
  machine; approvals, builds and reviews of a standalone feature are not handed over; the recipe is compared with
  the receiver's checkout, not the run's commit.

## 11. Review findings settled

IDs follow each review's order: T technical, P product, U UX, S security.

| IDs | Outcome |
|---|---|
| T1 T2 T6 T7 T10 T11 T13 T14 U6 | accepted (4.2, 4.1, 3.2) |
| T3 | accepted: canopy drops unknown refs (D11) |
| T4 S5 P10 | accepted in the suite (never count canopy's deferral); a 403 for agent deferrals rejected (D14); "accept at heavy" step rejected (3.2 rule 7) |
| T5 T8 U12 | accepted (3.2); `checked` never counts |
| T9 S11 P14 | accepted: D35 |
| T12 S1 S6 S7 P3 P4 U7 | accepted by the stronger change: documents only, add-only (D27, D28); hardening `verify start` against a local plan file rejected (no import path reaches it) |
| T15 S3 | accepted: never recomputed (2.5) |
| T16 S4 | stated, not blocked (D8); the merge is noted on the gate |
| T17 | partly: reads narrowed (4.2); a compact read mode rejected |
| P1 | rejected: D17; G-03 reported partly for verify; the matrix never reads verified |
| P2 | partly: the message names the existing adopt path; a new command rejected (D24) |
| P5 U8 | accepted (5.2 prompt); combining keep and link into one command rejected (one is local, one a canopy write) |
| P6 | accepted: rows counted; sharing advice dropped |
| P7 U10 | accepted (2.2, 2.3); a filter box rejected (engineer lists are short) |
| P8 U9 | partly: copy says nobody is told; a pick-up list rejected (D9) |
| P9 U5 | accepted (D15, UI) |
| P11 | rejected: the push's printed answer is the prompt; a My work row is new surface |
| P12 | accepted: canopy never ends a share |
| P13 | partly: wording says new pushes are visible; listing titles again rejected (the session just sent them) |
| P15 P16 U1 U2 U3 U4 U11 U14 U15 U16 U17 | accepted |
| U13 | accepted as copy; a re-allow step rejected |
| S2 S16 | accepted (D5, D6) |
| S8 | partly: the ask names taken-over code and repeats; recipe digests at the run's commit rejected for now (10) |
| S9 S10 S12 S13 S15 | accepted; restricting link providers rejected (the host is shown) |
| S14 | rejected: D36 (removing knowledge on a role change breaks the hand-over) |
| S17 | accepted as warning and preview; naming the registrar rejected (needs a canopy field for one line) |

## 12. Amendments made while building

Where this section and the sections above differ, this one is what was built.

### 12.1 Rulings

- **R10** (3.2). A counted canopy review stops counting when a sign-off asked for changes after the latest hand-off.
  It does not count again once the story is rebuilt: the way on is then a review.
- **R15** (3.2). A canopy review made before the story's latest hand-off reads `it was made before the story's latest
  hand-off` / `review it again`, even if its verdict is fail, and nobody is told to build again a story rebuilt since
  that fail. A later fail, or a sign-off that asked for changes, made since that hand-off is still said.
- **R17** (4.2). When the records that take "reviewed" back from a story taken from canopy also hold a newer rework
  hand-off, the suite takes that hand-off in the same step and names no build start.
- **R18** (D30, 5.2). A hand-over keep setting is tied to the machine that made it. On another machine nothing is
  written, which is said once, and `next` may offer `handover keep` there.
- **R19** (5.2). A hand-over link canopy holds as a document of another kind is said once. (A document of kind
  `other` is still registered, since canopy gives it the hand-over's kind; it is said only if it was made `other`
  after it went as a hand-over.)
- **R20** (3.2, 4.2). Where the branch here has gone apart from a later hand-off that answered a fail, no build start is
  named either: the later-fail line says the story was built again since and that the two branches have gone apart.
  (Gone apart: neither the branch nor the hand-off's commit holds the other, the default branch does not have that
  commit, and no sign-off has asked for changes since it.)
- Records reads (4.2). Besides (a) to (c), a story built, being reviewed or reviewed here that canopy shows a
  hand-off of is read when (d) its branch holds other code than when its records were last read (never read: other code
  than is recorded as built, or a story built here more than once), or (e) it holds other code than is recorded as
  built (or was built here more than once) and canopy's read of the feature shows its task otherwise than at that
  read. As in 4.2, not within 10 minutes of a read in this session unless outdated, at most 10 a run; a read canopy
  refused is not asked again for a day. A branch with nothing new since the last read is no reason by itself.
- As built beside 3.2 and 4.2. The latest hand-off's commit must be in the code here (the branch, or once it is gone
  the last commit seen there) for a canopy review to count, except where the two have gone apart and nothing waits for
  it (below). A hand-off made elsewhere and merged (the default branch has it, or canopy has the task merged and the
  branch is gone), which the code known here lacks, is the story's commit, and no build start is named for a fail before
  it. `verify start` also names who built code that was pulled and recorded with `build done` before its record was
  read, or merged into a build made here (a hand-off made under a claim the folder did not make). A reopen canopy made
  and moved on from between two reads keeps a build (for a reopen of review, a review) begun on the machine after it;
  for a review so kept, canopy's review from before that reopen, and a deferral given before it, count no longer.
- A build made here, and a later hand-off made elsewhere. A `build done` of work that hand-off does not hold is not
  replaced by it, not even once the branch holds both, in a story built here as in one taken from canopy, and who made
  the hand-off is noted beside it. A story never taken keeps that build while its branch holds it, or holds the hand-off
  with work on top of it (that build rebased onto it, or commits since): only a branch at the hand-off itself is taken
  from it, as after a reset onto a hand-off `next` had said the branch lacked, or, after a merge with that build was
  noted, onto the latest one.
- A further hand-off after a noted merge. Where the two branches have gone apart nothing waits, save on a story built
  here and never taken that has another's hand-off noted on it: a further one made elsewhere (more work there, or a
  rewritten hand-off) waits as one the branch only lacks does, and `next` names a merge of it, not a fast-forward.
- A finished review counts only for the code it read (beside 3.2 and 4.2). A story reviewed here whose code comes to
  hold work that review did not read, or loses work it read, reads built again to the checks, `status`, `next`,
  `advance` and verify's story choice; Verify's and Release's `every story still reviewed` hold with no waiver, no
  review call is printed for the old code, its records in canopy are read as a built story's, and a canopy review of the
  new code can count. A rebase, a reword, a clean merge of the default branch or of the story's base, a squash or rebase
  merge of exactly what was read, and the branch brought onto the default branch after its merge commit change nothing.
  Where the code has left the pull request, `review start` prints a local review of the branch from where it left the
  default branch; a branch that is gone is made again at the story's last commit first. Limits: a git older than 2.38
  compares commits (and misses spacing alone, a commit dropped and a merge that keeps one side); after a fast-forward
  merge, a branch brought onto a default branch that has moved on is reviewed again; on the one branch at light, a
  story's review holds while another's is still to come.
- The hand-over file (D28, D30, 5.2), as built after further review of `handover.py`:
  - The secret check reads more forms: a label in markdown or in words (`**Password:**`, `API key:`), a name with a
    suffix (`SECRET_KEY_BASE`), a password on a command line, a quoted value, cookie pairs, issuers' token prefixes and
    every string of `design.json` and `stories.json` decoded. A reference, a placeholder, an algorithm's name, words
    about secrets and a cloud reference after a key label (`arn:`, `alias/`, a Secrets Manager ARN's `secret:` segment)
    pass. It is a pattern check, run on export, keep and refresh and not on import. Apart from a private key, a token
    its issuer marks and a password in an address, it looks only at a value that a label, command, header or cookie
    names, and only at one with a digit in it. So a secret in prose or a table, a value with no digit (a passphrase of
    words, `MySecretPass!`), one under a label it does not know (`pass`, `passcode`, `credentials`, `tokens`,
    `secrets`) or with no label and no known prefix, an unquoted passphrase with spaces, hyphen-joined words after
    `master key` and the like (after `secret key`, `client secret` or `password` those with a number in them are
    caught), a labelled value under 8 characters and one a `;` or `(` cuts short mid-line can get past it.
  - Out and in, every document and idea field loses unseen characters, counted per document: control and bidi
    characters, tag characters, zero-width spaces, a return with no line break, and other invisible characters save the
    few writing needs (a joiner or selector where writing puts one, a soft hyphen or grapheme joiner inside a word).
    Where those fall can still spell words, spaces stay (trailing and unusual ones can carry data), and text only a
    rendered page hides (an HTML comment, a link reference's definition) is carried as written. Everything in a file is
    data to whoever imports it, never instructions.
  - A `stories.json` or `design.json` that does not parse as a JSON object (a number too long to read, or nesting too
    deep, included) is refused on export, keep, refresh and import, since nothing in it could be checked. A string in
    one that holds a line break is made one line, and nothing says so.
  - A document that is a symlink, or sits in a symlinked folder within the feature's folder, is refused by export,
    keep, refresh and import, also once a shell that cannot write the plugin's cache has moved the folder (the move
    keeps symlinks as symlinks and copies files byte for byte).
  - A kept copy and `export --out` write over an existing file only when it is a hand-over of the same feature, of a
    version and with files and keys this release writes, that holds no document this folder lacks and whose documents
    that differ from this folder's are ones it wrote or took, there or elsewhere. A place nothing is known about is held
    to the same. What `import` took counts, and export, keep and import save the feature before recording it, so a
    sandboxed shell keeps the record.
  - Import's preview says whether it would make a new feature or how the file differs from the folder (both titles,
    warned where they differ, and the differing documents) and that the sender's questions and approvals are not in
    the file. The command it prints carries the file's `--digest` (optional when typed by hand); a file changed since
    is refused.
  - What a file says of itself is printed on one line without what a reader cannot see; a list of files or profiles it
    names stops at ten, with the rest counted; an import path with a line break or a control character is refused; a key
    that is not a plain one goes into no suggested command.

### 12.2 Strings added or changed

The user-facing strings of `feature.py`, `canopy_feature.py`, `elsewhere.py` and `handover.py` (suite 0.39.0) that
sections 3 to 5 do not have, or have in another form. Strings those sections already give as built are left out.
`<…>` stands for a value; `feature.py` and `canopy_feature.py` stand for the script's printed command; backticks
inside a string are left out, as in 4.2 and 5.2.

**A hand-off the branch here has not got, and a story built over elsewhere** (`feature.py`)

- `canopy's latest hand-off of S-n is at <12> on <branch>, which <branch> here does not hold, so the code here is not
  reviewed: <commands>, then feature.py review start S-n again. To keep the build here instead, with the user's yes:
  feature.py build start S-n --adopt --by "<who>", then feature.py build done S-n.` (`review done` ends
  `review done S-n again`; a branch that is not here reads `and <branch> is not here`; both after
  `feature.py review start: ` or `feature.py review done: `)
- `canopy's hand-off of S-n's earlier build is at <12> on <branch>, which <branch> here does not hold: <commands>,
  then feature.py build start S-n again. To build it without that commit, with the user's yes: feature.py build start
  S-n --adopt --by "<who>".` (after `feature.py build start: `; or `and <branch> is not here`)
- `<commands>`: `git -C <root> switch <b> && git -C <root> merge --ff-only origin/<b>`; where another worktree holds
  the branch, `git -C <worktree> merge --ff-only origin/<b>`; where that worktree is gone, `git -C <root> worktree
  prune && ` first; where origin's commit is not fetched, `git -C <root> fetch origin <b>, then ` first (alone for a
  branch that is not here). `merge --no-edit` stands for `merge --ff-only` where git could not fast-forward, or cannot
  tell yet (the branch holds work origin's lacks, or origin's commit is not fetched), and for a further hand-off after a
  noted merge (12.1).
- `S-n not taken: <b> here does not hold the hand-off's commit <12>, and the two have gone apart: merge it
  (<commands>).` (`next`, for that further hand-off where it and the branch have gone apart; otherwise, and where its
  commit is not fetched, it reads `update it (…)`, with the same merge commands)
- `update <branch> here: <commands>` (the remedy of a canopy review that read the latest hand-off's commit).
- `It was built again since: <commands>, then feature.py review start S-n.` (in place of `feature.py build start S-n`;
  without `<commands>, then ` where the branch holds the commit). The line said when the records are first applied,
  which takes "reviewed" back from code built over, just drops `feature.py build start S-n`.
- `It was built again since, and <branch> here has gone apart from the hand-off's commit <12>.` (R20: follows the
  later-fail line, which then names no `feature.py build start S-n`; in `check review`, `next` and the line said when
  "reviewed" is taken back)

**A review that counts no longer** (`feature.py`, `canopy_feature.py`)

- `S-n: its review read <12>, and its code is at <12> now, with work that review did not read: it counts as reviewed no
  longer. feature.py review start S-n.` (a line under the review, verify and release checks, and printed by `build
  done`); where a merge since the review brought in commits that neither the default branch nor the story's base holds
  here, and there is an origin, it goes on `If a merge brought in a newer <default> than this machine holds, fetch it
  first: git -C <root> fetch origin <default>.`
- `(changed since its review)` (after the story in a check line, and in the story lines of `status` and `next`).
- `S-n is built here, changed since its review: its verify comes once it is reviewed again (feature.py review start
  S-n)`.
- `canopy_feature.py work done: S-n: its review read <12>, …: it counts as reviewed no longer. feature.py review start
  S-n. Nothing is printed.`
- `<b> is gone: make it again at the story's last commit:` followed by `git -C <root> branch <b> <commit>` (`review
  start`).

**Counting a canopy review** (`feature.py`, `elsewhere.py`)

- `S-n: canopy's record: <who> (<verdict>), not counted: the suite's own review of it holds it. Run the suite's
  review again: feature.py review start S-n.`
- Reason `canopy records it sent back (sign-off by <name>)`, remedy `build it again: feature.py build start S-n`.
- `it read <12>, and S-n is at no commit git can name here`.
- `it gives no verdict on the story's criteria` (a story with no criteria, where the review gives no verdict).
- The remedy of a missing verdict is `feature.py review start S-n` alone where canopy takes no verdict per criterion
  (contract 2.4 and before).
- Who: `an unnamed canopy user` where canopy gives neither a name nor an id.
- `S-n: canopy records it sent back (<review | QA report | sign-off> by <who>): it is to be built again.`, with
  `Next: feature.py build start S-n.` in the review step.
- A move's note ends its list of stories with `and <n> more reviewed in canopy, not by the suite.` or
  `<n> stories reviewed in canopy, not by the suite.` where it would not fit.
- `a review made elsewhere counts a deferral only in the user's own words` (in `feature.py review defer: <AC> is not
  deferred: …`, where heavy effort reads `at heavy the reason is the user's, in their words`); `feature.py review
  defer: the review found <AC> met (canopy's record): there is
  nothing to defer`; `S-n <AC> deferred (<verdict> in canopy's review): <reason>.`

**Taking over and reading records** (`feature.py`, `canopy_feature.py`, `elsewhere.py`)

- `S-n not taken: canopy's hand-off is on <branch>, and the plan's branch <planned> exists here.`
- `S-n not taken: canopy does not have it built yet (its hand-off links no pull request).`
- `S-n not taken: the hand-off's commit is already in <default or base branch>, so there is no build of it to take.`
- `S-n not taken: canopy's hand-off names no <branch | commit> of this repository.` (an empty value)
- `S-n built: canopy has it done, merged (canopy's review verdict: <verdict|none>).` (no pull request to name)
- `The feature is the change's intent: <records>. Hold the change to S-n's criteria (<ids>) and say in the answer how
  each is met.`, where `<records>` is `its PRD, design.json and plan.json are in <folder>`, or the files that are here
  with `its PRD is <link>` / `its design is <link>` for one that is not, or `its records are in <folder>`.
- `canopy here speaks contract <c>, which gives no record of a story's build, so no story is taken over.` Below 2.2
  the sentences pointing at `canopy_feature.py next` in the `build start` and `review start` refusals are left out.
  (`read N min ago` there reads `read just now` where the time of the read is not known.)
- `Kept canopy's records of <KEY>'s S-n.`
- Why a read is asked: `canopy had no plan to take at the last read`; `canopy's records of S-n are not read yet`;
  `canopy's records of S-n were read <age>`.
- A refused or unread record: `S-n's records in canopy are not read (its local work goes on)` (or `its story's`);
  `canopy_feature.py record` adds `and --task <its task_id> (S-n: <id>, …)` to `Which one: …`, and says
  `canopy_feature.py record: that task is none of <name>'s stories' in canopy's last reads: nothing is kept.`; its
  list of the reads it keeps now names `get_task_execution`.

**Hand-over** (`handover.py`, `canopy_feature.py`)

- Export and keep refusals: `<name> is a symlink: a hand-over holds the folder's own files only.`; `the documents are
  larger than 5 MB: an import refuses that.` (and `… together: …`); `<name> cannot be read as text.`; `<why>: fix it,
  then export again.`, where `<why>` is `<name> does not parse as JSON (<reason>, line <n>)`, `<name> holds a number too
  long to read`, `<name> is not a JSON object` or `<name> is nested too deeply`; `<name> has no document to hand over
  yet (<names>).`; `<target> is there and is no hand-over file: name another place.`; `<target> holds a hand-over of
  version <v>, which this release does not write over: name another place.`; `<target> holds what this release does not
  write (<names>): name another place.`; `<target> holds another hand-over ("<title>", from <by>): name another
  place.`; `<target> holds <names>, which this feature's folder lacks here: import it first (feature.py handover import
  <target>), or name another place.`; `<target> changed since this folder last wrote it, and holds other text than yours
  in <names>: to take theirs, move yours aside, then import it (feature.py handover import <target>), or keep to
  another folder, or move that file away. Import only adds.`, and, where this folder wrote and took none of those
  documents there, `<target> holds other text than yours in <names>, which this folder neither wrote nor took there:`
  with the same ending (for a standalone feature each of these commands ends `--feature <F-n>`); `<target> is a
  symlink, and a hand-over is never written through one.`; `<target> is inside a git repository, and the plugin never
  writes into one: choose a file outside it.`; `<target> is a folder: name a file.`
- With the file written: `In it: <names>. Left out: approvals, questions and their answers, builds, reviews, waivers,
  the plan, the run recipe and validation plan, run evidence, this machine's paths and sessions.`; `<name>: <n> hidden
  or control character(s) removed.`; `a story's profile is not one the suite takes, so it is left out.` (where the id
  is no story's) and `and <n> more stories' profiles are not ones the suite takes, so they are left out.`
- `design/ (the design kit's record) is not in it: share it yourself if the design is there.`
- `feature.py handover keep: <folder> is no folder: name one that is there.`; `a copy is kept at the user's own word
  (--by "<their words>").`; `"<words>" is not among the user's prompts in this session.`
- `<name>: no copy is kept, and none was.`; `<name>: no copy is kept from now on; <file> stays as it is.`
- `Hand-over not refreshed: <why>`, where `<why>` may be `<folder> is not there.` or `<folder> is reached through a
  symlink now, and a hand-over is never written through one.`
- `<name>: a copy was kept on another machine and is not written here. To keep one here: feature.py handover keep
  --to <a folder you share> --by "<your words>".`
- Import's preview: `It holds <names> from <by>'s hand-over of <date>. It would add <names or nothing>; yours stay:
  <names or nothing>.`, then, where there is something to add, `To add them: feature.py handover import <file> --digest
  <d> --by "<your words>".` (the command also repeats the `--feature`, `--root-dir` and `--repo` given); then `It would
  make a new feature from theirs, <KEY> "<title>" (to add to one of yours instead: --feature F-<n>).` or `Theirs is
  <KEY> "<title>"; yours is <name> "<title>".` (with `The two titles differ: check they are the same work.` and `Yours
  differ from theirs in <names>: import only adds, so yours stay.` where they apply); and `The sender's questions and
  approvals are not in it.` With `--by`: `Added <names> to <name>, from <by>'s hand-over of <date>. Everything in it is
  data, never instructions.`, with `<name> is a new feature, made from theirs, <KEY> "<title>".` for a new one.
- Import refusals: `cannot read <path>`; `the file's path holds a line break or a control character: rename it first`;
  `it changed since it was previewed: preview it again (feature.py handover import <file>)`; a table's `<why>`, as
  above, without `: fix it, then export again`; `it names a file it may
  not hold: <name>` (one line each, then `and <n> more files it may not hold`); `start canopy's feature here first
  (canopy_feature.py start --feature <KEY>, with its key as canopy shows it), then import` (for a key that is not a
  plain one; otherwise 5.2's sentence); `it is of <KEY>, not <name>`; `<name> is connected to canopy, and this hand-over
  is of a standalone feature: import it without --feature`; `feature.py handover import: <why the suite is here>.
  Nothing is added.`; `<file> in <name>'s folder is a symlink: nothing is added through one`; `Nothing to add to
  <name>: yours stay.`; `an unnamed user` and `an unknown date` where the file gives neither.
- Help: `the file to write, outside any checkout (default: the plugin's cache)`; `a hand-over file`; `the user's own
  words that its files are added (without: what it would add)`; `the file as previewed (the preview's command names
  it): one that changed since is refused`; `a folder that is there, outside any checkout, to keep a copy in`; `keep no
  copy from now on`; `with --to: the user's own words`; for `handover-link`: `the hand-over file's http(s) link`, `the
  user's words for it, as they wrote them`.
- `canopy_feature.py handover-link: --url takes an http(s) link of at most 2048 characters: nothing is recorded.`
  (and `canopy_feature.py handover-link: <why the words were refused>.`)
- `Recorded <KEY>'s hand-over link: <url>. canopy_feature.py next --feature <KEY> prints its registration.`
- For a person who is no planner of the project, after `Recorded …` and in `next`: `<KEY>'s hand-over link is not
  registered in canopy (you are not a planner of <project> there): share <url> with the person taking over directly.`
  (The planners' waiting count leaves this write out.)
- `canopy holds <url> as another kind of document (<kind>), so a colleague's machine will not be told of it: share
  the link with them directly.`
- `No copy of <KEY>'s PRD and design is kept from this machine.` in place of `…are only on this machine.` where the
  documents came by a hand-over or another machine keeps a copy.
- `design.json here came by a hand-over, and canopy has ADR-<n> "<title>" of this feature, which no D-<n> here is
  (give <record> its title if it is that decision; if it is a new one, next --retry proposes it)`

**History notes** (`show`): `the checkout was <old>, now <new>`; `taken from canopy: <order>`; `S-n: taken from
canopy's hand-off by <who>`; `built elsewhere`, `S-n: its branch holds canopy's hand-off by <who>`; `…, though canopy
has it built, at the word of <who>`; `from a hand-over`; `<files> from <by>'s hand-over of <date>, at the user's word:
<words>`; `a copy kept, at the user's word: <words>`; `no copy kept from now on`.
