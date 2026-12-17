import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { LearningSuiteLink, SuiteMode } from "../../api/types";
import { keptKitsText, standaloneReason, vocabularyChangeText, vocabularySummary } from "../../lib/devProfile";
import { refusalText } from "../../lib/execution";
import { timeAgo } from "../../lib/proposals";
import { LEARNING_SUITE_KEY, useLearningSuite } from "../../lib/useLearningSuite";

/**
 * Admin → Integrations → Learning suite (docs/LEARNING_SUITE.md §13): whether canopy works
 * with the learning suite (connected) or alone, the last handshake a session made, the suite's
 * vocabulary and how it changed (with the kits bound in other sessions, kept from earlier
 * handshakes), the link to the suite's knowledge home, and the profiles naming something the
 * vocabulary lacks. Switching is an admin's, in person.
 */
export default function LearningSuiteCard() {
  const qc = useQueryClient();
  const { link, connected, loading } = useLearningSuite();
  const setMode = useMutation({
    mutationFn: (mode: SuiteMode) => api.put<LearningSuiteLink>("/admin/learning-suite", { mode }),
    onSuccess: (data) => qc.setQueryData(LEARNING_SUITE_KEY, data),
  });

  if (loading) return null;
  const change = link ? vocabularyChangeText(link.vocabulary_change ?? {}) : "";
  const kept = link ? keptKitsText(link) : "";
  const stale = link?.profiles_with_unknown_names ?? [];

  return (
    <section className="rounded-lg border border-slate-200 bg-white p-4" aria-label="Learning suite">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="max-w-2xl">
          <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-800">
            Learning suite
            <span
              className={`rounded px-1.5 py-0.5 text-xs font-medium ${
                connected ? "bg-emerald-100 text-emerald-800" : "bg-slate-100 text-slate-600"
              }`}
            >
              {connected ? "Connected" : "Standalone"}
            </span>
          </h2>
          <p className="mt-1 text-sm text-slate-500">
            Connected, the learning suite (the review-context plugin and its kits) does a stage's
            reviewing, building and verifying while canopy keeps the records, and projects and
            tasks gain development profiles: which kits review the work, how hard, and a floor.
            Switching it off keeps every record; the panels hide until it is back.
          </p>
          {!connected && <p className="mt-1 text-xs text-slate-400">{standaloneReason(link?.reason)}</p>}
        </div>
        <button
          type="button"
          onClick={() => setMode.mutate(connected ? "standalone" : "connected")}
          disabled={setMode.isPending}
          className={`rounded px-3 py-1.5 text-sm font-medium disabled:opacity-50 ${
            connected
              ? "border border-slate-300 text-slate-700 hover:bg-slate-50"
              : "bg-slate-900 text-white hover:bg-slate-700"
          }`}
        >
          {connected ? "Disconnect" : "Connect"}
        </button>
      </div>
      {setMode.isError && (
        <p role="alert" className="mt-2 text-xs text-red-600">
          {refusalText(setMode.error)}
        </p>
      )}

      {link && (
        <dl className="mt-4 grid grid-cols-1 gap-x-6 gap-y-2 text-sm sm:grid-cols-[10rem_1fr]">
          <dt className="text-xs uppercase text-slate-400">Last handshake</dt>
          <dd className="text-slate-700">
            {link.last_handshake ? (
              <>
                {timeAgo(link.last_handshake.at)}
                {link.last_handshake.by && <> by {link.last_handshake.by}</>}
                {link.suite?.name && (
                  <>
                    {" "}
                    — {link.suite.name} {link.suite.version}
                  </>
                )}
              </>
            ) : (
              <span className="text-slate-400">None yet: the suite's first session will make it.</span>
            )}
          </dd>
          <dt className="text-xs uppercase text-slate-400">Contract</dt>
          <dd className="text-slate-700">
            canopy speaks {link.contract}
            {link.suite?.contract && <>; the suite {link.suite.contract}</>}
          </dd>
          <dt className="text-xs uppercase text-slate-400">Vocabulary</dt>
          <dd className="text-slate-700">
            {vocabularySummary(link.vocabulary ?? {})}
            {kept && <div className="mt-0.5 text-xs text-slate-500">{kept}</div>}
            {change && <div className="mt-0.5 text-xs text-amber-700">{change}</div>}
          </dd>
          {link.rulebook_url && (
            <>
              <dt className="text-xs uppercase text-slate-400">Knowledge</dt>
              <dd>
                <a
                  href={link.rulebook_url}
                  target="_blank"
                  rel="noreferrer"
                  title="The link the suite last sent as its knowledge home, kept until a handshake sends another. From suite 0.34.2 it is the review store's knowledge sheet (a machine with no store sends none; 0.34.1 sent its rulebook catalog's, frozen since 0.29); each Knowledge entry links its own row in the knowledge sheet."
                  className="text-sky-700 hover:underline"
                >
                  The suite's knowledge home
                </a>
              </dd>
            </>
          )}
          {stale.length > 0 && (
            <>
              <dt className="text-xs uppercase text-slate-400">Profiles to fix</dt>
              <dd>
                <ul className="space-y-0.5 text-xs text-amber-800">
                  {stale.map((row) => (
                    <li key={`${row.scope_level}-${row.scope_id}`}>
                      {row.scope_level} {row.key ?? `#${row.scope_id}`}: {row.names.join(", ")}
                    </li>
                  ))}
                </ul>
              </dd>
            </>
          )}
        </dl>
      )}
    </section>
  );
}
