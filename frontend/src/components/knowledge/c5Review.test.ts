import { createElement } from "react";
import { renderToString } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import type {
  ComponentKnowledge,
  KnowledgeBrief,
  KnowledgeEntry,
  KnowledgeList,
  LearningSuiteLink,
  ProjectRepository,
} from "../../api/types";
import RepositoriesPanel from "../learning/RepositoriesPanel";
import ComponentKnowledgePanel from "./ComponentKnowledgePanel";
import KnowledgeTab from "./KnowledgeTab";
import RunRecipesLine from "./RunRecipesLine";

// The knowledge index's screens, from the review of C5 (docs/LEARNING_SUITE.md §16.12): review
// B's repros B10 and B11, with the fields the fixes added to the fixtures, and the run targets
// (S3) on the Repositories tab and at the verify stage; and the Knowledge tab's rule cards while
// no rule carries a count (suite 0.34.1 sends none; 0.34.2 only from a team-wide read, KN-6).

const LINK: LearningSuiteLink = {
  mode: "standalone",
  reason: "link_off",
  contract: "2.1",
  enabled_at: null,
  enabled_by: null,
  suite: null,
  last_handshake: null,
  vocabulary: {},
  vocabulary_changed_at: null,
  vocabulary_change: {},
  rulebook_url: null,
  profiles_with_unknown_names: [],
};

const REPO: ProjectRepository = {
  id: 1,
  project_id: 7,
  repo: "acme/pay",
  paths: [],
  is_primary: true,
  added_by_user_id: null,
  created_at: null,
};

const RECIPES: KnowledgeList = {
  entries: [],
  summary: {
    by_kind: { run_recipe: 1 },
    stale: 0,
    components_without_profile: [],
    rule_counts_sent: false,
    rules_never_cited: [],
    rules_often_waived: [],
    run_recipes: [
      {
        id: 9,
        ref: "run:acme/pay",
        kind: "run_recipe",
        title: "workstation (compose), or anywhere (processes)",
        counts: {},
        home_url: null,
        // pushed as a git URL: the map's key still matches it
        repo: "https://github.com/Acme/Pay.git",
        repo_key: "acme/pay",
        mapped: true,
        targets: [
          { name: "compose", kind: "compose", on: "machine:workstation", service: "services/pay" },
          { name: "processes", kind: "processes", on: "anywhere", service: null },
        ],
      },
    ],
  },
};

function entry(over: Partial<KnowledgeEntry>): KnowledgeEntry {
  return {
    id: 1,
    source: "learning-suite",
    ref: "component:refunds",
    kind: "component_profile",
    title: "refunds",
    level: null,
    state: "active",
    shown_state: "active",
    scope_level: "project",
    scope_id: 7,
    scope_label: "acme/pay",
    adr_id: null,
    home_url: null,
    home_provider: null,
    home_doc_id: null,
    source_version: "21624049900f",
    counts: { facts: 14 },
    personal: false,
    component_ids: [4],
    targets: [],
    pushed_at: null,
    shared_by: null,
    yours: false,
    ...over,
  };
}

function render(qc: QueryClient, element: ReturnType<typeof createElement>): string {
  return renderToString(createElement(QueryClientProvider, { client: qc }, element));
}

function repositories(link: LearningSuiteLink): string {
  const qc = new QueryClient();
  qc.setQueryData(["features"], { features: {} });
  qc.setQueryData(["learning-suite"], link);
  qc.setQueryData(["project-repositories", 7], [REPO]);
  qc.setQueryData(["knowledge", 7, "run_recipe"], RECIPES);
  return render(qc, createElement(RepositoriesPanel, { projectId: 7, mayPlan: false }));
}

function knowledgeTab(list: KnowledgeList): string {
  const qc = new QueryClient();
  qc.setQueryData(["features"], { features: {} });
  qc.setQueryData(["knowledge", 7, "", false], list);
  qc.setQueryData(["components", 7], []);
  qc.setQueryData(["adrs", 7], []);
  return render(qc, createElement(KnowledgeTab, { projectId: 7 }));
}

describe("the knowledge index's screens", () => {
  it("shows no run recipe on the Repositories tab once the link is off (B10)", () => {
    // Read while connected; an admin then turned the link off. The cached answer stays out.
    const html = repositories(LINK);
    expect(html).toContain("acme/pay");
    expect(html).not.toContain("verify runs");
  });

  it("shows a repository's run recipe and its targets while connected (S3)", () => {
    const html = repositories({ ...LINK, mode: "connected", reason: null });
    expect(html).toContain("verify runs");
    expect(html).toContain("compose, on workstation, services/pay");
    expect(html).toContain("processes, anywhere");
  });

  it("lists each mapped recipe's targets at the verify stage (S3)", () => {
    const qc = new QueryClient();
    qc.setQueryData(["knowledge", 7, "run_recipe"], RECIPES);
    const html = render(qc, createElement(RunRecipesLine, { projectId: 7 }));
    expect(html).toContain("https://github.com/Acme/Pay.git");
    expect(html).toContain("compose, on workstation, services/pay");
  });

  it("says the suite has sent no citation counts rather than None when no rule carries one (KN-6)", () => {
    // No rule carries a count (0.34.1's pushes, or 0.34.2's without a team-wide read): two
    // empty lists are no news at all.
    const html = knowledgeTab(RECIPES);
    expect(html).toContain("Rules never cited");
    expect(html).toContain("Rules often waived");
    expect(html.split("The suite has sent no citation counts yet.").length - 1).toBe(2);
    expect(html).not.toContain("None.");
  });

  it("lists the rules never cited and says None once the suite has sent counts", () => {
    const never: KnowledgeBrief = {
      id: 3,
      ref: "house.log-identifiers",
      kind: "house_rule",
      title: "Log identifiers, never card or personal data",
      counts: { citations: 0 },
      home_url: null,
    };
    const summary = RECIPES.summary;
    if (!summary) throw new Error("the fixture has a summary");
    const html = knowledgeTab({
      ...RECIPES,
      summary: { ...summary, rule_counts_sent: true, rules_never_cited: [never] },
    });
    expect(html).toContain("Log identifiers, never card or personal data");
    expect(html).toContain("None.");
    expect(html).not.toContain("The suite has sent no citation counts yet.");
  });

  it("marks a stale profile as stale in What reviewers know (B11)", () => {
    const qc = new QueryClient();
    const known: ComponentKnowledge = {
      component_id: 4,
      component_name: "refunds",
      house_rules: [],
      decision_checks: [],
      profiles: [entry({ shown_state: "stale" })],
      lessons: [],
      run_recipes: [],
    };
    qc.setQueryData(["component-knowledge", 4], known);
    const html = render(
      qc,
      createElement(ComponentKnowledgePanel, {
        components: [{ id: 4, name: "refunds" } as never],
        selectedId: 4,
        onSelect: () => {},
      }),
    );
    expect(html).toContain("refunds");
    expect(html).toContain("stale");
  });
});
