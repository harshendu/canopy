import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { FeatureBoard, FeatureCard, FeatureCockpit, FeatureSize } from "../../api/types";
import {
  SIZES,
  STAGE_HINT,
  STATE_LABEL,
  TONE_CLASS,
  TONE_MARK,
  checkTone,
  checksText,
  daysText,
  featurePath,
  hoursText,
  layoutBoard,
  lifecycleRefusal,
  storiesText,
  storyShare,
} from "../../lib/lifecycle";

/**
 * The lifecycle board (docs/LEARNING_SUITE.md §4.8, USER_FLOWS §FL1): a column per stage, a
 * card per feature with its checks at a glance, the oldest wait on a person and its stories'
 * progress. Moves happen in the cockpit, where the checks and their evidence are; "+ Idea" adds
 * a feature in its idea stage (any contributor, a session too).
 */
export default function FeatureBoardView({
  projectId,
  mayAdd,
}: {
  projectId: number;
  mayAdd: boolean;
}) {
  const [adding, setAdding] = useState(false);
  const [showFinished, setShowFinished] = useState(false);
  const board = useQuery({
    queryKey: ["features", projectId],
    queryFn: () => api.get<FeatureBoard>(`/projects/${projectId}/features`),
  });

  if (board.isLoading) return <p className="text-sm text-slate-500">Loading features…</p>;
  if (board.isError || !board.data) {
    return <p className="text-sm text-red-600">{lifecycleRefusal(board.error).message}</p>;
  }
  const layout = layoutBoard(board.data);
  const live = layout.columns.reduce((n, c) => n + c.cards.length, 0);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <p className="text-sm text-slate-500">
          Each feature moves from an idea to what was learned. A stage's exit checks are read
          from the records; people decide the approvals and the one-way doors.
        </p>
        {mayAdd && !adding && (
          <button
            type="button"
            onClick={() => setAdding(true)}
            className="ml-auto rounded bg-slate-900 px-3 py-1 text-sm font-medium text-white hover:bg-slate-700"
          >
            + Idea
          </button>
        )}
      </div>
      {adding && <IdeaForm projectId={projectId} onDone={() => setAdding(false)} />}

      {live === 0 && layout.finished.length === 0 && !adding && (
        <p className="rounded border border-dashed border-slate-300 p-4 text-sm text-slate-500">
          No features yet. An idea is enough to start: the problem, who has it, the outcome it
          serves. A fix or a refactor stays a plain task.
        </p>
      )}

      <div className="flex gap-2 overflow-x-auto pb-2" role="list" aria-label="Stages">
        {layout.columns.map((column) => (
          <section
            key={column.stage}
            role="listitem"
            aria-label={column.label}
            className="flex w-56 shrink-0 flex-col rounded-md border border-slate-200 bg-slate-50"
          >
            <header className="border-b border-slate-200 px-2 py-1.5">
              <div className="flex items-center justify-between text-sm font-semibold text-slate-700">
                {column.label}
                <span className="text-xs font-normal text-slate-400">{column.cards.length}</span>
              </div>
              <div className="text-[11px] leading-tight text-slate-400">{STAGE_HINT[column.stage]}</div>
            </header>
            <div className="flex flex-1 flex-col gap-2 p-2">
              {column.cards.map((card) => (
                <FeatureCardView key={card.id} card={card} projectId={projectId} />
              ))}
            </div>
          </section>
        ))}
      </div>

      {layout.finished.length > 0 && (
        <div>
          <button
            type="button"
            onClick={() => setShowFinished((v) => !v)}
            className="text-sm text-slate-500 hover:text-slate-800"
            aria-expanded={showFinished}
          >
            {showFinished ? "▾" : "▸"} Closed and abandoned ({layout.finished.length})
          </button>
          {showFinished && (
            <ul className="mt-1 space-y-1">
              {layout.finished.map((card) => (
                <li key={card.id} className="flex items-baseline gap-2 text-sm">
                  <Link to={featurePath(projectId, card.key)} className="font-mono text-xs text-canopy-700 hover:underline">
                    {card.key}
                  </Link>
                  <span className="text-slate-700">{card.title}</span>
                  <span className="text-xs text-slate-400">
                    {STATE_LABEL[card.state].toLowerCase()} in {card.stage}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

/** A card: key and size, title, owner and time in the stage, the checks as marks, the oldest
 *  wait on a person and the stories' progress. */
function FeatureCardView({ card, projectId }: { card: FeatureCard; projectId: number }) {
  const asked = card.checks.filter((c) => c.asked && c.status !== "n/a");
  return (
    <Link
      to={featurePath(projectId, card.key)}
      className="block rounded border border-slate-200 bg-white p-2 text-sm shadow-sm hover:border-canopy-500"
    >
      <div className="flex items-center gap-1.5 text-xs text-slate-400">
        <span className="font-mono text-slate-500">{card.key}</span>
        {card.size && <span className="rounded bg-slate-100 px-1 uppercase">{card.size}</span>}
        {card.state === "paused" && (
          <span className="rounded bg-slate-200 px-1 text-slate-600">paused</span>
        )}
        <span className="ml-auto" title="time in this stage">
          {daysText(card.days_in_stage)}
        </span>
      </div>
      <div className="mt-0.5 font-medium leading-snug text-slate-800">{card.title}</div>
      {card.owner_name && <div className="text-xs text-slate-400">{card.owner_name}</div>}
      {asked.length > 0 && (
        <div className="mt-1 flex flex-wrap gap-0.5" aria-label={checksText(card)} title={checksText(card)}>
          {asked.map((check) => {
            const tone = checkTone(check);
            return (
              <span
                key={check.key}
                title={check.label}
                className={`inline-flex h-4 w-4 items-center justify-center rounded border text-[10px] ${TONE_CLASS[tone]}`}
              >
                {TONE_MARK[tone]}
              </span>
            );
          })}
        </div>
      )}
      {card.waiting && (
        <div className="mt-1 rounded bg-amber-50 px-1.5 py-0.5 text-xs text-amber-800">
          {card.waiting.what} · {hoursText(card.waiting.hours)}
        </div>
      )}
      {card.stories.total > 0 && (
        <div className="mt-1">
          <div className="h-1 overflow-hidden rounded bg-slate-100">
            <div className="h-1 bg-canopy-500" style={{ width: `${Math.round(storyShare(card.stories) * 100)}%` }} />
          </div>
          <div className="text-[11px] text-slate-400">{storiesText(card.stories)}</div>
        </div>
      )}
    </Link>
  );
}

/** "+ Idea": the problem, who has it and why now; the rest comes in the cockpit. */
function IdeaForm({ projectId, onDone }: { projectId: number; onDone: () => void }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [title, setTitle] = useState("");
  const [idea, setIdea] = useState("");
  const [forWhom, setForWhom] = useState("");
  const [whyNow, setWhyNow] = useState("");
  const [size, setSize] = useState<FeatureSize | "">("");
  const create = useMutation({
    mutationFn: () =>
      api.post<FeatureCockpit>(`/projects/${projectId}/features`, {
        title: title.trim(),
        idea: idea.trim() || null,
        for_whom: forWhom.trim() || null,
        why_now: whyNow.trim() || null,
        size: size || null,
      }),
    onSuccess: (feature) => {
      void qc.invalidateQueries({ queryKey: ["features", projectId] });
      onDone();
      navigate(featurePath(projectId, feature.key));
    },
  });
  const area = "mt-0.5 w-full rounded border border-slate-300 px-2 py-1 text-sm";
  return (
    <form
      className="grid max-w-3xl grid-cols-2 gap-2 rounded border border-slate-200 bg-white p-3"
      onSubmit={(e) => {
        e.preventDefault();
        if (title.trim()) create.mutate();
      }}
    >
      <label className="col-span-2 block text-xs text-slate-500">
        The idea, in a few words
        <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} required className={area} />
      </label>
      <label className="col-span-2 block text-xs text-slate-500">
        The problem
        <textarea value={idea} onChange={(e) => setIdea(e.target.value)} rows={2} className={area} />
      </label>
      <label className="block text-xs text-slate-500">
        For whom
        <input value={forWhom} onChange={(e) => setForWhom(e.target.value)} className={area} />
      </label>
      <label className="block text-xs text-slate-500">
        Why now
        <input value={whyNow} onChange={(e) => setWhyNow(e.target.value)} className={area} />
      </label>
      <label className="block text-xs text-slate-500">
        Size
        <select value={size} onChange={(e) => setSize(e.target.value as FeatureSize | "")} className={area}>
          <option value="">— not sized —</option>
          {SIZES.map((s) => (
            <option key={s} value={s}>
              {s.toUpperCase()}
            </option>
          ))}
        </select>
      </label>
      <div className="col-span-2 flex items-center gap-2">
        <button
          type="submit"
          disabled={create.isPending || !title.trim()}
          className="rounded bg-slate-900 px-3 py-1 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50"
        >
          {create.isPending ? "Adding…" : "Add the idea"}
        </button>
        <button type="button" onClick={onDone} className="text-sm text-slate-500 hover:text-slate-800">
          Cancel
        </button>
        {create.isError && (
          <span role="alert" className="text-xs text-red-700">
            {lifecycleRefusal(create.error).message}
          </span>
        )}
      </div>
    </form>
  );
}
