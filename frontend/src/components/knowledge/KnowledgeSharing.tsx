import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError, api } from "../../api/client";
import type { KnowledgeIndex, KnowledgeIndexList } from "../../api/types";
import { refusalText } from "../../lib/execution";
import {
  actionFor,
  afterRefusal,
  listedIndexes,
  shareBody,
  shareRefusalText,
  sharedNotice,
  sharingRow,
  stoppedNotice,
  noticeText,
  type ShareNotice,
} from "../../lib/knowledge";
import ShareIndexDialog from "./ShareIndexDialog";

const indexesKey = (projectId: number) => ["knowledge", projectId, "indexes"];

/** The viewer's own indexes on the project and every shared one, as the Sharing section lists them. */
export function useKnowledgeIndexes(projectId: number) {
  return useQuery({
    queryKey: indexesKey(projectId),
    queryFn: () => api.get<KnowledgeIndexList>(`/knowledge/indexes?project_id=${projectId}`),
  });
}

/** A project cannot share a library (Global) entry, whether or not there is a Sharing section. */
function LibraryNote() {
  return (
    <p className="mt-1 text-xs text-slate-500">
      Your library (Global) entries stay yours: canopy keeps one per person, across repositories, so a project cannot
      share it.
    </p>
  );
}

/**
 * The Knowledge tab's "Sharing" (USER_FLOWS §LS5b): the viewer's own indexes on the project and
 * every one somebody shares, one row each. An owner shares their own; who may stop a share is
 * canopy's answer (`can_stop`). A person's act: there is no tool for it.
 */
export default function KnowledgeSharing({
  projectId,
  hasPersonalGlobal,
}: {
  projectId: number;
  hasPersonalGlobal: boolean;
}) {
  const qc = useQueryClient();
  const key = indexesKey(projectId);
  const list = useKnowledgeIndexes(projectId);
  // The index as it was listed when the dialog opened: what is shared is what was read. A
  // background refresh leaves it, and a changed set is refused (`index_changed`), then re-read.
  const [dialog, setDialog] = useState<{ index: KnowledgeIndex; error: string | null } | null>(null);
  const [notice, setNotice] = useState<ShareNotice | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  /** Every screen that shows who shares an entry. */
  const refresh = () =>
    Promise.all(
      ["knowledge", "component-knowledge", "feature-trace"].map((k) => qc.invalidateQueries({ queryKey: [k] })),
    );

  const share = useMutation({
    mutationFn: (index: KnowledgeIndex) =>
      api.post<KnowledgeIndex>("/knowledge/shares", shareBody(projectId, index)),
    onSuccess: (row, sent) => {
      qc.setQueryData<KnowledgeIndexList>(key, (old) =>
        old ? { indexes: old.indexes.map((i) => (i.index_key === row.index_key ? row : i)) } : old,
      );
      setDialog(null);
      const text = sharedNotice(sent);
      setNotice(text ? { key: sent.index_key, shared: true, text } : null);
      return refresh();
    },
    onError: async (error, sent) => {
      let message = shareRefusalText(error);
      if (error instanceof ApiError && error.status === 409) {
        const fresh = await list.refetch();
        if (fresh.isError) message = refusalText(fresh.error);
        else {
          const then = afterRefusal(sent.index_key, fresh.data?.indexes ?? [], message);
          setDialog(then.dialog);
          setProblem(then.problem);
          return;
        }
      }
      setDialog((open) => open && { ...open, error: message });
    },
  });

  const stop = useMutation({
    mutationFn: (shareId: number) => api.del(`/knowledge/shares/${shareId}`),
    onError: (error) => setProblem(refusalText(error)),
    onSettled: () => refresh(),
  });

  const act = (index: KnowledgeIndex) => {
    setNotice(null);
    setProblem(null);
    const action = actionFor(index, (question) => !stop.isPending && window.confirm(question));
    if (action === "dialog") {
      share.reset();
      setDialog({ index, error: null });
    } else if (action) {
      stop.mutate(action.stop, {
        onSuccess: () => {
          const text = stoppedNotice(index);
          setNotice(text ? { key: index.index_key, shared: false, text } : null);
        },
      });
    }
  };

  if (list.isError && !list.data) {
    return (
      <div>
        <p className="text-sm text-red-700">Couldn't load the sharing list: {refusalText(list.error)}</p>
        {hasPersonalGlobal && <LibraryNote />}
      </div>
    );
  }
  const rows = listedIndexes(list.data?.indexes);

  return (
    <SharingSection
      rows={rows}
      hasPersonalGlobal={hasPersonalGlobal}
      notice={noticeText(notice, list.data?.indexes ?? [])}
      problem={problem}
      onAct={act}
    >
      {dialog && (
        <ShareIndexDialog
          index={dialog.index}
          pending={share.isPending}
          error={dialog.error}
          onCancel={() => setDialog(null)}
          onConfirm={() => {
            setDialog({ ...dialog, error: null });
            share.mutate(dialog.index);
          }}
        />
      )}
    </SharingSection>
  );
}

/**
 * The section as it shows: a row per index, then what a share or a stop said, then the open
 * dialog (`children`). The list can empty under an open dialog or a refusal (the last entry
 * retired), or by stopping another's share, and what was said stays; with nothing to show there
 * is no section, only the note about the viewer's library entries.
 */
export function SharingSection({
  rows,
  hasPersonalGlobal,
  notice,
  problem,
  onAct,
  children,
}: {
  rows: KnowledgeIndex[];
  hasPersonalGlobal: boolean;
  notice: string;
  problem: string | null;
  onAct: (index: KnowledgeIndex) => void;
  children?: ReactNode;
}) {
  const headingId = useId();
  const problemRef = useRef<HTMLParagraphElement>(null);
  const noticeRef = useRef<HTMLParagraphElement>(null);
  const open = Boolean(children);

  // a refusal that took its row, and so the button that opened the dialog, leaves the focus nowhere
  useEffect(() => {
    if (problem && !open && document.activeElement === document.body) problemRef.current?.focus();
  }, [problem, open]);

  // stopping another's share takes its row and button, and the focus with them
  useEffect(() => {
    if (notice && !open && document.activeElement === document.body) noticeRef.current?.focus();
  }, [notice, rows.length, open]);

  const note = hasPersonalGlobal ? <LibraryNote /> : null;
  if (rows.length === 0 && !notice && !problem && !open) return note;

  return (
    <section aria-labelledby={headingId} className="rounded-lg border border-slate-200 bg-white p-3">
      <h3 id={headingId} className="text-sm font-semibold text-slate-700">
        Sharing
      </h3>
      {rows.length > 0 && (
        <ul className="mt-1 divide-y divide-slate-100 text-sm">
          {rows.map((index) => {
            const row = sharingRow(index);
            const textId = `${headingId}-${index.index_key}`;
            return (
              <li key={index.index_key} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <p id={textId} className="max-w-3xl break-words text-slate-700">
                  {row.text}
                </p>
                {row.button && (
                  <button
                    type="button"
                    onClick={() => onAct(index)}
                    aria-describedby={textId}
                    className="rounded border border-slate-300 px-3 py-1 font-medium text-slate-700 hover:bg-slate-50"
                  >
                    {row.button}
                  </button>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {note}
      <p ref={noticeRef} tabIndex={-1} role="status" className="mt-1 text-sm text-emerald-700">
        {notice}
      </p>
      {problem && (
        <p ref={problemRef} tabIndex={-1} role="alert" className="text-sm text-red-700">
          {problem}
        </p>
      )}
      {children}
    </section>
  );
}
