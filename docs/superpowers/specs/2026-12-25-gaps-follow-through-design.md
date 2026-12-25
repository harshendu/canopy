# Gaps, second round: what the five high gaps left open, then the thirteen medium ones

The register is [`docs/demo/GAPS.md`](../../demo/GAPS.md). The first round is
[`2026-12-22-high-gaps-design.md`](./2026-12-22-high-gaps-design.md); its rules (section 1) hold here too: canopy never
writes a tracker's status, a person's judgment stays a person's, both products work alone, no name leaks an email.
No contract change: new response fields are additive and the suite reads them only if present.

## 1. Left open by the high gaps

| # | Decision |
|---|---|
| H1 (G-03) | A canopy QA report counts for a story's verify in the suite, by the same kind of conditions as a canopy review does today: the latest hand-off's commit, made after it, another session than the build's, result pass, every must criterion covered by a passing case, nothing newer in the code. Not at heavy effort. The matrix and Verify say who did it. |
| H2 (G-02) | A person whom a column's "Who may claim" admits sees the stages they can take on **My work** and in `get_workspace_context`. |
| H3 (G-02) | The `feature-stories` template opens Review and Verify to anyone with an engineer record. Applying a template is already a person's act; the dialog says it. Existing policies and the built-in default do not change. |
| H4 (G-02) | A person who handed off work and moves the card past a decision column themselves is not blocked (moves are a person's), but it is recorded and raises a project alert. |
| H5 (G-04) | A knowledge share stops publishing when its owner could no longer make it: checked at each push and each read. An unshared index stays personal, also when its owner is away. |
| H6 (G-05) | Hand-over file: the secret check covers values with no digit, more labels, and table cells; HTML comments and invisible characters are shown to the person before the file is written or taken; the feature's own unsent lessons travel in it as data. |
| H7 (G-01) | A squash- or rebase-merged story whose branch is gone is taken over from its pull request's head, brought by a printed command. |

Not built, on purpose: taking over unpushed work (nothing holds it), a standalone feature's approvals in a hand-over (a
person's word on one machine), sharing someone else's unshared knowledge, blocking merges (GitHub's), and a team
knowledge store (it needs its own design; H6 delivers a feasibility note).

## 2. The medium gaps

| Gap | Decision |
|---|---|
| G-06 | A project's owner may plan their own project whatever their role, except a viewer. The project page and `/access` name who may plan it, and say when fewer than two people can. A team manager's seat still does not plan. |
| G-07 | The board still follows the merge. The policy editor warns that a blocking check on a done column cannot hold a merged card, and the event and alert name the checks that were unmet, not a stage that ran. |
| G-08 | The finalise answer and the feature's Work list say what each delegated card waits for and who does it (Ready, sprint). The suite's sprint message gets its next step. |
| G-09 | The card shows a badge when its gate is approved and it waits for the pull request. |
| G-10 | A feature's accepted decisions are binding in its stories' briefs, its proposed ones unsettled, and its trace counts its stories as the decisions' linked work. Computed on read; no link is written. |
| G-11 | After `link_repository` or `project --use`, the suite makes the handshake again before it says who may plan. |
| G-12 | A story's records carry the story's own effort. |
| G-13 | The validation report ignores stories past verify, and a refusal names the read that clears it. |
| G-20 | The plugin's client turns a refusal into the plugin's refusal form once, for every tool; no address leaks. |
| G-21 | **My work** gets a Features block: approvals, decisions, plans to finalise, and features ready to move on. The API's list matches. |
| G-29 | A template maps onto a tracker's statuses by category and name, with a preview; only policies are written, never a column or a status. |
| G-31 | Check the claim against current behaviour first; fix the documents, and the setup if anything can be done here. |
| G-36 | Suite: a lesson's rule carries no tag. canopy: the proposal's card words a rule's tags as the rule's editor does, and can edit them. |

## 3. Work packages

canopy: K1 G-06 · K2 G-07, G-09, H4 · K3 G-08, G-10, G-21 · K4 H2, H3, G-29 · K5 G-20, G-36, H5.
Suite: S1 H1, H7 · S2 G-08, G-11, G-12, G-13, G-36 · S3 H6. Both: D1 G-31.
Each brings tests that fail first and its documentation. The register is updated once, at the end.

## 4. As built

Two reviews (technical, UX) before the build and three QA passes after it (permissions, the screens in a browser, the
suite against the real canopy) changed these points:

- **G-06 is a list, not a role.** The owner plans: tasks, dates, milestones, specs, drafts, proposals, delegation, gates
  they are not excluded from, the project's repository map. What controls the work (stage policies, workflow, rules,
  tracking, ownership, the project's own record) still takes a planner's role (`access.project_can_govern`), through a
  proposal too: what a direct route refuses, applying refuses. Because owning a project now gives rights, making someone
  an owner takes planning rights on the project as it is, and a person; linking an engineer to another login is an
  admin's.
- **The builder's hole.** A review, a QA report and the claim checks compared only the last hand-off. They now compare
  every hand-off on the task, in any round, and a builder's own GitHub approval does not count.
- **H1 is narrower than section 1 says.** A QA report settles a story's own criteria that a run left not verified. It
  never stands for the run, never overrides a failed verdict, and sends nothing to canopy.
- **G-29 guesses less.** Only Ready, Build, Done and Cancelled match by category; a person picks the review, QA and
  sign-off statuses, or says there is none, and the preview names the checks that drop. Applying needs the preview's
  digest.
- **H5 pauses a share**; it does not end it. It resumes if the owner may share again and nobody stopped it.
- **A recorded ticket must be the project's.** Finalising a mirrored draft could write over any ticket the connection
  reaches, once its id was recorded. It now checks the ticket is in the binding's scope.
- **G-31 was partly out of date.** Plugins on a person's claude.ai account do load in cloud sessions.

### A shared knowledge store (looked at, not built)

Reading one is cheap; several people editing one is not: rows carry a typed name, not a checked person, and the suite
updates a row by its number, which another person's sort or insert moves. The smallest useful version is a second,
read-only team sheet per project beside the personal store, written by one named person, with everyone else adding
proposals to a tab that person reviews, and that sheet registered in canopy as the entries' home document. To decide
first: who may be that person, whether a must rule may come from the team's sheet without each person's yes, and whether
stores kept in local files are left out.
