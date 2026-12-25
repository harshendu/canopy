import { describe, expect, it } from "vitest";

import type { CheckDoc, DeliveryRule, PipelineRead, StagePolicyDoc, TrackerTemplate } from "../api/types";
import {
  addableScopes,
  CLAIMANT_OPTIONS,
  CLAIMANTS_HELP,
  CLAIMANTS_LABEL,
  CLAIMANTS_REMOVED_TEXT,
  claimantsProblem,
  claimantsScopeNote,
  claimantsSummary,
  claimantChoices,
  handsOffOf,
  mayWidenClaimants,
  mergeBypassNote,
  templateClaimantsNotes,
  withClaimants,
  withParam,
  withWorkedBy,
  classEvidenceText,
  checkDef,
  factOf,
  checksSummary,
  decisionText,
  draftFrom,
  draftProblem,
  emptyDraft,
  evidenceChecks,
  gateSummary,
  hoursText,
  inheritedFrom,
  parseList,
  percent,
  policyPath,
  ruleBody,
  ruleEffectText,
  ruleReachText,
  slugKey,
  TEMPLATES,
  templateLabel,
  workedByText,
} from "./policy";

const RULE: DeliveryRule = {
  id: 4,
  scope_level: "workspace",
  scope_id: 0,
  key: "tests",
  title: "Tests added",
  body: "At the right level",
  kind: "attestation",
  roles: ["implementer"],
  selector: { tags: ["payments"], components: [7], paths: ["api/**"] },
  enforcement: "block",
  locked: true,
  disabled: false,
  source_adr_id: 3,
  source_url: null,
  created_at: "2026-01-01T00:00:00",
  updated_at: "2026-01-01T00:00:00",
};

describe("policy wording", () => {
  it("knows every server check and whether canopy saw it or someone stated it", () => {
    expect(checkDef("pr_checks")?.fact).toBe("observed");
    expect(checkDef("verdict")?.fact).toBe("attested");
    expect(checkDef("nope")).toBeUndefined();
  });

  it("calls a by-session distinctness the sessions' word, by token canopy's own", () => {
    // canopy sees tokens, not sessions: a separate session is what the sessions say.
    expect(factOf("distinct_actor", { role: "implementer", by: "session" })).toBe("attested");
    expect(factOf("distinct_actor", { role: "implementer", by: "token" })).toBe("observed");
    expect(factOf("distinct_actor", { role: "implementer" })).toBe("observed");
    expect(factOf("distinct_actor")).toBe("observed");
    expect(factOf("verdict")).toBe("attested");
    expect(factOf("nope")).toBe("observed");
  });

  it("says who works a column", () => {
    expect(workedByText({ worked_by: null, hands_off: null })).toBe("No one works it (a queue)");
    expect(workedByText({ worked_by: "human", hands_off: null })).toMatch(/decision column/);
    expect(workedByText({ worked_by: "reviewer", hands_off: "review" })).toBe(
      "Agents work it as reviewer, handing off a review",
    );
  });

  it("summarises entry checks by enforcement", () => {
    expect(
      checksSummary({
        worked_by: "reviewer",
        enter: {
          checks: [
            { check: "artifact", params: { kind: "handoff" }, enforcement: "block" },
            { check: "pr_size", params: { max_changed_lines: 400 }, enforcement: "warn" },
            { check: "verdict", params: { kind: "review", in: ["pass", "concerns"] }, enforcement: "block" },
            { check: "pr_approved", enforcement: "off" },
          ],
        },
      }),
    ).toEqual([
      "Blocks without: An artifact was recorded this round (handoff); A review / QA verdict allows it (review, pass or concerns)",
      "Warns without: The PR is small (400)",
    ]);
    expect(checksSummary(null)).toEqual([]);
  });

  it("says whether a different actor means a token or a session", () => {
    expect(
      checksSummary({
        worked_by: "reviewer",
        enter: {
          checks: [
            { check: "distinct_actor", params: { role: "implementer" }, enforcement: "block" },
            { check: "distinct_actor", params: { role: "implementer", by: "session" }, enforcement: "warn" },
          ],
        },
      }),
    ).toEqual([
      "Blocks without: A different token than the role's (implementer)",
      "Warns without: A different session than the role's (implementer)",
    ]);
    expect(checkDef("distinct_actor")?.params?.map((p) => p.name)).toEqual(["role", "by"]);
  });

  it("offers both templates", () => {
    expect(TEMPLATES.map((t) => t.key)).toEqual(["agentic-delivery", "feature-stories"]);
    expect(templateLabel("feature-stories")).toBe("A feature's stories");
    expect(templateLabel("something-else")).toBe("something-else");
  });

  it("explains when a person looks", () => {
    expect(
      gateSummary({
        worked_by: "implementer",
        checkpoints: { plan: { required: true, approval_when: ["one_way_door", "probation:5"] } },
      }),
    ).toEqual([
      "A plan is required; a person approves it when it touches a one-way-door decision or declares a risky change, or fewer than 5 agent tasks are done in the project",
    ]);
    expect(
      decisionText({ approvers: "project_planners", when: "always", satisfied_by: ["canopy", "pr_approval", "pr_merge"] }),
    ).toBe(
      "The project's planners sign off every task · not whoever handed off the work or asked for sign-off · a PR approval or merge counts",
    );
    expect(decisionText({ approvers: "project_planners", when: "always", exclude_requester: false })).toBe(
      "The project's planners sign off every task",
    );
  });

  it("finds where a scope's policy is edited", () => {
    expect(policyPath("project", { projectId: 3 })).toBe("/projects/3/workflow/policy");
    expect(policyPath("team", { teamId: 2 })).toBe("/teams/2/workflow/policy");
    expect(policyPath("template", {})).toBe("/workflows/template/policy");
    expect(policyPath("default", { projectId: 3 })).toBeNull();
    expect(policyPath("tracker", { projectId: 3 })).toBe("/projects/3/workflow/policy");
  });

  it("formats shares and durations", () => {
    expect(percent(0.456)).toBe("46%");
    expect(percent(null)).toBe("—");
    expect(hoursText(3.25)).toBe("3.3 h");
    expect(hoursText(72)).toBe("3 d");
  });
});

