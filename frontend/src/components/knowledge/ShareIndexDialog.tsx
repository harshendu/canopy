import { useEffect, useId, useRef } from "react";

import type { KnowledgeIndex } from "../../api/types";
import { entryCount, groupByKind, indexLabel, linkHost, targetText, wrapFocus } from "../../lib/knowledge";

/**
 * Asks before an index is shared (USER_FLOWS §LS5b): every entry that would be published, with
 * the host each link goes to, and what sharing covers. What is confirmed is the list shown here.
 */
export default function ShareIndexDialog({
  index,
  pending,
  error,
  onCancel,
  onConfirm,
}: {
  index: KnowledgeIndex;
  pending: boolean;
  error: string | null;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const titleId = useId();
  const dialogRef = useRef<HTMLDivElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const label = indexLabel(index);
  const count = entryCount(index.titles.length);
  const nothing = index.titles.length === 0 || !index.digest;

  // Start on Cancel, and hand focus back to what opened the dialog.
  useEffect(() => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    cancelRef.current?.focus();
    return () => opener?.focus();
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        // a share already sent cannot be taken back by closing the dialog
        if (!pending) onCancel();
        return;
      }
      if (e.key !== "Tab" || !dialogRef.current) return;
      const items = [...dialogRef.current.querySelectorAll<HTMLElement>('button:not([disabled]), [tabindex="0"]')];
      const to = wrapFocus(items.length, items.indexOf(document.activeElement as HTMLElement), e.shiftKey);
      if (to === null) return;
      e.preventDefault();
      items[to].focus();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onCancel, pending]);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-4">
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className="max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-lg bg-white p-5 text-sm shadow-xl"
      >
        <h2 id={titleId} className="text-lg font-semibold">
          Share {count} with everyone who uses canopy?
        </h2>
        <p className="mt-1 text-slate-500">From {label}. They appear on this project.</p>

        <div
          role="region"
          aria-label="Entries to share"
          tabIndex={0}
          className="mt-3 max-h-[35vh] overflow-y-auto rounded border border-slate-200 p-2"
        >
          {groupByKind(index.titles).map((g) => (
            <section key={g.kind} className="mb-2 last:mb-0">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">{g.label}</h3>
              <ul>
                {g.entries.map((t) => {
                  const host = linkHost(t.home_url);
                  return (
                    <li key={t.ref} className="break-words py-0.5">
                      <span className="text-slate-800">{t.title}</span>
                      {(t.state === "proposed" || t.state === "stale") && (
                        <span className="text-xs text-amber-800"> ({t.state})</span>
                      )}
                      {host && <span className="text-xs text-slate-500"> · {host}</span>}
                      {t.targets.length > 0 && (
                        <span className="text-xs text-slate-500"> · runs: {t.targets.map(targetText).join(" · ")}</span>
                      )}
                    </li>
                  );
                })}
              </ul>
            </section>
          ))}
        </div>

        <ul className="mt-3 list-disc space-y-1 pl-5 text-slate-600">
          <li>What your sessions push for {label} later is shared too, until sharing stops.</li>
          <li>
            Sharing here does not give anyone access to your knowledge sheet. To let teammates open the links, share
            the sheet with them in Google Drive.
          </li>
          <li>To leave one out, retire it in your knowledge sheet, let your session push again, then share.</li>
          <li>Retired entries stay yours.</li>
          <li>You, a planner of this project or an admin can stop sharing at any time.</li>
        </ul>

        {error && (
          <p role="alert" className="mt-3 rounded border border-amber-200 bg-amber-50 p-2 text-amber-900">
            {error}
          </p>
        )}

        <div className="mt-4 flex justify-end gap-2">
          <button
            ref={cancelRef}
            type="button"
            onClick={() => {
              if (!pending) onCancel();
            }}
            aria-disabled={pending}
            className="rounded border border-slate-300 bg-white px-3 py-1.5 font-medium text-slate-700 hover:bg-slate-50 aria-disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            type="button"
            // aria-disabled while in flight keeps the focus here; `disabled` would drop it
            onClick={() => {
              if (!pending) onConfirm();
            }}
            disabled={nothing}
            aria-disabled={pending}
            className="rounded bg-canopy-700 px-3 py-1.5 font-medium text-white hover:bg-canopy-500 disabled:opacity-50 aria-disabled:opacity-50"
          >
            Share {count}
          </button>
        </div>
      </div>
    </div>
  );
}
