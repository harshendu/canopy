import { ApiError } from "../api/client";
import type {
  KnowledgeEntry,
  KnowledgeIndex,
  KnowledgeKind,
  KnowledgeSummary,
  RuleScopeInfo,
  RuleSuggestion,
  RunRecipe,
  RunTarget,
} from "../api/types";
import { refusalText } from "./execution";
import { emptyDraft, slugKey, type RuleDraft } from "./policy";
import { parseUtc } from "./proposals";
import { httpUrl } from "./traceability";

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
export function groupByKind<T extends { kind: KnowledgeKind }>(
  entries: T[],
): { kind: KnowledgeKind; label: string; entries: T[] }[] {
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
export function scopeText(entry: Pick<KnowledgeEntry, "scope_level" | "scope_label">): string {
  if (entry.scope_level === "workspace") {
    return entry.scope_label && entry.scope_label !== "Global"
      ? `workspace · ${entry.scope_label}`
      : "workspace";
  }
  return entry.scope_label ? `project · ${entry.scope_label}` : "project";
}

// --- Who sees an entry, and sharing your own index ---

/** The host an entry's link goes to, as a browser resolves it; "" without a web address. */
export function linkHost(url: string | null): string {
  const href = httpUrl(url);
  return href ? new URL(href).host : "";
}

/** A row's chip for who sees the entry, or null when its shared home document already says. */
export function shareChip(
  entry: Pick<KnowledgeEntry, "personal" | "shared_by" | "yours" | "home_url">,
): { label: string; title: string; tone: string } | null {
  if (entry.shared_by != null) {
    const host = linkHost(entry.home_url);
    return {
      label: entry.yours ? "shared by you" : `shared by ${entry.shared_by}`,
      title: host ? `Shared by its owner; the link goes to ${host}.` : "Shared by its owner.",
      tone: "bg-emerald-50 text-emerald-700",
    };
  }
  if (entry.personal) {
    return { label: "only you", title: "Only you see this entry.", tone: "bg-slate-100 text-slate-600" };
  }
  return null;
}

/** "1 entry", "3 entries". */
export function entryCount(n: number): string {
  return `${n} ${n === 1 ? "entry" : "entries"}`;
}

/** An index's repository, as the screens name it. */
export function indexLabel(index: Pick<KnowledgeIndex, "scope_label">): string {
  return index.scope_label || "this project (no repository named)";
}

function indexDay(iso: string | null): string {
  if (!iso) return "";
  return parseUtc(iso).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

/** The indexes the Sharing section lists: the viewer's own, every shared one, and a paused one the
 *  viewer may stop. */
export function listedIndexes(indexes: KnowledgeIndex[] | undefined): KnowledgeIndex[] {
  return (indexes ?? []).filter((i) => i.yours || i.shared || i.paused);
}

/** What the Sharing section says of one index, and its button (null: none). */
export function sharingRow(index: KnowledgeIndex): { text: string; button: string | null } {
  const label = indexLabel(index);
  if (index.shared) {
    const who = index.yours ? "you" : index.owner;
    let text = `${label}: shared by ${who} on ${indexDay(index.shared_at)} · ${entryCount(index.entries)}.`;
    if (!index.yours) {
      text += ` Links open ${index.owner}'s knowledge sheet. If you cannot open one, ask ${index.owner} for access.`;
    }
    // a shared index keeps its button with no live entry: what is pushed later is shared too
    return { text, button: index.can_stop ? "Stop sharing" : null };
  }
  if (index.paused) {
    const text = index.yours
      ? `${label}: sharing is paused, as sharing needs a part in this project; viewers cannot. Only you see ` +
        `its ${entryCount(index.entries)}. They show to everyone again once you may share here.`
      : `${label}: ${index.owner}'s sharing is paused, as they may no longer share on this project. Only they ` +
        `see their entries, which show to everyone again once they may.`;
    return { text, button: index.can_stop ? "Stop sharing" : null };
  }
  if (index.entries === 0) return { text: `${label}: nothing live to share.`, button: null };
  if (index.stopped_at) {
    // never by comparing names: two people may share one
    const who = index.yours && index.stopped_by_owner ? "you" : (index.stopped_by ?? "someone");
    return {
      text: `${label}: ${who} stopped sharing it on ${indexDay(index.stopped_at)}. Only you see it.`,
      button: index.can_share ? "Share again…" : null,
    };
  }
  const only = `Only you can see ${entryCount(index.entries)} your sessions pushed for ${label}.`;
  return index.can_share
    ? { text: only, button: "Share with everyone…" }
    : { text: `${only} Sharing them needs a part in this project; viewers cannot.`, button: null };
}

/** What a row's button does: open the share dialog, or stop the share once the person confirms. */
export function actionFor(
  index: KnowledgeIndex,
  confirm: (question: string) => boolean,
): "dialog" | { stop: number } | null {
  if (!index.shared && !index.paused) return "dialog";
  if (index.share_id !== null && confirm(stopConfirm(index))) return { stop: index.share_id };
  return null;
}

/** The body of a share: the index as it was listed, so exactly what was read is shared. */
export function shareBody(projectId: number, index: Pick<KnowledgeIndex, "index_key" | "digest">) {
  return { project_id: projectId, index_key: index.index_key, digest: index.digest };
}

/**
 * After a share is refused as out of date (409) and the list is read again: the dialog stays, on
 * the new list, or closes with the reason when the index is not listed any more or has no live
 * entry left (a stopped one stays listed, with nothing to share).
 */
export function afterRefusal(
  sentKey: string,
  fresh: KnowledgeIndex[],
  message: string,
): { dialog: { index: KnowledgeIndex; error: string }; problem: null } | { dialog: null; problem: string } {
  const next = fresh.find((i) => i.index_key === sentKey);
  return next && next.entries > 0
    ? { dialog: { index: next, error: message }, problem: null }
    : { dialog: null, problem: message };
}

/** What the confirm asks before a share is stopped. */
export function stopConfirm(index: KnowledgeIndex): string {
  const label = indexLabel(index);
  if (index.paused) {
    const whose = index.yours ? label : `${index.owner}'s entries from ${label}`;
    return `Stop sharing ${whose}?\nSharing is paused now; once stopped, it does not start again by itself. Nothing is deleted.`;
  }
  return index.yours
    ? `Stop sharing ${label}?\nOnly you will see these entries again. Nothing is deleted.`
    : `Stop sharing ${index.owner}'s entries from ${label}?\nOnly ${index.owner} will see them. ` +
        `Nothing is deleted, and ${index.owner} can share them again.`;
}

/** What to say once a share is stopped: nothing for your own, whose row stays and says it; a
 *  planner or admin loses the row of another's, so it is said below the list. Only a personal
 *  home's entries are ever shared, so they are then their owner's alone. */
export function stoppedNotice(index: KnowledgeIndex): string | null {
  if (index.yours) return null;
  return `Stopped sharing ${index.owner}'s entries from ${indexLabel(index)}. Only ${index.owner} sees them.`;
}

/** What a share or a stop said about the index it was done on (`shared`: what it left it as). */
export type ShareNotice = { key: string; shared: boolean; text: string };

/** That notice while its row still says so: someone else's stop or share since makes it untrue. */
export function noticeText(notice: ShareNotice | null, indexes: KnowledgeIndex[]): string {
  if (!notice) return "";
  const shared = Boolean(indexes.find((i) => i.index_key === notice.key)?.shared);
  return shared === notice.shared ? notice.text : "";
}

/** What to say once an index is shared: nothing unless its entries link somewhere. */
export function sharedNotice(index: Pick<KnowledgeIndex, "titles">): string | null {
  return index.titles.some((t) => linkHost(t.home_url))
    ? "Shared. The links open only for people you give access to your knowledge sheet."
    : null;
}

/** Why a share was refused, in the dialog's words. */
export function shareRefusalText(error: unknown): string {
  if (error instanceof ApiError && error.status === 409) {
    try {
      const code = (JSON.parse(error.message) as { detail?: { code?: unknown } }).detail?.code;
      if (code === "index_changed") {
        return "The entries changed while this was open. Check the new list, then share.";
      }
    } catch {
      // not JSON: canopy's own words below
    }
  }
  return refusalText(error);
}

/** Where Tab goes in a dialog of `count` focusable things with the focus on the `at`th (-1: outside
 *  it): the one to focus, or null to leave it to the browser. */
export function wrapFocus(count: number, at: number, back: boolean): number | null {
  if (count === 0) return null;
  if (at < 0) return back ? count - 1 : 0;
  if (back) return at === 0 ? count - 1 : null;
  return at === count - 1 ? 0 : null;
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
