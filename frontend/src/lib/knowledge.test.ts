import { describe, expect, it } from "vitest";

import type { KnowledgeEntry, RuleSuggestion, RunRecipe } from "../api/types";
import {
  countsText,
  draftFromSuggestion,
  groupByKind,
  recipesFor,
  repoKey,
  scopeText,
  splitSuggestions,
  stateBadge,
  suggestionBody,
  suggestionTitle,
} from "./knowledge";

function entry(over: Partial<KnowledgeEntry>): KnowledgeEntry {
  return {
    id: 1,
    source: "learning-suite",
    ref: "[ORG:a1b2]",
    kind: "house_rule",
    title: "Money is an integer number of cents",
    level: "must-fix",
    state: "active",
    shown_state: "active",
    scope_level: "workspace",
    scope_id: null,
    scope_label: "Global",
    adr_id: null,
    home_url: null,
    home_provider: null,
    home_doc_id: null,
    source_version: "r1",
    counts: {},
    personal: false,
    component_ids: [],
    pushed_at: null,
    ...over,
  };
}

function suggestion(over: Partial<RuleSuggestion>): RuleSuggestion {
  return { key: "retry-idempotency", words: ["retry", "idempotency"], count: 3, tasks: ["PAY-4", "PAY-9"], examples: [], kind: null, ...over };
}

describe("groupByKind", () => {
  it("keeps the index's order and leaves out empty kinds", () => {
    const groups = groupByKind([
      entry({ id: 1, kind: "lesson", title: "L" }),
      entry({ id: 2, kind: "house_rule", title: "H" }),
      entry({ id: 3, kind: "lesson", title: "L2" }),
    ]);
    expect(groups.map((g) => g.kind)).toEqual(["house_rule", "lesson"]);
    expect(groups[0].label).toBe("House rules");
    expect(groups[1].entries.map((e) => e.id)).toEqual([1, 3]);
  });
});

describe("stateBadge", () => {
  it("marks stale, proposed and retired entries and leaves a live one bare", () => {
    expect(stateBadge({ shown_state: "active" })).toBeNull();
    expect(stateBadge({ shown_state: "stale" })?.label).toBe("stale");
    expect(stateBadge({ shown_state: "proposed" })?.title).toMatch(/Inbox/);
    expect(stateBadge({ shown_state: "retired" })?.label).toBe("retired");
  });
});

describe("countsText", () => {
  it("puts the known counts first, then the rest by name", () => {
    expect(countsText({ waivers: 3, citations: 12, zeta: 1, facts: 40 })).toBe("cited 12 · waived 3 · facts 40 · zeta 1");
    expect(countsText({})).toBe("");
    expect(countsText(null)).toBe("");
    expect(countsText({ open_items: 2 })).toBe("open items 2");
  });
});

describe("repositories", () => {
  it("reads a repository as canopy matches it", () => {
    expect(repoKey("Acme/Pay")).toBe("acme/pay");
    expect(repoKey("https://github.com/acme/pay.git")).toBe("acme/pay");
    expect(repoKey("git@github.com:acme/pay.git")).toBe("acme/pay");
    expect(repoKey(null)).toBe("");
  });

  it("finds a repository's run recipes", () => {
    const recipes: RunRecipe[] = [
      { id: 1, ref: "run:acme/pay", title: "workstation (compose)", counts: {}, home_url: null, repo: "acme/pay", mapped: true },
      { id: 2, ref: "run:acme/web", title: "anywhere", counts: {}, home_url: null, repo: "acme/web", mapped: false },
    ];
    expect(recipesFor(recipes, "Acme/Pay").map((r) => r.id)).toEqual([1]);
    expect(recipesFor(undefined, "acme/pay")).toEqual([]);
  });
});

describe("scopeText", () => {
  it("says where an entry's rulebook is", () => {
    expect(scopeText(entry({}))).toBe("workspace");
    expect(scopeText(entry({ scope_label: "Payments guild" }))).toBe("workspace · Payments guild");
    expect(scopeText(entry({ scope_level: "project", scope_id: 4, scope_label: "acme/pay", personal: true }))).toBe(
      "project · acme/pay · personal",
    );
  });
});

describe("rule suggestions", () => {
  it("keeps every theme a delivery-rule candidate standalone", () => {
    const all = [suggestion({ key: "a" }), suggestion({ key: "b", kind: "code" })];
    expect(splitSuggestions(all, false)).toEqual({ process: all, code: [] });
  });

  it("hands code themes to the suite's Inbox while connected", () => {
    const process = suggestion({ key: "a", kind: "process" });
    const code = suggestion({ key: "b", kind: "code" });
    const split = splitSuggestions([process, code], true);
    expect(split.process).toEqual([process]);
    expect(split.code).toEqual([code]);
    expect(splitSuggestions(undefined, true)).toEqual({ process: [], code: [] });
  });

  it("drafts a guidance rule a person finishes", () => {
    const draft = draftFromSuggestion(suggestion({}), { scope_level: "project", scope_id: 7, name: "Payments", can_edit: true });
    expect(draft.scope).toBe("project:7");
    expect(draft.key).toBe("retry-idempotency");
    expect(draft.title).toBe("Retry, idempotency");
    expect(draft.kind).toBe("guidance");
    expect(draft.body).toBe("Came back in 3 review notes (PAY-4, PAY-9).");
  });

  it("words a theme with no tasks or words", () => {
    expect(suggestionBody({ count: 1, tasks: [] })).toBe("Came back in 1 review note.");
    expect(suggestionTitle({ words: [] })).toBe("Recurring theme");
  });
});
