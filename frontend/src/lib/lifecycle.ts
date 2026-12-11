import { ApiError } from "../api/client";
import type {
  CheckGlance,
  CheckRead,
  FeatureBoard,
  FeatureCard,
  FeatureCockpit,
  FeatureEvent,
  FeatureFields,
  FeatureSize,
  FeatureState,
  LifecycleStage,
  LifecycleColumn,
  StoryProgress,
  WaiverIn,
} from "../api/types";

/**
 * The feature lifecycle in plain words (docs/LEARNING_SUITE.md §4, USER_FLOWS §FL): its stages
 * and states, a card's checks at a glance, what a move needs, the refusals and the history.
 * Pure and unit-tested. canopy stays the judge of every move: these only shape the forms, and a
 * refusal from the server is shown as it says.
 */

export const STAGES: readonly LifecycleStage[] = [
  "idea",
  "requirements",
  "design",
  "plan",
  "build",
  "review",
  "verify",
  "release",
  "learn",
];

export const STAGE_LABEL: Record<LifecycleStage, string> = {
  idea: "Idea",
  requirements: "Requirements",
  design: "Design",
  plan: "Plan",
  build: "Build",
  review: "Review",
  verify: "Verify",
  release: "Release",
  learn: "Learn",
};

/** What leaving each stage asks for, in a line (the board's column hint). */
export const STAGE_HINT: Record<LifecycleStage, string> = {
  idea: "the problem, who has it, the outcome it serves",
  requirements: "the PRD and the spec's acceptance criteria",
  design: "the design and the decisions it needs",
  plan: "the plan and its stories",
  build: "every story built",
  review: "every story reviewed",
  verify: "QA's report and the criteria met",
  release: "deployed, with notes and a way back",
  learn: "the record, the retrospective, the outcome's check",
};

export const STATE_LABEL: Record<FeatureState, string> = {
  active: "Active",
  paused: "Paused",
  closed: "Closed",
  abandoned: "Abandoned",
};

export const SIZES = ["xs", "s", "m", "l", "xl"] as const;

export function stageIndex(stage: LifecycleStage): number {
  return STAGES.indexOf(stage);
}

/** The stage after this one (null after learn: a feature closes from there). */
export function nextStage(stage: LifecycleStage): LifecycleStage | null {
  const index = stageIndex(stage);
  return index >= 0 && index < STAGES.length - 1 ? STAGES[index + 1] : null;
}

/** Where an advance may go: any stage ahead (skipping one needs its checks waived). */
export function stagesAhead(stage: LifecycleStage): LifecycleStage[] {
  return STAGES.slice(stageIndex(stage) + 1);
}

/** Where a reopen may go: any stage behind. */
export function stagesBehind(stage: LifecycleStage): LifecycleStage[] {
  return STAGES.slice(0, Math.max(stageIndex(stage), 0));
}

/** Where a feature's cockpit lives. */
export function featurePath(projectId: number, key: string): string {
  return `/projects/${projectId}/features/${encodeURIComponent(key)}`;
}

/** Closed and abandoned are final: nothing moves the feature again. */
export function isFinal(state: FeatureState): boolean {
  return state === "closed" || state === "abandoned";
}

// --------------------------------------------------------------------------- //
// The board
// --------------------------------------------------------------------------- //

export interface BoardLayout {
  columns: (LifecycleColumn & { cards: FeatureCard[] })[];
  /** closed and abandoned features, most recently finished first */
  finished: FeatureCard[];
}

/** A column per stage with its live features: those waiting on a person first (longest wait
 *  first), then the longest in the stage. Closed and abandoned features sit apart. */
