import { describe, expect, it } from "vitest";

import type { KnowledgeEntry, RuleSuggestion, RunRecipe } from "../api/types";
import {
  countsText,
  draftFromSuggestion,
  groupByKind,
  linkHost,
  recipesFor,
  ruleListEmpty,
  scopeText,
  shareChip,
  splitSuggestions,
  stateBadge,
  suggestionBody,
  suggestionTitle,
  targetText,
} from "./knowledge";

function entry(over: Partial<KnowledgeEntry>): KnowledgeEntry {
  return {
    id: 1,
    source: "learning-suite",
    ref: "house.money-minor-units",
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
    source_version: "9d41c07ab2e5",
    counts: {},
    personal: false,
    component_ids: [],
    targets: [],
    pushed_at: null,
    shared_by: null,
    yours: false,
    ...over,
  };
}

function suggestion(over: Partial<RuleSuggestion>): RuleSuggestion {
  return { key: "retry-idempotency", words: ["retry", "idempotency"], count: 3, tasks: ["PAY-4", "PAY-9"], examples: [], kind: null, paths: [], ...over };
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
    expect(stateBadge({ shown_state: "proposed" })?.label).toBe("proposed");
    expect(stateBadge({ shown_state: "retired" })?.label).toBe("retired");
  });

  it("says what each state means in the suite's review store, never its old rulebook", () => {
    expect(stateBadge({ shown_state: "proposed" })?.title).toBe("To verify, or disputed, in the suite's review store");
    expect(stateBadge({ shown_state: "stale" })?.title).toBe("The suite has pushed a newer list for this scope");
    expect(stateBadge({ shown_state: "retired" })?.title).toBe("No longer in the suite's knowledge");
    for (const state of ["proposed", "stale", "retired"] as const) {
      expect(stateBadge({ shown_state: state })?.title).not.toMatch(/Inbox|rulebook|register/i);
    }
  });
});

describe("ruleListEmpty", () => {
  it("tells no counts sent from an empty list", () => {
    expect(ruleListEmpty({ rule_counts_sent: true })).toBe("None.");
    expect(ruleListEmpty({ rule_counts_sent: false })).toBe("The suite has sent no citation counts yet.");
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
  it("finds a repository's run recipes by canopy's own key", () => {
    const recipe = { counts: {}, home_url: null, kind: "run_recipe" as const, targets: [] };
    const recipes: RunRecipe[] = [
      { ...recipe, id: 1, ref: "run:acme/pay", title: "workstation (compose)", repo: "https://github.com/Acme/Pay.git", repo_key: "acme/pay", mapped: true },
      { ...recipe, id: 2, ref: "run:acme/web", title: "anywhere", repo: "acme/web", repo_key: "acme/web", mapped: false },
      { ...recipe, id: 3, ref: "run:odd", title: "?", repo: "not a repository", repo_key: null, mapped: false },
    ];
    // the map's rows are stored by the same key, so a label pushed as a git URL still matches
    expect(recipesFor(recipes, "acme/pay").map((r) => r.id)).toEqual([1]);
    expect(recipesFor(recipes, "not a repository")).toEqual([]);
    expect(recipesFor(undefined, "acme/pay")).toEqual([]);
  });

  it("says where a run target runs", () => {
    expect(targetText({ name: "compose", kind: "compose", on: "machine:workstation", service: "services/checkout" })).toBe(
      "compose, on workstation, services/checkout",
    );
    expect(targetText({ name: "api", kind: "processes", on: "anywhere", service: null })).toBe("api (processes), anywhere");
  });
});

describe("scopeText", () => {
  it("says where an entry's scope is", () => {
    expect(scopeText(entry({}))).toBe("workspace");
    expect(scopeText(entry({ scope_label: "Payments guild" }))).toBe("workspace · Payments guild");
    // who sees it is the row's chip, not part of where it is
    expect(scopeText(entry({ scope_level: "project", scope_id: 4, scope_label: "acme/pay", personal: true }))).toBe(
      "project · acme/pay",
    );
    expect(scopeText(entry({ personal: true }))).toBe("workspace");
  });
});

describe("shareChip", () => {
  const link = "https://docs.google.com/spreadsheets/d/abc/edit#gid=0";

  it("says only you for an entry nothing shares", () => {
    expect(shareChip(entry({ personal: true, yours: true, home_url: link }))).toMatchObject({
      label: "only you",
      title: "Only you see this entry.",
    });
  });

  it("says who shares it, and where its link goes", () => {
    expect(shareChip(entry({ shared_by: "Leo Martins", home_url: link }))).toMatchObject({
      label: "shared by Leo Martins",
      title: "Shared by its owner; the link goes to docs.google.com.",
    });
  });

  it("says shared by you for your own shared entry, even while its home is not shared", () => {
    expect(shareChip(entry({ personal: true, yours: true, shared_by: "Rahul Iyer", home_url: link }))).toMatchObject({
      label: "shared by you",
      title: "Shared by its owner; the link goes to docs.google.com.",
    });
  });

  it("names no destination for a shared entry without a link a browser follows", () => {
    for (const home_url of [null, "javascript:alert(1)"]) {
      expect(shareChip(entry({ shared_by: "Leo Martins", home_url }))?.title).toBe("Shared by its owner.");
    }
  });

  it("has no chip for a payload that carries no share at all", () => {
    expect(shareChip({ personal: false, yours: false, home_url: link } as never)).toBeNull();
  });

  it("has no chip for an entry seen through its shared home document", () => {
    expect(shareChip(entry({ personal: false, yours: true, home_url: link }))).toBeNull();
  });
});

describe("linkHost", () => {
  it("is the host a browser would go to, not what the address looks like", () => {
    expect(linkHost("https://docs.google.com/spreadsheets/d/abc")).toBe("docs.google.com");
    expect(linkHost("https://docs.google.com@evil.example.com/x")).toBe("evil.example.com");
    expect(linkHost("https://docs.gооgle.com/x")).toMatch(/^docs\.xn--/); // look-alike letters show as punycode
    expect(linkHost("http://sheet.example.com:8080/x")).toBe("sheet.example.com:8080");
  });

  it("is empty for no address or one that is not a web address", () => {
    expect(linkHost(null)).toBe("");
    expect(linkHost("javascript:alert(1)")).toBe("");
    expect(linkHost("not a url")).toBe("");
  });
});

describe("rule suggestions", () => {
  it("keeps every theme a delivery-rule candidate standalone", () => {
    const all = [suggestion({ key: "a" }), suggestion({ key: "b", kind: "code" })];
    expect(splitSuggestions(all, false)).toEqual({ process: all, code: [] });
  });

  it("hands code themes to the suite, as proposals for its knowledge packs, while connected", () => {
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
