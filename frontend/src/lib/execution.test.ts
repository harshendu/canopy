import { describe, expect, it } from "vitest";

import {
  agentsClaimLine,
  artifactByline,
  claimRowText,
  claimWorkingText,
  criteriaMissingText,
  criteriaOf,
  criteriaSummary,
  criterionLine,
  CRITERION_VERDICT_TEXT,
  gateBlockedText,
  gateClaimText,
  reviewedCommit,
  mergeNoteText,
  separationText,
  workedOnGate,
  unmetLine,
  claimAttempt,
  claimLooksStale,
  claimSummary,
  decisionNeedsNote,
  decisionsFor,
  decisionTone,
  eventText,
  gateLabel,
  heartbeatPhrase,
  isParked,
  namedPullRequestNote,
  reasonText,
  refusalText,
  trackerMoveText,
  waitedPhrase,
} from "./execution";

describe("gates", () => {
  it("calls a system escalation 'Parked' and names the other kinds", () => {
    expect(isParked({ kind: "escalation", origin: "system" })).toBe(true);
    expect(gateLabel({ kind: "escalation", origin: "system" })).toBe("Parked");
    expect(gateLabel({ kind: "escalation", origin: "agent" })).toBe("Escalation");
    expect(gateLabel({ kind: "plan_approval", origin: "checkpoint" })).toBe("Plan approval");
  });

  it("offers the allowed decisions, without inline plan editing", () => {
    expect(
      decisionsFor({ allowed_decisions: ["approve", "edit_and_approve", "request_changes"] }),
    ).toEqual(["approve", "request_changes"]);
  });

  it("asks for a note where the decision needs one", () => {
    expect(decisionNeedsNote("request_changes")).toBe(true);
    expect(decisionNeedsNote("retry")).toBe(true);
    expect(decisionNeedsNote("approve")).toBe(false);
    expect(decisionTone("reject")).toBe("danger");
    expect(decisionTone("answer")).toBe("primary");
    expect(decisionTone("take_over")).toBe("neutral");
  });
});

describe("claims", () => {
  it("summarises a claim in one line", () => {
    const base = {
      role: "implementer",
      stage: "In Progress",
      column_attempt: 2,
      end_reason: null,
    };
    expect(claimSummary({ ...base, state: "active", outcome: null })).toBe(
      "implementer · attempt 2 at In Progress · working",
    );
    expect(claimSummary({ ...base, state: "completed", outcome: "advanced" })).toBe(
      "implementer · attempt 2 at In Progress · handed off",
    );
    expect(
      claimSummary({
        ...base,
        state: "superseded",
        outcome: "superseded",
        end_reason: "moved_by_person",
      }),
    ).toBe("implementer · attempt 2 at In Progress · stopped: a person moved the card");
  });

  it("counts a claim's attempt at its column, not across the task (the M3 trials' 17)", () => {
    // A first QA claim, the task's sixth: attempt 1 at Verify, never "attempt 6".
    const qa = { role: "qa", stage: "Verify", column_attempt: 1 };
    expect(claimAttempt(qa)).toBe("attempt 1 at Verify");
    expect(
      claimSummary({ ...qa, state: "active", outcome: null, end_reason: null }),
    ).toBe("qa · attempt 1 at Verify · working");
    // A second implementer claim at In Progress is its second there.
    expect(claimAttempt({ stage: "In Progress", column_attempt: 2 })).toBe(
      "attempt 2 at In Progress",
    );
  });

  it("phrases heartbeat ages and spots a session that went quiet", () => {
    expect(heartbeatPhrase(20)).toBe("just now");
    expect(heartbeatPhrase(4 * 60 + 5)).toBe("4 min ago");
    expect(heartbeatPhrase(2 * 3600 + 10)).toBe("2 h ago");
    expect(claimLooksStale(10 * 60)).toBe(false);
    expect(claimLooksStale(16 * 60)).toBe(true);
    expect(claimLooksStale(16 * 60, 60)).toBe(false);
  });

  it("phrases how long a gate has waited", () => {
    expect(waitedPhrase(0.2)).toBe("12 min");
    expect(waitedPhrase(5.4)).toBe("5 h");
    expect(waitedPhrase(72)).toBe("3 d");
  });
});