export function layoutBoard(board: Pick<FeatureBoard, "columns" | "features">): BoardLayout {
  const live = board.features.filter((f) => !isFinal(f.state));
  const order = (a: FeatureCard, b: FeatureCard) => {
    const wait = (b.waiting?.hours ?? -1) - (a.waiting?.hours ?? -1);
    if (wait !== 0) return wait;
    const days = b.days_in_stage - a.days_in_stage;
    return days !== 0 ? days : a.number - b.number;
  };
  const finished = board.features
    .filter((f) => isFinal(f.state))
    .sort((a, b) => (b.closed_at ?? "").localeCompare(a.closed_at ?? "") || b.number - a.number);
  return {
    columns: board.columns.map((column) => ({
      ...column,
      cards: live.filter((f) => f.stage === column.stage).sort(order),
    })),
    finished,
  };
}

// --------------------------------------------------------------------------- //
// Checks
// --------------------------------------------------------------------------- //

/** pass; block (failing, it stops the feature leaving); fail (failing, recorded without
 *  stopping it); skip (not asked at this effort, or not applicable). */
export type CheckTone = "pass" | "block" | "fail" | "skip";

export function checkTone(check: Pick<CheckGlance, "status" | "asked" | "blocks">): CheckTone {
  if (check.status === "pass") return "pass";
  if (check.status !== "fail" || !check.asked) return "skip";
  return check.blocks ? "block" : "fail";
}

export const TONE_CLASS: Record<CheckTone, string> = {
  pass: "bg-emerald-50 text-emerald-700 border-emerald-200",
  block: "bg-red-50 text-red-700 border-red-200",
  fail: "bg-amber-50 text-amber-800 border-amber-200",
  skip: "bg-slate-50 text-slate-400 border-slate-200",
};

export const TONE_MARK: Record<CheckTone, string> = { pass: "✓", block: "✕", fail: "!", skip: "–" };

export const TONE_WORD: Record<CheckTone, string> = {
  pass: "passes",
  block: "fails, and stops it leaving the stage",
  fail: "fails; recorded, it does not stop the move",
  skip: "not asked at this effort",
};

export const CLASS_WORD: Record<CheckGlance["cls"], string> = {
  record: "a record",
  approval: "a person's approval",
  door: "a one-way decision",
};

/** "all 3 checks pass", "2 of 4 checks pass · 1 blocking", "no checks asked". */
export function checksText(card: Pick<FeatureCard, "passing" | "failing" | "blocking">): string {
  const asked = card.passing + card.failing;
  if (asked === 0) return "no checks asked";
  if (card.failing === 0) return asked === 1 ? "its check passes" : `all ${asked} checks pass`;
  const blocking = card.blocking ? ` · ${card.blocking} blocking` : "";
  return `${card.passing} of ${asked} checks pass${blocking}`;
}

// --------------------------------------------------------------------------- //
// Time and stories
// --------------------------------------------------------------------------- //

/** "today", "1 day", "12 days". */
export function daysText(days: number): string {
  const whole = Math.floor(days);
  if (whole < 1) return "today";
  return whole === 1 ? "1 day" : `${whole} days`;
}

/** "under an hour", "5 h", "3 days". */
export function hoursText(hours: number): string {
  if (hours < 1) return "under an hour";
  if (hours < 48) return `${Math.floor(hours)} h`;
  return `${Math.floor(hours / 24)} days`;
}

/** "no stories yet", "2 of 5 stories done". */
export function storiesText(stories: StoryProgress): string {
  if (stories.total === 0) return "no stories yet";
  return `${stories.done} of ${stories.total} ${stories.total === 1 ? "story" : "stories"} done`;
}

/** The share of the stories done, 0–1 (0 with none). */
export function storyShare(stories: StoryProgress): number {
  return stories.total ? Math.min(1, stories.done / stories.total) : 0;
}

// --------------------------------------------------------------------------- //
// What a move needs (the server decides; this shapes the form)
// --------------------------------------------------------------------------- //

export interface AdvanceNeeds {
  target: LifecycleStage | null;
  /** cannot be waived: a one-way decision, or an approval at heavy — it must be given */
  mustGive: CheckRead[];
  /** failing records that stop the move (or sit in a skipped stage): each needs a reason */
  needReason: CheckRead[];
  /** failing approvals at medium: "go on" answers them, or a waiver with a reason */
  approvals: CheckRead[];
  /** failing records of the stage that do not stop it: recorded in the move */
  recorded: CheckRead[];
}

