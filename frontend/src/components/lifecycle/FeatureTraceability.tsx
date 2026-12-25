import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { FeatureTrace, TraceCriterion, TracePr, TraceReview, TraceTask } from "../../api/types";
import {
  CRITERION_GLANCE,
  STORY_VERDICTS,
  isEmptyTrace,
  reviewLine,
  reviewTone,
  traceFacts,
  verdictSummary,
} from "../../lib/featureTrace";
import { fitnessSentence, httpUrl, ledgerFacts, prState, prStateClass, verdictMeta } from "../../lib/traceability";
import { ShareChip } from "../knowledge/KnowledgeEntryRow";

/**
 * A feature's traceability (docs/LEARNING_SUITE.md §8, USER_FLOWS §FL8): each story from its
 * task to its pull requests, reviews, QA reports and criteria, with a verdict canopy works out
 * on every read; the feature-wide criteria; the tasks no story owns; and the decisions the
 * feature rests on with their ledger verdict. Connected to the learning suite, reviews show
 * what they cite and decisions the suite's checks — titles and links, never their text.
 */
export default function FeatureTraceability({ featureKey }: { featureKey: string }) {
  const q = useQuery({
    queryKey: ["feature-trace", featureKey],
    queryFn: () => api.get<FeatureTrace>(`/lifecycle/features/${encodeURIComponent(featureKey)}/traceability`),
  });
  return (
    <section aria-label="Traceability" className="space-y-2">
      <h2 className="text-sm font-semibold text-slate-700">Traceability</h2>
      {q.isLoading ? (
        <p className="text-xs text-slate-400">Loading the trace…</p>
      ) : !q.data ? (
        <p className="text-xs text-slate-500">The trace isn’t available.</p>
      ) : isEmptyTrace(q.data) ? (
        <p className="text-xs text-slate-500">
          Nothing to trace yet: stories, tasks and decisions show here once the feature has them.
        </p>
      ) : (
        <Trace t={q.data} />
      )}
    </section>
  );
}

