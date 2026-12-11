import { describe, expect, it } from "vitest";

import { ApiError } from "../api/client";
import type { CheckRead, FeatureCard, FeatureCockpit, LifecycleStage, StageView } from "../api/types";
import {
  STAGES,
  advanceNeeds,
  checkTone,
  checksText,
  closeNeeds,
  daysText,
  draftChanges,
  eventActor,
  eventText,
  hoursText,
  isFinal,
  layoutBoard,
  lifecycleRefusal,
  nextStage,
  stagesAhead,
  stagesBehind,
  storiesText,
  storyShare,
  toDraft,
  waivedText,
  waiversFrom,
} from "./lifecycle";

function card(over: Partial<FeatureCard>): FeatureCard {
  return {
    id: 1,
    key: "PAY-F1",
    number: 1,
    project_id: 1,
    project_key: "PAY",
    title: "Refunds",
    size: null,
    stage: "idea",
    state: "active",
    stage_entered_at: "2026-11-01T00:00:00",
    days_in_stage: 1,
    closed_at: null,
    created_at: "2026-11-01T00:00:00",
    owner_engineer_id: null,
    owner_name: null,
    outcome_id: null,
    epic_task_id: null,
    checks: [],
    passing: 0,
    failing: 0,
    blocking: 0,
    waiting: null,
    stories: { total: 0, started: 0, built: 0, reviewed: 0, done: 0 },
    behind: [],
    next_step: { text: "", action: null, waiting_on: null },
    ...over,
  };
}

function check(over: Partial<CheckRead>): CheckRead {
  return {
    key: "owner_set",
    label: "An owner is named",
    status: "fail",
    cls: "record",
    effort: "medium",
    asked: true,
    blocks: true,
    detail: "",
    todo: "",
    waivable: true,
    people_only: false,
    evidence: [],
    ...over,
  };
}

function stage(name: LifecycleStage, checks: CheckRead[], current = false): StageView {
  return {
    stage: name,
    index: STAGES.indexOf(name),
    current,
    reached: current,
    effort: "medium",
    checks,
    kinds_expected: [],
    kinds_present: [],
  };
}

function cockpit(at: LifecycleStage, stages: StageView[]): Pick<FeatureCockpit, "stage" | "stages"> {
  return { stage: at, stages };
}

describe("stages", () => {
  it("runs from idea to learn, each move forward or back", () => {
    expect(STAGES).toHaveLength(9);
    expect(nextStage("idea")).toBe("requirements");
    expect(nextStage("learn")).toBeNull();
    expect(stagesAhead("release")).toEqual(["learn"]);
    expect(stagesBehind("design")).toEqual(["idea", "requirements"]);
    expect(stagesBehind("idea")).toEqual([]);
    expect(isFinal("closed")).toBe(true);
    expect(isFinal("paused")).toBe(false);
  });
});

describe("layoutBoard", () => {
  it("puts live features in their stage's column, waits first, and the finished apart", () => {
    const board = {
      columns: STAGES.map((s) => ({ stage: s, label: s })),
      features: [
        card({ id: 1, number: 1, stage: "design", days_in_stage: 9 }),
        card({
          id: 2,
          number: 2,
          stage: "design",
          days_in_stage: 2,
          waiting: { check: "design_approved", what: "x", since: "2026-11-01T00:00:00", hours: 30 },
        }),
        card({ id: 3, number: 3, stage: "design", days_in_stage: 12 }),
        card({ id: 4, number: 4, stage: "learn", state: "closed", closed_at: "2026-10-01T00:00:00" }),
        card({ id: 5, number: 5, stage: "plan", state: "abandoned", closed_at: "2026-11-02T00:00:00" }),
        card({ id: 6, number: 6, stage: "build", state: "paused" }),
      ],
    };
    const layout = layoutBoard(board);
    expect(layout.columns.find((c) => c.stage === "design")?.cards.map((c) => c.id)).toEqual([2, 3, 1]);
    expect(layout.columns.find((c) => c.stage === "build")?.cards.map((c) => c.id)).toEqual([6]);
    expect(layout.columns.find((c) => c.stage === "learn")?.cards).toEqual([]);
    expect(layout.finished.map((c) => c.id)).toEqual([5, 4]);
  });
});

