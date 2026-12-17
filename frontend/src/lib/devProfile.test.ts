import { describe, expect, it } from "vitest";

import type { EffectiveProfileRead } from "../api/types";
import {
  effectiveRows,
  formToWrite,
  fromText,
  isConnected,
  keptKitsText,
  ownRows,
  parseMinimum,
  parseNames,
  parseStages,
  raisedText,
  refusalDetail,
  standaloneReason,
  toForm,
  violationText,
  vocabularyChangeText,
  vocabularySummary,
} from "./devProfile";

const READ: EffectiveProfileRead = {
  task: "PAY-43",
  effective: {
    effort: "medium",
    stages: { review: "heavy" },
    kits: ["frontend", "ux"],
    skip: ["source:slack"],
    lead: null,
    minimum: "medium",
    minimum_stages: {},
    required: ["security"],
    verify_on: null,
  },
  from: {
    effort: "project",
    "stages.review": "task",
    kits: "task",
    "skip.source:slack": "project",
    minimum: "project",
    "required.security": "project",
  },
  violations: [],
  raised: [],
  layers: [
    { level: "task", key: "PAY-43", profile: { kits: ["frontend", "ux"] } },
    { level: "project", key: "PAY", profile: { effort: "medium" } },
  ],
  unknown: [],
  names_checked: true,
};

describe("the link", () => {
  it("is connected only when it says so", () => {
    expect(isConnected({ mode: "connected" })).toBe(true);
    expect(isConnected({ mode: "standalone" })).toBe(false);
    expect(isConnected(null)).toBe(false);
    expect(isConnected(undefined)).toBe(false);
  });

  it("explains why canopy works alone", () => {
    expect(standaloneReason("link_off")).toMatch(/not connected/);
    expect(standaloneReason("gate_off")).toMatch(/Feature gates/);
    expect(standaloneReason(null)).toBe("canopy works alone.");
  });
});

describe("parsing the editor's inputs", () => {
  it("reads names once each, split on commas and spaces", () => {
    expect(parseNames("pythonic, frontend  ux,,pythonic")).toEqual(["pythonic", "frontend", "ux"]);
    expect(parseNames("   ")).toEqual([]);
  });

  it("reads stages as stage=level, refusing anything else", () => {
    expect(parseStages("review=heavy, verify=heavy")).toEqual({ review: "heavy", verify: "heavy" });
    expect(parseStages("")).toEqual({});
    expect(parseStages("review")).toBeNull();
    expect(parseStages("review=heavy=x")).toBeNull();
  });

  it("reads a floor as a level or a level per stage", () => {
    expect(parseMinimum("medium")).toBe("medium");
    expect(parseMinimum("review=heavy")).toEqual({ review: "heavy" });
    expect(parseMinimum("  ")).toBeNull();
  });
});

describe("the write a form makes", () => {
  it("round-trips a stored profile without changing anything", () => {
    const stored = {
      effort: "medium",
      stages: { review: "heavy" },
      kits: ["pythonic"],
      minimum: { review: "heavy" },
      required: ["security"],
    };
    const { body, problems } = formToWrite(toForm(stored), stored, { floor: true });
    expect(problems).toEqual([]);
    expect(body).toEqual({});
  });

  it("sends only what changed, and null for what was emptied", () => {
    const stored = { effort: "medium", kits: ["pythonic"], note: "why" };
    const form = { ...toForm(stored), effort: "heavy", kits: "", note: "why" };
    expect(formToWrite(form, stored, { floor: true }).body).toEqual({ effort: "heavy", kits: null });
  });

  it("leaves a stored empty list alone when the person did not touch it", () => {
    // kits: [] is "no kits" and verify_on: [] "nowhere"; an untouched input sends neither.
    const stored = { effort: "medium", kits: [], verify_on: [] };
    expect(formToWrite(toForm(stored), stored, { floor: true }).body).toEqual({});
    const form = { ...toForm(stored), effort: "heavy" };
    expect(formToWrite(form, stored, { floor: true }).body).toEqual({ effort: "heavy" });
    // Text that changes and reads the same sends nothing either.
    const same = { ...toForm({ kits: ["pythonic"] }), kits: " pythonic, " };
    expect(formToWrite(same, { kits: ["pythonic"] }, { floor: true }).body).toEqual({});
  });

  it("leaves the floor out when the editor may not change it", () => {
    const form = { ...toForm({}), minimum: "heavy", required: "security", effort: "heavy" };
    expect(formToWrite(form, {}, { floor: false }).body).toEqual({ effort: "heavy" });
    expect(formToWrite(form, {}, { floor: true }).body).toEqual({
      effort: "heavy",
      minimum: "heavy",
      required: ["security"],
    });
  });

  it("names the inputs it cannot read", () => {
    const form = { ...toForm({}), stages: "review", minimum: "review=" };
    const { problems } = formToWrite(form, {}, { floor: true });
    expect(problems).toHaveLength(2);
  });
});

