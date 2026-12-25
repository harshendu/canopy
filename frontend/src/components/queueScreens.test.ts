import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";

import type {
  AgentsView as AgentsViewData,
  Engineer,
  Gate,
  GateDetail,
  PipelineRead,
  StageColumn,
  Task,
  TaskArtifact,
  TaskExecution,
  TemplatePreview,
  WorkClaim,
} from "../api/types";
import type { Card } from "../lib/board";
import { decisionText } from "../lib/policy";
import GateReview from "../pages/GateReview";
import AgentsView from "./AgentsView";
import { BoardCardView } from "./board/BoardCard";
import ExecutionSection from "./ExecutionSection";
import StagePolicyPanel, { PolicyDrawer, TemplateDialog } from "./StagePolicyPanel";

// The queue's screens for who may claim, who holds a claim, a review's verdict per criterion and
// why a person cannot sign off (the high-gaps design, 2.2, 2.4, 2.5 and 3.1).

function render(el: ReactElement, seed: [unknown[], unknown][] = [], path = "/"): string {
  const qc = new QueryClient();
  for (const [key, data] of seed) qc.setQueryData(key, data);
  return renderToStaticMarkup(
    createElement(
      QueryClientProvider,
      { client: qc },
      createElement(MemoryRouter, { initialEntries: [path] }, el),
    ),
  )
    .replace(/&#x27;/g, "'")
    .replace(/&quot;/g, '"');
}

/** The text a reader sees, without the tags. */
const text = (html: string) => html.replace(/<[^>]+>/g, "").replace(/\s+/g, " ");

const CLAIM: WorkClaim = {
  id: 5,
  task_id: 9,
  role: "reviewer",
  stage: "Review",
  attempt: 2,
  column_attempt: 1,
  state: "active",
  outcome: null,
  end_reason: null,
  user_id: 4,
  agent_token_id: 1,
  agent_label: "reviewer-laptop",
  runner: null,
  session_ref: null,
  claimed_at: "2026-12-22T10:00:00",
  heartbeat_at: "2026-12-22T10:00:00",
  lease_minutes: 30,
  lease_expires_at: "2026-12-22T10:30:00",
  finished_at: null,
  progress_note: null,
  branch: null,
  pr_url: null,
  usage: null,
  holder_name: "Claire Dubois",
};

const REVIEW: TaskArtifact = {
  id: 12,
  task_id: 9,
  kind: "review",
  revision: 1,
  title: null,
  body: "Reads well",
  data: {
    head_sha: "1a2b3c4d5e6f7a8b9c0d",
    criteria: [
      { criterion_ref: "AC-2.1", verdict: "met", text: "Card is stored" },
      { criterion_ref: "AC-2.2", verdict: "not_met", note: "times out", deferred_reason: "next sprint", text: "Answers in 2 s" },
    ],
  },
  verdict: "pass",
  head_sha: "1a2b3c4d5e6f7a8b9c0d",
  author_kind: "agent",
  author_user_id: 4,
  author_name: "Claire Dubois",
  work_claim_id: 5,
  created_at: "2026-12-22T10:00:00",
};

const QA: TaskArtifact = { ...REVIEW, id: 13, kind: "qa_report", data: { cases: [] }, author_kind: "human" };
const OLD_REVIEW: TaskArtifact = { ...REVIEW, data: {}, author_name: null, head_sha: null };

const TASK = {
  id: 9,
  project_id: 1,
  name: "Refunds",
  key: "PAY-9",
  type: "task",
  status_owner: "canopy",
  delegation: "agent",
  spec_id: 3,
} as unknown as Task;

function execution(over: Partial<TaskExecution>): TaskExecution {
  return {
    task_id: 9,
    delegation: "agent",
    stage: "Review",
    worked_by: "reviewer",
    active_claim: null,
    claims: [],
    artifacts: [],
    gates: [],
    events: [],
    exit_contract: null,
    readiness: { intake: "on", by_role: {} },
    ...over,
  };
}

function drawer(data: TaskExecution, task: Task = TASK): string {
  return render(createElement(ExecutionSection, { task, projectId: 1, mayContribute: true }), [
    [["task-execution", 9], data],
  ]);
}

describe("the task drawer", () => {
  it("names who is working on it and on every claim row", () => {
    const html = text(drawer(execution({ active_claim: CLAIM, claims: [CLAIM] })));
    expect(html).toContain("An agent session of Claire Dubois (reviewer-laptop) is working on it");
    expect(html).toContain("reviewer · attempt 1 at Review · working · Claire Dubois");
  });

  it("heads a review and a QA report with their author and warns of an unmet criterion", () => {
    const html = text(drawer(execution({ artifacts: [REVIEW, QA] })));
    expect(html).toContain("Latest review · revision 1 · pass · by Claire Dubois (agent session)");
    expect(html).toContain("Latest QA report · revision 1 · pass · by Claire Dubois");
    expect(html).not.toContain("Claire Dubois (agent session)Latest QA");
    expect(html).toContain("Reviewer's verdict per criterion: 1 met · 1 not met");
    expect(html).toContain("The review says pass, but 1 criterion is not marked met.");
    expect(html).toContain(
      "AC-2.2 · Not met: times out · Reviewer's note on deferring: next sprint (not a waiver)",
    );
    expect(html).toContain("Answers in 2 s");
    expect(html).toContain("These are this review's words. The spec's criteria are unchanged.");
    expect(html).toContain("Reviewed commit 1a2b3c4");
  });

  it("tells the approver which must criteria a review did not judge", () => {
    const html = text(drawer(execution({ artifacts: [{ ...REVIEW, must_not_judged: 2 }] })));
    expect(html).toContain("1 met · 1 not met · 2 must criteria not judged");
    const page = gatePage(GATE, { reviews: [{ ...REVIEW, must_not_judged: 1 }] });
    expect(page).toContain("1 met · 1 not met · 1 must criterion not judged");
  });

  it("says so when a review of a spec's task judged no criterion, and only then", () => {
    const html = text(drawer(execution({ artifacts: [OLD_REVIEW] })));
    expect(html).toContain("No verdict per criterion was recorded.");
    expect(html).not.toContain("Reviewed commit");
    expect(html).not.toContain("Reviewer's verdict per criterion");
    const noSpec = text(drawer(execution({ artifacts: [OLD_REVIEW] }), { ...TASK, spec_id: null }));
    expect(noSpec).not.toContain("No verdict per criterion was recorded.");
  });
});

const GATE: Gate = {
  id: 3,
  task_id: 9,
  project_id: 1,
  kind: "signoff",
  origin: "column",
  stage: "Sign-off",
  status: "open",
  title: "Sign off PAY-9",
  prompt: null,
  options: [],
  allow_text: false,
  allowed_decisions: ["approve", "request_changes"],
  reasons: [],
  evidence: { separation: "authors" },
  subject_artifact_id: null,
  requested_by_claim_id: 5,
  requested_by_user_id: 4,
  approvers: "project_planners",
  exclude_requester: true,
  satisfied_by: ["canopy"],
  remind_at: null,
  escalate_at: null,
  escalation_level: 0,
  decision: null,
  decided_by_user_id: null,
  decided_by_label: null,
  decided_via: null,
  decided_at: null,
  response_note: null,
  response_data: {},
  routed_at: null,
  created_at: "2026-12-22T10:00:00",
  task_key: "PAY-9",
  task_name: "Refunds",
  project_key: "PAY",
  requester_name: "Claire Dubois",
  age_hours: 1,
  may_decide: false,
  waiting_for_evidence: false,
};

function gatePage(gate: Gate, over: Partial<GateDetail> = {}, viewerId?: number): string {
  const detail: GateDetail = {
    gate,
    task: TASK,
    subject: null,
    previous: null,
    handoff: null,
    reviews: [],
    trail: [],
    claim: { ...CLAIM, state: "completed", outcome: "advanced" },
    ...over,
  };
  return text(
    render(
      createElement(Routes, null, createElement(Route, { path: "/reviews/gates/:gateId", element: createElement(GateReview) })),
      [
        [["gate", 3], detail],
        ...(viewerId === undefined ? [] : [[["me"], { id: viewerId }] as [unknown[], unknown]]),
      ],
      "/reviews/gates/3",
    ),
  );
}

describe("the sign-off page", () => {
  it("says why an excluded person cannot decide", () => {
    const handed = gatePage({ ...GATE, blocked_reason: "handed_off" });
    expect(handed).toContain(
      "You built part of this task, so someone else decides. It's for the project’s planners.",
    );
    const requester = gatePage({ ...GATE, blocked_reason: "requester" });
    expect(requester).toContain(
      "This request came from your own agent session, so someone else decides. It's for the project’s planners.",
    );
    // Not an approver (and an older canopy, which sends no reason): who it is for.
    const other = gatePage(GATE);
    expect(other).toContain("It's for the project’s planners.");
    expect(other).not.toContain("someone else decides");
  });

  it("notes how far separation went, on open and decided gates", () => {
    const note = "Everyone else who could decide built part of this, so its reviewer or QA may decide.";
    expect(gatePage(GATE)).toContain(note);
    expect(gatePage({ ...GATE, status: "approved", decision: "approve", decided_at: "2026-12-22T11:00:00" }))
      .toContain(note);
    expect(gatePage({ ...GATE, evidence: { separation: "all" } })).not.toContain("built part of this");
    expect(gatePage({ ...GATE, evidence: { separation: "latest_author" } })).toContain(
      "Everyone who can decide built part of this; only the author of the latest hand-off is left out.",
    );
  });

  it("tells only someone who worked on the task that they may sign off their own work", () => {
    const you = "No one else can decide this, so you may, although you worked on it.";
    const other = "No one else can decide this, so someone who worked on it may.";
    const past = "No one else could decide this, so someone who worked on it was allowed to.";
    const none: Gate = {
      ...GATE, may_decide: true, evidence: { separation: "none", handed_off_user_ids: [7] },
    };
    // A hand-off author, and the requester (user 4).
    for (const id of [7, 4]) expect(gatePage(none, {}, id)).toContain(you);
    for (const id of [9, undefined]) {
      expect(gatePage(none, {}, id)).toContain(other);
      expect(gatePage(none, {}, id)).not.toContain("so you may");
    }
    // Someone who worked on it but is not an approver is not told they may.
    const blocked = gatePage({ ...none, may_decide: false }, {}, 7);
    expect(blocked).toContain(other);
    expect(blocked).not.toContain("so you may");
    const decided: Gate = {
      ...none, may_decide: false, status: "approved", decision: "approve", decided_at: "2026-12-22T11:00:00",
    };
    for (const id of [7, 9]) {
      expect(gatePage(decided, {}, id)).toContain(past);
      expect(gatePage(decided, {}, id)).not.toContain("can decide this, so");
    }
  });

  it("shows the merge note beside a decider's own note, once", () => {
    const merged = "The pull request was merged by someone who worked on this task";
    const count = (page: string) => page.split(merged).length - 1;
    const decided: Gate = {
      ...GATE, status: "changes_requested", decision: "request_changes", decided_at: "2026-12-22T11:00:00",
      evidence: { merge_note: merged }, response_note: "because",
    };
    const page = gatePage(decided);
    expect(page).toContain("because");
    expect(count(page)).toBe(1);
    expect(count(gatePage({ ...decided, response_note: merged }))).toBe(1);
    expect(count(gatePage({ ...GATE, evidence: { merge_note: merged }, response_note: merged }))).toBe(1);
    expect(count(gatePage({ ...decided, evidence: {} }))).toBe(0);
  });

  it("shows a note canopy put on a gate that is still open", () => {
    const note = "The pull request was merged by someone who worked on this task";
    expect(gatePage({ ...GATE, response_note: note })).toContain(note);
    expect(gatePage({ ...GATE, may_decide: true, response_note: note })).toContain(note);
    // A decided gate already shows its note, once.
    const decided = gatePage({
      ...GATE, status: "approved", decision: "approve", decided_at: "2026-12-22T11:00:00", response_note: note,
    });
    expect(decided.split(note).length - 1).toBe(1);
  });

  it("names the claim's holder and shows the review's verdicts and commit", () => {
    const page = gatePage(GATE, { reviews: [REVIEW, QA] });
    expect(page).toContain("reviewer · attempt 1 at Review · handed off · Claire Dubois");
    expect(page).toContain("review revision 1 · pass · by Claire Dubois (agent session)");
    expect(page).toContain("QA report revision 1 · pass · by Claire Dubois");
    expect(page).toContain("Reviewer's verdict per criterion: 1 met · 1 not met");
    expect(page).toContain("The review says pass, but 1 criterion is not marked met.");
    expect(page).toContain("These are this review's words. The spec's criteria are unchanged.");
    expect(page).toContain("Reviewed commit 1a2b3c4");
  });

  it("says the card is held in its column only while the gate holds it", () => {
    expect(gatePage(GATE)).toContain("· held in Sign-off · waiting");
    const approved = {
      ...GATE, status: "approved" as const, decision: "approve" as const, decided_at: "2026-12-22T11:00:00",
    };
    expect(gatePage(approved)).toContain("· raised in Sign-off · approved");
    expect(gatePage({ ...approved, waiting_for_evidence: true })).toContain("· held in Sign-off · approved");
  });

  it("says the claim that asked is waiting only while its gate is open", () => {
    const claim = { ...CLAIM, state: "completed" as const, outcome: "gated" as const };
    const row = "reviewer · attempt 1 at Review ·";
    const open = gatePage(GATE, { claim });
    expect(open).toContain(`${row} waiting on a person · Claire Dubois`);
    const decided = gatePage(
      { ...GATE, status: "approved", decision: "approve", decided_at: "2026-12-22T11:00:00" },
      { claim },
    );
    expect(decided).toContain(`${row} stopped for a decision · Claire Dubois`);
    expect(decided).not.toContain("waiting on a person");
    // A claim that ended at an earlier checkpoint is not what a later gate waits on.
    const later = gatePage({ ...GATE, requested_by_claim_id: null }, { claim });
    expect(later).toContain(`${row} stopped for a decision · Claire Dubois`);
  });
});

describe("the task drawer's delegation controls", () => {
  it("shows them only to a planner or the assignee", () => {
    const controls = ["Take it back", "Guidance for the next session"];
    const mine = text(drawer(execution({ may_manage: true })));
    for (const control of controls) expect(mine).toContain(control);
    const other = text(drawer(execution({ may_manage: false })));
    for (const control of controls) expect(other).not.toContain(control);
  });

  it("shows none before canopy has said who may", () => {
    const loading = text(
      render(createElement(ExecutionSection, { task: TASK, projectId: 1, mayContribute: true })),
    );
    for (const control of ["Take it back", "Guidance for the next session", "Delegate to agents"]) {
      expect(loading).not.toContain(control);
    }
  });
});

describe("the task drawer's claim rows", () => {
  const claim = { ...CLAIM, state: "completed" as const, outcome: "gated" as const };
  const row = "reviewer · attempt 1 at Review ·";

  it("wait on a person while the claim's gate is open, and no longer once it is decided", () => {
    const open = text(drawer(execution({ claims: [claim], gates: [GATE] })));
    expect(open).toContain(`${row} waiting on a person · Claire Dubois`);
    const decided = text(
      drawer(execution({ claims: [claim], gates: [{ ...GATE, status: "approved" }] })),
    );
    expect(decided).toContain(`${row} stopped for a decision · Claire Dubois`);
    expect(decided).not.toContain("waiting on a person");
  });
});

describe("the Agents view and the board card", () => {
  it("says who holds each claim", () => {
    const data: AgentsViewData = {
      project_id: 1,
      agent_intake: "on",
      can_manage: false,
      configured: true,
      stages: [],
      ready: {},
      reasons: { not_permitted: 2 },
      working: [{ claim: CLAIM, task_key: "PAY-9", task_name: "Refunds", heartbeat_age_s: 10 }],
      waiting: [],
      parked: [],
      delegated: 1,
    };
    const html = text(
      render(createElement(AgentsView, { projectId: 1 }), [
        [["agents", 1], data],
        [["features"], { features: {} }],
      ]),
    );
    expect(html).toContain("Claire Dubois · reviewer-laptop · reviewer · attempt 1 at Review · working");
    expect(html).toContain("2 · Your sessions may not claim it");
  });

  it("adds the name to the claim badge's tooltip", () => {
    const card = {
      id: 9,
      name: "Refunds",
      key: "PAY-9",
      status_owner: "canopy",
      status_category: "in_progress",
      deadline: null,
      tags: [],
      age_days: 1,
      claim: {
        id: 5,
        role: "reviewer",
        label: "reviewer-laptop",
        since: "2026-12-22T10:00:00",
        heartbeat_age_s: 5,
        holder_name: "Claire Dubois",
      },
    } as unknown as Card;
    const html = render(createElement(BoardCardView, { card, today: "2026-12-22" }));
    expect(html).toContain(
      'title="An agent session of Claire Dubois (reviewer-laptop) is working on it as reviewer — last checked in just now"',
    );
  });
});

describe("a card whose gate was approved", () => {
  const card = {
    id: 9,
    name: "Refunds",
    key: "PAY-9",
    status_owner: "canopy",
    status_category: "in_progress",
    deadline: null,
    tags: [],
    age_days: 1,
    delegation: "agent",
    waiting_for: {
      gate_id: 3,
      title: "Sign-off: PAY-9",
      pull_request: true,
      checks: ["The PR isn't merged"],
    },
  } as unknown as Card;
  const shown = (c: Card) => render(createElement(BoardCardView, { card: c, today: "2026-12-22" }));

  it("says it waits for the pull request, and links the gate", () => {
    const html = shown(card);
    expect(html).toContain("approved · waiting for the PR");
    expect(html).toContain('href="/reviews/gates/3"');
    expect(html).toContain("It moves on once this is met: The PR isn't merged");
  });

  it("speaks of checks when none reads the pull request, and is silent otherwise", () => {
    expect(shown({ ...card, waiting_for: { ...card.waiting_for!, pull_request: false } })).toContain(
      "approved · waiting for checks",
    );
    expect(shown({ ...card, waiting_for: null })).not.toContain("approved");
  });
});

const REVIEW_COLUMN: StageColumn = {
  status: "Review",
  category: "in_progress",
  position: 2,
  wip_limit: null,
  worked_by: "reviewer",
  hands_off: "review",
  source: "policy",
  policy: { worked_by: "reviewer", claimants: { also: "engineers", engineer_ids: [3, 7, 8] } },
};

const ENGINEERS = [
  { id: 3, name: "Bea Ng", active: true, user_id: 30 },
  { id: 7, name: "Cy Ro", active: true, user_id: null },
  { id: 8, name: "Di Po", active: true, user_id: 80 },
] as unknown as Engineer[];

function pipeline(column: StageColumn, scope: PipelineRead["scope"] = "project"): PipelineRead {
  return {
    scope,
    inherited: scope !== "project",
    workflow_id: 1,
    team_id: 2,
    configured: true,
    wip_enforcement: "warn",
    roles: ["reviewer"],
    columns: [column],
    can_edit: true,
  };
}

function policyDrawer(column: StageColumn, scope?: PipelineRead["scope"]): string {
  return render(
    createElement(PolicyDrawer, {
      column,
      pipeline: pipeline(column, scope),
      path: "/projects/1/workflow/policy",
      engineers: ENGINEERS,
      onClose: () => {},
      onSaved: () => {},
    }),
  );
}

describe("who may claim, on a column's card and editor", () => {
  it("summarises the setting on the card", () => {
    const panel = text(
      render(createElement(StagePolicyPanel, { projectId: 1, canApplyTemplate: false }), [
        [["pipeline", 1], pipeline(REVIEW_COLUMN)],
        [["engineers"], ENGINEERS],
      ]),
    );
    expect(panel).toContain("Also claimable by Bea Ng, Cy Ro +1");
  });

  it("offers the control under Who works it on a review or QA column", () => {
    const html = policyDrawer(REVIEW_COLUMN);
    const page = text(html);
    expect(page.indexOf("Who works it")).toBeLessThan(page.indexOf("Who may claim"));
    expect(page.indexOf("Who may claim")).toBeLessThan(page.indexOf("To enter this column"));
    expect(page).toContain("Only the assignee or a project planner (default)");
    expect(page).toContain("Also anyone with an engineer record (not viewers)");
    expect(page).toContain("Lets more people claim this column's work on tasks assigned to someone else.");
    expect(page).toContain("Cy Ro (no login, cannot claim)");
    // The list scrolls, so who is ticked is also said above it.
    expect(page).toContain("Ticked: Bea Ng, Cy Ro (no login, cannot claim), Di Po");
    expect(html).toContain("<legend");
    expect(html.match(/type="checkbox"[^>]*checked=""[^>]*\/>/g)?.length).toBeGreaterThanOrEqual(3);
    expect(page).not.toContain("Pick at least one engineer.");
    expect(page).not.toContain("applies to every project that uses these columns");
  });

  it("says where it is saved for shared columns, and asks for an engineer", () => {
    const column = { ...REVIEW_COLUMN, policy: { worked_by: "reviewer", claimants: { also: "engineers" as const, engineer_ids: [] } } };
    const html = policyDrawer(column, "team");
    expect(text(html)).toContain(
      "Saved for the team's shared columns: applies to every project that uses these columns.",
    );
    expect(text(html)).toContain("Pick at least one engineer.");
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>Save policy<\/button>/);
  });

  it("has no control on a column that hands off a hand-off", () => {
    const column = { ...REVIEW_COLUMN, worked_by: "implementer", hands_off: "handoff", policy: { worked_by: "implementer" } };
    expect(text(policyDrawer(column))).not.toContain("Who may claim");
  });

  it("words the separation box as the Sign-off card does", () => {
    const column = {
      ...REVIEW_COLUMN,
      status: "Sign-off",
      worked_by: "human",
      hands_off: null,
      policy: { worked_by: "human", decision: { approvers: "project_planners" } },
    };
    const page = text(policyDrawer(column));
    expect(page).toContain("Not whoever handed off the work or asked for sign-off");
    expect(page).not.toContain("Not the person whose agent did the work");
    expect(decisionText(column.policy.decision)).toContain("not whoever handed off the work or asked for sign-off");
  });

  it("warns in the template dialog", () => {
    const preview: TemplatePreview = {
      template: "agentic-delivery",
      columns: [],
      moves: [],
      wip_enforcement: "block",
    } as unknown as TemplatePreview;
    const dialog = (claimantsNote: string | null) =>
      text(
        render(
          createElement(TemplateDialog, {
            preview,
            busy: false,
            claimantsNote,
            onCancel: () => {},
            onApply: () => {},
          }),
        ),
      );
    const note = '"Who may claim" goes back to the default on every column.';
    expect(dialog(note)).toContain(note);
    expect(dialog(null)).not.toContain("goes back to the default");
  });
});