/** What an advance to `target` (the next stage by default) needs, read from the cockpit's
 *  checks as canopy's assessment reads them (`lifecycle.assess`). */
export function advanceNeeds(
  cockpit: Pick<FeatureCockpit, "stage" | "stages">,
  target?: LifecycleStage | null,
): AdvanceNeeds {
  const goal = target ?? nextStage(cockpit.stage);
  const needs: AdvanceNeeds = { target: goal, mustGive: [], needReason: [], approvals: [], recorded: [] };
  if (!goal || stageIndex(goal) <= stageIndex(cockpit.stage)) return needs;
  const passing = STAGES.slice(stageIndex(cockpit.stage), stageIndex(goal));
  for (const view of cockpit.stages) {
    if (!passing.includes(view.stage)) continue;
    const skipped = view.stage !== cockpit.stage;
    for (const check of view.checks) {
      if (check.status !== "fail") continue;
      if (check.cls === "approval" && !check.asked) continue;
      if (check.cls === "door") needs.mustGive.push(check);
      else if (check.cls === "approval") {
        (check.effort === "heavy" ? needs.mustGive : needs.approvals).push(check);
      } else if (skipped || check.blocks) needs.needReason.push(check);
      else needs.recorded.push(check);
    }
  }
  return needs;
}

/** Closing (from learn) needs each failing learn check waived with a reason. */
export function closeNeeds(cockpit: Pick<FeatureCockpit, "stages">): CheckRead[] {
  const learn = cockpit.stages.find((s) => s.stage === "learn");
  return (learn?.checks ?? []).filter((c) => c.status === "fail");
}

/** The waivers a form sends: the named checks that were given a reason. */
export function waiversFrom(reasons: Record<string, string>, keys: readonly string[]): WaiverIn[] {
  return keys
    .map((check) => ({ check, reason: (reasons[check] ?? "").trim() }))
    .filter((w) => w.reason !== "");
}

// --------------------------------------------------------------------------- //
// The idea's form
// --------------------------------------------------------------------------- //

/** The idea form's fields, as strings a form holds. */
export interface IdeaDraft {
  title: string;
  idea: string;
  for_whom: string;
  why_now: string;
  size: FeatureSize | "";
  owner: string;
  outcome: string;
  no_outcome: boolean;
  epic: string;
}

export function toDraft(f: FeatureCockpit): IdeaDraft {
  return {
    title: f.title,
    idea: f.idea ?? "",
    for_whom: f.for_whom ?? "",
    why_now: f.why_now ?? "",
    size: f.size ?? "",
    owner: f.owner_engineer_id != null ? String(f.owner_engineer_id) : "",
    outcome: f.outcome_id != null ? String(f.outcome_id) : "",
    no_outcome: f.no_outcome,
    epic: f.epic_task_id != null ? String(f.epic_task_id) : "",
  };
}

/** The fields a save changes: only what differs from the feature as it stands. */
export function draftChanges(feature: FeatureCockpit, draft: IdeaDraft): FeatureFields {
  const text = (v: string) => (v.trim() ? v.trim() : null);
  const id = (v: string) => (v ? Number(v) : null);
  const next: FeatureFields = {
    title: draft.title.trim(),
    idea: text(draft.idea),
    for_whom: text(draft.for_whom),
    why_now: text(draft.why_now),
    size: draft.size || null,
    owner_engineer_id: id(draft.owner),
    outcome_id: id(draft.outcome),
    no_outcome: draft.no_outcome,
    epic_task_id: id(draft.epic),
  };
  const before: FeatureFields = {
    title: feature.title,
    idea: feature.idea,
    for_whom: feature.for_whom,
    why_now: feature.why_now,
    size: feature.size,
    owner_engineer_id: feature.owner_engineer_id,
    outcome_id: feature.outcome_id,
    no_outcome: feature.no_outcome,
    epic_task_id: feature.epic_task_id,
  };
  const out: FeatureFields = {};
  for (const key of Object.keys(next) as (keyof FeatureFields)[]) {
    if ((next[key] ?? null) !== (before[key] ?? null)) {
      (out as Record<string, unknown>)[key] = next[key];
    }
  }
  return out;
}

