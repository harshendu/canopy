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
