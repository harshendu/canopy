import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { FeatureEvent } from "../../api/types";
import { eventActor, eventText, lifecycleRefusal, waivedText } from "../../lib/lifecycle";
import { formatDay, parseUtc } from "../../lib/proposals";

/**
 * A feature's history (USER_FLOWS §FL3): every move, newest first — who made it (a person, a
 * person's session, or canopy following the stories), why, the checks that failed as they
 * stood, and what was waived or gone on past.
 */
export default function FeatureHistory({ featureId }: { featureId: number }) {
  const history = useQuery({
    queryKey: ["feature-history", featureId],
    queryFn: () => api.get<FeatureEvent[]>(`/lifecycle/features/${featureId}/history`),
  });
  if (history.isLoading) return <p className="text-xs text-slate-400">Loading the history…</p>;
  if (history.isError) return <p className="text-xs text-red-600">{lifecycleRefusal(history.error).message}</p>;
  const events = [...(history.data ?? [])].reverse();
  return (
    <ol className="space-y-2">
      {events.map((event) => {
        const failing = event.checks.filter((c) => c.status === "fail");
        return (
          <li key={event.id} className="border-l-2 border-slate-200 pl-3 text-sm">
            <div className="flex flex-wrap items-baseline gap-x-2">
              <span className="font-medium text-slate-700">{eventText(event)}</span>
              <span className="text-xs text-slate-400">
                {eventActor(event)} · {formatDay(parseUtc(event.at).toISOString())}
              </span>
            </div>
            {event.reason && <div className="text-xs text-slate-600">{event.reason}</div>}
            {waivedText(event).map((line) => (
              <div key={line} className="text-xs text-amber-800">
                {line}
              </div>
            ))}
            {failing.length > 0 && event.move === "advanced" && (
              <div className="text-xs text-slate-400">
                Failing then: {failing.map((c) => c.key.replace(/_/g, " ")).join(", ")}
              </div>
            )}
          </li>
        );
      })}
    </ol>
  );
}
