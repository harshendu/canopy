import { describe, expect, it } from "vitest";

import type { ClaimProfile, Distinctness } from "../api/types";
import {
  citationKind,
  citationsOf,
  claimProfileText,
  claimRows,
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

  it("reads the run, packs and item counts", () => {
    const p = provenanceOf({
      provenance: { run: "2026-12-18-review-1a2b3c4d5e", packs: ["pay.base"], items: { applied: 3, cited: 1 } },
    });
    expect(p).not.toBeNull();
    const lines = p ? provenanceLines(p) : [];
    expect(lines).toContain("Run 2026-12-18-review-1a2b3c4d5e");
    expect(lines).toContain("Packs: pay.base");
    expect(lines).toContain("Items: 3 applied, 1 cited");
  });

  it("ignores malformed run, packs and items", () => {
    const p = provenanceOf({
      provenance: { suite: "0.36.0", run: "two words", packs: [1], items: { applied: -1, cited: 1.5 } },
    });
    expect(p && provenanceLines(p)).toEqual(["Learning suite 0.36.0"]);
  });

  it("names what each citation is", () => {
    expect(citationsOf({ citations: ["ADR-0012", 4, "DR:migrations-reversible"] })).toEqual([
      "ADR-0012",
      "DR:migrations-reversible",
    ]);
    expect(citationsOf({})).toEqual([]);
    expect(citationKind("ADR-12")).toBe("decision");
    expect(citationKind("DR:migrations-reversible")).toBe("rule");
    // canopy's own rule as suite 0.34.2 cites it: DR:<key>, the key as canopy keeps it
    expect(citationKind("DR:no_raw.sql")).toBe("rule");
    expect(citationKind("PAY-F3:AC-1.2")).toBe("criterion");
    expect(citationKind("AC-2")).toBe("criterion");
    expect(citationKind("CTX:services/refunds/export.py")).toBe("context");
    expect(citationKind("[ORG:a1b2]")).toBe("organisation");
    expect(citationKind("[ORG:pay.web.clickable-roles]")).toBe("organisation");
    // canopy's own rules, as the suite cites them from its read-only pack canopy.<project>
    // where it does not know the key (and every one before 0.34.2).
    expect(citationKind("[ORG:canopy.pay.no-raw-sql]")).toBe("rule");
    expect(citationKind("ORG:canopy.pay.no-raw-sql")).toBe("rule");
    // A pack whose name only starts with "canopy" is not canopy's.
    expect(citationKind("[ORG:canopyx.web.rule]")).toBe("organisation");
    // A proposed decision of a feature.
    expect(citationKind("PAY-F3:D-2")).toBe("decision");
    expect(citationKind("D-4")).toBe("decision");
    expect(citationKind("PAY-F3:D-2x")).toBe("other");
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

  it("says it against the build's hand-offs, and warns only when it was the same", () => {
    expect(distinctText(d)).toBe(
      "Compared with the implementer’s hand-offs: the same person, a separate session (as the sessions say)",
    );
    expect(distinctText({ ...d, role: null })).toBe(
      "Compared with the hand-offs: the same person, a separate session (as the sessions say)",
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

  it("is shown for every claim a task has had, oldest first, not only the active one", () => {
    const claims = [
      { id: 7, claimed_at: "2026-03-02T10:00:00", profile: null, role: "reviewer" },
      { id: 3, claimed_at: "2026-03-01T09:00:00", profile, role: "implementer" },
      { id: 5, claimed_at: "2026-03-01T09:00:00", profile: { ...profile, stage: "verify" }, role: "qa" },
    ];
    const rows = claimRows(claims, (c) => c.role);
    expect(rows.map((r) => r.id)).toEqual([3, 5, 7]);
    expect(rows[0]).toEqual({
      id: 3,
      summary: "implementer",
      profile: "review · heavy effort · kits backend, ux · 1 choice below a floor",
    });
    expect(rows[1].profile).toMatch(/^verify · /);
    expect(rows[2].profile).toBeNull();
    expect(claims[0].id).toBe(7); // the list it was given is left as it was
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
