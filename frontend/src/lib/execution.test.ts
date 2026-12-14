import { describe, expect, it } from "vitest";

import {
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
      attempt: 2,
      stage_attempt: 2,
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
    const qa = { role: "qa", stage: "Verify", attempt: 6, stage_attempt: 1 };
    expect(claimAttempt(qa)).toBe("attempt 1 at Verify");
    expect(
      claimSummary({ ...qa, state: "active", outcome: null, end_reason: null }),
    ).toBe("qa · attempt 1 at Verify · working");
    // A claim made before canopy counted the column's attempts says what it does know.
    expect(claimAttempt({ ...qa, stage_attempt: null })).toBe("claim 6 on the task");
    expect(claimAttempt({ stage: "Verify", attempt: 6 })).toBe(
      "claim 6 on the task",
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
    ).toBe("Claimed as implementer in In Progress (claim 1 on the task) — pulled into the column");
    expect(
      eventText({
        kind: "claimed",
        data: { role: "qa", stage: "Verify", attempt: 6, stage_attempt: 1, pulled: false },
      }),
    ).toBe("Claimed as qa in Verify (attempt 1 at Verify, claim 6 on the task)");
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
