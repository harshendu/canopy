import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { KnowledgeList } from "../../api/types";
import { targetText } from "../../lib/knowledge";
import { httpUrl } from "../../lib/traceability";

/**
 * Where each of the project's repositories can run its verify, from the learning suite's run
 * recipes (docs/LEARNING_SUITE.md §7) — shown at a feature's verify stage while connected.
 * Shares its query with the Repositories tab, and the server's repository key with it (a
 * recipe is `mapped` when the map holds its `repo_key`), so the two agree. Each recipe lists
 * its targets: what runs, where.
 */
export default function RunRecipesLine({ projectId }: { projectId: number }) {
  const recipes = useQuery({
    queryKey: ["knowledge", projectId, "run_recipe"],
    queryFn: () => api.get<KnowledgeList>(`/knowledge?project_id=${projectId}&kind=run_recipe`),
  });
  const rows = (recipes.data?.summary?.run_recipes ?? []).filter((r) => r.mapped);
  if (rows.length === 0) return null;
  return (
    <ul className="space-y-0.5 text-xs text-slate-500">
      {rows.map((r) => {
        const href = httpUrl(r.home_url);
        return (
          <li key={r.id}>
            Verify for <span className="font-mono text-slate-700">{r.repo}</span> can run:{" "}
            {href ? (
              <a href={href} target="_blank" rel="noreferrer" className="text-canopy-700 hover:underline">
                {r.title}
              </a>
            ) : (
              <span className="text-slate-700">{r.title}</span>
            )}
            {r.targets.length > 0 && (
              <ul className="ml-4 list-disc">
                {r.targets.map((t) => (
                  <li key={t.name}>{targetText(t)}</li>
                ))}
              </ul>
            )}
          </li>
        );
      })}
    </ul>
  );
}
