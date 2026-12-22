# canopy with the learning suite: a walkthrough for several teams

This is a demo you can follow step by step. It takes canopy's demo organisation (a fictional online retailer:
two teams, ten projects) and shows the way of working I recommend today for canopy together with the learning
suite's plugins:

- one feature, from an idea to what was learned from it, on a team that runs sprints;
- a second team whose work lives in Jira;
- what managers and leadership read across all of it.

Every step was run against a live local canopy with the learning suite's real scripts and hooks, and each gap
met on the way is recorded. Nothing was fixed: the walkthrough works around a gap and says so.

| Read | For |
|---|---|
| This page | The way of working, the setup, and the walkthrough act by act |
| [GAPS.md](./GAPS.md) | The 34 gaps: the step that showed each, why, and a fix to consider |
| [RUN-LOG.md](./RUN-LOG.md) | Every call of the run in order, with canopy's and the suite's answers cut short |
| [RUN-LOG-variation.md](./RUN-LOG-variation.md) | The second pass: a second person reviews a story; a pull request merges with no approval |
| [driver/](./driver/README.md) | The scripts and the stand-in content that made the runs, to run them again |

## What was run, and what was stood in

| Real in the run | Stood in |
|---|---|
| canopy's API, database and dashboard (SQLite, the seeded `ecommerce` demo dataset); every screenshot is the dashboard as that person | A person's click: each person's act is the REST call the dashboard makes at that place, with that person's login |
| canopy's plugin: its MCP server, one per session, with that person's agent token | Claude: no model ran. What a model would write (the PRD, the design, the code, a review's findings, the validation cases) is fixed content in `driver/fixture/` |
| The learning suite's hub (`deep-context` 0.37.0): its scripts, and its hooks around every call, fed the events Claude Code would feed them | Claude Code itself: the driver plays the session and makes each call the hub prints |
| git in a small repository made for the run; the stories' tests, with pytest | GitHub, Jira and Drive: canopy's offline demo connectors. A pull request's state is given to canopy's `ingest_github_pull_requests` |
| | The suite's Google Drive store: a local folder. Nobody's Drive was read or written |

So the run shows what the two products ask of each other and of people, what they refuse, and where the seam
between them does not hold. It does not show how well a model follows the suite's instructions, and it says
nothing about a real Jira, a real GitHub or a real Drive. In the acts below, text in a code block is output
copied from the run unless it is marked as a command.

## The two products

**canopy** (this repository) is the shared record and the place where people decide. It keeps teams, projects
and initiatives; a feature and its nine stages; requirements as stories and acceptance criteria; decisions
(ADRs); plans; a board whose columns are also an agent work queue; the gates where a person approves or signs
off; and the measures across all of it. People use its dashboard. Claude sessions use its plugin (version
0.9.3: an MCP server with 200 tools, 23 skills, 11 subagents), with an **agent token** that acts as the person
who made it but can never take a person's decision.

**The learning suite** (`harshendu/learning`, read here at commit `21236e6`, every plugin at 0.37.0) is a set
of Claude Code plugins that work inside one person's session: the hub `deep-context`, six kits that review a
change from first principles (`pythonic`, `frontend`, `ux`, `design`, `agent`, `hr`) and `kit-builder`. Its
`/deep-context:feature` command takes a feature through the stages: a PRD whose criteria a test can check, a
design that meets each criterion, a plan with a branch per story, each story's build, review and verify, the
release, and what was learned.

**Connected**, they are one flow. The suite's setting `connected_mode: canopy` and canopy's link (an admin
switches it on) make the session's first `deep-context` command shake hands with canopy. From then on canopy
holds the feature's stage and every person's act on it, and the session sends each stage's records there. The
mechanics matter for reading the acts:

- The hub **prints** each canopy call with its arguments; the session makes it through canopy's own plugin.
- The hub's **hook** lets a printed call pass once, holds any other write to a feature canopy keeps, and saves
  canopy's answer for the hub to read.
- What is a person's is never sent by the suite: approving a document, accepting a one-way decision,
  finalising a plan, deciding a gate, giving an outcome its verdict. The hub tells the session to give the
  user the link and wait. canopy refuses the same acts to any agent token (`403 human_only`).

The two speak contract 2.4, 61 calls, which each repository pins against the other.

## The recommended way, in one page

One fact decides the shape. **The suite is one person's tool, and canopy is the team's.** The suite says so
itself: "The plugin is for one person's own use" (its `README.md`, line 507); "One user is assumed"
(`docs/plans/suite-and-canopy.md`, line 1758); a feature's state "stays in this machine's plugin cache" (line
2215); and separate role tokens for a team were left out as "single user for now; role tokens are for a team"
(line 2872). The run confirmed it from the other side: a second person on a second machine could neither
take a story's review through the suite nor, with the suite installed, around it
([G-01](./GAPS.md#g-01)).

So, for several teams and many features at once:

1. **Each feature has one driver.** The driver is the person whose Claude Code session runs the suite for
   that feature, connected to canopy. They build, review and verify each story as three separate sessions,
   with one agent token. canopy checks that the sessions differ and labels every review and QA report "the
   same person, a separate session".
2. **Everyone else takes part in canopy.** The product owner adds the idea, approves the PRD, signs each story
   off and gives the outcome its verdict. A technical owner or the director accepts the one-way decisions and
   approves the agents' plans. A planner of the project finalises the plan and moves cards to Ready. The
   team's manager plans the sprint and holds the retrospective. None of them needs the suite, or Claude.
3. **The second pair of eyes is the pull request.** A second engineer reviews and approves it in GitHub, where
   branch protection requires that. canopy follows the merge: a story reaches Done only once canopy sees its
   pull request merged. canopy cannot enforce the approval itself ([G-07](./GAPS.md#g-07)).
4. **A team that does not use the suite works canopy's queue with canopy's plugin alone.** The team on Jira in
   act 7 does: canopy clears each move and Jira makes it.
5. **Managers and leadership read canopy**, never a session: My work, Reviews, the team's Feature flow, the
   initiative's digest, the Business review.

### Who does what, and where

| Who | Their part | Where |
|---|---|---|
| An admin | Switches on the link to the suite and the feature gates; gives people logins and roles | **Admin → Integrations**, **Feature gates**, **Users** |
| A planner of the project | Sets the project's development profile, its stage policy and its agent intake; finalises each plan; moves cards to Ready; applies what sessions propose | The project's **Integrations → Repositories**, **Execution → Agents**, **Integrations → Draft plans**, **Execution → Board**; **Reviews → Changes** |
| The feature's driver | Runs the suite's session for the feature: each stage's records, each story's build, review and verify | Claude Code on their own machine: `/deep-context:feature` |
| The product owner | Adds the idea with its outcome; approves the PRD; signs each story off; moves the feature on to release; gives the outcome its verdict | **Execution → Features**; **My work → Design docs to approve**; **Reviews → Decisions**; the feature's page |
| A technical or design owner, or the team's director | Accepts one-way decisions; approves the design; approves an agent's plan when canopy asks a person | **Decisions**; **My work**; **Reviews → Decisions** |
| The team's manager | Puts the feature's stories in the sprint; holds the retrospective | **Team → Sprints**; the project's **Governance → Retros** |
| A second engineer | Reviews and approves the pull request | GitHub |
| Leadership | Reads the portfolio, the business review and each initiative's digest; leaves leadership notes | **Portfolio**, **Business review**, **Initiatives** |

In the demo the planner and the driver are the same person, the initiative's technical owner. They need not
be: the driver needs to be a planner of the project only to send the feature's records
([G-11](./GAPS.md#g-11) shows what the suite says to someone who is not).

### One feature, stage by stage

| Stage | The driver's session sends | A person does, in canopy | Shown in |
|---|---|---|---|
| Idea | Nothing: it opens the feature canopy already has | The product owner adds the idea, with an owner and an outcome | Act 4.1, 4.2 |
| Requirements | The PRD as a tracked document, the spec, its stories and criteria, a request for the PRD's review | The product owner approves the PRD | Act 4.3 |
| Design | The design document, the decisions (ADRs), a fitness rule | A planner adds a component the design names; an owner accepts the one-way decision; the director approves the design | Act 4.4 |
| Plan | A draft plan: a task per story, estimates, dependencies | A planner finalises it ("Create tasks", delegated to agents) | Act 4.5, 4.6 |
| Build | Per story: the claim, a plan, then a hand-off with the pull request | A planner moves the card to Ready; the manager adds it to the sprint; someone other than the driver approves the plan when canopy asks | Act 5.1 to 5.3, 5.7 |
| Review | Per story, from a second session: the review | A second engineer reviews the pull request in GitHub | Act 5.4, 5.9 |
| Verify | Per story, from a third session: the QA report, which sets the criteria; then the feature's validation report | The product owner signs each story off; the pull request is merged in GitHub | Act 5.5, 5.6, 5.9, 6.1 |
| Release | The release notes and the deploy, recorded at the user's word | The product owner moves the feature on from verify | Act 6.1, 6.2 |
| Learn | The feature record, the outcome's number and its check date, the lessons (to the knowledge index, and as a rule proposal) | The manager holds the retrospective; a planner applies the rule; the product owner gives the outcome its verdict | Act 6.3 to 6.6 |

### Before you start: what the gaps ask of a rollout

- **Give every project two people who may plan it besides the driver, one of them technical.** canopy never
  lets the person whose agent did the work approve it, and planning rights follow the role, not the seat: in
  the demo the project's own owner and the team's manager could approve nothing
  ([G-06](./GAPS.md#g-06)).
- **Connect each repository to canopy** (a GitHub connection with its webhook), or stories stop at Sign-off:
  Done waits for the merged pull request ([G-09](./GAPS.md#g-09)).
- **Require a review in GitHub's branch protection.** A "pull request approved" check on canopy's Done column
  does not hold a card ([G-07](./GAPS.md#g-07)).
- **Apply the stage policy project by project.** The dashboard's template is a project's; a team's columns
  take one through the API alone ([G-28](./GAPS.md#g-28)), and a project mirrored from Jira takes none
  ([G-29](./GAPS.md#g-29)).
- **On a team that runs sprints, plan the feature's stories into the active sprint.** After "Create tasks" a
  card still waits for a person twice, for Ready and for the sprint, and only the first is said
  ([G-08](./GAPS.md#g-08)).
- **Run the driver's sessions in Claude Code on the driver's own machine.** Cloud sessions do not load the
  suite's plugins ([G-31](./GAPS.md#g-31)).
- **Know what stays one person's.** The feature's working files and the suite's knowledge live on the
  driver's machine and Drive ([G-05](./GAPS.md#g-05)), and what the suite pushes to canopy's knowledge index
  is seen there only by the driver ([G-04](./GAPS.md#g-04)). What the team keeps is canopy's record.
- **Link decisions to the stories by hand** until it is built: a feature's accepted decisions do not reach
  its stories' briefs ([G-10](./GAPS.md#g-10)).
- **If a second person must review inside canopy's queue**, they must be a planner of the project
  ([G-02](./GAPS.md#g-02)), they use canopy's plugin without the suite, and the driver's suite then closes
  the feature only on the driver's override ([G-03](./GAPS.md#g-03)). The variation ran exactly that.

## Setup

### 1. The workspace, once (an admin)

1. **Admin → Feature gates.** The flow uses these, all on in the demo dataset: `planning.lifecycle` (features
   and their stages), `planning.draft_plans`, `tracking.board`, `tracking.native`, `tracking.sprints`,
   `governance.specs`, `governance.docs`, `governance.retros`, `portfolio.initiatives`, `portfolio.outcomes`,
   `portfolio.leadership`, `ai.agent_tokens`, `ai.proposals`, `ai.work_queue`, `ai.stage_policy` and
   `integrations.learning_suite`.
2. **Admin → Integrations → Learning suite → Connect.** This is the link: with it off, canopy answers every
   handshake "standalone" and stores nothing. Only an admin, in person, can switch it
   (`PUT /api/v1/admin/learning-suite {"mode": "connected"}`; there is no MCP tool for it, on purpose).
3. **Team → Settings**, per team: the delivery method (Kanban, Sprints, or both), the sprint length and the
   estimate unit.

![Admin → Integrations: each integration's read and write policy, and the learning suite's link](../images/demo/01-admin-integrations.png)

### 2. Each project, once (a planner of it)

1. **Integrations → Repositories → Development profile.** How hard this project's work is reviewed (the
   effort), which of the suite's kits review it, and the floor nobody goes below without a recorded reason.
   A project's profile and every floor are a person's to set; a session that tries is refused (act 2).
2. **Execution → Agents → Pipeline → Start from a template… → Feature stories.** The columns become Backlog,
   Ready, Build, Review, Verify, Sign-off, Done, Cancelled, each with who works it and what a card needs to
   enter it. The preview says which cards move.
3. **Execution → Agents → Agent intake → On.** Off is the kill switch: no session can claim anything.
4. **The repository.** Connect it under **Connectors** (GitHub, with its webhook) so that pull requests and
   merges reach canopy. Its place in the project's repository map comes from the driver's first session
   (act 3), or from a planner under **Integrations → Repositories**.

### 3. Each driver's machine

1. **canopy's plugin.** In canopy, **Agent Setup → Generate token** (a name, an expiry, "Any role", the
   projects it may touch). The page then shows the commands with the token filled in:

   ```bash
   /plugin marketplace add harshendu/canopy
   /plugin install canopy@canopy
   ```

   The install asks for `api_base_url` and `api_token`; `dashboard_url` (for the links a session gives you)
   and `agent_label` (how this machine's sessions are named on the board) are worth setting.
2. **The suite's plugins**: the hub, and the kits the project's profile names.

   ```bash
   /plugin marketplace add harshendu/learning
   /plugin install deep-context@harshendu-learning
   /plugin install pythonic-first-principles@harshendu-learning
   /plugin install design-first-principles@harshendu-learning
   ```

   The hub asks for its settings: `drive_root_folder` (required: a folder in the driver's own Google Drive
   for the context store), `connected_mode` (set it to `canopy`; the default is `off`), `effort`, `kits`, and
   `machine`. It needs a claude.ai login with the Google Drive and Sheets connectors, and Python 3.9 or
   later. The run used a local folder in place of the Drive store, so the Drive side is not shown here.
3. **In the repository's checkout**, start Claude Code and run `/deep-context:feature`. The first
   `deep-context` command of a session makes the handshake.

![Agent Setup: the driver's token and the plugin's install commands](../images/demo/02-agent-setup.png)

### 4. Everyone else

A canopy login, with the role and the seat their part needs. Planning a project is for an initiative's
owners, the team's director, the project's owner *if their role is a planner's*, and admins. Check it per
person with `GET /api/v1/projects/{id}/access` before the first plan needs an approval.

## The demo organisation and its cast

The dataset is canopy's own (`DEMO_MODE`, the `ecommerce` seed). Accounts are `<first name>@shop.example.com`
with the password `canopy-demo`; the admin's is `admin@shop.example.com`.

| Team | Works by | Director, manager | In the walkthrough |
|---|---|---|---|
| Commerce Operations | Sprints and Kanban; the active sprint is "OPS Sprint 4" | Claire Dubois, Hana Sato | **Real-Time Inventory** (`INVENTORY`, native, in the initiative *Delivery Promise*): the feature, acts 2 to 6 |
| Shopping Experience | Kanban | Arjun Mehta, Ben Ortiz | **One-Page Checkout** (`ONEPAGE`, mirrored from Jira, in *Checkout Modernization*): act 7 |

| Person | Seat | Role in canopy | Part |
|---|---|---|---|
| Dana Whitfield | The workspace's admin | admin | Switches the link and the gates on |
| Amina Diallo | *Delivery Promise*'s technical owner | architect | Planner of Real-Time Inventory and the feature's **driver** |
| Oliver Grant | *Delivery Promise*'s product owner | architect | The idea, the PRD's approval, the sign-offs, the release, the verdict |
| Mira Patel | *Delivery Promise*'s design owner | architect | Reads the feature while the design waits |
| Claire Dubois | Director of Commerce Operations | engineering manager | Approves the design and the agents' plans; reviews a story in the variation |
| Hana Sato | Manager of Commerce Operations | engineering manager | The sprint, the retrospective |
| Yara Haddad | Owner of Real-Time Inventory | engineer | The second person who tries to take a review (act 5.8) |
| Jakub Novak | No seat on the project | architect | A peer who tries to claim a review (act 5.8) |
| Ingrid Larsen | No seat on the project | architect | Tries to accept the decision (act 4.4) |
| Rahul Verma | Owner of One-Page Checkout and *Checkout Modernization*'s technical owner | architect | The team on Jira (act 7) |
| Arjun Mehta | Director of Shopping Experience | engineering manager | The decisions waiting across that team's projects (act 8) |
| Elena Rossi | Leadership | viewer | The portfolio and the business review |

The feature is small on purpose: **INVENTORY-F1, "Stock adjustment export"**. Finance needs a month's stock
adjustments as a file. Two stories: S-1 exports a month as CSV; S-2 lets only finance export.

## The walkthrough

Eight acts. Acts 1 to 3 are the setup as it ran. Acts 4 to 6 take INVENTORY-F1 from the idea to its close.
Act 7 is the team on Jira, and act 8 is what managers and leadership read across both teams.

How to read an act:

- A step names who acts and where. A **bold path** is a place in canopy's dashboard. "The session" is the
  driver's Claude Code session with both plugins installed.
- A code block is output copied from the run. `…` marks a cut, most often a long local path. A line that
  begins `deep-context:` is the hub's hook; a session's other lines are the hub's scripts or canopy's answer
  to a call.
- Each act links to its part of the run log, where every call is listed in order, and ends with the gaps met
  in it.

To follow it on your own machine, either replay it ([Run it again](#run-it-again): about five minutes, on a
throwaway database) or load the demo dataset, sign in as each person in turn, and run a real session where
the run used stand-ins.

### Act 1: the workspace as it stands

*Elena (leadership), Claire and Arjun (directors), Dana (the admin). Nothing is changed.
[Run log](./RUN-LOG.md#act-1-the-workspace-as-it-stands).*

The demo dataset is already a working organisation, so the first act only looks.

1. **Portfolio**, as Elena. Ten projects, and first what needs attention: one project behind its target, one
   at high risk.

   ![Portfolio: what needs attention, completion by project, and a card per project](../images/demo/01-portfolio.png)

2. **Team → Commerce Operations**, as Claire. One board for the team's five projects, filtered to the active
   sprint. The tabs are the team's own: Board, Sprints, Sprint report, Feature flow, Rules, Notifications,
   Settings.

   ![The Commerce Operations team: its pods, director and manager, and one board across its projects](../images/demo/01-team.png)

3. A project's **Execution → Features**, as Arjun on One-Page Checkout. Each feature sits in its stage, and
   one that waits on a person says so on its card ("Wallet checkout: requirements waits for approval · 5
   days").

   ![A project's features by stage; a card says what it waits for](../images/demo/01-features-of-a-project.png)

4. **Admin → Feature gates** and **Admin → Integrations → Learning suite**, as Dana. The gates the flow needs
   are on, and the link is connected:

   ```text
   {
    "mode": "connected",
    "contract": "2.4",
    "enabled_by": "Dana Whitfield",
    "suite": {
     "name": "learning-suite",
     "version": "0.34.2",
     "contract": "2.4"
    },
   ```

   The seeded link names suite 0.34.2. The first handshake from the driver's machine (act 3) is from 0.37.0.

   ![Admin → Feature gates: each surface on or off, by group](../images/demo/01-admin-features.png)

5. Who may plan the two projects of the walkthrough. It decides who can approve what in acts 4 and 5.

   | Project | Team and pod | Owner | Its initiative's owners |
   |---|---|---|---|
   | Real-Time Inventory | Commerce Operations, Orders & Inventory | Yara Haddad | *Delivery Promise*: Mira Patel (design), Oliver Grant (product), Amina Diallo (technical) |
   | One-Page Checkout | Shopping Experience, Checkout & Payments | Rahul Verma | *Checkout Modernization*: Lucia Ferreira (design), Sarah Chen (product), Rahul Verma (technical) |

**Gaps met here:** none.

### Act 2: a planner sets the project up

*Amina, as a planner of Real-Time Inventory. [Run log](./RUN-LOG.md#act-2-a-planner-sets-the-project-up).*

1. **Project → Integrations → Repositories → Development profile → Edit the project's.** How the suite
   reviews this project's work: the effort, the kits, the floor, and what always runs.

   ```text
   {"effort": "medium", "kits": ["pythonic", "design"], "lead": "pythonic", "minimum": "medium", "required": ["security"], "note": "Stock numbers feed finance: never below medium, and security always runs."}
   ```

2. **Project → Execution → Agents → Pipeline → Start from a template… → Feature stories.** The preview shows
   the columns before and after and the cards that move with them (five from To Do to Ready, one from In
   Progress to Build, one from In Review to Review). Amina applies it. From then on a story flows like this,
   in the dashboard's own words:

   | Column | Who works it | A card is blocked from entering without |
   |---|---|---|
   | Backlog | No one (a queue) | |
   | Ready | No one (a queue) | The spec is approved; predecessors are done; no open blockers |
   | Build | Agents, as implementer, handing off a hand-off | Predecessors are done; no open blockers. A plan is required, and a person approves it in the cases the page lists (among them: fewer than 5 agent tasks are done in the project) |
   | Review | Agents, as reviewer, handing off a review | A hand-off was recorded this round; a pull request is linked; the plan was approved (when it needed to be); a different session than the implementer's |
   | Verify | Agents, as qa, handing off a QA report | The review's verdict allows it (pass or concerns); a different session than the implementer's |
   | Sign-off | People decide here (a decision column) | The QA report's verdict allows it (pass or concerns); the acceptance criteria are met or waived. "The project's planners sign off every task · not the requester" |
   | Done | No one (a queue) | A pull request is linked (merged) |

   ![Execution → Agents: the intake switch, the pipeline with each column's policy, the agent flow measures and graduated autonomy](../images/demo/02-stage-policy.png)

3. **Project → Execution → Agents → Agent intake: On.** With it off, no session can claim anything.

4. What a session may not do here. A session with Amina's own agent token tries to lower the project's
   effort to light (`set_dev_profile`). canopy refuses and names the way on:

   ```text
   {"ok": false, "status_code": 403, "error": {"code": "human_only", "message": "A project's profile is set by a person in canopy. Stage a `dev_profile` proposal item instead (propose_changes), which a planner reviews and applies."}, …
   ```

**Gaps met here:** none in the run. The template in the dashboard is a project's: a team's shared columns
take one through the API alone ([G-28](./GAPS.md#g-28)).

### Act 3: the driver's machine meets canopy

#### 3.1 The handshake and the repository map

*Amina, in Claude Code, in a checkout of `example-shop/inventory`.
[Run log](./RUN-LOG.md#act-31-the-leads-machine-meets-canopy).*

The session's first `deep-context` command makes the handshake. canopy answers connected, but nothing maps
this repository to a project yet, so the hub tells the session to ask:

```text
deep-context: connected mode is set and canopy's link is on, but no canopy project maps to example-shop/inventory: choose one of the projects you may plan, or work standalone in this repository.
next: ask the user which project example-shop/inventory belongs to: INVENTORY (5) Real-Time Inventory; TRACKING (6) Delivery Promise & Tracking; or none. Then link_repository(project_id=<id>, repo="example-shop/inventory") and canopy.py project --use <id>; with none, canopy.py project --none
```

Amina says: "This repository is Real-Time Inventory's." The session maps it with `link_repository`, tells the
hub, and reads the profile of act 2:

```text
deep-context: connected to canopy: project INVENTORY (Real-Time Inventory), chosen for this repository; canopy's levels of the profile (task, feature, project) come between this session's and the repository's.
```

```text
canopy's levels for this session: project INVENTORY {"effort": "medium", "kits": ["pythonic", "design"], "lead": "pythonic", "minimum": "medium", "required": ["security"], "note": "Stock numbers feed finance: never below medium, and security always runs."}. …
```

From now on a session in a checkout of `example-shop/inventory`, on any machine, finds the project by the
map. **Project → Integrations → Repositories** shows it, with the profile under it:

![Integrations → Repositories: the mapped repository and the project's development profile](../images/demo/03-repositories.png)

**One step to add by hand.** This handshake was made before the map existed, and the session kept what it
answered then, which is no project and no rights:

```text
{
 "projects": [],
 "rights": {}
}
```

Left like that, the hub treats the session as "not a planner" at the requirements stage and holds the
feature's records. Until the suite does it itself, make the handshake again once the repository is mapped:
have the session run the hub's `canopy.py forget`, then any `deep-context` command.

```text
Forgotten: this session's plans read nothing of canopy until the next deep-context command at canopy makes the handshake again.
```

```text
deep-context: connected to canopy: project INVENTORY (Real-Time Inventory), found by the repository map; canopy's levels of the profile (task, feature, project) come between this session's and the repository's.
```

```text
 "rights": {
  "5": {
   "plan": true,
   "approve": true,
   "delegate": true
  }
 }
```

**Gaps met here:** [G-11](./GAPS.md#g-11) (the rights of the first handshake are kept);
[G-19](./GAPS.md#g-19) (the repository is not marked the project's primary one).

#### 3.2 The repository's GitHub connection

*Amina. **Connectors → Add connection → GitHub**.
[Run log](./RUN-LOG.md#act-32-the-repositorys-github-connection).*

canopy learns of a pull request and of its merge through a GitHub connection for the repository. In the run
it is a demo connection (no GitHub is called):

```text
{
 "id": 5,
 "name": "GitHub — example-shop/inventory",
 "config": {
  "demo": true,
  "owner": "example-shop",
  "repo": "inventory"
 },
 "read_strategy": "direct"
}
```

Without a connection, a story stops at Sign-off for good: Done's entry check reads the merged pull request
from canopy's own cache ([G-09](./GAPS.md#g-09), met in act 5.6).

### Act 4: one feature, from the idea to a plan

#### 4.1 The idea

*Oliver, the product owner. [Run log](./RUN-LOG.md#act-41-the-idea).*

1. **Project → Overview → Outcomes → Add outcome.** The bet the feature serves: "Finance reconciles a month's
   stock adjustments within an hour", measured in hours to reconcile a month, from 16 today to a target of 1.
2. **Project → Execution → Features → + Idea → Add the idea.** The title, the problem ("Finance needs a
   month's stock adjustments as a file"), for whom ("finance analysts closing the month"), the outcome, and
   Oliver as its owner.

   ```text
   {
    "key": "INVENTORY-F1",
    "title": "Stock adjustment export",
    "stage": "idea",
    "state": "active",
    "size": "m",
    "outcome_id": 22,
    "owner_engineer_id": 11
   }
   ```

The feature exists in canopy before any session touches it, and it has an owner who is not the driver.

#### 4.2 The session opens the feature and takes it on

*Amina, in the session. [Run log](./RUN-LOG.md#act-42-the-session-opens-the-feature-and-takes-it-on).*

Amina types `/deep-context:feature INVENTORY-F1`. The hub reads the feature from canopy and opens it here:

```text
Opened canopy's INVENTORY-F1 "Stock adjustment export" here: its idea as canopy has it, at its idea stage, active. Starting from canopy's key is the yes to sending its records there. …
```

It also keeps the project's delivery rules as guidance for the work:

```text
Kept the project's 4 rules as guidance (2 a hand-off attests): Who to ask when stuck; Keep pull requests small; Tests added at the right level; Runbook updated for operational changes.
```

Then the stage, as canopy checks it, and the one call that would move it:

```text
INVENTORY-F1 "Stock adjustment export" in canopy (project INVENTORY): stage idea, active, effort medium; read 0 min ago.
canopy's checks of idea (effort medium):
  met     An owner is named
  met     The problem is stated
  met     An outcome is named, or none said
canopy's checks of the idea pass. Ask the user whether to take INVENTORY-F1 on (to the requirements); with their yes, their exact words, quoted, go in the note's one slot (<the user's exact words>), and the rest of the note goes as printed; without their words, nothing is sent:
advance_feature {"feature": "INVENTORY-F1", "note": "idea done. canopy's checks of the idea: 3 of 3 met. Taken on at the user's word: \"<the user's exact words>\"", "target": "requirements"}
```

This is the rule for every move that rests on the user's word: the call carries the user's own words, and the
hook checks them against what the user typed in this session. The run tried it wrong twice. With the slot
left as printed:

```text
deep-context: this advance_feature is for INVENTORY-F1, a feature canopy keeps, and its writes go only as canopy_feature.py printed them, once. It is not the advance_feature printed: the slot in note is not filled with the user's exact words. …
```

With words the user never typed:

```text
deep-context: the words in this advance_feature's note ("Sure, go ahead") are in none of the user's prompts in this session, and a move on the user's word takes their words as they wrote them (case, spacing and quote marks aside): it is held. Quote the user's own words; if the user has not said to go on, ask them, and make no move until they do.
```

Amina types "Yes, take INVENTORY-F1 on". The call that quotes it passes:

```text
canopy advanced INVENTORY-F1 to requirements.
canopy has INVENTORY-F1 at requirements now (it was at idea here), by the move printed in this session.
```

#### 4.3 Requirements

*Amina in the session; then Oliver in canopy. [Run log](./RUN-LOG.md#act-43-requirements).*

The session writes the PRD and its stories (in the run, the fixture's):

| Story | Criterion | Verified by |
|---|---|---|
| S-1 Export a month's stock adjustments as CSV | AC-1.1 Given stock adjustments exist for March, when I request March's export, then I receive a CSV with one row per adjustment | an end-to-end test of the API |
| S-2 Only finance may export | AC-2.1 Given a user outside finance, when they request an export, then the answer is 403 and nothing is exported | an integration test |
| The whole feature | AC-0.1 A month's export (up to 10,000 stock adjustments) completes within 30 s | a non-functional check |

The hub checks the PRD before anything is sent. The second half of its line is the stand-in showing: the run
read no context store.

```text
INVENTORY-F1's PRD passes its check: 2 stories, 3 criteria; the house limits were not checked: no context store is read on this machine (store.py sync).
```

The PRD goes to a document the team can open (in the run, a link on `docs.example.com`), and the hub prints
the records for canopy, a batch at a time:

```text
Send INVENTORY-F1's records to canopy, these 2 calls in this order (load each tool's schema before its first call), each exactly as printed. The hub's hook keeps each answer: a refusal is held, and if canopy does not answer, send nothing more of the batch. …
[prd] register_design_doc {"content_hash": "73507cf3be8fe5b17be86c977ec2ba26a1f4f889d0997bd9529ce67b045c0bcb", "kind": "prd", "links": [{"entity_id": 11, "entity_type": "feature", "relation": "reference"}], "scope_id": 5, "scope_level": "project", "title": "INVENTORY-F1 PRD: Stock adjustment export", "url": "https://docs.example.com/inventory-f1-prd", "version": "73507cf3"}
[spec] create_spec {"client_ref": "example-shop/inventory:INVENTORY-F1:spec", "feature_id": 11, "out_of_scope": "Adjustments of other warehouses' currencies; A scheduled export", "problem": "Reconciling a month's stock adjustments against the ledger takes finance two days.", "project_id": 5, "source_url": "https://docs.example.com/inventory-f1-prd", "title": "INVENTORY-F1 requirements: Stock adjustment export"}
```

Nine calls in all: the PRD as a tracked document (its link and a hash, never its content), the spec, the two
stories, the three criteria, the PRD pinned as the spec's basis, and a request for the PRD's review. Then
canopy's checks, as the hub reads them back:

```text
canopy's checks of requirements (effort medium):
  met     The PRD is registered
  met     The spec has acceptance criteria
  met     Each criterion says how it is verified
  missing The spec is approved: Have a planner approve the spec.
  missing The PRD is approved (blocks): Ask for the PRD's approval in canopy.
  waits: INVENTORY-F1 PRD: Stock adjustment export waits for approval (for 0 min)
  (The spec is approved: sent from here once the PRD is approved.)
canopy waits for a person's approval of the PRD there, or the user's own words to go on without it: Ask for the PRD's approval in canopy.
```

The session stops and tells Amina. It is Oliver's turn. The feature's page shows the stage, its exit checks
and what it waits for:

![The feature's page at requirements: the stages, the next step, the exit checks, the spec's stories and criteria](../images/demo/04-feature-requirements.png)

**My work → Design docs to approve → Approve 73507cf3**, as Oliver. The button names the version being
approved.

![My work, as the product owner: the PRD to approve, by version](../images/demo/04-my-work-product.png)

On its next read the session sends the spec's approval (`[spec:approved] set_spec_status`), and the move
needs no words this time, because every check is met:

```text
canopy's checks of requirements pass, and the suite's own: move it to design:
advance_feature {"feature": "INVENTORY-F1", "note": "requirements done: the PRD (approved), the spec (approved) with 2 stories and 3 criteria. canopy's checks of requirements: 5 of 5 met, with the PRD approved by a person in canopy. Moved as canopy's checks and the suite's own are met.", "target": "design"}
```

```text
canopy advanced INVENTORY-F1 to design.
```

At medium effort the hub also prints a way past a missing approval: an `advance_feature` with `go_on`, sent
only with the user's own words ("never on your own; never at light or heavy"). The walkthrough waits for the
person each time. The team's Feature flow page counts how often a team goes past (act 8).

**Gaps met here:** [G-21](./GAPS.md#g-21) (no page lists the features that wait on you: Oliver finds the PRD
under My work's documents, and "INVENTORY-F1: the requirements wait for a person's approval in canopy" is
read by the plugin alone); [G-26](./GAPS.md#g-26) (My work shows decisions of different projects under the
same number).

