import { useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { ADR, Component, KnowledgeBrief, KnowledgeKind, KnowledgeList } from "../../api/types";
import { refusalText } from "../../lib/execution";
import {
  KIND_LABELS,
  KIND_ORDER,
  countsText,
  groupByKind,
  listedIndexes,
  ruleListEmpty,
  targetText,
} from "../../lib/knowledge";
import { httpUrl } from "../../lib/traceability";
import { featureOn, useFeatures } from "../../lib/useFeatures";
import KnowledgeEntryRow from "./KnowledgeEntryRow";
import KnowledgeSharing, { useKnowledgeIndexes } from "./KnowledgeSharing";

/**
 * Project → Governance → Knowledge (docs/LEARNING_SUITE.md §7): what the learning suite knows
 * about this project and the workspace, by kind — titles linking each entry's row in the suite's
 * knowledge sheet, never the text — with what needs a look: components without a profile, house
 * rules never cited, rules often waived (or that the suite has sent no counts to tell), and where
 * each repository's verify can run; and who sees the viewer's own entries (Sharing). Shown while
 * connected.
 */
export default function KnowledgeTab({ projectId }: { projectId: number }) {
  const features = useFeatures();
  const [kind, setKind] = useState<KnowledgeKind | "">("");
  const [retired, setRetired] = useState(false);
  const params = new URLSearchParams({ project_id: String(projectId) });
  if (kind) params.set("kind", kind);
  if (retired) params.set("include_retired", "true");
  const list = useQuery({
    queryKey: ["knowledge", projectId, kind, retired],
    queryFn: () => api.get<KnowledgeList>(`/knowledge?${params.toString()}`),
  });
  // Every live entry, whatever the filters show (the same query as the list's unfiltered one).
  const all = useQuery({
    queryKey: ["knowledge", projectId, "", false],
    queryFn: () => api.get<KnowledgeList>(`/knowledge?project_id=${projectId}`),
  });
  const hasPersonalGlobal = (all.data?.entries ?? []).some((e) => e.scope_level === "workspace" && e.personal);
  const indexes = useKnowledgeIndexes(projectId);
  // The Sharing section is there when it has a row to list.
  const sharingShows = listedIndexes(indexes.data?.indexes).length > 0;
  const architectureOn = featureOn(features, "architecture");
  const components = useQuery({
    queryKey: ["components", projectId],
    queryFn: () => api.get<Component[]>(`/architecture/components?project_id=${projectId}`),
    enabled: architectureOn,
  });
  const adrs = useQuery({
    queryKey: ["adrs", projectId],
    queryFn: () => api.get<ADR[]>(`/architecture/adrs?project_id=${projectId}`),
    enabled: architectureOn,
  });
  const componentName = new Map((components.data ?? []).map((c) => [c.id, c.name]));
  const adrLabel = new Map(
    (adrs.data ?? []).map((a) => [a.id, `ADR-${String(a.number).padStart(4, "0")}`]),
  );
  const summary = list.data?.summary ?? null;
  const groups = groupByKind(list.data?.entries ?? []);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="max-w-3xl">
          <h2 className="text-lg font-semibold">Knowledge</h2>
          <p className="text-sm text-slate-500">
            What the learning suite knows about this project and the workspace (the library's
            Global): its house rules, decision checks, component profiles, lessons and run recipes.
            canopy keeps each one's title and a link to its row in the suite's knowledge sheet; the
            text stays in the suite's review store. Entries your sessions push are visible only to
            you until you share them{sharingShows && " (see Sharing below)"}, unless their knowledge
            document is itself shared.
          </p>
        </div>
        <div className="flex items-center gap-3 text-sm">
          <select
            value={kind}
            onChange={(e) => setKind(e.target.value as KnowledgeKind | "")}
            className="rounded border border-slate-300 px-2 py-1"
            aria-label="Kind"
          >
            <option value="">Every kind</option>
            {KIND_ORDER.map((k) => (
              <option key={k} value={k}>
                {KIND_LABELS[k]}
              </option>
            ))}
          </select>
          <label className="flex items-center gap-1 text-slate-600">
            <input type="checkbox" checked={retired} onChange={(e) => setRetired(e.target.checked)} />
            Retired too
          </label>
        </div>
      </div>

      {/* keyed: an open share dialog belongs to the project it was opened on */}
      <KnowledgeSharing key={projectId} projectId={projectId} hasPersonalGlobal={hasPersonalGlobal} />

      {list.isError ? (
        <p className="text-sm text-red-700">Couldn't load the knowledge index: {refusalText(list.error)}</p>
      ) : list.isLoading ? (
        <p className="text-sm text-slate-500">Loading the knowledge index…</p>
      ) : (
        <>
          {summary && (
            <section className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-4">
              <div className="rounded-lg border border-slate-200 bg-white p-3">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">In the index</h3>
                <ul className="mt-1 space-y-0.5 text-sm text-slate-700">
                  {KIND_ORDER.map((k) => (
                    <li key={k} className="flex justify-between">
                      <span>{KIND_LABELS[k]}</span>
                      <span className="tabular-nums">{summary.by_kind[k] ?? 0}</span>
                    </li>
                  ))}
                </ul>
                {summary.stale > 0 && (
                  <p className="mt-2 text-xs text-amber-800">
                    {summary.stale} stale: the suite has pushed a newer list for their scope.
                  </p>
                )}
              </div>
              <SummaryCard
                title="Components without a profile"
                empty="Every component has one."
                items={summary.components_without_profile.map((c) => ({ key: String(c.id), text: c.name }))}
              />
              <BriefCard title="Rules never cited" empty={ruleListEmpty(summary)} items={summary.rules_never_cited} />
              <BriefCard title="Rules often waived" empty={ruleListEmpty(summary)} items={summary.rules_often_waived} />
            </section>
          )}

          {summary && summary.run_recipes.length > 0 && (
            <section className="rounded-lg border border-slate-200 bg-white p-3">
              <h3 className="text-sm font-semibold text-slate-700">Where verify can run</h3>
              <ul className="mt-1 divide-y divide-slate-100 text-sm">
                {summary.run_recipes.map((r) => (
                  <li key={r.id} className="flex flex-wrap items-baseline gap-2 py-1">
                    <span className="font-mono text-slate-700">{r.repo ?? "—"}</span>
                    <BriefLink brief={r} />
                    {!r.mapped && (
                      <span className="text-xs text-amber-700">not in this project's repositories</span>
                    )}
                    {r.targets.length > 0 && (
                      <span className="text-xs text-slate-500">{r.targets.map(targetText).join(" · ")}</span>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          )}

          {groups.length === 0 ? (
            <p className="rounded-lg border border-dashed border-slate-200 p-4 text-sm text-slate-500">
              Nothing in the index yet. A session in one of this project's repositories pushes it
              once the suite's review store changes, after a curate, a research or a feature's learn
              step (MCP <code>push_knowledge_index</code>). Entries a teammate's sessions pushed
              appear here only once that teammate shares them.
            </p>
          ) : (
            groups.map((g) => (
              <section key={g.kind} className="space-y-1">
                <h3 className="font-semibold">
                  {g.label} <span className="text-sm font-normal text-slate-400">{g.entries.length}</span>
                </h3>
                <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200 bg-white px-3">
                  {g.entries.map((e) => (
                    <KnowledgeEntryRow
                      key={e.id}
                      entry={e}
                      componentNames={e.component_ids.map((id) => componentName.get(id) ?? `#${id}`)}
                      adrLabel={e.adr_id != null ? (adrLabel.get(e.adr_id) ?? `ADR #${e.adr_id}`) : undefined}
                    />
                  ))}
                </ul>
              </section>
            ))
          )}
        </>
      )}
    </div>
  );
}

function SummaryCard({
  title,
  empty,
  items,
}: {
  title: string;
  empty: string;
  items: { key: string; text: string }[];
}) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-3">
      <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">{title}</h3>
      {items.length === 0 ? (
        <p className="mt-1 text-sm text-slate-400">{empty}</p>
      ) : (
        <ul className="mt-1 space-y-0.5 text-sm text-slate-700">
          {items.map((i) => (
            <li key={i.key}>{i.text}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

function BriefLink({ brief }: { brief: KnowledgeBrief }) {
  const href = httpUrl(brief.home_url);
  return href ? (
    <a href={href} target="_blank" rel="noreferrer" className="text-canopy-700 hover:underline">
      {brief.title}
    </a>
  ) : (
    <span>{brief.title}</span>
  );
}

function BriefCard({ title, empty, items }: { title: string; empty: string; items: KnowledgeBrief[] }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-3">
      <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">{title}</h3>
      {items.length === 0 ? (
        <p className="mt-1 text-sm text-slate-400">{empty}</p>
      ) : (
        <ul className="mt-1 space-y-1 text-sm text-slate-700">
          {items.map((b) => (
            <li key={b.id}>
              <BriefLink brief={b} /> <code className="text-xs text-slate-400">{b.ref}</code>
              {b.kind === "decision_check" && <span className="text-xs text-slate-500"> · decision check</span>}
              {countsText(b.counts) && <span className="text-xs text-slate-500"> · {countsText(b.counts)}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
