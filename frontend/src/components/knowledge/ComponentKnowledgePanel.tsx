import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { Component, ComponentKnowledge, KnowledgeEntry } from "../../api/types";
import { refusalText } from "../../lib/execution";
import { countsText, stateBadge } from "../../lib/knowledge";
import { httpUrl } from "../../lib/traceability";
import KnowledgeEntryRow, { ShareChip } from "./KnowledgeEntryRow";

/**
 * "What reviewers know" about a component (docs/LEARNING_SUITE.md §7): its house rules,
 * decision checks, profile (with its facts count), lessons and run recipes from the learning
 * suite's knowledge index. Pick a component on the map or in the list. Shown while connected.
 * The profile shows its state (stale, proposed, retired) as every other row does.
 */
export default function ComponentKnowledgePanel({
  components,
  selectedId,
  onSelect,
}: {
  components: Component[];
  selectedId: number | null;
  onSelect: (id: number | null) => void;
}) {
  const knowledge = useQuery({
    queryKey: ["component-knowledge", selectedId],
    queryFn: () => api.get<ComponentKnowledge>(`/architecture/components/${selectedId}/knowledge`),
    enabled: selectedId != null,
  });
  const k = knowledge.data;
  const sections: { title: string; entries: KnowledgeEntry[] }[] = k
    ? [
        { title: "House rules", entries: k.house_rules },
        { title: "Decision checks", entries: k.decision_checks },
        { title: "Lessons", entries: k.lessons },
        { title: "Run recipes", entries: k.run_recipes },
      ]
    : [];
  const empty = k
    ? [k.house_rules, k.decision_checks, k.profiles, k.lessons, k.run_recipes].every((l) => l.length === 0)
    : false;

  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="font-semibold">What reviewers know</h2>
        <select
          value={selectedId ?? ""}
          onChange={(e) => onSelect(e.target.value ? Number(e.target.value) : null)}
          className="rounded border border-slate-300 px-2 py-1 text-sm"
          aria-label="Component"
        >
          <option value="">Pick a component…</option>
          {components.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
      </div>
      <p className="mt-1 text-xs text-slate-400">
        From the learning suite's knowledge index: titles and links to where each lives, never the
        text. Click a component on the map to pick it.
      </p>
      {selectedId == null ? null : knowledge.isError ? (
        <p className="mt-2 text-sm text-red-700">{refusalText(knowledge.error)}</p>
      ) : !k ? (
        <p className="mt-2 text-sm text-slate-500">Loading…</p>
      ) : empty ? (
        <p className="mt-2 text-sm text-slate-500">
          The suite has pushed nothing about {k.component_name} yet: no profile, rules or lessons.
        </p>
      ) : (
        <div className="mt-2 space-y-3">
          <div className="text-sm">
            <span className="text-slate-500">Profile: </span>
            {k.profiles.length === 0 ? (
              <span className="text-amber-700">none yet</span>
            ) : (
              k.profiles.map((p) => {
                const badge = stateBadge(p);
                return (
                  <span key={p.id} className="mr-2">
                    {httpUrl(p.home_url) ? (
                      <a href={httpUrl(p.home_url) ?? undefined} target="_blank" rel="noreferrer" className="text-canopy-700 hover:underline">
                        {p.title}
                      </a>
                    ) : (
                      p.title
                    )}
                    {badge && (
                      <span title={badge.title} className={`ml-1 rounded px-1.5 py-0.5 text-xs ${badge.tone}`}>
                        {badge.label}
                      </span>
                    )}
                    <ShareChip entry={p} className="ml-1" />
                    {countsText(p.counts) && <span className="text-xs text-slate-500"> · {countsText(p.counts)}</span>}
                  </span>
                );
              })
            )}
          </div>
          {sections
            .filter((s) => s.entries.length > 0)
            .map((s) => (
              <div key={s.title}>
                <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">{s.title}</h3>
                <ul className="divide-y divide-slate-100">
                  {s.entries.map((e) => (
                    <KnowledgeEntryRow key={e.id} entry={e} />
                  ))}
                </ul>
              </div>
            ))}
        </div>
      )}
    </div>
  );
}
