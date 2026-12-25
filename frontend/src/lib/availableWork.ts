import type { AvailableWorkItem } from "../api/types";

/** Pure wording for "Reviews and checks you can take" on My work (USER_FLOWS §AE2). */

/** Rows shown before "Show all". */
export const AVAILABLE_SHOWN = 5;

/** The board of the task's project with the task's panel open. */
export function availablePath(item: Pick<AvailableWorkItem, "project_id" | "task_id">): string {
  return `/projects/${item.project_id}?tab=board&task=${item.task_id}`;
}

/** "waiting 2 days" for a naive UTC time, or null when canopy has none. */
export function waitingText(since: string | null, now: Date = new Date()): string | null {
  if (!since) return null;
  const at = Date.parse(/Z$|[+-]\d\d:\d\d$/.test(since) ? since : `${since}Z`);
  if (Number.isNaN(at)) return null;
  const hours = Math.floor(Math.max(0, now.getTime() - at) / 3_600_000);
  const count = hours < 24 ? hours : Math.floor(hours / 24);
  if (count < 1) return "waiting less than an hour";
  return `waiting ${count} ${hours < 24 ? "hour" : "day"}${count === 1 ? "" : "s"}`;
}

/** "Review · built by Jakub Nowak · waiting 2 days" */
export function availableDetail(item: AvailableWorkItem, now?: Date): string {
  return [item.stage, item.built_by && `built by ${item.built_by}`, waitingText(item.waiting_since, now)]
    .filter(Boolean)
    .join(" · ");
}

/** What to say to Claude to take one: "review INV-12", "verify INV-14". */
export function askText(item: Pick<AvailableWorkItem, "hands_off" | "key" | "task_id">): string {
  return `${item.hands_off === "qa_report" ? "verify" : "review"} ${item.key ?? `task ${item.task_id}`}`;
}