describe("rules", () => {
  it("knows which scopes are inherited", () => {
    expect(inheritedFrom("workspace", "project")).toBe(true);
    expect(inheritedFrom("team", "project")).toBe(true);
    expect(inheritedFrom("project", "project")).toBe(false);
    expect(inheritedFrom("project", "team")).toBe(false);
  });

  it("makes keys and lists the server accepts", () => {
    expect(slugKey("Tests added (unit) ")).toBe("tests-added-unit");
    expect(slugKey("--USER_FLOWS.md updated")).toBe("user_flows.md-updated");
    expect(parseList(" Implementer, reviewer,,implementer ", true)).toEqual(["implementer", "reviewer"]);
    expect(parseList("web/**, API/*")).toEqual(["web/**", "API/*"]);
  });

  it("says who a rule reaches and what it does", () => {
    expect(ruleReachText(RULE)).toBe("for implementer · tagged payments · 1 component · paths api/**");
    expect(ruleReachText({ roles: [], selector: {} })).toBe("for every role");
    expect(ruleEffectText("guidance", "block")).toBe("Guidance in the brief");
    expect(ruleEffectText("attestation", "block")).toMatch(/refused/);
    expect(ruleEffectText("attestation", "warn")).toMatch(/flagged/);
  });

  it("offers only the scopes a person may edit", () => {
    const scopes = [
      { scope_level: "workspace" as const, scope_id: 0, name: "Workspace", can_edit: false },
      { scope_level: "project" as const, scope_id: 2, name: "Payments", can_edit: true },
    ];
    expect(addableScopes(scopes).map((s) => s.name)).toEqual(["Payments"]);
    expect(addableScopes(undefined)).toEqual([]);
    expect(emptyDraft(scopes[1]).scope).toBe("project:2");
  });

  it("round-trips a rule through a draft, and overrides lower down unlocked", () => {
    const edit = draftFrom(RULE);
    expect(ruleBody(edit, RULE.selector.components)).toEqual({
      scope_level: "workspace",
      scope_id: 0,
      key: "tests",
      title: "Tests added",
      body: "At the right level",
      kind: "attestation",
      roles: ["implementer"],
      selector: { tags: ["payments"], components: [7], paths: ["api/**"] },
      enforcement: "block",
      locked: true,
      source_adr_id: 3,
      source_url: null,
    });
    const override = draftFrom(RULE, { scope_level: "project", scope_id: 2, name: "P", can_edit: true });
    expect(override.scope).toBe("project:2");
    expect(override.locked).toBe(false);
    expect(ruleBody({ ...override, locked: true }).locked).toBe(false); // nothing below a project
  });

  it("explains what a draft is missing", () => {
    const draft = emptyDraft({ scope_level: "team", scope_id: 1, name: "T", can_edit: true });
    expect(draftProblem(draft)).toMatch(/key/);
    expect(draftProblem({ ...draft, key: "Bad Key", title: "x" })).toMatch(/key/);
    expect(draftProblem({ ...draft, key: "ok" })).toMatch(/title/);
    expect(draftProblem({ ...draft, key: "ok", title: "Ok", body: "x".repeat(801) })).toMatch(/800/);
    expect(draftProblem({ ...draft, key: "ok", title: "Ok" })).toBeNull();
  });
});