// --------------------------------------------------------------------------- //
// Refusals
// --------------------------------------------------------------------------- //

export interface RefusedCheck {
  key: string;
  label: string;
  todo: string;
  waivable: boolean;
  people_only: boolean;
}

export interface LifecycleRefusal {
  code: string | null;
  message: string;
  /** the checks that stopped a move (`exit_checks_failing`) */
  checks: RefusedCheck[];
}

/** canopy's refusal, read from an API error: its code, its message and the checks it names. */
export function lifecycleRefusal(error: unknown): LifecycleRefusal {
  const raw = error instanceof Error ? error.message : String(error ?? "");
  const fallback = (message: string): LifecycleRefusal => ({ code: null, message, checks: [] });
  if (!(error instanceof ApiError)) return fallback(raw || "Something went wrong.");
  try {
    const detail = (JSON.parse(raw) as { detail?: unknown }).detail;
    if (typeof detail === "string") return fallback(detail);
    if (Array.isArray(detail)) {
      const fields = detail
        .map((d) => (d as { loc?: unknown[] }).loc?.slice(-1)[0])
        .filter((f): f is string => typeof f === "string");
      return fallback(`canopy did not take ${fields.length ? fields.join(", ") : "the form"}.`);
    }
    if (detail && typeof detail === "object") {
      const d = detail as { code?: unknown; message?: unknown; checks?: unknown };
      const checks = Array.isArray(d.checks)
        ? (d.checks as Record<string, unknown>[]).map((c) => ({
            key: String(c.key ?? ""),
            label: String(c.label ?? c.key ?? ""),
            todo: String(c.todo ?? ""),
            waivable: Boolean(c.waivable),
            people_only: Boolean(c.people_only),
          }))
        : [];
      return {
        code: typeof d.code === "string" ? d.code : null,
        message: typeof d.message === "string" ? d.message : raw,
        checks,
      };
    }
  } catch {
    // not JSON: the status text
  }
  return fallback(raw || `canopy answered ${error.status}.`);
}

// --------------------------------------------------------------------------- //
// History
// --------------------------------------------------------------------------- //

/** A move in words: "Idea → Requirements", "Reopened at Design (from Build)", "Paused in Plan". */
export function eventText(event: Pick<FeatureEvent, "move" | "from_stage" | "to_stage">): string {
  const to = STAGE_LABEL[event.to_stage] ?? event.to_stage;
  const from = event.from_stage ? (STAGE_LABEL[event.from_stage] ?? event.from_stage) : null;
  switch (event.move) {
    case "created":
      return `Added as an idea${event.to_stage === "idea" ? "" : ` in ${to}`}`;
    case "advanced":
      return from ? `${from} → ${to}` : `Moved to ${to}`;
    case "reopened":
      return from ? `Reopened at ${to} (from ${from})` : `Reopened at ${to}`;
    case "paused":
      return `Paused in ${to}`;
    case "resumed":
      return `Resumed in ${to}`;
    case "closed":
      return "Closed";
    case "abandoned":
      return `Abandoned in ${to}`;
    default:
      return `${event.move} (${to})`;
  }
}

/** Who made the move: a person, a person's session ("Ana (agent)", as canopy names it), or
 *  canopy following the stories. */
export function eventActor(event: Pick<FeatureEvent, "actor_kind" | "actor">): string {
  return event.actor_kind === "system" ? "canopy, following its stories" : event.actor;
}

/** The waivers a move recorded, in words ("went on past prd_approved", "spec_approved: …"). */
export function waivedText(event: Pick<FeatureEvent, "waived">): string[] {
  return event.waived.map((w) =>
    w.kind === "go_on" ? `went on past ${w.check}` : `${w.check} waived: ${w.reason}`,
  );
}
