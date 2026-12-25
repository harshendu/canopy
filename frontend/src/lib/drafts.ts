/**
 * Finalising a draft plan (USER_FLOWS §C10.2), kept pure: whether it makes canopy tasks or the
 * project's tracker items, the create/update split stated before the write, the button and
 * confirm wording, and what stops it. The project's tracking mode decides — never assume Jira.
 */
import type {
  CardWait,
  Connection,
  DraftDependency,
  DraftLinkNote,
  DraftLinkResult,
  DraftTask,
  ProjectTracking,
  SpecStory,
  TrackerCapabilities,
} from "../api/types";

/** native: canopy tasks; tracker: the bound tracker's items (content only, never status). */
export type FinalizeMode = "native" | "tracker";

export function finalizeModeOf(tracking: Pick<ProjectTracking, "mode">): FinalizeMode {
  return tracking.mode === "mirrored" ? "tracker" : "native";
}

/** Whether a draft task already became real work in this mode — a re-finalise updates it
 *  (the canopy task it created, or the tracker item it created) instead of duplicating. */
export function alreadyFinalized(
  task: Pick<DraftTask, "task_id" | "external_id">,
  mode: FinalizeMode,
): boolean {
  return mode === "native" ? task.task_id != null : Boolean(task.external_id);
}

export interface FinalizeSplit {
  creates: number;
  updates: number;
}

export function finalizeSplit(
  tasks: readonly Pick<DraftTask, "task_id" | "external_id">[],
  mode: FinalizeMode,
): FinalizeSplit {
  const updates = tasks.filter((t) => alreadyFinalized(t, mode)).length;
  return { creates: tasks.length - updates, updates };
}

/** "Create tasks" / "Update Jira tickets" — Update once every draft task exists already. */
export function finalizeLabel(mode: FinalizeMode, trackerLabel: string, split: FinalizeSplit): string {
  const verb = split.creates === 0 && split.updates > 0 ? "Update" : "Create";
  return mode === "native" ? `${verb} tasks` : `${verb} ${trackerLabel} tickets`;
}

function count(n: number, noun: string): string {
  return `${n} ${noun}${n === 1 ? "" : "s"}`;
}

/** The pre-flight confirm: the split, stated before the write, and how many tasks get a
 *  floor (finalising writes it as you). */
export function finalizeConfirm(
  planTitle: string,
  mode: FinalizeMode,
  trackerLabel: string,
  split: FinalizeSplit,
  floors = 0,
): string {
  const floorLine = floors > 0 ? [`• give ${count(floors, "task")} the floor its draft task shows`] : [];
  if (mode === "native") {
    return [
      `Create the tasks of “${planTitle}”?`,
      "",
      `• create ${count(split.creates, "new task")}`,
      `• update ${count(split.updates, "existing task")}`,
      ...floorLine,
      "",
      "They join this project's board and schedule, and the project replans.",
    ].join("\n");
  }
  return [
    `Push “${planTitle}” to ${trackerLabel}?`,
    "",
    `• create ${count(split.creates, "new ticket")}`,
    `• update ${count(split.updates, "existing ticket")}`,
    ...floorLine,
    "",
    `This writes to ${trackerLabel} directly — content only, never status. The new items sync back as tasks.`,
  ].join("\n");
}

/** A development profile in words, its floor apart (§5.3): the floor (`minimum`, a level or
 *  a level per stage, and `required`) is what finalising writes as the person who finalises. */
export function profileWords(profile: Record<string, unknown> | null | undefined): {
  floor: string | null;
  rest: string | null;
} {
  if (!profile) return { floor: null, rest: null };
  const words = (value: unknown): string =>
    Array.isArray(value)
      ? value.map(String).join(", ")
      : typeof value === "object" && value !== null
        ? Object.entries(value as Record<string, unknown>)
            .map(([key, inner]) => `${key} ${words(inner)}`)
            .join(", ")
        : String(value);
  const empty = (value: unknown) =>
    value == null || value === "" || (Array.isArray(value) && value.length === 0) ||
    (typeof value === "object" && !Array.isArray(value) && Object.keys(value).length === 0);
  const floor = (["minimum", "required"] as const)
    .filter((key) => !empty(profile[key]))
    .map((key) => `${key} ${words(profile[key])}`);
  const rest = Object.entries(profile)
    .filter(([key, value]) => key !== "minimum" && key !== "required" && !empty(value))
    .map(([key, value]) => (key === "note" ? `note “${String(value)}”` : `${key} ${words(value)}`));
  return { floor: floor.length > 0 ? floor.join(" · ") : null, rest: rest.length > 0 ? rest.join(" · ") : null };
}

/** A profile on one line: "floor: minimum heavy · required security; effort heavy". */
export function profileLine(profile: Record<string, unknown> | null | undefined): string {
  const { floor, rest } = profileWords(profile);
  return [floor ? `floor: ${floor}` : null, rest].filter(Boolean).join("; ") || "empty";
}

export interface FinalizeBlocker {
  message: string;
  /** Where it is fixed: the project's Tracking tab, the Connectors page, or not in the UI. */
  fix: "tracking" | "connectors" | null;
}

/** Why the plan can't be finalised right now (null = it can). Tracker mode needs a binding, a
 *  tracker that creates items and a connection that writes directly with a credential. */
