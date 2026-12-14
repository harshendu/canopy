// C6's review, fixed (docs/LEARNING_SUITE.md §16.16): review C6-B's frontend repros, each named for
// its finding, and the tests the fixes added. Adapted from the reviewer's: the fixture carries the
// fields the fixes added to the measures (`features_left` per stage, `median_hours` and
// `p85_hours` over every answer), which the types now require.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { LifecycleMetrics } from "../api/types";
import LifecycleMeasures from "../components/lifecycle/LifecycleMeasures";
import { answerCard, featureCounts, leftText } from "./lifecycleMeasures";
import { prState, prStateClass } from "./traceability";

function metrics(
  byKind: LifecycleMetrics["waits"]["by_kind"],
  overall: { median_hours: number | null; p85_hours: number | null } = { median_hours: null, p85_hours: null },
): LifecycleMetrics {
  const stages = (["idea", "requirements", "design", "plan", "build", "review", "verify", "release", "learn"] as const).map(
    (stage) => ({
      stage,
      left: stage === "idea" ? 6 : 0,
      features_left: stage === "idea" ? 6 : 0,
      p50_days: stage === "idea" ? 4 : null,
      p85_days: stage === "idea" ? 8 : null,
      now: 1,
    }),
  );
  return {
    scope: "project",
    scope_id: 1,
    project_ids: [1],
    weeks: 12,
    since: "2026-09-20T00:00:00",
    features: { total: 9, active: 9, paused: 0, closed: 0, abandoned: 0 },
    stages,
    waits: {
      by_kind: byKind,
      answered: byKind.reduce((n, w) => n + w.answered, 0),
      ...overall,
      open_now: 0,
      oldest_open_hours: null,
    },
    rework: {
      features_reopened: 0,
      features_reopened_share: 0,
      reopens: [],
      reviews_failed: 0,
      qa_failed: 0,
      stories_sent_back: 0,
      stories_sent_back_share: null,
    },
    waivers: { total: 0, by_check: [] },
    trend: [],
    sufficient: true,
    reason: null,
  };
}

function render(m: LifecycleMetrics): string {
  const qc = new QueryClient();
  qc.setQueryData(["lifecycle-metrics", "project", 1, 12], m);
  return renderToStaticMarkup(
    createElement(QueryClientProvider, { client: qc }, createElement(LifecycleMeasures, { scope: "project", id: 1, weeks: 12 })),
  );
}

/** The value under a card's label. */
function card(html: string, label: string): string {
  const at = html.indexOf(`>${label}</div>`);
  const value = html.slice(at).match(/text-xl[^>]*>([^<]*)</);
  return value ? value[1] : "";
}

describe("review C6-B", () => {
  it("B3: 'Time to answer' is the median of every answer, not of the first kind listed", () => {
    // One document approval took ten days; twenty plan approvals took two hours each. The
    // backend lists document approvals first, and the card shows that one kind's median as the
    // scope's time to answer (USER_FLOWS §X3: "the median time to answer").
    const html = render(
      metrics(
        [
          { kind: "doc_approval", stage: "requirements", answered: 1, median_hours: 240, p85_hours: 240 },
          { kind: "plan_approval", stage: null, answered: 20, median_hours: 2, p85_hours: 2 },
        ],
        { median_hours: 2, p85_hours: 2 }, // the backend's, over all 21 answers
      ),
    );
    expect(card(html, "Time to answer")).not.toBe("10 days");
    expect(card(html, "Time to answer")).toBe("2 h"); // added by the fix
  });

  it("B9: the heading's counts add up: a paused feature is counted", () => {
    // 9 features, 7 active and 2 paused: the heading reads "9 feature(s) · 7 active · 0 closed"
    // and leaves the paused two out (the retro's line names them).
    const m = metrics([]);
    m.features = { total: 9, active: 7, paused: 2, closed: 0, abandoned: 0 };
    expect(render(m)).toContain("2 paused");
  });

  it("B8: a pull request canopy has not synced yet does not read 'closed' in the trace", () => {
    // A hand-off's pull request is `state: "unknown"` until the GitHub sync sees it (C4,
    // ingest.UNKNOWN_STATE); the feature trace labels it with prState.
    expect(prState({ state: "unknown", merged: false })).not.toBe("closed");
  });
});

describe("the fixes", () => {
  it("B8: an unsynced pull request reads 'not synced yet', in its own style", () => {
    expect(prState({ state: "unknown", merged: false })).toBe("not synced yet");
    expect(prStateClass({ state: "unknown", merged: false })).not.toBe(prStateClass({ state: "closed", merged: false }));
    expect(prState({ state: "closed", merged: false })).toBe("closed");
    expect(prState({ state: "unknown", merged: true })).toBe("merged");
  });

  it("B9: the heading's counts always add up to the total", () => {
    for (const f of [
      { total: 9, active: 7, paused: 2, closed: 0, abandoned: 0 },
      { total: 5, active: 1, paused: 1, closed: 2, abandoned: 1 },
      { total: 3, active: 3, paused: 0, closed: 0, abandoned: 0 },
    ]) {
      const counts = featureCounts(f)
        .split(" · ")
        .slice(1)
        .map((part) => Number(part.split(" ")[0]));
      expect(counts.reduce((a, b) => a + b, 0)).toBe(f.total);
    }
  });

  it("B3: with too few answers the card says why there is no median", () => {
    const waits = metrics([{ kind: "plan_approval", stage: null, answered: 2, median_hours: null, p85_hours: null }]).waits;
    expect(answerCard(waits)).toEqual({ value: "—", hint: "2 answered: a median needs 3" });
    expect(answerCard({ ...waits, by_kind: [], answered: 0 }).hint).toBe("No approval answered in the window");
  });

  it("A8: a stage's 'Left' names the features when one left more than once", () => {
    expect(leftText({ left: 5, features: 3 })).toBe("5 (3 features)");
    expect(leftText({ left: 4, features: 4 })).toBe("4");
  });
});
