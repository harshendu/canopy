import { useState } from "react";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../api/client";
import LinkedDocs from "./LinkedDocs";
import type {
  CriterionEventPage,
  CriterionKind,
  CriterionStatus,
  Spec,
  SpecCriterion,
  SpecDetail,
  SpecStatus,
  SpecStory,
  StoryPriority,
} from "../api/types";
import {
  eventLine,
  evidenceWords,
  groupCriteria,
  groupHeading,
  storiesWithoutCriteria,
  unmappedCount,
  verdictBy,
} from "../lib/specs";
import { httpUrl } from "../lib/traceability";

const SPEC_STATUSES: SpecStatus[] = ["draft", "approved", "in_progress", "verified", "archived"];
const CRITERION_STATUSES: CriterionStatus[] = ["open", "met", "unmet", "waived"];

const STATUS_BADGE: Record<SpecStatus, string> = {
  draft: "bg-slate-200 text-slate-600",
  approved: "bg-blue-100 text-blue-700",
  in_progress: "bg-amber-100 text-amber-700",
  verified: "bg-emerald-100 text-emerald-700",
  archived: "bg-slate-100 text-slate-400",
};

const CRITERION_BADGE: Record<CriterionStatus, string> = {
  open: "bg-slate-100 text-slate-500",
  met: "bg-emerald-100 text-emerald-700",
  unmet: "bg-red-100 text-red-700",
  waived: "bg-purple-100 text-purple-700",
};

const PRIORITIES: StoryPriority[] = ["must", "should", "could"];
const PRIORITY_BADGE: Record<StoryPriority, string> = {
  must: "bg-slate-100 text-slate-600",
  should: "bg-sky-50 text-sky-700",
  could: "bg-slate-50 text-slate-400",
};
const chip = "rounded px-1.5 py-0.5 text-xs";

/** Specs (spec-driven development): intent + checkable acceptance criteria, with a self-audit
 *  readiness bar. Spec CRUD is planner-gated; criterion verdicts are contributor-writable. */
