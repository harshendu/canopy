import { describe, expect, it } from "vitest";

import type { FeatureTrace, TraceReview } from "../api/types";
import {
  CRITERION_GLANCE,
  STORY_VERDICTS,
  STORY_VERDICT_ORDER,
  isEmptyTrace,
  reviewLine,
  reviewTone,
  traceFacts,
  verdictSummary,
} from "./featureTrace";

const totals = (t: Partial<FeatureTrace["totals"]> = {}): FeatureTrace["totals"] => ({
  stories: 0,
  spec_tasks: 0,
  by_verdict: {},
  criteria: 0,
  met: 0,
  unmet: 0,
  open: 0,
  waived: 0,
  tasks: 0,
  prs: 0,
  merged: 0,
  reviews: 0,
  reviews_failed: 0,
  qa_reports: 0,
  qa_failed: 0,
  decisions: 0,
  decisions_honored: 0,
  ...t,
});

const review = (r: Partial<TraceReview> = {}): TraceReview => ({
  artifact_id: 1,
  kind: "review",
  revision: 1,
  verdict: "pass",
  at: "2026-11-01T10:00:00",
  checked: 0,
  ...r,
});

describe("a feature's trace, worded", () => {
  it("has a label and tone for every verdict the backend gives, worst first", () => {
    expect(STORY_VERDICT_ORDER).toHaveLength(Object.keys(STORY_VERDICTS).length);
    expect(STORY_VERDICT_ORDER[0]).toBe("failing");
    expect(Object.keys(CRITERION_GLANCE).sort()).toEqual(["met", "open", "unmet", "waived"]);
  });

  it("sums the stories by verdict, worst first, leaving out zeros", () => {
    expect(verdictSummary({ verified: 2, failing: 1, built: 0 })).toBe("1 failing · 2 verified");
    expect(verdictSummary({})).toBe("");
  });

  it("counts a waived criterion as settled and says so", () => {
    expect(traceFacts(totals())).toEqual([]);
    expect(
      traceFacts(
        totals({ criteria: 5, met: 2, waived: 1, unmet: 1, prs: 3, merged: 2, reviews: 2, reviews_failed: 1,
                 qa_reports: 1, decisions: 2, decisions_honored: 1 }),
      ),
    ).toEqual([
      "3/5 criteria met (1 waived)",
      "1 unmet",
      "2/3 PRs merged",
      "2 reviews, 1 failed",
      "1 QA report",
      "1/2 decisions honored",
    ]);
  });

  it("describes a review and a QA report without their text", () => {
    expect(reviewLine(review({ revision: 2, checked: 3, citations_count: 2 })))
      .toBe("Review r2: pass · checked against 3 · cites 2");
    expect(reviewLine(review({ kind: "qa_report", verdict: "fail", cases_count: 4, cases_failed: 1 })))
      .toBe("QA r1: fail · 1 of 4 cases failed");
    expect(reviewLine(review({ kind: "qa_report", cases_count: 4, cases_failed: 0 })))
      .toBe("QA r1: pass · 4 cases");
    // Standalone, the backend sends no citations: nothing is said about them.
    expect(reviewLine(review({ verdict: null }))).toBe("Review r1: no verdict");
    expect(reviewTone("fail")).toContain("red");
    expect(reviewTone("concerns")).toContain("amber");
    expect(reviewTone(null)).toContain("slate");
  });

  it("knows when there is nothing to trace", () => {
    const empty = { stories: [], spec_tasks: [], feature_criteria: [], other_tasks: [], decisions: [] };
    expect(isEmptyTrace(empty)).toBe(true);
    const task = { id: 2, key: "PAY-2", name: "y", status: null, done: false };
    const unit = { spec_id: 1, spec_title: "Tokens", verdict: "in_progress" as const, reason: "", task, prs: [], reviews: [], qa_reports: [], criteria: [] };
    expect(isEmptyTrace({ ...empty, spec_tasks: [unit] })).toBe(false);
    expect(isEmptyTrace({ ...empty, other_tasks: [{ task: { id: 1, key: "PAY-1", name: "x", status: null, done: false }, prs: [], reviews: [], qa_reports: [] }] }))
      .toBe(false);
  });
});
