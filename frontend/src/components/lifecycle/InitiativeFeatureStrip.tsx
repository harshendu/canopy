import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { InitiativeFeatures } from "../../api/types";
import { featurePath, hoursText, lifecycleRefusal } from "../../lib/lifecycle";

/**
 * The initiative cockpit's strip (docs/LEARNING_SUITE.md §4.8, USER_FLOWS §FL4): its projects'
 * live features by stage, and the ones waiting on a person, oldest wait first.
 */
export default function InitiativeFeatureStrip({ initiativeId }: { initiativeId: number }) {
  const strip = useQuery({
    queryKey: ["initiative-features", initiativeId],
    queryFn: () => api.get<InitiativeFeatures>(`/initiatives/${initiativeId}/features`),
  });
  if (strip.isLoading) return null;
  if (strip.isError || !strip.data) {
    return <p className="text-xs text-slate-400">{lifecycleRefusal(strip.error).message}</p>;
  }
  const data = strip.data;
  const live = Object.values(data.by_stage).reduce((n, c) => n + c, 0);
  const waiting = data.features
    .filter((f) => f.waiting !== null)
    .sort((a, b) => (b.waiting?.hours ?? 0) - (a.waiting?.hours ?? 0));
  return (
    <section aria-label="Features by stage" className="space-y-2">
      <div className="flex items-center gap-2">
        <h2 className="font-semibold">Features by stage</h2>
        <span className="text-xs text-slate-400">
          {live} live{data.waiting_on_person ? ` · ${data.waiting_on_person} waiting on a person` : ""}
        </span>
      </div>
      {live === 0 ? (
        <p className="text-sm text-slate-500">No features in this initiative's projects yet.</p>
      ) : (
        <ol className="grid grid-cols-3 gap-1 sm:grid-cols-9">
          {data.columns.map((c) => (
            <li
              key={c.stage}
              className={`rounded border px-2 py-1 text-center ${
                data.by_stage[c.stage] ? "border-canopy-500/40 bg-canopy-50" : "border-slate-200 bg-white"
              }`}
            >
              <div className="text-lg font-bold tabular-nums text-slate-700">{data.by_stage[c.stage] ?? 0}</div>
              <div className="text-[11px] text-slate-500">{c.label}</div>
            </li>
          ))}
        </ol>
      )}
      {waiting.length > 0 && (
        <ul className="space-y-0.5 text-sm">
          {waiting.map((f) => (
            <li key={f.id} className="flex flex-wrap items-baseline gap-x-2">
              <Link to={featurePath(f.project_id, f.key)} className="font-mono text-xs text-canopy-700 hover:underline">
                {f.key}
              </Link>
              <span className="text-slate-700">{f.title}</span>
              <span className="text-xs text-amber-800">
                {f.waiting?.what} · {hoursText(f.waiting?.hours ?? 0)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