export function finalizeBlocker(input: {
  mode: FinalizeMode;
  tracking: Pick<ProjectTracking, "binding">;
  trackerLabel: string;
  capabilities: TrackerCapabilities | null;
  connection: Pick<Connection, "write_strategy" | "authorized" | "user_connected"> | null;
}): FinalizeBlocker | null {
  const { mode, tracking, trackerLabel: label, capabilities, connection } = input;
  if (mode === "native") return null;
  if (!tracking.binding) {
    return { message: "This mirrored project has no tracker bound yet — bind one on its Tracking tab.", fix: "tracking" };
  }
  if (capabilities && !capabilities.create_items) {
    return {
      message: `${label} can't create items from canopy — create them with Claude and record them back.`,
      fix: null,
    };
  }
  if (connection?.write_strategy === "mcp") {
    return {
      message: `${label} writes are routed through Claude (MCP) by integration policy — create the tickets via Claude, then record them back.`,
      fix: null,
    };
  }
  if (connection?.write_strategy === "disabled") {
    return { message: `${label} writes are disabled by integration policy.`, fix: null };
  }
  if (connection && !connection.authorized && !connection.user_connected) {
    return { message: `The ${label} connection isn't authorized yet.`, fix: "connectors" };
  }
  return null;
}

/** "Export → Email (FS)", "Export → Email (SS +2d)": one draft task waiting on another. */
export function dependencyLabel(
  dep: Pick<DraftDependency, "predecessor_id" | "successor_id" | "type" | "lag">,
  names: ReadonlyMap<number, string>,
): string {
  const name = (id: number) => names.get(id) ?? `#${id}`;
  const lag = dep.lag === 0 ? "" : ` ${dep.lag > 0 ? "+" : "−"}${Math.abs(dep.lag)}d`;
  return `${name(dep.predecessor_id)} → ${name(dep.successor_id)} (${dep.type}${lag})`;
}

/** "Move it to Ready, where the implementer pulls from (a planner of the project)". */
export function waitLine(w: CardWait): string {
  return w.who ? `${w.what} (${w.who})` : w.what;
}

/** What the delegated cards still wait for before a session can claim them: a line per wait,
 *  naming the cards that share it. */
export function cardWaitLines(cards: DraftLinkResult["waits"]): string[] {
  const byWait = new Map<string, string[]>();
  for (const card of cards ?? []) {
    for (const w of card.waits) {
      const line = waitLine(w);
      byWait.set(line, [...(byWait.get(line) ?? []), card.task_key ?? `Task #${card.task_id}`]);
    }
  }
  return [...byWait].map(([line, keys]) => {
    const named = keys.length > 1 ? `${keys.slice(0, -1).join(", ")} and ${keys[keys.length - 1]}` : keys[0];
    return `Before a session can claim ${named}: ${line}`;
  });
}

/** What finalising linked, a line each (§5.3): the stories' tasks, the dependencies, the
 *  profiles and the delegation, then a note for anything it did not link. */
export function linkLines(links: DraftLinkResult | null | undefined, delegateOnLink = false): string[] {
  const lines: string[] = [];
  if (delegateOnLink) {
    lines.push("The tasks are delegated to agents when the sync brings them back.");
  }
  if (!links) return lines;
  if (links.stories.length > 0) lines.push(`Stories: ${links.stories.join(", ")}`);
  const deps = (n: number) => `${n} ${n === 1 ? "dependency" : "dependencies"}`;
  if (links.dependencies > 0) lines.push(`${deps(links.dependencies)} made`);
  if (links.dependencies_updated > 0) lines.push(`${deps(links.dependencies_updated)} brought up to date`);
  const applied = links.applied_profiles ?? [];
  if (applied.length > 0) {
    for (const a of applied) {
      lines.push(`${a.task_key ?? `Task #${a.task_id}`}'s profile written: ${profileLine(a.profile)}`);
    }
  } else if (links.profiles > 0) {
    lines.push(`${count(links.profiles, "task profile")} written`);
  }
  if (links.delegated > 0) lines.push(`${count(links.delegated, "task")} delegated to agents`);
  if (links.intake) lines.push(`The project's agent intake is ${links.intake}.`);
  return [...lines, ...cardWaitLines(links.waits), ...links.notes];
}

/** What linking a plan's tasks could not do, as the plan keeps it (newest first): the
 *  finalise's notes, then each reconciliation's after a sync brought a mirrored plan's items
 *  back — the only place a person sees those. */
export function linkNoteLines(notes: DraftLinkNote[] | null | undefined): string[] {
  return [...(notes ?? [])]
    .reverse()
    .map((n) => `${n.source === "sync" ? "After a sync" : "At the finalise"}, ${n.at.slice(0, 10)}: ${n.text}`);
}

export interface StoryChoice {
  id: number;
  label: string;
  /** Another draft task of the plan already delivers it (one draft task per story). */
  taken: boolean;
}

/** The stories a draft task may deliver: every story of the project's specs, in order, with
 *  the ones another draft task of the plan delivers marked. */
export function storyChoices(
  specs: readonly { title: string; stories?: readonly Pick<SpecStory, "id" | "ref" | "title">[] }[],
  tasks: readonly Pick<DraftTask, "story_id">[],
): StoryChoice[] {
  const taken = new Set(tasks.map((t) => t.story_id).filter((id): id is number => id != null));
  return specs.flatMap((spec) =>
    (spec.stories ?? []).map((s) => ({
      id: s.id,
      label: specs.length > 1 ? `${s.ref} ${s.title} (${spec.title})` : `${s.ref} ${s.title}`,
      taken: taken.has(s.id),
    })),
  );
}