function Trace({ t }: { t: FeatureTrace }) {
  const facts = traceFacts(t.totals);
  const summary = verdictSummary(t.totals.by_verdict);
  return (
    <div className="space-y-3">
      {(summary || facts.length > 0) && (
        <p className="text-xs text-slate-500">
          {summary && <span className="font-medium text-slate-700">{summary}</span>}
          {summary && facts.length > 0 && " · "}
          {facts.join(" · ")}
        </p>
      )}
      {t.stories.length > 0 && (
        <ul className="space-y-2">
          {t.stories.map((s) => (
            <li key={s.id} className="rounded-md border border-slate-200 bg-white p-2.5">
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <span className={`rounded px-1.5 py-0.5 text-xs ${STORY_VERDICTS[s.verdict].tone}`}>
                  {STORY_VERDICTS[s.verdict].label}
                </span>
                <span className="font-mono text-xs text-slate-400">{s.ref}</span>
                <span className="text-slate-800">{s.title}</span>
                {s.task && <TaskChip task={s.task} />}
              </div>
              <div className="mt-0.5 text-xs text-slate-500">{s.reason}</div>
              <Work prs={s.prs} reviews={[...s.reviews, ...s.qa_reports]} />
              <Criteria criteria={s.criteria} />
            </li>
          ))}
        </ul>
      )}
      {t.spec_tasks.length > 0 && (
        <div>
          <h3 className="text-xs font-semibold text-slate-600">Tasks of a spec without stories</h3>
          <ul className="space-y-2">
            {t.spec_tasks.map((u) => (
              <li key={u.task.id} className="rounded-md border border-slate-200 bg-white p-2.5">
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  <span className={`rounded px-1.5 py-0.5 text-xs ${STORY_VERDICTS[u.verdict].tone}`}>
                    {STORY_VERDICTS[u.verdict].label}
                  </span>
                  <TaskChip task={u.task} />
                  <span className="text-slate-800">{u.task.name}</span>
                  {u.spec_title && <span className="text-xs text-slate-400">{u.spec_title}</span>}
                </div>
                <div className="mt-0.5 text-xs text-slate-500">{u.reason}</div>
                <Work prs={u.prs} reviews={[...u.reviews, ...u.qa_reports]} />
                <Criteria criteria={u.criteria} />
              </li>
            ))}
          </ul>
        </div>
      )}
      {t.feature_criteria.length > 0 && (
        <div>
          <h3 className="text-xs font-semibold text-slate-600">Feature-wide criteria</h3>
          <Criteria criteria={t.feature_criteria} />
        </div>
      )}
      {t.other_tasks.length > 0 && (
        <div>
          <h3 className="text-xs font-semibold text-slate-600">Other tasks (no story owns them)</h3>
          <ul className="space-y-1">
            {t.other_tasks.map((o) => (
              <li key={o.task.id} className="text-xs">
                <TaskChip task={o.task} /> <span className="text-slate-700">{o.task.name}</span>
                <Work prs={o.prs} reviews={[...o.reviews, ...o.qa_reports]} />
              </li>
            ))}
          </ul>
        </div>
      )}
      {t.decisions.length > 0 && (
        <div>
          <h3 className="text-xs font-semibold text-slate-600">Decisions</h3>
          <ul className="space-y-1.5">
            {t.decisions.map((d) => {
              const meta = verdictMeta(d.verdict);
              return (
                <li key={d.adr_id} className="text-xs">
                  <span className={`rounded px-1.5 py-0.5 ${meta.tone}`} title={meta.hint}>
                    {meta.label}
                  </span>{" "}
                  <span className="text-slate-700">
                    ADR-{d.number} {d.title}
                  </span>
                  <div className="text-slate-500">{[d.reason, ...ledgerFacts(d)].join(" · ")}</div>
                  {d.fitness_rules.map((f) => (
                    <div key={f.id} className={f.violated ? "text-red-700" : "text-slate-500"}>
                      {f.violated ? "✕" : "✓"} {fitnessSentence(f)}
                    </div>
                  ))}
                  {d.checks && d.checks.length > 0 && (
                    <div className="text-slate-500">
                      Suite checks:{" "}
                      {d.checks.map((c, i) => {
                        const href = httpUrl(c.home_url);
                        return (
                          <span key={c.id}>
                            {i > 0 && ", "}
                            {href ? (
                              <a href={href} target="_blank" rel="noreferrer" className="text-canopy-700 hover:underline">
                                {c.title}
                              </a>
                            ) : (
                              c.title
                            )}
                            {c.shown_state !== "active" ? ` (${c.shown_state})` : ""}
                            <ShareChip entry={c} className="ml-1" />
                          </span>
                        );
                      })}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );
}

function TaskChip({ task }: { task: TraceTask }) {
  return (
    <span
      className={`rounded px-1 py-0.5 font-mono text-[11px] ${task.done ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-500"}`}
      title={`${task.name}${task.status ? ` — ${task.status}` : ""}`}
    >
      {task.key ?? `#${task.id}`}
    </span>
  );
}

function Work({ prs, reviews }: { prs: TracePr[]; reviews: TraceReview[] }) {
  if (prs.length === 0 && reviews.length === 0) return null;
  return (
    <div className="mt-1 space-y-0.5 text-xs">
      {prs.length > 0 && (
        <div className="flex flex-wrap gap-1">
          {prs.map((pr) => {
            const href = httpUrl(pr.url);
            const label = `${pr.repo}#${pr.number} ${prState(pr)}`;
            return href ? (
              <a
                key={`${pr.repo}-${pr.number}`}
                href={href}
                target="_blank"
                rel="noreferrer"
                className={`rounded px-1 py-0.5 hover:underline ${prStateClass(pr)}`}
              >
                {label}
              </a>
            ) : (
              <span key={`${pr.repo}-${pr.number}`} className={`rounded px-1 py-0.5 ${prStateClass(pr)}`}>
                {label}
              </span>
            );
          })}
        </div>
      )}
      {reviews.map((r) => (
        <div key={r.artifact_id} className={reviewTone(r.verdict)}>
          {reviewLine(r)}
          {r.citations && r.citations.length > 0 && (
            <span className="text-slate-400"> — {r.citations.join(", ")}</span>
          )}
        </div>
      ))}
    </div>
  );
}

function Criteria({ criteria }: { criteria: TraceCriterion[] }) {
  if (criteria.length === 0) return null;
  return (
    <ul className="mt-1 space-y-0.5 text-xs">
      {criteria.map((c) => {
        const glance = CRITERION_GLANCE[c.status];
        const href = httpUrl(c.evidence_url);
        return (
          <li key={c.id} className="flex gap-1.5">
            <span className={glance.tone} title={glance.word}>
              {glance.mark}
            </span>
            <span className="min-w-0 text-slate-600">
              {c.ref && <span className="font-mono text-slate-400">{c.ref} </span>}
              {c.text}
              {href && (
                <>
                  {" "}
                  <a href={href} target="_blank" rel="noreferrer" className="text-canopy-700 hover:underline">
                    evidence
                  </a>
                </>
              )}
              {c.evidence_note && (
                <span className="text-slate-400">
                  {" "}
                  — {c.evidence_note}
                  {c.evidence_note_cut ? "…" : ""}
                </span>
              )}
            </span>
          </li>
        );
      })}
    </ul>
  );
}
