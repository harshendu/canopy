// The feature lifecycle's measures (docs/LEARNING_SUITE.md §8, USER_FLOWS §X3) — the wording
// the Delivery views share. The numbers are computed by the backend
// (app/services/lifecycle_metrics.py); this only presents them. Team-level: nothing here names
// a person.
import type { GateKind, LifecycleMetrics, LifecycleStage, StageTime } from "../api/types";
import { GATE_KIND_LABEL } from "./execution";
import { STAGES, STAGE_LABEL, hoursText } from "./lifecycle";

/** "—" with no value, "under a day", "2.5 d". */
export function daysShort(days: number | null | undefined): string {
  if (days == null) return "—";
  if (days < 1) return "under a day";
  return `${Math.round(days * 10) / 10} d`;
}

/** "—" with no value, else the lifecycle's hours wording ("5 h", "3 days"). */
export function hoursShort(hours: number | null | undefined): string {
  return hours == null ? "—" : hoursText(hours);
}

/** "—" with no value, "25%". */
export function shareText(share: number | null | undefined): string {
  return share == null ? "—" : `${Math.round(share * 100)}%`;
}

/** What a person was asked: a document's approval, or a gate of the work queue. */
export function waitKindLabel(kind: string): string {
  if (kind === "doc_approval") return "Document approval";
  return GATE_KIND_LABEL[kind as GateKind] ?? kind.replaceAll("_", " ");
}

export interface StageRow {
  stage: LifecycleStage;
  label: string;
  p50: string;
  p85: string;
  left: number;
  /** the distinct features among `left`, what the percentiles count */
  features: number;
  now: number;
}

/** A row's "Left": the stays, with the features among them when a feature left more than once
 *  ("5 (3 features)"); the percentiles count the features. */
export function leftText(r: Pick<StageRow, "left" | "features">): string {
  return r.features < r.left ? `${r.left} (${r.features} features)` : String(r.left);
}

/** The time-to-answer card: the median over every answer in the window (never one kind's),
 *  and its hint — each kind's median, or why there is no median yet. */
export function answerCard(waits: LifecycleMetrics["waits"]): { value: string; hint: string } {
  if (waits.answered === 0) return { value: "—", hint: "No approval answered in the window" };
  const kinds = waits.by_kind.map((w) => `${waitKindLabel(w.kind)}: ${hoursShort(w.median_hours)}`).join(" · ");
  if (waits.median_hours == null) {
    return { value: "—", hint: `${waits.answered} answered: a median needs 3` };
  }
  const p85 = waits.p85_hours != null ? `P85 ${hoursShort(waits.p85_hours)} · ` : "";
  return { value: hoursShort(waits.median_hours), hint: `${p85}${kinds}` };
}

/** The heading's counts, adding up to the total: paused and abandoned shown when there are any. */
export function featureCounts(f: LifecycleMetrics["features"]): string {
  const parts = [`${f.total} feature(s)`, `${f.active} active`];
  if (f.paused) parts.push(`${f.paused} paused`);
  parts.push(`${f.closed} closed`);
  if (f.abandoned) parts.push(`${f.abandoned} abandoned`);
  return parts.join(" · ");
}

/** The stages in lifecycle order that have anything to show: features left them in the window
 *  or are in them now. */
export function stageRows(stages: StageTime[]): StageRow[] {
  const by = new Map(stages.map((s) => [s.stage, s]));
  const rows: StageRow[] = [];
  for (const stage of STAGES) {
    const s = by.get(stage);
    if (!s || (s.left === 0 && s.now === 0)) continue;
    rows.push({
      stage,
      label: STAGE_LABEL[stage],
      p50: daysShort(s.p50_days),
      p85: daysShort(s.p85_days),
      left: s.left,
      features: s.features_left,
      now: s.now,
    });
  }
  return rows;
}

/** The stage features waited longest in (by P85, else P50), for the headline; null with none. */
export function slowestStage(stages: StageTime[]): StageTime | null {
  let best: StageTime | null = null;
  let bestDays = -1;
  for (const s of stages) {
    const days = s.p85_days ?? s.p50_days;
    if (days != null && days > bestDays) {
      best = s;
      bestDays = days;
    }
  }
  return best;
}

/** The slowest stage's line: the percentile it was found by — the P85 once five features give
 *  one, else the median — never a median labelled P85. */
export function slowestHint(s: StageTime | null): string {
  if (!s) return "No stage left in the window";
  if (s.p85_days != null) return `P85 ${daysShort(s.p85_days)}`;
  return `median ${daysShort(s.p50_days)}`;
}

export interface TrendColumn {
  week: string;
  /** the current week, counted up to now */
  partial: boolean;
  total: number;
  parts: { stage: LifecycleStage; count: number }[];
}

/** Each week's live features per stage, in lifecycle order, for a stacked column chart. */
export function trendColumns(trend: LifecycleMetrics["trend"]): { columns: TrendColumn[]; max: number } {
  const columns = trend.map((w) => {
    const parts = STAGES.filter((s) => (w.by_stage[s] ?? 0) > 0).map((s) => ({
      stage: s,
      count: w.by_stage[s] ?? 0,
    }));
    return { week: w.week_ending, partial: w.partial, total: parts.reduce((n, p) => n + p.count, 0), parts };
  });
  return { columns, max: Math.max(0, ...columns.map((c) => c.total)) };
}

/** "Review → Build (2) · Verify → Build (1)". */
export function reopensText(reopens: LifecycleMetrics["rework"]["reopens"]): string {
  return reopens
    .map((r) => `${STAGE_LABEL[r.from_stage] ?? r.from_stage} → ${STAGE_LABEL[r.to_stage] ?? r.to_stage} (${r.count})`)
    .join(" · ");
}

/** "Design approved: waived 2, gone on past 1". */
export function waiverText(w: LifecycleMetrics["waivers"]["by_check"][number]): string {
  const parts: string[] = [];
  if (w.waived) parts.push(`waived ${w.waived}`);
  if (w.went_on) parts.push(`gone on past ${w.went_on}`);
  return `${w.label}: ${parts.join(", ")}`;
}

/** Whether there is anything to show: a scope without features shows a single line instead. */
export function hasFeatures(m: Pick<LifecycleMetrics, "features">): boolean {
  return m.features.total > 0;
}