describe("gate evidence", () => {
  it("splits what canopy saw from what a session stated", () => {
    const split = evidenceChecks({
      target: "Done",
      results: [
        { check: "pr_checks", label: "CI passes", enforcement: "block", fact: "observed", passed: true, message: "passing" },
        { check: "verdict", enforcement: "warn", fact: "attested", passed: false, message: "concerns" },
        { check: "criteria_met", passed: true }, // older rows: fact from the catalog
        "junk",
      ],
    });
    expect(split?.observed.map((c) => [c.check, c.label])).toEqual([["pr_checks", "The PR's checks pass"]]);
    expect(split?.attested.map((c) => [c.check, c.label])).toEqual([
      ["verdict", "A review / QA verdict allows it"],
      ["criteria_met", "Acceptance criteria are met or waived"],
    ]);
    expect(evidenceChecks({ pull_request: {} })).toBeNull();
    expect(evidenceChecks(undefined)).toBeNull();
  });
});

describe("graduated autonomy", () => {
  it("summarises a change class's evidence", () => {
    const row = {
      change_class: "tag:docs",
      tasks: 10,
      decided: { plan_approval: 10 },
      approval_rate: { plan_approval: 1 },
      median_decision_hours: { plan_approval: 0.3 },
      reviews: 10,
      first_pass_rate: 0.9,
      rework_tasks: 1,
      parked: 0,
    };
    expect(classEvidenceText(row, "plan_approval")).toBe(
      "10 plans · 100% as written · median 0.3 h · first reviews 9/10 · 1 reworked",
    );
    expect(classEvidenceText({ ...row, decided: {}, reviews: 0, rework_tasks: 0 }, "plan_approval")).toBe(
      "10 tasks, no plan decisions",
    );
  });
});

