import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { CheckRead, FeatureCockpit, FeatureMoveResult, LifecycleStage } from "../../api/types";
import {
  STAGE_LABEL,
  advanceNeeds,
  closeNeeds,
  eventText,
  lifecycleRefusal,
  nextStage,
  stagesAhead,
  stagesBehind,
  waiversFrom,
} from "../../lib/lifecycle";

type Move = "advance" | "reopen" | "pause" | "resume" | "close" | "abandon";

const MOVE_LABEL: Record<Move, string> = {
  advance: "Advance",
  reopen: "Reopen",
  pause: "Pause",
  resume: "Resume",
  close: "Close",
  abandon: "Abandon",
};

const input = "mt-0.5 w-full rounded border border-slate-300 px-2 py-1 text-sm";

/**
 * A feature's moves (USER_FLOWS §FL3): advance past the exit checks (waiving with a reason what
 * may be waived, going on past an approval at medium), reopen to an earlier stage, pause and
 * resume, close from learn, abandon, delete. The buttons follow what canopy says the caller
 * may do (`can`); canopy judges each move and its refusal is shown as it says.
 */
export default function FeatureMoves({
  feature,
  boardPath,
}: {
  feature: FeatureCockpit;
  /** where a deleted feature's page goes */
  boardPath: string;
}) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [open, setOpen] = useState<Move | null>(null);
  const [done, setDone] = useState<FeatureMoveResult | null>(null);
  const can = feature.can;
  const offered: Move[] = (
    [
      can.advance && "advance",
      can.close && "close",
      can.pause && "pause",
      can.resume && "resume",
      can.reopen && "reopen",
      can.abandon && "abandon",
    ] as (Move | false)[]
  ).filter((m): m is Move => m !== false);

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["feature"] });
    void qc.invalidateQueries({ queryKey: ["features"] });
    void qc.invalidateQueries({ queryKey: ["feature-history"] });
  };
  const moved = (result: FeatureMoveResult) => {
    setOpen(null);
    setDone(result);
    refresh();
  };
  const remove = useMutation({
    mutationFn: () => api.del(`/lifecycle/features/${feature.id}`),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["features"] });
      navigate(boardPath);
    },
  });

  if (offered.length === 0 && !can.delete) {
    return (
      <p className="text-xs text-slate-400">
        Its owner and the project's planners move it; you can read it and its history.
      </p>
    );
  }
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        {offered.map((move) => (
          <button
            key={move}
            type="button"
            aria-expanded={open === move}
            onClick={() => {
              setDone(null);
              setOpen(open === move ? null : move);
            }}
            className={`rounded px-3 py-1 text-sm font-medium ${
              move === "advance" || move === "close"
                ? "bg-slate-900 text-white hover:bg-slate-700"
                : "border border-slate-300 text-slate-700 hover:bg-slate-50"
            }`}
          >
            {move === "advance" && nextStage(feature.stage)
              ? `Advance to ${STAGE_LABEL[nextStage(feature.stage) as LifecycleStage]}`
              : MOVE_LABEL[move]}
          </button>
        ))}
        {can.delete && (
          <button
            type="button"
            onClick={() => {
              if (window.confirm(`Delete ${feature.key} and its history? Its specs, plans and decisions stay.`)) {
                remove.mutate();
              }
            }}
            className="ml-auto text-xs text-slate-400 hover:text-red-600"
          >
            Delete
          </button>
        )}
      </div>
      {remove.isError && <p className="text-xs text-red-700">{lifecycleRefusal(remove.error).message}</p>}
      {open === "advance" && <AdvanceForm feature={feature} onMoved={moved} />}
      {open === "reopen" && <ReopenForm feature={feature} onMoved={moved} />}
      {(open === "pause" || open === "resume" || open === "abandon") && (
        <StateForm feature={feature} action={open} onMoved={moved} />
      )}
      {open === "close" && <CloseForm feature={feature} onMoved={moved} />}
      {done && <MoveNotice result={done} />}
    </div>
  );
}

/** What a move did: the move, canopy's moves that followed, and waivers that waived nothing. */
function MoveNotice({ result }: { result: FeatureMoveResult }) {
  return (
    <div role="status" className="rounded bg-canopy-50 px-3 py-2 text-sm text-canopy-700">
      <div>{eventText(result.event)}.</div>
      {result.followed.map((e) => (
        <div key={e.id} className="text-xs">
          Then canopy, following its stories: {eventText(e)}.
        </div>
      ))}
      {result.recorded.length > 0 && (
        <div className="text-xs text-amber-800">
          Recorded without stopping it: {result.recorded.map((c) => c.label).join("; ")}.
        </div>
      )}
      {result.unused_waivers.length > 0 && (
        <div className="text-xs text-slate-500">
          Nothing to waive for {result.unused_waivers.join(", ")}: those checks pass.
        </div>
      )}
    </div>
  );
}

