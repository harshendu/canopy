import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { DecisionTrace, KnowledgeList } from "../../api/types";
import KnowledgeEntryRow from "./KnowledgeEntryRow";

/**
 * An ADR's "Checked by" (docs/LEARNING_SUITE.md §7): the learning suite's decision checks that
 * come from it, beside its fitness rules and the reviews that cite it (from the decision's
 * trace, the query the Traceability panel below shares). Shown while connected.
 */
export default function AdrCheckedBy({ adrId, projectId }: { adrId: number; projectId: number }) {
  const checks = useQuery({
    queryKey: ["knowledge", projectId, "adr", adrId],
    queryFn: () =>
      api.get<KnowledgeList>(`/knowledge?project_id=${projectId}&adr_id=${adrId}&kind=decision_check`),
  });
  const trace = useQuery({
    queryKey: ["traceability-adr", adrId],
    queryFn: () => api.get<DecisionTrace>(`/architecture/adrs/${adrId}/traceability`),
  });
  const entries = checks.data?.entries ?? [];
  const fitness = trace.data?.fitness.length ?? 0;
  const citing = new Set((trace.data?.cited_by ?? []).map((c) => `${c.task_id}:${c.kind}`)).size;
  if (checks.isError) return null;

  return (
    <div className="space-y-1 border-t border-slate-100 pt-2">
      <div className="text-xs font-semibold uppercase tracking-wide text-slate-400">Checked by</div>
      {entries.length === 0 ? (
        <p className="text-xs text-slate-400">
          {checks.isLoading ? "Loading…" : "No decision check in the learning suite comes from this decision yet."}
        </p>
      ) : (
        <ul className="divide-y divide-slate-100">
          {entries.map((e) => (
            <KnowledgeEntryRow key={e.id} entry={e} showScope={false} />
          ))}
        </ul>
      )}
      {(fitness > 0 || citing > 0) && (
        <p className="text-xs text-slate-500">
          {[
            fitness > 0 ? `${fitness} fitness rule${fitness === 1 ? "" : "s"}` : null,
            citing > 0 ? `cited in ${citing} review${citing === 1 ? "" : "s"} or report${citing === 1 ? "" : "s"}` : null,
          ]
            .filter(Boolean)
            .join(" · ")}{" "}
          (see Traceability below)
        </p>
      )}
    </div>
  );
}
