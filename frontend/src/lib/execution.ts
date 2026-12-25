import type {
  AgentIntake,
  ArtifactKind,
  ClaimOutcome,
  CriterionVerdict,
  CriterionVerdictValue,
  Gate,
  GateDecision,
  GateKind,
  TaskArtifact,
  WorkClaim,
  WorkEvent,
} from "../api/types";
import { trackerName } from "./board";

/**
 * Agent work in plain language (docs/AGENT_EXECUTION.md §16): gate kinds and decisions, claim
 * outcomes, why a delegated task isn't moving, and the execution timeline's events. Pure, so
 * the wording is unit-tested and shared by the board, the task panel, the inbox and the Agents
 * view.
 */

export const GATE_KIND_LABEL: Record<GateKind, string> = {
  plan_approval: "Plan approval",
  handoff_approval: "Hand-off approval",
  signoff: "Sign-off",
  question: "Question",
  escalation: "Escalation",
};

/** A gate canopy itself opened because sessions kept failing (attempts used up, a review loop
 *  not converging) — shown as "Parked", not as an agent's escalation. */
export function isParked(gate: Pick<Gate, "kind" | "origin">): boolean {
  return gate.kind === "escalation" && gate.origin === "system";
}

export function gateLabel(gate: Pick<Gate, "kind" | "origin">): string {
  return isParked(gate) ? "Parked" : (GATE_KIND_LABEL[gate.kind] ?? gate.kind);
}

export const DECISION_LABEL: Record<GateDecision, string> = {
  approve: "Approve",
  edit_and_approve: "Edit and approve",
  approve_with_conditions: "Approve with conditions",
  request_changes: "Request changes",
  reject: "Reject",
  answer: "Answer",
  retry: "Retry with guidance",
  take_over: "Take it over",
  cancelled: "Withdrawn",
};

/** What each response does, said before the person clicks it. */
export const DECISION_EFFECT: Record<GateDecision, string> = {
  approve: "The task moves on.",
  edit_and_approve: "Your version of the plan is recorded and approved.",
  approve_with_conditions: "The task moves on; your conditions go into the next brief.",
  request_changes: "Back to the work column with your note in the next brief.",
  reject: "The task is cancelled.",
  answer: "The task is offered again with your answer in its brief.",
  retry: "Attempts reset; the next session gets your guidance.",
  take_over: "The task leaves the queue and stays with its assignee.",
  cancelled: "",
};

const NOTE_REQUIRED = new Set<GateDecision>(["request_changes", "reject", "retry"]);

export function decisionNeedsNote(decision: GateDecision): boolean {
  return NOTE_REQUIRED.has(decision);
}

export type DecisionTone = "primary" | "danger" | "neutral";

export function decisionTone(decision: GateDecision): DecisionTone {
  if (decision === "approve" || decision === "answer" || decision === "retry") return "primary";
  if (decision === "reject") return "danger";
  return "neutral";
}

/** The responses the decide form offers, in order. Editing a plan inline isn't offered here
 *  (a planner records their own plan revision as a note instead). */
export function decisionsFor(gate: Pick<Gate, "allowed_decisions">): GateDecision[] {
  return gate.allowed_decisions.filter((d) => d !== "edit_and_approve" && d !== "cancelled");
}

export const OUTCOME_LABEL: Record<ClaimOutcome, string> = {
  advanced: "handed off",
  returned: "sent back for rework",
  gated: "waiting on a person",
  released: "gave it back",
  failed: "needs a person",
  expired: "lease expired",
  superseded: "stopped",
};

const END_REASON_TEXT: Record<string, string> = {
  moved_by_person: "a person moved the card",
  taken_over: "a person took it over",
  undelegated: "it was taken back from agents",
  intake_off: "agent intake was switched off",
  moved_in_tracker: "the ticket moved in its tracker",
  merged_ahead: "its PR was merged",
  cancelled: "it was cancelled",
  expired: "the session stopped checking in",
};

/** Which attempt a claim is: "attempt 1 at Verify", its place among the claims at its column. */
export function claimAttempt(claim: Pick<WorkClaim, "stage" | "column_attempt">): string {
  return `attempt ${claim.column_attempt} at ${claim.stage}`;
}

/** "implementer · attempt 1 at Review · handed off" — one line for a claim. One that ended at a
 *  gate is "waiting on a person" only while `waiting`: once that gate is decided, it says it
 *  stopped for a decision. */
