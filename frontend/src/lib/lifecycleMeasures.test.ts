import { describe, expect, it } from "vitest";

import type { LifecycleMetrics, StageTime } from "../api/types";
import {
  daysShort,
  hasFeatures,
  hoursShort,
  reopensText,
  shareText,
  slowestHint,
  slowestStage,
  stageRows,
  trendColumns,
  waitKindLabel,
  waiverText,
} from "./lifecycleMeasures";

const stage = (s: Partial<StageTime> & Pick<StageTime, "stage">): StageTime => ({
  left: 0,
  features_left: s.left ?? 0,
  p50_days: null,
  p85_days: null,
  now: 0,
  ...s,
});

describe("the lifecycle measures' wording", () => {
  it("says what is missing instead of a zero", () => {
    expect(daysShort(null)).toBe("—");
    expect(daysShort(0.4)).toBe("under a day");
    expect(daysShort(2.25)).toBe("2.3 d");
    expect(hoursShort(undefined)).toBe("—");
    expect(hoursShort(5)).toBe("5 h");
    expect(shareText(null)).toBe("—");
    expect(shareText(0.333)).toBe("33%");
  });

  it("names what a person was asked", () => {
    expect(waitKindLabel("doc_approval")).toBe("Document approval");
    expect(waitKindLabel("plan_approval")).toBe("Plan approval");
    expect(waitKindLabel("something_new")).toBe("something new");
  });

  it("lists the stages in lifecycle order, leaving out the empty ones", () => {
    const rows = stageRows([
      stage({ stage: "build", left: 4, p50_days: 3, p85_days: 6.5, now: 1 }),
      stage({ stage: "idea", left: 5, p50_days: 1 }),
      stage({ stage: "design" }),
      stage({ stage: "review", now: 2 }),
    ]);
    expect(rows.map((r) => r.stage)).toEqual(["idea", "build", "review"]);
    expect(rows[1]).toMatchObject({ label: "Build", p50: "3 d", p85: "6.5 d", left: 4, features: 4, now: 1 });
    expect(rows[2]).toMatchObject({ p50: "—", p85: "—" });
  });

  it("finds the slowest stage by P85, else P50", () => {
    expect(slowestStage([])).toBeNull();
    const slow = slowestStage([
      stage({ stage: "idea", p50_days: 9 }),
      stage({ stage: "build", p50_days: 3, p85_days: 8 }),
      stage({ stage: "plan" }),
    ]);
    expect(slow?.stage).toBe("idea");
  });

  it("names the percentile the slowest stage was found by", () => {
    expect(slowestHint(null)).toBe("No stage left in the window");
    expect(slowestHint(stage({ stage: "build", p50_days: 3, p85_days: 8 }))).toBe("P85 8 d");
    expect(slowestHint(stage({ stage: "idea", p50_days: 6 }))).toBe("median 6 d");
  });

  it("stacks each week's stages in order and scales by the fullest week", () => {
    const { columns, max } = trendColumns([
      { week_ending: "2026-11-01", partial: false, by_stage: { build: 2, idea: 1 } },
      { week_ending: "2026-11-08", partial: false, by_stage: { verify: 4, build: 0 } },
      { week_ending: "2026-11-15", partial: true, by_stage: {} },
    ]);
    expect(max).toBe(4);
    expect(columns[0].parts).toEqual([
      { stage: "idea", count: 1 },
      { stage: "build", count: 2 },
    ]);
    expect(columns[1].parts).toEqual([{ stage: "verify", count: 4 }]);
    expect(columns[2]).toEqual({ week: "2026-11-15", partial: true, total: 0, parts: [] });
    expect(trendColumns([]).max).toBe(0);
  });

  it("words the rework and the waivers", () => {
    expect(
      reopensText([
        { from_stage: "review", to_stage: "build", count: 2 },
        { from_stage: "verify", to_stage: "build", count: 1 },
      ]),
    ).toBe("Review → Build (2) · Verify → Build (1)");
    expect(waiverText({ check: "design_approved", label: "Design approved", stage: "design", waived: 2, went_on: 1 }))
      .toBe("Design approved: waived 2, gone on past 1");
    expect(waiverText({ check: "x", label: "Plan approved", stage: null, waived: 0, went_on: 3 }))
      .toBe("Plan approved: gone on past 3");
  });

  it("shows a line, not empty cards, for a scope without features", () => {
    const features: LifecycleMetrics["features"] = { total: 0, active: 0, paused: 0, closed: 0, abandoned: 0 };
    expect(hasFeatures({ features })).toBe(false);
    expect(hasFeatures({ features: { ...features, total: 1, active: 1 } })).toBe(true);
  });
});
