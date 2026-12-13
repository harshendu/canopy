import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { KnowledgeList, ProjectRepository } from "../../api/types";
import { parseNames } from "../../lib/devProfile";
import { refusalText } from "../../lib/execution";
import { recipesFor, targetText } from "../../lib/knowledge";
import { httpUrl } from "../../lib/traceability";
import { featureOn, useFeatures } from "../../lib/useFeatures";
import { useLearningSuite } from "../../lib/useLearningSuite";
import DevProfileEditor from "./DevProfileEditor";

/**
 * Project → Integrations → Repositories (docs/LEARNING_SUITE.md §2.3): the repositories the
 * project's code lives in, with path prefixes in a monorepo — how the work queue's
 * `find_work(repo=…)`, the learning suite's handshake and `find_projects_for_repo` find the
 * project from a checkout. Core: it works in either mode. While the suite is connected, each
 * repository shows where its verify can run (its run recipe in the knowledge index, §7), and
 * the project's development profile sits below it.
 */
export default function RepositoriesPanel({
  projectId,
  mayPlan,
}: {
  projectId: number;
  mayPlan: boolean;
}) {
  const qc = useQueryClient();
  const { connected } = useLearningSuite();
  const key = ["project-repositories", projectId];
  const rows = useQuery({
    queryKey: key,
    queryFn: () => api.get<ProjectRepository[]>(`/projects/${projectId}/repositories`),
  });
  const features = useFeatures();
  const knowledgeOn = connected && featureOn(features, "governance.docs");
  const recipes = useQuery({
    queryKey: ["knowledge", projectId, "run_recipe"],
    queryFn: () => api.get<KnowledgeList>(`/knowledge?project_id=${projectId}&kind=run_recipe`),
    enabled: knowledgeOn,
  });
  // Guarded where it renders too: an answer cached while connected never shows once the link
  // (or the gate) is off.
  const runRecipes = knowledgeOn ? recipes.data?.summary?.run_recipes : undefined;
  const [repo, setRepo] = useState("");
  const [paths, setPaths] = useState("");
  const [primary, setPrimary] = useState(false);

  const add = useMutation({
    mutationFn: () =>
      api.post<ProjectRepository>(`/projects/${projectId}/repositories`, {
        repo: repo.trim(),
        paths: parseNames(paths),
        is_primary: primary,
      }),
    onSuccess: () => {
      setRepo("");
      setPaths("");
      setPrimary(false);
      qc.invalidateQueries({ queryKey: key });
    },
  });
  const remove = useMutation({
    mutationFn: (id: number) => api.del(`/projects/${projectId}/repositories/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: key }),
  });

  return (
    <div className="space-y-6">
      <section className="rounded-lg border border-slate-200 bg-white p-4">
        <h2 className="text-sm font-semibold text-slate-800">Repositories</h2>
        <p className="mt-1 max-w-3xl text-sm text-slate-500">
          Where this project's code lives. A session in one of these checkouts finds the project
          (the work queue, the learning suite's handshake); in a monorepo, give the project's
          path prefixes, and the mapping that covers the changed paths wins.
        </p>
        <ul className="mt-3 divide-y divide-slate-100">
          {(rows.data ?? []).map((row) => (
            <li key={row.id} className="flex flex-wrap items-center gap-2 py-2 text-sm">
              <span className="font-mono text-slate-800">{row.repo}</span>
              {row.is_primary && (
                <span className="rounded bg-sky-100 px-1.5 py-0.5 text-xs text-sky-800">primary</span>
              )}
              <span className="text-xs text-slate-500">
                {row.paths.length ? row.paths.join(", ") : "the whole repository"}
              </span>
              {recipesFor(runRecipes, row.repo).map((r) => {
                const href = httpUrl(r.home_url);
                return (
                  <span key={r.id} className="rounded bg-emerald-50 px-1.5 py-0.5 text-xs text-emerald-800">
                    verify runs:{" "}
                    {href ? (
                      <a href={href} target="_blank" rel="noreferrer" className="hover:underline">
                        {r.title}
                      </a>
                    ) : (
                      r.title
                    )}
                    {r.targets.length > 0 && (
                      <span className="text-emerald-700"> — {r.targets.map(targetText).join(" · ")}</span>
                    )}
                  </span>
                );
              })}
              {mayPlan && (
                <button
                  type="button"
                  onClick={() => remove.mutate(row.id)}
                  disabled={remove.isPending}
                  className="ml-auto text-xs text-slate-400 hover:text-red-600 disabled:opacity-50"
                >
                  remove
                </button>
              )}
            </li>
          ))}
          {rows.data?.length === 0 && (
            <li className="py-2 text-sm text-slate-400">
              None yet. Until one is added, only the components' code bindings point here.
            </li>
          )}
        </ul>
        {mayPlan && (
          <form
            className="mt-3 flex flex-wrap items-end gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (repo.trim()) add.mutate();
            }}
          >
            <label className="text-xs text-slate-500">
              Repository
              <input
                value={repo}
                onChange={(e) => setRepo(e.target.value)}
                placeholder="owner/name or its git URL"
                className="mt-0.5 block w-64 rounded border border-slate-300 px-2 py-1 text-sm"
              />
            </label>
            <label className="text-xs text-slate-500">
              Path prefixes (optional)
              <input
                value={paths}
                onChange={(e) => setPaths(e.target.value)}
                placeholder="services/payments/, web/checkout/"
                className="mt-0.5 block w-72 rounded border border-slate-300 px-2 py-1 text-sm"
              />
            </label>
            <label className="flex items-center gap-1 pb-1.5 text-xs text-slate-600">
              <input type="checkbox" checked={primary} onChange={(e) => setPrimary(e.target.checked)} />
              Primary
            </label>
            <button
              type="submit"
              disabled={add.isPending || !repo.trim()}
              className="rounded bg-slate-900 px-3 py-1.5 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50"
            >
              Add
            </button>
          </form>
        )}
        {(add.isError || remove.isError) && (
          <p role="alert" className="mt-2 text-xs text-red-600">
            {refusalText(add.error ?? remove.error)}
          </p>
        )}
      </section>

      {connected && (
        <section className="rounded-lg border border-slate-200 bg-white p-4">
          <DevProfileEditor scope="project" scopeId={projectId} mayEdit={mayPlan} mayEditFloor={mayPlan} />
        </section>
      )}
    </div>
  );
}
