import { describe, expect, it } from "vitest";

import type { ClaimProfile, Distinctness } from "../api/types";
import {
  citationKind,
  citationsOf,
  claimProfileText,
  distinctText,
  distinctWarns,
  provenanceLines,
  provenanceOf,
  qaCaseText,
  qaCasesOf,
} from "./provenance";

describe("an artifact's provenance", () => {
  it("is null without one, and keeps only the shapes it knows", () => {
    expect(provenanceOf({})).toBeNull();
    expect(provenanceOf({ provenance: "a string" })).toBeNull();
    expect(provenanceOf({ provenance: {} })).toBeNull();
    const p = provenanceOf({
      provenance: {
        suite: "0.25.0",
        contract: "2.2",
        profile: { effort: "heavy", kits: ["backend", 3], skipped: ["ux"] },
        reasoning: { "change-reviewer": "high", odd: 1 },
        cross_validation: { blind_second_review: true, verified: 3, refuted: 1 },
        distinct: "session",
      },
    });
    expect(p?.profile).toEqual({ effort: "heavy", stages: [], kits: ["backend"], skipped: ["ux"], waived: [] });
    expect(p?.reasoning).toEqual({ "change-reviewer": "high" });
  });

  it("reads as lines", () => {
    const p = provenanceOf({
      provenance: {
        suite: "0.25.0",
        contract: "2.2",
        profile: { effort: "heavy", kits: ["backend"], waived: ["pr-size"] },
        reasoning: { "change-reviewer": "high" },
        cross_validation: { blind_second_review: false, verified: 2 },
        distinct: "token",
      },
    });
    expect(p && provenanceLines(p)).toEqual([
      "Learning suite 0.25.0 (contract 2.2)",
      "Profile: heavy effort · kits backend · waived pr-size",
      "Reasoning: change-reviewer high",
      "Cross-validation: no blind second review; 2 finding(s) verified, 0 refuted",
      "The suite saw it as distinct by token",
    ]);
  });

  it("names what each citation is", () => {
    expect(citationsOf({ citations: ["ADR-0012", 4, "DR:migrations-reversible"] })).toEqual([
      "ADR-0012",
      "DR:migrations-reversible",
    ]);
    expect(citationsOf({})).toEqual([]);
    expect(citationKind("ADR-12")).toBe("decision");
    expect(citationKind("DR:migrations-reversible")).toBe("rule");
    expect(citationKind("PAY-F3:AC-1.2")).toBe("criterion");
    expect(citationKind("AC-2")).toBe("criterion");
    expect(citationKind("CTX:services/refunds/export.py")).toBe("context");
    expect(citationKind("[ORG:a1b2]")).toBe("organisation");
    expect(citationKind("QA-3DS-1")).toBe("other");
  });
});

describe("how distinct a review's session was", () => {
  const d: Distinctness = {
    level: "session",
    label: "the same person, a separate session (as the sessions say)",
    compared_with: "handoff",
    handoff_id: 7,
    role: "implementer",
  };

  it("says it against the build's hand-off, and warns only when it was the same", () => {
    expect(distinctText(d)).toBe(
      "Compared with the implementer’s hand-off: the same person, a separate session (as the sessions say)",
    );
    expect(distinctText({ ...d, role: null })).toBe(
      "Compared with the hand-off: the same person, a separate session (as the sessions say)",
    );
    expect(distinctWarns(d)).toBe(false);
    expect(distinctWarns({ ...d, level: "same", label: "the same session" })).toBe(true);
  });
});

describe("a claim's profile", () => {
  const profile: ClaimProfile = {
    stage: "review",
    effort: "heavy",
    effective: { effort: "medium", kits: ["backend", "ux"] },
    violations: [{ field: "effort", stage: null, value: "light", floor: "heavy" }],
  };

  it("reads as one line, or nothing standalone", () => {
    expect(claimProfileText(profile)).toBe("review · heavy effort · kits backend, ux · 1 choice below a floor");
    expect(claimProfileText({ ...profile, stage: null, violations: [], effective: {} })).toBe("heavy effort");
    expect(claimProfileText(null)).toBeNull();
    expect(claimProfileText(undefined)).toBeNull();
  });
});

describe("a QA report's cases", () => {
  it("keep their criterion and reference, and say what they did to it", () => {
    const cases = qaCasesOf({
      cases: [
        { criterion_id: 31, ref: "QA-3DS-1", steps: "pay", expected: "frame", actual: "frame", result: "pass" },
        { criterion_id: 32, ref: " ", result: "skipped" },
        { steps: "an edge", result: "fail" },
        "not a case",
      ],
    });
    expect(cases.map(qaCaseText)).toEqual([
      "QA-3DS-1 · pass — sets its criterion",
      "A case · skipped — leaves its criterion as it was",
      "A case · fail",
    ]);
    expect(qaCasesOf({})).toEqual([]);
  });
});
