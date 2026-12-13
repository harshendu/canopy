import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { LifecycleMetrics, LifecycleStage } from "../../api/types";
import { STAGES, STAGE_LABEL } from "../../lib/lifecycle";
import {
  daysShort,
  hasFeatures,
  hoursShort,
  reopensText,
  shareText,
  slowestStage,
  stageRows,
  trendColumns,
  waitKindLabel,
  waiverText,
} from "../../lib/lifecycleMeasures";

// The stages are ordered, so their fills are one sequential ramp, light (idea) to dark (learn).
const STAGE_FILL: Record<LifecycleStage, string> = {
  idea: "#d6ece1",
  requirements: "#b9dcca",
  design: "#9accb3",
  plan: "#7bbb9b",
  build: "#5ca983",
  review: "#43966d",
  verify: "#2f855a",
  release: "#256a48",
  learn: "#1b4f36",
};

function Card({ label, value, hint }: { label: string; value: string; hint: string }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-3">
      <div className="text-xs text-slate-500">{label}</div>
      <div className="mt-0.5 text-xl font-semibold tabular-nums">{value}</div>
      <div className="mt-0.5 text-[11px] leading-snug text-slate-400">{hint}</div>
    </div>
  );
}

/**
 * The feature lifecycle's measures (docs/LEARNING_SUITE.md §8, USER_FLOWS §X3) for a project,
 * an initiative or a team: days per stage, waits on people, rework, waivers and the stages
 * over time. Team-level only — nothing names a person; thin data says so.
 * Rendered only while `planning.lifecycle` is on (the caller checks the gate).
 */
export default function LifecycleMeasures({
  scope,
  id,
  weeks,
}: {
  scope: "project" | "initiative" | "team";
  id: number;
  weeks: number;
}) {
  const q = useQuery({
    queryKey: ["lifecycle-metrics", scope, id, weeks],
    queryFn: () => api.get<LifecycleMetrics>(`/${scope}s/${id}/lifecycle/metrics?weeks=${weeks}`),
  });
  if (q.isLoading) return <p className="text-sm text-slate-500">Loading the feature measures…</p>;
  if (!q.data) return null;
  const m = q.data;

  return (
    <section aria-label="Feature lifecycle" className="space-y-3">
      <h3 className="text-sm font-semibold text-slate-700">
        Feature lifecycle
        <span className="ml-2 text-xs font-normal text-slate-400">
          {m.features.total} feature(s) · {m.features.active} active · {m.features.closed} closed
          {m.features.abandoned ? ` · ${m.features.abandoned} abandoned` : ""} · team-level
        </span>
      </h3>
      {!hasFeatures(m) ? (
        <p className="text-xs text-slate-500">No features yet: the measures start with the first one.</p>
      ) : (
        <Measures m={m} />
      )}
    </section>
  );
}

function Measures({ m }: { m: LifecycleMetrics }) {
  const rows = stageRows(m.stages);
  const slowest = slowestStage(m.stages);
  const waitsHint = m.waits.by_kind.length
    ? m.waits.by_kind.map((w) => `${waitKindLabel(w.kind)}: ${hoursShort(w.median_hours)}`).join(" · ")
    : "No approval answered in the window";
  const median = m.waits.by_kind.find((w) => w.median_hours != null)?.median_hours ?? null;
  return (
    <>
      {!m.sufficient && m.reason && (
        <p className="rounded border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-700">{m.reason}</p>
      )}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Card
          label="Slowest stage"
          value={slowest ? STAGE_LABEL[slowest.stage] : "—"}
          hint={slowest ? `P85 ${daysShort(slowest.p85_days ?? slowest.p50_days)}` : "No stage left in the window"}
        />
        <Card
          label="Waiting on a person"
          value={String(m.waits.open_now)}
          hint={
            m.waits.oldest_open_hours != null
              ? `feature(s) now · the oldest for ${hoursShort(m.waits.oldest_open_hours)}`
              : "feature(s) now"
          }
        />
        <Card label="Time to answer" value={hoursShort(median)} hint={waitsHint} />
        <Card
          label="Reopened"
          value={shareText(m.rework.features_reopened_share)}
          hint={`${m.rework.features_reopened} feature(s) · ${m.rework.stories_sent_back} story(ies) sent back`}
        />
      </div>

      {rows.length > 0 && (
        <table className="w-full text-sm">
          <caption className="sr-only">Days a feature spent in each stage</caption>
          <thead>
            <tr className="text-left text-xs text-slate-400">
              <th className="py-1 font-normal">Stage</th>
              <th className="py-1 text-right font-normal">Median</th>
              <th className="py-1 text-right font-normal">85th percentile</th>
              <th className="py-1 text-right font-normal">Left</th>
              <th className="py-1 text-right font-normal">There now</th>
            </tr>
          </thead>
          <tbody className="tabular-nums">
            {rows.map((r) => (
              <tr key={r.stage} className="border-t border-slate-100">
                <td className="py-1">{r.label}</td>
                <td className="py-1 text-right">{r.p50}</td>
                <td className="py-1 text-right">{r.p85}</td>
                <td className="py-1 text-right text-slate-500">{r.left}</td>
                <td className="py-1 text-right text-slate-500">{r.now}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <Trend m={m} />

      {(m.rework.reopens.length > 0 || m.waivers.by_check.length > 0) && (
        <ul className="space-y-1 text-xs text-slate-500">
          {m.rework.reopens.length > 0 && <li>Reopened: {reopensText(m.rework.reopens)}</li>}
          {(m.rework.reviews_failed > 0 || m.rework.qa_failed > 0) && (
            <li>
              Sent back to build by a failed review {m.rework.reviews_failed} time(s), by a failed QA report{" "}
              {m.rework.qa_failed}
            </li>
          )}
          {m.waivers.by_check.length > 0 && (
            <li>Checks waived or gone on past: {m.waivers.by_check.map(waiverText).join(" · ")}</li>
          )}
        </ul>
      )}
    </>
  );
}

/** The live features per stage at each week's end, as stacked columns. */
function Trend({ m }: { m: LifecycleMetrics }) {
  const { columns, max } = trendColumns(m.trend);
  if (max === 0) return null;
  const shown = STAGES.filter((s) => columns.some((c) => c.parts.some((p) => p.stage === s)));
  return (
    <figure className="space-y-1">
      <figcaption className="text-xs text-slate-500">Live features per stage, each week</figcaption>
      <div className="flex h-24 items-end gap-1" role="img" aria-label="Live features per stage, each week">
        {columns.map((c) => (
          <div
            key={c.week}
            className="flex flex-1 flex-col-reverse"
            style={{ height: `${(c.total / max) * 100}%` }}
            title={`Week ending ${c.week}: ${c.parts.map((p) => `${STAGE_LABEL[p.stage]} ${p.count}`).join(", ") || "none"}`}
          >
            {c.parts.map((p) => (
              <div
                key={p.stage}
                style={{ height: `${(p.count / c.total) * 100}%`, background: STAGE_FILL[p.stage] }}
                className="border-t border-white first:border-t-0"
              />
            ))}
          </div>
        ))}
      </div>
      <div className="flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-slate-500">
        {shown.map((s) => (
          <span key={s} className="inline-flex items-center gap-1">
            <span className="inline-block h-2 w-2 rounded-sm" style={{ background: STAGE_FILL[s] }} />
            {STAGE_LABEL[s]}
          </span>
        ))}
      </div>
    </figure>
  );
}
