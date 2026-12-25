import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { TemplatePreview, TrackerTemplate } from "../api/types";
import { NO_STATUS, stageChoice, stageNote, withStageChoice } from "../lib/policy";
import { TrackerTemplateDialog } from "./TrackerTemplateDialog";

const TRACKER: TrackerTemplate = {
  tracker: "Jira",
  stages: [
    { slot: "work", name: "Build", worked_by: "implementer", status: "Working", matched_by: "category", required: true },
    { slot: "review", name: "Review", worked_by: "reviewer", status: "In Review", matched_by: "name", required: false },
    { slot: "qa", name: "Verify", worked_by: "qa", status: null, matched_by: "unmatched", required: false },
  ],
  dropped: [],
  replaces: ["In Review"],
  keeps: ["Security check"],
  removes: ["Old review"],
  notes: [],
  problems: [
    { code: "template_incomplete", message: "Choose the status for Verify, or say there is none.", slot: "qa" },
  ],
  digest: "d",
};
const PREVIEW = {
  template: "feature-stories",
  columns: [],
  current_columns: ["Open", "Working", "In Review", "Security check"],
  moves: [],
  wip_enforcement: "off",
  applied: false,
  pipeline: null,
  tracker: TRACKER,
} as TemplatePreview;

function dialog(tracker: TrackerTemplate, error: Error | null = null): string {
  return renderToStaticMarkup(
    createElement(TrackerTemplateDialog, {
      preview: { ...PREVIEW, tracker },
      tracker,
      picked: {},
      checking: false,
      applying: false,
      error,
      claimantsNotes: ["Review will be open to anyone"],
      onPick: () => {},
      onCancel: () => {},
      onApply: () => {},
    }),
  );
}

describe("a template on a tracker's statuses", () => {
  it("shows each stage's status, what must be chosen and what it replaces", () => {
    const html = dialog(TRACKER);
    expect(html).toContain("Sets who works each Jira status and what it checks.");
    expect(html).toContain("statuses and tickets do not change.");
    expect(html).toContain("matched by its category: check it");
    expect(html).toContain("Choose the status for Verify, or say there is none.");
    expect(html).toContain("Replaces the rules on: In Review.");
    expect(html).toContain("Keeps the rules on: Security check.");
    expect(html).toContain("Removes the rules on Old review: Jira no longer has that status.");
    expect(html).toContain("Review will be open to anyone");
    expect(html).not.toContain("Cards that move");
    expect(html).not.toContain("WIP");
    // Build has no "No status"; the other two do.
    expect(html.match(/>No status</g)).toHaveLength(2);
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>Apply the template<\/button>/);
  });

  it("can be applied once nothing is left to choose, and says why it was refused", () => {
    const ready = { ...TRACKER, problems: [], notes: ["No status for Verify."] };
    const html = dialog(ready, new Error('{"detail":{"message":"Check the match again."}}'));
    expect(html).toContain("No status for Verify.");
    expect(html).toContain("Check the match again.");
    expect(html).not.toMatch(/<button[^>]*disabled=""/);
  });

  it("says who works a stage, or what goes with one that has no status", () => {
    const [work, review, qa] = TRACKER.stages;
    expect(stageNote(work, {})).toBe("worked by implementer · matched by its category: check it");
    expect(stageNote({ ...work, slot: "ready", worked_by: null }, {})).toBe("matched by its category: check it");
    expect(stageNote({ ...review, slot: "signoff", worked_by: "human" }, {})).toBe("a person signs off");
    const none = {
      ...qa,
      matched_by: "none" as const,
      left_out: [
        { check: "artifact", enforcement: "block" as const, params: { kind: "review" } },
        { check: "distinct_actor", enforcement: "block" as const, params: { role: "implementer" } },
      ],
    };
    expect(stageNote(none, {})).toBe(
      "Left out: An artifact was recorded this round (review); A different token than the role's (implementer)",
    );
    // picked just now, not checked yet: nobody works it already
    expect(stageNote(review, { review: null })).toBe("");
  });

  it("reads and changes a pick", () => {
    const [, review, qa] = TRACKER.stages;
    expect(stageChoice(review, {})).toBe("In Review");
    expect(stageChoice(review, { review: null })).toBe(NO_STATUS);
    expect(stageChoice(qa, {})).toBe("");
    expect(stageChoice({ ...qa, matched_by: "none" }, {})).toBe(NO_STATUS);
    expect(withStageChoice({ review: "Open" }, "qa", NO_STATUS)).toEqual({ review: "Open", qa: null });
    expect(withStageChoice({}, "qa", "Open")).toEqual({ qa: "Open" });
  });
});
