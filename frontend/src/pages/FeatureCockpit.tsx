import { useState } from "react";
import { useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { api } from "../api/client";
import type { FeatureCockpit as Cockpit, LifecycleStage, StageView } from "../api/types";
import LinkedDocs from "../components/LinkedDocs";
import { PageHeader } from "../components/PageHeader";
import DevProfileEditor from "../components/learning/DevProfileEditor";
import FeatureHistory from "../components/lifecycle/FeatureHistory";
import FeatureIdea from "../components/lifecycle/FeatureIdea";
import FeatureMoves from "../components/lifecycle/FeatureMoves";
import FeatureTraceability from "../components/lifecycle/FeatureTraceability";
import FeatureWork from "../components/lifecycle/FeatureWork";
import RunRecipesLine from "../components/knowledge/RunRecipesLine";
import {
  CLASS_WORD,
  STAGE_LABEL,
  STATE_LABEL,
  TONE_CLASS,
  TONE_MARK,
  TONE_WORD,
  checkTone,
  daysText,
  hoursText,
  lifecycleRefusal,
  storiesText,
} from "../lib/lifecycle";
import { featureOn, useFeatures } from "../lib/useFeatures";

const STATE_TONE: Record<Cockpit["state"], string> = {
  active: "bg-canopy-50 text-canopy-700",
  paused: "bg-slate-200 text-slate-600",
  closed: "bg-slate-100 text-slate-500",
  abandoned: "bg-slate-100 text-slate-400 line-through",
};

/**
 * The feature cockpit (docs/LEARNING_SUITE.md §4.8, USER_FLOWS §FL2): the stage strip with each
 * stage's exit checks and their evidence, the next step in words a person or a session can act
 * on, the waits on people, the moves, the idea and what it serves, the requirements, design,
 * plan and delivery it rests on, its traceability (each story to its pull requests, reviews,
 * QA reports and criteria), its documents, its development profile (connected) and its
 * history. `/projects/:projectId/features/:featureKey`.
 */
export default function FeatureCockpit() {
  const { featureKey } = useParams();
  const key = featureKey ?? "";
  const features = useFeatures();
  const lifecycleOn = featureOn(features, "planning.lifecycle");
  const [picked, setPicked] = useState<LifecycleStage | null>(null);
  const feature = useQuery({
    queryKey: ["feature", key],
    queryFn: () => api.get<Cockpit>(`/lifecycle/features/${encodeURIComponent(key)}`),
    enabled: lifecycleOn && key !== "",
  });

  if (!lifecycleOn) {
    return <p className="text-sm text-slate-500">The feature lifecycle is switched off for this workspace.</p>;
  }
  if (feature.isLoading) return <p className="text-sm text-slate-400">Loading the feature…</p>;
  if (feature.isError || !feature.data) {
    return <p className="text-sm text-red-600">{lifecycleRefusal(feature.error).message}</p>;
  }
  const f = feature.data;
  // Planning rights on the feature's own project (never the project in the address).
  const mayPlan = f.can.plan;
  const boardPath = `/projects/${f.project_id}?tab=lifecycle`;
  const shown = picked ?? f.stage;
  const view = f.stages.find((s) => s.stage === shown) ?? f.stages[0];

  return (
    <div className="space-y-5">
      <PageHeader
        breadcrumbs={[
          { label: "Projects", to: "/projects" },
          { label: f.project_name, to: `/projects/${f.project_id}` },
          { label: "Features", to: boardPath },
          { label: f.key },
        ]}
        title={
          <h1 className="text-2xl font-bold">
            <span className="mr-2 font-mono text-lg text-slate-400">{f.key}</span>
            {f.title}
          </h1>
        }
        titleAdornment={
          <>
            <span className={`rounded px-1.5 py-0.5 text-xs ${STATE_TONE[f.state]}`}>{STATE_LABEL[f.state]}</span>
            {f.size && <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs uppercase text-slate-500">{f.size}</span>}
          </>
        }
        subtitle={
          <span className="text-xs">
            In {STAGE_LABEL[f.stage]} for {daysText(f.days_in_stage)} · {f.owner_name ?? "no owner"} ·{" "}
            {storiesText(f.stories)}
          </span>
        }
      />

      <StageStrip feature={f} shown={shown} onPick={setPicked} />

      <div
        className={`rounded-lg border px-4 py-3 text-sm ${
          f.next_step.waiting_on === "person"
            ? "border-amber-200 bg-amber-50 text-amber-900"
            : "border-slate-200 bg-white text-slate-700"
        }`}
      >
        <div className="text-xs font-semibold uppercase tracking-wide opacity-60">Next step</div>
        <div>{f.next_step.text}</div>
        {f.waits.length > 0 && (
          <ul className="mt-1 text-xs">
            {f.waits.map((w) => (
              <li key={w.check}>
                {w.what} — {hoursText(w.hours)}
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          <StageChecks
            view={view}
            feature={f}
            knowledgeOn={f.connected && featureOn(features, "governance.docs")}
          />
          <FeatureMoves feature={f} boardPath={boardPath} />
          <FeatureWork feature={f} mayPlan={mayPlan} />
          <FeatureTraceability featureKey={f.key} />
        </div>
        <div className="space-y-6">
          <FeatureIdea feature={f} />
          <LinkedDocs
            entityType="feature"
            entityId={f.id}
            projectId={f.project_id}
            mayLink={f.can.edit}
            title="Documents"
          />
          {f.connected && (
            <DevProfileEditor
              scope="feature"
              scopeId={f.id}
              mayEdit={f.can.edit}
              mayEditFloor={mayPlan}
              featureProfile={f.profile}
            />
          )}
          <section aria-label="History" className="space-y-2">
            <h2 className="text-sm font-semibold text-slate-700">History</h2>
            <FeatureHistory featureId={f.id} />
          </section>
        </div>
      </div>
    </div>
  );
}

/** The nine stages: the ones behind, the current one, the ones ahead; each opens its checks. */
function StageStrip({
  feature,
  shown,
  onPick,
}: {
  feature: Cockpit;
  shown: LifecycleStage;
  onPick: (stage: LifecycleStage) => void;
}) {
  return (
    <ol className="flex flex-wrap gap-1" aria-label="Stages">
      {feature.stages.map((s) => {
        const tone = s.current
          ? "border-canopy-500 bg-canopy-50 text-canopy-700"
          : s.reached
            ? "border-slate-300 bg-white text-slate-600"
            : "border-dashed border-slate-300 bg-white text-slate-400";
        return (
          <li key={s.stage}>
            <button
              type="button"
              onClick={() => onPick(s.stage)}
              aria-current={s.current ? "step" : undefined}
              aria-pressed={shown === s.stage}
              className={`rounded-md border px-2.5 py-1 text-sm ${tone} ${shown === s.stage ? "ring-2 ring-canopy-500/40" : ""}`}
              title={`${STAGE_LABEL[s.stage]}: effort ${s.effort}`}
            >
              {s.reached && !s.current ? "✓ " : ""}
              {STAGE_LABEL[s.stage]}
              {s.effort !== "medium" && <span className="ml-1 text-[10px] uppercase opacity-60">{s.effort}</span>}
            </button>
          </li>
        );
      })}
    </ol>
  );
}

/** One stage's exit checks: each with what it is, whether it passes, what it rests on, and
 *  what to do about it; and the documents the stage expects. */
function StageChecks({
  view,
  feature,
  knowledgeOn,
}: {
  view: StageView;
  feature: Cockpit;
  /** connected: the verify stage shows the repositories' run recipes (docs/LEARNING_SUITE.md §7) */
  knowledgeOn: boolean;
}) {
  return (
    <section aria-label={`${STAGE_LABEL[view.stage]} checks`} className="space-y-2">
      <h2 className="text-sm font-semibold text-slate-700">
        {STAGE_LABEL[view.stage]}: exit checks{" "}
        <span className="text-xs font-normal text-slate-400">
          at {view.effort} effort{view.current ? "" : view.reached ? " (passed)" : " (ahead)"}
        </span>
      </h2>
      {view.stage === "verify" && feature.verify_on && feature.verify_on.length > 0 && (
        <p className="text-xs text-slate-500">Verify runs on {feature.verify_on.join(", ")}.</p>
      )}
      {view.stage === "verify" && knowledgeOn && <RunRecipesLine projectId={feature.project_id} />}
      <ul className="space-y-1.5">
        {view.checks.map((check) => {
          const tone = checkTone(check);
          return (
            <li key={check.key} className="flex gap-2 text-sm">
              <span
                className={`mt-0.5 inline-flex h-5 w-5 shrink-0 items-center justify-center rounded border text-xs ${TONE_CLASS[tone]}`}
                title={TONE_WORD[tone]}
              >
                {TONE_MARK[tone]}
              </span>
              <div className="min-w-0">
                <div className="text-slate-800">
                  {check.label}{" "}
                  <span className="text-xs text-slate-400">
                    {CLASS_WORD[check.cls]}
                    {check.people_only ? " · only a person waives it" : ""}
                  </span>
                </div>
                {check.detail && <div className="text-xs text-slate-500">{check.detail}</div>}
                {tone !== "pass" && tone !== "skip" && check.todo && (
                  <div className="text-xs text-amber-800">{check.todo}</div>
                )}
                {check.evidence.length > 0 && (
                  <div className="mt-0.5 flex flex-wrap gap-1">
                    {check.evidence.map((e, i) => (
                      <span key={`${e.kind}-${e.id ?? i}`} className="rounded bg-slate-100 px-1 py-0.5 text-[10px] text-slate-500">
                        {e.label}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            </li>
          );
        })}
      </ul>
      {view.kinds_expected.length > 0 && (
        <p className="text-xs text-slate-500">
          Documents here:{" "}
          {view.kinds_expected.map((kind, i) => (
            <span key={kind}>
              {i > 0 && ", "}
              <span className={view.kinds_present.includes(kind) ? "text-emerald-700" : "text-slate-400"}>
                {kind.replace(/_/g, " ")}
                {view.kinds_present.includes(kind) ? " ✓" : ""}
              </span>
            </span>
          ))}
        </p>
      )}
    </section>
  );
}