export function claimSummary(
  claim: Pick<
    WorkClaim,
    "role" | "stage" | "column_attempt" | "state" | "outcome" | "end_reason"
  >,
  waiting = true,
): string {
  const parts = [claim.role, claimAttempt(claim)];
  if (claim.state === "active") parts.push("working");
  else if (claim.outcome) {
    const reason = claim.end_reason ? END_REASON_TEXT[claim.end_reason] : undefined;
    parts.push(
      claim.outcome === "superseded" && reason
        ? `stopped: ${reason}`
        : claim.outcome === "gated" && !waiting
          ? "stopped for a decision"
          : (OUTCOME_LABEL[claim.outcome] ?? claim.outcome),
    );
  }
  return parts.join(" · ");
}

/** "An agent session of Claire Dubois (reviewer-laptop) is working on it". Without a name
 *  (none sent) it says the session's label, as before. */
export function claimWorkingText(claim: {
  label: string | null;
  holder_name?: string | null;
}): string {
  const who = claim.holder_name
    ? `An agent session of ${claim.holder_name}${claim.label ? ` (${claim.label})` : ""}`
    : (claim.label ?? "An agent session");
  return `${who} is working on it`;
}

type SummaryClaim = Parameters<typeof claimSummary>[0] & Pick<WorkClaim, "holder_name">;

/** A claim row: the summary and whose session it is. */
export function claimRowText(claim: SummaryClaim, waiting = true): string {
  const summary = claimSummary(claim, waiting);
  return claim.holder_name ? `${summary} · ${claim.holder_name}` : summary;
}

/** The gate page's claim: the same row, and the session's label while no name is sent. */
export function gateClaimText(
  claim: SummaryClaim & Pick<WorkClaim, "agent_label">,
  waiting = true,
): string {
  return claim.holder_name
    ? claimRowText(claim, waiting)
    : `${claim.agent_label ?? "An agent session"} · ${claimSummary(claim, waiting)}`;
}

/** The Agents view's line: who, on which session, doing what. */
export function agentsClaimLine(claim: SummaryClaim & Pick<WorkClaim, "agent_label">): string {
  const parts = claim.holder_name
    ? [claim.holder_name, claim.agent_label]
    : [claim.agent_label ?? "agent"];
  return [...parts, claimSummary(claim)].filter(Boolean).join(" · ");
}

/** "by Claire Dubois (agent session)" — who recorded a review or a QA report; "" when a person
 *  did and no name is sent. */
export function artifactByline(
  artifact: Pick<TaskArtifact, "author_kind" | "author_name">,
): string {
  const agent = artifact.author_kind === "agent";
  if (artifact.author_name) return `by ${artifact.author_name}${agent ? " (agent session)" : ""}`;
  return agent ? "by an agent" : "";
}

/* A review's verdict per acceptance criterion (`data.criteria`). The reviewer's words: they
 * change no criterion, and a "deferred" reason is not a waiver. */

export const CRITERION_VERDICT_TEXT: Record<CriterionVerdictValue, string> = {
  met: "Met",
  partly: "Partly met",
  not_met: "Not met",
  cannot_tell: "Can't tell",
};

const VERDICT_ORDER: CriterionVerdictValue[] = ["met", "partly", "not_met", "cannot_tell"];

function isVerdict(value: unknown): value is CriterionVerdictValue {
  return (VERDICT_ORDER as unknown[]).includes(value);
}

/** The verdicts a review recorded; anything that isn't one is left out. */
export function criteriaOf(data: unknown): CriterionVerdict[] {
  const rows = (data as { criteria?: unknown } | null | undefined)?.criteria;
  if (!Array.isArray(rows)) return [];
  return rows.flatMap((raw: unknown) => {
    if (!raw || typeof raw !== "object") return [];
    const r = raw as Record<string, unknown>;
    if (typeof r.criterion_ref !== "string" || !r.criterion_ref || !isVerdict(r.verdict)) return [];
    const out: CriterionVerdict = { criterion_ref: r.criterion_ref, verdict: r.verdict };
    if (typeof r.criterion_id === "number") out.criterion_id = r.criterion_id;
    if (typeof r.note === "string" && r.note) out.note = r.note;
    if (typeof r.deferred_reason === "string" && r.deferred_reason) {
      out.deferred_reason = r.deferred_reason;
    }
    if (typeof r.text === "string" && r.text) out.text = r.text;
    return [out];
  });
}

/** "Reviewer's verdict per criterion: 2 met · 1 partly met · 1 not met", or "" with none; then
 *  the task's must criteria the review gave no verdict, so the approver sees what it left out. */