describe("who may claim (a review or QA column)", () => {
  const review: StagePolicyDoc = { worked_by: "reviewer" };
  const engineers = [
    { id: 3, name: "Bea Ng", active: true, user_id: 30 },
    { id: 7, name: "Cy Ro", active: true, user_id: null },
    { id: 8, name: "Di Po", active: true, user_id: 80 },
    { id: 9, name: "Ed Ka", active: true, user_id: 90 },
    { id: 10, name: "Old Timer", active: false, user_id: 100 },
  ];

  it("says what a column hands off, by its artifact or else its role", () => {
    expect(handsOffOf({ worked_by: "reviewer" })).toBe("review");
    expect(handsOffOf({ worked_by: "qa" })).toBe("qa_report");
    expect(handsOffOf({ worked_by: "implementer" })).toBe("handoff");
    expect(handsOffOf({ worked_by: "security", artifact: "review" })).toBe("review");
    expect(handsOffOf({ worked_by: "reviewer", artifact: "handoff" })).toBe("handoff");
    expect(handsOffOf({ worked_by: null })).toBe("handoff");
    // A role key that is also an object property is just a custom role.
    expect(handsOffOf({ worked_by: "constructor" })).toBe("handoff");
  });

  it("widens only an agent column that hands off a review or a QA report", () => {
    expect(mayWidenClaimants({ worked_by: "reviewer" })).toBe(true);
    expect(mayWidenClaimants({ worked_by: "qa" })).toBe(true);
    expect(mayWidenClaimants({ worked_by: "implementer" })).toBe(false);
    expect(mayWidenClaimants({ worked_by: "human", artifact: "review" })).toBe(false);
    expect(mayWidenClaimants({ worked_by: null, artifact: "review" })).toBe(false);
  });

  it("sets the setting, and the default leaves no key", () => {
    expect(withClaimants(review, "contributors").claimants).toEqual({ also: "contributors" });
    expect(withClaimants(review, "engineers").claimants).toEqual({ also: "engineers", engineer_ids: [] });
    const named = withClaimants(review, "engineers", [7, 3, 7]);
    expect(named.claimants).toEqual({ also: "engineers", engineer_ids: [7, 3] });
    // Switching to contributors forgets the names; back to the default forgets the key.
    expect(withClaimants(named, "contributors").claimants).toEqual({ also: "contributors" });
    expect("claimants" in withClaimants(named, "")).toBe(false);
  });

  it("drops the setting when the column stops handing off a review or QA report", () => {
    const set = withClaimants(review, "contributors");
    const builds = withWorkedBy(set, "implementer");
    expect(builds.doc.worked_by).toBe("implementer");
    expect("claimants" in builds.doc).toBe(false);
    expect(builds.removedClaimants).toBe(true);
    for (const role of ["human", null]) {
      expect(withWorkedBy(set, role).removedClaimants).toBe(true);
    }
    // A column whose artifact is stored keeps handing off a review under another role.
    const templated = { ...set, artifact: "review" as const };
    const custom = withWorkedBy(templated, "security");
    expect(custom.removedClaimants).toBe(false);
    expect(custom.doc.claimants).toEqual({ also: "contributors" });
    expect(withWorkedBy(set, "qa").removedClaimants).toBe(false);
    // Nothing was set: nothing was removed.
    expect(withWorkedBy(review, "implementer").removedClaimants).toBe(false);
  });

  it("hands off what the new role does, when the role has its own", () => {
    // A template column stores its artifact; the drawer has no control for it.
    const verify = withClaimants({ worked_by: "qa", artifact: "qa_report" }, "contributors");
    const builds = withWorkedBy(verify, "implementer");
    expect(handsOffOf(builds.doc)).toBe("handoff");
    expect("claimants" in builds.doc).toBe(false);
    expect(builds.removedClaimants).toBe(true);
    const build = { worked_by: "implementer", artifact: "handoff" as const };
    expect(handsOffOf(withWorkedBy(build, "reviewer").doc)).toBe("review");
    expect(handsOffOf(withWorkedBy(build, "qa").doc)).toBe("qa_report");
  });

  it("leaves nothing only an agent column may carry once no agent works the column", () => {
    // The server refuses `artifact` and `checkpoints` on a queue or decision column, and the
    // drawer shows no control for either there.
    const templated = withClaimants(
      { ...review, artifact: "review", checkpoints: { plan: { required: true } } },
      "contributors",
    );
    for (const role of ["human", null]) {
      const changed = withWorkedBy(templated, role);
      expect(changed.doc.worked_by).toBe(role);
      expect("artifact" in changed.doc).toBe(false);
      expect("checkpoints" in changed.doc).toBe(false);
      expect("claimants" in changed.doc).toBe(false);
      expect(changed.removedClaimants).toBe(true);
    }
    // Without the setting there is nothing to announce, and the column still saves.
    const unset = withWorkedBy({ worked_by: "qa", artifact: "qa_report" }, "human");
    expect("artifact" in unset.doc).toBe(false);
    expect(unset.removedClaimants).toBe(false);
    // The document passed in is not changed.
    expect(templated.artifact).toBe("review");
    expect(templated.checkpoints).toBeDefined();
  });

  it("asks for an engineer before it saves a named list", () => {
    expect(claimantsProblem(withClaimants(review, "engineers"))).toBe("Pick at least one engineer.");
    expect(claimantsProblem(withClaimants(review, "engineers", [3]))).toBeNull();
    expect(claimantsProblem(withClaimants(review, "contributors"))).toBeNull();
    expect(claimantsProblem(review)).toBeNull();
    // A column that hands off a hand-off never carries the setting, so nothing to ask.
    expect(claimantsProblem({ worked_by: "implementer", claimants: { also: "engineers", engineer_ids: [] } })).toBeNull();
  });

  it("offers each active engineer, saying which cannot claim", () => {
    const rows = claimantChoices(engineers, [7]);
    expect(rows.map((r) => r.label)).toEqual([
      "Bea Ng",
      "Cy Ro (no login, cannot claim)",
      "Di Po",
      "Ed Ka",
    ]);
    expect(rows.filter((r) => r.checked).map((r) => r.id)).toEqual([7]);
    // One already named stays in the list, so it can be taken off, even when inactive.
    expect(claimantChoices(engineers, [10]).map((r) => r.id)).toEqual([3, 7, 8, 9, 10]);
    expect(claimantChoices(undefined, [3])).toEqual([]);
    const viewer = { id: 11, name: "Vee Viewer", active: true, user_id: 110, viewer: true };
    expect(claimantChoices([viewer], []).map((r) => r.label)).toEqual([
      "Vee Viewer (viewer, cannot claim)",
    ]);
  });

  it("summarises the setting on a column's card", () => {
    expect(claimantsSummary(review, engineers)).toBeNull();
    expect(claimantsSummary(null, engineers)).toBeNull();
    expect(claimantsSummary(withClaimants(review, "contributors"), undefined)).toBe(
      "Also claimable by anyone with an engineer record",
    );
    expect(claimantsSummary(withClaimants(review, "engineers", [3]), engineers)).toBe(
      "Also claimable by Bea Ng",
    );
    expect(claimantsSummary(withClaimants(review, "engineers", [3, 7]), engineers)).toBe(
      "Also claimable by Bea Ng, Cy Ro",
    );
    expect(claimantsSummary(withClaimants(review, "engineers", [3, 7, 8, 9]), engineers)).toBe(
      "Also claimable by Bea Ng, Cy Ro +2",
    );
    // Names are not loaded yet: say nothing rather than ids.
    expect(claimantsSummary(withClaimants(review, "engineers", [3]), undefined)).toBeNull();
    expect(claimantsSummary(withClaimants(review, "engineers", [99]), engineers)).toBe(
      "Also claimable by engineer 99",
    );
  });

  it("says where the setting is saved when the columns are not the project's own", () => {
    expect(claimantsScopeNote("team")).toBe(
      "Saved for the team's shared columns: applies to every project that uses these columns.",
    );
    expect(claimantsScopeNote("template")).toBe(
      "Saved for the workspace template: applies to every project that uses these columns.",
    );
    expect(claimantsScopeNote("project")).toBeNull();
    expect(claimantsScopeNote("tracker")).toBeNull();
  });

  it("says what a template does to the setting", () => {
    const column = (status: string, policy: StagePolicyDoc | null) => ({ status, policy });
    const plain = { columns: [{ name: "In Review", category: "in_progress", worked_by: "reviewer", policy: review }] };
    const opens = {
      columns: [
        { name: "Review", category: "in_progress", worked_by: "reviewer", policy: withClaimants(review, "contributors") },
        { name: "Verify", category: "in_progress", worked_by: "qa", policy: withClaimants(review, "contributors") },
      ],
    };
    const wide = withClaimants(review, "contributors");
    const named = withClaimants(review, "engineers", [3]);
    expect(templateClaimantsNotes(plain, [column("In Review", review)])).toEqual([]);
    expect(templateClaimantsNotes(plain, [column("In Review", wide)])).toEqual([
      '"Who may claim" goes back to the default on every column.',
    ]);
    // The story template opens two columns: it never says they go back to the default.
    const open =
      "Review and Verify will be open to anyone in the workspace with an engineer record, except viewers. They can send work back. Sign-off stays with the people who can plan this project. You can narrow this later under Who may claim.";
    expect(templateClaimantsNotes(opens, [column("In Review", wide)])).toEqual([open]);
    expect(templateClaimantsNotes(opens, [column("Review", named)])).toEqual([
      open,
      "This replaces the people named on Review.",
    ]);
    // On a tracker, a status no stage was matched to keeps its setting.
    const tracker = { keeps: ["Audit"], stages: [] } as unknown as TrackerTemplate;
    expect(
      templateClaimantsNotes({ ...plain, tracker }, [column("Audit", named), column("In Review", wide)]),
    ).toEqual(['"Who may claim" goes back to the default on In Review.']);
    // With no status for Sign-off, nobody is said to keep it.
    expect(templateClaimantsNotes({ ...opens, tracker }, [])[0]).not.toContain("Sign-off");
  });

  it("uses the control's exact words", () => {
    expect(CLAIMANTS_LABEL).toBe("Who may claim");
    expect(CLAIMANT_OPTIONS.map((o) => [o.value, o.label])).toEqual([
      ["", "Only the assignee or a project planner (default)"],
      ["contributors", "Also anyone with an engineer record (not viewers)"],
      ["engineers", "Also these engineers"],
    ]);
    expect(CLAIMANTS_HELP).toBe(
      "Lets more people claim this column's work on tasks assigned to someone else. It does not change the assignee and does not notify anyone: tell them, or their session finds it with find_work. People it lets in can send work back and can hold the task.",
    );
    expect(CLAIMANTS_REMOVED_TEXT).toBe(
      '"Who may claim" is removed: this column no longer hands off a review or QA report.',
    );
  });
});

