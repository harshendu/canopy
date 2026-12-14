// A feature's traceability (docs/LEARNING_SUITE.md §8, USER_FLOWS §FL8) — the wording the
// cockpit's Traceability section uses. Each story's verdict is computed by the backend on every
// read (app/services/lifecycle_trace.py); this only presents it.
import type { CriterionStatus, FeatureTrace, StoryVerdict, TraceReview } from "../api/types";

export const STORY_VERDICTS: Record<StoryVerdict, { label: string; tone: string }> = {
  failing: { label: "Failing", tone: "bg-red-100 text-red-700" },
  not_started: { label: "Not started", tone: "bg-slate-100 text-slate-500" },
  in_progress: { label: "In progress", tone: "bg-blue-100 text-blue-700" },
  built: { label: "Built", tone: "bg-sky-100 text-sky-700" },
  reviewed: { label: "Reviewed", tone: "bg-teal-100 text-teal-700" },
  verified: { label: "Verified", tone: "bg-emerald-100 text-emerald-700" },
};

/** Worst first: the order the summary line lists the verdicts in. */
export const STORY_VERDICT_ORDER: StoryVerdict[] = [
  "failing",
  "not_started",
  "in_progress",
  "built",
  "reviewed",
  "verified",
];

/** "1 failing · 2 verified" — the stories by verdict, leaving out what is zero. */
export function verdictSummary(byVerdict: FeatureTrace["totals"]["by_verdict"]): string {
  return STORY_VERDICT_ORDER.filter((v) => (byVerdict[v] ?? 0) > 0)
    .map((v) => `${byVerdict[v]} ${STORY_VERDICTS[v].label.toLowerCase()}`)
    .join(" · ");
}

/** The trace's totals as short phrases, leaving out what is zero. */
export function traceFacts(totals: FeatureTrace["totals"]): string[] {
  const out: string[] = [];
  if (totals.criteria > 0) {
    const settled = totals.met + totals.waived;
    out.push(`${settled}/${totals.criteria} criteria met${totals.waived ? ` (${totals.waived} waived)` : ""}`);
    if (totals.unmet > 0) out.push(`${totals.unmet} unmet`);
  }
  if (totals.prs > 0) out.push(`${totals.merged}/${totals.prs} PRs merged`);
  if (totals.reviews > 0) {
    out.push(`${totals.reviews} review${totals.reviews === 1 ? "" : "s"}${totals.reviews_failed ? `, ${totals.reviews_failed} failed` : ""}`);
  }
  if (totals.qa_reports > 0) {
    out.push(
      `${totals.qa_reports} QA report${totals.qa_reports === 1 ? "" : "s"}${totals.qa_failed ? `, ${totals.qa_failed} failed` : ""}`,
    );
  }
  if (totals.decisions > 0) out.push(`${totals.decisions_honored}/${totals.decisions} decisions honored`);
  return out;
}

/** "Review r2: pass · checked against 3 · cites 2" or "QA r1: fail · 1 of 4 cases failed".
 *  Citations show only while the learning suite is connected (the backend leaves them out
 *  otherwise). */
export function reviewLine(r: TraceReview): string {
  const head = `${r.kind === "qa_report" ? "QA" : "Review"} r${r.revision}: ${r.verdict ?? "no verdict"}`;
  const parts = [head];
  if (r.kind === "qa_report" && r.cases_count) {
    parts.push(r.cases_failed ? `${r.cases_failed} of ${r.cases_count} cases failed` : `${r.cases_count} cases`);
  }
  if (r.checked > 0) parts.push(`checked against ${r.checked}`);
  if (r.citations_count) parts.push(`cites ${r.citations_count}`);
  return parts.join(" · ");
}

/** The tone of a review or QA report's verdict. */
export function reviewTone(verdict: string | null): string {
  if (verdict === "fail") return "text-red-700";
  if (verdict === "concerns") return "text-amber-700";
  if (verdict === "pass") return "text-emerald-700";
  return "text-slate-500";
}

/** Whether the trace has nothing to show yet. */
export function isEmptyTrace(
  t: Pick<FeatureTrace, "stories" | "spec_tasks" | "feature_criteria" | "other_tasks" | "decisions">,
): boolean {
  return (
    t.stories.length === 0 &&
    t.spec_tasks.length === 0 &&
    t.feature_criteria.length === 0 &&
    t.other_tasks.length === 0 &&
    t.decisions.length === 0
  );
}

/** A criterion's verdict at a glance: mark, word and tone. */
export const CRITERION_GLANCE: Record<CriterionStatus, { mark: string; word: string; tone: string }> = {
  met: { mark: "✓", word: "met", tone: "text-emerald-700" },
  waived: { mark: "–", word: "waived", tone: "text-slate-500" },
  unmet: { mark: "✕", word: "unmet", tone: "text-red-700" },
  open: { mark: "○", word: "open", tone: "text-slate-400" },
};