describe("readiness and the timeline", () => {
  it("turns reason codes into plain language", () => {
    expect(reasonText("gate_open")).toBe("Waiting for a person to decide");
    expect(reasonText("some_new_reason")).toBe("some new reason");
    expect(reasonText(null)).toBe("");
  });

  it("describes timeline events", () => {
    expect(eventText({ kind: "delegated", data: { delegation: "agent" } })).toBe(
      "Delegated to agents",
    );
    expect(eventText({ kind: "delegated", data: { delegation: null, taken_over: true } })).toBe(
      "A person took the task over",
    );
    expect(
      eventText({
        kind: "claimed",
        data: { role: "implementer", stage: "In Progress", attempt: 1, pulled: true },
      }),
    ).toBe("Claimed as implementer in In Progress — pulled into the column");
    expect(
      eventText({
        kind: "claimed",
        data: { role: "qa", stage: "Verify", attempt: 6, column_attempt: 1, pulled: false },
      }),
    ).toBe("Claimed as qa in Verify (attempt 1 at Verify)");
    expect(
      eventText({ kind: "claim_ended", data: { outcome: "superseded", reason: "intake_off" } }),
    ).toBe("Claim ended: stopped (agent intake was switched off)");
    expect(eventText({ kind: "checks_evaluated", data: { target: "In Review", failures: [] } })).toBe(
      "Checks for In Review passed",
    );
    expect(
      eventText({ kind: "gate_decided", data: { decision: "approve", via: "pr_review" } }),
    ).toBe("Decided: Approve (via pr review)");
    expect(eventText({ kind: "something_new", data: {} })).toBe("something new");
  });
});

describe("refusalText", () => {
  it("pulls the message out of FastAPI error bodies", () => {
    expect(refusalText(new Error('{"detail":"Task not found"}'))).toBe("Task not found");
    expect(
      refusalText(new Error('{"detail":{"code":"not_an_approver","message":"You can\'t decide"}}')),
    ).toBe("You can't decide");
    expect(refusalText(new Error("Bad Gateway"))).toBe("Bad Gateway");
  });
});

describe("mirrored projects", () => {
  it("says what to move where, and words the clearance events", () => {
    expect(trackerMoveText({ key: "SHOP-12", provider: "jira", to_status: "In Review" })).toBe(
      "Move SHOP-12 to In Review in Jira",
    );
    expect(eventText({ kind: "cleared", data: { to: "In Review" } })).toMatch(/Cleared to move to In Review/);
    expect(eventText({ kind: "tracker_moved", data: { from: "To Do", to: "In Progress" } })).toBe(
      "The tracker moved it To Do → In Progress",
    );
    expect(eventText({ kind: "moved_without_clearance", data: { from: "In Review", to: "Done" } })).toMatch(
      /In Review → Done in the tracker without canopy's clearance/,
    );
    expect(reasonText("awaiting_tracker_move")).toMatch(/waiting for its tracker/);
  });
});

describe("merges and a person's own moves", () => {
  it("names the stages a merge skipped and the checks it did not meet", () => {
    const merged = (data: Record<string, unknown>) => eventText({ kind: "merged_ahead_of_stage", data });
    const unmet = [{ check: "pr_approved", label: "pr_approved", message: "No approval" }];
    expect(merged({ skipped: [], unmet, column: "Done" })).toBe(
      "PR merged — moved to Done without what it asks for: No approval",
    );
    expect(merged({ skipped: ["QA", "Sign-off"], unmet: [], column: "Shipped" })).toBe(
      "PR merged before QA, Sign-off ran — moved to Shipped",
    );
    expect(merged({ skipped: ["QA"] })).toBe("PR merged before QA ran — moved to done");
  });

  it("words a move past an undecided column", () => {
    expect(
      eventText({ kind: "moved_past_decision", data: { from: "In Review", to: "Done", stages: ["Sign-off"] } }),
    ).toBe("Moved In Review → Done past Sign-off with no decision, by someone who handed off work on it");
  });
});

describe("graduated autonomy", () => {
  it("words a pre-approval on the timeline", () => {
    expect(
      eventText({ kind: "pre_approved", data: { checkpoint: "plan", class: "tag:docs", still_asked: false } }),
    ).toBe("Pre-approved docs work: the plan checkpoint didn't need a person");
    expect(
      eventText({ kind: "pre_approved", data: { checkpoint: "handoff", class: "tag:docs", still_asked: true } }),
    ).toMatch(/skipped part of the hand-off checkpoint; a person still decides the rest/);
  });
});