function Refusal({ error }: { error: unknown }) {
  const refusal = lifecycleRefusal(error);
  return (
    <div role="alert" className="rounded bg-red-50 px-2 py-1 text-xs text-red-700">
      <p>{refusal.message}</p>
      {refusal.checks.length > 0 && (
        <ul className="mt-1 list-disc pl-4">
          {refusal.checks.map((c) => (
            <li key={c.key}>
              {c.label}
              {c.todo && <span className="text-red-600"> — {c.todo}</span>}
              {!c.waivable && <span className="text-red-600"> (cannot be waived)</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** A reason box per check a person may waive. */
function ReasonFields({
  checks,
  reasons,
  onChange,
  mayWaive,
}: {
  checks: CheckRead[];
  reasons: Record<string, string>;
  onChange: (key: string, value: string) => void;
  mayWaive: boolean;
}) {
  return (
    <ul className="space-y-1.5">
      {checks.map((c) => (
        <li key={c.key} className="text-sm">
          <div className="text-slate-700">
            {c.label}
            {c.todo && <span className="text-xs text-slate-500"> — {c.todo}</span>}
          </div>
          {mayWaive ? (
            <input
              aria-label={`Why ${c.label.toLowerCase()} is waived`}
              value={reasons[c.key] ?? ""}
              onChange={(e) => onChange(c.key, e.target.value)}
              placeholder="Waive it: why it can go on without this"
              className={input}
            />
          ) : (
            <div className="text-xs text-slate-400">Meet it, or ask a person to waive it.</div>
          )}
        </li>
      ))}
    </ul>
  );
}

function AdvanceForm({
  feature,
  onMoved,
}: {
  feature: FeatureCockpit;
  onMoved: (result: FeatureMoveResult) => void;
}) {
  const [target, setTarget] = useState<LifecycleStage | null>(nextStage(feature.stage));
  const [reasons, setReasons] = useState<Record<string, string>>({});
  const [goOn, setGoOn] = useState(false);
  const [note, setNote] = useState("");
  const needs = advanceNeeds(feature, target);
  const waivable = [...needs.needReason, ...needs.approvals];
  const advance = useMutation({
    mutationFn: () =>
      api.post<FeatureMoveResult>(`/lifecycle/features/${feature.id}/advance`, {
        target,
        waive: waiversFrom(
          reasons,
          waivable.map((c) => c.key),
        ),
        go_on: goOn,
        note: note.trim() || null,
      }),
    onSuccess: onMoved,
  });
  return (
    <form
      className="space-y-2 rounded border border-slate-200 bg-slate-50 p-3"
      onSubmit={(e) => {
        e.preventDefault();
        advance.mutate();
      }}
    >
      <label className="block text-xs text-slate-500">
        To
        <select
          value={target ?? ""}
          onChange={(e) => {
            setTarget(e.target.value as LifecycleStage);
            setReasons({});
          }}
          className={input}
        >
          {stagesAhead(feature.stage).map((s) => (
            <option key={s} value={s}>
              {STAGE_LABEL[s]}
              {s !== nextStage(feature.stage) ? " (skips a stage: each skipped check needs a reason)" : ""}
            </option>
          ))}
        </select>
      </label>
      {needs.mustGive.length > 0 && (
        <div className="rounded bg-red-50 px-2 py-1 text-xs text-red-700">
          <p className="font-medium">Given first, never waived:</p>
          <ul className="list-disc pl-4">
            {needs.mustGive.map((c) => (
              <li key={c.key}>
                {c.label}
                {c.todo && ` — ${c.todo}`}
              </li>
            ))}
          </ul>
        </div>
      )}
      {needs.needReason.length > 0 && (
        <div>
          <p className="text-xs font-medium text-slate-600">These stop it until they are met or waived:</p>
          <ReasonFields
            checks={needs.needReason}
            reasons={reasons}
            onChange={(k, v) => setReasons({ ...reasons, [k]: v })}
            mayWaive={feature.can.waive}
          />
        </div>
      )}
      {needs.approvals.length > 0 && (
        <div className="space-y-1">
          <p className="text-xs font-medium text-slate-600">Waiting on an approval:</p>
          <ul className="list-disc pl-4 text-sm text-slate-700">
            {needs.approvals.map((c) => (
              <li key={c.key}>{c.label}</li>
            ))}
          </ul>
          <label className="flex items-center gap-2 text-sm text-slate-700">
            <input type="checkbox" checked={goOn} onChange={(e) => setGoOn(e.target.checked)} />
            Go on without it (at this effort, recorded in the move)
          </label>
        </div>
      )}
      {needs.recorded.length > 0 && (
        <p className="text-xs text-amber-800">
          Recorded in the move, without stopping it: {needs.recorded.map((c) => c.label).join("; ")}.
        </p>
      )}
      <label className="block text-xs text-slate-500">
        Note (optional)
        <input value={note} onChange={(e) => setNote(e.target.value)} className={input} />
      </label>
      <button
        type="submit"
        disabled={advance.isPending || !target}
        className="rounded bg-slate-900 px-3 py-1 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50"
      >
        {advance.isPending ? "Moving…" : `Advance to ${target ? STAGE_LABEL[target] : "…"}`}
      </button>
      {advance.isError && <Refusal error={advance.error} />}
    </form>
  );
}

function ReopenForm({
  feature,
  onMoved,
}: {
  feature: FeatureCockpit;
  onMoved: (result: FeatureMoveResult) => void;
}) {
  const behind = stagesBehind(feature.stage);
  const [target, setTarget] = useState<LifecycleStage>(behind[behind.length - 1] ?? "idea");
  const [reason, setReason] = useState("");
  const reopen = useMutation({
    mutationFn: () =>
      api.post<FeatureMoveResult>(`/lifecycle/features/${feature.id}/reopen`, {
        target,
        reason: reason.trim(),
      }),
    onSuccess: onMoved,
  });
  return (
    <form
      className="space-y-2 rounded border border-slate-200 bg-slate-50 p-3"
      onSubmit={(e) => {
        e.preventDefault();
        if (reason.trim()) reopen.mutate();
      }}
    >
      <label className="block text-xs text-slate-500">
        Back to
        <select value={target} onChange={(e) => setTarget(e.target.value as LifecycleStage)} className={input}>
          {behind.map((s) => (
            <option key={s} value={s}>
              {STAGE_LABEL[s]}
            </option>
          ))}
        </select>
      </label>
      <label className="block text-xs text-slate-500">
        Why
        <input value={reason} onChange={(e) => setReason(e.target.value)} required className={input} />
      </label>
      <button
        type="submit"
        disabled={reopen.isPending || !reason.trim()}
        className="rounded border border-slate-300 px-3 py-1 text-sm font-medium text-slate-700 hover:bg-white disabled:opacity-50"
      >
        Reopen at {STAGE_LABEL[target]}
      </button>
      {reopen.isError && <Refusal error={reopen.error} />}
    </form>
  );
}

function StateForm({
  feature,
  action,
  onMoved,
}: {
  feature: FeatureCockpit;
  action: "pause" | "resume" | "abandon";
  onMoved: (result: FeatureMoveResult) => void;
}) {
  const [reason, setReason] = useState("");
  const required = action === "abandon";
  const change = useMutation({
    mutationFn: () =>
      api.post<FeatureMoveResult>(`/lifecycle/features/${feature.id}/state`, {
        action,
        reason: reason.trim() || null,
      }),
    onSuccess: onMoved,
  });
  return (
    <form
      className="space-y-2 rounded border border-slate-200 bg-slate-50 p-3"
      onSubmit={(e) => {
        e.preventDefault();
        if (!required || reason.trim()) change.mutate();
      }}
    >
      {action === "abandon" && (
        <p className="text-xs text-slate-500">
          Abandoning is final and a person's: the feature and its history stay, read-only.
        </p>
      )}
      <label className="block text-xs text-slate-500">
        Why{required ? "" : " (optional)"}
        <input value={reason} onChange={(e) => setReason(e.target.value)} required={required} className={input} />
      </label>
      <button
        type="submit"
        disabled={change.isPending || (required && !reason.trim())}
        className="rounded border border-slate-300 px-3 py-1 text-sm font-medium text-slate-700 hover:bg-white disabled:opacity-50"
      >
        {MOVE_LABEL[action]}
      </button>
      {change.isError && <Refusal error={change.error} />}
    </form>
  );
}

function CloseForm({
  feature,
  onMoved,
}: {
  feature: FeatureCockpit;
  onMoved: (result: FeatureMoveResult) => void;
}) {
  const failing = closeNeeds(feature);
  const [reasons, setReasons] = useState<Record<string, string>>({});
  const [reason, setReason] = useState("");
  const close = useMutation({
    mutationFn: () =>
      api.post<FeatureMoveResult>(`/lifecycle/features/${feature.id}/state`, {
        action: "close",
        reason: reason.trim() || null,
        waive: waiversFrom(
          reasons,
          failing.map((c) => c.key),
        ),
      }),
    onSuccess: onMoved,
  });
  return (
    <form
      className="space-y-2 rounded border border-slate-200 bg-slate-50 p-3"
      onSubmit={(e) => {
        e.preventDefault();
        close.mutate();
      }}
    >
      {failing.length > 0 ? (
        <div>
          <p className="text-xs font-medium text-slate-600">Each failing check of learn needs a reason to close:</p>
          <ReasonFields
            checks={failing}
            reasons={reasons}
            onChange={(k, v) => setReasons({ ...reasons, [k]: v })}
            mayWaive={feature.can.waive}
          />
        </div>
      ) : (
        <p className="text-xs text-slate-500">Every check of learn passes.</p>
      )}
      <label className="block text-xs text-slate-500">
        Note (optional)
        <input value={reason} onChange={(e) => setReason(e.target.value)} className={input} />
      </label>
      <button
        type="submit"
        disabled={close.isPending}
        className="rounded bg-slate-900 px-3 py-1 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50"
      >
        Close {feature.key}
      </button>
      {close.isError && <Refusal error={close.error} />}
    </form>
  );
}