describe("checks at a glance", () => {
  it("tones a check by what it does to the move", () => {
    expect(checkTone({ status: "pass", asked: true, blocks: false })).toBe("pass");
    expect(checkTone({ status: "fail", asked: true, blocks: true })).toBe("block");
    expect(checkTone({ status: "fail", asked: true, blocks: false })).toBe("fail");
    expect(checkTone({ status: "fail", asked: false, blocks: false })).toBe("skip");
    expect(checkTone({ status: "n/a", asked: true, blocks: false })).toBe("skip");
  });

  it("counts the asked checks", () => {
    expect(checksText({ passing: 0, failing: 0, blocking: 0 })).toBe("no checks asked");
    expect(checksText({ passing: 1, failing: 0, blocking: 0 })).toBe("its check passes");
    expect(checksText({ passing: 3, failing: 0, blocking: 0 })).toBe("all 3 checks pass");
    expect(checksText({ passing: 2, failing: 2, blocking: 1 })).toBe("2 of 4 checks pass · 1 blocking");
  });
});

describe("time and stories", () => {
  it("says how long in words", () => {
    expect(daysText(0.4)).toBe("today");
    expect(daysText(1.2)).toBe("1 day");
    expect(daysText(12.9)).toBe("12 days");
    expect(hoursText(0.5)).toBe("under an hour");
    expect(hoursText(30.2)).toBe("30 h");
    expect(hoursText(80)).toBe("3 days");
  });

  it("reads the stories' progress", () => {
    expect(storiesText({ total: 0, started: 0, built: 0, reviewed: 0, done: 0 })).toBe("no stories yet");
    expect(storiesText({ total: 1, started: 1, built: 1, reviewed: 1, done: 1 })).toBe("1 of 1 story done");
    expect(storiesText({ total: 5, started: 4, built: 3, reviewed: 2, done: 2 })).toBe("2 of 5 stories done");
    expect(storyShare({ total: 4, started: 4, built: 4, reviewed: 2, done: 1 })).toBe(0.25);
    expect(storyShare({ total: 0, started: 0, built: 0, reviewed: 0, done: 0 })).toBe(0);
  });
});

describe("advanceNeeds", () => {
  it("reads the current stage's failing checks by class and effort", () => {
    const needs = advanceNeeds(
      cockpit("requirements", [
        stage(
          "requirements",
          [
            check({ key: "prd_registered", blocks: true }),
            check({ key: "criteria_verifiable", blocks: false }),
            check({ key: "prd_approved", cls: "approval", blocks: true }),
            check({ key: "spec_approved", status: "pass" }),
          ],
          true,
        ),
      ]),
    );
    expect(needs.target).toBe("design");
    expect(needs.needReason.map((c) => c.key)).toEqual(["prd_registered"]);
    expect(needs.recorded.map((c) => c.key)).toEqual(["criteria_verifiable"]);
    expect(needs.approvals.map((c) => c.key)).toEqual(["prd_approved"]);
    expect(needs.mustGive).toEqual([]);
  });

  it("asks a reason for every failing record of a skipped stage, and never waives a door", () => {
    const needs = advanceNeeds(
      cockpit("idea", [
        stage("idea", [check({ key: "owner_set", status: "pass" })], true),
        stage("requirements", [check({ key: "prd_registered", blocks: false })]),
        stage("design", [
          check({ key: "one_way_decisions_accepted", cls: "door" }),
          check({ key: "design_approved", cls: "approval", effort: "heavy" }),
          check({ key: "x_light", cls: "approval", asked: false, effort: "light" }),
        ]),
        stage("plan", [check({ key: "plan_finalised" })]),
      ]),
      "plan",
    );
    expect(needs.needReason.map((c) => c.key)).toEqual(["prd_registered"]);
    expect(needs.mustGive.map((c) => c.key)).toEqual(["one_way_decisions_accepted", "design_approved"]);
    expect(needs.approvals).toEqual([]);
    // the target's own checks are not this move's
    expect([...needs.needReason, ...needs.recorded].map((c) => c.key)).not.toContain("plan_finalised");
  });

  it("asks nothing of a target behind or the last stage", () => {
    expect(advanceNeeds(cockpit("learn", []))).toMatchObject({ target: null, needReason: [] });
    expect(advanceNeeds(cockpit("design", []), "idea").needReason).toEqual([]);
  });

  it("closing needs each failing learn check waived", () => {
    const failing = closeNeeds({
      stages: [stage("learn", [check({ key: "retro_done" }), check({ key: "feature_record", status: "pass" })])],
    });
    expect(failing.map((c) => c.key)).toEqual(["retro_done"]);
  });

  it("sends only the checks given a reason", () => {
    expect(waiversFrom({ a: " told so ", b: "  ", c: "x" }, ["a", "b"])).toEqual([{ check: "a", reason: "told so" }]);
  });
});