export function criteriaSummary(list: CriterionVerdict[], mustNotJudged?: number | null): string {
  const parts = VERDICT_ORDER.flatMap((verdict) => {
    const n = list.filter((c) => c.verdict === verdict).length;
    return n ? [`${n} ${CRITERION_VERDICT_TEXT[verdict].toLowerCase()}`] : [];
  });
  if (!parts.length) return "";
  if (mustNotJudged) {
    parts.push(`${mustNotJudged} must ${mustNotJudged === 1 ? "criterion" : "criteria"} not judged`);
  }
  return `Reviewer's verdict per criterion: ${parts.join(" · ")}`;
}

/** The warning when a review passes (or has concerns) with a criterion judged other than met:
 *  "partly" and "can't tell" count, so it says "not marked met", never "not met". */
export function unmetLine(
  verdict: string | null | undefined,
  list: CriterionVerdict[],
): string | null {
  if (verdict !== "pass" && verdict !== "concerns") return null;
  const n = list.filter((c) => c.verdict !== "met").length;
  if (n === 0) return null;
  return `The review says ${verdict}, but ${n} ${n === 1 ? "criterion is" : "criteria are"} not marked met.`;
}

/** "AC-2.2 · Not met: <note> · Reviewer's note on deferring: <reason> (not a waiver)". */
export function criterionLine(c: CriterionVerdict): string {
  const verdict = CRITERION_VERDICT_TEXT[c.verdict];
  const parts = [c.criterion_ref, c.note ? `${verdict}: ${c.note}` : verdict];
  if (c.deferred_reason) {
    parts.push(`Reviewer's note on deferring: ${c.deferred_reason} (not a waiver)`);
  }
  return parts.join(" · ");
}

/** "Reviewed commit 1a2b3c4": the commit the review named (never one canopy filled in). */
export function reviewedCommit(data: Record<string, unknown>): string | null {
  const sha = data.head_sha;
  return typeof sha === "string" && /^[0-9a-f]{7,64}$/i.test(sha)
    ? `Reviewed commit ${sha.slice(0, 7)}`
    : null;
}

/** A review of a task with a spec that judged no criterion says so. */
export function criteriaMissingText(
  artifact: Pick<TaskArtifact, "kind" | "data">,
  hasSpec: boolean,
): string | null {
  return artifact.kind === "review" && hasSpec && criteriaOf(artifact.data).length === 0
    ? "No verdict per criterion was recorded."
    : null;
}

/** Why this person can't decide an open gate, and who can. */
export function gateBlockedText(
  reason: Gate["blocked_reason"],
  who: string,
): string {
  const forWhom = `It's for ${who}.`;
  if (reason === "handed_off") {
    return `You built part of this task, so someone else decides. ${forWhom}`;
  }
  if (reason === "requester") {
    return `This request came from your own agent session, so someone else decides. ${forWhom}`;
  }
  return forWhom;
}

const SEPARATION_TEXT = new Map<unknown, string>([
  ["authors", "Everyone else who could decide built part of this, so its reviewer or QA may decide."],
  [
    "latest_author",
    "Everyone who can decide built part of this; only the author of the latest hand-off is left out.",
  ],
  ["none", "No one else can decide this, so someone who worked on it may."],
]);

/**
 * The note about how far separation of duties could go (`gate.evidence.separation`). When
 * nobody was left out, only a viewer who worked on the task and may decide is told "you".
 */
export function separationText(
  separation: unknown,
  { decided = false, worked = false }: { decided?: boolean; worked?: boolean } = {},
): string | null {
  if (separation === "none") {
    if (decided) return "No one else could decide this, so someone who worked on it was allowed to.";
    if (worked) return "No one else can decide this, so you may, although you worked on it.";
  }
  return SEPARATION_TEXT.get(separation) ?? null;
}

/** Whether this person worked on what the gate judges: handed off work on it, or asked. */
export function workedOnGate(
  gate: Pick<Gate, "evidence" | "requested_by_user_id">,
  userId: number | undefined,
): boolean {
  if (userId === undefined) return false;
  const authors = gate.evidence?.handed_off_user_ids;
  return gate.requested_by_user_id === userId || (Array.isArray(authors) && authors.includes(userId));
}

/** The merge noted on the gate (`evidence.merge_note`), unless the gate's note already says it. */
export function mergeNoteText(gate: Pick<Gate, "evidence" | "response_note">): string | null {
  const note = gate.evidence?.merge_note;
  return typeof note === "string" && note !== gate.response_note ? note : null;
}

/** "just now" | "4 min ago" | "2 h ago" for a heartbeat age in seconds. */
export function heartbeatPhrase(seconds: number): string {
  if (seconds < 60) return "just now";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  return `${Math.floor(minutes / 60)} h ago`;
}

