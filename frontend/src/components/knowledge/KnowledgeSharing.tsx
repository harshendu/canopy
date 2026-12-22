import { useId, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError, api } from "../../api/client";
import type { KnowledgeIndex, KnowledgeIndexList } from "../../api/types";
import { refusalText } from "../../lib/execution";
import { sharedNotice, sharingRow, shareRefusalText, stopConfirm } from "../../lib/knowledge";
import ShareIndexDialog from "./ShareIndexDialog";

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
  const headingId = useId();
  const key = ["knowledge", projectId, "indexes"];
  const list = useQuery({
    queryKey: key,
    queryFn: () => api.get<KnowledgeIndexList>(`/knowledge/indexes?project_id=${projectId}`),
  });
  // The index as it was listed when the dialog opened: what is shared is what was read. A
  // background refresh leaves it, and a changed set is refused (`index_changed`), then re-read.
  const [dialog, setDialog] = useState<{ index: KnowledgeIndex; error: string | null } | null>(null);
  const [notice, setNotice] = useState("");
  const [problem, setProblem] = useState<string | null>(null);

  /** Every screen that shows who shares an entry. */
  const refresh = () =>
    Promise.all(
      ["knowledge", "component-knowledge", "feature-trace"].map((k) => qc.invalidateQueries({ queryKey: [k] })),
    );

  const share = useMutation({
    mutationFn: (index: KnowledgeIndex) =>
      api.post<KnowledgeIndex>("/knowledge/shares", {
        project_id: projectId,
        index_key: index.index_key,
        digest: index.digest,
      }),
    onSuccess: (row, sent) => {
      qc.setQueryData<KnowledgeIndexList>(key, (old) =>
        old ? { indexes: old.indexes.map((i) => (i.index_key === row.index_key ? row : i)) } : old,
      );
      setDialog(null);
      setNotice(sharedNotice(sent) ?? "");
      return refresh();
    },
    onError: async (error, sent) => {
      let message = shareRefusalText(error);
      if (error instanceof ApiError && error.status === 409) {
        const fresh = await list.refetch();
        const next = fresh.data?.indexes.find((i) => i.index_key === sent.index_key);
        if (fresh.isError) message = refusalText(fresh.error);
        else if (!next) {
          setDialog(null);
          setProblem(message);
          return;
        } else {
          setDialog({ index: next, error: message });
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
    setNotice("");
    setProblem(null);
    if (!index.shared) {
      share.reset();
      setDialog({ index, error: null });
    } else if (index.share_id !== null && !stop.isPending && window.confirm(stopConfirm(index))) {
      stop.mutate(index.share_id);
    }
  };

  if (list.isError && !list.data) {
    return <p className="text-sm text-red-700">Couldn't load the sharing list: {refusalText(list.error)}</p>;
  }
  const rows = (list.data?.indexes ?? []).filter((i) => i.yours || i.shared);
  if (rows.length === 0) return null;

  return (
    <section aria-labelledby={headingId} className="rounded-lg border border-slate-200 bg-white p-3">
      <h3 id={headingId} className="text-sm font-semibold text-slate-700">
        Sharing
      </h3>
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
                  onClick={() => act(index)}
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
      {hasPersonalGlobal && (
        <p className="mt-1 text-xs text-slate-500">
          Your library (Global) entries stay yours: canopy keeps one per person, across repositories, so a project
          cannot share it.
        </p>
      )}
      <p role="status" className="mt-1 text-sm text-emerald-700">
        {notice}
      </p>
      {problem && (
        <p role="alert" className="text-sm text-red-700">
          {problem}
        </p>
      )}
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
    </section>
  );
}