describe("a check's fields", () => {
  it("keeps what was typed and leaves an emptied field out", () => {
    expect(withParam({ role: "reviewer" }, "by", "session")).toEqual({ role: "reviewer", by: "session" });
    // The server refuses an empty "by" or number: emptied, the field is simply not sent.
    expect(withParam({ role: "reviewer", by: "session" }, "by", "")).toEqual({ role: "reviewer" });
    expect(withParam(undefined, "max_changed_lines", "200", true)).toEqual({ max_changed_lines: 200 });
    expect(withParam({ max_changed_lines: 200 }, "max_changed_lines", "", true)).toEqual({});
    expect(withParam({ max_changed_lines: 200 }, "max_changed_lines", "4a", true)).toEqual({});
    // A typed zero stays, so the server can say why it won't do.
    expect(withParam({}, "max_changed_lines", "0", true)).toEqual({ max_changed_lines: 0 });
  });
});

describe("a done column's blocking checks and the merge", () => {
  const columns = [
    { status: "Sign-off", category: "in_progress", position: 3 },
    { status: "Done", category: "done", position: 4 },
    { status: "Archived", category: "done", position: 5 },
  ] as PipelineRead["columns"];
  const note = (checks: CheckDoc[], status = "Done", scope: PipelineRead["scope"] = "project") =>
    mergeBypassNote({ status }, { scope, columns }, checks);
  const approved: CheckDoc = { check: "pr_approved", enforcement: "block" };
  const linked = (state?: string): CheckDoc => ({
    check: "pr_linked",
    enforcement: "block",
    params: state ? { state } : {},
  });

  it("names the checks a merge moves the card past", () => {
    const said = note([linked("merged"), approved]);
    expect(said).toContain("“Someone other than the requester approved the PR” can’t hold a merged card");
    expect(said).not.toContain("A pull request is linked");
    expect(note([linked("open")])).toContain("A pull request is linked");
    expect(note([approved, { check: "pr_checks", enforcement: "block" }])).toContain(
      "“Someone other than the requester approved the PR” and “The PR's checks pass” can’t hold",
    );
  });

  it("says nothing of the merge itself, a warning, or a column the merge does not move to", () => {
    expect(note([linked("merged")])).toBeNull();
    expect(note([linked()])).toBeNull();
    expect(note([{ ...approved, enforcement: "warn" }])).toBeNull();
    expect(note([approved], "Sign-off")).toBeNull();
    expect(note([approved], "Archived")).toBeNull();
    expect(note([approved], "Done", "tracker")).toBeNull();
  });
});