/** A session is probably gone when it hasn't checked in for half its lease. */
export function claimLooksStale(heartbeatAgeS: number, leaseMinutes = 30): boolean {
  return heartbeatAgeS > (leaseMinutes * 60) / 2;
}

/** "45 min" | "6 h" | "3 d" — how long a gate has waited. */
export function waitedPhrase(hours: number): string {
  if (hours < 1) return `${Math.max(1, Math.round(hours * 60))} min`;
  if (hours < 48) return `${Math.round(hours)} h`;
  return `${Math.round(hours / 24)} d`;
}

export const READINESS_REASON_TEXT: Record<string, string> = {
  intake_off: "Agent intake is off for this project",
  intake_paused: "Agent intake is paused",
  not_delegated: "Not delegated to agents",
  closed: "Already done or cancelled",
  not_in_stage: "Not in a column an agent works",
  claimed: "A session is working on it",
  gate_open: "Waiting for a person to decide",
  blocked: "Blocked",
  waiting_on_dependencies: "Waiting on its dependencies",
  checks_failed: "The column's entry checks aren't met",
  wip_limit: "The column is at its WIP limit",
  parked: "Parked — its attempts are used up",
  not_in_sprint: "Not in the active sprint",
  not_permitted: "Your sessions may not claim it",
  role_not_allowed: "No token may work that role",
  no_accountable_owner: "Nobody is accountable — assign it first",
  same_actor: "Needs a different token than the one before (or session, where the column tells sessions apart)",
  awaiting_tracker_move: "Cleared to move — waiting for its tracker to show it",
};

export function reasonText(code: string | null | undefined): string {
  if (!code) return "";
  return READINESS_REASON_TEXT[code] ?? code.replaceAll("_", " ");
}

export const INTAKE_OPTIONS: { value: AgentIntake; label: string; help: string }[] = [
  {
    value: "on",
    label: "On",
    help: "Agent sessions can claim delegated tasks now.",
  },
  {
    value: "paused",
    label: "Paused",
    help: "Nothing new is offered; sessions already working finish.",
  },
  {
    value: "off",
    label: "Off",
    help: "The kill switch: nothing is offered and running sessions are told to stop.",
  },
];

const ARTIFACT_LABEL: Record<ArtifactKind, string> = {
  plan: "plan",
  handoff: "hand-off",
  review: "review",
  qa_report: "QA report",
  note: "note",
};

export function artifactLabel(kind: ArtifactKind): string {
  return ARTIFACT_LABEL[kind] ?? kind;
}

function str(value: unknown): string {
  return typeof value === "string" ? value : value == null ? "" : String(value);
}

function strings(value: unknown): string[] {
  return Array.isArray(value) ? value.map(str) : [];
}

/** A merge that moved the card on: the stages it skipped, and what the done column asks for that
 *  was not met. */
function mergedAheadText(d: Record<string, unknown>): string {
  const skipped = strings(d.skipped);
  const unmet = Array.isArray(d.unmet)
    ? d.unmet.map((u: { message?: unknown }) => str(u?.message))
    : [];
  const before = skipped.length ? ` before ${skipped.join(", ")} ran` : "";
  const missing = unmet.length ? ` without what it asks for: ${unmet.join("; ")}` : "";
  return `PR merged${before} — moved to ${str(d.column) || "done"}${missing}`;
}

