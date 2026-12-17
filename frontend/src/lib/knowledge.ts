import type {
  KnowledgeEntry,
  KnowledgeKind,
  KnowledgeSummary,
  RuleScopeInfo,
  RuleSuggestion,
  RunRecipe,
  RunTarget,
} from "../api/types";
import { emptyDraft, slugKey, type RuleDraft } from "./policy";

/**
 * The knowledge index (docs/LEARNING_SUITE.md §7): what the learning suite's review store knows,
 * as titles and links — each title links the entry's row in the suite's knowledge sheet. canopy
 * shows where each entry lives and never its text. Pure helpers, tested.
 */

export const KIND_ORDER: KnowledgeKind[] = [
  "house_rule",
  "decision_check",
  "component_profile",
  "lesson",
  "run_recipe",
];

export const KIND_LABELS: Record<KnowledgeKind, string> = {
  house_rule: "House rules",
  decision_check: "Decision checks",
  component_profile: "Component profiles",
  lesson: "Lessons",
  run_recipe: "Run recipes",
};

/** The entries by kind, in the index's order, leaving out empty kinds. */
export function groupByKind(
  entries: KnowledgeEntry[],
): { kind: KnowledgeKind; label: string; entries: KnowledgeEntry[] }[] {
  return KIND_ORDER.map((kind) => ({
    kind,
    label: KIND_LABELS[kind],
    entries: entries.filter((e) => e.kind === kind),
  })).filter((g) => g.entries.length > 0);
}

/** A badge for an entry's shown state, or null for a live one. */
export function stateBadge(
  entry: Pick<KnowledgeEntry, "shown_state">,
): { label: string; tone: string; title: string } | null {
  switch (entry.shown_state) {
    case "proposed":
      return {
        label: "proposed",
        tone: "bg-sky-50 text-sky-700",
        title: "To verify, or disputed, in the suite's review store",
      };
    case "stale":
      return {
        label: "stale",
        tone: "bg-amber-50 text-amber-800",
        title: "The suite has pushed a newer list for this scope",
      };
    case "retired":
      return {
        label: "retired",
        tone: "bg-slate-100 text-slate-500",
        title: "No longer in the suite's knowledge",
      };
    default:
      return null;
  }
}

/** No rule shown carries a citation or waiver count: the suite has sent none to read. */
export const NO_RULE_COUNTS = "The suite has sent no citation counts yet.";

/**
 * What the never-cited and often-waived cards say when their list is empty: "None." once the
 * suite has sent counts, else that it has sent none (an empty list is then no news at all).
 */
export function ruleListEmpty(summary: Pick<KnowledgeSummary, "rule_counts_sent">): string {
  return summary.rule_counts_sent ? "None." : NO_RULE_COUNTS;
}

const COUNT_WORDS: Record<string, string> = {
  citations: "cited",
  waivers: "waived",
  findings: "findings",
  runs: "runs",
};
const COUNT_ORDER = ["citations", "waivers", "findings", "runs"];

/** `{citations: 12, waivers: 3}` → "cited 12 · waived 3" (known counts first, then the rest). */
export function countsText(counts: Record<string, number> | null | undefined): string {
  const keys = Object.keys(counts ?? {});
  keys.sort((a, b) => {
    const ia = COUNT_ORDER.indexOf(a);
    const ib = COUNT_ORDER.indexOf(b);
    if (ia !== ib) return (ia < 0 ? COUNT_ORDER.length : ia) - (ib < 0 ? COUNT_ORDER.length : ib);
    return a.localeCompare(b);
  });
  return keys.map((k) => `${COUNT_WORDS[k] ?? k.replace(/_/g, " ")} ${counts?.[k]}`).join(" · ");
}

/**
 * The run recipes for one of the map's repositories. canopy keys both sides with one
 * normalisation (the server's `normalize_repo`): the map's rows are stored by it and each
 * recipe carries its `repo_key`, so this screen and the verify stage agree.
 */
export function recipesFor(recipes: RunRecipe[] | undefined, repo: string): RunRecipe[] {
  return (recipes ?? []).filter((r) => r.repo_key !== null && r.repo_key === repo);
}

/** One run target in a few words: "compose, on workstation, services/checkout". */
export function targetText(target: RunTarget): string {
  const where = target.on.startsWith("machine:") ? `on ${target.on.slice("machine:".length)}` : target.on;
  const name = target.name === target.kind ? target.name : `${target.name} (${target.kind})`;
  return [name, where, target.service].filter(Boolean).join(", ");
}

/** Where an entry's scope is, in a few words: the workspace (the library's Global) or a repository's. */
export function scopeText(entry: Pick<KnowledgeEntry, "scope_level" | "scope_label" | "personal">): string {
  const where =
    entry.scope_level === "workspace"
      ? entry.scope_label && entry.scope_label !== "Global"
        ? `workspace · ${entry.scope_label}`
        : "workspace"
      : entry.scope_label
        ? `project · ${entry.scope_label}`
        : "project";
  return entry.personal ? `${where} · personal` : where;
}

/**
 * Rule suggestions, split by where they go. Standalone every theme is a candidate delivery
 * rule; connected, a theme about code becomes a proposal for one of the suite's knowledge packs
 * (offered at a feature's learn step, curated in the suite) and is never staged here.
 */
export function splitSuggestions(
  suggestions: RuleSuggestion[] | undefined,
  connected: boolean,
): { process: RuleSuggestion[]; code: RuleSuggestion[] } {
  const all = suggestions ?? [];
  if (!connected) return { process: all, code: [] };
  return {
    process: all.filter((s) => s.kind !== "code"),
    code: all.filter((s) => s.kind === "code"),
  };
}

/** A theme's words as a title: ["retry", "idempotency"] → "Retry, idempotency". */
export function suggestionTitle(s: Pick<RuleSuggestion, "words">): string {
  const text = s.words.join(", ");
  return text ? text[0].toUpperCase() + text.slice(1) : "Recurring theme";
}

/** What a draft says of where its theme came from: the count and a few task keys. */
export function suggestionBody(s: Pick<RuleSuggestion, "count" | "tasks">): string {
  const notes = `${s.count} review note${s.count === 1 ? "" : "s"}`;
  const tasks = s.tasks.slice(0, 5).join(", ");
  return (tasks ? `Came back in ${notes} (${tasks}).` : `Came back in ${notes}.`).slice(0, 800);
}

/** A rule draft a person finishes from a suggestion: guidance, with the theme as its title. */
export function draftFromSuggestion(s: RuleSuggestion, scope: RuleScopeInfo | undefined): RuleDraft {
  const draft = emptyDraft(scope);
  const title = suggestionTitle(s);
  return {
    ...draft,
    key: slugKey(s.key || title),
    title,
    body: suggestionBody(s),
  };
}
