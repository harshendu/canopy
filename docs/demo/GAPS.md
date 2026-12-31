# Gaps found on the way

What the [walkthrough](./README.md) ran into: 36 gaps, each with the step that showed it, what was expected,
what happened, and a fix to consider. The walkthrough itself fixed nothing: it records, and works around.

**Since the walkthrough**, the five high gaps and the thirteen medium ones have been worked on: G-03, G-05 and G-31
are closed in part, the other fifteen closed. That needs canopy with plugin 0.11.0 (contract 2.5) and the learning suite
at 0.40.0. The page was not made again for them; what the entries below say happened is what the old versions did. The
scripts were run again on 2026-12-31 with plugin 0.12.0 and the suite at 0.54.0, which showed G-01, G-02, G-06, G-11,
G-13 and G-36 closed ([what that run showed](./driver/README.md#run-again-on-the-suites-0540)). Each of these entries
ends with what changed and what stays open. The 18 low gaps are as the walkthrough recorded
them, but for part of G-34.

## How to read this

- **Found by** says how sure each entry is. *Run* means the step is in a run log: [RUN-LOG.md](./RUN-LOG.md) for
  the walkthrough, [RUN-LOG-variation.md](./RUN-LOG-variation.md) for the variation. *Code* means I read the
  cause in the source, at the place named. *Docs* means the product's own documentation says it and I did not
  run it. *After* means a check made once the main run had ended (`go.py after`), on a copy of its
  database: each of those is in [RUN-LOG-after.md](./RUN-LOG-after.md).
- **Owner** is where a fix would go: **canopy** (this repository), **suite** (the learning suite,
  `harshendu/learning`, read at commit `21236e6`, every plugin at 0.37.0) or both.
- **Status**: *known* when the product's own documents already list it (the place is cited); *by design* when
  they say it is meant; *new* when I found it in neither product's documents. For *new* I searched canopy's
  `docs/USER_FLOWS.md`, `docs/LEARNING_SUITE.md` and `docs/AGENT_EXECUTION.md`, and the suite's `README.md`,
  `plugins/deep-context/README.md` and `docs/plans/suite-and-canopy.md`; I did not read every file of either
  repository.
- **Severity**: **high** decides the shape of the way of working: nothing inside the two products gets around
  it, or the only way around is to give the work to a different person or to override a product's own check.
  **Medium** has a way around that someone must know (a step, a setting, a link to make by hand), or is a
  control that does not do what its setting says. **Low** is wording, a repeated question or a cosmetic
  fault.
- The suite's file paths are relative to `plugins/deep-context/skills/deep-context/scripts/` unless they say
  otherwise.
- **The lead** is the person the walkthrough calls the feature's *driver* (Amina Diallo, the initiative's
  technical owner), and **the owner** is the project's owner (Yara Haddad), as in the run logs. The scripts
  that made the runs are "the run's script".

## Summary

| # | Gap | Severity | Owner | Status | Found by |
|---|---|---|---|---|---|
| **A** | **More than one person on a feature** | | | | |
| [G-01](#g-01) | A story's stage cannot go to a second person in the suite, and on a machine that opened the feature the suite's hook also holds canopy's own claim | high; closed | suite | by design | run 5.8 |
| [G-02](#g-02) | Once a story is claimed, only its first claimer or a planner of the project can claim its review or its QA; there is no reviewer per stage, and the refusal does not say who may | high; closed | canopy | new | run 5.8, code |
| [G-03](#g-03) | A stage done outside the suite leaves the suite's own checks unmet for good; the feature then closes only on the user's override | high; closed in part | suite | new | variation 5.8 to 6.5 |
| [G-04](#g-04) | What the suite learned is seen in canopy only by the person who pushed it | high; closed | both | known | run 6.4 |
| [G-05](#g-05) | A feature's working files and the suite's knowledge are one person's, on one machine | high; closed in part | suite | by design | run 5.8, 6.3 |
| [G-06](#g-06) | A seat alone does not let a person plan, delegate or decide: it takes a planner's role and one of three seats, so a project's owner or a team's manager may be unable to approve anything | medium; closed | canopy | new | run 5.6, 5.8; after |
| [G-07](#g-07) | A blocking "the pull request is approved" check on Done never holds a card, and the alert it leaves names the wrong stage | medium; closed | canopy | new | variation 5.9, code |
| **B** | **From the plan to the first claim, and to Done** | | | | |
| [G-08](#g-08) | After "Create tasks" with delegation, each card still needs a person twice (Ready, and the active sprint) before any session can claim it, and neither product says so at the finalise | medium; closed | both | new | run 4.6, 5.1 |
| [G-09](#g-09) | Done needs the merged pull request in canopy's cache, and the card does not show that it waits for it | medium; closed | canopy | new | run 5.6, code |
| [G-10](#g-10) | A feature's accepted decisions never reach its stories: the brief shows none, and the feature's trace counts 0 of its 2 decisions honored, until a planner links each task by hand | medium; closed | both | new | run 5.1, 6.3; code; after |
| **C** | **The seam inside one person's session** | | | | |
| [G-11](#g-11) | A repository mapped during the session leaves the session "not a planner" until the handshake is made again | medium; closed | suite | new | run 3.1, code |
| [G-12](#g-12) | A story's records carry the feature's effort, not the story's own | medium; closed | suite | new | run 5.7, code |
| [G-13](#g-13) | The second story's validation report is refused with a message about the first story | medium; closed | suite | new | run 5.9 |
| [G-14](#g-14) | The session keeps the last story's level for the feature's own stage | low | suite | new | run 6.2 |
| [G-15](#g-15) | A person's move of a card is not seen for ten minutes unless the session reads again by hand | low | suite | new | run 5.1, code |
| [G-16](#g-16) | "In this release the stories are built here, not from canopy's queue" is said while the stories are about to be claimed in canopy's queue | low | suite | new | run 4.6 |
| [G-17](#g-17) | A component the design names waits for a person to add it in canopy | low | suite | by design | run 4.4 |
| [G-18](#g-18) | A question the suite asks "once" is asked again on each machine | low | suite | new | run 5.8 |
| [G-19](#g-19) | The repository the session maps is not marked the project's primary one | low | both | new | run 3.1 |
| [G-36](#g-36) | canopy puts the delivery rule the suite proposes from a lesson in no brief: it reads the rule's `lesson` tag as a filter on tasks | medium; closed | both | new | after, code |
| **D** | **canopy's plugin, API and dashboard** | | | | |
| [G-20](#g-20) | 121 of the plugin's 200 tools answer a refusal with the bare HTTP error: the reason and the way on are lost | medium; closed | canopy | new | run 4.4, code |
| [G-21](#g-21) | No page lists the features that wait on you, and some waits are on no list at all | medium; closed | canopy | known in part | docs, run 4.3, code |
| [G-22](#g-22) | An initiative whose features are all closed says it has none | low | canopy | new | run 8 |
| [G-23](#g-23) | The gate page gives everyone who may not decide the requester's reason | low | canopy | new | run 5.6, code |
| [G-24](#g-24) | The brief lists a `design` document as missing for a backend story whose technical design is approved | low | canopy | new | run 5.1 |
| [G-25](#g-25) | A move with a misnamed field answers 200 and does nothing | low | canopy | new | run (an early try) |
| [G-26](#g-26) | Decisions of different projects show the same number on My work | low | canopy | new | screenshot (act 4.3) |
| [G-27](#g-27) | The draft plan's story selector runs out of its panel | low | canopy | new | screenshot (act 4.5) |
| [G-28](#g-28) | A team's columns take a template through the API alone | low | canopy | known | docs |
| [G-33](#g-33) | The validation report's approval request outlives the feature: canopy's check was already met without it, and it stays on every planner's My work after the close | low | both | new | run 6.1, 8; code |
| [G-34](#g-34) | The project's page tells everyone who opens it that proposals await *their* review, a reader who may not apply them included | low | canopy | new | screenshot (act 6.4), code |
| [G-35](#g-35) | A closed feature's page tells its own owner and planners "Its owner and the project's planners move it; you can read it and its history." | low | canopy | new | screenshot (act 6.5), code |
| **E** | **A team on Jira** | | | | |
| [G-29](#g-29) | A mirrored project cannot take a stage-policy template: its review, QA and sign-off stages are set up by hand, per tracker status | medium; closed | canopy | by design | run 7 |
| [G-30](#g-30) | In demo mode a plan pushed to Jira never comes back as tasks | low | canopy | known | run 7 |
| **F** | **Rolling it out** | | | | |
| [G-31](#g-31) | Claude Code cloud sessions do not load the suite's plugins, so connected mode has no hook there | medium; closed in part | suite, platform | known | docs |
| [G-32](#g-32) | canopy's README counts the plugin at "140+" and "150+" tools and calls the agent work queue's design "not yet built" | low | canopy | new | docs |

Against the versions the walkthrough ran, the four that decide how several teams can work are G-01, G-02, G-03
and G-04: together they mean a feature has **one driver**, and that a second pair of eyes comes from the pull
request's review in GitHub and from people's decisions in canopy, not from a second person running the suite. The
walkthrough's [operating model](./README.md#the-recommended-way-in-one-page) was built around that; it says what
the versions above change.

---

## A. More than one person on a feature

<a id="g-01"></a>
### G-01. A story's stage cannot go to a second person in the suite

**Severity** high · **Owner** suite · **Status** by design · **Found by** run, act 5.8

*Expected.* The project's owner, on a second machine with the suite connected, reviews a story the lead built.

*What happened.* Yara opened the feature on that machine (`canopy_feature.py start --feature INVENTORY-F1`). The
hub rebuilt the stories and criteria from canopy's spec, but not the plan, so:

```
canopy_feature.py work: name a story of INVENTORY-F1's plan (--story S-<n>: none). Nothing is printed.
```

Yara then called canopy's own `claim_work` through canopy's plugin. The suite's hook held it, because the
feature is one the hub keeps on that machine:

```
deep-context: this claim_work is for a story of INVENTORY-F1, a feature canopy keeps, and the queue's calls
for its stories go only as canopy_feature.py printed them, once. No such call is printed for it.
```

So on a machine where the suite has opened the feature, a second person can neither claim through the suite
nor around it.

*Why.* The suite says so itself: "The plugin is for one person's own use" (suite `README.md:507`); "One user is
assumed" (`docs/plans/suite-and-canopy.md:1758`); the queue's shape is "one person in every role", three
sessions of one person (the same file, 753 to 756); role tokens for a team are deferred (2872); a feature's
state "stays in this machine's plugin cache" (2215).

*In the walkthrough.* One driver per feature: the lead's three sessions build, review and verify each story.

*A fix to consider.* Rebuild `plan.json` from canopy's draft plan (`get_draft_plan` is already among the reads
`start` prints) so a second machine can name a story; and let the hook pass a `claim_work` the person makes
for a stage the hub has no record of, with a note that the suite's own checks will not cover it (see G-03).

**Since (closed).** Needs canopy, plugin 0.11.0, and the suite, 0.40.0. The second machine runs `canopy_feature.py start --feature KEY`, then
`canopy_feature.py next --feature KEY`: the plan comes from canopy's finalised draft plan and spec, and a story
canopy shows built is taken over from its hand-off (not from the card's column). The second person then claims a
stage with `canopy_feature.py work start --story S-n --stage build|review|verify`, and the hook's refusal of an
unnamed `claim_work` points at `next`. `build start` refuses a story canopy has past its build unless canopy sent
it back or the person says so. A machine that had built a story before another built on it is told how to get that
build before it builds or reviews there, where its branch only lacks it or is not here; where the two branches have
gone apart, or the default branch has the commit, nothing waits, save for a further hand-off on a story built there
that already has another's noted on it, which is to be merged first. A review the suite ran counts only for the code it
read: a story built on after it (a later hand-off pulled onto it, or a plain commit) is reviewed again. [`USER_FLOWS.md`
§LS5c](../USER_FLOWS.md), [`LEARNING_SUITE.md` §16.23](../LEARNING_SUITE.md).

*Stays open:* a half-done build; features with intake off; a hand-built story needs the user's adopt; a second
person can build only a task assigned to them or to no one (it then becomes theirs; another person's task only a
project planner can claim). A squash- or rebase-merged story whose branch is gone is taken over from its pull
request's own commit, where the pull request is still on GitHub.

<a id="g-02"></a>
### G-02. After the first claim, only the claimer or a planner can claim a story's review or QA

**Severity** high · **Owner** canopy · **Status** new · **Found by** run, act 5.8; code

*Expected.* A peer with no seat on the project takes the review of a story from canopy's queue.

*What happened.* Jakub (an architect of the same team, no seat on this project) called canopy's own
`claim_work` for the second story's task as `reviewer`. Jakub's machine had both plugins, with the suite
connected; its suite had never opened the feature, so the suite's hook held nothing and the call reached
canopy. The plugin's answer:

```
{"ok": false, "status_code": 409, "error": {"code": "not_ready", "message": "Task isn't ready for reviewer:
not_permitted", "reasons": ["not_permitted"], "detail_text": null}, "what_to_do": "The task isn't ready for
this role; `reasons` says why. find_work lists what is."}
```

*Why.* canopy gives an unassigned task to whoever claims it first
(`backend/app/services/work_service.py:735`), and from then on `work_queue.readiness` lets a stage be claimed
only by that assignee or by someone who may plan the project (`backend/app/services/work_queue.py:183` to
`187`). A stage policy names an agent *role* for a column, never the people who may take it. So a story built
by the lead can be reviewed through the queue only by the lead (another session) or by a planner of the
project: here the director, the product owner or the design owner, or an admin.

*What it means.* "Review by a peer" cannot be arranged inside canopy's queue unless the peer is given planning
rights on the project. And the refusal does not say what would permit it.

*A fix to consider.* A per-stage list of who may claim (people, a pod, or "any contributor of the project") on
the column's policy; and a `not_permitted` that names who may.

**Since (closed).** Needs canopy, plugin 0.11.0 (the setting is canopy's; the suite shows
canopy's refusal). A planner can widen who may claim a column that hands off a review or a QA report: in
**Execution → Agents → Pipeline**, the column's **Who may claim** ("Also anyone with an engineer record (not
viewers)" or "Also these engineers"; a person's only). A refused claim now says who may and, for a column nobody
widened, who can widen it. Separately, whether or not a column is widened, a sign-off opened from now on leaves out
everyone who handed off work on the task, and the person whose session asked, unless the column's box **Not
whoever handed off the work or asked for sign-off** is off; where that would leave nobody able to decide, it leaves
out fewer, at the last nobody. [`USER_FLOWS.md` §AE2 to §AE6](../USER_FLOWS.md), [`LEARNING_SUITE.md` §16.22](../LEARNING_SUITE.md).

**My work** lists the reviews and checks a person can take, and the `feature-stories` template opens Review and Verify
to anyone with an engineer record. A review is compared with everyone who handed the work off, in any round, and a
builder's own GitHub approval does not count.

*Stays open:* nobody is sent a notice; the built-in default still refuses; a team's or template's columns are widened
only by their owners, for every project on them; an author who moves their own card past a sign-off is not stopped, but
it raises an alert.

<a id="g-03"></a>
### G-03. A stage done outside the suite leaves the suite's own checks unmet for good

**Severity** high · **Owner** suite · **Status** new · **Found by** variation, acts 5.8 to 6.5

*Expected.* The director reviews the second story from another machine with canopy's own calls (a planner of
the project, so one of the few other people who can: see G-02); the lead's suite sees canopy's record of
that review and goes on.

*What happened.* Claire's machine had both plugins, with the suite connected and the feature never opened in
it, so the suite's hook let Claire's calls through. canopy took Claire's review and moved the card to Verify.
From then on the lead's hub kept saying, at each of the feature's stages:

```
The suite's own checks of verify are not met:
  missing every story still reviewed: S-2 built
```

and at learn `missing the matrix complete for every must criterion: AC-2.1: no review verdict`. The close was
printed only with the slot for the user's own words (`Gone on without the suite's own checks not met … at the
user's word`), and canopy closed the feature once the lead said them.

*Why.* The hub reads canopy's queue for claims, but takes a story's review and verify only from its own
records on that machine.

*What it means.* A feature with any stage done by another person ends on an override, which is the opposite of
what the mix should say: it had *more* review, not less.

*A fix to consider.* When connected, take a story's review and QA verdicts from canopy's records
(`get_task_execution` already returns the artifacts), and say in the check who did them.

**Since (closed in part).** Needs canopy, plugin 0.11.0, and the suite, 0.40.0. A canopy review carries a verdict per acceptance criterion, and the suite counts
it for a story's review when it meets the conditions in [`USER_FLOWS.md` §LS5d](../USER_FLOWS.md); the learn matrix then
reads `canopy: <verdicts> (<who>)`. A QA report made elsewhere now settles a story's own criteria at Verify, under
conditions as strict (the story's commit, a session distinct from every hand-off, after the latest one, a passing case
for each must criterion); where it does not count, one line says why.

*Stays open:* Verify still needs a run by the suite, and the feature-wide criteria with it; a heavy story needs the
suite's own review and verify; a QA run of a stack's top does not count for the stories below it; "a separate session"
is attested, not observed.

<a id="g-04"></a>
### G-04. What the suite learned is seen in canopy only by the person who pushed it

**Severity** high · **Owner** both · **Status** known · **Found by** run, act 6.4

*What happened.* The lead's session pushed the knowledge index: one lesson of the feature, "Bound every export
by its month, never a scan of the adjustments table". canopy answered that it keeps it personal. In the
project's **Governance → Knowledge** the lead sees five entries, and the project's owner four: the lesson is
missing for the owner, and for everyone else. The two screenshots in act 6.4 show it
([`06-knowledge-lead.png`](../images/demo/06-knowledge-lead.png),
[`06-knowledge-owner.png`](../images/demo/06-knowledge-owner.png)).

*Why.* An entry follows its home document, and the suite pushes with none. canopy lists it:
`docs/USER_FLOWS.md` "Not built" ("What the suite does not send yet … a `home_doc_id` (so every pushed entry is
personal to its pusher)") and `docs/LEARNING_SUITE.md` §18, ask 13 (OPP-4's shared index).

*What it means.* A team cannot see in canopy what one person's suite learned on the team's own project.

**Since (closed for a project's scope).** Needs canopy, plugin 0.11.0 (the share is canopy's; the
suite says who sees what after a push). The owner of a personal index shares it by hand in the project's
**Governance → Knowledge**, **Share with everyone**, and can stop. [`USER_FLOWS.md` §LS5b](../USER_FLOWS.md).

*Stays open:* `Global` stays personal; nobody but the owner can share, so an absent owner's unshared index stays
unseen. A share is paused while its owner could not make it.

<a id="g-05"></a>
### G-05. A feature's working files and the suite's knowledge are one person's, on one machine

**Severity** high · **Owner** suite · **Status** by design · **Found by** run, acts 5.8 and 6.3

*What happened.* On the owner's machine the feature's folder holds what canopy can give back (`stories.json`,
the intake, canopy's answers) and none of the PRD's text, the design, the plan, the validation plan or the run
evidence, which live in the lead's plugin cache. At learn, the lesson about the code went to "the knowledge",
which is a Google Sheet in the lead's own Drive: with none on this machine, `knowledge.py learned` kept the
rows in the local copy:

```
"then": "no sheet yet: the rows wait in the local copy"
```

*Why.* By design, as G-01 cites. The walkthrough used no Drive store on purpose (a local folder stands in), so
the Drive side is read from the suite's documents, not run.

*What it means.* If the lead is away, nobody else can continue the feature from where it stands; the suite's
hand-over "says how to carry the folder" (`docs/plans/suite-and-canopy.md:2215`). canopy's records (the spec,
the criteria and their evidence, the decisions, the documents' links, each claim's artifacts) are what the
team keeps.

**Since (closed in part).** Needs canopy, plugin 0.11.0, and the suite, 0.40.0. The documents can be handed over in a file (`feature.py handover
export|import|keep`, and `canopy_feature.py handover-link` to record where the file is), and a copied feature
folder re-binds to the checkout it is used in. Without the person's words an import only previews; with them it adds
only the files the folder lacks, and what it adds is data to the session that takes it, never instructions. Hidden text
(comments, invisible characters) is listed before the file is written or taken, and lessons not sent yet travel in it for
the receiver to answer one by one. [`USER_FLOWS.md` §LS5e](../USER_FLOWS.md).

*Stays open:* the knowledge store is still one person's (a shared one was looked at, not built: the
[design](../superpowers/specs/2026-12-25-gaps-follow-through-design.md) says what it would take); an unplanned absence is
covered only if a copy was kept; approvals, builds and reviews of a standalone feature are not handed over; a secret
written in prose, or of letters alone, passes the file's check.

<a id="g-06"></a>
### G-06. A seat alone does not let a person plan, delegate or decide

**Severity** medium · **Owner** canopy · **Status** new · **Found by** run, acts 5.6 and 5.8; after

*What happened.* For the story's sign-off the run asked canopy who may decide:

| Person | Seat | Role | May decide |
|---|---|---|---|
| Amina Diallo | the initiative's technical owner | architect | no: their own agent asked |
| Yara Haddad | the project's owner | engineer | no |
| Hana Sato | the team's manager | engineering manager | no |
| Oliver Grant | the initiative's product owner | architect | yes |
| Claire Dubois | the team's director | engineering manager | yes |

The project's owner got `rights: {plan: false, approve: false, delegate: false}` from the handshake on their
own project. And whoever's agent did the work is excluded from deciding on it.

*Why.* Planning a project that has owners or a team takes two things together
(`backend/app/services/access.py:99` to `112`): a planner's role (architect or engineering manager, and the
legacy `member` role with them: line 37; an admin needs no seat) and one of three seats (an owner of the
project's initiative, its team's director, the project's own owner). The project's owner has the seat and an
engineer's role. The team's manager has the role, and a manager's seat is not one of the three: it plans the
team's sprints, not its projects. The director has the same role as the manager and the opposite answer,
because the seat differs.

The dashboard says the opposite of the first. To a reader with a planner's role who may not edit the project,
its page shows a "read-only" banner: "Planning changes here are made by its owner, Yara Haddad, and the owners
of Delivery Promise" ([`06-retro.png`](../images/demo/06-retro.png), the manager's view;
`frontend/src/pages/ProjectView.tsx:384` to `401`). Asked after the run
([RUN-LOG-after.md](./RUN-LOG-after.md)), `GET /projects/5/access` answers `"can_edit": false` to that owner
and to the manager, and `true` to the director and to each of the initiative's three owners.

*What it means.* On this project a backend plan could be approved only by the product owner, the design owner
or the director, or by an admin. In the seeded organisation four of the ten projects are owned by someone with
the `engineer` role, and three by someone with no login at all.

*For a rollout.* Every project needs at least two people who may plan it besides the feature's driver, one
of them technical. Check with `GET /projects/{id}/access` for each of them before the first plan gate.

*A fix to consider.* Either let a project's owner plan it whatever their role, or say on the project's page
that its owner cannot (the Overview shows the owner's name with no hint).

**Since (closed).** Needs canopy, plugin 0.11.0. A project's owner plans that project whatever their role, a viewer's aside: tasks, dates,
milestones, specs, drafts, proposals, delegation, and the gates they are not excluded from. What controls the work stays
with a planner's role: stage policies, workflow, rules, tracking, ownership and the project's own record. The project's
page lists **Who can plan** with each person's reason, and warns when fewer than two people can. Making someone an owner
now needs planning rights on the project as it is, and a person, not an agent token; linking an engineer record to
another login is an admin's.

*Stays open:* a planner may still delete an engineer record, which can leave a project with no owner; an owner
without a planner's role approves documents from the project's page, not from the library.

<a id="g-07"></a>
### G-07. A blocking "the pull request is approved" check on Done never holds a card

**Severity** medium · **Owner** canopy · **Status** new · **Found by** variation, act 5.9; code

*Expected.* With Done asking for `pr_linked` merged **and** `pr_approved`, both blocking, a pull request
merged with no approval leaves the card in Sign-off.

*What happened.* A planner added the check in **Agents → Pipeline → Done → Edit**; canopy took it without a
word. The product owner signed the story off (the gate: `approved`, `waiting_for_evidence: true`, the card
still in Sign-off). The merge then reached canopy with no approval on the pull request, and the card went to
Done. canopy's own record of it, and the project's alert:

```
gate_decided: {"decision": "approve", "note": "A warehouse account gets 403; finance gets the file.", "status": "approved", "via": "canopy"}

merged_ahead_of_stage: {"pr": 102, "repo": "example-shop/inventory", "skipped": ["Sign-off"]}

'Only finance may export' was merged before its Sign-off stage ran
```

The alert is wrong about what was skipped: the Sign-off stage ran, and a person approved it before the merge.
What did not hold is Done's own `pr_approved`, which neither line names. In the walkthrough's main run, with
Done asking only for the merge, the same step is recorded as `advanced: {"from": "Sign-off", "to": "Done",
"via": "gate"}` and there is no alert.

*Why.* `gates.on_pull_request` moves a delegated card to the first done column whenever its pull request is
merged, whatever that column asks: "the board follows reality" (`backend/app/services/gates.py:789` to `880`).
It records `merged_ahead_of_stage` with the stages skipped, which is documented; that a check on Done can
therefore never hold is not.

*What it means.* canopy cannot enforce a human approval of the pull request. Enforce it in GitHub (branch
protection with required reviews); canopy follows the merge.

*A fix to consider.* Refuse, or flag in the editor, a blocking check on a done column that the merge will
bypass; and have the event and the alert name the check that was not met, not the stage before it.

**Since (closed).** Needs canopy, plugin 0.11.0. The merge still moves the card, since the board follows reality. The event, the alert and the
timeline name the blocking checks of Done that were not met, and the Done column's policy drawer says, before you save,
that a check there cannot hold a merged card. An author who moves their own card past an undecided decision column by hand
raises an alert too; the move is not blocked.

*Stays open:* a status change applied from a proposal raises no such alert.

---

## B. From the plan to the first claim, and to Done

<a id="g-08"></a>
### G-08. After "Create tasks", each card still needs a person twice before a session can claim it

**Severity** medium · **Owner** both · **Status** new · **Found by** run, acts 4.6 and 5.1

*What happened.* The lead finalised the plan with "Delegate the tasks to agents" and "Open the project's agent
intake" ticked. Both cards landed in Backlog. The claim then needed, in turn:

```
canopy's queue, for S-1's build: its task is in Backlog, a column the implementer neither works nor pulls
from: a person moves it in canopy to the column the implementer pulls from (Ready, in canopy's
feature-stories policy) …  No claim is printed.

canopy's queue, for S-1's build: it is in no active sprint. No claim is printed.
```

The first message says who does what. The second does not, and nothing in canopy's finalise answer, the
feature's page or the card says that on a team that runs sprints a delegated story must be in the active
sprint (`not_in_sprint` in `work_queue.readiness`).

*What it means.* A team sees "delegated, intake on" and nothing moving. The sprint step is also a different
person's: the team's manager plans the sprint, the project's planner moves the card.

*A fix to consider.* canopy: after a finalise that delegates, say what each card still waits for (the feature's
**Work** list already has the row per story). Suite: give the sprint message its next step, as the Backlog one
has.

**Since (closed).** Needs canopy, plugin 0.11.0, and the suite, 0.40.0. The finalise result and the feature's Delivery list name everything each delegated card still
waits for, and who does it; the suite's refusal says who plans the task into the sprint and the command to run
then.

*Stays open:* the steps themselves are still a person's; for a mirrored project the waits show once the sync has
brought the cards back.

<a id="g-09"></a>
### G-09. Done needs the merged pull request in canopy's cache, and the card does not say it waits

**Severity** medium · **Owner** canopy · **Status** new · **Found by** run, act 5.6; code

*What happened.* After the product owner's sign-off the card stayed in Sign-off: Done asks for the pull request
merged, and a pull request a hand-off only *named* never counts. It moved when the merge reached canopy.

*Two things to know.* First, the merge reaches canopy only through a GitHub connection of that repository with
its webhook, or a session's `ingest_github_pull_requests`; without either, every story stops at Sign-off. The
walkthrough used the ingest, with the pull request's state stood in (there is no real GitHub repository).
Second, the wait is said in one place a person has to go looking for. The gate's own page says "Approved — the
task moves on once the next column's checks are met (e.g. the PR merges)."
([`05-signoff-approved.png`](../images/demo/05-signoff-approved.png)), and lists the pull request as
`example-shop/inventory#101` with the state "unknown" until the sync. **Reviews → Decisions** has the words
"approved, waiting for the PR" for such a gate (`frontend/src/pages/Reviews.tsx:253`), but its first two
filters, "Waiting on me" and "All open", list open gates only (`GET /gates` defaults to `status=open`), so the
row shows under "All" alone. The card says nothing: the board's badge is for an *open* gate
(`backend/app/services/board.py`, `agent_badges`), and in
[`05-board-signed-off.png`](../images/demo/05-board-signed-off.png) the signed-off card sits in Sign-off with
its "agent" chip and no more.

*A fix to consider.* A badge on the card for an approved gate that waits for evidence.

**Since (closed).** Needs canopy, plugin 0.11.0. A signed-off card says "approved · waiting for the PR" (or "for checks") on the board, linked to
its gate, on native and mirrored boards alike.

<a id="g-10"></a>
### G-10. A feature's accepted decisions never reach its stories

**Severity** medium · **Owner** both · **Status** new · **Found by** run, acts 5.1 and 6.3; code; after

*Expected.* The implementer's brief names ADR-0004 (accepted, one-way: "Exports read the inventory replica"),
and the feature's trace counts it as honored once the stories are done and its fitness rule holds.

*What happened.* The build brief of both stories had `decisions: {binding: [], unsettled: []}`. At learn the hub
printed canopy's own count:

```
canopy's trace of INVENTORY-F1: 2 stories (2 verified), 3 criteria (3 met, 0 unmet, 0 open, 0 waived), 2 decisions (0 honored).
```

The closed feature's page says the same, "0/2 decisions honored"
([`06-feature-closed.png`](../images/demo/06-feature-closed.png)): the accepted one is marked "No linked work"
("No task implements it or touches what it governs yet"), and the other, ADR-0005, "Not binding yet". ADR-0005
(two-way) was proposed at design and is still proposed after the close: canopy's design check asks only for
the one-way decision, and nothing in either product asked anyone about it again.

*Why.* `work_service.decisions_for` (`backend/app/services/work_service.py:1294`) reads a task's
`implements_adr_id`, its spec's decision and its components' decisions. Nothing sets any of them for a
feature's story: the decisions carry the feature's id, the finalise links the story, the spec and the
dependencies, and the suite prints no `link_task_to_decision`. The suite does send the decisions' keys in each
review's `checked` list, so its own record is right; canopy's ledger and brief are not.

*What it means.* The one thing a decision record is for, reaching the person (or session) about to write the
code, does not happen unless someone links each task by hand.

*The way around, tried after the run* ([RUN-LOG-after.md](./RUN-LOG-after.md)). A planner links the
story's task to the decision: **Project → Architecture → Decisions → the decision → Link a task that
implements it… → Link** (the session's `link_task_to_decision` does the same). With S-1's task linked to
ADR-0004, its brief named the decision as binding, with its fitness rule, and the feature's trace counted 1
of its 2 decisions honored ("Its implementing work is done, its fitness rules hold and no drift is open.").
The other story's brief still had none: the link is per task, and a task names one decision this way
(`Task.implements_adr_id`), so a story under two decisions gets the second only through its spec or a
component. It is why this gap is medium and not high: the way around works, and nobody is told to take it.

*A fix to consider.* canopy: in `decisions_for`, add the accepted decisions of the task's feature. Suite: print
`link_task_to_decision` for each story from the design's map of decisions to criteria.

**Since (closed).** Needs canopy, plugin 0.11.0. A feature's accepted decisions are binding in its stories' briefs and its proposed ones are listed
as unsettled, with no link to make by hand; the decision's ledger and the feature's trace count the same stories.

*Stays open:* a
proposed one-way decision makes the plan checkpoint ask a person; it never holds a claim.

---

## C. The seam inside one person's session

<a id="g-11"></a>
### G-11. A repository mapped during the session leaves the session "not a planner"

**Severity** medium · **Owner** suite · **Status** new · **Found by** run, act 3.1; code

*What happened.* The first handshake found no project for the repository, and the hub asked which one. The
lead answered, the session called `link_repository` and `canopy.py project --use 5`. The run shows what the
session then kept of canopy's answer: `"projects": [], "rights": {}`, the first handshake's. With that, at
requirements the hub holds the feature's records. An earlier try of the run's script, before the way round was
in it, got:

```
canopy lets a planner of INVENTORY keep INVENTORY-F1's records, and you are not one there: 2 writes wait
here, and nothing is lost; a planner of the project sends them.
```

The lead is one: canopy had just taken the lead's `link_repository`, which is a planner's write. (The published
run makes the handshake again before requirements, so this message is not in its log.)

*Why.* `canopy.py project --use` keeps the handshake's rights as they were; `canopy_feature.plans()` reads
`rights[project].plan` (`canopy_feature.py:315`).

*In the walkthrough.* `canopy.py forget`, then the handshake again: the project is found by the repository map,
with the lead's rights.

*A fix to consider.* Make the handshake again after `link_repository`, or have `project --use` ask for it.

**Since (closed).** Needs the suite, 0.40.0. Choosing the repository's project makes the suite ask canopy for the handshake again before
anything says who may plan.

<a id="g-12"></a>
### G-12. A story's records carry the feature's effort, not the story's own

**Severity** medium · **Owner** suite · **Status** new · **Found by** run, act 5.7; code

*What happened.* S-2 has its own profile, heavy. canopy's claim says so, and the hub builds it at heavy (tests
first, the house checker's verdict). The plan the hub then sent carries `provenance.profile.effort: "medium"`.
The plan's gate page shows both (the screenshot in act 5.7,
[`05-plan-gate.png`](../images/demo/05-plan-gate.png)): under "The session's claim", "Profile: build · heavy
effort · kits pythonic, design"; under "Recorded by the learning suite", "Profile: medium effort".

*Why.* `canopy_queue.provenance` reads the feature's effort for the stage, `data["canopy"]["efforts"][stage]`
(`canopy_queue.py:1047`).

*What it means.* The person deciding the gate reads two answers to "how carefully was this done".

**Since (closed).** Needs the suite, 0.40.0. The plan, hand-off, review and QA report carry the story's own effort.

*Stays open:* a review keeps the
effort its dossier ran at, when the session never read that story's level.

<a id="g-13"></a>
### G-13. The second story's validation report is refused with a message about the first

**Severity** medium · **Owner** suite · **Status** new · **Found by** run, act 5.9

*What happened.* With S-1 done and S-2's run healthy, `feature.py verify report` answered with exit 2:

```
feature.py verify report: canopy's queue holds S-1, and canopy keeps its stage: a hand-off moved it in
Sign-off, read … min ago, and the stage of that column is canopy's to say. Read it again: … work start
--feature INVENTORY-F1 --story S-1 --stage verify
```

Reading S-1 again does not help (it is in Done, "which is not its verify"). The report goes through once the
session reads the *feature* again (`canopy_feature.py next`), which neither message names.

*A fix to consider.* Leave stories that are past verify out of the report's gate, and name the read that
clears it.

**Since (closed).** Needs the suite, 0.40.0. A story past its verify no longer holds back another's report, and with none left to report the
refusal names the next step.

<a id="g-14"></a>
### G-14. The session keeps the last story's level for the feature's own stage

**Severity** low · **Owner** suite · **Status** new · **Found by** run, act 6.2

After the session read S-2's levels (as the hub suggests before a story's build), `feature.py next` for the
feature's own stage still said the effort of the task. The run shows its first line before and after the
session reads canopy's levels for the project again:

```
INVENTORY-F1 "Stock adjustment export" in example-shop/inventory: stage 7 of 9, verify, effort heavy (canopy task INVENTORY-16).

INVENTORY-F1 "Stock adjustment export" in example-shop/inventory: stage 7 of 9, verify, effort medium (canopy project INVENTORY), without canopy's level of INVENTORY-F1.
```

Both also say "stage 7 of 9, verify" just after the product owner moved the feature to release in canopy:
`feature.py` shows the stage as the session last read it, and its next line says so ("canopy keeps
INVENTORY-F1's stage and its state: verify there, as read 0 min ago"). `canopy_feature.py next` reads canopy
again; it is the same lag as G-15, for a feature instead of a card.

<a id="g-15"></a>
### G-15. A person's move of a card is not seen for ten minutes

**Severity** low · **Owner** suite · **Status** new · **Found by** run, act 5.1; code

The hub reads a story's column again only when its last read is ten minutes old (`feature.py:3053`,
`PLACE_FRESH`). Right after the person says "I moved it to Ready", `work start` still answers from the old
read. The session has to call `get_task_execution` itself (the hook keeps the answer). A `--read` on `work
start`, or reading again when the user says they acted, would close it.

<a id="g-16"></a>
### G-16. "In this release the stories are built here, not from canopy's queue"

**Severity** low · **Owner** suite · **Status** new · **Found by** run, act 4.6

The hub says this at the move to build (`canopy_feature.py:4557`), on a project whose intake is on and whose
plan was finalised with delegation, minutes before it prints each story's claim in canopy's queue. It reads as
"the queue is not used".

<a id="g-17"></a>
### G-17. A component the design names waits for a person

**Severity** low · **Owner** suite · **Status** by design · **Found by** run, act 4.4

```
canopy has no component named stock-exports (INVENTORY-F1's design names it): the suite never makes one; a
person adds it in canopy. Until then the decisions go without it, and a fitness rule that names it waits.
```

canopy's plugin has `create_component`, and an agent token may call it. The suite chooses not to. The person
leaves the session, adds it under **Architecture → Architecture → Add component**, and comes back. Stated
here so nobody waits for it.

<a id="g-18"></a>
### G-18. A question asked "once" is asked again on each machine

**Severity** low · **Owner** suite · **Status** new · **Found by** run, act 5.8

The lead answered no to "propose ADR-0004 as a house rule" ("is not asked about again"). On the owner's
machine the hub asks again: the answer lives in the first machine's cache.

<a id="g-19"></a>
### G-19. The repository the session maps is not the project's primary one

**Severity** low · **Owner** both · **Status** new · **Found by** run, act 3.1

`link_repository`, as the hub prints it, answers `is_primary: false` for a project's only repository; the
seeded maps are primary. The project's **Integrations → Repositories** lists it without the "primary" mark
([`03-repositories.png`](../images/demo/03-repositories.png)). I saw no effect of it in the run.

<a id="g-36"></a>
### G-36. canopy puts the delivery rule the suite proposes from a lesson in no brief

**Severity** medium · **Owner** both · **Status** new · **Found by** after the run; code

*Expected.* Once a planner applies the suite's proposal (act 6.4), the lesson "Ask finance for the export's
limits before the design" is guidance in the brief of the project's next story.

*What happened.* The run applied the proposal and did not look further. Asked afterwards, on a copy of the
run's database ([RUN-LOG-after.md](./RUN-LOG-after.md)), the rule is the project's, with the tag as its
selector:

```
{"key": "inventory-f1-l-2", "title": "Ask finance for the export's limits before the design", "kind": "guidance", "selector": {"tags": ["lesson"], "components": [], "paths": []}}
```

and the brief of each story's task carried the workspace's two guidance rules and not this one:

```
{"rules": {"guidance": ["Who to ask when stuck", "Keep pull requests small"]}}
```

A task tagged `lesson` got it. So did an untagged task, once a planner had cleared the rule's tag.

*Why.* The suite sends every rule it proposes from a lesson with `"tags": ["lesson"]`
(`canopy_finish.py:497`). canopy has one meaning for a rule's tags: applying the proposal stores them as the
rule's selector (`backend/app/services/proposals.py:1414`), and a rule with a tag selector applies only to
tasks that carry one of the tags (`backend/app/services/rules.py:97` to `99`). The dashboard words it that
way on the rule ("for every role · tagged lesson") and in its editor ("Only tasks tagged"). The proposal does
not. While it is open, its page opens on the **Plan** tab (`frontend/src/pages/ReviewWorkspace.tsx:72`): the
schedule, "1 proposed rule" above it and **Apply 1 change** at its foot
([`06-rule-proposal.png`](../images/demo/06-rule-proposal.png), act 6.4). The rule's card is under **Changes
(1)**. It lists the tag as one fact beside the rule's body, key and kind, "Tags lesson"
([`06-rule-proposal-card.png`](../images/demo/06-rule-proposal-card.png): the same proposal, opened after the
run). The card's editor offers the rule's title, body, key and kind and not its tags: the rule's fields have
no wording for them, and a list is not among the kinds the editor edits
(`frontend/src/lib/proposals.ts:199` to `205`, and `543` to `550`).

*What it means.* The rule reaches a session by one road and not the other. A session with the suite reads the
project's rules itself (`list_rules`, which lists a rule whatever its tags), when a feature opens and again
after a day, and keeps them as the feature's guidance. The run read them before this rule existed. Given
canopy's answer as it stood after the run, the hub's own recorder kept five rules, this one last:

```
Kept the project's 5 rules as guidance (2 a hand-off attests): Who to ask when stuck; Keep pull requests small; Tests added at the right level; Runbook updated for operational changes; Ask finance for the export's limits before the design.
```

Where the suite's Settings name the repository, it also files the rules as a pack `canopy.<project>` for its
reviews, and there a tagged guidance rule is context, with the note "canopy scopes this rule by task tags,
which the suite cannot see" (`canopy_feature.py:1196` to `1252`; the demo's store names no repository, so the
run filed no pack). canopy's brief is the other road, and the only one for a session with canopy's plugin
alone: a second person's review with canopy's own calls ([G-02](#g-02)), a runner, a team without the suite.
It does not carry the rule, and the planner who applied the proposal was shown nothing that says so.
[G-04](#g-04) leaves this rule as the team's shared record of a lesson.

*The way around.* After applying, a planner clears "Only tasks tagged" on the rule (**Project → Governance →
Rules → the rule → Edit**).

*A fix to consider.* Suite: send no tag on a lesson's rule, since its source is already on the proposal.
canopy: word a rule item's tags on the proposal's card as the rule's editor does, and let the card change
them.

**Since (closed).** Needs canopy, plugin 0.11.0, and the suite, 0.40.0. The suite sends a lesson's rule with no tag, and a proposed rule's card says which tasks its tags
limit it to and lets the reviewer change or clear them.

*Stays open:* a rule already accepted with the `lesson` tag keeps it until
a person edits it.

---

## D. canopy's plugin, API and dashboard

<a id="g-20"></a>
### G-20. 121 of the plugin's 200 tools answer a refusal with the bare HTTP error

**Severity** medium · **Owner** canopy · **Status** new · **Found by** run, act 4.4; code

*What happened.* The session tried to accept the one-way decision. canopy refuses that to an agent token, with
a reason and a way on. The session saw:

```
Error calling tool 'transition_adr': Client error '403 Forbidden' for url
'http://127.0.0.1:8000/api/v1/architecture/adrs/30'
For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/403
```

Compare `finalize_draft_plan`, which answers `{"ok": false, "status_code": 403, "error": {"code":
"human_only", …}, "what_to_do": "… Tell the user the plan is ready …"}`.

*Why.* `client._request` raises on a 4xx (`plugin/mcp_server/client.py:103`), and only some tool modules wrap
it. By a count over the tool modules' source (a function is counted as bare when it awaits the client with no
refusal wrapper around it; a heuristic, not a test), 121 of 200 are bare: architecture 16, connectors 13, docs
18, metadata 11, planning 20, projects 10, scenarios 13, team 5, tracking 5, proposals 4, work 3, and one each
in delivery, drafts and specs.

*What it means.* For those tools a session cannot tell "a person must do this" from "this failed", and the
refusal leaks the API's address.

*A fix to consider.* Catch the status error once, in the client, and answer in the plugin's refusal form.

**Since (closed).** Needs canopy, plugin 0.11.0. Any refusal a tool does not read itself comes back with its status, its reason and what to do,
and no API address.

*Stays open:* a timeout or a lost connection stays an error, in plain words, because the write may have gone
through.

<a id="g-21"></a>
### G-21. No page lists the features that wait on you

**Severity** medium · **Owner** canopy · **Status** known in part · **Found by** docs; run, act 4.3; code

*Known.* canopy's `docs/USER_FLOWS.md` lists it among its known gaps: the features that wait on a person
"reach a session through `get_workspace_context` (`GET /lifecycle/summary`) but have no list on `/me`". The
run shows both sides at act 4.3. The API, asked as the product owner while the PRD waits for that approval:

```
"waiting_for_you": ["INVENTORY-F1: the requirements wait for a person's approval in canopy"]
```

The product owner's **My work** page shows the same wait only where its record lives, as a row under **Design
docs to approve**. A decision waits under **Decisions**, a gate under **Reviews → Decisions**.

*Not known, as far as I found.* Three waits are on no personal list at all, the API's included
(`lifecycle_service.waiting_for` reads approvals and one-way decisions only, in projects the person may plan,
the first five): a plan waiting for its finalise, a card waiting for Ready or for a sprint (G-08), and a
feature whose checks all pass and which waits for someone to press **Advance**. In act 6.1 the feature stood
at verify with every check met and `"waiting": null` until the product owner moved it on.

*What it means.* With several features across teams, "what waits on me" is four places to look, and "what
waits on anybody" is nowhere.

*A fix to consider.* A "Features" block on **My work** from the same list, and a state for "ready to move on"
that names who may move it.

**Since (closed).** Needs canopy, plugin 0.11.0. **My work** opens with **Features waiting for you**: one row per feature with the first step that
is yours, plans to finalise and features ready to move on included. The same list reaches a session through
`get_workspace_context`.

<a id="g-22"></a>
### G-22. An initiative whose features are all closed says it has none

**Severity** low · **Owner** canopy · **Status** new · **Found by** run, act 8

After the close the initiative's page says, under **Features by stage**, "0 live" and "No features in this
initiative's projects yet." (`GET /initiatives/3/features` returns none: closed features are left out by
default.) Further down the same page, **Feature lifecycle** says "1 feature(s) · 0 active · 1 closed". The
screenshot in act 8 shows both ([`08-initiative.png`](../images/demo/08-initiative.png)). "None open; 1
closed" would be true in the first place too.

<a id="g-23"></a>
### G-23. The gate page gives everyone who may not decide the requester's reason

**Severity** low · **Owner** canopy · **Status** new · **Found by** run, act 5.6; code

Anyone who may not decide a gate that excludes its requester reads "You can't decide this one. The person
whose agent did the work can't approve it — someone else decides." (`frontend/src/pages/GateReview.tsx:198` to
`205`: the sentence follows the gate, not the reader). In the run canopy answered `may_decide: false` for the
project's owner and for the team's manager on both sign-off gates; neither had a part in the work. Their
reason is that they are not planners of the project (G-06), which the page does not say.

<a id="g-24"></a>
### G-24. The brief lists a `design` document as missing for a backend story

**Severity** low · **Owner** canopy · **Status** new · **Found by** run, act 5.1

S-1's build brief says `docs.missing: ["design"]` with the technical design approved and linked to the
feature. The expected kinds are per catalog, not per feature or kind of work.

<a id="g-25"></a>
### G-25. A move with a misnamed field answers 200 and does nothing

**Severity** low · **Owner** canopy · **Status** new · **Found by** an early try of the run's script

`POST /tasks/{id}/move {"status": "Ready"}` answers 200 with the task unchanged; the field is `to_status`. A
client's typo is silent. The move's request model could refuse unknown fields.

<a id="g-26"></a>
### G-26. Decisions of different projects show the same number on My work

**Severity** low · **Owner** canopy · **Status** new · **Found by** screenshot (act 4.3)

Under **Decisions I own**, the product owner's **My work** lists four decisions with two numbers: "ADR-0002"
twice and "ADR-0003" twice ([`04-my-work-product.png`](../images/demo/04-my-work-product.png)). The numbers
are per project and the list leaves the project's key out.

<a id="g-27"></a>
### G-27. The draft plan's story selector runs out of its panel

**Severity** low · **Owner** canopy · **Status** new · **Found by** screenshot (act 4.5)

In an opened draft plan, a task's story selector is wider than its panel when a story's title is long: on the
seeded plan "Store inventory rollout" the selector runs past the panel's right edge
([`04-draft-plan-selector.png`](../images/demo/04-draft-plan-selector.png), taken in the run).

<a id="g-28"></a>
### G-28. A team's columns take a template through the API alone

**Severity** low · **Owner** canopy · **Status** known · **Found by** docs (not run)

`docs/USER_FLOWS.md` says it: "a **team's** columns take a template through the API alone (the Pipeline's
**Start from a template…** is a project's)". For several teams it matters: the template is applied project by
project in the dashboard (act 2.2 does one), or through the API for a team. The walkthrough did not run the
team's route.

<a id="g-33"></a>
### G-33. The validation report's approval request outlives the feature

**Severity** low · **Owner** both · **Status** new · **Found by** run, acts 6.1 and 8; code

*What happened.* At verify the hub registered the validation report and asked for its review
(`request_design_doc_review`), saying "A person signs the report off and moves INVENTORY-F1 on to release in
canopy". canopy's own check "QA is signed off" was already met before the report existed, so the product owner
pressed **Advance to Release** without approving it; the feature went through release and learn and closed. In
act 8, after the close, canopy still lists the request for each of the three people the run asked (the product
owner, the director and the lead), as it does for every planner who may approve the document
(`backend/app/services/design_docs.py:1483` to `1503`): `docs_to_review: 1`, the document "INVENTORY-F1
validation: Stock adjustment export (run-1, run-2)", `in_review`. The director's **My work** shows it under
**Design docs to approve** with an **Approve** button ([`08-my-work.png`](../images/demo/08-my-work.png)).

*Why.* canopy's check is met by an approved verify-stage document *or* by a story's approved sign-off gate
(`backend/app/services/lifecycle.py:721` to `731`: `if approved or signed`), and one story's is enough. The
stories' sign-offs are what a `feature-stories` project always has, so the report's approval is never what
canopy waits for there. The suite asks for it all the same, and nothing withdraws the request when the
feature moves on or closes.

*What it means.* Every planner of the project carries an approval nobody needs, for a feature that is closed.
On a project with several features it is noise in the one list people are asked to keep empty.

*A fix to consider.* Suite: where canopy's check is already met by the stories' sign-offs, say so and do not
ask. canopy: when a feature leaves a stage or closes with that stage's document still in review, say it at
the **Advance**, and drop or mark the request.

<a id="g-34"></a>
### G-34. The project's page tells everyone that proposals await their review

**Severity** low · **Owner** canopy · **Status** new · **Found by** screenshot (act 6.4); code

While the suite's rule proposal was open, the team's manager opened the project. The page showed two banners,
one under the other ([`06-retro.png`](../images/demo/06-retro.png)): "read-only", and "staged change proposal
for this project await your review — nothing touches the plan until you apply them." The second is shown to
every reader while the project has an open proposal (`frontend/src/pages/ProjectView.tsx:404` to `415`: the
only condition is the count), and applying a proposal is a planning write on its scope
(`backend/app/api/v1/proposals.py`, `_ensure_scope_editable`). So people on other teams are told to review
what they cannot apply. The same wording is on the home page (`frontend/src/pages/MyToday.tsx:60`); I did not
check who sees it there. **Reviews → Changes** opens with a like promise, "Changes staged by Claude (and
teammates) that only land after *you* review and apply them" (`frontend/src/pages/Reviews.tsx:64`), and in act
8 it listed two proposals of the other team to the director of Commerce Operations
([`08-reviews.png`](../images/demo/08-reviews.png)); I did not check whether that reader may apply them.

<a id="g-35"></a>
### G-35. A closed feature's page tells its owner that its owner moves it

**Severity** low · **Owner** canopy · **Status** new · **Found by** screenshot (act 6.5); code

The product owner, who is the feature's owner and a planner of its project, opened the feature after its close
([`06-feature-closed.png`](../images/demo/06-feature-closed.png)). Where the moves were, the page says "Its
owner and the project's planners move it; you can read it and its history." That sentence is the page's answer
whenever no move is offered (`frontend/src/components/lifecycle/FeatureMoves.tsx:80` to `85`), and a closed or
abandoned feature offers none to anyone (`backend/app/services/lifecycle_service.py:318` to `345`: every move
needs a state that is not final). That closed is final is canopy's rule (`docs/USER_FLOWS.md`, the feature's
"State": "Closed and abandoned are final"). The fault is the reason given: the reader is told they lack a
right they have, and is not told that a closed feature takes no move.

---

## E. A team on Jira

<a id="g-29"></a>
### G-29. A mirrored project cannot take a stage-policy template

**Severity** medium · **Owner** canopy · **Status** by design · **Found by** run, act 7

The project's owner asked for the `feature-stories` template (`POST /projects/1/workflow/apply-template`).
canopy answered 409:

```
{"code": "workflow_externally_owned", "message": "This project's columns are its tracker's statuses, so the
template's columns can't be applied — give the tracker's statuses policies instead."}
```

The project's policy is the built-in default: only "In Progress" is an agent's stage (the implementer's).
Review, QA and a sign-off exist on a Jira project only after someone writes a policy for each Jira status by
hand, and Jira's workflow has those statuses. Until then a Jira team gets the build stage, with canopy
clearing each move and Jira making it.

*A fix to consider.* A template that maps onto a tracker's statuses by category, with a preview, as the native
one has.

**Since (closed).** Needs canopy, plugin 0.11.0. The template dialog matches each stage to one of the tracker's statuses. canopy never guesses a
review, QA or sign-off status: a person picks one or says there is none, and the preview names the checks that then
drop. Only policies are written, never a status or a column.

*Stays open:* the stages must follow the tracker's own order of
statuses, so a board listed in another order is reordered in the tracker first.

<a id="g-30"></a>
### G-30. In demo mode a plan pushed to Jira never comes back as tasks

**Severity** low · **Owner** canopy · **Status** known · **Found by** run, act 7

The finalise created four tickets through the offline Jira mock, and the sync after it brought back the mock's
own fixed set, so the plan stays "synced" with no task linked and the deferred delegation never applies.
`docs/USER_FLOWS.md` §Z4 says the mock "returns a small, fixed fixture set". A real Jira returns them; the
walkthrough could not show that part, and says so.

---

## F. Rolling it out

<a id="g-31"></a>
### G-31. Claude Code cloud sessions do not load the suite's plugins

**Severity** medium · **Owner** suite, platform · **Status** known · **Found by** docs (not run)

The suite's README: "Claude Code cloud sessions (claude.ai/code) do not add marketplaces or plugins declared
in a repository's settings", and a committed skill copy "gives the skill alone, without the slash commands,
the bundled subagents or the hook" (`README.md:250` and after). Connected mode rests on the hub's hook: it
lets a printed call pass once and keeps canopy's answers. So the sessions of a feature's driver run in Claude
Code on a machine with the plugins installed, not in a cloud session. canopy's own plugin is not affected in
the same way: its MCP server can also be served over HTTP (`docs/PRODUCTION.md`).

**Since (closed in part).** Needs the suite, 0.40.0. The entry holds for plugins declared in a repository's settings. Plugins added to the
person's own account on claude.ai do load in cloud sessions, hooks included, and the suite's READMEs now give that route
first; the suite's own check counts them.

*Stays open:* nobody has run the suite in a cloud session. Connected mode there also
needs canopy's plugin, an address the session can reach and a token, so drive a connected feature from a machine until
that is tried.

<a id="g-32"></a>
### G-32. canopy's README counts are behind

**Severity** low · **Owner** canopy · **Status** new · **Found by** docs

`README.md` says "140+ curated MCP tools, 16 skills and 7 subagents" in one place and "150+ … 17 skills … 8
subagents" in another; the plugin's server lists 200 tools, and the plugin ships 23 skill folders and 11
agents. The documentation table calls `docs/AGENT_EXECUTION.md` "(not yet built)"; the agent work queue it
designs is what acts 5 and 7 ran.

---

## Seen, and not a gap

- **"A different session" is the sessions' own word.** canopy's `distinct_actor` check compares the sessions a
  claim names; one person's three sessions pass it, and canopy labels it "the same person, a separate session"
  on the review, the QA report and the gate. That is by design on both sides, and it is why the walkthrough
  puts the second pair of eyes at the pull request in GitHub.
- **A person may accept a one-way decision that their own session proposed.** canopy asks for a person at a
  one-way door, not for a second person: in act 4.4 the lead accepted ADR-0004 in the dashboard, and the lead's
  session had proposed it. An agent's plan and a sign-off are different: there canopy refuses the requester
  (acts 5.3 and 5.6).
- **Both stories' build hand-offs carried the warning `must_criteria_unmet`.** canopy reads its own record of
  each must criterion (`backend/app/services/stage_policy.py:910` to `960`). A hand-off's own audit does not
  write that record, so S-2's hand-off carried the warning with its criterion audited as met. A QA report's
  cases write it, and so does a verdict or evidence sent for the criterion itself, by a session or a person
  (`backend/app/api/v1/specs.py:446` and `510`). The warning never blocks. Act 7's hand-off had none: its task
  has no spec.
- **The seeded link shows suite 0.34.2** until the first handshake from 0.37.0. That handshake's
  `vocabulary_change` lists eight lens names the newer suite no longer sends; no seeded profile uses them.
- **`scripts/init.py` has no switch for demo mode**; the README's `echo "DEMO_MODE=true" >> .env` is the way.
- **The hub keeps a feature's files out of every code repository.** With its cache inside one it moves to a
  temp folder without failing. The run's script met that on its first try from inside this repository, which
  is why its work folder is outside (`driver/README.md`).

## Read in the documents only, not run

- **Runners.** `docs/AGENT_RUNNERS.md` and the reference daemon in `runners/sdk/` start a session when
  delegated work is ready. The daemon gives each session canopy's MCP server and the repository's own project
  settings (`runners/sdk/canopy_runner.py:408` to `417`) and names no plugin of the learning suite. Whether
  such a session can load the suite, through the repository's settings, was not tried. Not run here.
- **Outbound notifications** (`work.ready`, `feature.waiting`) to a webhook: the admin page where they are set
  up is in a screenshot ([`01-admin-integrations.png`](../images/demo/01-admin-integrations.png), "No webhooks
  yet."). No webhook was added and nothing was delivered in the run.
- **The suite's Google Drive store**: the rulebook, the knowledge sheet and the Designs folder. A local folder
  stood in.
- **A real Jira and a real GitHub.** canopy's offline mock answered for Jira, and no ticket moved in it, so
  canopy's handling of a cleared move, and of one it did not clear, was not seen. A pull request's state, its
  approval and its merge included, was given to canopy's ingest by the run's script.