/** One line for an execution-timeline event. */
export function eventText(event: Pick<WorkEvent, "kind" | "data">): string {
  const d = event.data ?? {};
  switch (event.kind) {
    case "delegated":
      if (d.taken_over) return "A person took the task over";
      return d.delegation ? "Delegated to agents" : "Taken back from agents";
    case "intake_changed":
      return `Agent intake switched ${str(d.from)} → ${str(d.to)}`;
    case "components_changed":
      return "Components updated";
    case "claimed": {
      // An event from before canopy counted the column's attempts says nothing of the attempt.
      const which =
        typeof d.column_attempt === "number"
          ? ` (attempt ${d.column_attempt} at ${str(d.stage)})`
          : "";
      return `Claimed as ${str(d.role)} in ${str(d.stage)}${which}${
        d.pulled ? " — pulled into the column" : ""
      }`;
    }
    case "claim_ended": {
      const outcome = str(d.outcome) as ClaimOutcome;
      const reason = d.reason ? END_REASON_TEXT[str(d.reason)] : undefined;
      return `Claim ended: ${OUTCOME_LABEL[outcome] ?? outcome}${reason ? ` (${reason})` : ""}`;
    }
    case "artifact_added":
      return `Added a ${artifactLabel(str(d.kind) as ArtifactKind)} (revision ${str(d.revision)})`;
    case "checks_evaluated": {
      if (d.replayed) return "Hand-off replayed";
      const failures = Array.isArray(d.failures) ? d.failures.length : 0;
      return failures
        ? `Checks for ${str(d.target)}: ${failures} not met`
        : `Checks for ${str(d.target)} passed`;
    }
    case "advanced":
      return `Moved ${str(d.from)} → ${str(d.to)}`;
    case "returned":
      return `Sent back to ${str(d.to)} for rework`;
    case "gate_opened":
      return `Asked a person: ${GATE_KIND_LABEL[str(d.kind) as GateKind] ?? str(d.kind)}`;
    case "gate_decided": {
      const decision = str(d.decision) as GateDecision;
      const via = str(d.via);
      return `Decided: ${DECISION_LABEL[decision] ?? decision}${
        via && via !== "canopy" ? ` (via ${via.replace("_", " ")})` : ""
      }`;
    }
    case "gate_escalated":
      return `Escalated — more people may decide now (level ${str(d.level)})`;
    case "gate_reassigned":
      return "Decision reassigned";
    case "override":
      return `Checks overridden by a planner: ${str(d.reason)}`;
    case "merged_ahead_of_stage":
      return mergedAheadText(d);
    case "moved_past_decision":
      return `Moved ${str(d.from)} → ${str(d.to)} past ${strings(d.stages).join(", ")} with no decision, by someone who handed off work on it`;
    case "moved_without_clearance":
      return `Moved ${str(d.from) || "(no status)"} → ${str(d.to) || "(no status)"} in the tracker without canopy's clearance`;
    case "cleared":
      return `Cleared to move to ${str(d.to)} — the tracker makes the move`;
    case "tracker_moved":
      return `The tracker moved it ${str(d.from) || "(no status)"} → ${str(d.to)}`;
    case "policy_changed":
      return "Stage policy changed";
    case "pre_approved": {
      const checkpoint = str(d.checkpoint) === "handoff" ? "hand-off" : "plan";
      const cls = str(d.class).replace(/^tag:/, "");
      return d.still_asked
        ? `Pre-approved ${cls} work skipped part of the ${checkpoint} checkpoint; a person still decides the rest`
        : `Pre-approved ${cls} work: the ${checkpoint} checkpoint didn't need a person`;
    }
    case "pull_request_moved": {
      // A pull request a hand-off named, moved to the task its key names (the sync's match wins).
      const pr = `${str(d.repo)}#${str(d.number)}`;
      return d.lost
        ? `${pr} moved to ${str(d.to_key) || "another task"}: the sync found that task's key in its title or branch`
        : `${pr} linked here by its key (${str(d.from_key) || "another task"}'s hand-off had named it)`;
    }
    case "profile_waived": {
      // A session ran below the development profile's floor (the suite's --below-floor).
      const n = Array.isArray(d.violations) ? d.violations.length : 0;
      const what = n ? ` (${n} ${n === 1 ? "shortfall" : "shortfalls"})` : "";
      return `Ran below the development profile's floor${what}, waived in the session: ${str(d.reason)}`;
    }
    default:
      return event.kind.replaceAll("_", " ");
  }
}

/** Why a pull request shows on a task it was only named for: a hand-off named it, and canopy
 *  reads its state once the GitHub sync matches it by the task's key. Null for a keys match. */
export function namedPullRequestNote(basis: string | null | undefined): string | null {
  return basis === "named"
    ? "Named by a hand-off: its state counts once the GitHub sync finds the task's key in its title or branch"
    : null;
}

/** The human-readable part of a refused call: FastAPI sends `{"detail": "..."}` or
 *  `{"detail": {"code", "message", ...}}`; anything else is shown as it came. */
export function refusalText(error: unknown): string {
  const raw = error instanceof Error ? error.message : String(error ?? "");
  try {
    const parsed = JSON.parse(raw) as { detail?: unknown };
    const detail = parsed.detail;
    if (typeof detail === "string") return detail;
    if (detail && typeof detail === "object" && "message" in detail) {
      return String((detail as { message: unknown }).message);
    }
  } catch {
    // not JSON — fall through
  }
  return raw;
}

/** "Move SHOP-12 to In Review in Jira" — the move canopy cleared on a mirrored ticket. */
export function trackerMoveText(t: {
  key: string | null;
  provider: string;
  to_status: string;
}): string {
  return `Move ${t.key ?? "the ticket"} to ${t.to_status} in ${t.provider ? trackerName(t.provider) : "its tracker"}`;
}
