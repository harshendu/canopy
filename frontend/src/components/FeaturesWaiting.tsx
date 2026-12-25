import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { api } from "../api/client";
import type { MyFeature } from "../api/types";

const SHOWN = 5;

/** The features waiting for the signed-in person, one row each with the first step that is
 *  theirs; the step is taken on the feature. Nothing when no feature waits. */
export default function FeaturesWaiting() {
  const [all, setAll] = useState(false);
  const { data, isError } = useQuery({
    queryKey: ["my-features"],
    queryFn: () => api.get<MyFeature[]>("/me/features"),
  });

  if (!data) {
    return isError ? (
      <p role="alert" className="text-sm text-red-700">
        The features waiting for you could not be loaded.
      </p>
    ) : null;
  }
  if (data.length === 0) return null;
  return (
    <section aria-label="Features waiting for you" className="rounded-lg border border-slate-200 bg-white p-4">
      <h2 className="mb-2 font-semibold">Features waiting for you</h2>
      <ul className="space-y-1 text-sm">
        {(all ? data : data.slice(0, SHOWN)).map((f) => (
          <li key={f.feature_id}>
            <Link
              to={`/projects/${f.project_id}/features/${f.key}`}
              className="flex flex-wrap items-center gap-x-2 rounded px-2 py-1 hover:bg-slate-50"
            >
              <span className="shrink-0 font-mono text-xs text-slate-400">{f.key}</span>
              <span className="min-w-0 break-words">{f.title}</span>
              <span className="ml-auto text-xs text-slate-600">{f.action}</span>
            </Link>
          </li>
        ))}
      </ul>
      {data.length > SHOWN && (
        <button
          type="button"
          onClick={() => setAll((v) => !v)}
          aria-expanded={all}
          className="mt-2 text-sm text-canopy-700 hover:underline"
        >
          {all ? "Show fewer" : `Show all (${data.length})`}
        </button>
      )}
    </section>
  );
}

/** The gates of agent work this person may decide, as one line to where they are decided. */
export function SignoffsWaiting({ count }: { count: number }) {
  if (count === 0) return null;
  return (
    <p className="text-sm">
      <Link to="/reviews?tab=decisions" className="font-medium text-canopy-700 hover:underline">
        {count === 1 ? "1 decision on agent work waits for you" : `${count} decisions on agent work wait for you`}
      </Link>
    </p>
  );
}
