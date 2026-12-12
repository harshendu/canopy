import { describe, expect, it } from "vitest";

import type { CriterionEvent, SpecCriterion, SpecStory } from "../api/types";
import {
  actorWord,
  eventLine,
  evidenceWords,
  groupCriteria,
  groupHeading,
  storiesWithoutCriteria,
  unmappedCount,
  verdictBy,
} from "./specs";

function story(id: number, ref: string, title: string): SpecStory {
  return {
    id, spec_id: 1, ref, title, narrative: null, priority: "must", sort_order: id,
    task_id: null, draft_task_id: null, created_at: "2026-12-01T09:00:00",
  };
}

function criterion(id: number, story_id: number | null, extra: Partial<SpecCriterion> = {}): SpecCriterion {
  return {
    id, spec_id: 1, text: `criterion ${id}`, status: "open", verification: null, sort_order: id,
    created_at: "2026-12-01T09:00:00", story_id, ...extra,
  };
}

describe("groupCriteria", () => {
  it("puts each story's criteria under it and the feature-wide ones last", () => {
    const stories = [story(1, "S-1", "Export refunds"), story(2, "S-2", "Email it")];
    const groups = groupCriteria(stories, [criterion(10, 2), criterion(11, null), criterion(12, 1)]);
    expect(groups.map((g) => [g.story?.ref ?? null, g.criteria.map((c) => c.id)])).toEqual([
      ["S-1", [12]],
      ["S-2", [10]],
      [null, [11]],
    ]);
    expect(groups.map((g) => groupHeading(g, true))).toEqual([
      "S-1 Export refunds",
      "S-2 Email it",
      "Feature-wide",
    ]);
  });

  it("keeps a story without criteria, so the gap shows", () => {
    const stories = [story(1, "S-1", "Export"), story(2, "S-2", "Email")];
    const groups = groupCriteria(stories, [criterion(10, 1)]);
    expect(groups).toHaveLength(2);
    expect(storiesWithoutCriteria(groups)).toEqual(["S-2"]);
  });

  it("treats a criterion of a story not on the spec as feature-wide", () => {
    const groups = groupCriteria([story(1, "S-1", "Export")], [criterion(10, 99)]);
    expect(groups.map((g) => g.story?.ref ?? null)).toEqual(["S-1", null]);
  });

  it("groups a feature cockpit's stories and criteria the same way", () => {
    const stories = [{ id: 7, ref: "S-1", title: "Export", priority: "must", task_id: 41, task_key: "PAY-41" }];
    const criteria = [
      { id: 1, text: "CSV", status: "met", verification: null, ref: "AC-1.1", story_id: 7 },
      { id: 2, text: "p95 under 2 s", status: "open", verification: null, ref: "AC-0.1", story_id: null },
    ];
    const groups = groupCriteria(stories, criteria);
    expect(groups.map((g) => [g.story?.task_key ?? null, g.criteria.map((c) => c.ref)])).toEqual([
      ["PAY-41", ["AC-1.1"]],
      [null, ["AC-0.1"]],
    ]);
    expect(storiesWithoutCriteria(groups)).toEqual([]);
  });

  it("gives a spec without stories one group without a heading", () => {
    const groups = groupCriteria([], [criterion(10, null), criterion(11, null)]);
    expect(groups).toHaveLength(1);
    expect(groupHeading(groups[0], false)).toBeNull();
    expect(groupCriteria([], [])).toEqual([]);
  });
});

describe("verdicts and history", () => {
  it("says who set a verdict, and when", () => {
    expect(verdictBy(criterion(1, null))).toBeNull();
    expect(
      verdictBy(criterion(1, null, { status: "met", verified_at: "2026-12-11T10:00:00", verified_by_kind: "agent" })),
    ).toBe("met by a session on 2026-12-11");
    expect(actorWord("human")).toBe("a person");
    expect(actorWord("system")).toBe("canopy");
    expect(actorWord(null)).toBe("someone");
  });

  it("words each change of a verdict", () => {
    const base: CriterionEvent = {
      id: 1, criterion_id: 5, at: "2026-12-11T10:00:00", from_status: "open", to_status: "met",
      evidence_url: null, evidence_note: null, case_refs: ["V-3"], actor_kind: "agent",
      user_id: 2, agent_token_id: 4, claim_id: null, source: "evidence",
    };
    expect(eventLine(base)).toBe("open → met · a session · 2026-12-11 · V-3");
    expect(eventLine({ ...base, from_status: "met", case_refs: null })).toBe(
      "met (evidence) · a session · 2026-12-11",
    );
    expect(eventLine({ ...base, from_status: null, source: "seed", actor_kind: "system", case_refs: [] })).toBe(
      "met · canopy · 2026-12-11 · seeded",
    );
    expect(eventLine({ ...base, source: "qa_report", case_refs: ["QA-3DS-1"] })).toBe(
      "open → met · a session · 2026-12-11 · from a QA report · QA-3DS-1",
    );
  });

  it("counts the criteria not yet mapped to the design", () => {
    expect(unmappedCount([{ design_ref: "D-1" }, { design_ref: " " }, { design_ref: null }, {}])).toBe(3);
  });
});

describe("a criterion's evidence in a spec's bundle", () => {
  it("ends a cut note with an ellipsis and counts the cases", () => {
    expect(evidenceWords({ evidence_note: "n".repeat(280), evidence_note_cut: true, case_refs: null, case_refs_count: 100 })).toBe(
      `${"n".repeat(280)}… · 100 cases`,
    );
    expect(evidenceWords({ evidence_note: "Ran it", evidence_note_cut: false, case_refs_count: 1 })).toBe("Ran it · 1 case");
    // A criterion read elsewhere carries its case references whole.
    expect(evidenceWords({ evidence_note: null, case_refs: ["V-1", "V-2"] })).toBe("2 cases");
    expect(evidenceWords({ evidence_note: null, case_refs_count: 0 })).toBeNull();
  });
});
