import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { api } from "../api/client";
import type { AvailableWork as Available } from "../api/types";
import { AVAILABLE_SHOWN, askText, availableDetail, availablePath } from "../lib/availableWork";

/** "Reviews and checks you can take": work on other people's tasks that a column's "Who may
 *  claim" opens to this person (USER_FLOWS §AE2). A request of its own, so it never holds up My
 *  work; hidden when there is nothing to take. Sessions claim, so there is no claim button. */
export default function AvailableWork() {
  const [all, setAll] = useState(false);
  const { data, isError, refetch } = useQuery({
    queryKey: ["available-work"],
    queryFn: () => api.get<Available>("/work/available"),
  });
  if (isError && !data) {
    return (
      <p role="alert" className="text-sm text-red-700">
        Couldn’t load work you can take.{" "}
        <button type="button" onClick={() => void refetch()} className="underline">
          Try again
        </button>
      </p>
    );
  }
  if (data?.at_claim_limit) {
    return (
      <p className="text-sm text-slate-500">
        There are reviews or checks you could take. You hold as many claims as you can. Hand one off
        or release it to take another.
      </p>
    );
  }
  if (!data || data.items.length === 0) return null;
  const rows = all ? data.items : data.items.slice(0, AVAILABLE_SHOWN);
  return (
    <section
      aria-labelledby="available-work"
      className="rounded-lg border border-slate-200 bg-white p-4"
    >
      <h2 id="available-work" className="font-semibold">
        Reviews and checks you can take
      </h2>
      <p className="mb-2 text-sm text-slate-500">
        Assigned to someone else, open to you. To take one, ask Claude: “{askText(data.items[0])}”.
      </p>
      <ul className="space-y-1 text-sm">
        {rows.map((item) => (
          <li key={`${item.task_id}-${item.stage}`}>
            <Link
              to={availablePath(item)}
              className="flex flex-wrap items-center gap-x-2 rounded px-2 py-1 hover:bg-slate-50"
            >
              {item.key && <span className="font-mono text-xs text-slate-400">{item.key}</span>}
              <span className="min-w-0 break-words">{item.name}</span>
              <span className="ml-auto text-xs text-slate-500">{availableDetail(item)}</span>
            </Link>
          </li>
        ))}
      </ul>
      {data.items.length > AVAILABLE_SHOWN && (
        <button
          type="button"
          onClick={() => setAll((v) => !v)}
          aria-expanded={all}
          className="mt-2 text-sm text-canopy-700 hover:underline"
        >
          {all ? "Show fewer" : `Show all (${data.total})`}
        </button>
      )}
      {all && data.total > data.items.length && (
        <p className="mt-1 text-xs text-slate-500">
          The first {data.items.length} of {data.total}.
        </p>
      )}
    </section>
  );
}
