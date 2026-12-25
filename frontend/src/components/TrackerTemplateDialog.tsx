import { useRef, type RefObject } from "react";

import type { TemplatePreview, TemplateStatuses, TrackerTemplate } from "../api/types";
import { refusalText } from "../lib/execution";
import { NO_STATUS, stageChoice, stageNote, templateLabel, withStageChoice } from "../lib/policy";
import { useDialogFocus } from "../lib/useDialogFocus";

/**
 * A stage-policy template on a mirrored project (USER_FLOWS §AE9): each of the template's stages
 * with the tracker's status that stands for it. The server matches and says what each choice
 * means; every pick asks it again, so what is shown is what applying saves.
 */
export function TrackerTemplateDialog({
  preview,
  tracker,
  picked,
  checking,
  applying,
  error,
  claimantsNotes,
  returnTo,
  onPick,
  onCancel,
  onApply,
}: {
  preview: TemplatePreview;
  tracker: TrackerTemplate;
  picked: TemplateStatuses;
  /** a pick is being checked: more may be made, but nothing is applied until it is */
  checking: boolean;
  applying: boolean;
  error: Error | null;
  claimantsNotes: string[];
  /** what gets the focus back when the dialog closes */
  returnTo?: RefObject<HTMLElement | null>;
  onPick: (picked: TemplateStatuses) => void;
  onCancel: () => void;
  onApply: () => void;
}) {
  const name = templateLabel(preview.template);
  const busy = checking || applying;
  const dialogRef = useRef<HTMLDivElement>(null);
  // What was sent to be saved cannot be taken back by closing the dialog.
  const close = () => {
    if (!applying) onCancel();
  };
  useDialogFocus(dialogRef, close, { returnTo });
  const stageProblem = (slot: string) => tracker.problems.find((p) => p.slot === slot)?.message;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-4">
      <div
        ref={dialogRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-label={`Apply the template: ${name}`}
        className="max-h-[85vh] w-full max-w-2xl overflow-y-auto rounded-lg bg-white p-5 shadow-xl focus:outline-none"
      >
        <h2 className="text-lg font-semibold">The template: {name}</h2>
        <p className="mt-1 text-sm text-slate-500">
          Sets who works each {tracker.tracker} status and what it checks. {tracker.tracker}’s
          statuses and tickets do not change.
        </p>
        {claimantsNotes.map((note) => (
          <p key={note} className="mt-1 text-sm text-amber-800">
            {note}
          </p>
        ))}
        <ul className="mt-3 space-y-2 text-sm">
          {tracker.stages.map((stage) => {
            const problem = stageProblem(stage.slot);
            const id = `stage-${stage.slot}`;
            return (
              <li key={stage.slot} className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                <label htmlFor={id} className="w-24 shrink-0 font-medium">
                  {stage.name}
                </label>
                <select
                  id={id}
                  value={stageChoice(stage, picked)}
                  aria-disabled={applying}
                  aria-invalid={problem ? true : undefined}
                  aria-describedby={problem ? `${id}-problem` : undefined}
                  onChange={(e) => {
                    if (!applying) onPick(withStageChoice(picked, stage.slot, e.target.value));
                  }}
                  className={`rounded border px-2 py-1 ${problem ? "border-red-400" : "border-slate-300"}`}
                >
                  <option value="" disabled>
                    Choose a status…
                  </option>
                  {preview.current_columns.map((status) => (
                    <option key={status} value={status}>
                      {status}
                    </option>
                  ))}
                  {!stage.required && <option value={NO_STATUS}>No status</option>}
                </select>
                <span className="text-xs text-slate-500">{stageNote(stage, picked)}</span>
                {problem && (
                  <span id={`${id}-problem`} className="w-full pl-26 text-xs text-red-700">
                    {problem}
                  </span>
                )}
              </li>
            );
          })}
        </ul>
        {tracker.notes.length > 0 && (
          <ul className="mt-3 list-disc rounded border border-amber-200 bg-amber-50 p-2 pl-6 text-sm text-amber-900">
            {tracker.notes.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        )}
        {tracker.replaces.length > 0 && (
          <p className="mt-2 text-sm text-slate-600">
            Replaces the rules on: {tracker.replaces.join(", ")}.
          </p>
        )}
        {tracker.keeps.length > 0 && (
          <p className="mt-1 text-sm text-slate-600">
            Keeps the rules on: {tracker.keeps.join(", ")}.
          </p>
        )}
        {(tracker.removes ?? []).length > 0 && (
          <p className="mt-1 text-sm text-slate-600">
            Removes the rules on {tracker.removes?.join(", ")}: {tracker.tracker} no longer has{" "}
            {tracker.removes?.length === 1 ? "that status" : "those statuses"}.
          </p>
        )}
        {error && (
          <p role="alert" className="mt-2 text-sm text-red-700">
            {refusalText(error)}
          </p>
        )}
        <div className="mt-4 flex justify-end gap-2">
          <button
            type="button"
            onClick={close}
            aria-disabled={applying}
            className="rounded px-3 py-1.5 text-sm text-slate-600 hover:bg-slate-100 aria-disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            type="button"
            // aria-disabled while busy keeps the focus here; `disabled` would drop it
            onClick={() => {
              if (!busy) onApply();
            }}
            disabled={tracker.problems.length > 0}
            aria-disabled={busy}
            className="rounded bg-canopy-500 px-3 py-1.5 text-sm font-medium text-white hover:bg-canopy-700 disabled:opacity-50 aria-disabled:opacity-50"
          >
            {applying ? "Applying…" : checking ? "Checking…" : "Apply the template"}
          </button>
        </div>
      </div>
    </div>
  );
}