describe("development profiles", () => {
  it("words a run below the floor on the timeline", () => {
    expect(
      eventText({
        kind: "profile_waived",
        data: { reason: "hotfix for the outage", violations: [{ field: "minimum" }], session: "s-1" },
      }),
    ).toBe(
      "Ran below the development profile's floor (1 shortfall), waived in the session: hotfix for the outage",
    );
    expect(eventText({ kind: "profile_waived", data: { reason: "spike" } })).toBe(
      "Ran below the development profile's floor, waived in the session: spike",
    );
  });

  it("says where a named pull request went when the sync's key match moved it", () => {
    const data = { repo: "acme/payments", number: 42, from_key: "PAY-1", to_key: "PAY-2" };
    expect(eventText({ kind: "pull_request_moved", data: { ...data, lost: true } })).toBe(
      "acme/payments#42 moved to PAY-2: the sync found that task's key in its title or branch",
    );
    expect(eventText({ kind: "pull_request_moved", data: { ...data, lost: false } })).toBe(
      "acme/payments#42 linked here by its key (PAY-1's hand-off had named it)",
    );
  });

  it("marks a pull request a hand-off only named", () => {
    expect(namedPullRequestNote("named")).toMatch(/state counts once the GitHub sync/);
    expect(namedPullRequestNote("keys")).toBeNull();
    expect(namedPullRequestNote(null)).toBeNull();
    expect(namedPullRequestNote(undefined)).toBeNull();
  });
});

describe("who holds a claim", () => {
  const claim = {
    role: "reviewer",
    stage: "Review",
    column_attempt: 1,
    state: "active" as const,
    outcome: null,
    end_reason: null,
    agent_label: "reviewer-laptop",
    holder_name: "Claire Dubois",
  };

  it("names the person in the drawer's active claim", () => {
    expect(claimWorkingText({ label: "reviewer-laptop", holder_name: "Claire Dubois" })).toBe(
      "An agent session of Claire Dubois (reviewer-laptop) is working on it",
    );
    expect(claimWorkingText({ label: null, holder_name: "Claire Dubois" })).toBe(
      "An agent session of Claire Dubois is working on it",
    );
    // Without a name (an older canopy) it says what it said.
    expect(claimWorkingText({ label: "reviewer-laptop" })).toBe("reviewer-laptop is working on it");
    expect(claimWorkingText({ label: null, holder_name: null })).toBe("An agent session is working on it");
  });

  it("says a claim that ended at a gate waits only while something still does", () => {
    const gated = { ...claim, state: "completed" as const, outcome: "gated" as const };
    expect(claimRowText(gated)).toBe("reviewer · attempt 1 at Review · waiting on a person · Claire Dubois");
    expect(claimRowText(gated, false)).toBe(
      "reviewer · attempt 1 at Review · stopped for a decision · Claire Dubois",
    );
    expect(gateClaimText({ ...gated, holder_name: undefined }, false)).toBe(
      "reviewer-laptop · reviewer · attempt 1 at Review · stopped for a decision",
    );
    // Only a gated claim is worded by whether it still waits.
    expect(claimRowText(claim, false)).toBe("reviewer · attempt 1 at Review · working · Claire Dubois");
  });

  it("adds the name to claim rows, the gate page's claim and the Agents view", () => {
    expect(claimRowText(claim)).toBe("reviewer · attempt 1 at Review · working · Claire Dubois");
    expect(claimRowText({ ...claim, holder_name: null })).toBe("reviewer · attempt 1 at Review · working");
    expect(gateClaimText(claim)).toBe("reviewer · attempt 1 at Review · working · Claire Dubois");
    expect(gateClaimText({ ...claim, holder_name: undefined })).toBe(
      "reviewer-laptop · reviewer · attempt 1 at Review · working",
    );
    expect(gateClaimText({ ...claim, holder_name: undefined, agent_label: null })).toBe(
      "An agent session · reviewer · attempt 1 at Review · working",
    );
    expect(agentsClaimLine(claim)).toBe(
      "Claire Dubois · reviewer-laptop · reviewer · attempt 1 at Review · working",
    );
    expect(agentsClaimLine({ ...claim, agent_label: null })).toBe(
      "Claire Dubois · reviewer · attempt 1 at Review · working",
    );
    expect(agentsClaimLine({ ...claim, holder_name: undefined, agent_label: null })).toBe(
      "agent · reviewer · attempt 1 at Review · working",
    );
  });

  it("says who recorded a review or QA report", () => {
    expect(artifactByline({ author_kind: "agent", author_name: "Claire Dubois" })).toBe(
      "by Claire Dubois (agent session)",
    );
    expect(artifactByline({ author_kind: "human", author_name: "Claire Dubois" })).toBe(
      "by Claire Dubois",
    );
    expect(artifactByline({ author_kind: "agent", author_name: "user 5" })).toBe(
      "by user 5 (agent session)",
    );
    expect(artifactByline({ author_kind: "agent" })).toBe("by an agent");
    expect(artifactByline({ author_kind: "human", author_name: null })).toBe("");
  });

  it("says a claim the caller may not have", () => {
    expect(reasonText("not_permitted")).toBe("Your sessions may not claim it");
  });
});

