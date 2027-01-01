# Learning suite — the feature lifecycle, development profiles and connected mode

> **Status: C1 to C6 are built (as built: §16.1, §16.3, §16.5, §16.7, §16.10 and §16.14, with their local runs;
> the review of C6 and its fixes: §16.16). canopy follows the suite to 0.34.2 at contract 2.3: the review store,
> packs and bound kits to 0.34.1 in §16.18, and 0.34.2, which answers canopy's asks 1 to 12 of the suite, in §16.19.
> The contract is 2.5 since §16.22, and canopy follows the suite to 0.54.0 at it (§16.25); what canopy still asks of
> the suite is §18.**
> This document designs canopy's side of working with the learning suite: a
> feature lifecycle from an idea to what was learned, development profiles (which kits review a project's or a
> task's work, and at what effort), and a *connected mode* in which canopy holds the records, the stages and people's
> decisions while the suite does the development work. Each product keeps working alone when the mode is off.
> [`USER_FLOWS.md`](./USER_FLOWS.md) remains the source of truth for what *is* built; as each pull request in §16
> lands, its flows move there (`CLAUDE.md` → "Keeping USER_FLOWS.md in sync").
>
> Companions: the learning repository's `docs/plans/suite-and-canopy.md` (the umbrella across both products: the
> shared compact, the nine stages, the profile, the phases in both repositories),
> `docs/plans/review-context-lifecycle.md` (the suite's lifecycle in detail), `docs/plans/kits-and-knowledge-packs.md`
> (the review store that replaced the rulebook: packs and items, the outcome loop, canopy's rules as a read-only pack;
> its §13.8 records the 0.34.1 check against canopy itself, and §13.9 the 0.34.2 release that answers canopy's asks)
> and `docs/plans/pluggable-kits.md` (kits bound from other marketplaces), all at 0.34.2 (0.34.1 was `9c78134` on its
> `main`); [`EXECUTION_PHILOSOPHY.md`](./EXECUTION_PHILOSOPHY.md)
> §4, §5 and §10 ("guardrails, not gates", quality defined explicitly, the intent spine);
> [`AGENT_EXECUTION.md`](./AGENT_EXECUTION.md), whose queue, stage policies and gates this builds on.

---

## 0. Summary

**The use case.** A product owner adds an idea to a project in canopy. A developer's Claude Code session, with the
learning suite installed beside canopy's plugin, takes it through requirements (a PRD and a spec of stories and
acceptance criteria), the technical design (a design document and ADRs), and a plan (a draft plan that a person
finalises into tasks or Jira tickets). Each story is built, reviewed and verified by the suite, through canopy's board
and queue, with each criterion's verdict and evidence recorded. A person approves at the points the effort calls for,
in canopy's UI. The release is recorded, and the feature closes with what was learned. canopy shows all of it: a
lifecycle board, a cockpit per feature, the waits on people, and the measures.

**The design in nine decisions.**

1. **Two modes.** *Standalone* is the default: canopy as today, plus the feature lifecycle worked by canopy's own
   skills. *Connected* is turned on by an admin (the learning-suite link) and confirmed by each session that runs the
   suite (a handshake). With the link off, nothing of the suite is shown, stored or answered (§2).
2. **canopy is the system of record; the suite does the work.** Connected, canopy owns a feature's stage, its
   requirements as records, its plan, decisions, verdicts and people's approvals. The suite's documents stay on the
   user's Drive and in Claude; canopy links them and never stores their content (§1).
3. **A feature is a record of its own**, `ProductFeature` ("Feature" on screen), with a stored stage moved by one
   writer and exit checks computed by a pure module, never stored (§4).
4. **Requirements become records.** A feature's spec gains stories; a criterion belongs to a story or to the whole
   feature, and carries a reference, its evidence and its history. `criteria_met` reads a story's criteria; a spec
   without stories works as today (§5).
5. **Development profiles** say which kits apply, the effort per stage, what is left out, a floor, and where verify
   runs the application. They sit on a project, a feature or a task; a pure resolver combines them, with test cases
   shared with the suite (§3).
6. **The effort decides which people's approvals are asked.** Light asks none, medium asks and accepts "go on" as a
   recorded waiver, heavy waits. One-way doors stay people-only at every effort (§4.3).
7. **The queue, connected**, gets a lifecycle template, distinctness by session for one person, provenance on every
   artifact, the pull request linked from a hand-off, and QA cases that set their criteria (§6).
8. **A knowledge index** links what the suite's review store knows (house rules, decision checks, components'
   profiles, lessons, and run recipes, which the suite does not send yet) to canopy's components, decisions and
   projects: titles and links, never content, never a row per fact (§7).
9. **Six pull requests**, each behind a gate or the link, each with its flows, migrations on all three dialects, demo
   data and tests (§16).

---

## 1. The learning suite, from canopy's side

The learning suite is a set of Claude Code plugins built from the learning repository: a hub, `deep-context` (called
`review-context` until the suite's 0.37.0, §16.21), and the kits. The hub holds a team's house review rules and the knowledge anchored to its code in its review store
on the user's Google Drive: since the suite's 0.29.0, one knowledge sheet (Packs, Items, Map, Questions, Settings), a
log sheet a year and a Runs folder, the knowledge kept as packs and their items (a rule is cited `[ORG:<pack>.<item>]`).
The old rulebook (catalog, registers, area docs, Ledger, Inbox) was frozen at 0.29.0 and its code taken out of every
path a session runs at 0.34.0.
Six kits are built in (`pythonic`, `design`, `ux`, `frontend`, `agent`, `hr`), each carrying a discipline's best
practice, its lenses written as cards of the same ids (kit contract 2.0, 0.30.0). From 0.27.0 a team may bind more: a
kit from another marketplace, or one made with `kit-builder`, bound on one machine, in one repository or for one
session. With its lifecycle plan built, the suite takes a feature from its request to a verified change: requirements,
design, build, a cross-validated review, and an end-to-end verification against the running application.

What matters to canopy:

- **It has no server.** It runs inside a Claude Code session and reaches canopy only through canopy's own plugin, in
  the same session, with the user's canopy token. What it writes, canopy sees as that token's writes, under the same
  roles, scopes and people-only gates.
- **canopy cannot call it.** Whatever canopy needs from the suite, canopy tells the next session: through
  `get_workspace_context`, the work brief's `learning` block, the alerts and the feature cockpit's "next step".
- **Its records stay where they are built.** The PRD, the design, the validation report and the feature record are
  Google Docs in the user's Drive; review pages are Claude pages. canopy registers them as documents with a kind and a
  stage, as the document graph already does (USER_FLOWS §V).
- **It speaks a contract.** The calls it makes, the vocabularies each side sends and the people's decisions it must
  never make are a versioned contract, kept in the learning repository and copied here (§12.4).
- **Its vocabulary is the session's.** A handshake carries the six built-in kits and any kit bound where that session
  runs, so two sessions at one version can name different kits; canopy keeps a kit one handshake leaves out (§2.2).
- **It reads canopy back.** Connected, it reads canopy's rules (`list_rules`) as a read-only pack `canopy.<project>`
  (0.33.0), and pushes what its review store knows to canopy's knowledge index (§7); §16.18 records what canopy
  changed for the suite's 0.29 to 0.34.1, and §16.19 for its 0.34.2.

---

## 2. Two modes, and the link (C1)

### 2.1 The gate and the link

A new gate, `integrations.learning_suite` ("Learning suite link"), in the `integrations` group. Like every gate it
defaults to on; it only lets the link be shown and set. The link itself is a single record, `SuiteLink`, whose
absence means standalone, as an absent `IntegrationSetting` means the default policy:

| Field | What it holds |
|---|---|
| `mode` | `standalone` or `connected` (a `SuiteMode` StrEnum, stored as VARCHAR) |
| `enabled_by_user_id`, `enabled_at` | who turned it on, and when |
| `suite_name`, `suite_version`, `contract_version` | from the last handshake |
| `vocabulary` (JSON) | the suite's levels, stages, concerns, risk dimensions and sources from the last handshake that carried a vocabulary, and its kits with their lenses and modes: every kit a handshake carried in the 30 days up to the last one (`learning_suite.KIT_KEEP_DAYS`), less any the 16 KB bound trims; read, a kit kept from an earlier handshake goes once it is 30 days unseen (§2.2) |
| `kits_seen` (JSON) | when a handshake last carried each stored kit, and from which repository: `{kit: {at, repo}}`, `at` a naive UTC ISO time and `repo` `owner/name` or null; NULL until the first handshake that carries a vocabulary after migration `df6176ba5f82` (§16.18) |
| `vocabulary_changed_at` | when a handshake's merge last lost or added a name |
| `rulebook_url` | the link to the suite's knowledge home, its review store's knowledge sheet, shown, never read. The handshake's key stays `rulebook`: a suite before 0.29 sent its rulebook catalog's link, 0.29 to 0.34.1 that frozen catalog's link or none, and 0.34.2 the knowledge sheet's link, or none from a machine with no review store; a handshake without one keeps the link stored last (§16.19, §18 point 8) |
| `last_handshake_at`, `last_handshake_user_id`, `last_handshake_session` | the last session that connected |

Only an admin sets `mode`, from Admin → Integrations → Learning suite (people-only: `HumanOnly`). Turning it on or off
publishes an SSE `learning_suite` event, so panels appear and disappear live, as feature toggles do.

### 2.2 The handshake

`POST /integrations/learning-suite/handshake` (MCP `connect_learning_suite`) is how a session finds out whether it is
connected. Any signed-in caller may make it, agent tokens included. The request and answer are the umbrella's
Appendix A.1:

- **The link off, or absent:** `200 {"mode": "standalone", "reason": "link_off", "contract": …}`, and canopy stores
  nothing the request carried. With the gate off, the route answers 403 `feature_disabled`, which the suite also reads
  as standalone.
- **A different contract major:** `200 {"mode": "standalone", "reason": "contract_major", …}`, naming both versions.
- **Connected:** canopy records the handshake on the link (`learning_suite.record_handshake`, the only writer of those
  fields). It merges the vocabulary into the stored one (`learning_suite.merge_vocabulary`, below), then compares the
  stored vocabulary with the merged one (a handshake that leaves out the vocabulary or the knowledge home's link keeps
  the stored one, and the first vocabulary stored is no change). It answers with the projects for the repository,
  the caller's rights on each, canopy's own vocabulary (the lifecycle's stages and check keys, the document kinds
  with their stages, the severity scale, the work roles) and the gate map. No project found: `"projects": []` with
  the projects the caller may plan, so the session can ask its person and call `link_repository`.

**The merge.** A handshake's vocabulary is the handshaking session's: the suite's own kits plus any kit bound on that
machine, in that repository or for that session (bound kits, from suite 0.27, possibly from other marketplaces). Two
sessions at one suite version can therefore send different kits. So canopy merges, as built in §16.18:
- the five lists (levels, stages, concerns, dimensions, sources) are the handshake's;
- each kit the handshake carries replaces its stored entry, lenses and modes as sent, and is stamped seen now, from
  the handshake's repository (`SuiteLink.kits_seen`);
- a stored kit the handshake leaves out is kept, lenses and modes included, until no handshake has carried it for 30
  days (`KIT_KEEP_DAYS`); a kit stored before the merge existed counts as seen at the link's last handshake;
- the merged whole is held to the handshake's 16 KB: past it, the kept kits go, the one seen longest ago first.
  The bound is checked on the vocabulary as sent, and its checked form fills in each kit's `lenses` and `modes`, so
  it can be larger. When the handshake's own checked vocabulary is past 16 KB already, dropping kept kits cannot
  bring the whole under it, so the bound drops none and reports none lost (a kit unseen for 30 days still goes), and
  the vocabulary stored is past 16 KB (§16.18, `7247883`). The suite sends both keys for every kit, so only a
  hand-made client meets this.

Every reader of the vocabulary reads the merge as it stands at the read (`learning_suite.vocabulary`, through the
pure `learning_suite.current_vocabulary`): the profile's validator and resolver, `get_dev_profile`'s effective,
raised and unknown values, the brief's learning block, the claim's profile, the lifecycle's profiles, the rule
suggestions' code and process classes, draft tasks' profiles, and the admin card (`link_view`: the vocabulary,
`kits_seen`, the kits not in the last handshake and the profiles to fix). So the window holds between handshakes too:
a kit kept from an earlier handshake (stamped before the newest `kits_seen` stamp) and unseen for more than 30 days
is left out when read, before any handshake drops it. The last handshake's kits stay however long ago it was, and so
does a kit with no stamp (stored before the merge existed). Nothing is written: `record_handshake` stays the one
writer, and the next handshake drops the kit from the stored vocabulary and reports it lost. The admin card lists the
kits kept from earlier handshakes as "bound in other sessions".

**Vocabulary drift** is what the merge loses: a lens a carried kit no longer lists (at once), a list's name no longer
sent, a kit no handshake has carried for 30 days, or a kept kit the 16 KB bound trims. A kit one handshake leaves out
is not lost. Then
`vocabulary_changed_at` is set and `vocabulary_change` holds `{lost, added, from_version, to_version}`; both versions
are always kept as data, the same one when only the session differs, and the UI then leaves them out. The profiles
naming a lost name report it in their `unknown` list, and the admin page and profile editors flag it. Nothing is
rewritten.

The window has a cost, which canopy accepts until the suite says where a kit comes from (§18, ask 13): a kit the
suite itself removes or renames is still known for up to 30 days. The admin card lists it among the kits bound in
other sessions, profiles naming it are not flagged, and a floor's `required` on it still adds it to the effective
profile. A renamed kit shows as added at once; its old name drops out of what canopy reads once it has gone 30 days
unseen, and the next handshake reports it lost. Two handshakes at the same moment each merge from the same stored
row, so the last write wins (§18, open point 5).

### 2.3 The repository map

Today a repository reaches a project only through code bindings (`work_service.projects_for_repo`), which exist only
once components are mapped. A project gains a repository map of its own, core and ungated like the project's other
settings, because the queue's `find_work(repo=…)` benefits from it in either mode:

| `ProjectRepository` | |
|---|---|
| `project_id` | the project |
| `repo` | `owner/name`, stored case-folded |
| `paths` (JSON) | path prefixes in a monorepo; empty means the whole repository |
| `is_primary` | the project's main repository |
| `added_by_user_id` | who added it |

Unique on (`project_id`, `repo`). `projects_for_repo` reads the map first and the code bindings second; with paths
given, a mapping whose prefixes cover them wins. Routes: `GET|POST /projects/{id}/repositories` and
`DELETE /projects/{id}/repositories/{rid}` (a planner of the project), and `GET /repositories/projects?repo=&path=`
(the projects the caller may see). MCP: `find_projects_for_repo`, `link_repository`. Screen: a "Repositories" tab in
the project's Integrations workspace. `delete_project_cascade` removes the rows.

### 2.4 Isolation

With the link off (or the gate off), canopy behaves exactly as it does without this document's link:

- the profile, knowledge and learning-suite routes answer 409 `learning_suite_off` (403 `feature_disabled` with the
  gate off); the handshake answers standalone and stores nothing;
- the profile editors, the learning-suite admin card and the knowledge panels are hidden;
- the work brief has no `learning` block, and `get_workspace_context` reports the mode as standalone
  (`"learning_suite": {"mode": "standalone"}`), which the skills read to follow their standalone steps;
- the feature lifecycle (§4) works, because no exit check needs a record only the suite makes;
- the suite's vocabulary and the profile's validator are imported only by the link's routes and the brief's block.

`backend/tests/test_learning_suite_isolation.py` holds these, and each later pull request adds its own cases.
Switching the link off keeps every record already made: features, specs, decisions, links and references stay;
profiles are kept and hidden; knowledge entries are kept and hidden.

---

## 3. Development profiles (C1)

### 3.1 The record

A profile says which of the suite's kits review a scope's work and how hard (the umbrella's §7.1). One table, scoped
polymorphically like the risk register, so the core models stay untouched:

| `DevProfile` | |
|---|---|
| `scope_level`, `scope_id` | `project`, `feature` or `task`, and its id; unique together |
| `effort` | `light`, `medium` or `heavy`, or unset |
| `stages` (JSON) | a level per stage, such as `{"review": "heavy"}` |
| `kits` (JSON) | the kits allowed, or unset for every kit the suite's routing picks |
| `skip` (JSON) | names from the suite's vocabulary: kits, `<kit>.<lens>`, concerns, dimensions, `path:`, `component:`, `source:`, `stage:` |
| `lead` | a kit, or unset |
| `minimum` (JSON) | the floor: a level, or a level per stage |
| `required` (JSON) | names a lower level may not skip |
| `verify_on` (JSON) | where the suite's verify starts the application, in order: a repository's target names, or `anywhere`, `machine:<name>`, `url` (the umbrella's §7.6); canopy checks the form, the suite resolves the targets |
| `note` | why, in a line |
| `updated_by_user_id` | who changed it last (with `updated_at` from the mixin) |

Every value is a token, so a profile can stand in a brief's `policy` section (§3.4). A level or a vocabulary name
keeps its form: a letter or digit, then letters, digits, `-` and `_`, up to 64 characters (`<kit>.<lens>` joins two,
`source:` and `stage:` prefix one). A `path:` or `component:` value is at most 200 characters of
`[A-Za-z0-9._/*@+-]`, and a `verify_on` target a name or `machine:<name>`. A list holds at most 64 entries and a map
64 keys; the note is at most 200 characters. The API's schema and `dev_profile.validate` refuse anything else (422);
the forms are in `app/models/learning.py`.

Deleting a project, a feature or a task deletes its profile (`cascade.py`).

### 3.2 The resolver

`app/services/dev_profile.py`, pure:

- `validate(profile, vocabulary)` lists unknown names, a `kits` list that leaves out a `required` kit, and a level
  below a `minimum` set at the same scope.
- `resolve(layers)` combines task, feature and project, most specific first, as the umbrella's Appendix A.7 sets
  out: the effort from the most specific layer that sets it, a stage's own entry beating the plain effort at the same
  layer; `kits`, `lead` and `verify_on` from the most specific layer that sets them; `skip` added up; the floor as the
  highest `minimum` per stage and every `required` name. A choice below the floor is a violation when it was made at
  the floor's level or a more specific one, and is raised to the floor when made at a less specific one. The answer
  carries `effective`, `from` (each value's level), `violations` and `raised`.
- The suite places these layers between its own (the command and the session above, the repository and the install
  below), so `GET …/dev-profile/effective` answers with the layers as well as canopy's result (the umbrella's
  Appendix A.2).

The test cases (layers in, profile out; one profile in, its problems out) are the contract's first file, the learning
repository's `tools/canopy/profile_cases.json`, copied to `backend/tests/data/profile_cases.json` and run by
`tests/test_dev_profile.py`. The suite runs the same file, so the two resolvers cannot drift.

The suite's run applies one rule more than the contract (L-1, as built: the umbrella's §17 and its Appendix A.7): a
required concern also protects the lenses that carry it, and the kits that hold them, and a required lens brings its
kit in, with the same level rule. The suite knows each lens's concerns; canopy does not yet, so a profile canopy
accepts can still be refused or adjusted when the suite runs it, and the suite says why. Folding the rule into the
contract (the handshake carrying each lens's concerns, new shared cases, and this resolver applying it) is a
follow-up for L-2 and C2.

### 3.3 Who may set what

| Scope | May set it | Notes |
|---|---|---|
| project | a planner of the project (`ensure_project_editable`) | the only scope whose floor binds every feature and task in it |
| feature | the feature's owner, or a planner | may raise the floor, never lower the project's |
| task | a planner, or the task's assignee when a contributor (not a viewer) | the assignee may change anything above the floor, and not the floor itself |

A write that goes below a floor set above it is refused with 422 `below_floor`, naming the floor and where it was
set. A session's run below the floor is the suite's `--below-floor` waiver; canopy records it as a `WorkEvent`
(`profile_waived`) on the task, and the retrospective counts it. A waiver is recorded by a contributor who plans the
project, is the task's assignee or holds the task's active claim (the same person and token that claimed it). An agent
token scoped to some projects (`project_ids`) writes a profile or a waiver in those alone (403 `not_permitted`). An
agent token may set a feature's or a task's
profile above the floor when its issuer may (the suite's `feature profile`, connected); a project's profile and every
floor (`minimum`, `required`) are people-only, and a session stages a change to them as a proposal item
(`dev_profile`, §10.3), which a person applies. Routes: `GET|PUT|DELETE` on `/projects/{id}/dev-profile`,
`/lifecycle/features/{id}/dev-profile` (from C2) and `/tasks/{id}/dev-profile`,
`GET /tasks/{id}/dev-profile/effective` and `POST /tasks/{id}/dev-profile/waivers`. MCP: `get_dev_profile`,
`set_dev_profile`, `record_profile_waiver`.

### 3.4 The brief's learning block

When the link is connected, `work_brief.build_brief` adds two sections (`work_brief.learning_sections`). `learning`
is labelled `policy`: people with planning rights wrote the profile and canopy wrote the rest, and it holds only a
profile's tokens (§3.1) and canopy's own words. `learning_content` is labelled `content`: each layer's note and the
link to the suite's knowledge home (the key stays `rulebook`), which a session's handshake sets, sanitised and cut
like the brief's other content. The effective profile is resolved against the merged vocabulary (§2.2), so a
required kit bound in another session, kept from an earlier handshake, is still added.

```json
{"learning": {"trust": "policy",
  "profile": {"effective": {"effort": "medium", "stages": {"review": "heavy"}, "kits": ["frontend", "ux"]},
              "from": {"effort": "project PAY", "stages.review": "feature PAY-F3", "kits": "task PAY-43"}},
  "feature": {"key": "PAY-F3", "stage": "build", "story": "S-3", "criteria": ["AC-3.1", "AC-3.2"]},
  "run": "/deep-context:feature build S-3"},
 "learning_content": {"trust": "content",
  "notes": [{"from": "project PAY", "text": "Card data is in PCI scope."}],
  "rulebook": "<the knowledge home's link>"}}
```

`run` comes from the contract's map of roles to the suite's commands (`suite_vocabulary.role_commands`), under the
hub's name the last handshake sent (`deep-context`, or `review-context` from a suite before its 0.37.0; §16.21): the
implementer's brief and check, the reviewer's review, and QA's "`/deep-context:feature <the feature's key>`, then
the story's verify: verify where S-<n>, vplan draft S-<n>, verify start S-<n>, verify report" (the suite's verify
since 0.22, a story's verify under a canopy claim since 0.25; §16.18). The verify takes the feature's key and the
story's `S-<n>`, so QA's is named only for a task that delivers a story of a feature, and only when that story and
feature are the brief's own: the task delivers a story of the spec it implements (`specs.story_of_task`, the brief's
`intent.story`), and that spec belongs to the feature the brief names (`lifecycle_service.feature_for_profile`, its
`intent.feature`; none while `planning.lifecycle` is off). Any other QA task gets `run` null, and the session verifies as canopy's `verifying-changes` skill says
(`work_brief._suite_command`). The `learning` block is capped at 1 KB: past that it leaves out the skips and the kits
first, then the rest of the detail, names what it left out (`omitted`) and points at `get_dev_profile` (`"more"`).
`fit_to_budget` never cuts either section.

---

## 4. The feature lifecycle (C2)

### 4.1 Concepts

A **feature** is the unit between a project and its tasks: one idea, its requirements, its technical design, its
plan, its stories, and what was learned. It moves through nine **stages**: `idea`, `requirements`, `design`, `plan`,
`build`, `review`, `verify`, `release`, `learn`. Its **state** is `active`, `paused`, `closed` or `abandoned`. Each
stage has **exit checks**, computed from records and never stored. A feature is optional: a fix or a refactor stays a
plain task. The gate is `planning.lifecycle` ("Feature lifecycle"), in the `planning` group.

The name: "Feature" on screen, `ProductFeature` in code, routes under `/lifecycle`, because canopy's code and API
already use "features" for gates (`FeatureFlag`, `GET /features`, `useFeatures`). The admin page now titled
"Features" becomes "Feature gates".

### 4.2 The record and its history

| `ProductFeature` | |
|---|---|
| `project_id`, `number`, `key` | `key` is `<PROJECT>-F<n>` from a new `Project.next_feature_number`; unique |
| `title`, `idea`, `for_whom`, `why_now` | the idea, in the owner's words (`Text` for the long ones) |
| `size` | `xs`, `s`, `m`, `l` or `xl`, a guess |
| `stage`, `state` | VARCHAR, validated by `LifecycleStage` and `FeatureState` |
| `stage_entered_at`, `closed_at` | for the measures |
| `owner_engineer_id` | the accountable person, as on projects and initiatives |
| `epic_task_id` | the epic (a summary task) once the plan has made it, or once a sync has brought it back |
| `outcome_id` | the bet it serves, if any |
| `source_kind`, `source_label`, `source_url` | where the idea came from, as on proposal items |

Columns added elsewhere: `Spec.feature_id`, `DraftPlan.feature_id` and `ArchitectureDecision.feature_id` (an ADR made
in the feature's design stage), all nullable. `DocLink.entity_type` accepts `feature`. A feature's stories are its
spec's stories (§5.1); its tasks are their tasks and the epic's children.

`FeatureStageEvent` records every move: `from_stage`, `to_stage`, `at`, the actor (`actor_kind`, `user_id`,
`agent_token_id`), `reason`, the checks as they stood (JSON), what was waived and by whom, and the source (UI, API,
MCP, system). **`lifecycle_service.record_stage` is the only writer of `ProductFeature.stage` and `state`**, as
`workflow.record_transition` is of a task's status (`tests/test_lifecycle_single_writer.py`).

### 4.3 Exit checks

`app/services/lifecycle.py` is pure, like `stage_policy.py`: it takes the feature's inputs (assembled by
`lifecycle_service.load_inputs`) and returns each check with its status (`pass`, `fail`, `n/a`), a line of detail and
its evidence links. Each check has a class, which decides what a failing check does at each effort:

| Class | What it is | light | medium | heavy |
|---|---|---|---|---|
| `record` | a record exists or is complete (a guardrail) | shown | shown | blocks until a person waives it |
| `approval` | a person's approval of a document or a sign-off | not asked; noted as not asked | asked; the stage waits for the approval or a "go on", recorded as a waiver | blocks until approved |
| `door` | a one-way decision | blocks | blocks | blocks |

A `door` cannot be waived: the decision is accepted, rejected or reclassified by a person. The effort of a check is
the effort of its stage in the feature's effective profile. Standalone (the link off, so no profiles), every feature
runs at medium; a canopy-only strictness setting is left out (§18).

| Stage | Checks (class) |
|---|---|
| idea | `owner_set` (record), `problem_stated` (record), `outcome_named` (record: an outcome linked, or "none" said) |
| requirements | `prd_registered` (record), `stories_have_criteria` (record), `criteria_verifiable` (record: each has a `verification`), `spec_approved` (record), `prd_approved` (approval) |
| design | `design_registered` (record), `criteria_mapped` (record: each criterion has a `design_ref`), `components_known` (record), `one_way_decisions_accepted` (door), `design_approved` (approval) |
| plan | `plan_finalised` (record), `stories_have_tasks` (record), `profiles_resolve` (record; `n/a` standalone) |
| build | `stories_built` (record: each story's task has a pull request linked and a hand-off) |
| review | `stories_reviewed` (record: each story's latest review is `pass` or `concerns`) |
| verify | `qa_reported` (record), `criteria_met` (record: met, or waived with a reason), `qa_signed_off` (approval: the validation report approved, or the Sign-off gate passed) |
| release | `stories_done` (record: each story's task done; the M4 trials, §16.17), `deployed` (record: a deploy in the activity feed after the stories' merges, at the time it happened), `release_notes` (record), `rollback_written` (record, heavy only: a `runbook` linked) |
| learn | `feature_record` (record), `retro_done` (record: a retrospective linked, or skipped with a reason), `outcome_check_set` (record) |

Where a check speaks of stories and the feature's spec has none, it reads the feature's tasks (the epic's children)
instead, so a feature works without stories, and before C3 adds them. `criteria_mapped` reads a field C3 adds, and
is `n/a` until then.

### 4.4 Moving a feature

- **Forward, by a person or a session:** `POST /lifecycle/features/{id}/advance` with an optional target, `waive` (a
  check and a reason each), `go_on` and a note. canopy evaluates the current stage's checks: a pass moves it; a
  failing check that does not block is recorded in the event; a blocking one answers 409 `exit_checks_failing` with
  the list. Waiving a blocking check is people-only (`HumanOnly`). `go_on` answers an `approval` check at medium only,
  and may come from a session whose person said so in the chat. Skipping stages needs each skipped stage's checks
  waived with a reason.
- **Forward, by canopy:** build, review and verify follow the stories. `lifecycle_service.on_story_event`, called
  after a hand-off, a review, a QA report or a board move, moves the feature from plan to build when its first story
  starts, from build to review when every story is built, and from review to verify when every story is reviewed.
  These moves are the system's (`actor_kind = system`), through `record_stage`.
- **Back:** `POST …/reopen` with a target stage and a reason, by the owner, a planner or a session (a reopening is
  reversible). A story that verify sends back does not move the feature: the cockpit shows "verify, with S-2 back in
  build".
- **State:** `POST …/state`: pausing and resuming by the owner or a planner; closing from learn when its checks pass,
  by them or a session; abandoning, people only.

Who may move a feature: its owner and the project's planners, and sessions acting for them, through the access rules
of `app/services/access.py`.

### 4.5 Ideas from signals

A new proposal entity, `feature` (create and update; the fields of the idea, the owner and the outcome), lets the
signal harvester stage an idea it found in a thread or a meeting. A person applies it from the review queue, which
makes the feature in its `idea` stage. Any contributor who can see a project may also add an idea directly, as anyone
may raise a blocker.

### 4.6 Documents and their stages

`DocStage` gains `verify`. `DocKindDef.stage` is VARCHAR(16), so this is an enum member and no migration. New
built-in kinds in `doc_kinds.BUILTIN_KINDS`: `review` (build), `validation_report` (verify, expected),
`feature_record` (learn, expected), `rulebook` (learn) and `knowledge` (learn). The built-in `qa` ("QA plan") moves to
`verify` on new installs; an existing install keeps its stage, which a planner can change. The cockpit shows, per
stage, the kinds it expects and those present: `prd` for requirements, `tech_design` for the design,
`validation_report` for verify, `release` for the release, `feature_record` for learn. Since the suite's 0.29 its
knowledge sheet, once registered as a document of kind `knowledge`, is the home a shared knowledge index pushes from
(§7); the suite registers none itself yet (§18, ask 13). `rulebook` is kept for a catalog from before 0.29.

### 4.7 Alerts and notifications

`alerts.py` gains three kinds: `feature_waiting` (an approval asked longer ago than the project's
`decision_sla_hours`), `feature_stalled` (in one stage beyond the team's 85th percentile for it, once five features
have passed that stage), and `criteria_unmet_at_release`. The outbound notifications (`integrations.outbound`) send
`feature_waiting` to the people who may decide, as they do for gates today.

### 4.8 Screens

- **The lifecycle board:** a new tab in the project's Execution workspace, key `lifecycle`, labelled "Features"
  (`lib/projectNav.ts`, gated `planning.lifecycle`): a column per stage, a card per feature with its checks at a
  glance, the oldest wait on a person and its stories' progress; "+ Idea".
- **The feature cockpit,** `/projects/:projectId/features/:featureKey`: the stage strip with the checks and their
  evidence; the idea and the outcome; the profile (connected); the requirements (the PRD's state, the spec by story);
  the design (the document, the decisions, the components); the plan (the draft or its tasks, the schedule); the
  delivery (the stories on the board, pull requests, reviews, QA reports); the release; the learning (the record, the
  retrospective, the lessons); the history; and the next step, in words a person or a session can act on ("verify
  runs on workstation: open a session there").
- **The initiative cockpit:** a strip of its features by stage.
- **The review queue:** `feature` items read "New idea"; nothing else changes there, because document approvals, ADRs
  and gates are already reviewed in it.

---

## 5. Requirements as records (C3)

### 5.1 Stories on a spec

A feature has one spec (`Spec.feature_id`): its problem, context and out-of-scope, as today, now with **stories**.
Requirements exist before any task does, so a story is a record of its own, linked to its task once the plan makes
one:

| `SpecStory` | |
|---|---|
| `spec_id`, `ref` | `ref` is the feature-local id (`S-2`); unique together |
| `title`, `narrative` | "As a … I want … so that …" (`Text`) |
| `priority` | `must`, `should` or `could` |
| `sort_order` | |
| `task_id` | the story's task, once it exists |
| `draft_task_id` | the draft task that became it |

A spec without stories works as it does today.

### 5.2 Criteria: a story, a reference, evidence and a history

`SpecCriterion` gains:

| Column | |
|---|---|
| `story_id` | the story it belongs to; unset means feature-wide (the suite's story 0: performance, security, accessibility) |
| `ref` | `AC-2.1`; unique per spec |
| `kind` | `functional` or `non_functional` |
| `priority` | as the story's, or its own |
| `design_ref` | where the design meets it (a section, a decision `D-1`); `criteria_mapped` reads it |
| `evidence_url`, `evidence_note`, `case_refs` (JSON) | what showed the verdict: a link (an evidence folder, a report), a note, the validation cases (`V-3`) |
| `verified_at`, `verified_by_kind`, `verified_by_user_id` | who set the verdict, and when |

`CriterionEvent` keeps each change of verdict (from, to, evidence, note, actor, claim, source).
**`specs.set_criterion_status` becomes the only writer of `SpecCriterion.status`** and appends the event; the existing
update route and `update_spec_criterion` go through it (`tests/test_criterion_single_writer.py`).

**`criteria_met`, per story.** The stage policy's `criteria_met` check reads, for a task whose spec has stories, the
criteria of the story whose `task_id` is that task. Feature-wide criteria are checked at the feature's verify stage,
not at each story's sign-off. For a spec without stories it reads every criterion, as today; a test pins both.

Routes, beside the specs router's `/specs/{id}/criteria` and `/criteria/{id}`: `POST /specs/{id}/stories` and
`PATCH|DELETE /spec-stories/{id}` (planner-gated, as spec writes are); the criterion create and update accept the new
fields; `POST /criteria/{id}/evidence` (contributor-writable, as verdicts are today); `GET /criteria/{id}/history`.
MCP: `add_spec_story`, `update_spec_story`, `record_criterion_evidence`, and `add_spec_criterion` with the new
arguments.

### 5.3 Draft plans: stories, dependencies, profiles, finalise and delegate

- `DraftPlan.feature_id`, and `DraftTask.story_id` (the spec story it delivers) and `DraftTask.profile` (JSON, a
  profile for the task it becomes, used only when the link is connected). A draft task's profile is checked as a
  scope's own is: only the problems a write adds over its current profile are refused (`drafts.check_profile`, 422
  `invalid_profile`; a create has none, so every problem counts), so a profile sent back unchanged is kept (§16.18).
- **Draft dependencies.** `DraftDependency` (predecessor, successor, type FS/SS/FF/SF, lag) between draft tasks;
  `POST /draft-plans/{id}/dependencies`, `DELETE /draft-dependencies/{id}`; MCP `add_draft_dependency`.
- **Finalising a native plan** (`materialize_native`) also sets each story's `task_id`, the task's `spec_id` (the
  feature's spec), the feature's `epic_task_id`, the dependencies as `Dependency` rows, and the task's `DevProfile`
  from the draft task's profile; then replans, as now.
- **Finalising a mirrored plan** pushes content as now. When the next sync brings the issues back,
  `draft_sync.reconcile_synced_plans` (called by the tracker engine after a sync, beside its replan) matches them by
  the stamped external ids and makes the same links: stories to tasks, specs, the epic, dependencies (canopy's own,
  never tracker links) and profiles.
- **Finalise and delegate.** `POST /draft-plans/{id}/finalize` gains `delegate` and `open_intake`: the story tasks are
  marked for agents (`Task.delegation`) and the project's intake set to `on`, in the same people-only action. For a
  mirrored plan, the delegation is applied when the reconciliation links the tasks — only to the draft tasks as the
  person finalised them, and as the person may then (§16.5).

### 5.4 Client references

So that a session can send a record twice without making two, the create routes the suite uses take an optional
`client_ref`: a feature, a spec, a spec story, a criterion, a proposed ADR, a draft plan, a draft task and a draft
dependency (registering a document already deduplicates by its address), and, from contract 2.2, a post on a
decision's thread (`comment_adr`: the suite's review comment, sent once whatever the retries; §16.13). `ClientRef` keeps (`namespace`,
`entity_type`, `ref`) unique, with the record's id and who made it; a create whose reference exists answers 200 with
the existing record and `"existing": true`. The namespace is the caller's (`learning-suite`); nothing in the table is
specific to the suite, and any agent may use it. Deleting a record deletes its references (`cascade.py`).

---

## 6. The queue, connected (C4)

What the agent work queue (AGENT_EXECUTION) gains so that the suite can work it, as the umbrella's L-8 does. canopy's
own `task-implementer`, `change-reviewer` and `qa-verifier` stay as they are, for standalone use.

### 6.1 A template for a feature's stories

`policy_template.py` gains a second template beside Appendix A's, for the columns a feature's stories move through.
Every check in it exists today (`stage_policy.CHECKS`); claim-time checks are marked "claim":

| Column | Worked by | Hands off | Checks on entering |
|---|---|---|---|
| Backlog | | | |
| Ready | | | `spec_approved`, `dependencies_done`, `no_open_blockers` |
| Build | implementer | `handoff` | `dependencies_done`, `no_open_blockers`; a plan checkpoint, required (as built, §16.7) |
| Review | reviewer | `review` | `artifact` (handoff), `pr_linked`, `plan_approved`; claim: `distinct_actor` (implementer, by session) |
| Verify | QA | `qa_report` | `verdict` (review: pass or concerns); claim: `distinct_actor` (implementer, by session) |
| Sign-off | a person | | `verdict` (qa_report: pass or concerns, as fixed after the review, §16.9), `criteria_met` |
| Done | | | `pr_linked` (merged), observed through the GitHub connection on the sync's own match (§6.4) |
| Cancelled | | | |

The checks are the same at every effort: the effort changes the work behind them (a light review is still a review).
A story whose profile skips a stage (`stage:review`) is moved past that column by a person, whose move is not refused
by checks meant for agents (AGENT_EXECUTION's D4). Applying the template is the existing people-only policy write,
for a project's columns or a team's (`apply-template` with `template: feature-stories`). Build's checks and its plan
checkpoint were added in the build (§16.7). Review and Verify are open to anyone with an engineer record (`claimants:
{also: contributors}`), so another person can do them; a project that applied the template earlier keeps what it
stored. A mirrored project takes the template's policies on its tracker's statuses (USER_FLOWS §AE9).

### 6.2 Distinctness by session

`distinct_actor` compares agent tokens today, so one person whose plugin carries one token is the same actor in every
session, and a review of their own build is refused. The check gains a parameter, `by`: `token` (today's rule, and
the default) or `session`, under which two claims with different session references are distinct even under one
token. The template above uses `session` (the umbrella's E9), because one person works every role.

A result by session rests on the sessions' word: canopy observes tokens, and a session reference is what the
plugin says. So a by-session result is **attested**, not observed — it shows among what a session stated, and its
label says so ("the same person, a separate session (as the sessions say)"); by token stays observed. A team that
wants canopy's own observation sets `by: token` and gives each role a token of its own (as fixed after the review,
§16.9).

A claim's session reference is `WorkClaim.session_ref`, which the plugin filled only from `CANOPY_SESSION_REF`, set
by runners, until C1. Interactive sessions get one too (built in C1): Claude Code starts the plugin's server, one per session over stdio, with
the session's id in `CLAUDE_CODE_SESSION_ID`, and the server sends it with each claim when `CANOPY_SESSION_REF` is unset
(seen in the umbrella's M0). The stamp is always the server's own, from its environment, never a value a tool call
passed. A clear starts a new session id while the server keeps running; the SessionStart hook after a compaction or a
clear passes the current one (`"input": {"session_id": "${session_id}"}`), and the server keeps it only to recognise
its own claims and remind the session of them. So a clear stays the same session for distinctness: a clear is not a
fresh pair of eyes. A hook of type `mcp_tool` cannot run when a session starts or resumes. A per-caller server, which
serves many sessions, sends none. With no reference on either claim, `by: session` falls back to the token rule and
says so; a person can then give the reviewer session a second token from the Agent Setup tab, as teams do today.

A claim knows every session that worked under it (`WorkClaim.session_refs`, at most 20): each claim-bound call
carries the session's reference, and a held claim handed back to another session records it. By session, the asking
session is compared with every reference on every claim of the compared role in the current round, so a session that
was handed another session's build cannot review it. By either rule it is also compared with every hand-off of that
role, in any round and whether or not a person had to approve it: on a task sent back and rebuilt by someone else,
the first builder's code is still in the work, so they are not distinct. The refusal says who can claim it. A held claim goes back to a session only once the stage's
claim-time checks pass for that session, as a fresh claim would.

Each review, QA report and gate shows how distinct its actors were: "a different person", "a different token", "the
same person, a separate session", or "the same session" — the weakest over every hand-off before the review, with
the latest one's id. The check, the queue and the labels work standalone too:
they read claims and tokens, nothing of the suite.

### 6.3 Provenance and citations

`TaskArtifact.data` carries a `provenance` object and a `citations` list (the umbrella's Appendix A.4: the suite's
version, the profile used, what was skipped and waived, the subagents' reasoning effort, the cross-validation counts,
the distinctness). canopy checks their shape when the link is connected and shows them on the artifact. The
citations stay in their own field (a review's `checked` is the session's own list). While connected, the
traceability ledger (USER_FLOWS §G8) reads the citations of every artifact of the work — plan, hand-off, review, QA
report: a review that cites an ADR counts as having checked against it, and every citing artifact is listed
(`cited_by`). Standalone it reads `checked` alone, so nothing of the suite's shows or counts. The ledger matches a
decision in the form canopy prints (`ADR-0012`, in `traceability_service._mentions`) and unpadded (`ADR-12`), at most
nine digits, so a citation typed by hand counts as well and no stored text can make it fail.

**What the suite cites** (as of 0.34.2, `suite_vocabulary.check_citations`). No form is required: any printable
reference is kept. The suite sends:
- a knowledge pack's item, its own house rule, as `[ORG:<pack>.<item>]` (`[ORG:pay.web.clickable-roles]`), read from
  a finding's refs and its `ORG:` check;
- canopy's own rules as `DR:<key>`, the agreed form, from 0.34.2 (§16.19): the key comes from the entries the
  review's plan gave, else from the canopy pack's `canopy_key` cell. A canopy rule whose key the suite does not know
  (its project's pack dropped since the review, say) keeps the form 0.34.1 sent for every one,
  `[ORG:canopy.<project>.<slug>]`, from the read-only pack it makes of `list_rules` (§16.18), which canopy does not
  map back to a key;
- a decision as `ADR-<n>`, a criterion as `<feature>:AC-<n>.<m>` (`PAY-F3:AC-1.2`), a proposed decision as
  `<feature>:D-<n>` (`PAY-F3:D-2`), and a file it read as `CTX:<path>`.

The badge on a citation (`citationKind` in `lib/provenance.ts`, its hover title) reads `DR:` and `[ORG:canopy.…]` as a
rule, `<feature>:D-<n>` as a decision, and any other `[ORG:` as an organisation's source. A review finding's note,
which canopy's rule suggestions read, names up to five of the house rules it cites as `[ORG:<id>]` from 0.34.2
(`<finding id> [ORG:a] [ORG:b]: <title> (<verified>)`), never as `DR:`, so a note that cites a rule is left out
there (§7).

### 6.4 A hand-off's pull request

`pr_linked` reads the `PullRequest` rows whose `task_id` is the task, and before C4 only the GitHub sync set that,
when a pull request's title or branch names the task's key. `submit_work(pr_url=…)` now links it as well, as the
session's word until the sync corroborates it (as fixed after the review, §16.9):
- The address must name a pull request in one of the project's repositories (the repository map, else its GitHub
  code bindings); otherwise nothing is linked (`repository_not_in_project`). The cached `PullRequest` for its
  repository and number gets the task, or a row made from the address does, its state unknown until the sync sees
  it. A pull request another task has is never taken.
- The row says why it is the task's (`link_basis`): `keys`, the sync's own match by the task's key, or `named`, a
  hand-off's word. Keys win: the sync upgrades a named link whose keys name the task, and moves one whose keys name
  another task, recording the move on both.
- A named link satisfies a bare `pr_linked`, so Review can start. A state (`open`, `merged`), the checks that read
  the pull request and the merged-ahead rule need a `keys` link; a named link never moves a card.
- The checks read the pull request the latest hand-off named, when it is the task's, else the task's latest
  `keys`-linked one (`policy_service.checked_pull_request`).
The answer says what was linked; the dry run (`check_advance(pr_url=…)`) and a refused hand-off say what would be
(§16.7).

### 6.5 QA cases set their criteria

A `qa_report`'s cases name a criterion, by `criterion_id` or `criterion_ref` (`AC-1.2`), and a result (`pass`,
`fail`, `skipped`). canopy now sets each criterion through `specs.set_criterion_status`: pass to met, fail to unmet,
skipped unchanged, with the report as the evidence (its note names the report, its revision and the task) and the
claim in the criterion's history. The Sign-off column's `criteria_met` then reads what QA found. A case may name the
task's own criteria and the spec's feature-wide ones (a story-less spec's are all the task's); a person's waiver
stays, and a pass never overturns another task's failed verdict. The answer says whether the verdicts were kept
(`kept`), as `pr_link` does (§16.7, §16.9).

### 6.6 The profile on a claim

`WorkClaim.profile` (JSON) records the effective profile when the claim is made, so the measures can say what effort
each piece of work had, and a run below the floor is visible beside the `profile_waived` event. It is kept only while
the link is connected, as provenance is.

---

## 7. The knowledge index (C5)

canopy indexes what the suite knows, so that a component, a decision or a project shows it, and links to it. Titles
and links, never content, and never one row per fact. Since the suite's 0.32 what it knows is its review store's packs
and items (§1); the forms below are those it pushes at 0.34.2 (§16.18, §16.19):

| `KnowledgeEntry` | |
|---|---|
| `source`, `ref` | `learning-suite` and the suite's id: an item's id (`<pack>.<item>`, such as `pay.payments.webhook-idempotency`) for a house rule or a decision check, `component:<pack id>` for a component's profile (`component:<name>` before 0.34.2), `lesson:<item id>` for a lesson (`lesson:<fact id>` for one kept at a feature's learn and not yet in the review store, with no link), `run:<repo>` for a run recipe; one entry per source, scope, home and reference, compared case-folded (`entry_key`, §16.10) |
| `kind` | `house_rule`, `decision_check`, `component_profile`, `lesson` or `run_recipe` (taken, though the suite sends none yet) |
| `title` | at most 300 characters: a rule's subject, else its item id (never its text, from 0.34.2), a component's name, a lesson's title |
| `level`, `state` | the rule's level (must-fix, should-fix, fix-when-touching, note); `active`, `proposed` (an item to verify, or disputed, in the suite's review store) or `retired`, shown `stale` by canopy on read |
| `scope_level`, `scope_id`, `scope_label` | `workspace` or `project`, and the scope's name, a scope of the suite's review store: `Global`, the workspace's, is the organisation's library packs; a repository's own packs are the scope of the project the repository map gives it (`acme/pay`) |
| `adr_id` | the decision a decision check comes from: from 0.34.2 the suite sends its key (`adr`, `ADR-<nnnn>`) on a repository's own decision checks, never on Global's, since canopy numbers decisions per project |
| `home_url`, `home_doc_id` | the entry's row in the suite's knowledge sheet (from 0.34.1), and the knowledge sheet registered as a document (kind `knowledge`) |
| `source_version`, `counts` (JSON) | the suite's version token when pushed (a 12-hex digest of the list); counts: a profile's facts and lessons, a rule's citations and waivers (0.34.1 sends none for rules; 0.34.2 sends both on every house rule and decision check, or neither: only from a team-wide read of its review log) |
| `scope_key`, `home_key`, `entry_key` | the entry's scope and home, and its identity (§16.10). Visibility is not stored: it is worked out on read from the home document, as for personal design documents |
| `targets`, `run_targets` (JSON) | a workspace entry's component names and decision key, matched per project on read; a run recipe's targets |
| `pushed_at`, `pushed_by_user_id` | |

`KnowledgeComponentLink` ties an entry to canopy components. From 0.34.2 the suite names them by canopy's id
(`component_ids`) for a confirmed pack whose `canopy_id` canopy's `list_components` lists, else by name.

- **Pushing.** `POST /knowledge/push` takes entries, retired references, the scope and its version; it upserts by
  reference within its scope and home and, when the push says it is complete for a scope, retires the scope's
  entries that no push at its version listed (as `mark_source_missing` does for complete artifact listings), so an
  empty complete push at a new version retires the scope's whole index. An entry is shown as stale while its scope
  has a newer version than the entry's. MCP: `push_knowledge_index`, `list_knowledge`.
- **Visibility.** Entries follow their home document and their owner's share (§16.22). Pushed with no home document, or
  from a personal one, they are seen only by the person who pushed them, under `design_docs.visible_clause`'s rule,
  until that person shares their index of the project in canopy, which shows its live entries to everyone who uses
  canopy; from a shared home document (the knowledge sheet, registered and shared), by whoever may see that document.
  The suite pushes with no home document, so its entries start personal to the pusher (§18, ask 13).
- **Where they show.** A component's panel, "What reviewers know" (its house rules, decision checks, profile with its
  facts count, lessons); an ADR's "Checked by" (decision checks, fitness functions, the reviews that cite it); a
  project's Governance workspace, a "Knowledge" tab (by kind, with the components without a profile, the rules never
  cited and the rules often waived, or, while no rule carries a count, that the suite has sent none yet). A
  repository's `run_recipe` entry names where its verify can run ("workstation (compose), or anywhere
  (processes)"), shown on the project's Repositories tab and at a feature's verify stage.
- **Rule suggestions hand over code themes.** `rule_suggestions.suggest` leaves out notes and findings that cite a
  rule already held (`[ORG:`: a house rule of the suite's, or canopy's own rule as the suite cites it, §6.3), and
  classifies each theme as `code` (its notes name the suite's kits or lenses, or carry a kit's finding id; never a
  path) or `process`. `suggest_rules` returns the class and each theme's `paths` (the files its findings name, the
  most common first, standalone too; §16.19); connected, the UI shows a code theme as one "for the suite's
  knowledge packs": the suite offers it at a connected feature's learn step as a proposal for the pack of its most
  common file by the review store's map (its base pack when it names none), curated in the suite (its Inbox went
  with the old rulebook; proposals are the log's Proposals tab). canopy stages only process themes as delivery-rule
  proposals.
- **Code bindings as proposals.** A new proposal entity, `code_binding` (a component, a repository, a path glob), so
  the paths the suite learns for a component reach canopy for a person to apply. From 0.34.2 the suite stages them:
  `canopy_feature.py index` offers a confirmed component pack's confirmed or auto map globs as `code_binding`
  creates, and with the user's yes `index --bindings` prints one `propose_changes` (source `learning-suite`, at most
  50 items) for a person to apply in Reviews; it never removes a binding (§16.19).

The gate is `governance.docs`, and the routes also need the link connected.

As built: §16.10, with its local run in §16.11.

---

## 8. Measures, retrospectives and traceability (C6)

As built in §16.14, with its local run in §16.15 and its review's fixes in §16.16.

- **The lifecycle's measures**, pure in `app/services/lifecycle_metrics.py`: per stage, the time spent (P50, P85);
  the waits on people (from an approval asked to its answer); rework loops (review to build, verify to build); waivers
  by check; features per stage over time. Team-level only: project, initiative and team, never a person.
  `GET /projects|initiatives|teams/{id}/lifecycle/metrics`; MCP `get_lifecycle_metrics`.
- **The retrospective** gains `retro.lifecycle_lines` beside `agent_work_lines`, and **the initiative digest** gains
  the features waiting on people and the stalled ones.
- **The feature's traceability.** `GET /lifecycle/features/{ref}/traceability` (pure `lifecycle_trace.py`): each story,
  its criteria, its tasks, their pull requests, the reviews with their verdicts and citations, the QA cases and their
  evidence; and the decisions with their fitness functions and decision checks. MCP `get_feature_traceability`; a
  "Traceability" section in the cockpit, beside the decision ledger (USER_FLOWS §G8).
- **The contract's test.** `backend/tests/test_learning_suite_contract.py` holds the contract's version equal
  wherever canopy names it: the newest of the plugin's pins (`plugin/mcp_server/tests/data/contract-<version>-calls.json`,
  whose calls `test_contract_pin.py` checks against the tools, §12.4), each pin's own version and major, the major of
  the shared profile cases, the handshake tool's text and `CLAUDE.md`. The profile's cases run through the resolver in
  `test_dev_profile.py`, as they have since C1. (The first draft loaded `plugin/mcp_server/contract/learning_suite.json`,
  a whole copy of the suite's file. That copy was never made: the pins took its place in C4.)
- **For the suite's L-9** (its release and learn stages), two additions:
  - an outcome's **check date**: `Outcome.check_at`, the alert `outcome_check_due` in the project's alerts and the
    initiative digest, and `check_at` on `add_outcome` and `update_outcome`. The learn stage then knows when to
    measure the bet;
  - **refusals as answers**: the last tools that raised on canopy's 4xx (`raise_blocker`, `link_task_to_decision`,
    `record_activity`) now answer `{ok: false, status_code, error, what_to_do}` as the others do, and the rules
    routes' 404 names its code.

  canopy stays at contract 2.2. What 2.3 should list is in §16.14.

---

## 9. Data model

### 9.1 New tables

| Table | Pull request | Keys |
|---|---|---|
| `suitelink` | C1 | at most one row; none means standalone |
| `projectrepository` | C1 | unique (`project_id`, `repo`) |
| `devprofile` | C1 | unique (`scope_level`, `scope_id`) |
| `productfeature` | C2 | unique `key`; unique (`project_id`, `number`) |
| `featurestageevent` | C2 | index (`feature_id`, `at`) |
| `specstory` | C3 | unique (`spec_id`, `ref`) |
| `criterionevent` | C3 | index (`criterion_id`, `at`) |
| `draftdependency` | C3 | unique (`predecessor_id`, `successor_id`) |
| `clientref` | C3 | unique (`namespace`, `entity_type`, `ref`) |
| `knowledgeentry` | C5 | unique (`source`, `ref`) |
| `knowledgecomponentlink` | C5 | unique (`entry_id`, `component_id`) |
| `knowledgeshare` | 2.5 (§16.22) | unique `index_key` |

### 9.2 New columns, and new members of existing vocabularies

| Table | Columns | Pull request |
|---|---|---|
| `project` | `next_feature_number` (default 1) | C2 |
| `spec`, `draftplan`, `architecturedecision` | `feature_id` (nullable) | C2 |
| `speccriterion` | `story_id`, `ref`, `kind`, `priority`, `design_ref`, `evidence_url`, `evidence_note`, `case_refs`, `verified_at`, `verified_by_kind`, `verified_by_user_id` | C3 |
| `drafttask` | `story_id`, `profile` | C3 |
| `workclaim` | `profile` | C4 |
| `suitelink` | `kits_seen` (migration `df6176ba5f82`) | for the suite's 0.34.1 (§16.18) |
| `stagepolicy` | `claimants` (JSON, migration `a7c31e9b4d20`) | contract 2.5's canopy change (§16.22) |
| `knowledgeentry` | `index_key` (migration `c9e53fbd6f42`, backfilled) | contract 2.5's canopy change (§16.22) |

New members, each stored in a VARCHAR column and so needing no migration: `DocStage.verify` and
`DocLinkEntity.feature` (C2), `ProposalEntity.feature` (C2), `ProposalEntity.dev_profile` (C1),
`ProposalEntity.code_binding` (C5), `WorkEventKind.profile_waived` (C1) and `CriterionSource.qa_report` (C4).

### 9.3 Portability

The six migrations follow `CLAUDE.md`'s rules for the three dialects:

- every new closed set is a `StrEnum` stored as VARCHAR (`native_enum=False, create_constraint=False`), like
  `ProposalEntityType`, so none of these pull requests needs a dialect-branched enum migration;
- long free text and every URL are `Text` and never indexed (`idea`, `why_now`, `narrative`, `evidence_note`,
  `evidence_url`, `home_url`, `source_url`); identifiers and indexed columns are VARCHAR with a length (`repo` 200,
  `ref` 128, `namespace` 64, a feature's `key` 32), so the unique keys above fit MySQL's index limit under utf8mb4;
- a URL is deduplicated in the service, never by a unique index on a `Text` column, as `DocReference` does;
- JSON columns use `sa_column=Column(JSON)`, as elsewhere; datetimes are naive UTC (`utcnow()`);
- added columns go through `op.batch_alter_table(…)` with the default `recreate='auto'`, with named foreign keys;
- the unique key on `speccriterion` (`spec_id`, `ref`) is over a nullable column, which all three dialects allow
  several NULLs in: criteria made before C3 keep no reference until they are edited.

Each migration is autogenerated and reviewed, and CI runs it on SQLite, PostgreSQL, MySQL and MariaDB with the
`alembic check` drift test.

### 9.4 Deleting

`cascade.py` clears the new rows child before parent:

- **a task:** its profile and its client references; `SpecStory.task_id` and `ProductFeature.epic_task_id` that name
  it are set to null;
- **a spec:** its stories and its criteria's events, before the criteria;
- **a feature** (a planner's, and only while it is an idea or abandoned; otherwise it is abandoned, not deleted): its
  stage events, its profile, its client references and its document links (`release_docs_homed_at` re-homes
  documents filed on it); `Spec.feature_id`, `DraftPlan.feature_id` and `ArchitectureDecision.feature_id` set to
  null;
- **a draft plan:** its dependencies, before its tasks;
- **a project:** its repositories, its features as above, the profiles of the project and its tasks, and the
  knowledge entries scoped to it with their component links, and its knowledge shares;
- **a component:** its knowledge links; **an ADR:** `KnowledgeEntry.adr_id` set to null.

C4 adds no table: a claim's profile is a column of the claim, deleted with it, and a hand-off's pull request is an
ordinary `PullRequest` row, cleared with the task as before.

`tests/test_cascade_delete.py` runs over the demo graph with `PRAGMA foreign_keys=ON`, so the seed holds rows of
every new table (§17).

---

## 10. Services and invariants

### 10.1 Modules

| Module | Pure | What it does |
|---|---|---|
| `learning_suite.py` | no | the link: `get_link`, `is_connected`, `set_mode`, `record_handshake`; the vocabulary's merge (`merge_vocabulary`, `current_vocabulary`, `kits_not_in_last_handshake`, pure, §16.18) and comparison |
| `suite_vocabulary.py` | yes | canopy's own vocabulary for the handshake (stages, check keys, kinds, severities, roles); the shape checks of provenance and citations |
| `repositories.py` | no | the repository map; `work_service.projects_for_repo` reads it before the code bindings |
| `dev_profile.py` | yes | `validate` and `resolve` (§3.2) |
| `dev_profile_service.py` | no | loads the layers; writes a profile with the floor's checks; records `profile_waived` |
| `lifecycle.py` | yes | the exit checks and the next step (§4.3) |
| `lifecycle_service.py` | no | `load_inputs`, `create_feature`, `advance`, `reopen`, `set_state`, `on_story_event`, `record_stage` |
| `client_refs.py` | no | `find_or_create`, for the create routes (§5.4) |
| `knowledge_index.py` | no | `apply_push`, `list_entries`, and their visibility (§7) |
| `lifecycle_metrics.py`, `lifecycle_trace.py` | yes | the measures and the traceability (§8) |

C4 adds no module. It extends `stage_policy.py` (pure: the story template, `distinct_actor`'s `by`, `distinctness`),
`suite_vocabulary.py` (pure: `check_provenance`, `check_citations`, `ROLE_STAGES`), `policy_template.py`
(`template`), `learning_suite.py` (`artifact_fields`, `hide_artifact_fields`), `ingest.py` (a hand-off's pull
request), `work_service.py` (QA's criteria, distinctness on artifacts and gates, a held claim by role),
`work_brief.py` (`claim_profile`) and `traceability_service.py` (`ADR-12`).

### 10.2 Single writers

| What | Its only writer | Pinned by |
|---|---|---|
| `SuiteLink.mode` | `learning_suite.set_mode` | `tests/test_learning_suite_link.py` |
| the handshake's fields on `SuiteLink` (`kits_seen` too, §16.18) | `learning_suite.record_handshake` | the same |
| `ProductFeature.stage` and `.state` | `lifecycle_service.record_stage` | `tests/test_lifecycle_single_writer.py` |
| `SpecCriterion.status` (a QA report's cases too, C4) | `specs.set_criterion_status` | `tests/test_criterion_single_writer.py` |
| `KnowledgeEntry` rows | `knowledge_index.apply_push` | `tests/test_knowledge_index.py` |
| `KnowledgeShare` rows | `knowledge_index.share_index` and `_end_share` | `tests/test_knowledge_index.py` |

The existing single writers keep their fields: `workflow.record_transition` a task's status, `work_service` the
claims (a claim's profile too, set once when it is made, C4), `gates.py` the gates, `design_docs.approve` a
document's approval, `sprint_service.record_membership` a sprint's members. The lifecycle writes none of them: a
feature follows its stories and never moves them.

`on_story_event` runs in the transaction of what caused it. `workflow.record_transition` calls it after a task's
status changes (a no-op for a task outside a feature, so what the status's single writer writes is unchanged), and
`work_service` after an artifact is added. A mirrored story moved in Jira therefore moves its feature through the
inbound sync, as a native one does through a board move.

### 10.3 Proposal entities

Three new members of `ProposalEntity`; `proposalitem.entity_type` is VARCHAR, so no migration:

| Entity | Actions | Fields | Applied through |
|---|---|---|---|
| `feature` | create, update | `title`, `idea`, `for_whom`, `why_now`, `size`, `owner_engineer_id`, `outcome_id`, the source's fields; never `stage` or `state` | `lifecycle_service.create_feature` (in `idea`), or its update |
| `dev_profile` | update | the profile's fields, for a project, a feature or a task | `dev_profile_service.write`, with the floor's checks |
| `code_binding` | create | a component, a repository or a connection, a path glob | the path behind `POST /architecture/code-bindings` |

Each gets its entry in `_ALLOWED_FIELDS` and its branch in `_apply_item`, and the review workspace its wording in
`lib/proposals.ts`. None of them changes the schedule, so the preview needs no twin in `stage_items`, and
`tests/test_proposal_preview.py` gains a case with them staged. A `feature` item needs `planning.lifecycle`; a
`dev_profile` item is staged only while the link is connected, and applying one after the link is off answers 409
`learning_suite_off`. `dev_profile` items are checked one after another, each against the profiles the items before
it leave, as apply writes them (§16.1).

### 10.4 The brief and the workspace context

- `work_brief.build_brief` adds the `learning` block and the `learning_content` section when connected (§3.4). Standalone too, a story's task names its
  feature and its story, and the spec section groups the criteria by story.
- `get_workspace_context` gains `learning_suite` (the mode, the reason when standalone, the contract's version, the
  link to the suite's knowledge home) and, for each project, its features by stage with the number waiting on a
  person.

---

## 11. REST API

| Route | Who | Gate | PR |
|---|---|---|---|
| `GET /integrations/learning-suite` | any signed-in user | `integrations.learning_suite` | C1 |
| `PUT /admin/learning-suite` | an admin; people-only | the same | C1 |
| `POST /integrations/learning-suite/handshake` | any signed-in caller, agent tokens included | the same | C1 |
| `GET\|POST /projects/{id}/repositories`, `DELETE /projects/{id}/repositories/{rid}` | read: who sees the project; write: its planners | core | C1 |
| `GET /repositories/projects?repo=&path=` | any signed-in caller; the projects they see | core | C1 |
| `GET\|PUT\|DELETE /projects/{id}/dev-profile`, `/tasks/{id}/dev-profile` | §3.3 | the link | C1 |
| `GET /tasks/{id}/dev-profile/effective` | who sees the task | the link | C1 |
| `POST /tasks/{id}/dev-profile/waivers` | a contributor who plans the project, is the task's assignee or holds its claim (§3.3) | the link | C1 |
| `GET\|POST /projects/{id}/features` | read: who sees the project; add an idea: any contributor | `planning.lifecycle` | C2 |
| `GET\|PATCH /lifecycle/features/{ref}` (an id or a key) | read: who sees it; edit: its owner or a planner | the same | C2 |
| `POST /lifecycle/features/{id}/advance`, `/reopen`, `/state` | §4.4 | the same | C2 |
| `GET /lifecycle/features/{id}/history` | who sees it | the same | C2 |
| `GET\|PUT\|DELETE /lifecycle/features/{id}/dev-profile` | §3.3 | the same, and the link | C2 |
| `GET /initiatives/{id}/features` | who sees the initiative | the same | C2 |
| `POST /specs/{id}/stories`, `PATCH\|DELETE /spec-stories/{id}` | planners | `governance.specs` | C3 |
| `POST /criteria/{id}/evidence` | contributors | the same | C3 |
| `GET /criteria/{id}/history`, `GET /specs/{id}/history` (a page: `limit`, `cursor`) | any signed-in caller | the same | C3 |
| `POST /draft-plans/{id}/dependencies`, `DELETE /draft-dependencies/{id}` | planners | `planning.draft_plans` | C3 |
| `POST /draft-plans/{id}/finalize`, with `delegate` and `open_intake` | a person, as today | the same | C3 |
| `POST /projects\|teams/{id}/workflow/apply-template`, with `template` | a person, as today | `ai.stage_policy` | C4 |
| `POST /knowledge/push` | §15 | `governance.docs`, and the link | C5 |
| `GET /knowledge`, `GET /architecture/components/{id}/knowledge` | entries as §7 shows them | the same | C5 |
| `GET /knowledge/indexes`, `POST /knowledge/shares`, `DELETE /knowledge/shares/{id}` | an owner shares an index (§16.22); the two writes are human-only | the same | §16.22 |
| `GET /projects\|initiatives\|teams/{id}/lifecycle/metrics` | who sees it | `planning.lifecycle` | C6 |
| `GET /lifecycle/features/{ref}/traceability` (an id or a key) | any signed-in user | the same | C6 |

Changed routes: the creates of §5.4 take `client_ref`; `POST /specs/{id}/criteria` and `PATCH /criteria/{id}` take
the new fields; the hand-off links its pull request (§6.4); the QA report sets its criteria (§6.5); a claim stores
the profile and the session reference (§6.2, §6.6). As built (§16.7), C4 changes these: `GET /work/queue` takes
`session_ref`; `POST /work/claims` answers `claim.profile`, and `claim_limit` names `held_roles`;
`POST /work/claims/{id}/artifacts` (a plan) and `…/submit` take `provenance` and `citations` (`422
invalid_provenance`); `…/submit` takes a hand-off's `pr_url` (answering `pr_link`) and a QA report's cases with
`criterion_id` and `ref` (answering `criteria`; `422 invalid_criterion`); `GET /tasks/{id}/advance-check` takes
`pr_url`; artifacts and gates answer `distinct` (`GET /tasks/{id}/execution`, `GET /gates/{id}` and its wait); and
`apply-template` takes `template`. C6 changes these: `POST /outcomes` and `PATCH /outcomes/{id}` take `check_at` (a
date; null clears it), which `OutcomeRead` answers; `GET /projects/{id}/alerts` answers `outcome_check_due`;
`GET /initiatives/{id}/digest` answers `features_waiting`, `features_stalled` and `outcome_checks_due`; a project
retrospective's seeded body gains a "Feature lifecycle" section; and the rules routes' 404s answer
`{code: "not_found", message}`. For the suite's 0.34.2 (§16.19), with no route added,
`GET /projects/{id}/rule-suggestions` answers each theme's `paths`. For the suite's 0.29 to 0.34.1 (§16.18), with no
route added:
`GET /integrations/learning-suite` answers `kits_seen`, `kits_not_in_last_handshake` and `kit_keep_days`, and reads
the vocabulary with the 30-day window as it stands at the read; `GET /rules/effective` answers `enforcement` `off`
for a guidance rule (`rule.enforcement` keeps what was saved); `GET /knowledge`'s summary answers `rule_counts_sent`;
`PATCH /draft-tasks/{id}` refuses only the profile problems the write adds; and a QA brief's `learning.run` names the
suite's story verify on a feature's story, else null. Shapes are Pydantic schemas in `app/schemas/`
(`learning_suite.py`, `lifecycle.py`, `knowledge.py`, and additions to `specs.py`, `draft.py` and `work.py`).

---

## 12. The Claude plugin

### 12.1 Tools

Twenty-one new tools, which take the plugin from 179 tools to 200, each one intent and registered in
`mcp_server/server.py`:

| PR | New tools |
|---|---|
| C1 | `connect_learning_suite`, `find_projects_for_repo`, `link_repository`, `get_dev_profile`, `set_dev_profile`, `record_profile_waiver` (§16.1) |
| C2 | `create_feature`, `list_features`, `get_feature`, `update_feature`, `advance_feature`, `reopen_feature`, `set_feature_state` |
| C3 | `add_spec_story`, `update_spec_story`, `record_criterion_evidence`, `add_draft_dependency` |
| C5 | `push_knowledge_index`, `list_knowledge` |
| C6 | `get_feature_traceability`, `get_lifecycle_metrics` |

Changed tools: `get_workspace_context` (§10.4); `create_spec`, `create_draft_plan` and `propose_adr` (`feature_id`);
`add_spec_criterion` (the story, reference, kind, priority and design reference); `add_draft_task` (the story and a
profile); `finalize_draft_plan` (`delegate`, `open_intake`); `claim_work` (the session reference); and `client_ref` on
the creates of §5.4. Each answers in the plugin's refusal form (`ok`, `error`, `what_to_do`), with hints for
`learning_suite_off`, `exit_checks_failing`, `below_floor` and `human_only`. C4 adds no tool and changes these:
`find_work` (it sends the session's reference), `claim_work` (`claim.profile`; a claim per role), `submit_plan`,
`submit_work` and `submit_review` (`provenance`, `citations`; `submit_work`'s `pr_url` answers `pr_link`;
`submit_review`'s cases answer `criteria`), `check_advance` (`pr_url`), `get_task_execution` (`distinct`, the
provenance, the profile), and `get_gate` and `wait_for_gate` (`distinct`), with hints for `invalid_criterion`,
`invalid_provenance` and `claim_limit`. C6 changes these: `add_outcome` and `update_outcome` take `check_at`, and
`raise_blocker`, `link_task_to_decision` and `record_activity` now answer canopy's refusals in the plugin's form
instead of raising. For the suite's 0.34.2 (§16.19) no tool and no argument changed: `suggest_rules` answers
`paths`, and the descriptions of `connect_learning_suite`, `push_knowledge_index` and `suggest_rules` say what 0.34.2
sends. For the suite's 0.29 to 0.34.1 (§16.18) no tool and no argument changed; the descriptions say
what the suite now sends and reads: `connect_learning_suite` (the vocabulary is the session's, bound kits included;
`rulebook` is the link to the suite's knowledge home), `push_knowledge_index` (one scope of the review store, the
references `<pack>.<item>`, `component:<name>` and `lesson:<item id>`, the states `active`, `proposed` and `retired`
and never `stale`, the knowledge sheet's rows), `list_knowledge` (`summary.rule_counts_sent`), `list_rules` (scope
by `rule.selector` and `rule.roles`, `enforcement` for attestations only, read by the suite as `canopy.<project>`),
`suggest_rules` (a code theme is a proposal for one of the suite's knowledge packs) and `get_workspace_context`. The
hints were reworded too: `invalid_profile` (in `tools/learning_suite.py` and `tools/drafts.py`) says only the
problems a write adds are refused, `invalid_vocabulary` that kits may be bound per machine, repository or session,
and `invalid_rulebook` and the knowledge tools' hints (`home_doc_not_found`, `not_planner`, `home_not_writable`,
`duplicate_ref`, `version_required`, `learning_suite_off`) use the review store's words (the knowledge home and
sheet, item ids, the version token). Their rewording left `plugin.json` at 0.9.1; contract 2.4 moved it to 0.9.2 (§16.20).

### 12.2 Skills and subagents

- **`working-with-the-learning-suite`** (new, C1): what connected mode means for a canopy session; the handshake;
  the brief's learning block and the command it names; what canopy expects at each stage (the umbrella's §8 table);
  the people's decisions a session never makes; and that a session claims QA only where its verify can run, leaving
  the story in the Verify column for a session on the right machine.
- **`working-a-feature`** (new, C2): the lifecycle as a runbook. Standalone: the nine stages; each stage's skill
  (`spec-driven-development`, `writing-adrs`, `drafting-tickets` and `planning-sprints`, `working-the-queue` and
  `implementing-tasks`, `reviewing-changes`, `verifying-changes`, the retrospective); reading the exit checks;
  advancing; when to stop for a person. Connected, its first step hands the stage's work to the suite.
- **One line in each overlapping skill**: `implementing-tasks`, `reviewing-changes`, `verifying-changes` and
  `working-the-queue` (C1), and `spec-driven-development`, `drafting-tickets`, `writing-adrs` and `updating-canopy`
  (C2): "If `learning_suite.mode` is `connected`, the learning suite does this step: run the command in the brief's
  learning block, and follow `working-with-the-learning-suite`." C4 makes each one firm and names what the suite
  prints: the queue skills run the command `learning.run` names and make only the canopy calls it prints; the
  feature-stage skills and `working-a-feature` make only the calls `canopy_feature.py next --feature <KEY>` prints
  (`working-a-feature` after `/review-context:feature <KEY>`), §16.7.
- **The subagents stay**, for standalone use. Connected, the hub's critics review; the two `change-reviewer`s are
  told apart by their plugins' prefixes, and the connected skill names which to use. `signal-harvester` stages
  `feature` items for the ideas it finds (C2).

### 12.3 Hooks

The SessionStart matcher stays `compact|clear`: Claude Code runs no hook of type `mcp_tool` when a session starts or
resumes, because its MCP servers are not connected yet (the umbrella's M0). The hook gains
`"input": {"session_id": "${session_id}"}`, so that the server learns the new id after a clear (§6.2). A resumed
session is reminded of its claim by the first `heartbeat` of the server's life (after its first batch of tool calls),
which adds the line `session_context` gives, and AGENT_EXECUTION §14.4, which says `resume` and `compact`, is
corrected to say so. A person's sessions share their token, so only the claims carrying a session ref the server has
used are this session's; the token's others get one line (§16.1). Connected, `session_context` adds at most one line: the features of the repository's
project that wait on this session's person ("PAY-F3: the PRD waits for your approval in canopy").

### 12.4 The contract's copy

As built, canopy keeps the contract's calls, not the whole file: `plugin/mcp_server/tests/data/contract-<version>-calls.json`
holds each call of the learning repository's `tools/canopy/contract.json` at that version, with its arguments and
those a session always sends. `plugin/mcp_server/tests/test_contract_pin.py` checks every call of each version
against the tools: the call is a tool, its arguments are taken, and every argument the tool adds is optional. 2.1's
pin stays beside 2.2's (§16.13), so a suite at an older minor still makes every call it knows. The handshake answers
with `suite_vocabulary.CONTRACT_VERSION`, which `tests/test_requirements_tools.py` holds equal to the pin (and the
backend's `test_learning_suite_contract.py` to the newest pin and every other place that names it, §8), and the
shared profile cases (`backend/tests/data/profile_cases.json`) are the suite's own file. A new call is a minor
version, added in canopy first; a changed or removed call is a major version, released in canopy first while the old
call stays through one more minor (the umbrella's §10). The plugin's version moves by a minor with each pull request
that changes the plugin: 0.3.0 with C1, 0.6.0 with C4, 0.7.0 with C5, 0.8.0 with contract 2.2, 0.9.0 with C6, 0.9.1 with contract 2.3 (a
patch: two tools' descriptions, `connect_learning_suite`'s and `claim_work`'s), 0.9.2 with contract 2.4 (a patch: the
provenance check and the screens that show it, §16.20). (The
first draft of this section planned a whole copy of the file and a backend test of it against the server. Neither was
needed while the calls are pinned against the tools. C6's `test_learning_suite_contract.py` checks the version
instead, §8.)

### 12.5 Contract 2.1

canopy speaks contract 2.1 (`suite_vocabulary.CONTRACT_VERSION`), a minor version over 2.0, for the learning suite's
0.21.0: the handshake compares majors, so a suite at 2.0 still connects. 2.1:

- corrects `advance_feature`: `feature` (a key or an id), `target`, `go_on` (only on the person's own words) and
  `note`; `waive` stays a person's. No release ever made the 2.0 call, which is why this is a minor;
- adds optional arguments: `get_feature.history`, `create_feature.no_outcome`, `add_spec_story.narrative` and
  `priority`, `add_draft_dependency.client_ref`, `propose_adr.client_ref` and `component_ids` (the project's own
  components; another project's are 422 `invalid_component`), and `get_dev_profile.feature`;
- makes `propose_adr.proposed_by_id` optional: left out, canopy takes the caller's engineer (`deps.current_engineer`,
  the engineer linked to the login, or to an agent token's issuer), and a caller with none gets 422 `no_engineer`
  with what to do. So 2.1 has no `my_workspace` call;
- adds the calls `update_spec_story`, `update_spec_criterion` (its arguments never include `status`: a verdict is
  evidence), `get_spec`, `record_design_doc_version` (`doc_id`, `version`, `content_hash`, `change_summary`),
  `update_draft_task`, `delete_draft_task`, `list_components`, `list_rules` and `reopen_feature`.

Until the contract's copy (§12.4) lands, the plugin's `tests/test_requirements_tools.py` is canopy's side of it: for
each call it pins the arguments a session may send and those it always sends, and fails when a tool does not take a
contract argument or requires one the contract does not always send; it also checks its version against
`suite_vocabulary.py`. `tests/test_learning_suite_link.py` holds that a suite at 2.0 connects to canopy at 2.1.

C4 adds only optional arguments and answers, so canopy stays at 2.1. What contract 2.2 should add for the suite's
L-8 is listed in §16.7. C5 builds `push_knowledge_index` as 2.1 has it (`project_id` and `entries` required, the rest
optional) and adds `list_knowledge`, a read that contract 2.2 should list (§16.10).

---

## 13. Screens

| Where | What | PR |
|---|---|---|
| Admin → Integrations | a "Learning suite" card: the mode; the last handshake (who, when, the suite's and the contract's versions); the vocabulary's changes, and the kits kept from earlier handshakes (§16.18); the link to the suite's knowledge home | C1 |
| Project → Integrations → Repositories | the repository map | C1 |
| Project → Integrations → Repositories; the task drawer | the profile editor, connected: the effective profile, where each value came from, the floor, unknown names flagged (canopy has no project-settings page, §16.1) | C1 |
| Admin → Feature gates | the page now titled "Features", renamed | C2 |
| Project → Execution → Features | the lifecycle board (§4.8) | C2 |
| `/projects/:projectId/features/:featureKey` | the feature cockpit (§4.8), with its profile when connected | C2 |
| Initiative cockpit | the strip of features by stage | C2 |
| Review queue | "New idea" items (C2), profile items (C1) and code-binding items (C5) | C1, C2, C5 |
| Spec view | stories; criteria by story, with references, evidence and history | C3 |
| Draft plan | stories, dependencies, and "delegate and open intake" in the finalise dialog | C3 |
| Task drawer (Agent work) and the gate page | an artifact's provenance and citations; how distinct its actors were; a claim's profile; a QA report's cases (the board's cards: not built, §16.7) | C4 |
| Project → Execution → Agents → Pipeline | "Start from a template…": Appendix A's or a feature's stories | C4 |
| Component panel; ADR page; Governance → Knowledge | the knowledge index (§7) | C5 |
| Project → Delivery; initiative → Delivery metrics; team → Feature flow | the lifecycle's measures | C6 |
| Retrospective; initiative digest | the lifecycle's lines, in the seeded body and the attention list (no new screen) | C6 |
| Feature cockpit | the traceability section | C6 |
| Outcomes panel (project and initiative) | an outcome's check date, marked when it is due | C6 |

Pure helpers in `src/lib/` (`lifecycle.ts`: the stages' names, the checks' wording, the next step's text;
`devProfile.ts`: a profile for display, and where each value came from; C6's `lifecycleMeasures.ts`,
`featureTrace.ts` and `outcomes.ts`), with Vitest tests; the new tab keys in
`TAB_FEATURES` with their gates; panels shown from `GET /features` and `GET /integrations/learning-suite` (a 403
reads as standalone), refreshed by the SSE `features` and `learning_suite` events.

---

## 14. Gates and permissions

### 14.1 Gates

| Gate | Group | Turns on | When it is off |
|---|---|---|---|
| `integrations.learning_suite` | integrations | the link's card and routes; profiles; the brief's learning block; the knowledge index (with `governance.docs`) | standalone, whatever the link says; its routes answer 403 `feature_disabled` |
| `planning.lifecycle` | planning | features; the lifecycle board and cockpit; their alerts and measures | its routes answer 403; the `feature_id` columns on specs, plans and ADRs stay, unused |

Everything else rides on existing gates: `governance.specs`, `planning.draft_plans`, `ai.work_queue`,
`ai.stage_policy`, `governance.docs` and `governance.retros`. The repository map is core.

### 14.2 What an agent token may do

| Action | An agent token | A person |
|---|---|---|
| the handshake; reading profiles, features, checks and knowledge | yes | yes |
| adding an idea; editing a feature's fields; documents; specs, stories, criteria and evidence (a verdict of met, unmet or open, a QA report's cases included); draft plans with their tasks and dependencies | yes | yes |
| commenting on a decision, as its issuer; an outcome's numbers, statement, metric and target | yes | yes |
| advancing a feature whose checks pass, or with `go_on` at medium | yes | yes |
| reopening a feature; closing it from learn | yes | yes |
| setting a feature's or a task's profile above the floor, when its issuer may | yes | yes |
| pushing to the knowledge index (not into an index shared on a project its token does not cover: 403 `token_project_scope`) | yes | yes |
| a review's verdict per criterion, `deferred_reason` included | yes | yes |
| sharing or stopping sharing a knowledge index; widening who may claim a review or QA column | no: 403 `human_only` | yes |
| setting a project's profile; changing a floor; waiving a blocking check; abandoning a feature | no: `HumanOnly` (a session stages a `dev_profile` proposal for a profile) | yes |
| a decision's formal review (approve, request_changes, reject), or a comment as someone else; an outcome's verdict; waiving a criterion, changing one a person waived or deleting it, or a story or a spec that holds one; removing a draft task with a floor, or a plan holding one | no: 403 `human_only`, with the field and what to do (the C3 follow-ups, §16.5) | yes |
| turning the link on or off | no | an admin |
| finalising a draft plan; approving a document; accepting a one-way ADR; applying a proposal; deciding a gate; applying a policy template | no, as today | yes |

The contract's forbidden list is this table's "no" rows, and the stand-in canopy in the suite's tests refuses the same
calls. The row the C3 follow-ups added came after contract 2.1: canopy refuses those calls whatever the contract lists,
and the suite's copy of the list does not name them yet.

---

## 15. Security and privacy

- **No content.** canopy keeps links to the suite's documents with the optional hash the MCP server computes
  locally, as for every Claude document; knowledge entries are titles of at most 300 characters; criterion evidence
  is a link and a note; the brief carries the link to the suite's knowledge home, as content, never a rule's text.
- **Text from one session is data for the next.** Titles, notes and evidence notes shown back to a session go
  through `work_brief.sanitize` and the brief's `content` label. Only the learning block is `policy`: it holds a
  profile's tokens (§3.1) and canopy's own words, never a note or a link, which go to `learning_content`.
- **Bounded input.** The handshake's vocabulary is names only and at most 16 KB as sent; every value of a profile is
  a token (§3.1); a push at most 500 entries; a note at most 2 KB. Larger is refused. The merged vocabulary canopy
  keeps is names only and within 16 KB too, unless the handshake's own, once checked, is past it already (§2.2).
- **Nothing fetched.** `rulebook_url` and the entries' `home_url`s are shown, never fetched by the server; links are
  `https` and classified by `doc_urls.py` where they point at documents.
- **Who pushes what.** A push for a project's scope needs a planner of the project; for the workspace's scope, a
  planner or an admin. A personal push (no home document, or a personal one) is anyone's, and is seen only by the
  person who pushed it, under `design_docs.visible_clause`'s rule: not by admins, not under impersonation. Sharing an
  index (§16.22) is a person's act in canopy that publishes only the titles, links and run targets the dialog listed,
  to everyone who uses canopy; it does not open the knowledge sheet, and nobody is told how many unshared entries
  another person holds. Names shown with work and shares are display names, never emails.
- **References are not a way in.** A create whose `client_ref` exists answers the record only if the caller may see
  it; otherwise 409 `client_ref_taken`.
- **Notifications** of `feature_waiting` go through the existing outbox, with its SSRF guard and signature.

---

## 16. Rollout

Six pull requests in the umbrella's milestones (its §14), each behind a gate or the link, each with its migrations
(autogenerated, run in CI on the four databases), its `USER_FLOWS.md` sections, the demo seed grown to show it, and
its tests:

| PR | Milestone | What | `USER_FLOWS.md` | After |
|---|---|---|---|---|
| C1 | M1 | the link and the handshake; the repository map; profiles with the resolver and the shared cases; the brief's learning block; `dev_profile` items; `working-with-the-learning-suite`; the session's id from the server's environment, and the hook's input after a compaction or a clear; the stale items below | new §LS; §AE (the brief, the hook); §A10 (the gate) | |
| C2 | M2 | the feature: its record and history, exit checks, board, cockpit, alerts, `feature` items, the `verify` stage and kinds, feature profiles, "Feature gates"; `working-a-feature` | new §FL; §AA; §V; §A10 | C1 |
| C3 | M2 | stories; criteria with references, evidence and history; draft dependencies and profiles; finalise and delegate; client references; the mirrored reconciliation | §W; §C10 | C2 |
| C4 | M3 | the story template; distinctness by session; provenance; the hand-off's pull request; QA cases setting criteria; the profile on a claim | §AE; new §LS5a; §W2; §G8; §L21 | C3 |
| C5 | M4 | the knowledge index; rule suggestions' code themes; `code_binding` items | §V; §AA; §AE (rule suggestions) | C1 |
| C6 | M4 | the measures; the retrospective's and the digest's lines; the feature's traceability; the contract's test; for the suite's L-9, an outcome's check date and refusals as answers | §FL; §G8; §X; §Y; §P1; §R5 | C2 to C4 |

**The stale items C1 fixes.** `USER_FLOWS.md`'s "Not built" still lists the agent work queue, stage policy and human
gates, which §AE describes as built. `plugin/hooks/hooks.json` matches SessionStart on `compact|clear`, while
AGENT_EXECUTION §14.4 says `resume` and `compact`; Claude Code runs no hook of type `mcp_tool` on `resume` (the
umbrella's M0), so the hook stays as it is and §14.4 is corrected, with the first `heartbeat` reminding a resumed
session of its claim (§12.3). `AI_NATIVE_EXECUTION.md`'s gap #8 still reads "None" for the Definition of Done, and its
"Proposed next" still calls AGENT_EXECUTION a proposal, though delivery rules with attestations are built.

**The demo seed** (fictional, the online retailer) gains, by pull request: a connected link with one handshake and a
repository map for its projects (C1); features at every stage across two projects, one waiting on a person, one
stalled, one with a waiver (C2); stories with criteria, evidence and history (C3); artifacts with provenance and a
QA report that set criteria (C4); index entries on components and decisions (C5); and enough history for the
measures (C6). `tests/test_demo_seed.py` pins every new cross-reference.

**Trials.** After each milestone, the umbrella's trial: canopy's own repository as a connected project.

### 16.1 C1, as built

C1 is built as this section's table says, with these decisions where the design left room. Each follows a principle
the design already states: the link off means canopy as it was; people decide, sessions propose; a refusal says what
to do next; nothing is rewritten behind a person's back.

**The link.**
- One `SuiteLink` row, made unique by a fixed `link_key`, so two first handshakes cannot make two links. Its user
  columns are plain ids, not foreign keys: the link outlives the people who set it, and the card looks the names up
  when it reads them.
- Beside `vocabulary_changed_at` the link keeps `vocabulary_change` (the names lost and added, and the two versions),
  so the admin card and the handshake's answer can say what changed without a history of vocabularies.
- The contract is `"2.0"` (`"2.1"` since C3's follow-up, §12.5), a constant in `suite_vocabulary.py`. The contract's copy (§12.4) waits for the learning
  repository's `tools/canopy/contract.json`, which does not exist yet; the shared profile cases carry the version
  today.

**The handshake.**
- A vocabulary is names only (at most 16 KB, each name a plain word of up to 64 characters). Keys canopy does not know
  are dropped and listed as `ignored_vocabulary`, so a newer minor of the suite still connects; a malformed name is
  422 `invalid_vocabulary`. The rulebook must be one https link (422 `invalid_rulebook`).
- Another contract major stores nothing, not even who called. Connected, `rights` are the person's (the token's
  issuer): approving and delegating happen in canopy's UI, by people, and an agent token is still refused them.
  `features` is the whole effective gate map, and `token_scope` says whether the caller is an agent token.
  `plannable` comes only when no project was found.
- canopy's answer vocabulary is the lifecycle's stages, the document kinds with their stages, the severity scale and
  the work roles. The lifecycle's check keys come with C2.
- `get_workspace_context` reports `gate_off` for a 403 and `not_available` for any other failure (an older canopy
  without the route), besides the link's own `link_off`.
- A handshake that leaves out the vocabulary keeps the stored one, and one without a rulebook keeps the stored link.
  `vocabulary_change` is recomputed on every handshake that carries a vocabulary (empty when nothing changed), and
  the first vocabulary stored is no change. (Before the review's fixes, a handshake without a vocabulary emptied the
  stored one and reported every name as lost, and it stayed so after the next full handshake.)
- With no project found, `plannable` asks for the person's rights over every project they see in at most five
  queries, whatever their number (`access.plannable_project_ids`, which mirrors `project_can_edit` and is checked
  against it for every seeded person and project), not one `may_plan` call a project.
- The demo seed records its handshake through `learning_suite.seed_handshake`, which checks the vocabulary and stamps
  the contract as a session's handshake does, so the seed loader imports neither `suite_vocabulary` nor the
  validator (`tests/test_learning_suite_isolation.py` keeps both to the link's own modules).

**The repository map.**
- A repository is normalised to `owner/name`, case-folded, from what a session has at hand: `owner/name`, an https
  or ssh URL, `git@host:owner/name.git` or `host/owner/name`.
- The lookup reads the map first and the code bindings second. Within the map, rows whose prefixes cover every
  changed path come first, then rows that touch them, and the primary row first in each. Archived projects are left
  out.
- `work_service.projects_for_repo` now delegates to `repositories.find_projects`, so the queue's
  `find_work(repo=…)` and the handshake read the same order (§2.3, §10.1). The old inline loop over code bindings
  moved to `repositories.code_bound_projects`.
- Adding a mapping again adds its new prefixes. To widen a mapping to the whole repository, remove it and add it
  again. A project has at most one primary repository: setting one unsets the others.

**Profiles.**
- Without a handshake's vocabulary, names are checked for their form only, and every answer says
  `names_checked: false`. A name accepted then may later show as unknown: it is flagged, never rewritten.
- `PUT` sets the fields it names whole (a list replaces the list), and `null` clears a field. A profile left with no
  field is deleted, so clearing the last field and removing the profile end in the same state.
- A write is refused only for what it adds: new problems (422 `invalid_profile`) and new violations of a floor
  above (422 `below_floor`). A vocabulary change or a floor raised above may leave a profile with problems. Its
  assignee can still change other fields, and the problems stay shown until a person fixes them. (A draft task's
  profile follows the same rule from §16.18.)
- Every value of a profile is a token (§3.1), refused at the schema (422 with pydantic's list) and by
  `dev_profile.validate` (422 `invalid_profile`, for a row written some other way): a vocabulary name keeps its form,
  a `path:` or `component:` value is at most 200 characters of `[A-Za-z0-9._/*@+-]`, a list holds at most 64 entries,
  a map 64 keys, and the note at most 200 characters. Before, a path or a component was any text without whitespace
  and the note up to 2,000 characters, and a task profile with 64 skips of 3,000 characters made a 195 KB brief.
- A task's assignee writes its profile only as a contributor: a viewer assigned the task gets 403 `not_permitted`.
  An agent token scoped to some projects (`project_ids`) writes profiles in those alone, as it finds work only there
  (403 `not_permitted`), which the review did not ask for and follows from the token's scope.
- The refusals beyond the design's are 403 `human_only` (an agent token on a project's profile or a floor), 403
  `floor_planners_only` (the assignee on a floor), 403 `not_permitted`, 403 `not_project_planner` (repository
  writes), 422 `invalid_paths`, 422 `invalid_repository` and 422 `reason_required`. Each has a hint in the plugin's
  refusal form.
- The UI reads an empty "Kits allowed" box as unset (every kit), because "no kits" is almost never meant from a
  form. The API still takes `kits: []`, and the editor sends only the fields the person changed, compared with what
  it loaded, so a stored `kits: []` or `verify_on: []` survives a save that did not touch it. A value the schema
  refuses reads as its field and a plain reason.
- The project's editor sits in Project → Integrations → Repositories, because canopy has no project-settings page.
  The task's sits in the task panel, and not on phases.

**The brief's block.**
- `run` names the suite's commands per role, without options. The implementer gets "`/review-context:brief` before
  writing the code, then `/review-context:check` before handing off"; the reviewer gets "`/review-context:review`
  <the pull request>". QA gets none until the suite's verify ships, and `verifying-changes` applies meanwhile. (From
  §16.18 QA gets the suite's story verify on a task that delivers a story of a feature; any other QA task still gets
  none.) The skill tells a session to pass the effective profile as options (`--effort`, `--kits`, `--skip`) only to
  a suite that does not read canopy's profile itself yet.
- `from` reads as a level and a key ("project PAY", "task PAY-43"), as §3.4's example does.
- The block keeps trust `policy` and holds only tokens and canopy's own words: the effective values, `from` as a
  level and a key, the violations whose values are tokens (three at most), the role's command and `more`. A stored
  value from before the token forms, which is not one, is left out and named in `omitted`.
- It is capped at 1 KB: past that it leaves out the skips and the kits, then `from`, then the rest of the detail
  (`required`, `verify_on`, `stages`, the stage floors, `lead`) and the violations, in that order, naming each field
  in `omitted` beside `"more": "get_dev_profile"`. `fit_to_budget` never cuts it.
- The layers' notes and the rulebook's link (the knowledge home's, from §16.18; an agent session sets it, through the
  handshake) moved to a second section, `learning_content`, labelled `content` and sanitised and cut like the brief's
  other content: each note with the layer it came from, at most 200 characters.

**Proposal items.**
- A `dev_profile` item is an `update` of a project's or a task's profile. `entity_id` is the scope's id, and
  `scope_id` repeats it.
- Staging needs the link connected (409 `learning_suite_off`). The stage-time snapshot keeps the scope's label and
  the staged fields' stored values.
- Applying writes through `dev_profile_service.write` as the reviewer, so the floor's checks apply to a person's
  apply too. The preview counts `profiles_changed` and moves no schedule.
- `check_items` checks `dev_profile` items one after another, as apply writes them: each against the profiles the
  included items before it leave (an in-memory overlay by scope, which `dev_profile_service.layers_for` reads before
  the database), at staging, revising, previewing and applying alike, so the preview's `can_apply` and apply agree.
  A project floor of heavy followed by a task's medium is refused at staging (`below_floor`), and so is a project's
  floor of heavy followed by its own light (`invalid_profile`); the other order passes, as two direct writes would,
  and leaves the task's choice standing as a violation. An excluded item is checked and adds nothing to the overlay.
- As a backstop, an item that passed the checks and still fails while being written rolls the whole apply back: the
  item keeps the error, the proposal stays open, and the route answers 409 `apply_failed` naming the item (`index`,
  `item_id`, `error`), never a 500. It catches any item's `ValueError`, not only a profile's, since `_apply_item`
  raises one for a target that vanished under the apply too. The review workspace words it beside `invalid_items`.
- A reviewer edits `effort`, `lead` and `note` inline. The maps and lists are shown, not edited, and a reviewer who
  wants other values asks the session to revise or rejects.

**Waivers.**
- §3.3 has canopy record a session's run below the floor, but no route or tool in §11 or §12.1 carried it. So C1 adds
  `POST /tasks/{id}/dev-profile/waivers` and a sixth tool, `record_profile_waiver`.
- A contributor records one who plans the project, is the task's assignee or holds the task's active claim (the
  same person and the same token, `work_service.ensure_holder`'s rule); a token scoped to other projects may not.
  Anyone else gets 403 `not_permitted` (`dev_profile_service.check_waiver_permission`). The link must be connected,
  and the reason given (422 `reason_required` without). The violations are kept to their known keys, at most 20,
  with the session's reference.
- The event is `profile_waived`. The retrospective's agent-work section counts the waivers of the last eight weeks
  (`retro.agent_work_lines`, `api/v1/retros.py`), and the task's timeline words each one.

**The plugin (0.3.0).**
- A claim's `session_ref` is `CANOPY_SESSION_REF`, else the id the SessionStart hook passed, else
  `CLAUDE_CODE_SESSION_ID`. The hook's id wins over the environment because after a clear the server's environment
  still holds the old id. A literal `${session_id}`, from a Claude Code that did not fill it in, is ignored. Under
  `per_caller` the server sends none.
- The first `heartbeat` adds the resume reminder once per caller (the token's hash). For a stdio server that is once
  in the server's life.
- A session ref is cut to 200 characters, what canopy's schemas keep (the handshake's and a waiver's `session`).
- A person's sessions share their token, so the token's active claims are not all this session's. The server
  remembers every session ref it has used in its life (`CANOPY_SESSION_REF`, the startup `CLAUDE_CODE_SESSION_ID`,
  and each id the SessionStart hook passed after a compaction or a clear), and a claim carrying one is this
  session's. The first heartbeat's reminder and `session_context`'s tell the session to continue only those; the
  token's other claims get one line ("2 other claims under your token belong to other sessions"). The same rule
  keeps the Stop hook from holding a session back for another's claim, leaves a stop directive for another's claim
  to that session, and marks each claim `this_session` in `get_workspace_context`, whose "resume first" the
  `working-the-queue` skill follows. A per-caller server has no refs of its own, so it says it cannot tell and asks
  the session to continue a claim only if its own conversation made it. The heartbeat still renews every active claim
  of the token, as before: a sibling's lease stays alive while any of the person's sessions runs. Only this
  session's own claims carry its session ref, since canopy keeps a ref a heartbeat brings as a session that worked
  under the claim (§16.13, the review's fixes).
- The plugin's unit tests are in `plugin/mcp_server/tests/` (a fake canopy and a fake MCP, no network), and CI's
  plugin job runs them (`python -m pytest -q tests`).

**The demo seed.**
- The link is connected by the admin, with one handshake from Rahul's session and a fictional rulebook link.
- The checkout monorepo is mapped by prefix to One-Page Checkout, Payments and the waiting room; Search has a
  repository of its own.
- Four profiles: Payments with a floor (medium, and security always runs), its tokenization API heavier, the
  checkout's kits, and a lighter flagged experiment.

**Checks.**
- `tests/test_learning_suite_link.py` finds a write to any of `SuiteLink`'s fields outside its two writers whatever
  the receiver is called (an attribute write, `setattr` with the field's name, `SuiteLink(...)`'s keywords or
  `update(SuiteLink)`), over every file of `app/`, as `test_status_single_writer.py` does.
- The isolation test's checks that a brief has no learning block assert that the brief answered 200.
- `tests/test_cascade_delete.py` deletes a profiled task and then a project with a profile, a repository map and a
  profiled task, and fails on any profile or repository row left behind. It found a bug older than C1: deleting a task
  whose dependency a scenario had copied failed on the foreign key (`ScenarioDependency.live_dep_id`), which the
  project cascade already cleared and the task cascade now clears too.

The local run with a nested session is recorded in §16.2.

### 16.2 C1's local run

On 2026-12-10 canopy ran locally on a scratch SQLite database: the first admin from `FIRST_SUPERUSER_*`, one native
project mapped to `example-shop/local`, and an agent token. A scratch copy of the plugin, with literal values in its
`.mcp.json` and no `userConfig`, was loaded into nested headless sessions (`claude -p --plugin-dir …`, the small
model):

- **The tools as the session sees them.** The session saw all 185 of canopy's tools, named
  `mcp__plugin_canopy_canopy__<tool>`, among them the six learning-suite tools: `connect_learning_suite`,
  `find_projects_for_repo`, `link_repository`, `get_dev_profile`, `set_dev_profile` and `record_profile_waiver`.
  Claude Code deferred them behind its tool search, so the session loaded a tool's schema (`ToolSearch select:`)
  before its first call.
- **The link off.** `connect_learning_suite` answered `{"mode": "standalone", "reason": "link_off", "contract":
  "2.0"}`, and canopy stored nothing.
- **A subagent.** A general-purpose subagent called `find_projects_for_repo` and got the project from the repository
  map (`found_by: "repository"`).
- **The link on.** An admin's `PUT /admin/learning-suite` turned the link on. `connect_learning_suite` then answered
  connected: the project the repository found, the person's rights (`plan`, `approve`, `delegate`), canopy's
  vocabulary and the gate map. The link recorded the suite's version and the vocabulary. Its handshake session was
  the nested session's own id, which the server took from `CLAUDE_CODE_SESSION_ID` because `CANOPY_SESSION_REF` was
  unset: §6.2's fallback, end to end.
- **The hooks.** The plugin's `PostToolBatch` (`heartbeat`) and `Stop` (`handoff_check`) hooks ran and succeeded in
  both sessions. No claim was held, so neither had anything to say.
- **The cost.** The two sessions cost under $0.02 together.

Not run here:
- The SessionStart hook, because a short headless session neither compacts nor clears. Its `input` is checked with
  a fake client in the plugin's checks.
- The first `heartbeat`'s reminder with a claim held.

### 16.3 C2, as built

C2 is built as §4 says, with these decisions where the design left room, and with the fixes its review asked for
(each marked "the review's fixes", with what was wrong before). They follow §16.1's principles: the gate off means
canopy as it was; people decide the approvals and the one-way doors; a refusal says what to do next.

**The record.**
- A key is `<the whole project key>-F<n>`. The key column is VARCHAR(267): the longest project key MySQL holds (255),
  then `-F` and ten digits, 1,068 bytes under utf8mb4. A longer project key, which PostgreSQL and SQLite would hold,
  is refused with 422 `project_key_too_long`, never cut. (Before the review's fixes, a key kept only the first 24
  characters of the project key, so two projects sharing them made the same key, and the second one's idea answered
  500 on the unique key.)
- The number comes from `Project.next_feature_number`, bumped with an UPDATE that row-locks the project until commit,
  as a native task's key is. A key already in use anywhere is skipped.
- `epic_task_id` is a plain id, not a foreign key: a task names its spec and a spec its feature, so a key back to
  `task` would close a cycle the table sort of a full delete (`clear_all_data`) cannot order. `cascade.py` clears it
  when the task goes.
- `no_outcome`, beside `outcome_id`, is the owner saying on purpose that the feature serves no outcome, which
  `outcome_named` accepts (§4.3's "or 'none' said").
- A reference is an id or a key. The key as written matches first, then a key in another case, only where one
  feature alone answers to it: PostgreSQL and SQLite hold projects `PAY` and `pay` side by side. (Before the review's
  fixes, the lookup ignored case and could open another project's feature.)

**The exit checks.**
- Before stories (C3), a check that speaks of stories reads the feature's tasks: its specs' tasks and its epic's
  descendants, summaries left out. A task that is done counts as built and reviewed, so a team that does not use the
  agent work queue still moves through build and review.
- `plan_finalised` passes with a finalised plan, or with an epic that holds its tasks (a plan made elsewhere, such as
  a tracker's epic).
- `retro_done` passes with a retrospective of the project held since the feature last entered release. Skipping one
  is waiving the check with a reason (§4.3's "skipped with a reason").
- `deployed` reads a deploy in the activity feed after the stories' latest merge, or after the feature entered
  release when nothing merged.
- `qa_reported` passes with a verify-stage document linked or a story's QA report; `qa_signed_off` with that document
  approved or a story's sign-off gate passed.
- `components_known` reads the components on the feature's decisions and on its tasks.
- A check is `n/a` where it cannot apply: `criteria_mapped` until C3, `profiles_resolve` standalone or without tasks,
  `rollback_written` below heavy, `criteria_verifiable` and `criteria_met` without criteria, and `outcome_check_set`
  when the feature serves no outcome on purpose.
- Closing asks each failing check of learn to be met or waived with a reason (one that blocks, by a person), where an
  advance only records a failing check that does not block: nothing after learn would show it again.

**Moving.**
- **Skipping a stage (the review's finding 6, intended).** The review found that an agent token can skip stages at
  light and medium. That follows from §4.3 (a record blocks only at heavy) and §4.4 (waiving a check that blocks is
  people-only), so it stays. A skip's waivers follow each check's class at its effort: people-only where the check
  would block (a record at heavy); a session's otherwise (a record at light or medium, with its person's reason);
  `go_on`, or a waiver, for an approval at medium only, while at heavy the approval must be given and at light it is
  not asked; a door is never waived. The `working-a-feature` skill says exactly this.
- canopy's own moves go one stage at a time, as the system, through the same assessment, never past a check that
  blocks. A story's move is noted in `session.info` by `workflow.record_transition`, `work_service.add_artifact`,
  ingest and the tracker sync, and followed at the end of the operation (`follow_stories`), so `Task.status` keeps its
  one writer and a feature never moves in the middle of a transition. Resuming a feature follows its stories at once.
- **A reopen stands until new evidence (the review's fixes).** canopy's following counts only evidence dated after the
  feature's latest reopen: a story's status change (its latest `TaskStatusHistory` row), its pull requests' activity
  canopy saw (first seen, updated on the host, merged) together with a hand-off, and a review. With nothing newer, the
  feature stays where the person put it, and the next step says "since it was reopened". (Before, following read the
  stories' state, so a feature reopened from review to build went back to review at the next board move or sync,
  every story being still built.) Fencing only the stories touched since the reopen, with some fresh evidence
  required, was considered and not built: a feature whose rework went into one story waits for a person to advance it.
- **Time paused is not time in a stage (the review's fixes).** `days_in_stage`, the stalled alert and the
  percentiles behind it leave paused spans out, and a feature reopened while paused starts its new stay paused.
  (Before, a feature paused for weeks counted as stalled, and its stay raised the team's thresholds.) The wait on a
  person has no pause: a paused feature waits on no one, and once resumed its wait counts from the ask.
- A reopen keeps the state, so a paused feature reopened stays paused. Abandoning and deleting are people's; a planner
  deletes a feature only while it is an idea or abandoned, and its specs, plans and decisions stay, unlinked.

**Waits, alerts and the notice.**
- **The wait counts from the ask (the review's fixes).** `DocReference.review_requested_at` (naive UTC, nullable),
  added by C2's migration and backfilled from `updated_at` for documents in review, is written only by
  `design_docs.request_review`: when a review is asked afresh or for a new version, while asking again for the same
  version keeps it. The approval's wait, the `feature_waiting` alert and the notice's dedupe key read it. (Before, the
  wait counted from the document's `updated_at`, which every check of the document restamps, so a session's routine
  check cleared the alert and the same wait was announced again.) A decision's wait still counts from its
  `updated_at`, and no wait counts from before the feature entered its stage.
- canopy words each wait itself (`WAIT_WORDS`): the next step, a session's lines and the notice never carry a
  document's title, which is content.
- `feature_stalled` reads the 85th percentile over the team's projects (the project alone without a team), once five
  features have left the stage.
- The sweep that sends `feature.waiting` asks who may decide once per project for the whole sweep, not once per
  feature (the review's fixes).

**Documents and kinds.**
- `DocStage.verify` and the kinds `review` (build), `validation_report` (verify), `feature_record`, `rulebook` and
  `knowledge` (learn) are seeded by the migration where absent. `qa` moves to verify only where no project exists yet.
- **A deviation from §4.6 (the review's fixes):** `validation_report` and `feature_record` are not expected. An
  expected kind is one coverage asks of every project, with features or without, so §4.6's flags made every project
  report two documents missing. The exit checks `qa_reported` and `feature_record` ask each feature for them instead.

**The cockpit and the routes.**
- **`verify_on` is a list (the review's fixes).** A profile's `verify_on` lists places, and the cockpit's schema said
  a string, so any feature whose profile named one answered 500, from get, advance and create alike. It is
  `list[str] | None` (`string[] | null` in the client, joined on screen). The seed's Payments profile names one, and
  the seed's test validates every seeded card and cockpit through the schemas, which no other field failed.
- **`can.plan` (the review's fixes):** the cockpit's planning and floor controls read the rights on the feature's own
  project (`can.plan`), not on the project in the URL, and stay off until the feature has loaded.
- A move's route commits, then builds its answer from the database, so a failure in the answer leaves the move made
  (the 500 above did). Left as it is: the move is right, and reading the feature again shows it.
- The board includes closed and abandoned features unless asked not to; the initiative's strip and `list_features`
  leave them out unless asked.

**Proposal items, profiles and plans.**
- A `feature` item creates or updates the idea's fields, the owner, the outcome and the source, never the stage or the
  state. Applying a create makes the feature as the reviewer (a person's move, from the UI). Staging needs the gate on.
- A task's profile takes the layer of the first live feature it belongs to (through its spec, or an epic above it),
  between its own and its project's. With the gate off a hidden feature's profile binds nothing.
- **A finalised plan's links (the review's finding 9, deferred).** A native finalise links the tasks it made to the
  feature only when the plan has one top-level summary (which becomes the epic, if the feature has none) or the
  feature has exactly one live spec (which the tasks then implement). Otherwise, with several top-level drafts and no
  spec or several, or with one summary for a feature that already has an epic, the tasks belong to no feature: they do
  not count in its checks (`stories_have_tasks`, `stories_built`, `stories_reviewed`) or in canopy's following. C3's
  finalise, which links stories, replaces this; until then a person links them (`USER_FLOWS.md` §FL8). C3 closed it:
  the tasks a feature's plan made are the feature's, whatever the plan's shape (§16.5).

**The plugin (0.4.0).** Seven tools (`create_feature`, `list_features`, `get_feature`, `update_feature`,
`advance_feature`, `reopen_feature`, `set_feature_state`), each refusal with what to do next; `feature` on
`create_spec`, `create_draft_plan`, `propose_adr` and the profile tools; the lifecycle in `get_workspace_context`; the
skill `working-a-feature`; and `signal-harvester` stages the ideas it finds as `feature` items.

**The demo seed.** Nine features over One-Page Checkout, Payments and Search, made and moved through
`lifecycle_service` by the people who did it, then dated back with `retime`, which changes no stage or state and is
called by the seed alone (a static test pins it). Every document the seed puts in review carries when its review was
asked.

**Checks.**
- Each of the review's fixes has a regression test that failed before it: the cockpit with a list `verify_on`
  (get, advance and create), a key in another case, coverage without the lifecycle's kinds, `can.plan` on another
  project, keys of long project keys sharing a beginning, a reopen with a board move and a sync, a check of the
  document under review, the stage times with a pause (pure and stored), the deciders asked once per project, and a
  static test that only `request_review` stamps `review_requested_at`.
- After the fixes: the backend's 760 tests (759 passed, one skipped as before), `ruff` and `mypy app` clean; the
  plugin's 18 tests; the frontend's lint, 361 tests and build.

The local run with a nested session is recorded in §16.4.

### 16.4 C2's local run

On 2026-12-11 canopy ran locally on a scratch SQLite database migrated to head: the first admin from
`FIRST_SUPERUSER_*`, with an engineer record; one native project, `LOCAL`; and an agent token. A scratch copy of the
plugin (0.4.0), with literal values in its `.mcp.json` and no `userConfig`, was loaded into two nested headless
sessions (`claude -p --plugin-dir …`, the small model):

- **The tools as the session sees them.** The session saw all 192 of canopy's tools, the seven lifecycle tools among
  them, and the skill `working-a-feature`, which it loaded on its own before its first lifecycle call.
- **The first session** was asked to add an idea, move it to requirements with the outcome check waived, and read it
  back.
  - It read `get_workspace_context`, whose lifecycle block had no features yet.
  - `create_feature` made `LOCAL-F1` at idea, owned by the caller's engineer record. Two checks passed and
    `outcome_named` failed.
  - `advance_feature` with `waive={"outcome_named": …}` moved it to requirements, with nothing `recorded`.
  - It read it back with `get_feature(history=true)` and `list_features`. The history holds two moves, created and
    advanced, both by "Architect (agent)" (`actor_kind` agent); the second carries the waiver with the user's reason.
- **What it found, fixed:**
  1. **The next step asked for a PRD's approval with no PRD registered.** It said "Ask for the PRD's approval in
     canopy (its requirements stage runs at medium)." The session itself noticed that no PRD was linked.
     - Now an approval of a document not yet registered (the PRD's, the design's) says to register the document
       first, in its `todo` and in the next step, whose action is `fix` (`lifecycle.APPROVAL_NEEDS`).
     - Once the document is registered, the step is the approval again (`approve`).
     - `qa_signed_off` keeps its words, since its sign-off may be a story's gate, with no report.
     - Tests: `test_an_approval_asks_for_its_document_first` (pure) and `test_the_local_runs_session` (the session's
       calls through the routes). Both failed before the fix.
     - The next-step test had pinned the old wording on a design stage with no document. It now gives the design a
       draft document.
  2. **`list_features` answered `{"result": <the board>}`.** Its `dict | list` return made FastMCP wrap the answer,
     while every other lifecycle tool answered the object itself.
     - It now declares `dict`, since both its answers (the board and the strip) are objects.
     - `test_each_tool_answers_its_object_unwrapped` checks each lifecycle tool through a real FastMCP server and
       client. It failed before the fix.
  3. **The session read the waiver's `by_user_id` as the person's own waiver.** The move, waiver included, was the
     session's. The record was right. `get_feature`'s description now says that `actor_kind` agent is a session
     acting for the person, its waivers included. This is a change of words only, with no test.
- **The second session, after the fixes.**
  - It saw the board unwrapped and the next step `fix`: "Register the PRD and link it to the feature, then ask for
    the PRD's approval in canopy (its requirements stage runs at medium)."
  - It named the session as the move's maker.
  - Its first call guessed `get_feature`'s arguments without loading the schema. Claude Code answered with the
    schema, and the session called again correctly.
- **The cost.** $0.015 and $0.007, about $0.02 together.

Not run here:
- The alerts and the `feature.waiting` notice, since no worker ran.
- canopy's own moves, since the feature has no stories.
- The UI.

### 16.5 C3, as built

C3 is built as §5 says (`USER_FLOWS.md` §W, §C10, §FL), with these decisions where the design left room. They follow
§16.1's principles: a spec without stories works as before; people decide what is irreversible; a refusal says what
to do next; a finalise never fails for a link it could not make.

**The records.**
- One migration (`90456e0a1134`, after C2's `a084cb2a2301`) adds `specstory`, `criterionevent`, `draftdependency` and
  `clientref`, and the new columns of §5 (with the review's three below: it was not on main yet). It runs forward,
  back and forward again on SQLite, PostgreSQL 16 and MariaDB 10.11, with `alembic check` clean on the two servers.
- `SpecStory.draft_task_id` is a plain id, not a foreign key: a draft task names its story, so a key back would close
  a cycle the table sort of a full delete cannot order (as C2's `epic_task_id`). The people and sessions in
  `CriterionEvent`, `SpecCriterion.verified_by_user_id`, `ClientRef` and `DraftPlan.finalized_by_user_id` are plain
  ids too: audit metadata, never a reason to keep a record.
- **Beyond §9.2:** `DraftPlan.delegate_on_link` and `finalized_by_user_id`. A mirrored plan's tasks exist only once
  the sync brings its items back, so the plan remembers the person's "delegate" and who asked until the
  reconciliation links them. From the review: `DraftTask.finalise_approved_at` and `finalise_digest` (what the person
  approved by finalising) and `DraftPlan.link_notes` (what linking could not do, kept).
- A story's reference is `S-<n>`, one past the highest in use; a criterion's is `AC-<story>.<n>` for a story's,
  `AC-0.<n>` for a feature-wide one on a spec with stories (the suite's story 0), and `AC-<n>` on a spec without
  stories. Both are unique per spec (`409 ref_taken`) and may be given (letters, digits, `.`, `_`, `:`, `/`, `-`).
- A story's narrative is composed from `as_a`, `i_want` and `so_that` on a create and on an update ("an" before a
  role starting with a vowel; a role with its own article keeps it: "As the owner"), unless the narrative is given.
- A story's task is a leaf task of the spec's project that implements this spec or none; giving it makes the task
  implement the spec. Deleting a story deletes its criteria and their history; its task stays.
- A criterion's priority, unset, is its story's (`effective_priority`).
- No delete removes rows through a subquery on its own table: MySQL refuses it (error 1093), so a spec's criteria go
  by their spec, not by a subquery on the criteria.

**Verdicts and evidence.**
- `specs.set_criterion_status` is the only writer of `SpecCriterion.status` (a static test, as C2's). The PATCH
  route, the evidence route and the demo seed go through it; the seed's verdicts are `source: seed`, by canopy.
- A resend that changes neither the verdict nor the evidence records no event (`event: null`). Evidence a call leaves
  out stays as it was: the route passes only the fields the call sets, so a verdict sent alone keeps the link and the
  note. A verdict back to `open` clears who verified it.
- `PATCH /criteria/{id}` keeps the verdict, the text and the verification a contributor's, as before C3; a criterion's
  story, reference, kind, priority and design reference are a planner's (`403 planner_only`), as the create is — a
  planner who plans the spec's project, since the second review round (below).
- A hand-off's `criteria_audit` stays the agent's attestation in its artifact; it sets no verdict. QA's cases set them
  in C4.

**What a task's sign-off reads.** `specs.criteria_for_task` answers, for a task whose spec has stories, the criteria
of the story it delivers (none for a task that delivers no story), and every criterion for a spec without stories.
The stage policy's `criteria_met`, a gate's criteria count and the readiness hints all read it. The brief's intent
(§10.4) names the task's feature and its story, and orders the criteria: the story's own, the feature-wide ones,
then the other stories' as context. A task whose spec has stories but that delivers none gets a note saying no
criterion is its own.

**Plans.**
- One draft task per story in a plan (`409 story_in_plan`), and a plan of a feature delivers only that feature's
  spec's stories (`422 invalid_story`). Finalising gives a story its task only when no live task delivers it (a
  cancelled one is replaced); otherwise a note says which task does, and nothing is overwritten.
- What finalising could not link is a note in the result (`links.notes`): a story another task delivers, a dependency
  that would close a cycle in the project's schedule, a profile below its floor, a profile with the suite not
  connected, a task that cannot be delegated. The finalise itself never fails for one. The plan keeps the latest 20
  (`link_notes`, each with when and whether a finalise or a reconciliation made it: a finalise's replace the earlier
  ones, a reconciliation's follow), so what a reconciliation after a sync left undone reaches a person
  (`GET /draft-plans/{id}`, `get_draft_plan`, the plan view).
- A draft task's profile is refused while the suite is standalone (`409 learning_suite_off`, nothing stored), as
  every profile is (C1's isolation). Its form is checked through `dev_profile_service.form_problems`, so only the
  modules C1 allowed import the pure resolver. A profile kept before the link went off is noted, not applied. (From
  §16.18 only the problems a write adds over the draft task's current profile are refused.)
- Draft dependencies become canopy's own `Dependency` rows, never tracker links. A re-finalise updates a dependency's
  type and lag rather than making a second one, and a dependency that would close a cycle with the project's other
  dependencies (a cross-project hand-off included) is skipped with a note.
- **The reconciliation runs in a session of its own**, after the sync committed (`tracker_sync.reconcile_plans`, after
  a sync, an ingest, a webhook and a subtree mapping). A failure is logged and the next sync tries again, so it never
  undoes the sync. It matches a draft task's item only to a task a sync made after the draft task itself (the task
  and its `ExternalRef` both), never to a task that was in canopy before, whatever id is recorded. It links only what
  that pass matched (`only=`): a link a person changed since an earlier pass stays changed. It replans when it made
  dependencies, refreshes open pages when it delegated, and moves the features that follow the stories it linked
  (§4.4) before its session commits.
- **The person's acts wait for the person's approval.** The profile and the delegation are acts of the person who
  finalised; a mirrored plan's happen at the reconciliation, so they apply only to what that person approved, as
  they approved it. Finalising stamps each draft task it pushed (`drafts.approve`: when, and a digest of the draft
  task's id, its item, its story and its profile); an edit, a dependency added or removed at either end, a parent
  deleted or a recorded push withdraws the stamp. The reconciliation acts only on a draft task still approved whose
  task a sync made after the stamp; for any other it links the task and says in a note why it did not act, and
  finalising again (the person there, the task linked) does it at once.
- A plan whose items a session recorded (`record-push`, `write_strategy=mcp`) has no `finalized_by_user_id`, and a
  draft task a session records loses its stamp: no person finalised what a session recorded, so its profile is not
  applied and its task is not delegated, and a note says so.
- `delegate` and `open_intake` need the `ai.work_queue` gate (`403 feature_disabled`). `open_intake` acts at the
  finalise, with the person there, or not at all. Delegation marks leaf tasks of type `task` that no one delegated
  yet, as the person who finalised and with the delegation route's own rules as they are when it happens: the gate
  on, and the person active, a contributor, and a planner who may edit the project or the task's assignee (a note
  otherwise). A profile is written through `dev_profile_service.write`, with the person's rights as they are then.

**The feature.**
- **The finalised plan's links (C2's finding 9, closed).** A feature's tasks are its specs' tasks, its stories' tasks,
  the tasks its finalised plans made (through the draft tasks, whatever the plan's shape) and its epic's descendants.
  `features_for_task` and canopy's following take the story and plan paths too.
- Where the feature's specs have stories, the story checks count them through their tasks: a story with no task
  stands in, having started nothing (`stories_have_tasks` names it); a story whose task was cancelled drops out, as a
  cancelled task did in C2. The feature's other tasks still count for components, QA, deploys and sign-offs.
- `stories_have_criteria` asks each story for a criterion of its own; feature-wide criteria are the feature's.
  `criteria_mapped` reads each criterion's `design_ref` and is `n/a` only without criteria, so a feature whose specs
  have criteria but no design references now shows it at design (a record: it blocks only at heavy).

**Client references.**
- The REST namespace is the caller's `client_namespace`, `default` when unset; the plugin's tools send
  `learning-suite` and take no namespace argument.
- Another person's reference is refused (`409 client_ref_taken`), naming nothing of the record. So is a reference
  given for a record under another parent (the reference of one spec's criterion sent for another spec): answering
  the record somewhere else would be wrong.
- Two creates racing with one reference: the unique key decides, and the loser answers the winner's record. A
  reference whose record is gone (deleted before C3 deleted references) is dropped and the create goes on.

**Not changed.** No new proposal item: the review queue's preview and `proposals.ts` are as they were.

**The plugin (0.5.0).** 196 tools, four new: `add_spec_story`, `update_spec_story`, `record_criterion_evidence` and
`add_draft_dependency`. `create_spec`, `create_draft_plan` and `propose_adr` take `feature_id` (the contract's name)
beside C2's `feature`; the criterion and draft task tools take the new fields; `finalize_draft_plan` takes `delegate`
and `open_intake`; `get_spec` carries each criterion's latest history (§16.6, and the review fixes below). Every
create sends a client reference. The spec, draft and ADR tools answer a refusal in the plugin's form (`ok`, `error`,
`what_to_do`), as the lifecycle tools do, the tools' own refusals included. No tool removes a draft dependency: §5.3
names four new tools, and the UI and the route remove one. Skills: `spec-driven-development`, `drafting-tickets`,
`working-a-feature`, `implementing-tasks`, `verifying-changes` and `persona-playbooks`.

**The frontend.** The Specs tab shows a spec's stories (add from the narrative's parts, delete) and its criteria
grouped under them, feature-wide last, each with its reference, kind, priority, design reference, evidence and
history (a page at a time). The draft plan view gives each task a story, adds and removes dependencies, shows the
stories the plan delivers with their tasks and what linking could not do, and, with the work queue on, finalises with
delegation and the intake, listing what it linked. The feature cockpit groups criteria under their stories. The grouping and wording are pure (`lib/specs.ts`,
`lib/drafts.ts`). The evidence form leaves an empty note out, so a verdict sent without one keeps the note.

**The demo seed.** One-Page Checkout's spec has four stories, each with its task, and five criteria: four of the
stories' and one feature-wide, each with a design reference; two met with evidence (a link, a note, cases), one
unmet, two open, each verdict set through the single writer with its history. The "Checkout fast-follows" feature,
planned past a skipped design stage, gains a spec of three stories with no task yet and four criteria, and its draft
plan's tasks deliver the stories, with one dependency and a client reference in the learning suite's namespace (made
by Rahul). Its plan checks fail as they should: the plan is a draft, and "S-1, S-2, S-3 have no task yet."
Payments' tokenization spec stays without stories; its criteria have design references, and one is met with evidence.
`tests/test_demo_seed.py` pins all of it and checks every new cross-reference in the dataset.

**Checks.** The backend's 801 tests (800 passed, one skipped as before), `ruff` and `mypy app` (222 files) clean;
the plugin's 30 tests, and its server's import with 196 tools (CI's smoke test now asks for the four new ones); the
frontend's lint, 372 tests and build. The migration as above on the three databases.

**Review fixes.** An independent review of C3 found eight problems. Each is fixed, with a test that failed before its
fix:
- **A person's deferred acts (high).** An agent token could edit or add a draft task of a finalised mirrored plan, or
  record an existing task's item as a draft task's push; the reconciliation then delegated that task, or wrote a
  floor, as the person who finalised. The acts now wait for that person's approval, and a task in canopy before the
  draft task is never matched (both in **Plans** above). The review asked to match only what a sync made after the
  finalise; a plan a session recorded was never finalised, so the match follows the draft task's own creation and
  the acts follow the finalise. `test_an_agent_cannot_delegate_a_task_by_recording_its_item`,
  `…_cannot_set_a_floor_by_recording_an_item`, `test_an_agent_ingest_cannot_complete_a_delegation`,
  `test_a_draft_task_changed_after_the_finalise_loses_the_persons_acts`,
  `test_a_task_synced_before_the_finalise_is_not_acted_on`.
- **The person's rights, now (high).** The deferred delegation checks the gate and the delegation route's rule for
  the person as they are at the reconciliation. Nothing else is deferred: the intake opens at the finalise, and a
  profile's write already checked the person's rights and the suite's link.
  `test_deferred_delegation_waits_for_the_work_queue_gate`, `…_needs_the_persons_current_rights`.
- **A story's task (high).** `POST /specs/{id}/stories` and `PATCH /spec-stories/{id}` with a `task_id` check
  `access.ensure_project_editable` on the task's project, as `PATCH /tasks/{id} {spec_id}` does (`403
  not_initiative_lead`); a task of another project stays `422 invalid_task`.
  `test_a_storys_task_takes_the_right_a_tasks_spec_does`.
- **Bounds (medium).** The single writer refuses evidence out of bounds for every caller (`422 invalid_field`): a link
  of up to 2048 characters, a note of up to 4000, up to 100 case references of 1 to 128 characters. A spec's bundle
  (`GET /specs/{id}`, so `get_spec`, one call again) carries each criterion's last 5 events (`history`, in short since
  the second round) and the count of the earlier ones (`history_omitted`), and `history=false` leaves them out. Both history routes answer a page
  (`events`, `next_cursor`; `limit` 200 by default, up to 1000; `cursor`).
  `test_evidence_and_its_history_stay_bounded`.
- **Isolation (medium).** A draft task's profile reads as null unless the suite is connected and its gate is on: the
  plan's detail (so `get_draft_plan`) and a draft task's create and update. No other C3 read shows a profile.
  `test_a_draft_tasks_profile_shows_only_while_connected`.
- **Notes kept (medium).** `DraftPlan.link_notes`, as in **Plans** above. `test_a_plan_keeps_its_latest_link_notes`
  and the notes asserted in the tests above.
- **Evidence links (low).** Only an http(s) link is taken, as C2's `source_url`, and the UI renders evidence links
  through `httpUrl`. `test_evidence_links_are_http_only`.
- **A feature follows reconciled stories (low).** The sync's own following ran before the reconciliation linked its
  tasks; the reconciliation now queues the tasks it linked and follows them before its session commits.
  `test_a_feature_follows_the_stories_a_reconciliation_links`.
- The plugin's own refusals (nothing to change, a field it cannot clear) say what to do, as canopy's refusals do.

**Contract 2.1 (the follow-up).** canopy speaks 2.1 (§12.5), and a suite at 2.0 still connects
(`test_a_suite_at_an_older_minor_still_connects`). `propose_adr` and `POST /architecture/adrs` take the proposer from
the caller's engineer when `proposed_by_id` is left out (`deps.current_engineer`, an agent token's issuer's), else
`422 no_engineer`; `null` records no one, as the UI's form and `create_adr` send. A decision's `component_ids`, on a
create and a `PATCH`, are its own project's components (`422 invalid_component`): before, the route took any
component. `propose_adr` takes `component_ids`. The plugin's `tests/test_requirements_tools.py` pins the 2.1 calls'
arguments against the tools. `test_a_proposal_takes_the_callers_engineer`,
`test_a_decision_names_its_own_projects_components`.

**Second review round.** A re-check of the fixes found six holding, two that could be bypassed and a new low, and the
bundle still too large. Each is fixed, with a test that failed before its fix:
- **A floor set before the finalise (high).** An agent token could give a draft task a floor (`minimum`, `required`)
  before the person finalised, and the finalise then wrote it as the person. A draft task's floor is a person's, as on
  `PUT /tasks/{id}/dev-profile`: an agent token that sets, changes or clears it answers `403 human_only` (`field:
  profile`, with `what_to_do`), on create and update (`drafts.check_floor`, comparing through
  `dev_profile_service.changes_floor`, so the resolver keeps C1's importers); the other fields stay open to it. While
  the suite is connected, the plan view shows each draft task's profile with its floor marked, the finalise confirm
  counts the tasks it gives a floor, and the result lists each profile it applied (`links.applied_profiles`: the
  task's id and key, the profile as written), not a count. `test_a_draft_tasks_floor_is_a_persons`.
- **A task's sign-off emptied (high).** The story fix checked a task given; clearing a story's task, deleting a story,
  moving a criterion to another story and deleting a criterion or a spec still emptied a task's sign-off on a role
  alone. One rule closes the class: **every structural spec write is a planning write on the spec's project** — the
  create, update and delete of a spec and of a story (its task set or cleared included), a criterion's create, its
  structural fields and its delete — checked by `access.ensure_project_editable` on the spec's project and on the
  project of each task the write links or unlinks (`403 not_initiative_lead`; `_plan_spec` in the specs router). A
  verdict, its evidence and a criterion's text stay any contributor's, as before C3, and a project with no owners and
  no team keeps the role rules. `test_structural_spec_writes_are_the_projects_planners`.
- **An older item, unexplained (low).** A recorded item whose task was in canopy before its draft task stays unlinked,
  now with a note naming the item and why, kept once however many syncs pass; a reconciliation that linked nothing
  commits its notes. `test_an_item_older_than_its_draft_task_is_a_note`.
- **The bundle's size (medium).** A criterion's history could still add about 115 KB to `get_spec`. The bundle now
  carries evidence in short: the criterion's and each event's note cut to 280 characters (`evidence_note_cut`), case
  references as a count (`case_refs_count`), links kept — an event's left to the criterion when it is the criterion's
  current link (`evidence_url_current`). The history routes keep the whole events; no tool pages them (the UI does).
  Measured: a criterion without evidence is about 0.5 KB of the bundle, and with one verdict at the maximum sizes
  about 3.4 KB (the test asks under 4 KB); twelve such verdicts with one link, about 5.7 KB; five shown events each
  with its own 2 KB link, about 14 KB, as links are kept. `test_a_specs_bundle_carries_evidence_in_short`.

The local run with nested sessions is recorded in §16.6.

**C3 follow-ups.** The L-4 contract review found acts that decide for a person still open to an agent token, and some
rough edges in the tools. Each is held or fixed, with a test that fails without its fix
(`backend/tests/test_agent_person_only.py`, `plugin/mcp_server/tests/test_person_only_tools.py`); §14.2 lists the acts:
- **A decision's formal review.** `POST /architecture/adrs/{id}/comments` took any kind and `engineer_id` from a
  contributor, so a session could approve as a stakeholder and move `can_accept`. An agent token now posts kind
  `comment` only, as its issuer: the issuer's engineer, or, for an issuer with no engineer record, `author_name` "Name
  (agent: its label)". A review kind, another `engineer_id` or an `author_name` answers `403 human_only` with the
  field. A person's posts are as they send them.
- **An outcome's verdict.** An agent token that sets or changes an outcome's `status`, on the create or the update,
  answers `403 human_only`; resending the verdict it has passes, and a new outcome starts `pending`. Its numbers,
  statement, metric and target stay a planner's, a session's too, and `update_outcome` takes the `target_date` the
  learn stage asks for.
- **A criterion's waiver.** `waived` is a person's verdict: an agent token may not set it, nor change a criterion a
  person waived (its verdict, or the evidence behind the waiver). The check (`specs.check_waiver`) runs in
  `set_criterion_status`, the one writer, where the actor is known, so every path to it holds. Nor may it edit what a
  waiver covers (the criterion's text, verification or structure: `specs.check_waived_edit`, in the PATCH route, after
  the edit and before the commit). A resend that changes nothing passes. A session records met or unmet and says in
  a note why a criterion might be waived; the skills and `CLAUDE.md` say so. A hand-off's `criteria_audit` still sets
  no verdict.
- **A waived criterion, deleted.** Deleting a criterion a person waived takes their decision with it, so an agent token
  may not delete one, nor a story or a spec that holds one: `DELETE /criteria/{id}`, `/spec-stories/{id}` and
  `/specs/{id}` answer `403 human_only`, `field: status`, with the waived criteria (`waived`, up to 20, and
  `waived_count`) and `what_to_do` (`specs.check_delete`, after the planning check and before anything is deleted).
  A criterion that is not waived, beside a waived one too, and a story or a spec that holds none stay a session's to
  delete, since the suite removes criteria while it drafts requirements. No tool deletes these records; the guard
  holds for a session that calls the API. Deleting a whole project (`DELETE /projects/{id}`, an architect's) still
  takes its specs with it, waived criteria included, whoever calls it.
- **A refused edit leaves nothing.** `check_waived_edit` compares the criterion after `update_criterion` has flushed,
  so the route now rolls the request back on a refusal, as the gate and work routes do, rather than leaving it to the
  session's close. Nothing on that path publishes an event, appends a `CriterionEvent` or queues a story for
  `follow_stories`. `test_a_refused_edit_leaves_nothing_behind` watches the in-process event subscribers and both
  story hooks, sees the edit reach the database inside the request, and finds the criterion, its history and its
  `updated_at` as the person left them; it fails if the refusal commits the edit or if anything publishes before the
  check. It passes without the explicit rollback too, since the session's close rolls back.
- **A draft task's floor, removed.** Deleting a draft task takes its floor away as clearing it would, so an agent token
  that deletes a draft task whose profile carries a floor, or a plan holding one, answers `403 human_only`
  (`drafts.check_delete`, which reads the stored profile as `check_floor` does).
- **The same fitness rule twice.** `POST /architecture/adrs/{id}/fitness` with a rule the decision has (the same kind,
  source and target) adds nothing: it answers the rule there, `existing: true` with a 200, its description as first
  written, as a create resent with its client reference answers (§5.4). Another kind or the other direction is
  another rule. A rule carries no client reference, so the match is by content: an identical second rule only
  counted the same violation twice in the drift score (each rule's violation is its own, `fitness:<id>`).
- **The tools.** A `feature_disabled` refusal's `what_to_do` names the gate the route reported (`error.feature`), not
  always `planning.lifecycle`. An empty `update_spec_story` or `update_spec_criterion`, and a `clear` of a field it
  cannot empty, answer in canopy's refusal form: `status_code` 422, an `error` with its code (`nothing_to_change`,
  `invalid_field`) and `what_to_do`. `comment_adr`, `add_adr_fitness`, `add_outcome` and `update_outcome` return
  canopy's refusals in that form, with their hints, where they raised before.

### 16.6 C3's local run

On 2026-12-11 canopy ran locally as in §16.4: a scratch SQLite database migrated to head (`90456e0a1134`), the first
admin with an engineer record, the native project `LOCAL`, and an agent token. A scratch copy of the plugin (0.5.0),
with literal values in its `.mcp.json` and no `userConfig`, was loaded into four nested headless sessions (the small
model):

- **The tools as the session sees them.** All 196 of canopy's tools, the four new ones among them, and the skills
  `drafting-tickets`, `spec-driven-development` and `working-a-feature`. No session loaded a skill: the tools and
  their answers were enough.
- **The first session** was asked to write down the requirements of a new idea, "Order notes", and plan it, without
  finalising.
  - `create_feature` made `LOCAL-F1`, and `create_spec` linked the spec to it. `add_spec_story` made `S-1` and `S-2`,
    each narrative composed from its parts.
  - `add_spec_criterion` made `AC-1.1` and `AC-2.1`, one for each story, and `AC-0.1`, feature-wide and
    non-functional. Each has its design reference.
  - `create_draft_plan` named the feature, with a client reference. `add_draft_task` made one task per story, each
    with its `story_id`, and `add_draft_dependency` joined them (FS).
  - It read the spec, the plan and the feature back, then reported the plan checks:
    - `stories_have_criteria` ("3 criteria over 2 stories."), `criteria_verifiable` and `criteria_mapped` ("Each of
      the 3 criteria maps to the design.") pass;
    - `plan_finalised` ("Order notes: plan is still a draft.") and `stories_have_tasks` ("S-1, S-2 have no task
      yet.") fail, as they should before a finalise.
  - It listed the choices of its own a person should check: the problem statement, the verification methods and the
    estimates.
- **A person finalised the plan** over the REST route, with `delegate` and `open_intake`.
  - The finalise made two tasks, `LOCAL-1` and `LOCAL-2`, and gave each story its task. It linked the spec and made
    one dependency.
  - It delegated both tasks, switched the intake on, and left no notes.
  - The plan checks then passed ("Each of the 2 stories has its task."), and `stories_built` waited on "S-1
    (LOCAL-1), S-2 (LOCAL-2)".
- **The second session** was asked to record the shopper story's criterion as met, with its evidence, and to say who
  set it and when.
  - `record_criterion_evidence` recorded `open → met`, with the link, the note and the case `V-1`. It was set by the
    session for the person (`actor_kind` agent, with the token's id).
  - The feature's `criteria_met` read "1 of 3 met or waived."
- **What it found, fixed: a session could not read a criterion's history.** The session said it "did not find a
  separate criterion-history endpoint". The history was the REST route's and the UI's alone, although the tools'
  descriptions spoke of it.
  - `GET /specs/{id}/history` now answers every criterion's changes on a spec in one read, each naming its
    criterion.
  - `get_spec` first took `history=true`. A third session, asked for each criterion's history, called
    `get_spec(spec_id=1)` without loading the tool's schema. That call succeeded, so the session never saw the
    argument, and it told the user that canopy keeps no per-criterion history.
  - A call that succeeds without the schema never shows the session the tool's description. What a session needs
    must be in the default answer, so `get_spec` now puts each criterion's history on it by default, and
    `history=false` leaves it out.
  - A fourth session, asked the same question, answered with who set the verdict, when, and with what evidence.
  - Tests: `test_verdicts_evidence_and_history` (the spec's history, with another spec's left out) and
    `test_a_specs_history_goes_on_its_criteria` (the plugin). Both failed before the fix.
- **Seen, not changed (older than C3).** The sessions called deferred tools with guessed arguments
  (`get_feature(feature_id=…)`, `list_doc_references()`). Claude Code answered with the schema, and they called
  again correctly.
- **The cost.** $0.022, $0.012, $0.010 and $0.007, about $0.05 together.

Not run here:
- A mirrored plan's reconciliation after a sync, since no tracker was connected. The tests cover it.
- Profiles on draft tasks, since the suite was not connected.
- The UI.

### 16.7 C4, as built

C4 is built as §6 says (`USER_FLOWS.md` §AE, §LS5a, §W2, §G8, §L21). Where the design left room, it was decided for
now by three principles: one person works in several sessions; canopy owns the stage and the records while the suite
does the work; a person's acts stay a person's. Each part below says whether it works standalone.

**The story template (§6.1).**
- `stage_policy.TEMPLATES` holds two templates: Appendix A's (`agentic-delivery`, "Agentic delivery") and
  `feature-stories` ("A feature's stories"). A `Template` builds its columns and their policies, and names the column
  for each purpose (backlog, ready, work, review, qa, signoff, done, cancelled). `policy_template.suggest_moves` sends
  the cards of a column the template lacks to the column for what theirs was for, so a board's cards land in Build,
  Review and Verify as they land in Appendix A's In Progress, In Review and QA.
- `POST /projects|teams/{id}/workflow/apply-template` takes `template`, one of the two keys. Left out, it is Appendix
  A's, so earlier callers are unchanged; another key answers 422. Applying stays people-only.
- Three changes from §6.1's table:
  - Build repeats Ready's `dependencies_done` and `no_open_blockers` (block). A person who moves a story into Ready is
    warned, not stopped (AGENT_EXECUTION's D4), and a predecessor can be reopened after the move, so the pull into
    Build is where an agent is stopped.
  - Build carries Appendix A's plan checkpoint (required, with the default conditions), and Review checks
    `plan_approved`. A one-way door, an unsettled decision or a low-confidence plan waits for a person before any
    code. A plan a person must approve ends the claim (`gated`, `plan_approval`); the approved task is offered again,
    and the next claim builds on that plan.
  - Each agent column's instructions say what its session does. Verify's say what pass, fail and skipped do, per
    spec shape: with stories, a feature-wide criterion that could not run is a skipped case, not a concern, and does
    not hold the story (§16.8); without stories, every criterion counts, so a skipped one holds the story at Verify
    until it is met or a person waives it (§16.9).
- Sign-off is a decision column: a `signoff` gate, always, for the project's planners, decided in canopy (a pull
  request's approval does not count). It takes a QA report of `pass` or `concerns`, the findings for the person who
  signs off, while `criteria_met` still blocks an unmet criterion (§16.9). Neither the requester nor anyone who handed off work may decide unless no one else may, so a person
  working alone decides their own story. Approve → Done, changes → Build, reject → Cancelled. Done waits for the pull request merged, as the
  GitHub sync sees it.
- Standalone too: the template needs nothing of the suite.

**Distinctness by session (§6.2).**
- `distinct_actor` takes `by`: `token`, the default, so every policy stored before C4 reads as it did, or `session`
  (`stage_policy.DISTINCT_BY`, checked in `parse_check`). By session, two claims of one person under one token are
  distinct when both carry a session reference and the references differ. With a reference missing on either, the
  token rule decides and the message says why.
- The session asking reaches the check at claim time and in the queue. `GET /work/queue` takes `session_ref` (at most
  2000 characters), which `find_work` sends, so the same person's other session is offered the review it may claim. A
  per-caller server serves many sessions and sends none. A claim refused at claim time carries the check's message
  (`detail_text`).
- **A held claim, by role.** A token at its claim limit gets back the claim it holds only in the same role (and for
  the task named). A claim in another role is another session's work, so `claim_limit` answers with `claim_ids` and
  `held_roles`. Before, a reviewer session under the implementer's token was handed the implementer's claim. It is
  not decided by session reference, since after a clear the server's new id would lose its own claim. Since the
  review (§16.9), a claim named by `task_id` in the same role comes back whatever the limit — how a session resumes
  after a clear — and any held claim comes back only once its stage's claim-time checks pass for the session asking.
- **Every session of a claim** (§16.9). The plugin stamps a claim with its own environment's reference, never a tool
  argument, and every claim-bound call carries it; `WorkClaim.session_refs` (migration `b7c4e19a2d6f`, at most 20 of
  200 characters, written by `work_service` alone) keeps each session beside the one that made the claim. By
  session, `distinct_actor` compares the asking session with every reference on every claim of the compared role in
  the current round.
- How distinct, in words (pure `stage_policy.distinctness`): "a different person", "a different token", "the same
  person, a separate session (as the sessions say)" and "the same session"; a by-session result is attested, the
  sessions' word (§16.9). With no reference to compare: "the same token, with no session
  reference to tell its sessions apart". A review or QA report answers `distinct` against every hand-off before
  it, the weakest of them (§6.2; at first only the latest): the level, the label, the latest hand-off and the role
  that built it. A gate answers the task's latest review and
  latest QA report, each with its distinctness.
- Standalone too.

**Provenance and citations (§6.3).**
- A plan, a hand-off, a review and a QA report take `provenance` and `citations`, both optional. Connected,
  `learning_suite.artifact_fields` keeps them after the pure checks `suite_vocabulary.check_provenance` and
  `check_citations`:
  - provenance: the suite's and the contract's versions; the profile used (`effort`; `stages`, a stage to its effort
    as `claim.profile.effective` hands it out, or a list of tokens; `kits`, `skipped`, `waived`, each a list of at
    most 64 tokens — so the claim's effective profile can be sent as it came, its `skip`, `lead` and floor
    dropped); `reasoning` (a name to a level); `cross_validation` (`blind_second_review`; `verified` and `refuted`,
    counts); `distinct` (a name). Tokens and numbers only, at most 4 KB; keys canopy does not know are dropped and
    named in the answer's `provenance_dropped` (`submit_plan`, `submit_work`, `submit_review`; empty standalone,
    as fixed after the review, §16.9);
  - citations: at most 100, each 1 to 300 printable characters, a repeat kept once;
  - a bad shape answers `422 invalid_provenance` with the problems, before anything is saved.
- They are kept only on an artifact made under a claim, so a person who edits a plan never carries a session's
  provenance forward.
- Standalone, nothing is kept, and `hide_artifact_fields` hides what was kept while connected from every read until
  the link is on again.
- Citations stay in their own field; a review's `checked` is the session's own list, at most 100 items of 1 to 300
  characters. While connected, the traceability ledger reads the citations of every artifact of the work (a citing
  review counts as checked; each citing artifact is listed in `cited_by`, counted as `cited`); standalone it reads
  `checked` alone. It reads `ADR-12` as well as `ADR-0012`, at most nine digits, and never reads `ADR-120` as
  `ADR-12` (`traceability_service._mentions` compares the number whole). (As fixed after the review, §16.9.)

**A hand-off's pull request (§6.4).**
- `ingest.parse_pull_request_url` reads `https://<host>/<owner>/<repo>/pull/<number>`. Whatever follows the number is
  dropped, and an address longer than 255 characters (MySQL's VARCHAR) is not read as one.
- `ingest.link_pull_request` gives the task the cached row for that repository and number, found as spelled, then
  case-insensitively, if the repository is one of the project's (the map, else its GitHub code bindings; else
  `repository_not_in_project`). Otherwise it makes one from the address: "Pull request #<number>", state `unknown`,
  no branch (a hand-off's branch is the session's text, never the pull request's). A row another task has, or whose
  sync-seen keys name another task, is never taken (`linked_elsewhere`), and an address that is not a pull request's
  links nothing (`not_a_pull_request`). Two hand-offs naming one new pull request at once: the second reads the
  first's row inside a savepoint and answers `linked_elsewhere`, never a 500. The GitHub sync later finds the same
  row, case-insensitively, and writes GitHub's spelling of the repository, the state, the title and the branch.
- `PullRequest.link_basis` (§16.9): a hand-off's link is `named` until the sync's key match (`ingest.settle_link`)
  makes it `keys`, or moves it to the task its keys name (`pull_request_moved` on both tasks). A named link
  satisfies a bare `pr_linked` only, never moves a card and is never a merge. The checks read the pull request the
  latest hand-off named, else the latest `keys`-linked one (`policy_service.checked_pull_request`).
- It links before the checks, so `pr_linked` reads it, and a refusal undoes it with everything else. The claim keeps
  the address and the branch, which must be a git ref name (`422 invalid_branch`); the brief's conventions take a
  branch only from a row the sync saw.
- The answer's `pr_link`: `url`, `linked`, `reason`, `repo`, `number`, `pull_request_id`, `state`, `link_basis`,
  `created` and `kept`, with a message. The dry run (`GET /tasks/{id}/advance-check?pr_url=`, `work_service.handoff_pull_request`)
  writes nothing, and its checks read the pull request as linked. Its answer, and a refused hand-off's, say "would be
  linked" with `kept: false` (§16.8).
- canopy takes the session's word for which pull request it is, never for its state: `pr_linked` passes on the link,
  while `open` and `merged` wait for the sync's own match.
- Standalone too: the link is the queue's.

**QA cases set their criteria (§6.5).**
- A case names `criterion_id` or `criterion_ref` (`AC-1.2`, at most 32 characters, matched case-insensitively; §16.9)
  and may carry its own `ref` (at most 128 characters). It may name the task's own criteria
  (`specs.criteria_for_task`: its story's, or all of a story-less spec's) and the spec's feature-wide ones. Another,
  or an id and a reference that disagree, answers `422 invalid_criterion` with `criterion_ids` or `criterion_refs`,
  before anything is saved.
- Per criterion, a failed case makes it unmet, or else a passed one met. Skipped cases alone leave it as it was. A
  person's waiver stays, and the answer reports it. A pass never overturns another task's failed verdict (skipped,
  `unmet_by_another_task`, with that task's key).
- Each verdict goes through `specs.set_criterion_status`, with `source` `qa_report` (a VARCHAR member, so no
  migration) and the QA session and its claim as the actor. The evidence comes from the cases that decided it: a note
  that names the report, its revision, the task and the verdict ("QA report r1 on PAY-1: met"), then each case's
  reference, steps, expected and actual; and the cases' references. The report is the evidence, so an earlier
  evidence link is cleared.
- It runs on any verdict, before the checks, so Sign-off's `criteria_met` reads what QA found. A pass whose case
  failed is refused there, and the refusal undoes the verdicts with everything else.
- The answer's `criteria` has `updated` (`criterion_id`, `ref`, `from_status`, `to_status`, `changed`, `kept`),
  `skipped` (`reason`: skipped, waived or `unmet_by_another_task`, with a message) and `kept`. A refusal's detail
  carries it too, with `kept: false` and words that say nothing was kept (§16.9).
- Standalone too: the verdicts are canopy's records.

**The profile on a claim (§6.6).**
- `WorkClaim.profile` (JSON) comes with migration `8d5e021fef9a`, after C3's `90456e0a1134`. It was run up and down
  on SQLite, PostgreSQL 16 and MariaDB 10.11, with `alembic check` clean.
- `work_brief.claim_profile` makes it, connected only, once the claim's reservation is won:
  - `stage`: the role's, from `suite_vocabulary.ROLE_STAGES` (implementer build, reviewer review, qa verify); none
    for a team's own role;
  - `effort`: that stage's, or else the profile's;
  - `effective`: tokens only, as in the brief's learning block;
  - `violations`: at most five.
  It is at most 2 KB, leaving the long lists out first and naming them in `omitted`.
- Every read of a claim carries it (`claim_read`: the claim made, one claim, the list, the hand-off's answer, the
  release, usage, the task's execution and the Agents view). It is hidden while standalone.

**Not changed.** No new table, route, tool, gate or proposal item. The template rides `ai.stage_policy`, and the rest
rides `ai.work_queue` and the link. canopy's own `task-implementer`, `change-reviewer` and `qa-verifier` stay as they
are, for standalone use.

**The plugin (0.6.0).** 196 tools, none new.
- `find_work` sends the session's reference, and since the review every claim-bound call does too, from the server's
  own environment (§16.9).
- `submit_plan`, `submit_work` and `submit_review` take `provenance` and `citations`, and answer
  `provenance_dropped`.
- `submit_work`'s `pr_url` answers `pr_link` (with `link_basis`), and `check_advance` takes `pr_url`.
- `submit_review`'s cases name `criterion_id` or `criterion_ref` and `ref`, and answer `criteria` (with `kept`).
- `claim_work` says a token holds a claim per role and answers `claim.profile`; `get_task_execution` answers
  `distinct`, the provenance and the profile.
- Hints for `invalid_criterion`, `invalid_provenance` and `claim_limit` (with `held_roles`).
- canopy still speaks 2.1 (`suite_vocabulary.CONTRACT_VERSION`, pinned by the plugin's tests).

**The skills: the brief's item from the M2 trials.** C1 and C2 had put one connected line in each of the eight
overlapping skills, pointing at the brief's learning block. `working-a-feature`'s runbook still told a session to drive
the lifecycle itself, and in a trial a session did so around the suite. Each line is now firm, and names what the
suite prints:
- `implementing-tasks`, `reviewing-changes`, `verifying-changes` and `working-the-queue` run the command
  `learning.run` names, and make only the canopy calls it prints;
- `spec-driven-development`, `drafting-tickets`, `writing-adrs` and `updating-canopy` make only the calls
  `canopy_feature.py next --feature <KEY>` prints for a feature's step;
- `working-a-feature` opens the feature with `/review-context:feature <KEY>` and then does the same; its
  stage-by-stage sections are for standalone;
- `working-with-the-learning-suite` says what canopy keeps of the suite's work at each stage.

**The frontend.**
- Pure `lib/provenance.ts`, with tests: the provenance as lines, each citation's kind (a decision, a rule, a
  criterion, a context path, an organisation source), the distinct line, a claim's profile in a line, a QA report's
  cases.
- The task panel's **Agent work** shows the review and QA cards with their findings and cases, how distinct each was
  (marked when "the same session"), the suite's record, what each artifact cites, and each claim's profile — every
  claim the task has had, under **Claims**, since the review (§16.9).
- The gate page shows the same, under "Recorded by the learning suite", and the claim it holds with its profile.
- The Pipeline's "Start from a template…" ("Reset to a template…" once a project has policies) chooses between the
  two templates for a project.

**The demo seed.** Payments' "3-D Secure challenge flow" runs through the connected queue. It is a task already in
progress under a spec without stories; a new task was not added, since seeded tasks are chained and a new one would
shift the schedule.
- After the link connects, three tokens of its own take it (build, review, QA), since Appendix A compares tokens.
- Its plan was gated, and the director approved it (the tokens' issuer may not approve their work).
- Its hand-off names pull request 421, which the sync had matched to the task by its branch (it starts with the
  task's key; the title names no task), so the link is the sync's own (`keys`).
- Its review passes with one minor finding.
- Its QA report passes: `AC-2` met by `QA-3DS-1`, and `AC-3` skipped and still open.
- A Sign-off gate waits on a person.
- Each artifact, the plan too, carries the suite's provenance (the version and contract from the link's last
  handshake) and cites the vault decision and a code path (§16.9).
- `tests/test_demo_seed.py` pins it, with every new cross-reference.

**Decided for now.**
1. `by: token` stays the default. `by: session` needs a reference on both claims and otherwise falls back to the token
   rule and says so: one person's sessions count as two only when canopy can tell them apart.
2. How distinct is said in four phrases a person reads at once, computed when read and never stored.
3. A held claim is returned by role, not by session reference, and only once its stage's claim-time checks pass
   for the session asking (§16.9).
4. The story template adds Build's checks, the plan checkpoint and Review's `plan_approved` to §6.1's table.
5. Provenance and citations are kept only while connected, only under a claim, with the shape checked and unknown
   keys dropped. Citations stay in their own field, and the ledger reads them only while connected (§16.9).
6. A hand-off's pull request is the session's word for which (`named`, in one of the project's repositories), the
   sync's for its state and for a card's move (`keys`), and never another task's. Standalone too (§16.9).
7. QA's cases set verdicts on any verdict: fail before pass, skipped leaves it, a waiver stays, a pass never
   overturns another task's fail, and feature-wide criteria may be named, by id or reference. Standalone too.
8. A claim's profile is kept only while connected, set once when the claim is made.
9. The seed reuses Payments' task rather than adding one.
10. Isolation: the gate off and the link standalone each hide the suite's records, and neither stores new ones.
11. From the local run: the link's answer says whether it was kept.
12. From the local run: Verify's instructions say what a skipped case does.

**Checks.** The backend's 853 tests passed (1 skipped; its 2 warnings come from tests C4 did not touch), with
`ruff check .` and `mypy app` (222 files) clean. The plugin's 47 tests passed, its pyflakes check was clean, and its
server imported with 196 tools. The frontend's lint, 383 tests (35 files) and build passed. The migration ran on the
three databases, as above. The new tests for the template, distinctness, provenance, the pull request, QA's cases,
the claim's profile and the local run's fixes were seen to fail without their change, as were nine of the plugin's
ten; the isolation tests fail when the reads stop hiding.

**Contract 2.2, for L-8.** C4 adds only new calls, optional arguments and answers, so canopy stays at 2.1 and a 2.1
session works unchanged: the plugin's `tests/test_contract_pin.py` pins all 48 calls of 2.1 against the tools (each
2.1 argument still taken, every addition optional; C5's `push_knowledge_index`, the one call not built then, has been
pinned with the rest since C5, §16.10). A suite that
works the queue (the umbrella's L-8) needs the following in contract 2.2, a minor version. (Rewritten after the
review, §16.9.)

*New calls* — 2.1 has none of them. Arguments marked `?` are optional; every answer is an object.

| Call | Arguments | What canopy answers |
|---|---|---|
| `find_work` | `role?`, `project_id?`, `team_id?`, `repo?` (the plugin adds the session's reference itself: `GET /work/queue?session_ref=`; a per-caller server sends none) | `{role, roles, ready: [{task_id, key, name, project_id, project_key, status, stage, pull, rank}], reasons}`; where a column compares by session, the same person's other session is offered the review |
| `check_advance` | `task_id`, `to_status?`, `with_handoff?`, `pr_url?` | the evaluation `{target, allowed, failures, warnings, results}` — each result `{check, label, enforcement, fact: observed \| attested, passed, message, applies_to}` — and, with `pr_url`, `pr_link` with `kept: false` (nothing is written) |
| `get_task_execution` | `task_id` | `{task_id, delegation, stage, worked_by, active_claim, claims, artifacts, gates, events, exit_contract, readiness, tracker_transition}`; each review's and QA report's `distinct` `{level: person \| token \| session \| same, label, compared_with, handoff_id, role}`; each artifact's `data.provenance` and `data.citations` (connected); each claim's `profile` and `session_refs` |
| `get_gate` | `gate_id` | the gate (`kind`, `status`, `title`, `prompt`, `options`, `evidence`, `allowed_decisions`, `may_decide`, `decision`, `response_note`, `response_data`, `tracker_transition`, …) and its `distinct`: the task's latest review and QA report, each `{level, label, kind, artifact_id, …}`; its artifacts carry their own `distinct`, provenance and citations |
| `wait_for_gate` | `gate_id`, `timeout_s?` (at most 25) | the gate as `get_gate` answers it, once decided or when the wait ends |
| `list_gates` | `status?`, `mine?`, `project_id?`, `task_id?`, `kind?` | the gates, each as `get_gate` answers it |
| `ask_human` | `claim_id`, `title`, `prompt`, `options?`, `allow_text?`, `kind?` (question \| escalation) | the gate it opened; the claim ends and the task waits for the person's answer |
| `report_progress` | `claim_id`, `note?`, `steps?`, `branch?` (a git ref name, else `422 invalid_branch`), `pr_url?` | `{directive: continue \| stop, reason, lease_expires_at, heartbeat_interval_s}` |
| `release_work` | `claim_id`, `reason`, `note?`, `needs_human?` | the claim, ended |
| `list_knowledge` (C5, §16.10) | `project_id?`, `kind?`, `component_id?`, `adr_id?`, `include_retired?` (a component alone reads what reviewers know about it; with `include_retired`, the index filtered by the component) | labelled `{trust: "content", about, ...}`: `{entries, summary}` — each entry with `shown_state`, `personal` and a run recipe's `targets`; the summary's counts, components without a profile, `rules_never_cited` and `rules_often_waived` (house rules and decision checks, each with its `kind`), `run_recipes` (`repo`, `repo_key`, `mapped`, `targets`) and the stale count — or, for a component, `{house_rules, decision_checks, profiles, lessons, run_recipes}` |

*Changed calls* — in 2.1 already; what they gain is optional.

| Call | New arguments | What canopy answers now |
|---|---|---|
| `claim_work` | none (the plugin sends the session's reference with the agent's details) | `claim.profile` (connected): `{stage, effort, effective, violations, omitted?}`, and `claim.session_refs`. **The held-claim rule:** a token's claim found by `task_id` comes back whatever the limit; at the limit with no `task_id`, the claim it holds *in that role*; both pass the claim's stage's claim-time checks for the session asking first (so a reviewer session under the builder's token is never handed the build). Refusals: `409 claim_limit` with `claim_ids` and `held_roles`; `409 not_ready` with `reasons: ["same_actor"]` and `detail_text` |
| `submit_plan` | `provenance`, `citations` | kept on the plan (connected), and `provenance_dropped`: the keys canopy did not keep; `422 invalid_provenance` with `problems` |
| `submit_work` | `provenance`, `citations`; `pr_url`, an argument already, now links the pull request; `branch` must be a git ref name | `pr_link`: `{url, linked, reason?, repo, number, pull_request_id, state, link_basis: keys \| named, created, kept, message}` (`named` is the session's word until the sync's key match corroborates it); `provenance_dropped`; `409 checks_failed` carries `pr_link` with `kept: false`; `422 invalid_branch`; `422 invalid_provenance` |
| `push_knowledge_index` (C5, §16.10) | `scope_level?`, `scope_label?`, `source_version?`, `complete?` (needs `source_version`), `retired?`, `home_doc_id?`; an entry's `targets` (a run recipe's) | `{added, updated, unchanged, retired, not_found, visibility, unmatched, scope}`; refusals by code: `422 too_many_entries`, `invalid_ref`, `invalid_title`, `invalid_kind`, `invalid_level`, `invalid_state`, `invalid_counts`, `invalid_targets`, `invalid_scope_label`, `invalid_version`, `version_required`, `complete_and_retired`, `duplicate_ref`, `workspace_by_name`, `invalid_home_url`, `invalid_adr`, `invalid_components`, `invalid_component`; `403 not_planner`, `home_not_writable`, `impersonating`; `404 home_doc_not_found` |
| `submit_review` | `provenance`, `citations`; each case's `ref`; a case names its criterion by `criterion_id` or `criterion_ref` (`AC-1.2`, any case), which now sets it; `checked` at most 100 items of 1 to 300 characters | `criteria`: `{updated: [{criterion_id, ref, from_status, to_status, changed, kept}], skipped: [{criterion_id, ref, reason: skipped \| waived \| unmet_by_another_task, task_key?, message}], kept, message?}`; `409 checks_failed` carries it with `kept: false`; `provenance_dropped`; `422 invalid_criterion` with `criterion_ids` or `criterion_refs`; `422 invalid_provenance` |

Every claim-bound call (`report_progress`, `submit_*`, `ask_human`, `release_work`) also carries the session's
reference, which canopy keeps with the claim's sessions (§6.2); the plugin takes it from its own environment, never
from an argument. QA's `learning.run` stays null until the suite names its verify command (L-5); canopy's map is
`suite_vocabulary.ROLE_COMMANDS`. 2.2's handshake may carry the suite's role → command names in its vocabulary, so a
command the suite names later reaches the brief without a change to canopy.

The vocabulary gains `distinct_actor`'s `by` (`token` | `session`), the template key `feature-stories`, and the
criterion history's source `qa_report` (`get_spec`'s `history`). The forbidden list does not change: applying a
template has no tool and stays a person's, in canopy's UI.

**Left open.**
- The board's cards show neither the provenance nor the distinctness (§13 put them on the board too). The task panel
  and the gate page show both.
- A team's columns take a template through the API alone; the Pipeline's choice is a project's.
- In the story template Sign-off now takes a QA report of `concerns` as well as a pass, its findings for the person
  who signs off (§16.9); `fail` sends the story back.
- A refused hand-off keeps nothing, a QA report's evidence included; the session sends it again with the fix.
- Contract 2.2 is not released. canopy's copy of the contract (§12.4) still waits for the suite's file. (Released
  since: §16.13.)

### 16.8 C4's local run

On 2026-12-12 canopy ran locally as in §16.6, on a scratch SQLite database migrated to head (`8d5e021fef9a`). The
setup:
- the first admin, with an engineer record, and the native project `LOCAL` on the story template;
- the link, connected by a handshake (suite 0.21.0, contract 2.1), and the project's profile (heavy, review light,
  the `pythonic` kit);
- an accepted decision, "Exports stream rows, never load a whole table", and the task `LOCAL-1`, "Export refunds as
  CSV", which implements it and delivers the one story of an approved spec: two criteria of the story's own and one
  feature-wide. The task was delegated and the intake on;
- one agent token for every session, as one person's plugin has.

A scratch copy of the plugin (0.6.0) was loaded into six nested headless sessions (the small model), each with
canopy's tools and `Read` only. From the third session on, the working tree held the change, a streaming export and
two tests, which the person had run first (2 passed). A loop stood in for the person to approve the plan gate, and the
person answered a question through the REST route.

- **Build.**
  - The first session claimed `LOCAL-1`. Its `claim.profile` read build, heavy, review light, `pythonic`, no
    violations. It recorded its plan with the suite's provenance and citations (`ADR-1`, a `CTX:` path).
  - The plan gate opened ("Fewer than 5 agent-worked tasks have reached done in this project"), and the claim ended
    at the gate. The person, the token's issuer, could approve it because no one else may decide.
  - The second session, after the approval, claimed again and gave the task back with a note: with no code and no
    shell, it would not hand off results it could not show.
  - The third, with the working tree, read the files, dry-ran the hand-off and handed off with the pull request's
    address, and the card moved to Review. Its criteria audit marked the story's two criteria met and the
    feature-wide one unmet, since there was no timed test.
- **Review.**
  - A fourth session under the same token was offered the task by `find_work`, which sent its session reference,
    and claimed it (review, light).
  - Its review read `concerns`, with two findings (the plan's timed test is missing; no test covers an empty month),
    and cited `ADR-1`.
  - The card moved to Verify, and canopy said of the review: "the same person, a separate session". The decision's
    traceability counted the review, through the citation in its `checked`.
- **Verify.**
  - A fifth session claimed QA (verify, heavy) and filed `concerns`. It could not time a month's export, and would
    not pass a criterion it had not run.
  - Sign-off takes a pass alone, so canopy refused the report and kept nothing. The session asked a person, with
    three options: time a month of data and run QA again, have a person waive the criterion, or accept it and move
    the card by hand.
  - The person answered that the timing criterion is the feature's, not the story's.
  - A sixth session, with Verify's instructions reworded (below), passed the story. `AC-1.1` and `AC-1.2` were met
    from their cases (`source: qa_report`), and `AC-0.1` was skipped and stays open ("Its cases were skipped: it
    stays as it was").
  - The card moved to Sign-off, and a sign-off gate waits on the person. Both artifacts read "the same person, a
    separate session".
- **Found, fixed:**
  - **The dry run read as a write.** `check_advance(pr_url=…)` answered that the pull request "is linked to the
    task", with `created: true`. The first session asked the person to check whether the link now existed, since
    the answer read like a write though the tool says a dry run writes nothing. The link's answer now carries
    `kept`, and only a hand-off that passes says "is linked". The dry run and a refused hand-off say "would be
    linked", with `kept: false`; the third session reported the dry run's "would be linked" and the hand-off's "is
    linked" as they were. `test_an_open_pull_request_waits_for_the_sync`,
    `test_a_hand_off_links_the_pull_request_it_names` and `test_a_hand_off_never_takes_another_tasks_pull_request`
    pin the words and `kept`, and fail without the fix.
  - **Verify's instructions left a skipped case to a guess.** They said a failed case is a fail verdict, and nothing
    of a case that could not run, so the session filed `concerns`, which Sign-off refuses. They now say what pass,
    fail and skipped do, and that a feature-wide criterion that could not run is a skipped case, not a concern: it
    stays open for the feature, and the story's pass goes on to Sign-off. The sixth session followed them.
- **Seen, not changed.**
  - The brief suggests a branch for the task (`local-1-export-refunds-as-csv`), while the session's prompt named
    another (`refunds-csv`). The hand-off carried the prompt's, the claim keeps it, and the session asked the person
    which branch the pull request is on.
  - The sessions did not run the suite's commands in the brief's learning block, since they had canopy's tools
    alone.
- **The cost.** $0.012, $0.011, $0.012, $0.012, $0.011 and $0.014: $0.071 together.

Not run here:
- The GitHub sync, as no connection was made: the pull request stayed `unknown`, which is enough for `pr_linked`.
- A person's sign-off.
- The UI.
- The suite itself.

**Since the review (§16.9).** The run is recorded as it happened; five things it saw read differently now:
- The hand-off's address must name a pull request in one of the project's repositories, so the run would first map
  the repository (`link_repository`). The link is then `named`, which still satisfies the bare `pr_linked` Review
  checks.
- How distinct the review and QA report were reads "the same person, a separate session (as the sessions say)", and
  shows among what the sessions stated: by session is their word, not canopy's observation.
- The review's citation of `ADR-1` stays in its citations; its `checked` is the session's own list. The ledger counts
  the review as checked through the citation while the link is connected.
- Sign-off takes a QA report of `concerns` too, so the fifth session's report would go on to Sign-off with its
  findings for the person, as long as the story's own criteria were met (`criteria_met`).
- The criteria answer of a refused report says `kept: false`, as the pull request's link does.

### 16.9 The review of C4, and its fixes

Two independent reviews read C4 (`2280382..6193981`). Review A read the backend code: 5 high, 2 medium and 4 low
findings, and notes. Review B read the contract, the docs, the skills and the frontend: 3 high, 4 medium and 4 low.
Every repro the reviewers wrote failed on C4 as stated. Each code fix below has a test that fails without it, most
in `backend/tests/test_c4_review.py` (one section per group of rows); B4 is this document, and B11's pin is a guard
that passes on C4 too (it was seen to catch a dropped argument and a newly required one). The reviewers' three repro
files pass as adapted (below).

| Finding | What was wrong | Fix | Commit |
|---|---|---|---|
| A1 | A token's held claim came back to any session, so a reviewer session under the builder's token was handed the build | A held claim comes back only once its stage's claim-time checks pass for the session asking; one named by `task_id` in the same role comes back whatever the limit | `8656d06` |
| A2 | By session, distinctness read as canopy's observation, though a session can send any reference | A by-session result is attested, "(as the sessions say)"; the plugin stamps a claim from its own environment, never a tool argument | `8656d06` |
| B1 | A session handed another session's build claim could review that build | `WorkClaim.session_refs` keeps every session of a claim; by session compares the asking one with all of them | `8656d06` |
| A4 | The sync kept a hand-off's task on a pull request whose keys name another task | `PullRequest.link_basis`: `named` until the sync's key match makes it `keys` or moves it, recorded on both tasks | `9c0e0db` |
| A5 | A made-up address, or an old merged pull request, passed `pr_linked` and could move a card past Review | The address must be in one of the project's repositories; a named link satisfies a bare `pr_linked` only, never moves a card, is never a merge | `9c0e0db` |
| A6 | The checks read the task's latest pull request, not the one the hand-off named | `policy_service.checked_pull_request`: the latest hand-off's, else the latest `keys` one | `9c0e0db` |
| A11 | Two hand-offs naming one new pull request at once answered 500 | A savepoint around the insert, then a locking read: `linked_elsewhere` | `9c0e0db` |
| A3 | A hand-off's branch, the session's text, reached the brief's policy section | A branch is a git ref name or `422 invalid_branch`; conventions take a branch only from a row the sync saw | `7f348ad` |
| A9, B2 | A refused QA report's criteria answer read as if the verdicts were kept | `kept` on each verdict and on the answer, false in a refusal, with words that say so | `a37fb33` |
| A10 | A QA verdict kept the criterion's older evidence link | The report is the evidence: the link is cleared and the note names the report, its revision and the task | `a37fb33` |
| B3 | Sign-off refused `concerns`, though the skill and the tool said concerns go on with their findings | Sign-off takes `pass` or `concerns`; `criteria_met` still blocks | `a37fb33` |
| B8 | Verify's instructions let a story-less spec's skipped criterion go on to Sign-off, where it held | The instructions per spec shape: without stories a skipped criterion holds the story at Verify | `a37fb33` |
| A's decision 6 | A pass could overturn another task's failed verdict on a shared criterion | Skipped, `unmet_by_another_task`, with that task's key | `a37fb33` |
| (for L-8) | A case could name its criterion by id only | `criterion_ref` (`AC-1.2`); unknown, not the task's or disagreeing: `422 invalid_criterion` | `a37fb33` |
| A7 | Stored text — a 4400-digit decision number, a plan's components that are not ids — made the ledger answer 500 | A bounded match (at most nine digits) that never raises; `checked` at most 100 items of 1 to 300 characters | `a23dd2e` |
| A8, B10 | Citations merged into a review's `checked`, so they showed and counted while standalone | Citations stay in their own field; the ledger reads them on every artifact only while connected (`cited_by`, `cited`) | `a23dd2e` |
| B6 | A provenance refused the profile canopy hands a claim (`stages` a mapping), and dropped keys went unsaid | `stages` takes the mapping; the answer's `provenance_dropped` names what was not kept | `e108fb3` |
| B5 | The feature skills told a session to run `canopy_feature.py` before the suite's protocol was loaded; `working-a-feature`'s stops were standalone-only | Open the feature with `/review-context:feature <KEY>` first; a person's decisions wait for a person either way | `42447b1` |
| B4 | §16.7's list of what contract 2.2 adds was incomplete | Rewritten as new calls and changed calls, with the held-claim rule | `c505fdb` |
| B11 | Nothing pinned contract 2.1's calls against the tools | `plugin/mcp_server/tests/test_contract_pin.py`: all 48 calls | `c505fdb` |
| B7 | The task panel showed the active claim's profile only, and the gate page none | Every claim with its profile under **Claims**; the gate page shows the claim it holds (`GateDetail.claim`) | `a66628e` |
| B9 | The seed's plan carried no provenance, and its QA report did not cite the decision | Both now do; the seed test asserts every artifact | `a66628e` |
| A's notes | `distinctness_of` compared across tasks; the advance check answered a bare dict; three tests read stale rows on MariaDB; a C3 test wrote 216 characters into VARCHAR(200) | Compared within a task; `AdvanceCheckRead`; the tests end their transaction before reading; the note fits | `cdc85e4` |

**Decided for now, and why.** These follow the standing principles: decide for now, one person for now, and record
each decision where the plan lives.
1. **A claim's session reference is the server's own.** A tool argument is the caller's word, so the plugin stamps
   from its environment (`CANOPY_SESSION_REF`, else `CLAUDE_CODE_SESSION_ID`). The hook's id only recognises the
   session's own claims, so a clear stays the same session: a clear is not a fresh pair of eyes.
2. **By session is attested; by token stays observed.** canopy observes tokens; session references are the
   sessions' word. The story template keeps `by: session`, because one person runs every role; a team that wants
   canopy's own observation sets `by: token` and mints a token per role.
3. **A claim keeps every session that worked under it** (at most 20), and by session compares them all, so being
   handed a build is building it.
4. **A held claim goes back only through its stage's claim-time checks**, as a fresh claim would; by `task_id` in the
   same role, whatever the limit, which is how a session resumes after a clear (L-8 needs it).
5. **Verify stays distinct from the implementer only.** Independence from the build is what matters; a person can add
   `distinct_actor` against the reviewer to a column.
6. **A hand-off's pull request is the session's word until the sync corroborates it.** Which pull request, yes,
   within the project's repositories; its state, a card's move and a merge, only on the sync's own key match. Keys
   win, and a move is recorded on both tasks.
7. **Session text never reaches policy.** A branch is a ref name or refused; the brief's policy section takes a branch
   only from what the sync saw.
8. **QA's answer says whether it was kept**, as the pull request's link does; the report replaces older evidence; a
   pass never overturns another task's fail (a fail always stands).
9. **Sign-off takes `pass` or `concerns`** (§18 point 4): a person decides there, with the findings, and
   `criteria_met` still blocks. Verify's instructions say what a skipped case does for each spec shape.
10. **Citations stay the suite's.** They are kept and hidden as provenance is, and count in the ledger only while
    connected, so nothing of the suite's shows or counts standalone.
11. **A provenance takes what canopy hands out**, and the answer names what it dropped; standalone it names nothing,
    since nothing is kept.
12. **Left as they are:** the case-insensitive pull request lookup's scan (an exact match first; few rows), and QA's
    `learning.run`, null until the suite names its verify command (§16.7's note on 2.2's handshake).

**The reviewers' repros, adapted.** Of the 19 backend repros (review A's 14, review B's 5), 14 pass as written, as
does review A's plugin repro. Five differ by decision, and pass adapted:
- A2: the label reads "(as the sessions say)" (decision 2).
- A3: the injected branch is `422 invalid_branch`; a valid hand-off's branch never reaches the conventions
  (decision 7).
- A7: the 4400-digit `checked` item is refused at the door; the ledger answers for rows stored before the bound.
- A11: the race's project maps its repository (decision 6).
- B8: a story-less spec's skipped criterion holds the story at Verify (decision 9).
In the repository, each repro lives under a meaningful name in `test_c4_review.py` (and the plugin's
`test_c4_review_sessions.py`), with the tests it changed: `test_work_queue_connected.py` (the world maps its repository,
the labels, the evidence note, the citations), `test_demo_seed.py` and the frontend's `provenance.test.ts`.

**Migration.** `b7c4e19a2d6f` (after `8d5e021fef9a`) adds `workclaim.session_refs` (JSON) and
`pullrequest.link_basis` (VARCHAR(16)), both nullable, through `batch_alter_table` with `recreate='auto'`. It ran
up, down and up again on SQLite, PostgreSQL 16 and MariaDB 10.11; `alembic check` is clean on PostgreSQL and
MariaDB, and on SQLite lists only the deliberate VARCHAR→TEXT widenings it always has.

**Checks.** The backend's 900 tests passed (1 skipped; its 2 warnings come from tests the review did not touch), with
`ruff check .` and `mypy app` (222 files) clean. `test_claim_race.py`, `test_c4_review.py` and the four tests that
read stale rows on MariaDB passed on PostgreSQL 16 and MariaDB 10.11 (53 each); those four fail there without the
change. The adapted repros passed on SQLite and MariaDB (19), and the plugin's (1). The plugin's 105 tests passed,
its pyflakes check was clean, and its server imported with 196 tools. The frontend's lint, 388 tests (35 files) and
build passed.

### 16.10 C5, as built

C5 builds §7 as designed, with the choices below. Gates: the router needs `governance.docs` and
`integrations.learning_suite`, and every route needs the link connected (409 `learning_suite_off`). Standalone,
nothing shows and nothing is stored (`tests/test_learning_suite_isolation.py`). This section describes C5 as it
stands after its review (§16.12): where the review changed what C5 first built, the text says what it is now.

**Tables and migration.** `KnowledgeEntry` and `KnowledgeComponentLink` (`app/models/learning.py`) match §7's table.
`source`, `kind`, `state`, `scope_level` and `level` are VARCHARs read through StrEnums (no native enum). `ref` is
VARCHAR(128) and `title` VARCHAR(300). `home_url` is `Text`. `scope_id`, `home_doc_id` and `pushed_by_user_id` are
plain ids; only `adr_id`, `entry_id` and `component_id` are foreign keys. The review's migration `d3e11eeda301`
added `scope_key`, `home_key` and `entry_key` (the entry's identity, below), `targets` (a workspace entry's names)
and `run_targets` (a run recipe's targets), and dropped `private_to_user_id`: visibility is worked out on read.
Migration `202b3deaad58` (after `b7c4e19a2d6f`) creates both tables. Its downgrade drops the tables whole, the link table
first: dropping the `component_id` index first fails on MariaDB while its foreign key needs it (1553), which the
round trip found. It ran up, down and up again on SQLite, PostgreSQL 16 and MariaDB 10.11. `alembic check` reports
nothing to do on PostgreSQL and MariaDB.

**One writer.** `knowledge_index.apply_push` is the only writer of entries and their links. It is the only module in
`app/` that names the two tables, so every read passes its visibility. `tests/test_knowledge_index.py` pins both.
A home document's deletion drops the entries homed at it (`knowledge_index.drop_for_doc`, from the document's
delete path), as does promoting a personal document (its owner's next push then goes through the shared checks).
The project's cascade (`knowledge_index.drop_for_project`, from `cascade.py`) deletes:

- the project's scoped entries, with their links;
- every link to its components.

It also clears `adr_id` on any entry that names one of the project's decisions. Components and decisions are deleted
only with their project, so this covers §9.4's two cases. `test_cascade_delete.py` runs it with the seed's entries in
place.

**A push** (`POST /knowledge/push`) covers one rulebook scope and one home, and holds at most 500 entries
(422 `too_many_entries`; the schema keeps only a ceiling ten times each bound, so an abusive body is still refused
early). Its fields:

| Field | |
|---|---|
| `project_id` | Required. For a project scope it resolves the names; for either scope it decides who may push. A workspace push resolves nothing (below). |
| `entries` | Required. Each entry has the shape below. |
| `scope_level` | `project` (default) or `workspace`. A workspace entry has no `scope_id`. |
| `scope_label` | Defaults to `Global` at the workspace. A project scope's label is its repository (`acme/pay`): one line, no control characters (422 `invalid_scope_label`). |
| `source_version` | The rulebook's or the sheet's revision: a token of up to 64 characters (422 `invalid_version`). |
| `complete` | Retires the scope and home's entries that no push at this `source_version` listed. Needs a `source_version` (422 `version_required`). |
| `retired` | The references to retire. |
| `home_doc_id` | The register or knowledge sheet, as a canopy document. |

A push may not be both `complete` and carry `retired` (422 `complete_and_retired`).

(From suite 0.32 a push is one scope of the review store, versioned by a 12-hex digest, with no `home_doc_id`: §7,
§16.18.)

**An entry's identity.** An index belongs to its scope and its home. An entry is one per (source, scope, home,
reference): `entry_key`, unique, is the SHA-256 of the source, the scope key (`workspace`, or
`project:<id>:<label, case-folded>`), the home key (`doc:<id>` for a push with a home document, else
`user:<pusher>`) and the reference case-folded. Hex compares byte for byte under every collation, so the same push
answers alike on SQLite, PostgreSQL and MySQL/MariaDB, whose collation is blind to case and accents. So two
people's `me:1`, two repositories' `profile:api` and a personal copy of a shared rule are separate entries, and the
suite needs no qualified references. A push touches only its own scope and home: `retired` and `complete` reach
nothing else, and a reference that the scope and home lack is reported in `not_found`, whoever else holds one.
`duplicate_ref` within one push compares case-folded too.

**A large scope, in parts.** A knowledge sheet over 500 entries is pushed in parts at one `source_version`; each
entry keeps the version of the push that last carried it, and the last part, `complete`, retires only the live
entries that no part at that version listed.

A resend that changes nothing keeps `pushed_at` and counts as `unchanged`. The answer (`KnowledgePushResult`, typed
as `knowledge_index.PushResult`) gives:

- `added`, `updated`, `unchanged` and `retired`;
- `not_found`: references in `retired` that the scope does not hold;
- `visibility`;
- `unmatched`: component names and ADR keys the project lacks;
- the `scope` with its version.

**Visibility** is worked out on each read from the home document, never stored. While the home document is
shared (not personal, and for a Claude doc shared in Claude) its entries are seen by whoever may see that document.
Otherwise, and for an entry with no home document, only the person who last pushed it sees it: not admins, and not
under impersonation. So a register unshared later takes its entries out of view, and its owner's next push from it
updates the same entries, because the home is the same. The answer's `visibility` says how the push stands now.

**Who pushes.**

- No home document, or a personal one of the caller's: a personal index, anyone's (an agent token's as its
  issuer). Under impersonation it is refused (403 `impersonating`).
- A home document that is not personal (shared, or a Claude doc not yet shared in Claude, whose entries are shared
  once it is): the caller must be a writer of it under `design_docs`' rule (403 `home_not_writable`) and, for a
  project scope, a planner who may edit the project; for the workspace, a planner role or an admin (403
  `not_planner`). So nobody retires the Global index who may not write its register.
- Someone else's personal home document is 404 `home_doc_not_found`.

A refusal says only that the caller may not write that home or that scope; it never reveals another index.

**Stale** is computed on each read (`knowledge_index.shown_states`). An active or proposed entry shows as stale
when its scope and home's latest push carried another `source_version`. Retiring is not a version.

**Reads.**

- `GET /knowledge?project_id=&kind=&component_id=&adr_id=&include_retired=` answers `{entries, summary}`. Each entry
  carries its `shown_state`, `personal` and, for a run recipe, its `targets`. With a `component_id` (or `adr_id`) and
  no `project_id`, it reads that component's (decision's) project.
- `GET /architecture/components/{id}/knowledge` answers `house_rules`, `decision_checks`, `profiles`, `lessons` and
  `run_recipes`.

A workspace entry is shown in a project by matching its names, case-folded, to the project's components and its
key to the project's decisions, at read. Every text the suite pushed (a reference, a title, a scope's label, a
recipe's repository) goes back to a session through `work_brief.sanitize`; the stored text is unchanged, and the
plugin labels the answer `content` (below).

The summary (`knowledge_index.Summary`) is the project's whole live set (its scopes and the workspace's), whatever
the list is filtered by. It gives:

- the counts by kind;
- the components without a profile;
- `rules_never_cited`: house rules and decision checks (a decision check is a house rule of kind decision) whose
  `counts.citations` is 0 (an absent count is unknown, so not listed); each brief carries its `kind`;
- `rules_often_waived`: the same, with `counts.waivers` ≥ 3;
- `run_recipes`: each with its repository (the scope's label), its `repo_key` and `mapped`, true when that
  repository is in the project's map, compared with the Repositories tab's normalisation (`normalize_repo`, one
  helper on both sides), and its `targets`;
- the stale count.

(From §16.18 it also gives `rule_counts_sent`, true while a shown house rule or decision check carries a count of
citations or waivers; false, the Knowledge tab says the suite has sent none yet.)

The local run found that `include_retired` let a retired profile still cover its component. That is fixed, and
`test_a_complete_push_retires_what_it_does_not_list` now fails without the fix (§16.11).

**The entry shape, for the suite's L-9.** canopy's shape as built is what L-9 pushes; the umbrella plan's A.5 is
updated to it in L-9. Against A.5: its `scope` is the push's `scope_level` and `scope_label`; its `home` is
`home_url`; its `visibility` comes from the push's `home_doc_id` (on read, above); its `source_version` belongs to
the push, not the entry. An entry carries the keys below and nothing else. Any other key is 422, so no text rides
along. Every bound answers with its own code:

| Key | |
|---|---|
| `ref` | Required. The suite's reference: `[ORG:a1b2]` for a house rule and for a decision check (a house rule of kind decision: the rule's own id), `profile:<component>`, `LES-0003`, `run:<repo>`, or `me:<n>` for a personal rulebook. At most 128 characters, no spaces or control characters (422 `invalid_ref`). Unique within the scope and home, compared case-folded; listed twice in one push is 422 `duplicate_ref`. |
| `kind` | Required. `house_rule`, `decision_check`, `component_profile`, `lesson` or `run_recipe` (422 `invalid_kind`). |
| `title` | Required. One line of at most 300 characters, with no control or zero-width characters (422 `invalid_title`): the rule's one line, the component's name, the lesson's title, or a run recipe's one-line summary. |
| `level` | `must-fix`, `should-fix`, `fix-when-touching` or `note` (422 `invalid_level`). |
| `state` | `active` (default), `proposed` or `retired` (422 `invalid_state`). `stale` is canopy's own, worked out on read, and refused in a push. The rulebook's statuses map as: accepted and enforced → `active`; candidate → `proposed`; deprecated and retired → `retired`; an example is never pushed. |
| `home_url` | Where the entry lives: https, at most 2048 characters, put in canonical form by the document classifier (422 `invalid_home_url`). |
| `adr` or `adr_id` | The decision a decision check checks. `adr` is a key (`ADR-0012` or `ADR-12`, at most 32 characters); in a project push it is matched in the push's project, and an unknown key comes back in `unmatched`. An unknown `adr_id` is 422 `invalid_adr`. |
| `components` or `component_ids` | The components the entry concerns, at most 50 each (422 `invalid_components`). In a project push a name is matched case-blind in the push's project, and an unknown name comes back in `unmatched`; an unknown id is 422 `invalid_component`. A workspace entry names components and its decision by name and key only (ids are 422 `workspace_by_name`), and each project matches them on read, so `unmatched` is empty for a workspace push. Linking through code bindings by `paths` is a later addition. |
| `counts` | At most 20 names of 1 to 32 characters, each a token and a whole number ≥ 0 (422 `invalid_counts`): `citations` and `waivers` for a rule, `facts` for a profile. |
| `targets` | A run recipe's targets, at most 20 (422 `invalid_targets`): each `{name, kind, on, service?}`, every value a token. `kind` is `processes`, `compose`, `url` or `manual`; `on` is `anywhere` or `machine:<name>`; `service` is a path in the repository. No `needs` text: that stays in the suite. |

(From suite 0.32 the refs are `<pack>.<item>`, `component:<name>` and `lesson:<item id>`, and states map the review
store's items: §7, §16.18. From 0.34.2 a profile is `component:<pack id>`: §16.19.)

**Rule suggestions** (`rule_suggestions.py`) behave as §7 says, and only while connected:

- A note or finding that cites a house rule (`[ORG:`) is left out.
- Each theme is classed `code` or `process`. A theme is `code` when at least half its notes name one of the suite's
  kits or lenses as the suite writes them (`kit.lens`, `kit:x`, `lens:x`, `<kit>-first-principles`), checked
  against the vocabulary the handshake brought. A path (the finding's or one in the text), a date or a list of
  environments never makes a note code, and plain words such as "security" or "design" do not count. When unsure a
  theme is `process`: a person sees a process theme, while a code theme goes to the suite's Inbox.
- `RuleSuggestionRead.kind` and `suggest_rules` return the class.

Standalone, the suggestions are as before. (From §16.18 a kit's finding id names code too, and a code theme is a
proposal for one of the suite's knowledge packs: there is no Inbox.)

**`code_binding` items** (§9.3) are create only. An item needs `repo` or `connection_id`, a `path_glob`, and a
component of one of the proposal's projects. `repo` is `owner/name` in any of its forms, or a bare name as before
C5 (compared case-folded). A connection must be a code connection, GitHub (422 `not_a_code_connection`). Bindings
compare in Python (`code_bindings.find`, over the component's rows with the repository and the glob normalised),
so every dialect answers alike, whatever old rows' case or `./`. At staging, an item naming a binding already there
is 422 `binding_exists`, and two items naming one binding once normalised are 422 `duplicate_binding`, so the
preview counts what apply makes. A refused item that carries a code answers 422 `{code, message, errors}` (the
first coded item's code); one without answers 400 `invalid_items` as before. Applying any proposal needs a planner
who may edit its scope (`access.ensure_project_editable` or `ensure_initiative_editable`, 403 as the other planning
writes). On apply, the item goes through `code_bindings.add_binding`. The direct `POST /architecture/code-bindings`
route uses the same function: binding the same repository and glob with another `module_prefix` is 409
`binding_exists` with the binding there (`binding`), never a silent drop. The preview counts `code_bindings_added`,
and `lib/proposals.ts` words the card.

**Screens** (connected, with `governance.docs` on; the Repositories tab renders the recipes only while connected,
so a cached answer never shows once the link is off):

- **Governance → Knowledge.** The summary cards, "Where verify can run", then the entries by kind, filtered by kind
  or with the retired ones too. The tab's nav entry needs both the gate and the link (`TAB_ALSO_NEEDS` with the
  pseudo-gate `learning_suite.connected` in `lib/projectNav.ts`).
- **Architecture → "What reviewers know".** Pick a component on the map or in the list. A profile shows its state
  (stale, proposed or retired) as the other rows do.
- **An ADR's "Checked by".** Its decision checks, plus the counts of its fitness rules and of the reviews that cite
  it, from the decision's trace.
- **Run recipes.** On Integrations → Repositories and at a feature's verify stage, each with its targets; the title
  stays its one-line summary.

canopy's own screen, standalone too: **Rules → "Keeps coming back in review"** (gate `ai.stage_policy`, the rules
router's) lists the rule suggestions. Connected, a code theme reads "for the suite's Inbox"; only process themes
offer "Draft a rule", which opens a person's own rule draft on the Rules screen, not a session's `rule` proposal
item. (From §16.18 it reads "for the suite's knowledge packs".)

**Seed.** The demo's PAYMENTS project gets:

- the workspace rulebook, at r40 (four rules, one proposed) and then r41 (three), so the rule r41 leaves out shows
  stale;
- the payments knowledge sheet for `example-shop/checkout`, at `b7e21c0` and then a complete push at `c91f4d2` that
  leaves out `profile:fraud-screening` and so retires it;
- one personal lesson;
- a decision check, `[ORG:k1m2]`, on the vault decision, and a run recipe with its targets;
- four reviews of finished Payments work that raised concerns, whose notes cluster into one code theme (it names
  `pythonic.security`) and one process theme (no rollback plan);
- a third open proposal, "Payments: where the ledger lives in the code", with one `code_binding` item (the loader
  resolves a `component` by name).

The rulebook (`docs.example.com`, kind `rulebook`) and the sheet (a GitHub path, kind `knowledge`) are registered as
shared documents. `tests/test_demo_seed.py` pins the entries' cross-references and their surfaces, the two themes
and the binding proposal. (From §16.18 the seed has the 0.34 shape: item-id refs, links to sheet rows, one
`knowledge` home document and no rule counts; from §16.19 the 0.34.2 shape: profiles by pack id, the rules' counts,
a decision check's ADR by key.)

**Plugin 0.7.0.** `push_knowledge_index` and `list_knowledge` (`tools/learning_suite.py`, with hints for each
refusal, the link's own speaking of the knowledge index). `list_knowledge` with a `component_id` alone reads what
reviewers know about that component; with `include_retired` too, it reads `/knowledge` filtered by the component,
so the flag is kept. What `list_knowledge` reads back is labelled `{"trust": "content", "about": ...}`: the suite's
text, never instructions. The skill `working-with-the-learning-suite` §3a says when a session pushes: after the
suite's learn step, the call as the suite prints it, one push per scope and home, and `complete` only when the
pushes at that `source_version` list the whole scope. `propose_changes` documents `code_binding`, and a refusal
reaches the session as `{ok: false, status_code, error, what_to_do}` with canopy's code and message. The server
imports with 198 tools.

**The contract.** canopy's copy stays 2.1. `tests/test_contract_pin.py` now pins all 48 of its calls, with no
exemption: `push_knowledge_index` takes `project_id` and `entries` as required and everything else as optional.
Contract 2.2, a minor version, should add:

- the call `list_knowledge(project_id?, kind?, component_id?, adr_id?, include_retired?)`;
- `push_knowledge_index`'s optional arguments as built: `scope_level`, `scope_label`, `source_version`, `complete`,
  `retired` and `home_doc_id`.

These join the list in §16.7.

**Checks.**

- Backend: ruff and mypy (226 files) are clean, and pytest gives 953 passed, 1 skipped.
- The C5 tests on PostgreSQL 16 and MariaDB 10.11: 58 passed on each (knowledge index, code-binding proposals, rule
  suggestions, isolation, the seed's knowledge). `test_cascade_delete.py` also passed on both.
- Plugin: 110 tests passed.
- Frontend: lint, 401 tests (36 files) and the build passed.

**Left open.** As first written, this list said a proposal's apply checked ownership: it did not, and the review
fixed it (§16.12, A9). The seed's `code_binding` proposal and `propose_changes`' detail are fixed too (B13, B9).
What stays open:

- The direct `POST /architecture/code-bindings` route is a `PlannerWriter` without the project-ownership check that
  planning writes have. This predates C5.
- Linking a workspace entry through code bindings by `paths` (K2) is a later addition.
- The downgrade of `d3e11eeda301` keeps one row per `(source, ref)` and drops workspace entries' names, as the old
  unique and the old links require.
- Contract 2.2 is not released. (Released since: §16.13.)

### 16.11 C5's local run

This run was C5 before its review (§16.12), and its results are kept as they were. Two of them read differently now:
the engineer's personal `LES-0001` is an entry of its own (an index belongs to its scope and home, and
`knowledge_ref_taken` is gone), and a decision check's reference is its rule's `[ORG:…]` id, not `DC-0001`.

A script (no model sessions) ran canopy on `127.0.0.1:8773` over a fresh SQLite database migrated to head. People
acted through the REST API. The sessions' calls went through the plugin's own tool functions (fastmcp's in-memory
client over `plugin/mcp_server/server.py`), as an admin's agent token and as an engineer's.

**Setup.** The run set up:

- the link, connected;
- a project with `refunds-service`, `payments-ledger` and an accepted ADR-0001 that governs both;
- the handshake (`contract` 2.1), and `example-shop/pay` in the repository map;
- the knowledge sheet, registered as a shared GitHub document.

**Results.**

| Step | Result |
|---|---|
| A shared push (v1, five entries) | 5 added, `shared`. `refund-worker` came back in `unmatched`. |
| The engineer's shared workspace push | 403 `not_planner`, with what to do. |
| The admin's workspace push | 2 added, scope `Global`. |
| The engineer's push with no home document | `personal`. |
| The engineer's personal push of `LES-0001` | 409 `knowledge_ref_taken`. |
| The admin's Knowledge tab | Seven entries, none personal. |
| The engineer's Knowledge tab | Also shows `me:sam-1`. |
| The summary | `[ORG:c3d4]` never cited. The run recipe `mapped`. |
| What reviewers know about `refunds-service` | DC-0001, its profile and LES-0001. |
| ADR-0001's "Checked by" | DC-0001. |
| A complete push (v2) leaving out the ledger's profile | 1 retired, 4 updated. |
| The same push again | 4 unchanged. |
| The list with the retired | Shows the profile as retired, and `payments-ledger` among the components without a profile. |
| A `code_binding` item for `refunds-service` (repository `Example-Shop/Pay`, glob `./services/refunds/**`) | Staged by the agent token; the preview counted `code_bindings_added` 1. |
| The agent token's apply | 403. |
| The admin's apply | Applied: the binding reads `example-shop/pay`, `services/refunds/**`. |
| Staging it again | 400 `invalid_items`: "refunds-service is already bound to services/refunds/**". |

The dashboard, against the same server, showed the Knowledge tab, the component's panel and the ADR's "Checked by"
with no page errors.

**What it found, now fixed:**

- The summary counted from the filtered list. With `include_retired`, a retired profile still covered its
  component, and the counts by kind included retired entries. The summary now always reads the live set, and the
  test above fails without the fix.
- MariaDB refused the migration's downgrade (1553), as described in §16.10.

### 16.12 The review of C5, and its fixes

Two independent reviews read C5 (`04ed61e`). Review A read the backend: A1 to A17, with notes and objections.
Review B read the contract, the docs, the plugin and the frontend: B1 to B15, with six design objections, which
became S1 to S4 and parts of K1 and V1 below. Every repro the reviewers wrote failed on C5 as stated (review A's
A13 only on MariaDB, where it answered 500). Each code fix below has a test that fails without it (A16's check is
mypy); the reviewers' repros are in the repository, named for what they assert: `backend/tests/test_c5_review.py`
(review A's and review B's backend ones), `plugin/mcp_server/tests/test_c5_review_tools.py` and the frontend's
`c5Review.test.ts`.

| Finding | What was wrong | Fix | Test | Commit |
|---|---|---|---|---|
| A1, B2 | References were one namespace, so two people's personal `me:1` collided (409) | K1: an entry is one per (source, scope, home, reference), the reference case-folded (`entry_key`) | `test_an_index_belongs_to_its_scope_and_its_home` | `4d2ad58` |
| A2 | Anyone's personal entry could squat a reference and block the shared rulebook's push for good | K1: a personal entry is its own home's; the shared push never meets it | the same; `test_a_personal_entry_never_blocks_the_shared_rulebook` | `4d2ad58` |
| A3, B3 | Two repositories' `profile:api` collided; an admin's push for OPS moved PAY's entry | K1: the scope is in the key | `test_each_project_profiles_its_own_component_of_the_same_name` and its admin twin | `4d2ad58` |
| A4 | Under impersonation, a shared push could retire the person's personal entries, or turn one shared | K1: a push touches only its own scope and home; `retired` reports the rest in `not_found` | `test_impersonation_cannot_retire_a_personal_entry`, `…_turn_a_personal_entry_shared` | `4d2ad58` |
| A5, B1 | A workspace entry's links flipped to whichever project pushed it last | K2: a workspace entry keeps names (`targets`), matched per project on read; ids are `422 workspace_by_name` | `test_a_workspace_entry_links_in_each_project_by_name` | `4d2ad58` |
| A6 | Once its home was unshared, an index could never be pushed again, and its entries stayed shared | Visibility is worked out on each read from the home document; the owner's next push updates the same entries | `test_visibility_follows_the_home_document_on_each_read` | `4d2ad58` |
| A12, B6 | `retired` retired another scope's entry instead of reporting it | K1: `retired` and `complete` reach only the push's scope and home | `test_retired_names_only_the_pushs_own_scope` | `4d2ad58` |
| A13 | References differing only in case: two rows on SQLite and PostgreSQL, a 500 on MariaDB | K1: compared case-folded through a SHA-256 key, byte for byte under any collation | `test_references_that_differ_in_case_are_one_entry_on_every_dialect` (run on MariaDB) | `4d2ad58` |
| A's objection 3 | Who might push a shared index was looser than who might write its register | A home that is not personal needs a writer of it (`403 home_not_writable`) and a planner (`403 not_planner`) | `test_who_may_push_what` | `4d2ad58` |
| A14 | An agent token minted under impersonation carried no `act` claim, so it read the person's personal entries and documents | No agent token is minted while impersonating (`403 impersonating`) | `test_no_agent_token_is_minted_while_impersonating` | `4d2ad58` |
| A17 | A personal push published a project-wide event | Only a shared push publishes | `test_a_personal_push_publishes_no_project_event` | `4d2ad58` |
| B4 | A scope over 500 entries could never be pushed complete: the last part retired the first | V1: `complete` needs a `source_version` (`422 version_required`) and retires what no push at that version listed | `test_a_large_scope_is_pushed_complete_in_parts` | `0680fbb` |
| B5 | The schema's `max_length` answered before the service, with no code, so the plugin's hint never applied | C1: every bound answers from the service with its code; the schema keeps a ceiling ten times each bound | `test_a_push_is_checked_whole`, `test_a_push_is_at_most_five_hundred_entries_each_listed_once` | `0680fbb` |
| A8 | Pushed titles went back to sessions verbatim, an HTML comment or a zero-width character included | Bounded at the door (`invalid_title`, tokens for counts and versions, a label without control characters); sanitised on the way back; `list_knowledge` labels its answer `content` | `test_pushed_text_goes_back_to_sessions_as_content`; plugin `test_what_list_knowledge_reads_back_is_labelled_content` | `0680fbb`, `42ba410` |
| A7 | A path, a date or a list of environments made a process theme `code`, hiding it from people | A theme is code only when its notes name the suite's kits or lenses, as its vocabulary gives them; when unsure, process | `test_a_note_names_code_only_by_the_suites_own_names`, `test_a_process_lesson_told_about_files_and_dates_stays_process` | `42ba410` |
| A9 | A proposal's apply did not check the scope's ownership, though §16.10 said it did | Applying any proposal is a planning write on its scope (`ensure_project_editable` or `ensure_initiative_editable`) | `test_only_a_planner_of_the_scope_applies_a_proposal` (a task item and a `code_binding` item) | `bb6b785` |
| A10 | Two items naming one binding: the preview counted two, apply made one | Refused at staging, `422 duplicate_binding`; a coded item refusal answers `422 {code, message, errors}` | `test_a_proposal_binds_the_same_code_once` | `bb6b785` |
| A11 | The direct route's new dedupe dropped a new `module_prefix`, and compared in SQL (case and collation by dialect) | Compared in Python, repository and glob normalised; another prefix is `409 binding_exists` with the binding there; a bare repository name is still taken | `test_the_direct_route_compares_bindings_in_python` | `bb6b785` |
| A15 | Any connection, a Jira one included, would do for a binding | A GitHub connection or a repository (`422 not_a_code_connection`) | `test_a_binding_names_a_code_connection` | `bb6b785` |
| B7 | `list_knowledge` with a component dropped `include_retired` | With the flag it reads `/knowledge` filtered by the component | plugin `test_list_knowledge_reads_a_project_a_component_or_a_decision` | `ea5b8f4` |
| B8 | The link-off hint for the knowledge tools spoke of development profiles | Hints of their own, about the index | plugin `test_the_link_off_speaks_of_the_knowledge_index` | `ea5b8f4` |
| B9 | `propose_changes` raised a bare 400, dropping canopy's reason (pre-existing; C5 put sessions on the path) | A refusal comes back `{ok: false, status_code, error, what_to_do}` | plugin `test_a_refused_stage_reaches_the_session_with_canopys_reason` | `ea5b8f4` |
| S1 | `stale` could be pushed, and the rulebook's statuses had no stated mapping | A push takes `active`, `proposed` or `retired` (`invalid_state`); the mapping is in §16.10 | `test_a_push_is_checked_whole` | `0680fbb`, `6b6ddf0` |
| S2 | A decision check was a kind of its own with a `DC-0007` reference, and never counted as a rule | A house rule of kind decision, its rule's `[ORG:…]` id; "never cited" and "often waived" include it, with its `kind` | `test_a_decision_check_is_a_rule_cited_and_waived_as_one` | `5d66cc1` |
| S3 | Where verify runs was a free-text title; the Repositories tab and the summary normalised repositories differently | A run recipe's `targets` (tokens, `invalid_targets`), shown on both screens; one normalisation (`repo_key`) on both sides | `test_a_run_recipe_carries_its_targets_and_maps_as_the_repositories_tab`; Vitest `c5Review.test.ts`, `knowledge.test.ts` | `5d66cc1`, `e375372` |
| S4 | The entry shape and the umbrella's A.5 disagreed | §16.10 maps A.5 onto the push; canopy's shape is what L-9 pushes | (docs) | `6b6ddf0` |
| B10 | The Repositories tab showed a cached recipe after the link went off | The rendering is guarded while connected, not only the query | Vitest `c5Review.test.ts` | `e375372` |
| B11 | "What reviewers know" showed no state for a stale, proposed or retired profile | The profile shows its state as the other rows do | Vitest `c5Review.test.ts` | `e375372` |
| A16 | The push route answered a bare dict; `apply_push` and `summary` returned `dict[str, Any]` | `KnowledgePushResult`; TypedDicts `PushResult`, `Summary`, `Brief`, `RecipeBrief` | mypy | `80d2c49` |
| B13 | "Keeps coming back in review" was listed as a connected screen; the seed gave rule suggestions nothing to find and had no `code_binding` proposal | A canopy screen, standalone too, "Draft a rule" a person's draft (§16.10); the seed's Payments reviews give one code and one process theme, and a third proposal binds the ledger | `test_seed_reviews_keep_coming_back`, `test_seed_proposals_are_reviewable` | `80d2c49`, `6b6ddf0` |
| B12 | CLAUDE.md's boundary did not say canopy keeps the suite's index | The boundary bullet and the knowledge-index paragraph | (docs) | `6b6ddf0` |
| B14 | §17, §16.7's 2.2 tables, USER_FLOWS §LS7 and the pin data's `about` lagged C5 | Each updated | (docs) | `6b6ddf0` |
| B15 | The skill's learn step named `knowledge_ref_taken` and said little of the home | The learn step as it now stands: scope and home, complete in parts, who pushes and who sees, the targets, the content label | (docs) | `6b6ddf0` |

**Decided, and why.** These follow the standing principles: decide for now, one person for now, and record each
decision where the plan lives.
1. **An index belongs to its scope and its home** (K1). The home is the rulebook's register or the knowledge sheet
   (from suite 0.29 the knowledge sheet alone, §16.18), or, with none, the person who pushed. No NULL sits in the
   key, so PostgreSQL's distinct NULLs let nothing in; the key is a SHA-256 over the case-folded parts, so MariaDB's
   case- and accent-blind collation answers as SQLite and PostgreSQL do. The suite needs no qualified references.
2. **Visibility is worked out on each read**, never frozen at the push, from the home document as
   `design_docs.visible_clause` sees it. Unsharing a register hides its entries; its owner's next push updates them.
3. **Who pushes follows who may write the home.** A home that is not personal makes entries shared once it is
   shared, so it takes the shared checks at push (a writer of it, and a planner); a personal index is anyone's, and
   never under impersonation.
4. **A workspace entry links nothing at push** (K2): no single project can say what is unmatched, so `unmatched` is
   empty for it, and `project_id` is the push's context and its permission check. Linking by `paths` is later.
5. **A scope is complete at a version** (V1), so a sheet over 500 entries goes in parts.
6. **Every bound has its own code** (C1); the schema keeps only a ceiling, so an abusive body is still refused early.
7. **A theme is code only by the suite's own names** (A7). Calling a theme process is safe, since a person sees it;
   calling it code hides it.
8. **Pushed text is bounded at the door and sanitised on the way out** (A8), and the tool labels it `content`.
9. **Applying any proposal is a planning write on its scope** (A9). The direct binding route's own ownership check
   predates C5 and stays open.
10. **A binding is one row, compared in Python** (A10, A11, A15): a different `module_prefix` is a conflict to
    resolve, not a silent drop; bare repository names keep working; only GitHub is a code connection.
11. **No agent token is minted while impersonating** (A14): a token carries no `act` claim, so it could not say an
    admin is acting.
12. **The suite's shapes** (S1 to S4): canopy works out `stale`; a decision check is a rule; a run recipe's targets
    are tokens, with any `needs` text left in the suite; canopy's shape as built is what L-9 pushes.

**The reviewers' repros, adapted.** Review A's 18 (A2 runs twice) and review B's 11 all pass. Six of review A's
differ by decision, and pass adapted (each marked `ADAPTED` in `test_c5_review.py`):
- A4b (K1): the impersonated shared push makes a new entry in the register's index; the person's personal entry
  stays theirs, and the admin never sees its title.
- A5 (K2): both sessions push the rule's whole list of components, and each project links its own, whichever
  pushed last.
- A8: a title with a zero-width character is refused at push (`422 invalid_title`); the read side is shown with
  the HTML comment alone.
- A10: two items naming one binding are refused at staging (`422 duplicate_binding`); preview and apply agree on
  one.
- A11: the same binding with another prefix is `409 binding_exists` with the binding there, not a 201.
- A15: `422 not_a_code_connection`, not a 400.
Two allowed either of two answers and now assert the one the fix chose: A13 (one entry, compared case-folded) and
A14 (`403 impersonating`). Review B's repros pass as written.

**Migration.** `d3e11eeda301` (after `202b3deaad58`) adds `scope_key`, `home_key`, `entry_key` (unique,
`uq_knowledgeentry_key`), `targets` and `run_targets`, keys every existing row as it stands, turns a workspace
entry's links and decision into names, and drops the unique `(source, ref)` and `private_to_user_id`, through
`batch_alter_table` with `recreate='auto'`. Its downgrade keeps the first row of each `(source, ref)`, marks rows
personal as their home stands, and drops a workspace entry's names (the old links named one project's components).
It ran up, down and up again, with data in the old shape (a shared project entry, two personal ones, a workspace
entry with links and a decision), on SQLite, PostgreSQL 16 and MariaDB 10.11: each step's rows were checked (the
keys, the workspace names, the personal marks back), and `alembic check` reports nothing to do on PostgreSQL and
MariaDB.

**Checks.** The backend's 1009 tests passed (1 skipped; its 2 warnings come from tests the review did not touch),
with `ruff check .` and `mypy app` (226 files) clean. On PostgreSQL 16 and MariaDB 10.11, 140 passed on each: the
knowledge index, the review's repros (A13 among them), the code-binding proposals, rule suggestions, isolation, the
cascade and the seed. The plugin's 116 tests passed, its pyflakes check was clean, and its server imported with 198
tools. The frontend's lint, 405 tests (37 files) and build passed.

### 16.13 Contract 2.2, for the suite's L-8

canopy speaks contract 2.2: `suite_vocabulary.CONTRACT_VERSION` is "2.2", and the handshake answers with it. 2.2 is a
minor version over 2.1, so a suite at 2.0 or 2.1 still connects (the handshake compares majors) and makes every call
it knows unchanged. The suite's side is the learning repository's L-8 (its `tools/canopy/contract.json` at 2.2, its
release 0.25.0), which works canopy's queue as three claims in three sessions.

**What 2.2 adds** is the list of §16.7 and §16.10, as built in C4 and C5, and one argument more:

- ten calls: `find_work`, `check_advance`, `get_task_execution`, `get_gate`, `wait_for_gate`, `list_gates`,
  `ask_human`, `report_progress`, `release_work` and `list_knowledge`;
- optional arguments on calls of 2.1: `provenance` and `citations` on `submit_plan`, `submit_work` and
  `submit_review`; `scope_level`, `scope_label`, `source_version`, `complete`, `retired` and `home_doc_id` on
  `push_knowledge_index`; and `client_ref` on `comment_adr` (below). `citations` is a list of strings, as
  `suite_vocabulary.check_citations` reads it;
- in the stage rows of the suite's contract: `register_design_doc` and `link_design_doc` in the review row,
  `record_design_doc_version` and `request_design_doc_review` in the build row, `list_knowledge` in the review and
  learn rows. These were calls of 2.1 already; the rows say which stage may make them.

The forbidden list does not change: a gate's decision, an approval, a waiver and applying a template stay a person's,
in canopy's UI.

**The one change to canopy: a post on a decision's thread takes `client_ref`.** The suite's review posts a comment on
a decision the change goes against, with the user's yes (the suite's L-6), and a retry must not post it twice.
`POST /architecture/adrs/{id}/comments` and `comment_adr` take an optional `client_ref` (and `client_namespace`;
the plugin sends `learning-suite`), as the creates of §5.4 do: `ClientRefEntity.adr_comment`. The same person's
resend answers the first post (200, `existing: true`) and the thread holds it once; another person's reference, or
the same one on another decision's thread, is `409 client_ref_taken`. A session's formal review is refused before
the reference is read, as before (§14.2). Deleting a project forgets its comments' references (`cascade.py`); a
comment has no delete of its own. No migration: `ClientRef.entity_type` is a string.

**The pin.** `plugin/mcp_server/tests/data/contract-2.2-calls.json` holds the 58 calls of 2.2, each marked as the
suite's file marks it (`added` 2.2 for a new call, `args_added` for a 2.1 call's new arguments), and
`tests/test_contract_pin.py` pins every one against the tools beside 2.1's 48: every call of 2.1 is in 2.2 with
the same required arguments, what 2.2 adds is the ten calls and the optional arguments above, and every call of
2.2 is a tool that takes its arguments and adds only optional ones. None of the tools changed for the pin: C4 and
C5 had built them, and only `comment_adr` gained an argument. Plugin 0.8.0.

**Checks.** The backend's 1010 tests passed (1 skipped; its 2 warnings come from tests this change did not touch),
with `ruff check .` and `mypy app` (226 files) clean. The plugin's 176 tests passed, its pyflakes check was clean,
and its server imported with 198 tools. The new pin was seen to fail on `comment_adr` without its `client_ref`, and
the API test of a post sent twice reads `existing`, which the route answered only after this change. No frontend
file changed: the Learning suite card shows the version the handshake answers.

**The review's fixes.** The suite's L-8 reads a task's readiness, claims its stages in separate sessions of one
person's token, and retries its posts; the review of 2.2 on both sides found three places where canopy answered
otherwise than the one-person preset needs.

- **The execution read answers for the session asking.** `GET /tasks/{id}/execution` takes `session_ref` (as
  `/work/queue` does, at most 2000 characters) and reads each role's readiness for that session
  (`caller.actor_fact(session_ref)`); `get_task_execution` sends this session's ref, as `find_work` does, and a
  per-caller server sends none. Before, the read answered for the token as a whole, so where a column's
  `distinct_actor` reads sessions, every session of the token read `same_actor` for the review while a claim from
  another session was given: the suite, trusting the read, never claimed it. The contract does not change: the
  plugin stamps the ref from its own environment, never from an argument.
- **A heartbeat joins only this session's own claims.** The plugin's `PostToolBatch` heartbeat renews every active
  claim of the token, and canopy keeps a ref a heartbeat brings as a session that worked under the claim
  (`note_session`). The plugin sent its ref with every claim's beat, so a session the person merely had open while
  another built became one of the build's sessions, and its review was refused `same_actor` (or, the other way
  round, a review read as "the same session"). Now only this session's own claims carry its ref; a sibling's lease
  is kept alive without it. The API does not change: a heartbeat that names a session is that session saying it
  works under the claim.
- **A lost race on a client reference is checked for where it is.** `refs.commit` takes the `parent` `refs.lookup`
  was given and refuses a winner whose record is elsewhere (409 `client_ref_taken`), as the lookup would have had
  the winner committed first. Before, a race lost on the same reference on another decision's thread answered that
  thread's post as `existing`. Every route that takes `client_ref` passes its parent to both.

Tests: the execution read for the build's session, another session, a blank ref and none
(`test_work_queue_connected.py`); the read and the heartbeat's bodies as the plugin sends them
(`test_work_tools_connected.py`, `test_hook_claims.py`); a race lost to another thread and to the same one
(`test_agent_person_only.py`, `test_client_refs.py`). Each new test was seen to fail on the code before the fix.
The backend's 1013 tests passed (1 skipped), with `ruff check .` and `mypy app` (226 files) clean; the plugin's 179
passed, its pyflakes check was clean, and its server imported with 198 tools.

### 16.14 C6, as built

C6 builds §8 as designed, with the choices below. It also adds two things the suite's L-9 needs: an outcome's check
date and refusals as answers. The measures, the trace and the lifecycle's lines sit behind `planning.lifecycle`, and
the retrospective stays behind `governance.retros`, as before. Standalone, only the suite's fields hide: the measures
answer the same keys, and the trace keeps every key with the suite's values null
(`tests/test_learning_suite_isolation.py`). What counts as a wait follows the stage's effort, as everywhere else, so
connected, a feature's profile can change which waits count, in the measures as in the cockpit and the
`feature_waiting` alert (C6's review, A2).

**The measures.**

- `lifecycle.stays(moves)` turns a feature's moves into its stays. A `Stay` holds the stage, when it was entered and
  left, and its days, less time paused. `stage_durations`, which the stalled alert reads, is now built on it, so the
  alert does not change.
- Pure `lifecycle_metrics.compute(inputs, now, weeks)` answers for the last `weeks` weeks (12 by default, 1 to 52):

| Part | What it counts |
|---|---|
| `features` | The scope's features, by state. |
| `stages` | Per stage, the stays that ended in the window: `left`, and `features_left`, the distinct features among them; `p50_days` once three distinct features have left the stage and `p85_days` once five have (the stalled alert's minimum; both count with `lifecycle.features_among`), each by nearest rank over all the stays; and `now`, the live features in the stage now. One feature going back and forth is one feature. |
| `waits` | Approvals answered in the window, by kind. A document's is `doc_approval`, by its kind's lifecycle stage, from the request its approval answered (`answered_request_at`) to `approved_at`. A gate's is by gate kind, from created to decided, on the features' tasks; a gate cancelled or taken over is no person's answer (`agent_flow.answered_by_person`). Each kind has `answered`, `median_hours` (from three answers) and `p85_hours` (from five), else null; `answered`, `median_hours` and `p85_hours` over every answer, with the same minimums. `open_now` and `oldest_open_hours` cover the live features waiting on a person now, counted as the cockpit counts them. |
| `rework` | The features reopened in the window, by `from_stage` → `to_stage`, and their share of the features live in the window (moved in it, or active or paused now). The stories sent back by a failed review or a failed QA report on the features' tasks, and the share of story tasks sent back at least once. |
| `waivers` | The checks waived or gone on past in the window, by check (`waived`, `went_on`). |
| `trend` | At the end of each ISO week (Sunday 23:59:59, UTC), the live features (active or paused) by stage, replayed from the moves; the last point is now, with `partial: true`. The other parts read the last `weeks × 7` days. |

- `sufficient` is false, with a `reason`, while no stage has been left by five distinct features. Nothing in the
  answer names a person or lists a feature.
- `lifecycle_metrics_service.metrics_for(session, scope, scope_id, weeks)` resolves the projects as the agent flow
  does (`agent_flow_service.scope_project_ids`). It loads the features with their moves, documents and profiles
  (`lifecycle_service.load_many`, which reads the reviews and QA reports once for the checks; the measures filter
  them to the window) and the gates on their tasks.
- `GET /projects|initiatives|teams/{id}/lifecycle/metrics?weeks=` sits on the lifecycle router. It is open to any
  signed-in user, as the agent flow is. An unknown scope is 404 `not_found`, and weeks out of range are 422.

**The trace.**

- The trace is pure `lifecycle_trace.trace(inputs)`. Its database side, `lifecycle_trace_service.trace_for`, is a
  module of its own, so `lifecycle_service.py`, which holds the stage's single writer, does not grow.
- Each story has its task, its pull requests, reviews, QA reports and criteria, and a `verdict` with its `reason`,
  computed on each read. The verdict is the first that holds:
  1. `not_started`: no task.
  2. `failing`: a criterion unmet, or the latest review or QA report failed.
  3. `verified`: every criterion met or waived; with none, a passing QA report.
  4. `reviewed`.
  5. `built`: the task done, or a pull request merged.
  6. `in_progress`.
- A criterion shows its status, its evidence link, the note cut to 280 characters (`specs.cut_note`) and its case
  references as a count.
- A review shows its verdict and `checked` as a count. Connected, it also shows its `citations` (the first 20,
  sanitised) and `citations_count`; standalone both are null.
- A QA report shows each case's references and result: the first 50, with `cases_count` and `cases_failed`. It never
  shows a case's steps, expected or actual text. A criterion's evidence note is the criterion's own record, which a
  QA report's case may have written (§6.5). The trace shows it cut to 280 characters, as the spec view does.
- Where a spec of the feature has no stories, each of its tasks is a unit of the trace, in `spec_tasks`: its
  verdict and reason by the same rules, its pull requests, reviews and QA reports, and the spec's criteria, as the
  task's sign-off reads them (`specs.criteria_for_task`). This is how the lifecycle's story checks count such tasks
  (§16.5). `totals.by_verdict` counts the stories and these tasks, and `totals.spec_tasks` gives their number.
- The feature-wide criteria and the tasks that belong to no story and no such spec (`other_tasks`) are listed apart.
- The feature's decisions carry the ledger's verdict (`traceability.summary` over
  `traceability_service.decision_facts`). So standalone, a decision's `cited` and `reviews_checked` count no
  citations, as the ADR ledger has done since C4. Each also carries its fitness rules, and `checks`: the decision
  checks the caller may see in the knowledge index (`knowledge_index.list_entries`; titles and links, sanitised).
  `checks` is null unless the link is connected and `integrations.learning_suite` and `governance.docs` are on.
- `totals` closes the trace.
- `GET /lifecycle/features/{ref}/traceability` takes an id or a key, as the cockpit does. An unknown feature is 404.

**The retrospective and the digest.**

- Pure `retro.lifecycle_lines(metrics, closed, abandoned)` gives the features by state; those closed and those
  abandoned in the window, by key and title; the days per stage; the waits on people; the reopens and the stories
  sent back; the checks waived; and the reason when the data are thin.
- A new project retrospective (`retros._lifecycle`, last 8 weeks) shows them as "## Feature lifecycle", after
  "## Agent work" and before "## Schedule variance". There is no section when the project has no features or
  `planning.lifecycle` is off. Retrospectives already written keep their body.
- The digest answers `features_waiting` and `features_stalled` (`lifecycle_service.features_attention`). These are the
  `feature_waiting` and `feature_stalled` alerts of the initiative's projects, from `lifecycle_service.alert_facts`
  and `alerts.feature_alerts`, so the words are the alerts' own. Each one is in `attention` too. With the gate off,
  both are empty.

**The outcome's check date.**

- `Outcome.check_at` is a nullable date. Migration `76d69ec982ff` (after `d3e11eeda301`) adds it with
  `batch_alter_table`. It ran up, down and up again on SQLite, PostgreSQL 16 and MariaDB 10.11, and `alembic check`
  reports nothing to do on the last two.
- `OutcomeCreate` and `OutcomeUpdate` take it, `OutcomeRead` answers it, and a proposal's outcome item takes it. A
  planner's session may set it, as it may the numbers; any other session stages it as an `outcome` item of
  `propose_changes`, for a planner to apply. The verdict stays a person's, and cannot be cleared: an explicit null
  `status` is 422 `invalid_status` for every caller, and a null `statement` 422 `invalid_field`.
- Pure `alerts.outcome_alerts(outcomes, today)` raises `outcome_check_due` (a warning) once the date has come while
  the verdict is neither `validated` nor `invalidated`. `app/services/outcomes_service.py` reads the facts
  (`check_facts`) and the day (`check_day`, the UTC date), and answers nothing while `portfolio.outcomes` is off. The
  project's alerts read the project's own outcomes; the digest's `outcome_checks_due` reads the initiative's and its
  projects' (`checks_due`), and puts each in `attention`.
- The learn stage's check that the date to read the outcome is set (`outcome_check_set`) passes on `check_at` or
  `target_date`, and the cockpit's outcome block carries `check_at`.
- In the retrospective, an outcome's line ends ", check by <date>".

**Refusals as answers.** The three tools that still raised on canopy's 4xx now answer in the plugin's form,
`{ok: false, status_code, error, what_to_do}`, through `tools.lifecycle.answer` with hints and a fallback:

- `raise_blocker`'s fallback names the task id, a contributor's right and the fields' values;
- `link_task_to_decision` has hints for `adr_not_in_project` and `not_initiative_lead`;
- `record_activity`'s fallback names the project id, the planner roles and the kinds.

The fallbacks were checked against the routes. The rules routes' six 404s answer `{code: "not_found", message}`
(`rules._not_found`), so `list_rules` gains `what_to_do`, and the work tools gain a `not_found` hint: a claim not
found points to `get_task_execution` and `claim_work`, anything else to the project and its board. With a gate off,
the work tools name it and say an admin switches it on, as the lifecycle tools do (`tools.lifecycle.gate_hint`).

**The contract's test.** `backend/tests/test_learning_suite_contract.py` (§8) holds `CONTRACT_VERSION` equal to the
newest pin and checks that each pin's name, `contract` field and major agree. It checks the profile cases' major,
and that the handshake tool's text and `CLAUDE.md` name the version. It skips where the plugin is not checked out.
With `CONTRACT_VERSION` at "2.3" and no 2.3 pin, two of its three tests fail. canopy stays at 2.2: every C6
addition is optional.

**Screens.**

- `LifecycleMeasures` (`components/lifecycle/`) shows four cards: the slowest stage, the features waiting on a
  person, the time to answer (`waits.median_hours`, over every answer) and the share reopened. Its heading counts the
  features by state, paused ones too. Below them are a table of the stages (with the features that left each) and
  the trend as stacked bars on one sequential ramp, the current week marked as so far, with the reason when the data
  are thin. It appears
  under the DORA and flow cards on the project's **Delivery** tab and the initiative's **Delivery metrics**, and on a
  new **Feature flow** tab on the team page, each shown only with `planning.lifecycle` on.
- `FeatureTraceability` adds a **Traceability** section to the feature cockpit, after its work. It shows the stories
  with their verdicts, criteria, pull requests, reviews and QA reports, then the tasks of a spec without stories,
  the other tasks and the decisions. A pull request the sync has not read reads "not synced yet", never closed. The
  decision checks link out and show any state but active.
- The **Outcomes** panel takes a check date in the add form and inline, and marks it when due by the UTC date.
- The digest needs no new UI, since its attention list carries the new lines, and the retrospective shows its body
  as written.
- Pure helpers: `lib/lifecycleMeasures.ts`, `lib/featureTrace.ts` and `lib/outcomes.ts`, with 17 Vitest tests.

**The demo seed.**

- A feature "Tokenized card payments" in Payments sits in build. It has a spec, the decision "Tokenize cards through
  the provider vault" and a design document. Its requirements' and design's approvals were gone past at medium. Its stays are long enough that the
  team's P85 keeps the seeded alerts as they were.
- The connected suite run's plan gate waited three hours before its decision, so the measures show a gate's wait.
  The seed moves the run back with its gate (`seed/loader._backdate_run`): the claim, then the plan, then the gate.
- The feature's spec has no stories, so its four tasks are the trace's units: the 3-D Secure one `reviewed`, the
  others `in_progress`.
- Two outcomes have check dates: "Faster checkout" in 24 days, and "Fewer failed payments", 4 days past, which
  raises the seed's one `outcome_check_due`.
- `test_seed_shows_the_measures_the_trace_and_the_checks_due` pins these:
  - the initiative's measures and a team's;
  - Search's reopen;
  - the trace's verdicts, pull request, review citations, QA cases and decision check;
  - the alert and the digest's lines;
  - Search's retrospective section.

**Decisions, for now.** Each follows the brief's principles: one user, team-level, computed on each read, titles and
links and never content, a person's acts stay a person's, and the suite owns its knowledge.

1. A one-way decision keeps no decided time, so the measures count it only as an open wait. Documents and gates are
   measured.
2. A document's wait runs from the request its approval answered to the approval. The approval keeps that request
   (`DocReference.answered_request_at`, written only by `design_docs.approve`); an approval with no open request
   counts no wait. The column came without a backfill, so the waits count approvals from C6's fixes on.
3. Story rework counts failed reviews and failed QA reports on the features' tasks; feature rework counts reopens.
4. The trend counts the live features, active or paused, at the end of each ISO week (Sunday, UTC), as the
   forecast and the burndown count weeks; the last point is the current week so far.
5. The trace shows decision checks only where `list_knowledge` would, through the index's visibility. A QA case's
   text stays out.
6. The project's alerts read its own outcomes; the digest reads the initiative's and its projects'. An initiative's
   outcome has no project to alert in.

**For contract 2.3.** canopy still speaks 2.2. Everything below is additive with optional arguments, so a 2.2 suite is
unaffected. It includes what C6's review changed (§16.16). Contract 2.3 should list:

- two new calls:
  - `get_lifecycle_metrics(project_id?, initiative_id?, team_id?, weeks=12)` uses one scope: the team, else the
    initiative, else the project. With none given it answers `{ok: false, error}` without a call. Its answer is
    `scope`, `scope_id`, `project_ids`, `weeks`, `since`, `features`, `stages`, `waits`, `rework`, `waivers`,
    `trend`, `sufficient` and `reason`, as the table above has them, with:
    - per stage, `left` (the stays that ended in the window) and `features_left` (the distinct features among
      them). `p50_days` needs three distinct features and `p85_days` five; `sufficient` reads distinct features;
    - in `waits`, `median_hours` and `p85_hours` over every answer in the window, beside each kind's. A median needs
      three answers and a P85 five, else null; `answered` still counts them all. A gate cancelled or taken over is
      not an answer. A document's wait runs from the request its approval answered, and an approval with no open
      request counts no wait;
    - `trend` points at the end of each ISO week (Sunday, UTC), the last one now, with `partial: true`.
  - `get_feature_traceability(feature)` takes a key or an id. Its answer is `feature_id`, `key`, `title`, `stage`,
    `state`, `connected`, `checks_shown`, `specs`, `stories`, `spec_tasks`, `feature_criteria`, `other_tasks`,
    `decisions` and `totals`, as above. A story's verdict is one of the six above. `spec_tasks` holds the tasks of a
    spec that has no stories, each with its verdict, reason and the spec's criteria (as a task's sign-off reads
    them); `other_tasks` holds the rest that no story owns.
- one new optional argument, `check_at` (YYYY-MM-DD) on `add_outcome` and `update_outcome`:
  - on either, "none" or "" means no date; on `update_outcome` it clears the date, and leaving it out keeps it;
  - a planner's session may set it. Any other session gets 403 with a `what_to_do` naming `propose_changes` with
    an `outcome` item (whose fields take `check_at`), for a planner to apply. A malformed date is 422 with the
    format in `what_to_do`;
  - `outcome_check_due` then shows in `list_alerts` and in `get_initiative_digest`'s `outcome_checks_due` and
    `attention`, while `portfolio.outcomes` is on. "Due" reads the UTC date.
- new fields through existing calls:
  - `get_feature`'s outcome block carries `check_at`, and the learn stage's check `outcome_check_set` passes on a
    `check_at` or a `target_date`;
  - `get_initiative_digest` answers `features_waiting`, `features_stalled` and `outcome_checks_due`;
  - `create_retrospective(kind="project_retro")` seeds the "Feature lifecycle" section and the outcomes' check dates.
- which tools answer refusals as `{ok: false, status_code, error, what_to_do?}` for canopy's 400, 403, 404, 409 and
  422 (other statuses still raise):
  - the two new calls. For both, 403 `feature_disabled` names the gate. `get_lifecycle_metrics`'s 404 points to
    `list_projects` and `list_initiatives`, and its 422 says `weeks` is 1 to 52. `get_feature_traceability`'s 404
    points to `list_features`;
  - `raise_blocker`, `link_task_to_decision` and `record_activity`, which raised before C6;
  - `list_alerts`, `create_retrospective`, `get_initiative_digest` and `list_outcomes`, which raised before C6's
    review;
  - the work tools: `list_rules` names `not_found` and, with `ai.stage_policy` off, the gate; a claim not found
    points to the task's execution (`get_task_execution`, which shows its claims) and to `claim_work`, not to the
    projects.

  The others already answered so: the outcome, lifecycle, spec, draft, sprint, learning-suite and work tools, now
  each for all five statuses. The work and sprint tools gained 400, and `get_team_delivery`, which raised, now goes
  the sprint tools' way. `connect_learning_suite` answers a 404 before its refusals, as a standalone canopy
  (`{mode: "standalone", reason: "not_available"}`), as it has since C1. The forbidden list does not change: an
  outcome's verdict stays a person's (403 `human_only`), and a verdict cannot be cleared (422 `invalid_status`).

**Checks.**

- **Backend:** 1036 tests passed and 1 was skipped; the 2 warnings come from tests and libraries C6 did not touch.
  `ruff check .` and `mypy app` (230 files) are clean.
- **Plugin:** 184 tests passed and its pyflakes check is clean. CI's import smoke registers 200 tools.
- **Frontend:** lint is clean, 422 Vitest tests passed, and the build succeeded. Its warning about chunks over
  500 kB is about the main chunk, which was already that size.
- **Migration:** see "The outcome's check date" above.
- **C6's tests on the server databases:** 22 tests (the measures, the trace, the retrospective and digest, the check
  date, the contract, the seed's C6 pin and the isolation test's C6 case) also passed on PostgreSQL 16 and MariaDB
  10.11 (`CANOPY_TEST_DATABASE_URL`).

Each step's new tests were seen to fail without its change.

**Left open.**

- The seed's documents have no review asked and approved inside the window, so its measures show a gate's wait and
  none for a document. The tests seed both. Documents approved before C6's fixes have no `answered_request_at`, so
  their waits are not counted.
- The seed has one answered wait, so its waits show `answered` with no median: a median needs three.
- The seeded retrospectives were written by hand, so the "Feature lifecycle" section shows on a new one (Retros →
  New retrospective).
- The measures read canopy's own records: time in a stage counts from canopy's moves, so a stage recorded late in
  canopy reads long. A one-way decision's wait shows only while it is open (decision 1).
- The trace is one read per feature, with no paging. It caps citations at 20 per review and cases at 50 per report,
  and gives the rest as counts.

### 16.15 C6's local run

A script ran canopy on `127.0.0.1:8820`, with no model sessions. It used a fresh SQLite database migrated to head,
with `DEMO_MODE` on and the demo seed loaded by the admin (`POST /admin/demo/reseed`). People acted through the REST
API as the admin. The session's calls went through the plugin's own tool functions (fastmcp's in-memory client over
`plugin/mcp_server/server.py`) with the admin's agent token. The seed links the suite, so the run started connected.

**Results.**

| Step | Result |
|---|---|
| `get_lifecycle_metrics(initiative_id=…)`, Checkout Modernization | 8 features: 6 active, 1 paused, 1 abandoned. `sufficient`: idea had 6 stays, median 4.5 d and P85 8 d. One plan approval was answered in 3 h. 2 features wait on a person now, the oldest for 120 h; 9 checks were waived or gone on past; the trend has 12 weeks. No person's name, email or id appears anywhere in the answer. |
| The same for the Shopping Experience team | 10 features, 1 of them closed. P85: requirements 17 d, design 21 d, idea 6 d. Search's reopen (design → requirements); 14 checks waived or gone on past. |
| Search alone, `weeks=8` | `sufficient: false`: "No stage has had 5 features leave it in the last 8 weeks: the times per stage are thin." |
| No scope; `weeks=99`; an unknown team | `{ok: false, error}` without a call; 422 with "`weeks` is 1 to 52"; 404 `not_found` with where to find the ids. |
| `get_feature_traceability("PAYMENTS-F2")`, Tokenized card payments | In build, connected, `checks_shown`. Its spec has no stories, so its four tasks are listed apart. 3-D Secure has pull request 421, a passing review (checked 1, 2 citations) and a passing QA report (2 cases, none failed). A case carries only `ref`, `criterion_ref`, `criterion_id` and `result`. The vault decision is `at_risk`, with the suite's check `[ORG:k1m2]`. 4 criteria: 2 met, 2 open. |
| The same for `ONEPAGE-F1`, One-page checkout | S-1 and S-2 `verified`; S-3 `failing` ("1 criterion(s) unmet: AC-3.1."); S-4 `in_progress`. No evidence note is over 280 characters. |
| An unknown feature | 404, pointing at `list_features`. |
| The seed's outcomes | "Fewer failed payments" was due on 2026-12-09: `outcome_check_due` shows in One-Page Checkout's alerts and the digest's `outcome_checks_due`, and in the digest's markdown. The digest also lists one feature waiting (ONEPAGE-F2, 120 h past the 72 h window) and one stalled (PAYMENTS-F3, 36 days in idea where the team's usually leave within 6). |
| The session moves "Faster checkout"'s check to 2026-12-01 | Saved; two checks are due. |
| The session sets its verdict | 403 `human_only`, with what to do. |
| The admin validates it | No check is due for it, though the date stays. |
| `check_at="none"` | Cleared. |
| `raise_blocker` on a missing task, and with a category of "weather" | 404 and 422, each `{ok: false, …}` with the fallback (the task id, who may raise one, the categories). Before C6 both raised. |
| `link_task_to_decision` to another project's decision | 422 `adr_not_in_project`, with its hint. |
| `record_activity` on a missing project | 404, with the fallback (the project id, the planner roles, the kinds). |
| `list_rules` on a missing project | 404 `{code: "not_found"}`, with what to do. |
| `create_retrospective` on Search | "## Feature lifecycle": 2 features, 1 active and 1 closed; "Closed in the last 8 weeks: SEARCH-F1 Typo-tolerant search."; the reopen; the checks waived (the PRD's approval twice, QA's sign-off once); the thin-data line. On One-Page Checkout the outcome line reads "Fewer failed payments — 3.6/2 % (at_risk, check by 2026-12-09)". |
| The admin turns the link off | The trace: `connected` and `checks_shown` false, citations and checks null, no `[ORG:` anywhere, the same keys. The measures are equal to the connected ones (`since` aside). |
| The admin turns `planning.lifecycle` off | Both tools answer 403 `feature_disabled` naming the gate. The digest's feature lists are empty, while its outcome check stays (outcomes are not behind the gate). A new retrospective has no lifecycle section. |

The dashboard ran against the same server, on `:8823`. It showed:

- the measures under the project's Delivery tab, under the initiative's Delivery metrics, and on the team's Feature
  flow tab;
- the cockpit's Traceability, with pull request #421 and the suite's check by its title;
- the Outcomes panel's "check was due".

It raised no page error. It logged one console warning, which predates C6: the project overview gives two
`doc_behind_pin` alerts for one document the same React key. The two alerts are its decision's basis link and its
feature's, from C2's seed.

**What it found, now fixed:**

- `get_lifecycle_metrics` answered an unknown team with the feature tools' hint ("No such feature: list_features…").
  It now has hints of its own: an unknown scope points at `list_projects` and `list_initiatives` (an initiative
  carries its `team_id`), and a 422 says `weeks` is 1 to 52. `test_c6_tools.py` fails without the fix.
- The "Slowest stage" card labelled a median "P85" when the stage had fewer than five stays. It now names the
  percentile it used (`slowestHint`, `lifecycleMeasures.test.ts`), and the test fails without the fix.

### 16.16 The review of C6, and its fixes

Two independent reviews read C6 (`f578f3f..0d549c3`). Review A read the backend: the measures, the trace, the
retrospective, the digest and the check date (A1 to A9). Review B read the plugin, what contract 2.3 should list, the
frontend, the docs and the seed (B1 to B13). They also found a 500 that predates C6 and disputed three of §16.14's
decisions. Every repro the reviewers wrote failed on `0d549c3`, as their files state. Each now passes, as written or with an
adaptation listed below. They are in the repository, named for their findings: `backend/tests/test_c6_review_fixes.py`,
`plugin/mcp_server/tests/test_c6_review_fixes.py` and the frontend's `c6ReviewFixes.test.ts`. §16.14 and USER_FLOWS
now describe the code as fixed.

| Finding | What was wrong | Fix | Test | Commit |
|---|---|---|---|---|
| A1 | A gate cancelled or taken over counted as a person's answer in the waits | One predicate, `agent_flow.answered_by_person`, shared with the agent flow | `test_a1_a_withdrawn_gate_is_not_a_wait_answered` | `e38bd55` |
| A2 | Connected, "waiting now" ignored the feature's profile, so it could disagree with the cockpit and `feature_waiting` | The measures load the features with their profiles. The trace reads no waits, so it keeps loading without them | `test_a2_connected_the_open_waits_read_the_features_profile` | `e38bd55` |
| A3, B10 | `outcome_check_due` showed with `portfolio.outcomes` off | `outcomes_service.check_facts` answers nothing with the gate off, for the alerts and the digest alike | `test_a3_no_outcome_check_due_with_outcomes_off`, `test_b10_…`, `test_the_alert_comes_back_with_outcomes_on` | `75ac886` |
| A4 | "Due" read the server's local date | The UTC date (`outcomes_service.check_day`) in the alert and the digest; the Outcomes panel's `todayIso` too | `test_a4_a_check_is_due_by_the_utc_date` (the digest too); Vitest `outcomes.test.ts` | `75ac886` |
| A5 | An approval with no new request paired with an old request and invented a wait | `DocReference.answered_request_at`, written only by `design_docs.approve` (migration `be7256021832`, no backfill); the measures pair it with `approved_at` and skip a document without it | `test_a5_an_approval_with_no_request_is_not_a_wait`, `test_an_approval_that_answers_a_request_counts_its_wait`; `test_doc_review_single_writer.py` | `e38bd55` |
| A6 | A wait's median came from one answer, and its P85 had no minimum | A median needs three answers and a P85 five, else null; `answered` still counts them | `test_a6_the_waits_need_enough_answers_for_a_percentile`, `test_the_waits_overall_need_their_minimums` | `e38bd55` |
| A7 | The measures and the trace read every review and QA report a second time | They reuse `load_many`'s read, filtered to the window in Python | `test_a7_the_measures_read_the_artifacts_once` | `e38bd55` |
| A8 | One feature going back and forth five times gave a stage its P85, and the stalled alert its threshold | The minimums count distinct features (`lifecycle.features_among`), in the measures and the stalled threshold; `features_left` beside `left` | `test_a8_one_feature_bouncing_is_not_five_features`, `test_the_stages_count_distinct_features`, `test_the_stalled_threshold_needs_five_features` | `e38bd55` |
| A9 | Database reads sat in route modules, and one route module imported the other | `outcomes_service` and `lifecycle_service.features_attention`; the routes call them | the A3 and A4 tests, through the routes | `75ac886` |
| B1 | The learn check read only `target_date`, and the cockpit gave no `check_at` | `outcome_check_set` passes on `check_at` or `target_date`, with the todo "Set the outcome's check date (check_at), when to measure it."; the cockpit's outcome block carries `check_at` | `test_b1_the_learn_check_reads_the_check_date` | `e38bd55`, `75ac886` |
| B2 | The docs said any session may set the check date; an engineer's session met a bare 403 | The docs say a planner's session. The outcome tools' 403 names `propose_changes` with an `outcome` item, and their 422 the date's form | `test_b2_an_engineers_session_stages_the_check_date`; plugin `test_b2_…` | `75ac886` |
| B3 | "Time to answer" showed the first kind's median | `waits.median_hours` and `p85_hours` over every answer, with the same minimums; the card reads them | Vitest `c6ReviewFixes.test.ts`; `test_the_measures_answer_every_field_the_service_gives` | `e38bd55`, `ba023fd`, `2978ca8` |
| B4 | `add_outcome` sent "none" as a date | One parser (`no_date`) for both tools | plugin `test_b4_…` | `75ac886` |
| B5 | A claim not found pointed to the projects and the board | The hint follows the message: a claim points to `get_task_execution` and `claim_work` | plugin `test_b5_…` | `c3e0ee6` |
| B6 | The work tools gave no gate hint, so `list_rules` with `ai.stage_policy` off said nothing useful | `_refusal` gives the lifecycle tools' `gate_hint` | plugin `test_b6_…` | `c3e0ee6` |
| B7 | `list_alerts`, `create_retrospective` and `get_initiative_digest` raised, and §16.14's list of who catches what was not the code | They answer refusals, and their docstrings name the new alert kinds, the retro's section and the digest's lines. The work and sprint tools catch 400, and `get_team_delivery` goes through `_call`. §16.14's list is what the code does | plugin `test_b7_…` | `c3e0ee6` |
| B8 | A pull request the sync had not read showed as closed | "not synced yet", in its own style (`prStateClass`) | Vitest `c6ReviewFixes.test.ts` | `ba023fd` |
| B9 | The heading's counts left out paused features | They count them, so they add up to the total | Vitest `c6ReviewFixes.test.ts` | `ba023fd` |
| B11 | The seed back-dated the plan gate but not its plan or claim, so the gate opened first | The seed moves the run back with its gate (`seed/loader._backdate_run`); every seeded alert reads as before | `test_b11_the_seeded_plan_gate_opens_after_its_plan`; `test_demo_seed.py` pins the order | `2978ca8` |
| B12 | USER_FLOWS said nine features and that a review "checked decisions" | Ten features; "references it was checked against" | (docs) | step 7b |
| B13 | The skill's learn row told a session to set the target date, the bet's own field | The learn row names `check_at`; `update_outcome`'s docstring says the statement, metric and targets are the bet, changed only when the person asks. canopy's rule stands: a planner's session may change them | plugin `test_b13_a_session_does_not_rewrite_the_bet` | `75ac886` |
| The 500 | `PATCH /outcomes/{id}` with `{"status": null}` answered 500 | 422 `invalid_status` for every caller, before the person-only check | `test_a_verdict_cannot_be_cleared` | `75ac886` |
| The trend (disputed) | Its points fell at the read's time of day, seven days apart | The end of each ISO week (Sunday 23:59:59, UTC), the last point now with `partial` | `test_the_trend_ends_its_weeks_on_iso_sundays` | `e38bd55` |
| The reopened share (disputed) | Features closed long before the window diluted it | Its denominator is the features live in the window | `test_the_reopened_share_counts_the_features_live_in_the_window` | `e38bd55` |
| A spec without stories (disputed) | Its tasks sat in `other_tasks`, with no verdict | Each is a unit, in `spec_tasks`, with the spec's criteria; the demo's tokenized payments feature now shows verdicts | `test_a_storiless_specs_tasks_are_units_of_the_trace`; `test_demo_seed.py` | `4a20d7d` |

**Adapted repros.**

- A1: with A6's minimums, one answer gives no median, so the repro answers three gates (8, 10 and 12 hours) and
  withdraws a fourth. Counting the withdrawn one would move the median.
- A7: the repro also wanted the read limited to the window in SQL. It cannot be: the one read is the checks' read,
  which must see the latest review whatever its age. It keeps "one read of `taskartifact`".
- A4: it also checks the digest's line by the same UTC date.
- B13: the tool still sends what it is given, so the repro became a test of the texts: the skill's learn row names
  `check_at`, and the docstring says the bet is the person's.
- The Vitest repro's fixture carries the new required fields (`features_left`, `waits.median_hours`,
  `waits.p85_hours`). It also checks the exact value.
- Existing tests moved to the new rules: the stalled threshold takes stays; a kind's waits under three answers have
  no median; the trend ends on ISO Sundays; the seed's one plan answer has no median; the isolation test reads the
  tokenized feature's tasks from `spec_tasks`.

**Decided while fixing.**

1. The trace's units from a spec without stories are their own list, `spec_tasks`, and not stories: `stories` keeps
   real stories with references. A storied spec's task that no story owns stays in `other_tasks`, since
   `criteria_for_task` gives it no criteria.
2. A null `statement` on `PATCH /outcomes/{id}` gave the same 500, so it answers 422 `invalid_field`. A blank
   statement is unchanged.
3. `connect_learning_suite` answers a 404 before its refusals, as a standalone canopy, and has since C1. Only the
   docs changed.
4. `compute_alerts` takes `outcomes_on`, the UTC date for the outcome checks. Its other alerts read the day as before.
5. The measures' response model lacked the fields the fixes added (`features_left`, the waits' `median_hours` and
   `p85_hours`, the trend's `partial`), so the API dropped them. The schema carries them, and a test holds that the
   answer keeps every key the service computes. It fails on the schema before the fix.
6. B11: the run moves back with its gate, so the three-hour wait stays. Every project's alerts and agent flow, and
   every initiative's and team's waits and digest, read the same before and after (only the read's clock differs).

**Checks.**

- **Backend:** 1060 tests passed and 1 was skipped; the 2 warnings come from tests and libraries C6 did not touch.
  `ruff check .` and `mypy app` (231 files) are clean.
- **The fixes' tests:** `test_c6_review_fixes.py` holds 23 tests, the plugin's 11 and `c6ReviewFixes.test.ts` 7.
  The reviewers' 20 repros among them (review A's 8, review B's 3 backend, 6 plugin and 3 Vitest ones) all pass.
- **On the server databases:** 62 tests (the fixes', the measures', the trace's, the check date's, the outcomes',
  the retrospective's and digest's, the documents' single writer, the isolation test and the seed's two C6 cases)
  passed on PostgreSQL 16 and on MariaDB 10.11 (`CANOPY_TEST_DATABASE_URL`).
- **Migration:** `be7256021832` ran up, down and up again on SQLite, PostgreSQL 16 and MariaDB 10.11, and
  `alembic check` reports nothing to do on the last two. It changes no stored row.
- **Plugin:** 195 tests passed and its pyflakes check is clean. CI's import smoke registers 200 tools.
- **Frontend:** lint is clean, 429 Vitest tests passed (41 files), and the build succeeded.

---

### 16.17 Contract 2.3, for the suite's L-9, with the M3 and M4 trials' canopy fixes

canopy speaks contract 2.3: `suite_vocabulary.CONTRACT_VERSION` is "2.3", and the handshake answers with it. 2.3 is a
minor version over 2.2, so a suite at 2.0, 2.1 or 2.2 still connects (the handshake compares majors) and makes every
call it knows unchanged. The suite's side is the learning repository's L-9 (its `tools/canopy/contract.json` at 2.3,
its release 0.26.0), which takes a feature through release and learn to its close.

**What 2.3 adds** is what §16.14 said it should list, as built in C6 and unchanged by its review (§16.16):

- three calls: `set_feature_state` (the suite sends `close` alone; `waive` and the action `abandon` stay a person's),
  `get_feature_traceability` and `get_lifecycle_metrics` (reads, by project, never per person);
- one optional argument on a call of 2.2: `check_at` on `update_outcome` (a planner's session sets it; any other gets
  403 with the route to stage it, §16.14), and, amended after the M4 trials before 2.3 merged, `occurred_at` on
  `record_activity` (below);
- `add_outcome` stays out of the suite's reach: the bet is a person's.

No call or argument changed for 2.3 beyond these: C6 built every one, its review changed none of them, and the M4
trials added `record_activity`'s `occurred_at`.

**The pin.** `plugin/mcp_server/tests/data/contract-2.3-calls.json` holds the 61 calls of 2.3, each marked as the
suite's file marks it (`added` 2.3 for a new call, `added` 2.2 kept on 2.2's, `args_added` for a 2.2 call's new
argument), copied from the learning repository's `tools/canopy/contract.json` at 2.3. `tests/test_contract_pin.py`
pins every one against the tools beside 2.2's 58 and 2.1's 48: every call of 2.2 is in 2.3 with the same required
arguments, what 2.3 adds is the three calls, `update_outcome`'s `check_at` and `record_activity`'s `occurred_at`,
and every call of 2.3 is a tool that
takes its arguments and adds only optional ones. `backend/tests/test_learning_suite_contract.py` holds the version
equal to the newest pin, the handshake tool's text and CLAUDE.md's line, and a suite at 2.0, 2.1 or 2.2 is seen to
connect (`tests/test_learning_suite_link.py`).

**The M3 trials' canopy findings.** Three of the M3 trials' findings were canopy's; they ship with 2.3 and change no
call, no argument and no status code. Each is pinned in `backend/tests/test_m3_trial_fixes.py`, and the two that a
second database session can race in `backend/tests/test_claim_race.py`, which CI runs on PostgreSQL, MySQL and
MariaDB.

- **2, a must criterion left open at a hand-off.** The warning covers what the task's sign-off covers,
  `specs.criteria_for_task`: where the spec has stories, the criteria of the story whose task this is (a feature-wide
  criterion, `AC-0.x`, is verify's, through its `S-0` story, never the build's); else every criterion of its spec. A
  hand-off whose task still has one of priority `must` (none counts as must) that is neither met nor waived in
  canopy's records is warned, never refused. The answer's `evaluation.warnings` gains canopy's own warning, `check`
  `must_criteria_unmet`, `enforcement` "warn", `passed` false, `fact` "attested", label "Must criteria met in canopy's
  records", message "Must criteria not met in canopy's records: AC-1.2, …" (ten references at most, then "and N
  more"); the answer's top-level `warnings` names `must_criteria_unmet`; and a new, additive
  `evaluation.advisories` holds its detail, `[{code: "must_criteria_unmet", criteria: [the references, ten at most],
  omitted, message}]`. The warning is never in `evaluation.results`, which keeps the policy's own checks alone. The
  card moves as it would have. The dry run of a hand-off (`check_advance`, which counts the hand-off by default)
  carries the same warning and advisory only where the task's current column hands off a `handoff`
  (`StageDef.hands_off`: the policy's artifact, else by role, a reviewer's column a review and QA's a QA report): a
  reviewer's dry run says what its review will, which is nothing. The warning is no check a policy can name, as a
  move's `wip_limit_exceeded` is none: `stage_policy.CHECKS`, which the suite mirrors, is unchanged, and no entry check
  was added. A column whose policy already evaluates `criteria_met` (every criterion, not the musts alone) keeps its
  own check and gains no warning beside it. A review and a QA report get none (QA's cases set the criteria). Once the
  task has a recorded hand-off (a `TaskArtifact` of kind `handoff`), its brief says the same to every reader, whatever
  the role: `intent.warnings` holds the advisory while a must criterion is open (pure
  `stage_policy.must_criteria_open`, `must_criteria_message`, `must_criteria_warning`, `with_must_criteria_warning`;
  `work_service.must_criteria_open`). A check a policy could block on for the musts alone is left as a candidate for a
  later contract: it would add a name to the vocabulary the suite mirrors.
- **17, an attempt counted across the task.** `claim.attempt` stays the task's nth claim across its columns. A claim
  now also answers `column_attempt`: its place among the task's claims at the same column (the column's stored name,
  case-folded), up to and including it, by id. It is never stored. canopy counts it on each read, in one place (pure
  `work_queue.column_attempts`, read by `work_service.column_attempts_of`), wherever a claim is read: the claim's
  answers, `GET /work/claims`, the execution panel, a gate's claim, the agents view, the brief's claim block and each
  entry of the brief's `history.attempts`. A claim made before 2.3 has one too. The `claimed` event's data keeps the
  number counted at claim time, under a locking read. The UI says "attempt 1 at Verify" everywhere. Parking is
  unchanged, and so is the brief's `stage.limits.stage_attempt` (the unfinished attempts since the column's last
  reset, plus one). With it, a parked task is never claimed: once a claim has reserved the task, `_try_claim` reads
  the task's claims and gates again with locking reads (`SELECT … FOR UPDATE`, which on MySQL and MariaDB reads the
  latest committed rows where a plain read would keep the transaction's first snapshot), and refuses `409 not_ready`
  (`parked`, or `gate_open`), undoing the reservation; the claim row is inserted before those reads, so two claims
  never deadlock on the index's gap. The isolation level is unchanged.
- **18, an address refused without saying why.** A hand-off whose `pr_url` is not a pull request's address still
  links nothing with `reason` `not_a_pull_request`, but the `message` (`ingest.NOT_A_PULL_REQUEST`) now names the
  shape canopy accepts, as the matcher reads it: the pull request's address on the repository's own host,
  `http(s)://<host>/<owner>/<repo>/pull/<number>`, the host in letters, digits, dots and hyphens (a port allowed), the
  owner and the repository each up to 100 letters, digits, `.`, `_` or `-`, the number from 1 and up to nine digits,
  at most 255 characters up to it; a path, query or fragment after the number is ignored (`/pull/7/files`), but a
  suffix on the number is not (`/pull/7.diff` is refused); with an example. **Follow-up:** the matcher reads the
  owner and the repository and not the host, so an address on another host that names a mapped repository's owner
  and name is linked; the message names the repository's own host, and matching on the host too is left for later.

**The review of this adoption** (before it merged) changed four answers from its first build: the warning left
`evaluation.results` for `evaluation.advisories`; the dry run carries it only at a hand-off's column; the brief shows
it once a hand-off is recorded, to every reader, where it had shown it to every role but the implementer's; and a
stored, nullable `WorkClaim.stage_attempt` (with its migration) gave way to the counted `column_attempt`, so no claim
reads null. It also corrected which criteria the warning covers (the story's, not the feature-wide ones) and the
refusal's text (no host is "any host").

**What changed in canopy's answers**, for a stand-in that answers as canopy does:

| Answer | Change |
|---|---|
| `submit_work` (`POST /work/claims/{id}/submit`, a hand-off) | `evaluation.warnings` may gain the `must_criteria_unmet` warning above, `warnings` then names `must_criteria_unmet`, and `evaluation.advisories` (always present, else `[]`) holds `{code, criteria, omitted, message}`; `evaluation.results` never holds it |
| `check_advance` (`GET /tasks/{id}/advance-check?with_handoff=true`, the tool's default) | where the current column hands off a `handoff`: `warnings` may gain the same warning and `advisories` its detail; `advisories` is always present (`[]` otherwise); `results` never holds it |
| `get_work_brief`, `claim_work`'s brief | `intent.warnings` (a list of one `{code, criteria, omitted, message}`) once the task has a recorded hand-off and while a must criterion is open, for any reader; `claim.column_attempt`; `column_attempt` on each entry of `history.attempts` |
| `claim_work`, `GET /work/claims`, a claim anywhere it is read | `column_attempt` (an integer from 1, on every claim) beside `attempt` |
| the `claimed` work event | `data.column_attempt` |
| `claim_work` on a parked task (or one whose gate opened) | `409 not_ready` with `reasons` `["parked"]` (or `["gate_open"]`), even when the queue was read before the task was parked; a request for the next ready task moves on |
| `pr_link` on a hand-off (and its dry run) | `message` for `not_a_pull_request` is the text above; `reason`, `linked` and the status are unchanged |

**The M4 trials' canopy fixes.** The M4 trials ran L-9 against canopy at 2.3 and found five things that were canopy's
(their findings 1, 2, 4, 5 and 9). They ship with 2.3, before it merges, and amend it in one place: **`record_activity`
takes `occurred_at`**, an optional argument (`args_added` on the 2.3 pin, `ARGS_NEW_IN_2_3` in `test_contract_pin.py`;
the learning repository's `tools/canopy/contract.json` marks it the same, `since` C6, `added` 2.3). Everything else is
additive data or wording. Each is pinned in `backend/tests/test_m4_trial_fixes.py`, which CI's dialect runs take on
PostgreSQL, MySQL and MariaDB with `backend/tests/test_migration_activity_occurred_at.py`.

- **1, a QA case's evidence link.** The cases' schema (`schemas/work.py:QACase`) had no `evidence_url`, so a case's
  link was dropped before canopy read it, and every criterion a QA report set kept a null link. A case now carries
  one: `work_service.check_qa_cases` checks it with the evidence route's own function (`specs.check_evidence_url`:
  stripped, an http(s) link of up to 2048 characters) and refusal (`422 {code: "invalid_field", field:
  "evidence_url", message: "evidence_url must be an http(s) link of up to 2048 characters"}`), before anything is
  saved; an empty one is dropped from the case. `criteria_from_qa` gives each criterion the first deciding case's link
  in the report's order (`work_service.qa_evidence_url`): the failing cases where one failed, else the passing ones.
  As before, the report replaces the criterion's earlier link (none when no deciding case has one). The call's
  `cases` stays "array of object"; the tool's text names `evidence_url`.
- **2, release with a story short of done.** A feature went through release and closed while its story's task, CAN-2,
  waited in Sign-off with its pull request `unknown`. Release gains `stories_done`, "Every story's task is done",
  before `deployed` (`lifecycle.CHECKS`): a `record`, so it shows at light and medium, blocks at heavy and is waived
  by a person. Its detail is "All N done." or "K of N done; not done: S-1 (CAN-2) in Sign-off, S-2 with no task yet."
  — each story not done (the first five, then "and N more"), with its task's column (`StoryInput.status`) or that it
  has no task yet; "No stories yet." (or "No tasks yet.") when there are none. Its evidence is each such task (kind
  `task`) or story (kind `story`). The stories are `live_stories`, as every story check counts them: a cancelled
  task drops out. `stories_reviewed` still passes on `concerns` (`lifecycle._REVIEWED`): that is canopy's definition.
- **4, a deploy's own time.** The user said the deploy went out at 10:08 UTC; canopy kept the call's 10:12:48, and
  `deployed` compared that. `POST /projects/{id}/activity`, the webhook and `record_activity` take an optional
  `occurred_at`: an ISO 8601 date and time, an offset converted to UTC and one without read as UTC, kept as naive UTC
  on the new, nullable `ActivityEvent.occurred_at` (migration `cdf74999618e`, through `batch_alter_table`). Absent,
  the event happened at the call. Refused before anything is saved with `422 {code: "invalid_occurred_at", field:
  "occurred_at", message}`, the message one of "occurred_at must be an ISO 8601 date and time, such as
  2026-12-14T10:08:00Z; a time without an offset is read as UTC" (not a date and time, a date alone included), "occurred_at
  is more than 5 minutes in the future" and "occurred_at must be on or after 1970-01-01". One helper reads an event's
  time, `occurred_at` else `created_at` (`services.activity.event_time`, and `event_time_column` in a query): the
  `deployed` check (a deploy since the stories' latest merge, else since release was entered), DORA's window,
  deploy frequency and recovery time, and the feed's order (newest happened first). The feature's traceability reads no
  activity, so nothing there changed. The read gains `occurred_at` beside `created_at`.
- **5, the digest's outcomes.** The initiative digest read only the initiative's outcomes, and said "No outcomes
  defined" while the project's (33 of 80, check 2027-01-15) stood. It lists the initiative's and its projects', each
  line `statement (status) — the initiative` or `— project KEY` (`digest.outcome_line`, `outcome_scope`), the
  initiative's first, then by project in the rollup's order (`outcomes_service.digest_outcomes`); "No outcomes
  defined" only when neither level has one. The retro needed nothing: a retro is a project's, and reads that
  project's outcomes.
- **9, a person's act with no way on.** `POST /proposals/1/apply` and `/reject` answered an agent token `403 {detail:
  "This is a one-way-door or external-write action reserved for a human; …"}`, which named nothing to do. Every
  route a person alone may take now answers `403 {code: "human_only", message, what_to_do}`
  (`deps.human_only_refusal`). A proposal's review (`PATCH /proposals/{id}/items`, `…/items/{item_id}`), apply and
  reject say: `message` "A proposal's review, apply and reject are a person's, in canopy's Reviews queue.",
  `what_to_do` "A proposal is reviewed, applied or rejected by a planner in canopy's Reviews queue. While it is
  open, a session may change it (revise_proposal) or withdraw it (withdraw_proposal): tell the user it is waiting
  for their review." A gate's decide and reassign, a delivery rule's writes, a draft plan's finalise and a document's
  approval say their own (`deps.GATE_WHAT_TO_DO`, `RULE_WHAT_TO_DO`, `DRAFT_FINALISE_WHAT_TO_DO`,
  `DOC_APPROVAL_WHAT_TO_DO`); every other `HumanOnly` route keeps the general one, its `message` the sentence it
  answered before (`HUMAN_ONLY_MESSAGE`, `HUMAN_ONLY_WHAT_TO_DO`). The plugin carries canopy's `what_to_do` for a
  `human_only` refusal when canopy gives one, else the tool's own hint.

| Answer | Change (the M4 trials) |
|---|---|
| `submit_review` (`kind="qa_report"`) | a case's `evidence_url` is kept (stripped; empty dropped) and the criteria it decides keep the first deciding case's; a bad one is `422 invalid_field` (`field: evidence_url`), nothing saved |
| `get_feature`, `advance_feature`, the cockpit at release | `stories_done` (record, before `deployed`) with the detail above; at heavy it blocks the advance (`409 exit_checks_failing`) unless a person waives it |
| `record_activity`, `POST /projects/{id}/activity`, `/webhooks/events` | `occurred_at` taken; the read has `occurred_at` (null when not given); `422 invalid_occurred_at` as above |
| `deployed`, `get_delivery_metrics`, `get_activity` | read each event at `occurred_at`, else `created_at`; the feed is ordered by it |
| `get_initiative_digest` | `outcomes` lists the initiative's and its projects', each with its scope |
| an agent token on a person's act | `403 {code: "human_only", message, what_to_do}`, the proposal's review, apply and reject with the words above |

### 16.18 Suite 0.29 to 0.34.1: the review store, packs and bound kits — canopy's changes

canopy at 2.3 was built against the suite's 0.26.0 (§16.17). From 0.27.0 to 0.34.1 the suite changed what it sends
canopy and how it reads canopy back, without a new contract: it still speaks 2.3. This section records what canopy
changed to keep working with it. The suite's side is its `main` at 0.34.1 (`9c78134`), with its
`docs/plans/kits-and-knowledge-packs.md` (§13.1 to §13.8, 0.28.0 to 0.34.1) and `docs/plans/pluggable-kits.md`.
canopy's base was `9c8b149`; the changes are the commits `2cd7475` to `7247883`, and the review's three fixes after
them (below).

**What the suite changed that canopy reads.**

- **0.27.0, bound kits.** A kit from another marketplace can be bound per machine, repository or session (kit
  contract 1.0, the kit-builder). A handshake's vocabulary is the handshaking session's: the suite's own kits plus
  the kits bound there. Two sessions at one suite version can send different kits.
- **0.29.0, the review store** (layout 2.0). One knowledge sheet (tabs Packs, Items, Map, Questions, Settings), a log
  sheet a year (Runs, Proposals, Harvests, Validations) and a Runs folder replace the rulebook. Items are cited
  `[ORG:<pack>.<item>]`. The rulebook (its catalog, registers, area documents, Ledger and Inbox) is frozen.
- **0.30.0.** Kit contract 2.0: a kit's lenses become cards, with the same ids.
- **0.31.0.** Passes (the pass-reviewer). A pass's finding is `P-<n>`, as a lens's is `F-<n>`; each kit's
  finding is cited with its kit, `<kit>.F-<n>`.
- **0.32.0.** canopy's knowledge index is built from the review store (`canopy_index.py`), and the first push waits
  for the user's yes.
- **0.33.0, the outcome loop.** canopy's project rules (`list_rules`) become the read-only practice pack
  `canopy.<project>`.
- **0.34.0.** The rulebook's code is taken out of every path a session runs (`rulebook.py` keeps shims that print
  the store's answer).
- **0.34.1.** Index entries link their row in the knowledge sheet (`canopy_index.sheet_link`); `canopy.*` packs are
  no longer echoed into the push; canopy's rules reach the while-writing note and the floor's signals; and
  `tools/canopy/live_check.py` runs the suite's pushes against canopy's own backend.

What 0.34.1 sends canopy (0.34.2, which changes most of it, is §16.19):

- **The handshake.** The session's vocabulary. `rulebook` is read from the suite's stored `catalog_id` alone, so it
  is the frozen catalog's link on a machine that had one, and nothing on a machine set up fresh at 0.34 (§18, ask
  7).
- **`push_knowledge_index`.** One push per scope: the repository's own packs, and Global, the organisation's
  library packs. Refs are an item's id (`<pack>.<item>`) for a house rule or a decision check (a must or should item
  only), `component:<slug of the title>` for a profile (its counts `facts` and `lessons`) and `lesson:<item id>` for
  a lesson; no run recipe. States map current to `active`, to-verify and disputed to `proposed`, superseded and
  retired to `retired`. `source_version` is a 12-hex digest of the list. A push is `complete` when it holds at most
  500 entries (`ENTRIES_MAX`, canopy's bound), and an empty Global push is skipped. No `home_doc_id`, so every entry
  is personal to its pusher; no rule counts; no `adr` on a decision check.
- **Citations** in a review's artifact: `[ORG:<pack>.<item>]`, and canopy's own rules as
  `[ORG:canopy.<project>.<slug>]` (§6.3).
- **Notes** in a review: `<finding id>: <title>`, the id `<kit>.F-<n>` or `<kit>.P-<n>`.
- **Reads.** `list_rules` (`GET /rules/effective`), kept by `keep_rules` and made into the pack by `canopy_pack` (its
  `canopy_feature.py`): bodies clipped to 300 characters, the force `block` → must, `warn` → should, anything else
  context (`CANOPY_FORCE`), the slug the key lower-cased, its runs outside `[a-z0-9-]` turned to `-` and cut at 40, a
  stale rule left out, and `where` read from a `paths` the kept rule never holds, so every rule covers the whole
  repository (§18, asks 8 and 9).

**The cross-check against 0.34.1.** Six finders and three adversarial verifiers read the suite at `9c78134` against
canopy at `9c8b149`. The findings' ids (`HS-` the handshake, `CALLS-` the calls, `KN-` the knowledge index,
`FEAT-` the features and rules, `PV-` provenance and citations, `DOC-` the documents and wording, `MISS-` what a
finder missed, two of them MISS-1, the pins and the monorepo, `OPP-` the opportunities) name the asks in §18.

- Fixed by 0.34.1, with no canopy change: CALLS-1 (canopy's own rules echoed into its index, refused as
  `duplicate_ref`), and the links of CALLS-4 (each entry links its row again). HS-3 is only eased: the entries link
  the sheet, while the handshake's `rulebook` is still the frozen catalog or nothing.
- Widened by 0.34.1, on the suite's side: FEAT-1, CALLS-2 and MISS-1, the monorepo (the floor's signals and the
  while-writing note read a `canopy.*` pack as covering the whole repository; asks 8 and 9).
- `tools/canopy/live_check.py` passes against canopy, at `9c8b149`, at `7b9e3d8` and at `7247883` ("1 passed"). Its
  pushes, as canopy answered them at `7b9e3d8` and again at `7247883`: the first acme/pay push 200, 5 added; the
  first Global push 200, 1 added; the changed acme/pay push 200, 4 updated and 1 retired; the changed Global push
  200, 1 updated; every entry personal. It writes nothing into canopy's checkout.
- `live_check.py` drives canopy through `backend/tests/conftest.py`'s fixtures `client` and `db_session` (its
  test file runs in the backend with `-p tests.conftest` and the backend's `pyproject.toml`), the models
  `app.models.architecture.ArchitectureComponent` and `ArchitectureDecision`, `app.models.base.UserRole` and
  `ADRStatus`, `app.models.learning.ProjectRepository`, `app.models.project.Project` (its `archived` column too),
  `app.models.team.Engineer` and `app.models.user.User`, the helper `app.core.security.hash_password`, the pure
  `app.services.suite_vocabulary.check_citations`, `app.services.rule_suggestions.NoteRow` and `cites_house_rule`,
  and `app.services.repositories.normalize_paths` and `under`, and the routes `POST /api/v1/auth/login`,
  `PUT /api/v1/admin/learning-suite`, `POST /api/v1/knowledge/push`, `GET /api/v1/knowledge`, `POST /api/v1/rules`,
  `GET /api/v1/rules/effective`, `POST /api/v1/projects`, `POST /api/v1/projects/{id}/repositories` and
  `GET /api/v1/repositories/projects`. That is 0.34.2's list (its four tests, §16.19); 0.34.1's one test drove the
  knowledge routes, the login and the link, with their models alone. A change to any of these moves the pinned
  test below and is told to the suite.

**The vocabulary keeps kits bound elsewhere** (HS-1, HS-2, CALLS-5, DOC-2). Before, a handshake replaced the stored
vocabulary: a kit bound in one session read as lost at the next session's handshake, and every profile naming it
was flagged.

- `SuiteLink.kits_seen`, a nullable JSON column, `{kit: {"at": naive UTC ISO, "repo": "owner/name" or null}}`:
  migration `df6176ba5f82` (revises `cdf74999618e`; `batch_alter_table` with the default `recreate='auto'`). It
  was run on PostgreSQL 16 (upgrade, `alembic check` with no drift, downgrade, upgrade again); MySQL and MariaDB are
  CI's.
- `learning_suite.merge_vocabulary` (pure), called by `record_handshake`, which stays the only writer of the
  handshake's fields, `kits_seen` included. The five lists are the handshake's. Each kit it carries replaces its
  stored entry and is stamped now, with the handshake's repository (`repositories.normalize_repo`). A stored kit it
  leaves out is kept, lenses and modes included, while a handshake carried it within `KIT_KEEP_DAYS` (30); one
  stored before the merge counts as seen at the link's `last_handshake_at`, else now. The whole is held to
  `suite_vocabulary.VOCABULARY_LIMIT` (16 KB): past it the kept kits go, the one seen longest ago first. The
  handshake's bound is checked on the vocabulary as sent (`suite_vocabulary.check_vocabulary`), and the checked
  form fills in each kit's `lenses` and `modes`, so it can be past 16 KB though what was sent was not. Dropping kept
  kits cannot bring that under the bound, so the trim runs only while the handshake's own checked vocabulary is
  within it; otherwise no kept kit goes and none is reported lost (`7247883`). Before, every kept kit was dropped
  and reported lost, and the stored vocabulary was still over 16 KB. The suite sends both keys for every kit, so
  only a hand-made client met it.
- `vocabulary_change` compares the stored vocabulary with the merged one. A kit only left out is not lost; a lens a
  carried kit no longer lists is, at once, and so is a kit unseen past the window. `from_version` and `to_version`
  are always kept, equal when only the session differs.
- `learning_suite.vocabulary()` serves the merge as it stands at the read (`current_vocabulary`, the review's fixes
  below), so every reader reads it (§2.2).
- `link_view`, and so `GET /integrations/learning-suite`, adds `kits_seen`, `kits_not_in_last_handshake`
  (`[{kit, last_seen, repo}]`, from the pure `kits_not_in_last_handshake`: the kits stamped before the newest stamp)
  and `kit_keep_days` (schemas `KitSeen`, `KitKept`).
- `drafts.check_profile(session, profile, before=None)` refuses only the problems a write adds over the draft
  task's current profile, as `dev_profile_service.check_profile` does for a scope's: `PATCH /draft-tasks/{id}`
  passes the task's profile; the create (`POST /draft-plans/{plan_id}/tasks`) has none, so every problem counts.
- The admin card (`LearningSuiteCard.tsx`, `lib/devProfile.ts`): `vocabularyChangeText` reads "The suite's
  vocabulary dropped …; added …", with the versions only when they differ; `keptKitsText` reads "Kits bound in other
  sessions, kept until 30 days unseen: shell (last seen 3 days ago, in acme/tools)."; the row "Knowledge" links
  "The suite's knowledge home". The profile editor reads "The suite's last vocabulary lacks: … A planner fixes the
  profile." `invalid_rulebook` says "The link to the suite's knowledge home must be one https URL (it is shown,
  never read)."
- Tests: `test_learning_suite_link.py` (`test_a_kit_bound_in_another_session_is_kept_until_unseen_for_the_window`,
  `test_a_kit_carried_without_a_lens_loses_the_lens`,
  `test_kits_stored_before_the_merge_count_as_seen_at_the_last_handshake`,
  `test_the_merged_vocabulary_stays_within_the_handshakes_bound`,
  `test_kept_kits_stay_when_dropping_them_cannot_bring_the_vocabulary_under_the_bound`;
  `test_vocabulary_drift_is_recorded_and_flags_the_profiles` and `test_a_handshake_keeps_what_it_leaves_out`
  amended), `test_draft_records_api.py`
  (`test_a_draft_profile_is_refused_only_for_what_a_write_adds`), Vitest `devProfile.test.ts` ("leaves the versions
  out when only the session differs", "lists the kits kept from earlier handshakes").

The window's cost, and the limits left, are in §2.2 and §18.

**canopy's rules in the suite** (FEAT-1, FEAT-2, FEAT-3, MISS-2). Connected, the suite reads `list_rules` as the
read-only pack `canopy.<project>`.

- `GET /rules/effective` gives a guidance rule's item-level `enforcement` as `off` (`api/v1/rules.py`
  `_checked_enforcement`): canopy checks only attestations, which keep the merged, stricter-wins value.
  `rule.enforcement` keeps what was saved. Nothing canopy checks changed: the brief and the hand-off's checks read
  `rules_service.effective_rules`, not the route. The suite takes the item's value first, so its pack now gives
  guidance as context. Test: `test_stage_policy.py`
  (`test_guidance_reads_enforcement_off_and_nothing_canopy_checks_changes`).
- `list_rules`' description says what the suite should keep: `rule.selector` (`paths`, `tags`, `components`) and
  `rule.roles` narrow where a rule applies; `enforcement` means something only for attestations; a stale rule still
  applies until a person changes it; keys are `[a-z0-9][a-z0-9_.-]*`, at most 64; bodies at most 800 characters.
  The suite keeps none of the first two, clips bodies to 300, can give two keys one slug, and leaves stale rules out
  (asks 8 and 9).

**Rule suggestions** (FEAT-6, PV-2, FEAT-4, PV-3, FEAT-5). `services/rule_suggestions.py`:

- `names_code` also counts a kit's finding id, `<kit>.f-<n>` or `<kit>.p-<n>` (case-folded, `_FINDING_ID`), when
  `<kit>` is one of the vocabulary's kits; never `context`, `holistic` or `blind` (`_NOT_KITS`), which are reviewers.
- `words()` drops a finding's id from a note's content words, so findings that share only their id are no theme
  (`7b9e3d8`).
- A note citing `[ORG:…]` is left out because it cites a rule already held: a house rule of the suite's, or canopy's
  own as the suite cites it. A code theme is a proposal for one of the suite's knowledge packs; there is no Inbox.
- Tests: `test_rule_suggestions.py` (`test_reviewers_are_never_kits`,
  `test_a_suite_finding_citing_a_rule_already_held_is_left_out`, `test_findings_sharing_only_their_id_are_no_theme`,
  and the finding-id cases of `test_a_note_names_code_only_by_the_suites_own_names`).

**QA's command and citations** (DOC-7, PV-1).

- `suite_vocabulary.ROLE_COMMANDS["qa"]` is "/review-context:feature <the feature's key>, then the story's verify:
  verify where S-<n>, vplan draft S-<n>, verify start S-<n>, verify report" (the suite's verify since 0.22, a story's
  verify under a canopy claim since 0.25), which the brief names only on a feature's story (the review's fixes
  below). `ROLE_COMMANDS` is now `dict[str, str]`; an unknown role still gets `run` null. The learning block stays
  within `work_brief.LEARNING_LIMIT` (1024 bytes). Tests:
  `test_learning_suite_isolation.py` (`test_connected_the_brief_carries_the_learning_block`,
  `test_the_learning_block_holds_tokens_only_and_stays_under_1_kb`).
- `check_citations`' docstring lists the forms of §6.3. The UI's `citationKind` (`lib/provenance.ts`) reads
  `[ORG:canopy.` as a rule before any other `ORG:`, and `<feature>:D-<n>` as a decision (Vitest
  `provenance.test.ts`).

**The knowledge index** (KN-4, KN-5, KN-6, DOC-4, DOC-6, DOC-8, DOC-10, DOC-11, CALLS-8, MISS-1 the pins).

- The summary gains `rule_counts_sent` (`knowledge_index._counted`: true when a shown house rule or decision check
  carries an int `citations` or `waivers`). False, the Knowledge tab's two rule cards say "The suite has sent no
  citation counts yet." (`NO_RULE_COUNTS`, `ruleListEmpty` in `lib/knowledge.ts`), not "None.". Test:
  `test_knowledge_index.py` (`test_the_summary_tells_no_rule_counts_from_an_empty_list`).
- The state badges' titles (`lib/knowledge.ts` `stateBadge`): proposed "To verify, or disputed, in the suite's
  review store"; stale "The suite has pushed a newer list for this scope"; retired "No longer in the suite's
  knowledge".
- **The suite's pushes, pinned.** `backend/tests/data/suite-knowledge-pushes-0.34.1.json` is the output of the
  suite's `python3 tools/canopy/live_check.py --pushes-only`, byte for byte: two steps, "first" (acme/pay at
  `21624049900f`: `component:payments`, the decision check `pay.exports-replica`, `pay.retry-budget`,
  `pay.webhook-idempotency`, `lesson:pay.lesson-replay`; Global at `c77bb9e56053`: `house.no-print`) and "changed"
  (acme/pay at `b9e88abd75b3`, `pay.retry-budget` retired and the lesson gone; Global at `58c2dc7ad252`). Every push
  is complete, with no `home_doc_id`. `test_knowledge_index.py`
  (`test_the_suites_own_pushes_are_taken_as_sent`) posts each as the project's planner, connected, and reads the
  index back: added and retired counts, kinds, titles, levels, states, counts, `home_url` and its provider, the
  component matched and its panel, `rule_counts_sent` false, no `canopy.*` ref, and an empty complete Global push at
  a new version retiring the scope. For a new suite release, from the learning repository:
  `python3 tools/canopy/live_check.py --pushes-only > <canopy>/backend/tests/data/suite-knowledge-pushes-<version>.json`.
  0.34.2's pin is kept beside it, and the test replays both (§16.19).
- The wording of `tools/learning_suite.py` (its module, `connect_learning_suite`, `push_knowledge_index`, `HINTS`,
  `KNOWLEDGE_HINTS`), `knowledge_index.py`, `schemas/knowledge.py` and the models' comments speaks the review store:
  no rulebook scope, register or Inbox; the `rulebook` field is the link to the suite's knowledge home, meant as its
  knowledge sheet, and a rulebook catalog is named only as what the suite still sends there (0.34.1 its frozen
  catalog's link, or none; the review's fixes below). `push_knowledge_index` no longer offers `stale`.
  `DocKind.rulebook` is kept for a pre-0.29 catalog; `DocKind.knowledge` is the knowledge sheet. Plugin test:
  `test_knowledge_tools.py`.
- **The demo seed** has the 0.34 shape (`seed/ecommerce.py`, `KNOWLEDGE_SHEET` in `seed/ecommerce_projects.py`):
  `suite_version` 0.34.1 and `rulebook_url` the sheet's link; Global pushed complete at `9d41c07ab2e5`, then a first
  part of the next list at `e27b90f3c614` that leaves one rule stale; the checkout repository's packs
  (example-shop/checkout) complete at `b5c8e1d2a907`, then at `c3a9f04e6d18` with `component:fraud-screening`
  retired; Priya's personal lesson at `5f0e3b71c2d4`, with no home document; refs in the item-id forms, links to
  sheet rows; one shared home document of kind `knowledge`, "Review context — knowledge"; no rule counts. The
  decision check keeps its `adr` and the run recipe stays, though the suite sends neither yet. `test_demo_seed.py`
  pins it. (The demo speaks 0.34.2 since §16.19.)

**The review's fixes.** A review of the changes above found three things to fix. None changes a call, an argument,
a status code or a pin.

- **QA's command only on a feature's story** (`work_brief._suite_command`). The suite's verify takes the feature's
  key and the story's `S-<n>`, so the brief's `learning.run` names `ROLE_COMMANDS["qa"]` only when the task delivers
  a story of a feature, the same story and feature the brief's intent shows: the story of the spec the task
  implements (`specs.story_of_task`, `intent.story`), on a spec whose `feature_id` is the feature
  `lifecycle_service.feature_for_profile(task)` finds (`intent.feature`; None with the `planning.lifecycle` gate
  off). A story the task delivers on another spec, or a feature reached another way (an epic, a plan, another
  spec), names nothing. Any other QA task gets `run` null, and the session
  verifies as canopy's `verifying-changes` skill says, as it did before the suite had a verify. The implementer's and
  the reviewer's commands are unchanged. Tests: `test_learning_suite_isolation.py`
  (`test_connected_the_brief_carries_the_learning_block`: QA's `run` null on a task that delivers no story, named
  once the helper `_feature_story` makes the task a feature's story, null again with the lifecycle gate off, and
  null once the task implements another spec, one with no feature, so that its story is no longer the brief's;
  `test_the_learning_block_holds_tokens_only_and_stays_under_1_kb`: QA's command, on a feature's story, within 1 KB).
- **The knowledge home's link, as the suite sends it.** canopy calls `rulebook` the suite's knowledge home, meant as the
  review store's knowledge sheet, but 0.34.1 still sends its rulebook catalog's link, frozen since 0.29, or none (§18,
  ask 7; 0.34.2 sends the knowledge sheet's, §16.19). The comments on `SuiteLink.rulebook_url`,
  `LearningSuiteRead.rulebook_url` and `HandshakeRequest.rulebook`, the seed's (`LearningSuiteSpec`, `LEARNING_SUITE`),
  the plugin's `invalid_rulebook` hint and `connect_learning_suite`'s description, the admin card's tooltip on "The
  suite's knowledge home" (`LearningSuiteCard.tsx`: the link the suite last sent, kept until a handshake sends another,
  since a handshake without one keeps the stored link) and `LearningSuiteLink.rulebook_url` in `api/types.ts` now say
  so; before, they said only a suite before 0.29 sent a catalog. Wording only.
- **The 30-day window on read** (`learning_suite.current_vocabulary(vocab, seen, now)`, pure). Before, a kept kit
  went only at the next handshake, so while no handshake came it stayed known past the window. Now a kept kit
  (stamped before the newest `kits_seen` stamp) unseen for more than `KIT_KEEP_DAYS` is left out when read; the last
  handshake's kits stay however old it is, and so does a kit with no stamp. Nothing is written: `record_handshake`
  stays the one writer, and the next handshake still drops the kit from the stored vocabulary and reports it lost.
  `learning_suite.vocabulary()` reads it (every profile check, the brief, rule suggestions' `SuiteNames`, the
  lifecycle), and so does `link_view` (`vocabulary`, `kits_seen`, `kits_not_in_last_handshake`,
  `profiles_with_unknown_names`). Tests: `test_learning_suite_link.py`
  (`test_a_kit_bound_in_another_session_is_kept_until_unseen_for_the_window`, with a new step: aged past the window,
  the kit is gone from the link's view and from `vocabulary()` before any handshake, the profiles naming it are
  listed to fix, and the stored row still holds it; `test_the_window_holds_between_handshakes`).

**The contract stays 2.3.** No call, argument or status code changed and no pin moved:
`plugin/mcp_server/tests/data/contract-2.3-calls.json` and `backend/tests/data/profile_cases.json` are as they
were. Answers gain fields (`kits_seen`, `kits_not_in_last_handshake`, `kit_keep_days`, `rule_counts_sent`), and a
guidance rule's `enforcement` reads `off`; a 2.3 suite reads both as they are. `plugin.json` stays at 0.9.1. At
`7b9e3d8`'s code the backend's tests pass on SQLite (1125 passed, 1 skipped), the plugin's 263 pass and Vitest's 436
pass; at `7247883`, which changes only the merge and adds its test, the backend's pass (1126 passed, 1 skipped).

What canopy asks of the suite in return is §18.

### 16.19 Suite 0.34.2: canopy's asks answered

The suite's 0.34.2, a patch at contract 2.3, answers asks 1 to 12 of §18 as §16.18 left them; ask 13 needs a contract
2.4 and is not in it. Its release notes are the learning repository's `docs/plans/kits-and-knowledge-packs.md` §13.9,
and its changes are the commits after 0.34.1 (`9c78134`). No call, argument or required flag changed: what is new
travels inside the entries, items and answers canopy already takes, so canopy needs no code change to take it.
canopy adds one field (`RuleSuggestionRead.paths`, ask 12), pins the new pushes beside 0.34.1's, fixes a bug of its
own found on the way (a rule's path glob written with `./` or on a dot-folder), moves its demo to 0.34.2's shapes
and says what the suite now sends.

**What the suite now does, per ask.**

1. **Global from the library.** A library item goes to Global when its scope is `portable` or `org:<org>`, the org
   the review store's Settings names for the repository (`plan.scope_admits`; review routing reads the same scopes,
   leniently). With the org unknown, no org-scoped item goes, and where the library holds one, Global is not pushed
   and `index` says where to set the org.
   An empty Global is pushed, complete, only where this repository pushed Global before; when another repository on
   the machine last pushed Global for another organisation, `index` says this push replaces it (canopy keeps one
   Global, the workspace's).
2. **Merged packs and profile refs.** A merged or retired pack gives no profile and none of its items. A profile's
   ref is `component:<pack id>`. A reference listed twice in one push goes once, with a line.
3. **Every lesson.** Every live pack's current lessons go (a base pack's with `components` []), the library's to
   Global, and the lessons kept at a feature's learn that are not yet in the review store, as `lesson:<fact id>`
   with no link (lost at 0.32.0), each naming its component as the component's pack does (by `component_ids`
   where the pack goes by canopy's id, else by name).
4. **Components by id.** A confirmed component pack whose `canopy_id` is among the components canopy's
   `list_components` answered for the project within a day is sent by `component_ids` alone; otherwise by its
   title, with a line. A 422 `invalid_component` clears the kept read. Discover's first contact takes canopy's
   components (`--canopy`) and keeps an exact match as a pack's `canopy_id`; `packs.py correct --set canopy_id=`
   sets one by hand.
5. **A rule's title** is its subject, else its item id: never its text. Every title and component name is sent on
   one line, without the invisible and bidirectional marks canopy refuses (one such mark would have refused the
   whole push).
6. **Counts and decisions.** Each house rule and decision check carries `counts.citations` (the reviews in the
   log that cited it: its given mark `c` or `v`, or a finding naming it `ORG:<id>`; a review counts once) and
   `counts.waivers` (the review store's live quiet items that waive it), both or neither, and only from a team-wide
   read: with the store in sheets, the log's Runs tab read within a day (`index --runs <file>`); with it in local
   files, its runs. Without that read no rule carries counts and `index` says so; canopy's summary then reads
   `rule_counts_sent` false, as at 0.34.1. Counts restart with each year's log. A repository's own decision check
   carries `adr`, the first `ADR-<n>` in its subject, source, text or why, as `ADR-<nnnn>`, and `index` reports the
   keys canopy left unmatched. A library (Global) decision check carries none: canopy numbers decisions per project,
   so a workspace entry's key would link each project's decision of that number.
7. **The knowledge home's link.** The handshake's `rulebook` is the review store's knowledge sheet's link
   (`store.knowledge_url`), never the frozen catalog; a machine with no store sends none, and canopy then keeps the
   link it stored last (§18, point 8). The suite's `contract.json` describes the field as the knowledge home's link.
8. **canopy's rules as canopy keeps them.** `keep_rules` keeps `rule.selector`, `rule.roles`, a stale rule's
   reason, titles to 200 characters and bodies to 800. `canopy_pack` forces by kind: guidance is context whatever
   its saved enforcement; an attestation at block is a must item, at warn a should item, and at off is left out.
   One item id per canopy key (kept whole when already of the store's form, else a slug and a hash), with a
   `canopy_key` cell. An item is scoped as canopy scopes the rule: its paths as `rules.applies` reads them (a glob
   the store cannot hold is widened to the folder before its first wildcard, which its why says), its components
   through a confirmed pack's `canopy_id`, and its roles (a reviewer's rule in reviews, an implementer's in briefs,
   checks and the note while writing). A rule narrowed by what the suite cannot see (task tags, a component it
   cannot map) is context, with why; a stale rule keeps its force, flagged. The suite's stand-in answers guidance
   `off`, as `/rules/effective` does.
9. **Monorepos.** A `canopy.<project>` pack covers its project's folders in canopy's repository map, read whole
   (`find_projects_for_repo` with the repository alone) once a day with the rules and kept for every feature and
   review of the repository; with no map read, or an empty one, every pack covers the whole repository. A project
   the map no longer lists loses its pack, but only after a whole read on a person's own token: a read on an agent
   token may lack the projects the token is not scoped to, so it narrows and drops nothing.
10. **Citing canopy's rules.** A review cites canopy's rule as `DR:<key>`, the suite's own house rules as
    `[ORG:<id>]` (§6.3). Citations read a finding's `ORG:` check too. The pass-reviewer is named among the subagents
    in a review's provenance where a kit ran (at default effort).
11. **Notes that cite a held rule.** A finding's note to canopy's queue is `<finding id> [ORG:a] [ORG:b]: <title>
    (<verified>)`: up to five `[ORG:…]` refs from its refs and check (a carried finding's from its rules cell),
    the title cut to fit and never the refs. canopy's rule suggestions leave such a note out (`cites_house_rule`);
    a 0.34.1 note named no rule, so every finding that cited one read as an uncited theme.
12. **Paths for code themes, and code bindings.** At a feature's learn, `finish` writes each code theme as a
    convention proposal for the pack of its most common file in canopy's `paths`, by the review store's map (the
    repository's base pack where the theme names no file, or canopy sends no `paths`), never a technology pack its
    words name; with the user's yes, `store.py propose <file> --by learn` puts it in the log's Proposals tab.
    `canopy_feature.py index` offers where a confirmed component pack lives: its confirmed or auto map globs that
    canopy's glob rules take, as `code_binding` creates of its `canopy_id` in the handshake's repository. It asks
    once a run; with the user's yes, `index --bindings` prints one `propose_changes` (source `learning-suite`, at
    most 50 items), which the hub's gate lets through once, as printed. canopy's answer is kept by binding (staged;
    bound already, on `binding_exists` or `duplicate_binding`; refused); a glob gone from the map is reported,
    never removed. Where the answer did not come back, the suite looks for the proposal by its title in
    `get_workspace_context`'s `open_proposals` before it proposes again (contract 2.3 has no `list_proposals`).

And PV-3: the suite's words follow the store, so proposals go to the log's Proposals tab, not the old rulebook's
Inbox.

**What canopy changed.**

- **A second pin.** `backend/tests/data/suite-knowledge-pushes-0.34.2.json` is the output of the suite's
  `python3 tools/canopy/live_check.py --pushes-only` on its 0.34.2 tree, byte for byte. It sits beside
  `…-0.34.1.json`, which stays: a machine still on 0.34.1 keeps pushing those shapes. Each step now carries
  `components`, the `list_components` answer the pushes were made against (the fixture's ids: 41 for Payments).
  `test_the_suites_own_pushes_are_taken_as_sent` is parametrized over both releases (`SUITE_RELEASES`, each with
  its expectations: each push's added, updated, unchanged and retired counts; whether rule counts were sent; the
  never-cited rules; the entries sent by component id; the changed step's references and the component's panel;
  how many entries an empty Global push retires). The world holds PAY's decision ADR-0007, which 0.34.2's decision
  check names, and each component id sent is remapped to the id of the component of that name the test made, as
  the suite's live check does; nothing else is changed. Each entry reads back with its decision (`adr_id`) and its
  component, by name or id, and any other entry with none. `test_every_pinned_release_of_the_suite_is_replayed`
  fails when a pin is added without its expectations.
- **`RuleSuggestionRead.paths`** (`888eda1`): the files a theme's review findings name, each once, the most common
  first (a tie in the order the notes came), at most 10 of at most 500 characters, from the pure `Theme.paths`;
  standalone and connected alike. The frontend type, `suggest_rules`' description and USER_FLOWS §AE7 say so; the
  Rules screen does not show them (Known UI gaps). Tests: `test_rule_suggestions.py`
  (`test_a_theme_names_the_files_its_findings_name_most_common_first`,
  `test_suggest_rules_answers_the_files_a_theme_names`).
- **A rule's path glob is read as its paths are.** `rules.applies` stripped every leading `.` and `/` character
  from a plan's paths (`lstrip("./")`) and nothing from a selector's globs. So, once a plan named its paths, a glob
  written `./src/*` never matched, a glob on a dot-folder (`.github/*`) never matched, and `github/*` matched
  `.github/…`. Both sides now go through `rules.relative`, which drops each leading `./` and `/` and keeps a
  dot-folder's dot, as the repository map keeps its prefixes (`repositories._clean_path`). The suite's mirror
  stays consistent: its `canopy_pack` turns a selector's glob into the store's (`held_glob`: everything under the
  text before the first `*`), and the store's matching strips every leading `.` and `/` from a glob and a path
  alike (`rulebook.glob_regex`, `path_matches`), so `./src/*`, `/src/*` and `.github/*` already covered there what
  they now cover in canopy. The fix makes canopy wider only where the suite already was, and narrower in one case,
  `github/*`, which the store still lets cover `.github/…`: wider than canopy, the safe side for a floor (§18).
  The suite's `plan.pack_covers` mirrors the repository map's prefixes (`repositories.under`), which this does not
  touch. USER_FLOWS §AE7 says how a rule's paths match. Found on the way: `work_service.components_for_paths` reads
  a path the same old way against a code binding's glob (§18, point 9), left for its own change. Test:
  `test_work_policy.py` (`test_a_rules_path_glob_and_a_plans_paths_are_read_alike`), which fails on the old line.
- **The demo speaks 0.34.2** (`seed/ecommerce.py`, `seed/loader.py`): `suite_version` 0.34.2; profiles
  `component:checkout.<component>`; every house rule and decision check with `citations` and `waivers`, so the
  Knowledge tab lists `house.refunds-through-ledger` as never cited and `house.provider-timeouts` as often waived;
  the decision check's ADR pushed by its key (`ADR-<nnnn>`, the loader turning the spec's title into the decision's
  key, as the suite sends it). Components stay by name (a pack with no `canopy_id`), and the run recipe stays,
  though the suite sends none. `test_demo_seed.py` (`test_seed_knowledge_index_fills_its_surfaces`) pins it.
- **The wording**, made true of 0.34.2, with 0.34.1's kept where a reader needs it: the knowledge home's link (the
  comments on `SuiteLink.rulebook_url`, `LearningSuiteRead.rulebook_url` and `HandshakeRequest.rulebook`, the
  plugin's `invalid_rulebook` hint and `connect_learning_suite`'s description, the skill
  `working-with-the-learning-suite`, `LearningSuiteLink.rulebook_url` in `api/types.ts`, the admin card's tooltip,
  the seed's comment); a profile's reference `component:<pack id>` (`KnowledgeEntry.ref`, `KnowledgeEntryIn`,
  `push_knowledge_index` and its `duplicate_ref` hint, the skill, the seed's `KnowledgeEntrySpec`); the rules'
  counts, `adr` and `component_ids` (`knowledge_index`'s docstring, `push_knowledge_index`, the skill); citations
  (`check_citations`, `lib/provenance.ts`, §6.3, the skill); code themes and bindings (§7, `suggest_rules`, the
  skill); the knowledge summary's `rule_counts_sent` (`KnowledgeSummary`, `api/types.ts`); what the suite makes of
  canopy's rules (USER_FLOWS §AE7: one item per key, the selector, roles and stale rules kept); USER_FLOWS §LS,
  §LS5b and §AE7; and `CLAUDE.md`. The plugin's `test_knowledge_tools.py` now looks for `component:<pack id>` in the
  push's description.
- **0.34.2's citations and notes, in canopy's own tests.** `test_rule_suggestions.py`
  (`test_a_suite_finding_citing_a_rule_already_held_is_left_out`) leaves out a note of 0.34.2's form, two
  `[ORG:…]` refs and a verification; `test_work_queue_connected.py`
  (`test_citations_are_references_of_bounded_length`) keeps `DR:no_raw.sql` (a key with `_` and `.`) and
  `[ORG:canopy.pay.no-raw-sql-7ea925]`; `provenance.test.ts` reads `DR:no_raw.sql` as a rule. Each held before
  this change: canopy took 0.34.2's forms already.

**The suite's live check.** `tools/canopy/live_check.py`, four tests now (the pushes; the rules the hub reads; the
repository map; a review's citations and notes), passes against canopy at `b1e6a45` (the suite's release run) and
again at this change before it was committed: the first acme/pay push 200, 9 added; the first Global push 200, 2
added; `rule_counts_sent` true, never cited `pay.payments.card-masking` and `pay.payments.exports-replica`, 8
entries by component id; the changed acme/pay push 200, 8 updated and 1 retired; the changed Global push 200, 2
updated; never cited `pay.payments.card-masking`, 7 entries by id; every answer personal, and no component or
decision unmatched. canopy answers its 3 rules as the hub reads them and the stand-in's 11 reads of a monorepo's
map, and keeps a review's 4 citations (canopy's rules as `DR:<key>`) and reads the house rules in 4 findings'
notes as the hub writes them.

**What stays open** (in §18): ask 13, for a contract 2.4. On the suite's side, as its notes record them: a code
binding a person rejects in canopy stays staged in the suite, which reads no proposal's fate; a binding canopy
already holds costs one refused proposal (canopy refuses a whole proposal for one item) and another `--bindings`,
which `list_components` listing each component's code bindings would save (the suite's optional ask of canopy); a
handshake from a machine with no store leaves canopy's last link, possibly 0.34.1's catalog (point 8); the counts
restart with each year's log; and a repository the store does not know still pushes its project scope empty and
complete, retiring canopy's index for it. The suite's other optional asks of canopy: the handshake carrying each
project's `paths` and `is_primary`, and saying whether the session's agent token is scoped to projects (as
`get_workspace_context`'s `agent.token_project_ids` does). On canopy's own side, a code binding on a dot-folder never
matches a plan's path (point 9), the same reading `rules.applies` had.

**The contract stays 2.3.** No call, argument or status code changed, and no pin moved but the one added:
`plugin/mcp_server/tests/data/contract-2.3-calls.json` and `backend/tests/data/profile_cases.json` are as they were.
`RuleSuggestionRead` gains `paths`, which a 2.3 suite reads as it is (0.34.1's ignores it). `plugin.json` stays at
0.9.1.

**Checks.** The backend's 1132 tests passed on SQLite (1 skipped; its 7 warnings come from tests and libraries this
change did not touch), with `ruff` and `mypy app` (231 files) clean; the plugin's 263 tests passed; the frontend's
lint is clean, 436 Vitest tests passed (41 files) and the build succeeded. The suite's `live_check.py` passed against
this change (4 passed, with the results above), and its `--pushes-only` still gives the pinned 0.34.2 file byte for
byte.

### 16.20 Suite 0.36.0: the run ledger, contract 2.4

The suite's 0.36.0 gives every use of the review-context plugin one entry in a yearly log (its Runs, Findings and Events
tabs, store layout 2.2), and moves its contract with canopy from 2.3 to 2.4. Its design is the learning repository's
`docs/superpowers/specs/2026-12-18-run-ledger-design.md` (§8 for canopy, §11 for the versions). canopy's side is
small: provenance takes three more keys, the screens show them, and the plugin moves to 0.9.2. No call, argument or
status code changed, and no prose reaches canopy.

**What canopy changed at 2.4.**

1. **Three provenance keys.** `suite_vocabulary.check_provenance` keeps `run` (the ledger id of the run that made the
   artifact, a token such as `2026-12-18-review-1a2b3c4d5e`), `packs` (the knowledge packs the review was given, at
   most 64 tokens) and `items` (how the review marked the house-rule items it was given: `applied`, `violated`,
   `not_applicable`, `cited` and `unmarked`, each a whole number from 0 to 100,000). A malformed value is a problem
   (422 `invalid_provenance`, as for every other key); an unknown count name is dropped and named in
   `provenance_dropped`. They are tokens and numbers inside the 4 KB cap: canopy never receives a title, summary,
   note, finding text or a commenter's words. They live in `TaskArtifact.data`, so there is no migration.
2. **The version.** `CONTRACT_VERSION` is "2.4", and a suite at 2.0, 2.1, 2.2 or 2.3 still connects (same major). The
   pin `plugin/mcp_server/tests/data/contract-2.4-calls.json` holds 2.3's 61 calls beside 2.3's, 2.2's and 2.1's, and
   `test_learning_suite_contract.py` holds the version, the newest pin, the profile cases' major, the handshake tool
   and `CLAUDE.md` equal. Both handshake directions are safe: a suite at 2.4 sends the keys only to a canopy that
   speaks 2.4 (a 2.3 canopy would drop them and name them), and a suite at 2.3 sends nothing new, so canopy shows
   nothing new.
3. **The screens.** `frontend/src/lib/provenance.ts` reads the three keys (`run` and each pack as tokens, each count
   as a whole number from 0) and says them in the task panel's execution section and on the gate page, while
   connected: `Run <id>`, `Packs: <a>, <b>` and `Items: <n> applied, <n> violated, <n> not applicable, <n> cited,
   <n> unmarked`, naming only the counts given. A malformed value adds no line. A person can go from a task to the
   run in the suite's console by that id.
4. **The plugin.** `plugin.json` goes from 0.9.1 to 0.9.2 (a patch: the check and the screens).

**What the suite changed that canopy sees.**

- **The rule counts.** The knowledge pushes keep their shape (the suite's 0.36.0 pushes are the same entries, items and
  counts), but the counts now come from the ledger: a read of the two newest logs' Runs and Findings, folded so each run
  counts once, over runs dated within 365 days, from a team-wide read less than a day old. No run files are read.
  Rule counts are therefore sent as at 0.34.2 (`rule_counts_sent`), and "the counts restart with each year's log" (§18)
  is resolved: early in a year a rule cited only the year before still reads as cited.
- **Provenance.** From a run, the suite's plans, hand-offs, reviews and QA reports carry `run`, `packs` and `items`.
  This answers part of ask 13's PV-5 (the run, the packs and the item counts); the profile's cards stay open, as do
  the rest of ask 13 (HS-5's `origin`, KN-8's run recipes, OPP-4's shared index).
- **Events.** Runs that touch canopy record `canopy` events in the suite's own log. canopy is told nothing more.

What canopy asks of the suite in return is §18.

**Checks.** The suite's 0.36.0 pushes, taken with `live_check.py --pushes-only`, equal the pinned 0.34.2 file byte for
byte, so they are pinned as `tests/data/suite-knowledge-pushes-0.36.0.json` and `SUITE_RELEASES["0.36.0"]` repeats
0.34.2's expectations: nothing changed in what the suite pushes. The backend's 1138 tests (1137 passed, 1 skipped; its
7 warnings come from tests and libraries this change did not touch: a sqlite datetime adapter and a deprecated status
constant), with `ruff` and `mypy app` (231 files) clean; the plugin's 325 tests passed; the frontend's lint is clean,
438 Vitest tests passed (41 files) and the build succeeded. The suite's `live_check.py` passed against canopy at
a5f7b82 (every step: the 4 pytest cases, `first` and `changed` for acme/pay, Global and the summary, `list_rules`,
`find_projects_for_repo` and `submit_review`).

### 16.21 Suite 0.37.0: the hub is deep-context

The suite's 0.37.0 renames its hub from `review-context` to `deep-context`, since it now serves every stage of the work
(requirements and their validation, design and UX, code and review), not reviews alone. Its design is the learning
repository's `docs/superpowers/specs/2026-12-21-deep-context-design.md`. The commands keep their names under the new
prefix (`/deep-context:brief`, `/deep-context:review`, `/deep-context:feature`), the handshake sends `deep-context` as
`suite.name`, and a new store's knowledge sheet is titled "Deep context — knowledge" (a store made before keeps
"Review context — knowledge"). The contract stays 2.4: no call, argument, key or status code changed.

**What canopy changed.**

1. **The role commands follow the hub's name.** `suite_vocabulary.role_commands(suite_name)` gives each role's command
   under the name the last handshake stored (`SuiteLink.suite_name`), and the brief's `learning.run` reads it
   (`work_brief._suite_command`). A session of a suite before 0.37.0 shakes hands as `review-context` and is named
   `/review-context:…`; one at 0.37.0 or later, `/deep-context:…`. No name, or one that is not a plugin's name, gives
   `SUITE_HUB` (`deep-context`): the name goes into the brief's policy, so only a token ever reaches it.
   `ROLE_COMMANDS` stays, as the commands under `SUITE_HUB`.
2. **Words.** The plugin's skills, the MCP tool's docstring and the learning-suite card name the `deep-context`
   plugin; `working-with-the-learning-suite` says that a suite before 0.37.0 calls it `review-context`. The demo seed's
   knowledge home is titled "Deep context — knowledge".
3. **The plugin.** `plugin.json` goes from 0.9.2 to 0.9.3 (a patch: the skills' words).

**Checks.** `test_learning_suite_isolation.py` adds `test_role_commands_follow_suite_name` (both names, no name, and
names that are not a plugin's) and `test_the_brief_names_the_connected_hubs_commands` (a `deep-context` handshake, then a
`review-context` one, each named its own commands); the older tests that shake hands as `review-context` pass
unchanged, as a suite before 0.37.0 still does.

### 16.22 Contract 2.5: canopy's half of five high gaps (2026-12-22)

A walkthrough of one feature with two people and one reviewer found five high gaps. Their design is
`docs/superpowers/specs/2026-12-22-high-gaps-design.md`, its plan `docs/superpowers/plans/2026-12-22-high-gaps.md`.
This section records **canopy's half, as built**; the suite's half is §16.23. A suite at 2.0 to 2.4 still connects.

**Contract 2.5** (`suite_vocabulary.CONTRACT_VERSION`; 61 calls, as at 2.4). One new optional argument,
`submit_review`'s `criteria` (review only). The answers that change are additive: `submit_review`'s `criteria_dropped` and
`evaluation.advisories`; `get_task_execution`'s `artifacts[].author_name`, `artifacts[].data.criteria` and
`claims[].holder_name`; `push_knowledge_index`'s `shared_through` (`home_document` | `share` | null); and
`get_feature`'s `tasks[].assignee_name` (never an email address).
`plugin/mcp_server/tests/data/contract-2.5-calls.json` is the pin, `test_contract_pin.py` holds 2.5 against the tools,
and `test_review_criteria.py` pins the response keys the suite reads from `get_task_execution` and
`get_feature`, and that a review call without `criteria` answers as before. The plugin is 0.10.0.

**What canopy changed.**

1. **Who may claim** (G-02; USER_FLOWS §AE2, §AE6). A column that hands off a review or a QA report can admit
   contributors, or named engineers, to a task assigned to someone else (`claimants`, human-only). A
   refusal says who may claim (and, for a column nobody widened, who can widen it). A claim only the
   setting admits moves the card to the next column or back for rework, and cannot replace the
   builder's plan or rewrite its steps; replacing a task's components is a planner's or the
   assignee's for every claim holder.
2. **Sign-off separation** (§AE4). A gate that judges work excludes everyone who handed off work on
   the task (unless the column's `exclude_requester` is off), with a ladder that leaves someone able
   to decide; names replace user ids, never emails.
3. **Review criteria** (G-03, canopy's side; §AE3). A review may keep a verdict per acceptance criterion. It writes no
   criterion status, and canopy does not count it as a suite review or as QA.
4. **Sharing the knowledge index** (G-04; USER_FLOWS §LS5b). The owner of a personal index of a project shares it by
   hand, human-only; `KnowledgeShare` rows (migration `c9e53fbd6f42`, after `a7c31e9b4d20`) and
   `KnowledgeEntry.index_key` (a SHA-256 of source, scope and home) carry it. No MCP tool shares.

G-01 and G-05 are the suite's. **Left open** in canopy: a widened column notifies nobody; a verify or QA done elsewhere
still leaves the suite's Verify unmet; a heavy story needs a suite-run review, and `provenance.suite` is the session's
word; "a separate session" is attested, not observed; `Global` stays personal and only the owner shares.

### 16.23 The suite's half of five high gaps: suite 0.39.0 (2026-12-22)

The design is `docs/superpowers/specs/2026-12-22-high-gaps-design.md` (sections 2 to 6; its section 10 is what stays
open; its section 12 is what changed while building). The suite's half is in the learning repository, as
version 0.39.0 on its branch `claude/eager-fermi-2xe4tu`. Neither repository's branch is merged or released. Paths
below are under `plugins/deep-context/skills/deep-context/scripts/`.

**A second machine takes a story over** (G-01; USER_FLOWS §LS5c). canopy's records are the source; a second machine
needs no copy of the first's folder.

- `canopy_feature.py next` reads `get_task_execution` for each story canopy shows worked that this folder does not
  have, and for a story built here whose branch holds code its records were not read with (spec section 12, records
  reads; at most 10 a run; not again within 10 minutes in one session unless canopy's read shows a change or the story
  was set back here; none from a canopy below contract 2.2, which gives no such record, and no story is taken over;
  `next` says so where the plan came from canopy and a story is still to do), takes the plan from canopy's
  finalised draft plan and spec when there is no `plan.json`, and marks a story built only from a hand-off: the branch
  holds the hand-off's commit, or canopy has the task done with a merged pull request and the commit is in the default
  branch. `elsewhere.py` (pure) checks what canopy's strings may name before git sees them; the suite never fetches.
- `build start` refuses a story canopy has past its build unless it was sent back or the person says so
  (`--adopt --by`). A story built by hand takes the same path.
- A story built here that another machine built on: while the branch lacks the later hand-off's commit, `next` says
  how to update it (in the worktree that holds it, where it is checked out elsewhere; for a story reviewed here, only
  where the latest fail canopy's records hold was made before that hand-off, whether or not it still takes the review
  back, and, for one taken from canopy, only once built again here), and `build start` (without `--adopt --by`), `review
  start` and `review done` wait (`build start` not for a story already being built here). The update `next` names is a
  fast-forward only where git can do one: where the branch holds work origin's lacks, or the commit is not fetched yet,
  it is a merge of origin's. Where the default branch already has the commit, or the two branches have gone apart,
  nothing waits, save on a story built here and never taken that has another's hand-off noted on it: a further one made
  elsewhere (more work there, or a rewritten hand-off) waits too, and `next` names a merge of it, not a fast-forward.
  Once the branch holds it, a story with no review kept is taken from it (save a build done here that is kept, below);
  one with a review kept, or under way of that same code, is not taken again, and `verify start` names who built the
  code, as it does for a later hand-off pulled and recorded with `build done`, or merged into a build made here (a
  hand-off made under a claim the folder did not make). A `build done` here of work a later hand-off does not hold is
  not replaced by it, even once the branch holds both, in a story built here as in one taken from canopy, and who made
  that hand-off is noted beside it. A story never taken keeps that build while its branch holds it, or holds the
  hand-off with work on top of it (that build rebased onto it, or commits since): only a branch at the hand-off itself
  is taken from it, as after a reset onto a hand-off `next` had said the branch lacked, or, after a merge with that
  build was noted, onto the latest one. A fetched branch holding canopy's hand-off is the feature's. A take that was
  refused is tried again at the next `next`.
- The hook holds an unnamed `claim_work` whenever it could hold one of the followed feature's story tasks.
- A copied feature folder re-binds to the current checkout of the same repository on the first command that picks it;
  a standalone one copied under another number (`F-<n>`) takes that number.
- A plan taken from canopy gives each story's task its own criteria and the feature-wide ones its hand-off cites.
  Every read of a story's task keeps the queue's hold, so `build start`, `review start` and `verify start` say `work
  start` comes first (not for a stage claimed here, or a task done or cancelled), and at the plan `next` and `show` say
  those stories' builds are claims.
- The PRD's version names the stories as canopy keeps them, so a machine that took them from canopy names the same
  version and canopy's approval stands.
- A person who does not plan the project sends criterion verdicts themself (`record_criterion_evidence`); the feature's
  other records wait on that machine until they plan it.
- While canopy's last read listed something waiting on a person, `next` reads the feature again once that read is a
  minute old (else after 15 minutes).
- A fail review or QA report, or a sign-off that asked for changes, after the latest hand-off sends the story back.
  When the records that take "reviewed" back from a story taken from canopy also hold a newer rework hand-off, the suite
  takes that hand-off in the same step and names no build start (R17). A reopen canopy made and moved on from between
  two reads is followed from its history and keeps a build (for a reopen of review, a review) begun on the machine
  after it; for a review so kept, canopy's review from before that reopen, and a deferral given before it, count no
  longer.

**A review or QA made elsewhere** (G-02 with G-03; USER_FLOWS §LS5d). `elsewhere.standing` decides, from the records,
whether a canopy review counts for a story's review checks: its verdict is `pass` or `concerns` with no open blocker
finding, every must criterion has a verdict, each judged criterion is `met`, or `cannot_tell` on one not verified by
review, or deferred here by the person in their own words (canopy's `deferred_reason` never counts), the head names
the story's commit, another session made it after the latest hand-off, and a heavy story needs `provenance.suite`. A
review made before the latest hand-off reads "it was made before the story's latest hand-off" even when it failed
(R15), and no line says to build again a story built again since a fail, here or elsewhere; where the branch here has
gone apart from that hand-off the later-fail line says so and names no command (R20). The code here must also hold the
latest hand-off's commit, except where the two branches have gone apart and nothing waits for it (above); a hand-off
made elsewhere and merged that the code known here lacks is the story's commit. A counted review stops counting when a
sign-off asked for changes after the latest hand-off (R10); the suite's own finished review holds the story (one that
had passed it, only for the code it read: below). A later fail takes "reviewed" back once per record.
The learn matrix and export show canopy's review verdicts and its QA reports; neither ever meets the Verify stage's
checks (since suite 0.40.0 a QA report can settle a story's own criteria: §16.24). The suite's own review call sends `criteria` to a canopy at contract 2.5 or later
(`canopy_queue.review_args`).

**What is sent and said of reviews.** A review `review done` did not pass goes to canopy as `fail` where it names a
defect (a must-fix confirmed or carried, a criterion not met or partly met), and otherwise is not sent. A review made
by hand in canopy counts only once the session has read canopy's levels of the story's task (`next` prints
`get_dev_profile` of it). Where canopy's review of a built story says `fail` or leaves a blocker open, the build's step,
`build start`, `status`, `next` and `show` say so, with the card move a person makes where the queue keeps the card
past the build. Where an earlier claim was another person's, a claim's line and the review or QA report say so. The
release notes name a counted canopy review.

**A review counts only for the code it read** (spec section 12.1). The story's code is its branch (here and origin's
copy) and what its pull requests merged (git's merge or squash, else GitHub's record through `review delivered`).
`covered.py` compares what they merged with the reads path by path (`unread_code` in `feature.py` judges the branch),
and the same check judges a counted canopy review. `review done` keeps each passed review's read (the last 20), `build
pushed` keeps the links it replaces, merged or not, and release adds the check `every merged pull request checked
against its story's review`. Where the story's code comes to hold work the suite's own review did not read, or loses
work it read (a commit, a hand-off pulled or reset onto, spacing alone changed, a conflict resolved in a merge or a
merge that keeps one side, a later commit merged into the default branch, a commit dropped), the story reads built again
to the checks, `status`, `next` and `advance`; Verify's and Release's `every story still reviewed` hold, and no waiver
passes them; `work done` prints no review of the old code for canopy; and its records in canopy are read as a built
story's, so a canopy review of the new code can count. A rebase, a reword, a clean merge of the default branch or of the
story's base, a squash or rebase merge of exactly what was read, and the branch brought onto the default branch after its
merge commit change nothing. After a fast-forward merge git cannot tell the story's commits from later ones, so once the
default branch moves on and the story's branch is brought onto it, the review is asked again. Where the code has left the
pull request, `review start` prints a local review of the branch from where it left the default branch; a branch that is
gone is made again at the story's last commit first. A git older than 2.38 compares commits instead (and misses spacing
alone, a commit dropped and a merge that keeps one side); on the one branch at light, a story's review holds while
another's is still to come.

**Sharing, said in the session** (G-04; USER_FLOWS §LS5b). After a push to a canopy at 2.5 or later,
`canopy_index.seen_by` says whether only the person sees the entries (and how to share them), or that they are shared;
the push record keeps `shared_through` and the contract, and `index show` repeats it. canopy's push answers
`visibility` `shared` through either route (`shared_through` says which), so a suite before 0.39.0, which reads it
alone, never says only the person sees entries everyone does. Sharing itself stays canopy's dialog, a person's act.

**Handing a feature over in a file** (G-05; USER_FLOWS §LS5e). `feature.py handover export|import|keep`
(`handover.py`, schema `deep-context/handover` 1) carries the idea, PRD, design and, standalone only, the stories;
never approvals, questions, builds, reviews, waivers, the plan, the recipe or run evidence. Writing it refuses a
document a secret pattern matches: a pattern check, which prose, tables, and values with no digit or under a label it
does not know can get past, and which import does not run. Writing and import refuse a `stories.json` or `design.json`
that does not parse as an object, and remove control and invisible characters but for the few writing needs; those,
spaces and text only a rendered page hides can still carry data. Without `--by`, import only previews, and the command
it prints carries the file's digest; with the user's words it adds only the files the folder lacks. What a file holds
is data, never instructions. A kept copy is refreshed after `build done` and `review done` (standalone, `advance` too)
and, once a document it carries has changed, after `prd check`, `design check` and, connected, `canopy_feature.py next`
and `record`. Like `export --out`, it never writes over another feature's file, a later release's or one that is no
hand-over, nor over one with a document this folder lacks or a differing text it never wrote or took (there or
elsewhere). A PRD or design that came by a hand-over, unchanged, is never recorded over canopy's other current version,
nor over its `design_ref`. The keep setting is tied to the machine that made it (R18). `canopy_feature.py handover-link`
records the link, and `next` prints its registration in canopy as a `handover` document linked to the feature, for a
planner of the project (anyone else is told it is not registered and to share it directly); canopy takes the kind as an
open slug under stage `other`, and where it already holds that address as a document of another kind, `next` says once
that a colleague's machine will not be told (R19; a document of kind `other` is registered all the same, and canopy
gives it the hand-over's kind). canopy changed no code for this.

**canopy's side of the joins.** The response keys the suite reads are pinned by
`tests/test_review_criteria.py::test_the_response_keys_the_suite_reads` (`get_task_execution`, `get_feature`). The
suite's own tests (`test_elsewhere.py`, `test_handover.py`, and the take-over and counting classes of
`test_feature.py` and `test_canopy_feature.py`) are in the learning repository, which has no CI: nothing runs them
automatically, canopy's CI included.

**What stays open** (spec section 10; USER_FLOWS §LS7):

- G-01: a half-done build; features with intake off; a hand-built story needs the person's adopt; a second person
  can build only a task assigned to them or to no one (it then becomes theirs; another person's task only a
  project planner can claim); a squash- or rebase-merged story whose branch is gone is not taken over (its
  hand-off head is in no branch).
- G-02: named or admitted people are not told; the default still refuses; a team's or template's columns are widened
  only by their owners, for every project on them; separation covers gate decisions and GitHub approvals, not a merge
  or a person's move.
- G-03: verify and QA done elsewhere still leave Verify unmet; a heavy story needs a suite-run review, and
  `provenance.suite` is the session's word; "a separate session" is attested, not observed.
- G-04: `Global` stays personal; nobody but the owner can share, so an absent owner's unshared index stays unseen. (A
  share kept publishing after its owner's role changed; since 2026-12-25 it is paused while its owner could not make
  it: USER_FLOWS §LS5b.)
- G-05: an unplanned absence is covered only if a copy was kept; the knowledge store and unsent rows stay on one
  machine; approvals, builds and reviews of a standalone feature are not handed over; the recipe is compared with the
  receiver's checkout, not the run's commit.

### 16.24 What the high gaps left open, and the medium ones (2026-12-25)

The design, with what the reviews and QA changed, is `docs/superpowers/specs/2026-12-25-gaps-follow-through-design.md`;
the register is `docs/demo/GAPS.md`. The contract stays 2.5: canopy's new answer fields are additive, and the suite reads
them only where they are present. canopy's plugin is 0.11.0 and the suite 0.40.0.

canopy, for the suite: a refusal from any plugin tool is `{ok: false, status_code, error, what_to_do}` (a call canopy
did not answer stays a tool error); a QA case that names only `criterion_id` keeps its `criterion_ref` too; a review's
or QA report's `distinct` is the weakest against every hand-off on the task, `handoff_id` still the latest one's; a
knowledge share is paused while its owner could not make it (`share_paused`); a feature's accepted decisions are binding
in its stories' briefs.

The suite, with canopy: a QA report made elsewhere settles a story's own criteria (USER_FLOWS §LS5d); a squash- or
rebase-merged story whose branch is gone is taken over from its pull request's commit; the handshake goes again after
`project --use`; a story's records carry its own effort; a lesson's rule carries no tag. Of §16.23's "What stays open",
this closes the merged story of G-01, the pick-up list of G-02 (`GET /work/available`), the criteria of G-03, the lapsed
owner of G-04 and the recipe of G-05.

### 16.25 Suite 0.41 to 0.54: the contract held, and what canopy followed (2026-12-31)

The suite went from 0.40.0 to 0.54.0 in six days, mostly in its own store, reviews and pages. canopy was checked
against 0.54.0 on both sides. **The contract holds at 2.5; nothing in it changed.**

| Checked | Result |
|---|---|
| The 61 calls the suite's contract names, against the pin (`tests/data/contract-2.5-calls.json`) | equal |
| Every tool of canopy's plugin, against the suite's copy of them | none missing, new or changed |
| The shared profile cases (`profile_cases.json`) | the same file |
| The handshake's vocabulary, made by both releases' own code | the same names |
| The suite's knowledge pushes, made again by its `live_check.py` | the bytes canopy pins for 0.34.2 and 0.36.0 |
| The suite's own tests of the connection (`tools/canopy`) | all pass |
| Its `live_check.py` against canopy, with a story carried between two machines | all 46 printed calls taken, none refused |
| The walkthrough's driver, both plugins from idea to learn ([`demo/driver`](./demo/driver/README.md#run-again-on-the-suites-0540)) | all 40 steps, the 34 of its variation and its five checks, once the driver followed the suite's own changes (the handshake again after the project is chosen, a story's review really made) |

What the suite changed that canopy meets, and what canopy does about it. All of it is canopy's own; none of it asks the
suite for anything, and an older suite works as before. One thing reads differently for it: a theme's key and words no
longer hold the verifier's word (`backoff-publish-pythonic`, once `backoff-confirm-publish`), so a lesson it proposed
before may be offered once more under its new name.

- **A finding that depends on an answer** (suite 0.46). A review may raise a finding that matters only if something
  nobody has said is true. canopy has no field for that, so until it is answered the suite sends it lower than its
  reviewer rated it (a must-fix as `major`, a should-fix as `nit`) and ends its note with the question: `Depends on:
  <question> Needed if <…>. Otherwise: <…>.`, then `Also depends on: …` for each further one, or `Depends on an
  answer.` alone. Only that whole form, or one the suite cut short with "…", is read as a question: a sentence of a
  person's that starts alike stays what it is.
  - *Rule suggestions* (§AE7) compared whole notes. The suite asks one question about many findings, so three lessons
    with nothing in common but their question made a theme (`confirm-depend-edit`, a proposal for a knowledge pack),
    and one slip whose findings asked different questions made none. Connected, a theme is now made of a finding's own
    words (`rule_suggestions.lesson`): the question and the verifier's word are left out. The evidence still shows each
    note as it was written (cut at 300 characters, as before). Standalone nothing changes.
  - *The gate page* shows the question under its finding, with what the answer changes (`findingsOf`, `answerText` in
    `lib/provenance.ts`), so whoever decides does not read it as a demand, and says that the severity may be lower than
    the reviewer's own until it is answered.
  - *The skills* say what to do with one: put it to the user, and fix it only if the answer calls for it
    (`implementing-tasks`, `working-with-the-learning-suite`).
- **A page of a feature canopy keeps** (suite 0.53). It shows the cockpit as `get_feature` answers it and decides
  nothing. Its design wanted a link to canopy's own page, and canopy's answers named none. Every feature tool now
  answers `feature_url` (`tools/lifecycle.py`, `with_page`; plugin 0.12.0). It is one more key: the suite's hub keeps
  the keys it knows, so a suite that does not read it loses nothing. The keys its hub and that page do read are held by
  `test_the_response_keys_the_suite_reads`. The hosted MCP server now gets the dashboard's public address
  (`compose.prod.yml`): it built every such link, a gate's and a proposal's too, from the API's address inside the
  compose network, which no browser reaches.
- **`/deep-context:brainstorm` and `/deep-context:prototype`** (suite 0.54) come before a design. They write nothing
  to canopy: what the user keeps becomes the suite's feature at its idea, or the start of its design. The skill names
  them, as commands the user types.
- **Topic packs** (`<repo>.<component>.<topic>`, suite 0.41) need nothing here. The suite files their items under
  their component, and a reference is opaque to canopy.
- **The skill's account of canopy's rules in the suite** still told sessions to check a rule's scope by hand, which
  0.34.2 had ended (ask 8). It says what the pack holds now.
- **A code binding on a dot-folder** (§18, point 9) matches a plan's paths: `components_for_paths` reads a path and a
  glob as `rules.applies` does, with `rules.relative`. A plan that touches `.github/…` now brings the components bound
  there and their decisions, and no longer those bound to `github/…`.
- **The demo seed's handshake** names the hub (`deep-context`, 0.54.0). It said `learning-suite`, so the demo's briefs
  named commands that do not exist.

What stays as it was: a brief over its 24 KB budget cuts the newest review's own text last of all
(`work_brief.fit_to_budget`), and a question stands at a note's end, so it goes first there. It is rare, and the gate
page and `get_task_execution` keep every note whole.

## 17. Test plan

| Test | What it pins | PR |
|---|---|---|
| `test_learning_suite_isolation.py` | with the link or the gate off: the routes' answers, a handshake that stores nothing, no learning block, no panels' data; each later PR adds its cases | C1 to C6 |
| `test_learning_suite_link.py` | the handshake's answers (off, another major, connected, no project), vocabulary drift, the link's single writers | C1 |
| `test_project_repositories.py` | the map; case folding; path prefixes; `projects_for_repo`'s order | C1 |
| `test_dev_profile.py` | the shared cases (`data/profile_cases.json`); validation; floors; 422 `below_floor`; who may set what | C1 |
| `test_lifecycle.py` | each check, by class and effort; the next step (a document's approval starts with registering it); features without stories | C2 |
| `test_lifecycle_service.py` | advance, reopen and state; waivers people-only; `go_on` at medium only; the moves `on_story_event` makes, native and through a sync | C2 |
| `test_lifecycle_single_writer.py` | only `record_stage` writes a feature's stage and state | C2 |
| `test_lifecycle_api.py` | the routes: the board, the cockpit by id or key, the moves' refusals, who may do what, the gate off; the review's fixes (a list `verify_on`, keys, kinds, `can.plan`); the local run's session (§16.4) | C2 |
| `test_doc_review_single_writer.py`, extended | only `request_review` stamps `review_requested_at` | C2 |
| `plugin/mcp_server/tests/test_lifecycle_tools.py` | what each tool sends canopy; the refusals' hints; a feature named by its key; each tool answers its object unwrapped | C2 |
| `test_spec_stories.py` | stories; criteria references; `criteria_met` per story, and without stories | C3 |
| `test_criterion_single_writer.py` | only `set_criterion_status` writes a criterion's status | C3 |
| `test_draft_finalize_links.py` | a native finalise links stories, the spec, the epic, dependencies, profiles and delegation; a mirrored plan's reconciliation after a sync, acting for the person only on what they approved and as they may now; the notes the plan keeps | C3 |
| `test_client_refs.py` | a resend answers the record; another caller's reference is refused | C3 |
| `test_spec_records_api.py`, `test_draft_records_api.py` | the routes: stories (a task's right), criteria's fields, evidence (bounded, http(s) links) and history (a criterion's and a spec's, in pages; the bundle's last 5); draft stories, dependencies, the plan's detail, finalise and delegate behind its gate | C3 |
| `test_lifecycle_stories.py` | the checks with stories (criteria of their own, design references, stories as the units, a story without a task) and canopy's following by them; without stories, the tasks; a feature's tasks through its stories and plans | C3 |
| `plugin/mcp_server/tests/test_requirements_tools.py` | what the new and changed spec and draft tools send canopy; client references; the refusals' hints; `get_spec`'s histories | C3 |
| `test_work_queue_connected.py` | the template; distinctness by session, with and without references; the hand-off's pull request, with its state left to the sync; QA cases setting criteria; the claim's profile | C4 |
| `plugin/mcp_server/tests/test_work_tools_connected.py` | what the queue's tools send canopy (the session's reference, provenance, citations, `pr_url`, the cases' criteria); the hints for the new refusals | C4 |
| `test_c4_review.py` | the review of C4's fixes, one section per group (§16.9): sessions, the pull request's basis, branches, QA's cases, citations and the ledger, provenance, the gate's claim, the notes | C4 |
| `plugin/mcp_server/tests/test_c4_review_sessions.py` | the claim's session stamp is the server's own; every claim-bound call carries it | C4 |
| `plugin/mcp_server/tests/test_connected_skills.py` | the feature skills open the feature with the suite's command first; a person's stops hold connected | C4 |
| `plugin/mcp_server/tests/test_contract_pin.py` | all 48 calls of contract 2.1 against the tools: every 2.1 argument taken, every addition optional | C4 |
| `test_knowledge_index.py` | push; an entry per scope, home and reference; a complete push retiring, in parts at one version; stale entries; visibility worked out on read (personal, shared, an admin, impersonation); who may push; every bound's code; decision checks and run targets; text going back sanitised; no entry per fact | C5 |
| `test_rule_suggestions.py`, extended | findings citing a house rule left out; code themes only from the suite's names; process themes | C5 |
| `test_code_binding_proposals.py` | a `code_binding` item staged, previewed and applied by a planner of the scope; one already bound, or listed twice, refused at staging with its code; a code connection only; the direct route's comparison and `binding_exists`; another project's component refused | C5 |
| `test_c5_review.py` | the review of C5's fixes (§16.12): review A's repros and review B's backend ones, each named for what it asserts | C5 |
| `plugin/mcp_server/tests/test_knowledge_tools.py` | what the knowledge tools send canopy; their hints; what `list_knowledge` reads back labelled content; a refused stage passing canopy's reason | C5 |
| `plugin/mcp_server/tests/test_c5_review_tools.py` | review B's plugin repros: `include_retired` kept for a component; the link's hint about the index; a refused `code_binding` item's reason | C5 |
| `test_lifecycle_metrics.py`, `test_lifecycle_trace.py` | the pure measures and the trace; team-level only; the routes, their gate and refusals | C6 |
| `test_lifecycle_retro_digest.py` | the retrospective's section (and none without features or with the gate off); the digest's waiting and stalled features | C6 |
| `test_outcome_check.py` | the check date through the routes; `outcome_check_due` in the project's alerts and the digest, and none once the verdict is settled; a planner's session may set the date | C6 |
| `test_c6_review_fixes.py` | the review of C6's fixes (§16.16): the reviewers' backend repros, each named for its finding, and the fixes' own tests | C6 |
| `plugin/mcp_server/tests/test_c6_review_fixes.py` | review B's plugin repros: the outcome tools' hints and dates, the work and sprint tools' refusals, the alert, retrospective and digest tools' refusals, the skill's learn row | C6 |
| `test_learning_suite_contract.py` | the version canopy speaks equals the newest pin; each pin's name, version and major agree; the profile cases' major; the handshake tool and `CLAUDE.md` name the version | C6 |
| `test_m3_trial_fixes.py` | the M3 trials' 2, 17 and 18 (§16.17) and their review: the must-criteria warning (never blocking, never doubled, never in `results`, its `advisories`, the story's criteria alone, the dry run at a hand-off's column, the brief once a hand-off is recorded), the attempt at a column (counted per read, case-folded, in the brief's history), the refusal's text and that what it calls refused is | 2.3 |
| `test_claim_race.py`, extended | with a second session: a claim counts the claims committed before it reserves (`column_attempt` 2, and on its event); a task parked after a request's first read is not claimed | 2.3 |
| `test_m4_trial_fixes.py` | the M4 trials' 1, 2, 4, 5 and 9 (§16.17): a QA case's link checked and kept (the first deciding case's); `stories_done`'s words, class and place; `occurred_at` parsed, refused, kept and read by `deployed`, DORA and the feed; the digest's outcomes with their scope; `human_only` with `what_to_do` on a proposal's review, apply and reject and every other person's act. CI runs it on PostgreSQL, MySQL and MariaDB too | 2.3 |
| `test_migration_activity_occurred_at.py` | revision `cdf74999618e`: the column added nullable, every row kept, down and up again; on SQLite and, in CI's dialect runs, on each server | 2.3 |
| `plugin/mcp_server/tests/test_c6_tools.py` | what the two new tools send canopy and their refusals; `check_at` (set, cleared, left out); the tools that raised now answer refusals | C6 |
| Vitest, C6 | `lifecycleMeasures.test.ts`, `featureTrace.test.ts`, `outcomes.test.ts`: the measures' and the trace's wording, the check date's | C6 |
| `test_cascade_delete.py`, `test_demo_seed.py`, `test_proposal_preview.py`, extended | the new tables in the cascade and the seed; preview equals apply with the new entities staged | each |
| Vitest | `lifecycle.ts`, `devProfile.ts`, `specs.ts`, `drafts.ts`; the new wording in `proposals.ts`; `provenance.ts` and the templates in `policy.ts` | C1 to C4 |
| Vitest | `knowledge.test.ts` (the knowledge index's pure helpers: recipes by `repo_key`, targets' wording); `c5Review.test.ts` (review B's B10 and B11, and the targets on the Repositories tab and at verify) | C5 |
| Vitest | `c6ReviewFixes.test.ts` (review B's B3, B8 and B9: the time to answer, an unsynced pull request, the heading's counts) | C6 |
| `test_learning_suite_link.py`, extended | the vocabulary's merge (§16.18): a kit bound in another session kept until unseen for 30 days, and left out on read once past it, before any handshake (`current_vocabulary`); a carried kit losing a lens, kits stored before the merge seen at the last handshake, the 16 KB bound, and kept kits staying when the handshake's own checked vocabulary is past it | 0.34.1 |
| `test_draft_records_api.py`, extended | a draft task's profile refused only for the problems a write adds | 0.34.1 |
| `test_stage_policy.py`, extended | `GET /rules/effective` gives guidance `enforcement` `off`, and nothing canopy checks changes | 0.34.1 |
| `test_rule_suggestions.py`, extended | a kit's finding id names code, a reviewer's never; a note citing a rule already held left out; findings sharing only their id are no theme | 0.34.1 |
| `test_learning_suite_isolation.py`, extended | QA's command in the learning block, named only on a task that delivers a story of a feature (null otherwise, and with `planning.lifecycle` off), which stays within 1 KB | 0.34.1 |
| `test_knowledge_index.py`, extended | `rule_counts_sent`; the suite's 0.34.1 pushes (`data/suite-knowledge-pushes-0.34.1.json`) taken as sent and read back | 0.34.1 |
| `test_demo_seed.py`, extended | the seed's knowledge index in the 0.34 shape | 0.34.1 |
| `plugin/mcp_server/tests/test_knowledge_tools.py`, extended | the push's forms; no knowledge hint or description says "the register", "register's", personal rulebook, rulebook scope, `[ORG:a1b2]`, Inbox or "as its catalog lists them"; a `duplicate_ref` names its ref | 0.34.1 |
| Vitest | `devProfile.test.ts` (the vocabulary's change, the kept kits), `knowledge.test.ts` (`ruleListEmpty`, the badges' titles), `c5Review.test.ts` (the rule cards with and without counts), `provenance.test.ts` (`citationKind`) | 0.34.1 |
| `test_knowledge_index.py`, extended | the suite's pushes of every pinned release (`data/suite-knowledge-pushes-<release>.json`: 0.34.1 and 0.34.2) taken as sent, one parametrized test with each release's expectations (§16.19): 0.34.2's component ids remapped to the test's component, its decision check's ADR matched, its rule counts and never-cited rules; a pin with no expectations fails | 0.34.2 |
| `test_rule_suggestions.py`, extended | a theme's `paths`: the files its findings name, each once, the most common first, at most 10 of at most 500 characters, none from a gate's note; the route's answer; a finding's note of 0.34.2's form (two `[ORG:…]` refs, a verification) left out | 0.34.2 |
| `test_work_queue_connected.py`, extended | `check_citations` keeps canopy's rule as 0.34.2 cites it (`DR:no_raw.sql`) and as before (`[ORG:canopy.pay.no-raw-sql-7ea925]`) | 0.34.2 |
| `test_work_policy.py`, extended | a rule's path glob and a plan's paths read alike: a leading `./` or `/` on either side, a dot-folder's dot kept | 0.34.2 |
| `test_demo_seed.py`, extended | the seed's knowledge index in the 0.34.2 shape: profiles by pack id, the rules' counts (one never cited, one often waived), the decision check's ADR by key | 0.34.2 |
| `plugin/mcp_server/tests/test_knowledge_tools.py`, extended | the push's description names `component:<pack id>` | 0.34.2 |
| Vitest | `provenance.test.ts` (`citationKind` reads `DR:no_raw.sql` as a rule) | 0.34.2 |
| `test_rule_suggestions.py`, extended | findings that share only the question they depend on are no theme, one slip is a theme whatever its findings ask, the evidence keeps each note as written, and standalone nothing changes | 0.54.0 |
| `test_review_criteria.py`, extended | the keys of a feature that the suite's hub keeps and its page of one shows | 0.54.0 |
| `test_code_binding_proposals.py`, extended | a binding on a dot-folder takes a plan's path there, and one on its lookalike does not | 0.54.0 |
| `plugin/mcp_server/tests/test_lifecycle_tools.py`, extended | every answer about a feature carries `feature_url`, its trace too, a refusal none; the production `mcp` service links to the dashboard's public address | 0.54.0 |
| `test_demo_seed.py`, extended | the seed's handshake names the suite's hub, so the demo's briefs name commands that exist | 0.54.0 |
| Vitest | `provenance.test.ts` (`findingsOf`, `answerText`: a finding, its questions and what each answer changes, no word lost, a person's own sentence left alone) | 0.54.0 |

---

## 18. Open points

Settled on 2026-12-10 (the umbrella's E16 to E18): the name, "Feature" on screen and `ProductFeature` in code, with
the admin page renamed "Feature gates"; approvals stay in canopy's UI, so that an agent's token never approves; and a
personal index (then a personal rulebook; now a push with no shared home document) is seen only by its pusher (§7,
§15).

Still open, on canopy's side:

1. **Standalone strictness.** Standalone features run at medium. A canopy-only setting for light or heavy is left
   out until someone asks for it.
2. **The built-in `qa` kind** moves to `verify` on new installs only; an existing install keeps its stage until a
   planner changes it.
3. **Features in sprints.** A feature's stories join sprints as tasks do; the feature itself does not. If teams want
   a feature's progress against a sprint goal, it is a later addition.
4. **A QA report of concerns, in the story template** (C4). Decided by the review (§16.9): Sign-off takes `pass` or
   `concerns`, so a concern QA cannot settle reaches the person who signs off, beside the cases, while
   `criteria_met` still blocks an unmet criterion. The M3 trials show whether people want it otherwise.
5. **Concurrent handshakes: the last write wins** (§2.2, §16.18). Two handshakes at the same moment each merge from
   the same stored link, and the later write keeps its own merge. A kit newly bound in the earlier session can be
   overwritten; that session's next handshake adds it back and reports it as added. It is rare and left as it is:
   the fix is a locking read of the link in `record_handshake`.
6. **The last handshake, inferred.** `kits_not_in_last_handshake` and `current_vocabulary` take the newest
   `kits_seen` stamp as the last handshake. A handshake that carried lists but no kits would leave the previous one's
   kits reading as current, and kept on read however old. The suite always sends its kits, so it should not happen.
7. **A kit the suite removes or renames** is known for up to 30 days unseen (§2.2), and no longer, as the window
   holds on read between handshakes too (§16.18): the admin card lists it among the kits bound in other sessions,
   and profiles naming it are not flagged until then. Ask 13's `origin` would end it.
8. **The knowledge home's link cannot be cleared.** A handshake without `rulebook`, or with an empty one, keeps the
   stored link (`learning_suite._rulebook` reads empty as absent). From 0.34.2 the suite sends its knowledge
   sheet's link (ask 7, done), so the next handshake from a machine with a review store replaces a frozen catalog's
   link; one from a machine with no store sends none, and the link stored last, possibly 0.34.1's catalog, stays on
   the admin card and in the brief until a handshake sends another. Letting a handshake's empty `rulebook`, or an
   admin, clear it is left until it matters.
9. ~~**A code binding on a dot-folder never matches a plan's path.**~~ *Resolved in §16.25*: a path and a binding's
   glob are read alike, by `rules.relative`.

**Asks of the suite.** What canopy asked of the suite after the cross-check against 0.34.1 (§16.18), none of it
canopy code. Each names the findings it answers. **Asks 1 to 12 are done in the suite's 0.34.2** (§16.19, and the
learning repository's `docs/plans/kits-and-knowledge-packs.md` §13.9), with canopy's side of ask 12 (`paths`) and
its second pin; each keeps its text below as it was asked. Ask 13 waits for a contract 2.4.

1. **Global from the library** (KN-1, CALLS-3). *Done in 0.34.2.* `canopy_index.rule_entries` keeps a library item only
   when its scope holds `*` or the bare organisation, so every item the store accepts (`org:<org>` or `portable`) is
   dropped and Global is never pushed: canopy keeps the old index's workspace entries active. Match those scopes as
   `plan.py` does. Where Global was pushed in the old layout, push it once, empty and complete if nothing matches, after
   the user's yes: an empty complete push at a new version retires the scope
   (`test_the_suites_own_pushes_are_taken_as_sent` holds it). Give `live_check.py`'s and the tests' stores scopes the
   store accepts.
2. **Merged packs and profile refs** (KN-3, CALLS-7). *Done in 0.34.2.* A merged pack (`merged:<pack>`) is still pushed
   as a profile, and two packs whose titles slug alike give one `component:<slug>` twice: canopy refuses the whole push
   (422 `duplicate_ref`, naming the ref). Skip merged packs, and key a profile by its pack's id.
3. **Every lesson** (KN-M1). *Done in 0.34.2.* Only a component pack's lessons are pushed, so a lesson in the
   repository's base pack or a library pack never reaches canopy, and a repository with a base pack alone pushes no
   profile and no lesson. Push the lessons of every one of the repository's packs (with `components` empty when the pack
   is not a component), and the library's in Global.
4. **Components by id** (KN-2, OPP-3, FEAT-8). *Done in 0.34.2.* Entries name a component by its pack's title, so a
   profile reads unmatched unless the title is canopy's component name. Send `component_ids` from a confirmed pack's
   `canopy_id`, checked against `list_components`, and wire `discover --canopy`, which no protocol passes yet.
5. **A rule's title** (CALLS-4). *Done in 0.34.2.* A house rule or decision check with no subject sends its text, up to
   300 characters, as its title. Send the subject or the item's id, never the text: canopy keeps titles and links, never
   a rule's text.
6. **Counts and decisions** (KN-6, KN-7, DOC-4, CALLS-9). *Done in 0.34.2*: both counts, or neither, only from a
   team-wide read (a citation counts a `c` or a `v` mark, or a finding naming the rule), and `adr` on a repository's own
   decision checks, never on Global's, since canopy numbers decisions per project. Send `counts.citations` and
   `counts.waivers` on house rules and decision checks (from the outcome loop's item marks), so "never cited" and "often
   waived" mean something, and `adr` on a decision check. Until then the Knowledge tab says "The suite has sent no
   citation counts yet."
7. **The knowledge home's link** (HS-3, DOC-1). *Done in 0.34.2*; a machine with no store sends none (point 8). The
   handshake's `rulebook` comes from the stored `catalog_id`: the frozen catalog's link, or none. Send the knowledge
   sheet's link (the store's `knowledge`), never a frozen catalog, and describe the field in `contract.json` as the
   knowledge home's link, not "the catalog's https link".
8. **canopy's rules as canopy keeps them** (FEAT-1, FEAT-2, FEAT-3, PV-M1, MISS-2). *Done in 0.34.2.* In `keep_rules`
   and `canopy_pack`: keep `rule.selector` and `rule.roles`, and take `where` from `selector.paths`; force by kind (a
   guidance rule is context; canopy now gives its `enforcement` as `off`); one item id per canopy key, so two keys that
   slug alike stay two items; a body not clipped below canopy's 800 characters; a stale rule kept, as context or
   flagged, since canopy still applies it. The stand-in (`tools/canopy/standin_records.py` `do_list_rules`) returns a
   guidance rule's saved `enforcement`; it should return `off`, as canopy's `/rules/effective` now does.
9. **Monorepos** (MISS-1, the monorepo). *Done in 0.34.2.* Every canopy project mapped to the repository becomes a
   `canopy.<project>` pack for the whole repository. Scope each by its project's path prefixes in the repository map
   (the handshake answers the projects for the repository), and drop the pack of a project no longer found.
10. **Citing canopy's rules** (PV-1, PV-M2). *Done in 0.34.2.* `dossier.citations_of` gives canopy's rules as
    `[ORG:canopy.<project>.<slug>]`; map them to `DR:<key>` from the item's source, the form agreed for them. Read
    a finding's `check` too, and add the pass-reviewer to `AGENT_PHASES`.
11. **Notes that cite a held rule** (PV-2). *Done in 0.34.2.* `canopy_queue.review_args` sends a finding's note as
    `<finding id>: <title>`, so canopy's rule suggestions cannot tell it cites a rule already held. Put the finding's
    `[ORG:…]` refs in its note.
12. **Paths for code themes, and code bindings** (FEAT-7, OPP-2). *Done in 0.34.2*, both halves, with canopy's
    `RuleSuggestionRead.paths`. A code theme reaches the suite with no paths, so it
    lands in the base pack; send `paths:` with a theme's notes so it lands in its component's pack. Stage
    `code_binding` items from a pack's Map globs and its `canopy_id`: canopy takes them (§7), and the suite sends
    none yet.
13. **For a contract 2.4.** A per-kit `origin` (`suite` or `bound`) in the vocabulary, so canopy can tell a bound kit
    from one the suite dropped without the 30-day window (HS-5); provenance for what a pass-era review read, its
    profile's cards and packs and its items' verdict counts (PV-5, *partly done in 2.4*, §16.20: the run, the packs and the
    item counts; the profile's cards stay open); run recipes from the store's `run:<key>` settings
    (KN-8); a shared index, through the knowledge sheet registered as a canopy document (kind `knowledge`) and sent
    as `home_doc_id` (OPP-4; canopy's owner can now share an index by hand, §16.22, which answers it for a project's
    entries but not for `Global` or a team sheet).

Smaller, in the suite's wording: `canopy_finish.py` called code themes Inbox proposals (PV-3). *Done in 0.34.2*;
the kit READMEs ("proposes new house facts to its Inbox") and the kit SDK's `present.py` comment still say Inbox.
`canopy_queue.py` says "Another session of this person holds it" of any claim another session holds, a second person's
too; canopy's claim read names the holder (`holder_name`), so it could say who (seen at 0.54.0, §16.25).

**Still open with the suite after 0.34.2** (§16.19), none of it blocking:

- **A rejected code binding** stays staged in the suite, which reads no proposal's fate, so it is not proposed
  again; a person who wants it applies it in canopy.
- **A binding canopy already holds** costs one refused proposal (canopy refuses a whole proposal for one item,
  `binding_exists`) and another `index --bindings`. The suite asks, optionally, that `list_components` list each
  component's code bindings, so it can leave those out; canopy has not decided.
- **The suite's other optional asks of canopy**: the handshake carrying each project's `paths` and `is_primary`
  (the suite would still read the map whole), and saying whether the session's agent token is scoped to projects
  (as `get_workspace_context`'s `agent.token_project_ids` does), so a whole map read on an unscoped agent token
  could drop a pack too.
- ~~**The counts restart with each year's log**~~, so early in a year a rule cited only the year before reads as never
  cited. *Resolved in 0.36.0* (§16.20): the counts cover 365 days over the two newest logs.
- **A repository the store does not know** (no Settings row for its remote) still pushes its project scope empty and
  complete, retiring canopy's index for it, as at 0.34.1.
- **Path globs, where the suite's store and canopy still differ** (the store is wider, the safe side, except in the last
  case): the store strips every leading `.` and `/` from a glob and a path alike (`rules.applies` did so to a path alone
  before §16.19), so a canopy glob `github/*` covers `.github/…` there and not in canopy; `**/migrations/**` covers
  `migrations/x` in the store and not in canopy, whose `fnmatch` needs a `/` before `migrations`; a glob of only `./` or
  `/` reads as empty in canopy and covers no path once a plan names its paths (as before §16.19), while the suite's
  `held_glob` makes it `./**`, the whole repository; a `?` before a glob's first `*` matches `/` in canopy's `fnmatch`
  and not in the store, so there the store is narrower.