describe("lifecycleRefusal", () => {
  it("reads canopy's code, message and the checks that stopped a move", () => {
    const body = JSON.stringify({
      detail: {
        code: "exit_checks_failing",
        message: "1 exit check(s) block PAY-F1 from design",
        target: "design",
        checks: [{ key: "prd_registered", label: "The PRD is registered", todo: "Register it", waivable: true }],
      },
    });
    const refusal = lifecycleRefusal(new ApiError(409, body));
    expect(refusal.code).toBe("exit_checks_failing");
    expect(refusal.message).toContain("block PAY-F1");
    expect(refusal.checks).toEqual([
      { key: "prd_registered", label: "The PRD is registered", todo: "Register it", waivable: true, people_only: false },
    ]);
  });

  it("reads a plain detail, a validation list and a bare error", () => {
    expect(lifecycleRefusal(new ApiError(404, JSON.stringify({ detail: "Not Found" }))).message).toBe("Not Found");
    const listed = lifecycleRefusal(
      new ApiError(422, JSON.stringify({ detail: [{ loc: ["body", "title"], msg: "too long" }] })),
    );
    expect(listed.message).toBe("canopy did not take title.");
    expect(lifecycleRefusal(new ApiError(502, "Bad Gateway")).message).toBe("Bad Gateway");
    expect(lifecycleRefusal(new Error("offline")).code).toBeNull();
  });
});

describe("history", () => {
  it("says each move in words", () => {
    expect(eventText({ move: "created", from_stage: null, to_stage: "idea" })).toBe("Added as an idea");
    expect(eventText({ move: "advanced", from_stage: "plan", to_stage: "build" })).toBe("Plan → Build");
    expect(eventText({ move: "reopened", from_stage: "build", to_stage: "design" })).toBe(
      "Reopened at Design (from Build)",
    );
    expect(eventText({ move: "paused", from_stage: "plan", to_stage: "plan" })).toBe("Paused in Plan");
    expect(eventText({ move: "closed", from_stage: "learn", to_stage: "learn" })).toBe("Closed");
  });

  it("names who moved it and what was waived", () => {
    expect(eventActor({ actor_kind: "system", actor: "canopy" })).toBe("canopy, following its stories");
    expect(eventActor({ actor_kind: "agent", actor: "Ana (agent)" })).toBe("Ana (agent)");
    expect(
      waivedText({
        waived: [
          { check: "prd_approved", reason: "go on", kind: "go_on" },
          { check: "prd_registered", reason: "the PRD is the ticket", kind: "waiver" },
        ],
      }),
    ).toEqual(["went on past prd_approved", "prd_registered waived: the PRD is the ticket"]);
  });
});

describe("the idea's form", () => {
  const base = {
    title: "Refunds",
    idea: null,
    for_whom: "Shoppers",
    why_now: null,
    size: null,
    owner_engineer_id: 3,
    outcome_id: null,
    no_outcome: false,
    epic_task_id: null,
  } as unknown as FeatureCockpit;

  it("holds the feature's fields as a form does, and sends only what changed", () => {
    const draft = toDraft(base);
    expect(draft).toMatchObject({ title: "Refunds", idea: "", for_whom: "Shoppers", owner: "3", outcome: "" });
    expect(draftChanges(base, draft)).toEqual({});
    expect(
      draftChanges(base, { ...draft, idea: "  Shoppers refund it themselves ", owner: "", size: "m", no_outcome: true }),
    ).toEqual({ idea: "Shoppers refund it themselves", owner_engineer_id: null, size: "m", no_outcome: true });
    expect(draftChanges(base, { ...draft, for_whom: "   " })).toEqual({ for_whom: null });
  });
});