export default function SpecsView({
  projectId,
  mayPlan,
  mayContribute,
}: {
  projectId: number;
  mayPlan: boolean;
  mayContribute: boolean;
}) {
  const qc = useQueryClient();
  const [adding, setAdding] = useState(false);
  const [openId, setOpenId] = useState<number | null>(null);

  const specs = useQuery({
    queryKey: ["specs", projectId],
    queryFn: () => api.get<Spec[]>(`/specs?project_id=${projectId}`),
  });

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <h2 className="font-semibold">
          Specs
          <span className="ml-2 text-xs font-normal text-slate-400">
            intent as the source of truth — problem + checkable acceptance criteria
          </span>
        </h2>
        {mayPlan && (
          <button
            onClick={() => setAdding((v) => !v)}
            className="rounded border border-canopy-500 px-3 py-1 text-xs font-medium text-canopy-700"
          >
            {adding ? "Cancel" : "New spec"}
          </button>
        )}
      </div>

      {adding && (
        <AddSpecForm
          projectId={projectId}
          onDone={() => {
            setAdding(false);
            qc.invalidateQueries({ queryKey: ["specs", projectId] });
          }}
        />
      )}

      {(specs.data ?? []).length === 0 ? (
        <p className="text-sm text-slate-500">No specs yet.</p>
      ) : (
        <ul className="space-y-2">
          {(specs.data ?? []).map((s) => (
            <li key={s.id} className="rounded-lg border border-slate-200 bg-white">
              <button
                onClick={() => setOpenId(openId === s.id ? null : s.id)}
                className="flex w-full items-center gap-2 px-4 py-3 text-left"
              >
                <span className={`rounded px-1.5 py-0.5 text-xs font-medium ${STATUS_BADGE[s.status]}`}>
                  {s.status}
                </span>
                <span className="font-medium">{s.title}</span>
                <span className="ml-auto text-xs text-slate-400">
                  {openId === s.id ? "▲" : "▼"}
                </span>
              </button>
              {openId === s.id && (
                <SpecDetailPanel
                  specId={s.id}
                  projectId={projectId}
                  mayPlan={mayPlan}
                  mayContribute={mayContribute}
                />
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function SpecDetailPanel({
  specId,
  projectId,
  mayPlan,
  mayContribute,
}: {
  specId: number;
  projectId: number;
  mayPlan: boolean;
  mayContribute: boolean;
}) {
  const qc = useQueryClient();
  const detail = useQuery({
    queryKey: ["spec", specId],
    queryFn: () => api.get<SpecDetail>(`/specs/${specId}`),
  });

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ["spec", specId] });
    qc.invalidateQueries({ queryKey: ["specs", projectId] });
  };

  const setStatus = useMutation({
    mutationFn: (status: SpecStatus) => api.patch(`/specs/${specId}`, { status }),
    onSuccess: invalidate,
  });
  const setCriterion = useMutation({
    mutationFn: (vars: { id: number; status: CriterionStatus }) =>
      api.patch(`/criteria/${vars.id}`, { status: vars.status }),
    onSuccess: invalidate,
  });
  const deleteStory = useMutation({
    mutationFn: (id: number) => api.del(`/spec-stories/${id}`),
    onSuccess: invalidate,
  });

  if (!detail.data) return <div className="px-4 pb-3 text-sm text-slate-400">Loading…</div>;
  const d = detail.data;
  const pct = Math.round(d.acceptance_ratio * 100);
  const stories = d.stories ?? [];
  const groups = groupCriteria(stories, d.criteria);
  const bare = storiesWithoutCriteria(groups);
  const unmapped = unmappedCount(d.criteria);

  return (
    <div className="space-y-3 border-t border-slate-100 px-4 py-3 text-sm">
      <p className="text-slate-700">{d.problem}</p>
      {d.context && <p className="text-xs text-slate-500">Context: {d.context}</p>}
      {d.out_of_scope && <p className="text-xs text-slate-500">Out of scope: {d.out_of_scope}</p>}
      <LinkedDocs
        entityType="spec"
        entityId={specId}
        projectId={projectId}
        mayLink={mayPlan}
        legacyUrl={d.source_url}
        title="Source docs"
        defaultRelation="basis"
      />

      <div className="flex items-center gap-2">
        <div className="h-2 flex-1 overflow-hidden rounded-full bg-slate-100">
          <div
            className="h-full bg-emerald-500"
            style={{ width: `${pct}%` }}
          />
        </div>
        <span className="text-xs tabular-nums text-slate-500">
          {d.criteria_met}/{d.criteria_total} met
        </span>
        {d.docs_ready === false && (
          <span
            className="rounded bg-amber-100 px-1.5 py-0.5 text-xs text-amber-800"
            title={(d.docs_pending ?? []).join(", ")}
          >
            source docs not approved
          </span>
        )}
        {mayPlan && (
          <select
            value={d.status}
            onChange={(e) => setStatus.mutate(e.target.value as SpecStatus)}
            className="rounded border border-slate-300 px-1.5 py-0.5 text-xs"
          >
            {SPEC_STATUSES.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        )}
      </div>

      <div>
        <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-400">
          Stories
        </h4>
        {stories.length === 0 ? (
          <p className="text-xs text-slate-400">
            No stories — every criterion is every implementing task's. Split the spec into stories
            a person can use, each with criteria of its own.
          </p>
        ) : (
          <ul className="space-y-1">
            {stories.map((st: SpecStory) => (
              <li key={st.id} className="flex flex-wrap items-baseline gap-1.5">
                <span className={`${chip} bg-canopy-50 font-medium text-canopy-700`}>{st.ref}</span>
                <span className="font-medium text-slate-700">{st.title}</span>
                <span className={`${chip} ${PRIORITY_BADGE[st.priority]}`}>{st.priority}</span>
                {st.task_key ? (
                  <span className={`${chip} bg-slate-100 text-slate-600`}>{st.task_key}</span>
                ) : (
                  <span className="text-xs text-slate-400">no task yet</span>
                )}
                {mayPlan && (
                  <button
                    onClick={() => {
                      if (window.confirm(`Delete ${st.ref} and its criteria? Its task stays.`)) {
                        deleteStory.mutate(st.id);
                      }
                    }}
                    className="ml-auto text-xs text-red-600 hover:text-red-800"
                  >
                    delete
                  </button>
                )}
                {st.narrative && <p className="w-full pl-1 text-xs text-slate-500">{st.narrative}</p>}
              </li>
            ))}
          </ul>
        )}
        {mayPlan && <AddStoryForm specId={specId} onDone={invalidate} />}
      </div>

      <div>
        <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-400">
          Acceptance criteria
        </h4>
        {(bare.length > 0 || (d.criteria.length > 0 && unmapped > 0)) && (
          <p className="mb-1 text-xs text-amber-800">
            {bare.length > 0 && `${bare.join(", ")} ${bare.length === 1 ? "has" : "have"} no criteria of its own. `}
            {d.criteria.length > 0 &&
              unmapped > 0 &&
              `${unmapped} of ${d.criteria.length} not yet mapped to the design.`}
          </p>
        )}
        {d.criteria.length === 0 && stories.length === 0 ? (
          <p className="text-xs text-slate-400">No criteria yet — add the checkable conditions of done.</p>
        ) : (
          <div className="space-y-2">
            {groups.map((g) => {
              const heading = groupHeading(g, stories.length > 0);
              return (
                <div key={g.story?.id ?? "wide"}>
                  {heading && <div className="text-xs font-medium text-slate-500">{heading}</div>}
                  {g.criteria.length === 0 ? (
                    <p className="pl-2 text-xs text-slate-400">No criteria yet.</p>
                  ) : (
                    <ul className={`space-y-1 ${heading ? "pl-2" : ""}`}>
                      {g.criteria.map((c: SpecCriterion) => (
                        <CriterionRow
                          key={c.id}
                          criterion={c}
                          mayContribute={mayContribute}
                          onVerdict={(status) => setCriterion.mutate({ id: c.id, status })}
                          onChanged={invalidate}
                        />
                      ))}
                    </ul>
                  )}
                </div>
              );
            })}
          </div>
        )}
        {mayPlan && <AddCriterionForm specId={specId} stories={stories} onDone={invalidate} />}
      </div>

      <div>
        <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-400">
          Implementing tasks
        </h4>
        {d.linked_tasks.length === 0 ? (
          <p className="text-xs text-slate-400">
            No tasks linked yet (set a task's spec to this one).
          </p>
        ) : (
          <ul className="space-y-0.5 text-xs">
            {d.linked_tasks.map((t) => (
              <li key={t.id} className="flex items-center gap-2">
                <span className={t.is_critical ? "font-medium text-red-600" : ""}>{t.name}</span>
                <span className="text-slate-400">
                  {t.status ?? "—"} · {Math.round(t.percent_complete)}%
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

function AddSpecForm({ projectId, onDone }: { projectId: number; onDone: () => void }) {
  const [title, setTitle] = useState("");
  const [problem, setProblem] = useState("");
  const [outOfScope, setOutOfScope] = useState("");
  const [sourceUrl, setSourceUrl] = useState("");

  const create = useMutation({
    mutationFn: () =>
      api.post("/specs", {
        project_id: projectId,
        title,
        problem,
        out_of_scope: outOfScope || null,
        source_url: sourceUrl || null,
      }),
    onSuccess: onDone,
  });

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (title.trim() && problem.trim()) create.mutate();
      }}
      className="space-y-2 rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm"
    >
      <input
        value={title}
        onChange={(e) => setTitle(e.target.value)}
        placeholder="Spec title"
        className="w-full rounded border border-slate-300 px-3 py-2"
      />
      <textarea
        value={problem}
        onChange={(e) => setProblem(e.target.value)}
        placeholder="Problem / intent — what and why"
        rows={2}
        className="w-full rounded border border-slate-300 px-3 py-2"
      />
      <input
        value={outOfScope}
        onChange={(e) => setOutOfScope(e.target.value)}
        placeholder="Out of scope (optional)"
        className="w-full rounded border border-slate-300 px-3 py-2"
      />
      <input
        value={sourceUrl}
        onChange={(e) => setSourceUrl(e.target.value)}
        placeholder="PRD / design doc URL (optional)"
        className="w-full rounded border border-slate-300 px-3 py-2"
      />
      <button
        type="submit"
        disabled={create.isPending}
        className="rounded bg-canopy-500 px-4 py-2 text-xs font-medium text-white disabled:opacity-50"
      >
        {create.isPending ? "Saving…" : "Create spec"}
      </button>
    </form>
  );
}

/** One criterion: its verdict (a contributor's), reference, kind, priority, where the design
 *  meets it and the evidence behind its verdict, with the evidence form and its history. */
function CriterionRow({
  criterion: c,
  mayContribute,
  onVerdict,
  onChanged,
}: {
  criterion: SpecCriterion;
  mayContribute: boolean;
  onVerdict: (status: CriterionStatus) => void;
  onChanged: () => void;
}) {
  const [open, setOpen] = useState<"evidence" | "history" | null>(null);
  const by = verdictBy(c);
  const evidenceHref = httpUrl(c.evidence_url);
  const evidence = evidenceWords(c);
  return (
    <li className="space-y-0.5">
      <div className="flex flex-wrap items-center gap-1.5">
        {mayContribute ? (
          <select
            value={c.status}
            onChange={(e) => onVerdict(e.target.value as CriterionStatus)}
            aria-label={`Verdict of ${c.ref ?? "the criterion"}`}
            className={`rounded px-1.5 py-0.5 text-xs font-medium ${CRITERION_BADGE[c.status]}`}
          >
            {CRITERION_STATUSES.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        ) : (
          <span className={`rounded px-1.5 py-0.5 text-xs font-medium ${CRITERION_BADGE[c.status]}`}>
            {c.status}
          </span>
        )}
        {c.ref && <span className="font-mono text-xs text-slate-500">{c.ref}</span>}
        <span className="text-slate-700">{c.text}</span>
        {c.kind === "non_functional" && (
          <span className={`${chip} bg-violet-50 text-violet-700`}>non-functional</span>
        )}
        {c.effective_priority && c.effective_priority !== "must" && (
          <span className={`${chip} ${PRIORITY_BADGE[c.effective_priority]}`}>{c.effective_priority}</span>
        )}
        {c.design_ref && <span className="text-xs text-slate-400">design: {c.design_ref}</span>}
        <span className="ml-auto flex gap-2 text-xs">
          {mayContribute && (
            <button
              onClick={() => setOpen(open === "evidence" ? null : "evidence")}
              className="text-canopy-700 hover:underline"
            >
              evidence
            </button>
          )}
          <button
            onClick={() => setOpen(open === "history" ? null : "history")}
            className="text-slate-500 hover:underline"
          >
            history
          </button>
        </span>
      </div>
      {(c.verification || by || evidenceHref || evidence) && (
        <div className="pl-2 text-xs text-slate-500">
          {c.verification && <span>check: {c.verification}. </span>}
          {by && <span>{by}. </span>}
          {evidenceHref && (
            <a href={evidenceHref} target="_blank" rel="noreferrer" className="text-canopy-700 hover:underline">
              evidence
            </a>
          )}
          {evidence && (
            <span title={c.evidence_note_cut ? "The whole note and cases: history" : undefined}> — {evidence}</span>
          )}
        </div>
      )}
      {open === "evidence" && (
        <EvidenceForm
          criterion={c}
          onDone={() => {
            setOpen(null);
            onChanged();
          }}
        />
      )}
      {open === "history" && <CriterionHistory criterionId={c.id} />}
    </li>
  );
}

function EvidenceForm({ criterion, onDone }: { criterion: SpecCriterion; onDone: () => void }) {
  const [verdict, setVerdict] = useState<CriterionStatus>(
    criterion.status === "open" ? "met" : criterion.status,
  );
  const [url, setUrl] = useState(criterion.evidence_url ?? "");
  const [note, setNote] = useState("");
  const record = useMutation({
    // The link starts as the kept one, so clearing it clears it; an empty note is left out, so
    // the kept note stays (canopy keeps the evidence a call does not give).
    mutationFn: () =>
      api.post(`/criteria/${criterion.id}/evidence`, {
        verdict,
        evidence_url: url.trim() || null,
        ...(note.trim() ? { note: note.trim() } : {}),
      }),
    onSuccess: onDone,
  });
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        record.mutate();
      }}
      className="ml-2 flex flex-wrap items-center gap-2 rounded border border-slate-200 bg-slate-50 p-2 text-xs"
    >
      <select
        value={verdict}
        onChange={(e) => setVerdict(e.target.value as CriterionStatus)}
        aria-label="Verdict"
        className="rounded border border-slate-300 px-1.5 py-0.5"
      >
        {CRITERION_STATUSES.map((s) => (
          <option key={s} value={s}>
            {s}
          </option>
        ))}
      </select>
      <input
        value={url}
        onChange={(e) => setUrl(e.target.value)}
        placeholder="Evidence link (a report, a CI run)"
        className="min-w-48 flex-1 rounded border border-slate-300 px-2 py-0.5"
      />
      <input
        value={note}
        onChange={(e) => setNote(e.target.value)}
        placeholder="How it was checked"
        className="min-w-48 flex-1 rounded border border-slate-300 px-2 py-0.5"
      />
      <button
        disabled={record.isPending}
        className="rounded bg-canopy-500 px-2 py-0.5 font-medium text-white disabled:opacity-50"
      >
        Record
      </button>
      {record.isError && <span className="text-red-700">Couldn’t record it.</span>}
    </form>
  );
}

/** A criterion's whole history, oldest first, a page at a time. */
function CriterionHistory({ criterionId }: { criterionId: number }) {
  const history = useInfiniteQuery({
    queryKey: ["criterion-history", criterionId],
    queryFn: ({ pageParam }) =>
      api.get<CriterionEventPage>(
        `/criteria/${criterionId}/history${pageParam == null ? "" : `?cursor=${pageParam}`}`,
      ),
    initialPageParam: null as number | null,
    getNextPageParam: (last) => last.next_cursor,
  });
  if (!history.data) return <p className="pl-2 text-xs text-slate-400">Loading…</p>;
  const events = history.data.pages.flatMap((p) => p.events);
  if (events.length === 0) {
    return <p className="pl-2 text-xs text-slate-400">No verdict recorded yet.</p>;
  }
  return (
    <ul className="space-y-0.5 pl-2 text-xs text-slate-500">
      {events.map((e) => {
        const href = httpUrl(e.evidence_url);
        return (
          <li key={e.id}>
            {eventLine(e)}
            {e.evidence_note && ` — ${e.evidence_note}`}
            {href && (
              <>
                {" "}
                <a href={href} target="_blank" rel="noreferrer" className="text-canopy-700 hover:underline">
                  evidence
                </a>
              </>
            )}
          </li>
        );
      })}
      {history.hasNextPage && (
        <li>
          <button
            type="button"
            onClick={() => void history.fetchNextPage()}
            disabled={history.isFetchingNextPage}
            className="text-canopy-700 hover:underline disabled:opacity-50"
          >
            later changes…
          </button>
        </li>
      )}
    </ul>
  );
}

/** A story: its title, its narrative's three parts (canopy words it) and its priority. */
function AddStoryForm({ specId, onDone }: { specId: number; onDone: () => void }) {
  const [title, setTitle] = useState("");
  const [asA, setAsA] = useState("");
  const [iWant, setIWant] = useState("");
  const [soThat, setSoThat] = useState("");
  const [priority, setPriority] = useState<StoryPriority>("must");
  const add = useMutation({
    mutationFn: () =>
      api.post(`/specs/${specId}/stories`, {
        title: title.trim(),
        as_a: asA.trim() || null,
        i_want: iWant.trim() || null,
        so_that: soThat.trim() || null,
        priority,
      }),
    onSuccess: () => {
      setTitle("");
      setAsA("");
      setIWant("");
      setSoThat("");
      setPriority("must");
      onDone();
    },
  });
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (title.trim()) add.mutate();
      }}
      className="mt-2 space-y-1 rounded border border-slate-200 p-2"
    >
      <div className="flex gap-2">
        <input
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder="Add a story…"
          className="flex-1 rounded border border-slate-300 px-2 py-1 text-xs"
        />
        <select
          value={priority}
          onChange={(e) => setPriority(e.target.value as StoryPriority)}
          aria-label="Priority"
          className="rounded border border-slate-300 px-1.5 py-1 text-xs"
        >
          {PRIORITIES.map((p) => (
            <option key={p} value={p}>
              {p}
            </option>
          ))}
        </select>
        <button className="rounded bg-canopy-500 px-3 py-1 text-xs font-medium text-white">Add</button>
      </div>
      <div className="flex flex-wrap gap-2">
        <input
          value={asA}
          onChange={(e) => setAsA(e.target.value)}
          placeholder="As a… (role)"
          className="min-w-32 flex-1 rounded border border-slate-300 px-2 py-1 text-xs"
        />
        <input
          value={iWant}
          onChange={(e) => setIWant(e.target.value)}
          placeholder="I want…"
          className="min-w-32 flex-1 rounded border border-slate-300 px-2 py-1 text-xs"
        />
        <input
          value={soThat}
          onChange={(e) => setSoThat(e.target.value)}
          placeholder="so that…"
          className="min-w-32 flex-1 rounded border border-slate-300 px-2 py-1 text-xs"
        />
      </div>
    </form>
  );
}

/** A criterion: its story (or feature-wide), kind and where the design meets it. */
function AddCriterionForm({
  specId,
  stories,
  onDone,
}: {
  specId: number;
  stories: SpecStory[];
  onDone: () => void;
}) {
  const [text, setText] = useState("");
  const [storyId, setStoryId] = useState<number | "">("");
  const [kind, setKind] = useState<CriterionKind>("functional");
  const [designRef, setDesignRef] = useState("");
  const add = useMutation({
    mutationFn: () =>
      api.post(`/specs/${specId}/criteria`, {
        text: text.trim(),
        story_id: storyId === "" ? null : storyId,
        kind,
        design_ref: designRef.trim() || null,
      }),
    onSuccess: () => {
      setText("");
      setDesignRef("");
      onDone();
    },
  });
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (text.trim()) add.mutate();
      }}
      className="mt-2 flex flex-wrap gap-2"
    >
      <input
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder="Add a checkable criterion…"
        className="min-w-48 flex-1 rounded border border-slate-300 px-2 py-1 text-xs"
      />
      {stories.length > 0 && (
        <select
          value={storyId}
          onChange={(e) => setStoryId(e.target.value === "" ? "" : Number(e.target.value))}
          aria-label="Story"
          className="rounded border border-slate-300 px-1.5 py-1 text-xs"
        >
          <option value="">Feature-wide</option>
          {stories.map((st) => (
            <option key={st.id} value={st.id}>
              {st.ref} {st.title}
            </option>
          ))}
        </select>
      )}
      <select
        value={kind}
        onChange={(e) => setKind(e.target.value as CriterionKind)}
        aria-label="Kind"
        className="rounded border border-slate-300 px-1.5 py-1 text-xs"
      >
        <option value="functional">functional</option>
        <option value="non_functional">non-functional</option>
      </select>
      <input
        value={designRef}
        onChange={(e) => setDesignRef(e.target.value)}
        placeholder="Design ref (D-1, §3)"
        className="w-32 rounded border border-slate-300 px-2 py-1 text-xs"
      />
      <button className="rounded bg-canopy-500 px-3 py-1 text-xs font-medium text-white">Add</button>
    </form>
  );
}
