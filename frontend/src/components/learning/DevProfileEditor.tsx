import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import type {
  DevProfileRead,
  DevProfileWrite,
  EffectiveProfileRead,
  FeatureProfile,
} from "../../api/types";
import {
  LEVELS,
  effectiveRows,
  formToWrite,
  ownRows,
  raisedText,
  refusalDetail,
  toForm,
  violationText,
  type ProfileForm,
  type ProfileRow,
} from "../../lib/devProfile";

/**
 * A development profile (docs/LEARNING_SUITE.md §3), shown only while the learning suite is
 * connected. A task shows its effective profile — each value with the level it came from, the
 * floor, and anything below it — and edits its own layer; a feature shows its effective profile
 * as its cockpit reads it (the feature over the project) and edits its own layer; a project
 * shows and edits its own. Who may edit is the server's rule (§3.3): a project's planners; a
 * task's planners, or its assignee above the floor; a feature's planners, or its owner above
 * the floor. The floor (`minimum`, `required`) is a planner's.
 */
export default function DevProfileEditor({
  scope,
  scopeId,
  mayEdit,
  mayEditFloor,
  featureProfile,
}: {
  scope: "project" | "task" | "feature";
  scopeId: number;
  mayEdit: boolean;
  mayEditFloor: boolean;
  /** A feature's effective profile, from its cockpit. */
  featureProfile?: FeatureProfile | null;
}) {
  const qc = useQueryClient();
  const base =
    scope === "task"
      ? `/tasks/${scopeId}/dev-profile`
      : scope === "feature"
        ? `/lifecycle/features/${scopeId}/dev-profile`
        : `/projects/${scopeId}/dev-profile`;
  const own = useQuery({
    queryKey: ["dev-profile", scope, scopeId],
    queryFn: () => api.get<DevProfileRead>(base),
  });
  const effective = useQuery({
    queryKey: ["dev-profile-effective", scopeId],
    queryFn: () => api.get<EffectiveProfileRead>(`${base}/effective`),
    enabled: scope === "task",
  });
  const [form, setForm] = useState<ProfileForm | null>(null);
  const [problems, setProblems] = useState<string[]>([]);

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["dev-profile"] });
    qc.invalidateQueries({ queryKey: ["dev-profile-effective"] });
    if (scope === "feature") qc.invalidateQueries({ queryKey: ["feature"] });
  };
  const save = useMutation({
    mutationFn: (body: DevProfileWrite) => api.put<DevProfileRead>(base, body),
    onSuccess: () => {
      setForm(null);
      refresh();
    },
  });
  const remove = useMutation({
    mutationFn: () => api.del(base),
    onSuccess: () => {
      setForm(null);
      refresh();
    },
  });

  if (own.isLoading) return null;
  if (own.isError) {
    return <p className="text-xs text-slate-400">{refusalDetail(own.error).message}</p>;
  }
  const stored = own.data?.profile ?? {};
  // A feature's effective profile comes with its cockpit: the levels are named without keys.
  const read: EffectiveProfileRead | undefined =
    effective.data ??
    (featureProfile
      ? {
          task: "",
          effective: featureProfile.effective,
          from: featureProfile.from,
          violations: featureProfile.violations,
          raised: [],
          layers: [],
          unknown: [],
          names_checked: own.data?.names_checked ?? true,
        }
      : undefined);
  const rows: ProfileRow[] = read ? effectiveRows(read) : ownRows(stored);
  const unknown = read?.unknown ?? own.data?.unknown ?? [];
  const failure = save.isError ? refusalDetail(save.error) : remove.isError ? refusalDetail(remove.error) : null;

  const submit = () => {
    if (!form) return;
    const result = formToWrite(form, stored, { floor: mayEditFloor });
    setProblems(result.problems);
    if (result.problems.length) return;
    if (Object.keys(result.body).length === 0) {
      setForm(null);
      return;
    }
    save.mutate(result.body);
  };
  const field = (key: keyof ProfileForm, label: string, placeholder: string, disabled = false) => (
    <label className="block text-xs text-slate-500">
      {label}
      <input
        value={form?.[key] ?? ""}
        onChange={(e) => form && setForm({ ...form, [key]: e.target.value })}
        placeholder={placeholder}
        disabled={disabled}
        className="mt-0.5 w-full rounded border border-slate-300 px-2 py-1 text-sm disabled:bg-slate-50 disabled:text-slate-400"
      />
    </label>
  );

  return (
    <section aria-label="Development profile">
      <div className="mb-2 flex items-center justify-between">
        <h3 className="text-sm font-semibold text-slate-700">Development profile</h3>
        {mayEdit && !form && (
          <button
            type="button"
            onClick={() => {
              setProblems([]);
              setForm(toForm(stored));
            }}
            className="text-xs font-medium text-sky-700 hover:underline"
          >
            Edit {scope === "task" ? "this task's" : scope === "feature" ? "this feature's" : "the project's"}
          </button>
        )}
      </div>
      <p className="mb-2 text-xs text-slate-400">
        Which of the learning suite's kits review this {scope}'s work, how hard, and the floor
        below which no one goes without a recorded reason.
        {own.data && !own.data.names_checked && " Names are checked once the suite's first session connects."}
      </p>

      {rows.length === 0 ? (
        <p className="text-xs text-slate-400">Nothing set: the suite's defaults apply (medium, every kit).</p>
      ) : (
        <dl className="grid grid-cols-[8rem_1fr] gap-x-3 gap-y-1 text-sm">
          {rows.map((row) => (
            <div key={row.label} className="contents">
              <dt className={`text-xs ${row.floor ? "font-medium text-slate-600" : "text-slate-400"}`}>
                {row.label}
              </dt>
              <dd className="text-slate-700">
                {row.value}
                {row.from && <span className="ml-1 text-xs text-slate-400">({row.from})</span>}
              </dd>
            </div>
          ))}
        </dl>
      )}

      {unknown.length > 0 && (
        <p className="mt-2 rounded bg-amber-50 px-2 py-1 text-xs text-amber-800">
          The suite's last vocabulary lacks: {unknown.join(", ")}. A planner fixes the profile.
        </p>
      )}
      {read && read.violations.length > 0 && (
        <ul className="mt-2 space-y-0.5 rounded bg-red-50 px-2 py-1 text-xs text-red-700">
          {read.violations.map((v, i) => (
            <li key={i}>{violationText(v, read)}</li>
          ))}
        </ul>
      )}
      {read && read.raised.length > 0 && (
        <ul className="mt-2 space-y-0.5 text-xs text-slate-500">
          {read.raised.map((r, i) => (
            <li key={i}>{raisedText(r, read)}</li>
          ))}
        </ul>
      )}

      {form && (
        <form
          className="mt-3 space-y-2 rounded border border-slate-200 bg-slate-50 p-3"
          onSubmit={(e) => {
            e.preventDefault();
            submit();
          }}
        >
          <label className="block text-xs text-slate-500">
            Effort
            <select
              value={form.effort}
              onChange={(e) => setForm({ ...form, effort: e.target.value })}
              className="mt-0.5 w-full rounded border border-slate-300 px-2 py-1 text-sm"
            >
              <option value="">— the next level's —</option>
              {LEVELS.map((level) => (
                <option key={level} value={level}>
                  {level}
                </option>
              ))}
            </select>
          </label>
          {field("stages", "Effort by stage", "review=heavy, verify=heavy")}
          {field("kits", "Kits allowed (empty: every kit)", "pythonic, frontend")}
          {field("lead", "Lead kit", "pythonic")}
          {field("skip", "Leave out", "source:slack, frontend.performance")}
          {field("verify_on", "Verify runs on", "local, machine:workstation, url")}
          {field("minimum", "Floor", mayEditFloor ? "medium, or review=heavy" : "set by a planner", !mayEditFloor)}
          {field("required", "Never skipped", mayEditFloor ? "security" : "set by a planner", !mayEditFloor)}
          {field("note", "Why", "in a line")}
          {problems.length > 0 && (
            <ul className="text-xs text-red-700">
              {problems.map((p) => (
                <li key={p}>{p}</li>
              ))}
            </ul>
          )}
          <div className="flex items-center gap-2 pt-1">
            <button
              type="submit"
              disabled={save.isPending}
              className="rounded bg-slate-900 px-3 py-1 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50"
            >
              {save.isPending ? "Saving…" : "Save"}
            </button>
            <button
              type="button"
              onClick={() => setForm(null)}
              className="text-sm text-slate-500 hover:text-slate-800"
            >
              Cancel
            </button>
            {Object.keys(stored).length > 0 && (
              <button
                type="button"
                onClick={() => {
                  if (window.confirm(`Remove this ${scope}'s profile? The next level's applies.`)) remove.mutate();
                }}
                className="ml-auto text-xs text-slate-400 hover:text-red-600"
              >
                Remove
              </button>
            )}
          </div>
        </form>
      )}
      {failure && (
        <div role="alert" className="mt-2 text-xs text-red-700">
          <p>{failure.message}</p>
          {failure.violations.map((v, i) => (
            <p key={`v${i}`}>{violationText(v, read)}</p>
          ))}
          {failure.problems.map((p, i) => (
            <p key={`p${i}`}>
              {p.field}: {String(p.value ?? "")} — {p.problem}
            </p>
          ))}
        </div>
      )}
    </section>
  );
}