describe("reading an effective profile", () => {
  it("says where each value came from, with the layer's key", () => {
    expect(fromText(READ, "project")).toBe("project PAY");
    expect(fromText(READ, "task")).toBe("task PAY-43");
    expect(fromText(READ, "feature")).toBe("feature");
    expect(fromText(READ, undefined)).toBe("");
  });

  it("lists the values, the floor apart", () => {
    const rows = effectiveRows(READ);
    expect(rows.map((r) => [r.label, r.value, r.from])).toEqual([
      ["Effort", "medium", "project PAY"],
      ["Effort at review", "heavy", "task PAY-43"],
      ["Kits", "frontend, ux", "task PAY-43"],
      ["Left out", "source:slack", "project PAY"],
      ["Floor", "medium", "project PAY"],
      ["Never skipped", "security", "project PAY"],
    ]);
    expect(rows.filter((r) => r.floor).map((r) => r.label)).toEqual(["Floor", "Never skipped"]);
  });

  it("reads unset values as the suite's defaults", () => {
    const empty: EffectiveProfileRead = {
      ...READ,
      effective: { ...READ.effective, effort: null, stages: {}, kits: null, skip: [], minimum: null, required: [] },
      from: {},
    };
    const rows = effectiveRows(empty);
    expect(rows[0].value).toMatch(/default/);
    expect(rows.find((r) => r.label === "Kits")?.value).toBe("every kit the suite picks");
  });

  it("words violations and raises", () => {
    expect(
      violationText(
        { field: "effort", stage: null, value: "light", floor: "medium", chosen_at: "task", floor_at: "project" },
        READ
      )
    ).toBe("Effort light at task PAY-43 is below the floor medium set at project PAY.");
    expect(
      violationText({ field: "kits", stage: null, value: ["ux"], floor: ["security"], chosen_at: "task", floor_at: "project" })
    ).toMatch(/leave out security/);
    expect(
      raisedText({ field: "stages", stage: "review", value: "light", to: "heavy", floor_at: "project" }, READ)
    ).toBe("Effort at review raised from light to heavy by the floor at project PAY.");
  });
});

describe("the admin card", () => {
  it("says what the vocabulary lost and added", () => {
    expect(vocabularyChangeText({})).toBe("");
    expect(
      vocabularyChangeText({ lost: ["perf"], added: ["ux"], from_version: "0.18.0", to_version: "0.19.0" })
    ).toBe("The suite's vocabulary dropped perf; added ux (0.18.0 → 0.19.0).");
  });

  it("leaves the versions out when only the session differs", () => {
    expect(
      vocabularyChangeText({ lost: [], added: ["shell"], from_version: "0.34.1", to_version: "0.34.1" })
    ).toBe("The suite's vocabulary added shell.");
    expect(vocabularyChangeText({ lost: ["pythonic.typing"], to_version: "0.34.1" })).toBe(
      "The suite's vocabulary dropped pythonic.typing."
    );
  });

  it("lists the kits kept from earlier handshakes", () => {
    const now = new Date("2026-12-16T12:00:00Z");
    expect(keptKitsText({}, now)).toBe("");
    expect(keptKitsText({ kits_not_in_last_handshake: [] }, now)).toBe("");
    expect(
      keptKitsText(
        {
          kit_keep_days: 30,
          kits_not_in_last_handshake: [
            { kit: "shell", last_seen: "2026-12-13T12:00:00", repo: "acme/tools" },
            { kit: "terraform", last_seen: "2026-12-16T11:30:00", repo: null },
          ],
        },
        now
      )
    ).toBe(
      "Kits bound in other sessions, kept until 30 days unseen: shell (last seen 3 days ago, in acme/tools), " +
        "terraform (last seen 30 min ago)."
    );
  });

  it("counts the vocabulary's names", () => {
    expect(vocabularySummary({ kits: { pythonic: {}, frontend: {} }, concerns: ["security"] })).toBe(
      "2 kits · 1 concern"
    );
    expect(vocabularySummary({})).toBe("no names yet");
  });
});

describe("a stored profile and a refused write", () => {
  it("lists only what a scope sets, the floor marked", () => {
    const rows = ownRows({ effort: "heavy", kits: [], minimum: { review: "heavy" }, required: ["security"] });
    expect(rows.map((r) => [r.label, r.value, r.floor])).toEqual([
      ["Effort", "heavy", false],
      ["Kits", "none", false],
      ["Floor", "review=heavy", true],
      ["Never skipped", "security", true],
    ]);
    expect(ownRows(null)).toEqual([]);
  });

  it("reads a refusal's message and its violations", () => {
    const body = JSON.stringify({
      detail: {
        code: "below_floor",
        message: "Below the floor",
        violations: [{ field: "effort", stage: null, value: "light", floor: "medium", chosen_at: "task", floor_at: "project" }],
      },
    });
    const read = refusalDetail(new Error(body));
    expect(read.message).toBe("Below the floor");
    expect(read.violations).toHaveLength(1);
    expect(refusalDetail(new Error("plain")).message).toBe("plain");
    const schema = JSON.stringify({
      detail: [
        {
          type: "string_pattern_mismatch",
          loc: ["body", "skip", 0],
          msg: "String should match pattern '^(?:path:.+)$'",
          input: "path:a b",
        },
        {
          type: "string_too_long",
          loc: ["body", "note"],
          msg: "String should have at most 200 characters",
          input: "n",
        },
      ],
    });
    const refused = refusalDetail(new Error(schema));
    expect(refused.message).toBe("The profile holds values canopy does not take; nothing was saved.");
    expect(refused.problems.map((p) => [p.field, p.value])).toEqual([
      ["skip.0", "path:a b"],
      ["note", "n"],
    ]);
    expect(refused.problems[0].problem).toContain("at most 200");
    expect(refused.problems[1].problem).toBe("String should have at most 200 characters");
    expect(refusalDetail(new Error(JSON.stringify({ detail: "No" }))).message).toBe("No");
  });
});