describe("a review's verdict per criterion", () => {
  const data = {
    criteria: [
      { criterion_ref: "AC-2.1", criterion_id: 1, verdict: "met", text: "Card stored" },
      { criterion_ref: "AC-2.2", criterion_id: 2, verdict: "met", text: "Retries once" },
      { criterion_ref: "AC-2.3", criterion_id: 3, verdict: "partly", note: "no log" },
      {
        criterion_ref: "AC-2.4",
        criterion_id: 4,
        verdict: "not_met",
        note: "times out",
        deferred_reason: "next sprint",
        text: "Answers in 2 s",
      },
    ],
  };

  it("reads the verdicts and leaves out anything else", () => {
    expect(criteriaOf(data).map((c) => c.criterion_ref)).toEqual(["AC-2.1", "AC-2.2", "AC-2.3", "AC-2.4"]);
    expect(criteriaOf(data)[3]).toEqual({
      criterion_ref: "AC-2.4",
      criterion_id: 4,
      verdict: "not_met",
      note: "times out",
      deferred_reason: "next sprint",
      text: "Answers in 2 s",
    });
    for (const junk of [null, undefined, 3, "x", [], {}, { criteria: "all met" }, { criteria: null }]) {
      expect(criteriaOf(junk)).toEqual([]);
    }
    expect(
      criteriaOf({
        criteria: [
          null,
          "AC-1",
          { verdict: "met" },
          { criterion_ref: "AC-1", verdict: "great" },
          { criterion_ref: "", verdict: "met" },
          { criterion_ref: "AC-2", verdict: "met", note: 4, deferred_reason: "", text: {} },
        ],
      }),
    ).toEqual([{ criterion_ref: "AC-2", verdict: "met" }]);
  });

  it("sums them up, leaving out the zero parts", () => {
    expect(criteriaSummary(criteriaOf(data))).toBe(
      "Reviewer's verdict per criterion: 2 met · 1 partly met · 1 not met",
    );
    expect(criteriaSummary([{ criterion_ref: "AC-1", verdict: "cannot_tell" }])).toBe(
      "Reviewer's verdict per criterion: 1 can't tell",
    );
    expect(criteriaSummary([])).toBe("");
  });

  it("adds how many must criteria the review did not judge", () => {
    const base = "Reviewer's verdict per criterion: 2 met · 1 partly met · 1 not met";
    const list = criteriaOf(data);
    expect(criteriaSummary(list, 1)).toBe(`${base} · 1 must criterion not judged`);
    expect(criteriaSummary(list, 2)).toBe(`${base} · 2 must criteria not judged`);
    expect(criteriaSummary(list, 0)).toBe(base);
    expect(criteriaSummary(list, null)).toBe(base);
    expect(criteriaSummary([], 2)).toBe("");
  });

  it("warns when a passing review left a criterion not marked met", () => {
    const list = criteriaOf(data);
    expect(unmetLine("pass", list)).toBe("The review says pass, but 2 criteria are not marked met.");
    expect(unmetLine("concerns", list.slice(2, 3))).toBe(
      "The review says concerns, but 1 criterion is not marked met.",
    );
    // Partly met and cannot tell count too, though neither says "not met".
    expect(unmetLine("pass", [{ criterion_ref: "AC-1", verdict: "cannot_tell" }])).toBe(
      "The review says pass, but 1 criterion is not marked met.",
    );
    expect(unmetLine("fail", list)).toBeNull();
    expect(unmetLine(null, list)).toBeNull();
    expect(unmetLine("pass", list.slice(0, 2))).toBeNull();
  });

  it("writes one line per criterion", () => {
    const [met, , partly, notMet] = criteriaOf(data);
    expect(CRITERION_VERDICT_TEXT).toEqual({
      met: "Met",
      partly: "Partly met",
      not_met: "Not met",
      cannot_tell: "Can't tell",
    });
    expect(criterionLine(met)).toBe("AC-2.1 · Met");
    expect(criterionLine(partly)).toBe("AC-2.3 · Partly met: no log");
    expect(criterionLine(notMet)).toBe(
      "AC-2.4 · Not met: times out · Reviewer's note on deferring: next sprint (not a waiver)",
    );
    expect(criterionLine({ criterion_ref: "AC-3", verdict: "cannot_tell", deferred_reason: "later" })).toBe(
      "AC-3 · Can't tell · Reviewer's note on deferring: later (not a waiver)",
    );
  });

  it("names the commit the reviewer gave, and only a commit", () => {
    expect(reviewedCommit({ head_sha: "1a2b3c4d5e6f7a8b" })).toBe("Reviewed commit 1a2b3c4");
    expect(reviewedCommit({ head_sha: "1a2b3c4" })).toBe("Reviewed commit 1a2b3c4");
    for (const bad of [{}, { head_sha: null }, { head_sha: "1a2b3c" }, { head_sha: "main" }, { head_sha: 1234567 }]) {
      expect(reviewedCommit(bad)).toBeNull();
    }
  });

  it("says when a review of a spec's task judged no criterion", () => {
    const none = "No verdict per criterion was recorded.";
    expect(criteriaMissingText({ kind: "review", data: {} }, true)).toBe(none);
    expect(criteriaMissingText({ kind: "review", data }, true)).toBeNull();
    expect(criteriaMissingText({ kind: "review", data: {} }, false)).toBeNull();
    expect(criteriaMissingText({ kind: "qa_report", data: {} }, true)).toBeNull();
    expect(criteriaMissingText({ kind: "handoff", data: {} }, true)).toBeNull();
  });
});

