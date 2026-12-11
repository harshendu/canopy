import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { Engineer, FeatureCockpit, FeatureFields, FeatureSize, Outcome, Task } from "../../api/types";
import { SIZES, draftChanges, lifecycleRefusal, toDraft, type IdeaDraft } from "../../lib/lifecycle";

const input = "mt-0.5 w-full rounded border border-slate-300 px-2 py-1 text-sm";

/**
 * The idea and what it serves (USER_FLOWS §FL2): the problem, for whom, why now, the size, the
 * owner, the outcome (or "serves no outcome", said on purpose) and the epic its stories sit
 * under. Its owner and the project's planners edit it; never its stage or state.
 */
export default function FeatureIdea({ feature }: { feature: FeatureCockpit }) {
  const qc = useQueryClient();
  const [draft, setDraft] = useState<IdeaDraft | null>(null);
  const editing = draft !== null;
  const engineers = useQuery({
    queryKey: ["engineers"],
    queryFn: () => api.get<Engineer[]>("/team/engineers"),
    enabled: editing,
  });
  const outcomes = useQuery({
    queryKey: ["feature-outcomes", feature.project_id, feature.initiative_id],
    queryFn: async () => {
      const own = await api.get<Outcome[]>(`/outcomes?scope_level=project&scope_id=${feature.project_id}`);
      if (feature.initiative_id == null) return own;
      const wide = await api.get<Outcome[]>(`/outcomes?scope_level=initiative&scope_id=${feature.initiative_id}`);
      return [...own, ...wide];
    },
    enabled: editing,
  });
  const phases = useQuery({
    queryKey: ["tasks", feature.project_id],
    queryFn: () => api.get<Task[]>(`/tasks?project_id=${feature.project_id}`),
    enabled: editing,
  });
  const save = useMutation({
    mutationFn: (body: FeatureFields) => api.patch<FeatureCockpit>(`/lifecycle/features/${feature.id}`, body),
    onSuccess: () => {
      setDraft(null);
      void qc.invalidateQueries({ queryKey: ["feature"] });
      void qc.invalidateQueries({ queryKey: ["features"] });
    },
  });

  if (!draft) {
    return (
      <section aria-label="The idea" className="space-y-1.5 text-sm">
        <div className="flex items-center justify-between">
          <h2 className="font-semibold text-slate-700">The idea</h2>
          {feature.can.edit && (
            <button
              type="button"
              onClick={() => setDraft(toDraft(feature))}
              className="text-xs font-medium text-sky-700 hover:underline"
            >
              Edit
            </button>
          )}
        </div>
        <Field label="The problem" value={feature.idea} />
        <Field label="For whom" value={feature.for_whom} />
        <Field label="Why now" value={feature.why_now} />
        <Field
          label="Outcome"
          value={
            feature.outcome
              ? `${feature.outcome.statement} (${feature.outcome.status.replace(/_/g, " ")})`
              : feature.no_outcome
                ? "serves no outcome, said on purpose"
                : null
          }
        />
        <Field
          label="Epic"
          value={feature.epic ? `${feature.epic.key ? `${feature.epic.key} ` : ""}${feature.epic.name}` : null}
        />
        {(feature.source_label || feature.source_url) && (
          <div className="text-xs text-slate-400">
            Came from {feature.source_kind ?? "a source"}:{" "}
            {feature.source_url ? (
              <a href={feature.source_url} target="_blank" rel="noreferrer" className="text-canopy-700 hover:underline">
                {feature.source_label ?? feature.source_url}
              </a>
            ) : (
              feature.source_label
            )}
          </div>
        )}
      </section>
    );
  }

  const set = (patch: Partial<IdeaDraft>) => setDraft({ ...draft, ...patch });
  const summaries = (phases.data ?? []).filter((t) => t.type === "summary");
  return (
    <form
      aria-label="Edit the idea"
      className="space-y-2 rounded border border-slate-200 bg-slate-50 p-3"
      onSubmit={(e) => {
        e.preventDefault();
        const body = draftChanges(feature, draft);
        if (Object.keys(body).length === 0) setDraft(null);
        else save.mutate(body);
      }}
    >
      <label className="block text-xs text-slate-500">
        Title
        <input value={draft.title} onChange={(e) => set({ title: e.target.value })} required maxLength={200} className={input} />
      </label>
      <label className="block text-xs text-slate-500">
        The problem
        <textarea value={draft.idea} onChange={(e) => set({ idea: e.target.value })} rows={3} className={input} />
      </label>
      <div className="grid grid-cols-2 gap-2">
        <label className="block text-xs text-slate-500">
          For whom
          <input value={draft.for_whom} onChange={(e) => set({ for_whom: e.target.value })} className={input} />
        </label>
        <label className="block text-xs text-slate-500">
          Why now
          <input value={draft.why_now} onChange={(e) => set({ why_now: e.target.value })} className={input} />
        </label>
        <label className="block text-xs text-slate-500">
          Size
          <select value={draft.size} onChange={(e) => set({ size: e.target.value as FeatureSize | "" })} className={input}>
            <option value="">— not sized —</option>
            {SIZES.map((s) => (
              <option key={s} value={s}>
                {s.toUpperCase()}
              </option>
            ))}
          </select>
        </label>
        <label className="block text-xs text-slate-500">
          Owner
          <select value={draft.owner} onChange={(e) => set({ owner: e.target.value })} className={input}>
            <option value="">— no owner —</option>
            {(engineers.data ?? []).map((e) => (
              <option key={e.id} value={e.id}>
                {e.name}
              </option>
            ))}
          </select>
        </label>
        <label className="block text-xs text-slate-500">
          Outcome it serves
          <select
            value={draft.outcome}
            onChange={(e) => set({ outcome: e.target.value, no_outcome: e.target.value ? false : draft.no_outcome })}
            className={input}
          >
            <option value="">— none linked —</option>
            {(outcomes.data ?? []).map((o) => (
              <option key={o.id} value={o.id}>
                {o.statement}
              </option>
            ))}
          </select>
        </label>
        <label className="block text-xs text-slate-500">
          Epic
          <select value={draft.epic} onChange={(e) => set({ epic: e.target.value })} className={input}>
            <option value="">— none —</option>
            {summaries.map((t) => (
              <option key={t.id} value={t.id}>
                {t.key ? `${t.key} ` : ""}
                {t.name}
              </option>
            ))}
          </select>
        </label>
      </div>
      <label className="flex items-center gap-2 text-sm text-slate-700">
        <input
          type="checkbox"
          checked={draft.no_outcome}
          disabled={draft.outcome !== ""}
          onChange={(e) => set({ no_outcome: e.target.checked })}
        />
        It serves no outcome (said on purpose)
      </label>
      <div className="flex items-center gap-2">
        <button
          type="submit"
          disabled={save.isPending || !draft.title.trim()}
          className="rounded bg-slate-900 px-3 py-1 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50"
        >
          {save.isPending ? "Saving…" : "Save"}
        </button>
        <button type="button" onClick={() => setDraft(null)} className="text-sm text-slate-500 hover:text-slate-800">
          Cancel
        </button>
      </div>
      {save.isError && (
        <p role="alert" className="text-xs text-red-700">
          {lifecycleRefusal(save.error).message}
        </p>
      )}
    </form>
  );
}

function Field({ label, value }: { label: string; value: string | null }) {
  return (
    <div className="grid grid-cols-[7rem_1fr] gap-2">
      <span className="text-xs text-slate-400">{label}</span>
      <span className={value ? "whitespace-pre-line text-slate-700" : "text-slate-400"}>{value ?? "—"}</span>
    </div>
  );
}
