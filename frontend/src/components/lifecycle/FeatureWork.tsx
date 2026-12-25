import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { ADR, DraftPlan, FeatureCockpit, FeatureCriterion, Spec } from "../../api/types";
import { waitLine } from "../../lib/drafts";
import { lifecycleRefusal } from "../../lib/lifecycle";
import { groupCriteria, groupHeading } from "../../lib/specs";

type Linkable = "spec" | "decision" | "plan";

const PATCH_PATH: Record<Linkable, (id: number) => string> = {
  spec: (id) => `/specs/${id}`,
  decision: (id) => `/architecture/adrs/${id}`,
  plan: (id) => `/draft-plans/${id}`,
};

const chip = "rounded px-1 py-0.5 text-[10px]";

/**
 * What the feature's stages rest on (USER_FLOWS §FL2): the requirements (its specs and their
 * acceptance criteria), the design (its decisions), the plan (its draft plans) and the delivery
 * (its stories: built, reviewed, QA's report, pull requests). A planner links an existing spec,
 * decision or draft plan of the project to the feature; the records stay where they are.
 */
export default function FeatureWork({ feature, mayPlan }: { feature: FeatureCockpit; mayPlan: boolean }) {
  const qc = useQueryClient();
  const project = feature.project_id;
  const link = useMutation({
    mutationFn: ({ kind, id, on }: { kind: Linkable; id: number; on: boolean }) =>
      api.patch(PATCH_PATH[kind](id), { feature_id: on ? feature.id : null }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["feature"] });
      void qc.invalidateQueries({ queryKey: ["feature-candidates"] });
    },
  });
  const pick = (kind: Linkable, id: number) => link.mutate({ kind, id, on: true });
  const drop = (kind: Linkable, id: number) => link.mutate({ kind, id, on: false });

  return (
    <div className="space-y-4">
      <Section title="Requirements" hint="the spec, its stories and their acceptance criteria">
        {feature.specs.length === 0 && <Empty>No spec linked.</Empty>}
        {feature.specs.map((spec) => {
          const stories = spec.stories ?? [];
          return (
            <div key={spec.id} className="text-sm">
              <div className="flex items-center gap-1.5">
                <Link to={`/projects/${project}?tab=specs`} className="font-medium text-canopy-700 hover:underline">
                  {spec.title}
                </Link>
                <span className={`${chip} bg-slate-100 text-slate-500`}>{spec.status.replace(/_/g, " ")}</span>
                {mayPlan && <Unlink onClick={() => drop("spec", spec.id)} />}
              </div>
              {groupCriteria(stories, spec.criteria).map((g) => {
                const heading = groupHeading(g, stories.length > 0);
                return (
                  <div key={g.story?.id ?? "wide"} className="mt-0.5 pl-3">
                    {heading && (
                      <div className="flex flex-wrap items-center gap-1.5 text-xs">
                        <span className="font-medium text-slate-600">{heading}</span>
                        {g.story && (
                          <span className={`${chip} bg-slate-100 text-slate-500`}>
                            {g.story.task_key ?? "no task yet"}
                          </span>
                        )}
                      </div>
                    )}
                    {g.criteria.length === 0 ? (
                      <p className="pl-2 text-xs text-amber-700">No criteria of its own.</p>
                    ) : (
                      <ul className={`space-y-0.5 text-xs ${heading ? "pl-2" : ""}`}>
                        {g.criteria.map((c) => (
                          <CriterionLine key={c.id} criterion={c} />
                        ))}
                      </ul>
                    )}
                  </div>
                );
              })}
            </div>
          );
        })}
        {mayPlan && (
          <Picker
            label="Link a spec"
            queryKey={["feature-candidates", "spec", project]}
            load={async () =>
              (await api.get<Spec[]>(`/specs?project_id=${project}`))
                .filter((s) => s.feature_id == null)
                .map((s) => ({ id: s.id, label: s.title }))
            }
            onPick={(id) => pick("spec", id)}
          />
        )}
      </Section>

      <Section title="Design" hint="the decisions it needs (a one-way door waits for a person)">
        {feature.decisions.length === 0 && <Empty>No decision linked.</Empty>}
        {feature.decisions.map((d) => (
          <div key={d.id} className="flex items-center gap-1.5 text-sm">
            <Link to={`/projects/${project}?tab=decisions`} className="text-canopy-700 hover:underline">
              ADR-{d.number} {d.title}
            </Link>
            <span className={`${chip} bg-slate-100 text-slate-500`}>{d.status}</span>
            {d.reversibility === "one_way" && <span className={`${chip} bg-amber-50 text-amber-800`}>one-way door</span>}
            {mayPlan && <Unlink onClick={() => drop("decision", d.id)} />}
          </div>
        ))}
        {mayPlan && (
          <Picker
            label="Link a decision"
            queryKey={["feature-candidates", "decision", project]}
            load={async () =>
              (await api.get<ADR[]>(`/architecture/adrs?project_id=${project}`))
                .filter((a) => a.feature_id == null)
                .map((a) => ({ id: a.id, label: `ADR-${a.number} ${a.title}` }))
            }
            onPick={(id) => pick("decision", id)}
          />
        )}
      </Section>

      <Section title="Plan" hint="the draft plan, then its stories">
        {feature.plans.length === 0 && <Empty>No draft plan linked.</Empty>}
        {feature.plans.map((p) => (
          <div key={p.id} className="flex items-center gap-1.5 text-sm">
            <Link to={`/projects/${project}?tab=drafts`} className="text-canopy-700 hover:underline">
              {p.title}
            </Link>
            <span className={`${chip} bg-slate-100 text-slate-500`}>{p.status}</span>
            {mayPlan && <Unlink onClick={() => drop("plan", p.id)} />}
          </div>
        ))}
        {mayPlan && (
          <Picker
            label="Link a draft plan"
            queryKey={["feature-candidates", "plan", project]}
            load={async () =>
              (await api.get<DraftPlan[]>(`/projects/${project}/draft-plans`))
                .filter((p) => p.feature_id == null)
                .map((p) => ({ id: p.id, label: p.title }))
            }
            onPick={(id) => pick("plan", id)}
          />
        )}
      </Section>

      <Section title="Delivery" hint="its stories: what a delegated one still waits for, built, reviewed, QA's report, pull requests">
        {feature.tasks.length === 0 ? (
          <Empty>No stories yet: they come from the plan, under the epic or the spec.</Empty>
        ) : (
          <table className="w-full text-sm">
            <tbody>
              {feature.tasks.map((t) => (
                <tr key={t.id} className="border-t border-slate-100 align-top">
                  <td className="py-1 pr-2 font-mono text-xs text-slate-500">{t.key ?? `#${t.id}`}</td>
                  <td className="py-1 pr-2 text-slate-700">
                    {t.name}
                    {(t.waits ?? []).length > 0 && (
                      <ul aria-label="Before a session can claim it" className="text-xs text-amber-800">
                        {(t.waits ?? []).map((w) => (
                          <li key={w.code}>{waitLine(w)}</li>
                        ))}
                      </ul>
                    )}
                  </td>
                  <td className="py-1 pr-2 text-xs text-slate-500">{t.status ?? "—"}</td>
                  <td className="py-1 text-xs">
                    <span className="flex flex-wrap gap-1">
                      {t.built && <span className={`${chip} bg-emerald-50 text-emerald-700`}>built</span>}
                      {t.reviewed && <span className={`${chip} bg-emerald-50 text-emerald-700`}>reviewed</span>}
                      {t.review_verdict && !t.reviewed && (
                        <span className={`${chip} bg-amber-50 text-amber-800`}>{t.review_verdict.replace(/_/g, " ")}</span>
                      )}
                      {t.has_qa_report && <span className={`${chip} bg-sky-50 text-sky-700`}>QA report</span>}
                      {t.pull_requests.map((pr) =>
                        pr.url ? (
                          <a
                            key={`${pr.repo}#${pr.number}`}
                            href={pr.url}
                            target="_blank"
                            rel="noreferrer"
                            className={`${chip} bg-slate-100 text-slate-600 hover:underline`}
                          >
                            #{pr.number} {pr.merged ? "merged" : pr.state}
                          </a>
                        ) : (
                          <span key={`${pr.repo}#${pr.number}`} className={`${chip} bg-slate-100 text-slate-600`}>
                            #{pr.number} {pr.merged ? "merged" : pr.state}
                          </span>
                        ),
                      )}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {feature.behind.length > 0 && (
          <ul className="text-xs text-amber-800">
            {feature.behind.map((b) => (
              <li key={b.task_id}>
                {b.label}: {b.where}
              </li>
            ))}
          </ul>
        )}
      </Section>
      {link.isError && (
        <p role="alert" className="text-xs text-red-700">
          {lifecycleRefusal(link.error).message}
        </p>
      )}
    </div>
  );
}

function Section({ title, hint, children }: { title: string; hint: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="space-y-1.5">
      <h3 className="text-sm font-semibold text-slate-700">
        {title} <span className="text-xs font-normal text-slate-400">— {hint}</span>
      </h3>
      {children}
    </section>
  );
}

function Empty({ children }: { children: ReactNode }) {
  return <p className="text-xs text-slate-400">{children}</p>;
}

function Unlink({ onClick }: { onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} className="ml-auto text-xs text-slate-400 hover:text-red-600">
      unlink
    </button>
  );
}

/** "Link a …": the project's records not yet on a feature, loaded when opened. */
function Picker({
  label,
  queryKey,
  load,
  onPick,
}: {
  label: string;
  queryKey: unknown[];
  load: () => Promise<{ id: number; label: string }[]>;
  onPick: (id: number) => void;
}) {
  const [open, setOpen] = useState(false);
  const options = useQuery({ queryKey, queryFn: load, enabled: open });
  if (!open) {
    return (
      <button type="button" onClick={() => setOpen(true)} className="text-xs font-medium text-sky-700 hover:underline">
        + {label}
      </button>
    );
  }
  return (
    <div className="flex items-center gap-2">
      <select
        aria-label={label}
        defaultValue=""
        onChange={(e) => {
          if (e.target.value) {
            onPick(Number(e.target.value));
            setOpen(false);
          }
        }}
        className="rounded border border-slate-300 px-2 py-1 text-sm"
      >
        <option value="">{options.isLoading ? "Loading…" : `— ${label.toLowerCase()} —`}</option>
        {(options.data ?? []).map((o) => (
          <option key={o.id} value={o.id}>
            {o.label}
          </option>
        ))}
      </select>
      {options.data && options.data.length === 0 && (
        <span className="text-xs text-slate-400">none in this project without a feature</span>
      )}
      <button type="button" onClick={() => setOpen(false)} className="text-xs text-slate-500 hover:text-slate-800">
        Cancel
      </button>
    </div>
  );
}

/** A criterion in the cockpit: its verdict, reference, text and where the design meets it. */
function CriterionLine({ criterion: c }: { criterion: FeatureCriterion }) {
  const tone =
    c.status === "met" ? "text-emerald-700" : c.status === "waived" ? "text-slate-400" : "text-amber-700";
  return (
    <li className="flex flex-wrap gap-1.5">
      <span className={tone}>{c.status}</span>
      {c.ref && <span className="font-mono text-slate-400">{c.ref}</span>}
      <span className="text-slate-600">{c.text}</span>
      {c.kind === "non_functional" && <span className={`${chip} bg-violet-50 text-violet-700`}>non-functional</span>}
      {c.design_ref && <span className="text-slate-400">design: {c.design_ref}</span>}
    </li>
  );
}