describe("why a person cannot sign off", () => {
  const who = "the project’s planners";

  it("names the reason", () => {
    expect(gateBlockedText("handed_off", who)).toBe(
      "You built part of this task, so someone else decides. It's for the project’s planners.",
    );
    expect(gateBlockedText("requester", who)).toBe(
      "This request came from your own agent session, so someone else decides. It's for the project’s planners.",
    );
    expect(gateBlockedText(null, who)).toBe("It's for the project’s planners.");
    expect(gateBlockedText(undefined, who)).toBe("It's for the project’s planners.");
  });

  it("notes how far the separation could go", () => {
    expect(separationText("authors")).toBe(
      "Everyone else who could decide built part of this, so its reviewer or QA may decide.",
    );
    expect(separationText("latest_author")).toBe(
      "Everyone who can decide built part of this; only the author of the latest hand-off is left out.",
    );
    expect(separationText("none")).toBe("No one else can decide this, so someone who worked on it may.");
    for (const v of ["all", undefined, null, 3, "constructor", "__proto__"]) {
      expect(separationText(v)).toBeNull();
    }
  });

  it("says 'you' for a self-approval only to a viewer who worked on the task", () => {
    const you = "No one else can decide this, so you may, although you worked on it.";
    const other = "No one else can decide this, so someone who worked on it may.";
    const past = "No one else could decide this, so someone who worked on it was allowed to.";
    expect(separationText("none", { decided: false, worked: true })).toBe(you);
    expect(separationText("none", { decided: false, worked: false })).toBe(other);
    expect(separationText("none", { decided: true, worked: true })).toBe(past);
    expect(separationText("none", { decided: true, worked: false })).toBe(past);
    // The other levels read the same for everyone.
    expect(separationText("authors", { decided: true, worked: true })).toBe(separationText("authors"));
  });

  it("counts a hand-off author and the requester as having worked on the task", () => {
    const gate = { evidence: { handed_off_user_ids: [2, 3] }, requested_by_user_id: 4 };
    expect(workedOnGate(gate, 2)).toBe(true);
    expect(workedOnGate(gate, 4)).toBe(true);
    expect(workedOnGate(gate, 5)).toBe(false);
    expect(workedOnGate(gate, undefined)).toBe(false);
    expect(workedOnGate({ evidence: {}, requested_by_user_id: null }, 1)).toBe(false);
    expect(workedOnGate({ evidence: { handed_off_user_ids: "2" }, requested_by_user_id: null }, 2)).toBe(false);
  });

  it("gives the merge note only when the gate's own note does not already say it", () => {
    const merged = "The pull request was merged by someone who worked on this task";
    expect(mergeNoteText({ evidence: { merge_note: merged }, response_note: "because" })).toBe(merged);
    expect(mergeNoteText({ evidence: { merge_note: merged }, response_note: null })).toBe(merged);
    expect(mergeNoteText({ evidence: { merge_note: merged }, response_note: merged })).toBeNull();
    expect(mergeNoteText({ evidence: {}, response_note: null })).toBeNull();
    expect(mergeNoteText({ evidence: { merge_note: 3 }, response_note: null })).toBeNull();
  });
});
