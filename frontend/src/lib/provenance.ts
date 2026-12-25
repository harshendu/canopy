// What the learning suite records on agent work while it is connected (docs/LEARNING_SUITE.md
// §6): an artifact's provenance and citations (§6.3), the profile a claim was made under
// (§6.6), a QA report's cases (§6.5) — and how distinct a review's session was from the
// build's (§6.2) — in plain words for the task drawer and the gate page. Pure: the backend
// already checked the shapes, so anything unexpected is simply left out.

import type { ClaimProfile, Distinctness, WorkClaim } from "../api/types";

export interface Provenance {
  suite?: string;
  contract?: string;
  profile?: {
    effort?: string;
    stages: string[];
    kits: string[];
    skipped: string[];
    waived: string[];
  };
  reasoning?: Record<string, string>;
  cross_validation?: { blind_second_review?: boolean; verified?: number; refuted?: number };
  distinct?: string;
  /** The suite's run that made the record (contract 2.4). */
  run?: string;
  /** The knowledge packs the review was given (contract 2.4). */
  packs?: string[];
  /** How the review marked the house-rule items it was given (contract 2.4). */
  items?: Partial<Record<ItemCount, number>>;
}

export type ItemCount = "applied" | "violated" | "not_applicable" | "cited" | "unmarked";

/** The counts, in the order they are said, with their words. */
const ITEM_COUNTS: [ItemCount, string][] = [
  ["applied", "applied"],
  ["violated", "violated"],
  ["not_applicable", "not applicable"],
  ["cited", "cited"],
  ["unmarked", "unmarked"],
];

const TOKEN = /^[A-Za-z0-9][A-Za-z0-9._:/@+*-]{0,199}$/;

const isRecord = (v: unknown): v is Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v);

const strings = (v: unknown): string[] =>
  Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : [];

/** The artifact's provenance, or null when it has none (standalone, or a person's artifact). */
export function provenanceOf(data: Record<string, unknown>): Provenance | null {
  const raw = data.provenance;
  if (!isRecord(raw)) return null;
  const out: Provenance = {};
  if (typeof raw.suite === "string") out.suite = raw.suite;
  if (typeof raw.contract === "string") out.contract = raw.contract;
  if (typeof raw.distinct === "string") out.distinct = raw.distinct;
  if (typeof raw.run === "string" && TOKEN.test(raw.run)) out.run = raw.run;
  const packs = strings(raw.packs).filter((x) => TOKEN.test(x));
  if (packs.length > 0) out.packs = packs;
  if (isRecord(raw.items)) {
    const items: Partial<Record<ItemCount, number>> = {};
    for (const [name] of ITEM_COUNTS) {
      const n = raw.items[name];
      if (typeof n === "number" && Number.isInteger(n) && n >= 0) items[name] = n;
    }
    if (Object.keys(items).length > 0) out.items = items;
  }
  if (isRecord(raw.profile)) {
    const p = raw.profile;
    out.profile = {
      effort: typeof p.effort === "string" ? p.effort : undefined,
      stages: strings(p.stages),
      kits: strings(p.kits),
      skipped: strings(p.skipped),
      waived: strings(p.waived),
    };
  }
  if (isRecord(raw.reasoning)) {
    const reasoning = Object.entries(raw.reasoning).filter(
      (e): e is [string, string] => typeof e[1] === "string",
    );
    if (reasoning.length > 0) out.reasoning = Object.fromEntries(reasoning);
  }
  if (isRecord(raw.cross_validation)) {
    const c = raw.cross_validation;
    out.cross_validation = {
      blind_second_review: typeof c.blind_second_review === "boolean" ? c.blind_second_review : undefined,
      verified: typeof c.verified === "number" ? c.verified : undefined,
      refuted: typeof c.refuted === "number" ? c.refuted : undefined,
    };
  }
  return Object.keys(out).length > 0 ? out : null;
}

/**
 * The references the work cites, as the suite sends them: a knowledge pack's item
 * `[ORG:<pack>.<item>]`, canopy's own rule `DR:<key>` (from suite 0.34.2; a rule whose key the
 * suite does not know, and every one before 0.34.2, as `[ORG:canopy.<project>.<slug>]`), a
 * decision `ADR-<n>`, a criterion `<feature>:AC-<n>.<m>`, a proposed decision `<feature>:D-<n>`
 * and a file it read `CTX:<path>`.
 */
export function citationsOf(data: Record<string, unknown>): string[] {
  return strings(data.citations);
}

/** One line per thing the provenance says, in the order a reader wants them. */
export function provenanceLines(p: Provenance): string[] {
  const lines: string[] = [];
  if (p.suite || p.contract) {
    const version = p.suite ? `Learning suite ${p.suite}` : "Learning suite";
    lines.push(p.contract ? `${version} (contract ${p.contract})` : version);
  }
  const profile = p.profile;
  if (profile) {
    const parts: string[] = [];
    if (profile.effort) parts.push(`${profile.effort} effort`);
    if (profile.kits.length) parts.push(`kits ${profile.kits.join(", ")}`);
    if (profile.stages.length) parts.push(`stages ${profile.stages.join(", ")}`);
    if (profile.skipped.length) parts.push(`skipped ${profile.skipped.join(", ")}`);
    if (profile.waived.length) parts.push(`waived ${profile.waived.join(", ")}`);
    if (parts.length) lines.push(`Profile: ${parts.join(" · ")}`);
  }
  const reasoning = Object.entries(p.reasoning ?? {});
  if (reasoning.length) {
    lines.push(`Reasoning: ${reasoning.map(([who, level]) => `${who} ${level}`).join(", ")}`);
  }
  const cross = p.cross_validation;
  if (cross) {
    const parts: string[] = [];
    if (cross.blind_second_review !== undefined) {
      parts.push(cross.blind_second_review ? "a blind second review" : "no blind second review");
    }
    if (cross.verified !== undefined || cross.refuted !== undefined) {
      parts.push(`${cross.verified ?? 0} finding(s) verified, ${cross.refuted ?? 0} refuted`);
    }
    if (parts.length) lines.push(`Cross-validation: ${parts.join("; ")}`);
  }
  if (p.distinct) lines.push(`The suite saw it as distinct by ${p.distinct}`);
  if (p.run) lines.push(`Run ${p.run}`);
  if (p.packs?.length) lines.push(`Packs: ${p.packs.join(", ")}`);
  const counts = ITEM_COUNTS.flatMap(([key, word]) => {
    const n = p.items?.[key];
    return n === undefined ? [] : [`${n} ${word}`];
  });
  if (counts.length) lines.push(`Items: ${counts.join(", ")}`);
  return lines;
}

export type CitationKind = "decision" | "rule" | "criterion" | "context" | "organisation" | "other";

/** What kind of record a citation names, from the suite's prefixes (for its badge): canopy's own
 *  rule (`DR:<key>`, as the suite cites it from 0.34.2, or `[ORG:canopy.<project>.<slug>]`
 *  where it does not know the key) before any other knowledge pack's item, and a proposed
 *  decision (`PAY-F3:D-2`) beside an accepted one. */
export function citationKind(ref: string): CitationKind {
  const text = ref.trim();
  if (/^ADR[- ]?\d+/i.test(text)) return "decision";
  if (/^DR:/i.test(text)) return "rule";
  if (/^\[?ORG:canopy\./i.test(text)) return "rule";
  if (/^\[?ORG:/i.test(text)) return "organisation";
  if (/^CTX:/i.test(text)) return "context";
  if (/(^|:)AC-\d/i.test(text)) return "criterion";
  if (/(^|:)D-\d+\]?$/i.test(text)) return "decision";
  return "other";
}

/** "Compared with the implementer's hand-offs: the same person, a separate session (as the sessions say)". */
export function distinctText(d: Distinctness): string {
  const whose = d.role ? `the ${d.role}’s hand-offs` : "the hand-offs";
  return `Compared with ${whose}: ${d.label}`;
}

/** Whether a review's session was too close to the build's to count as a second look. */
export function distinctWarns(d: Distinctness): boolean {
  return d.level === "same";
}

/** "build · heavy effort · kits backend, ux · 1 choice below a floor" — the profile a claim was
 *  made under, or null when it keeps none (standalone). */
export function claimProfileText(profile: ClaimProfile | null | undefined): string | null {
  if (!profile) return null;
  const parts: string[] = [];
  if (profile.stage) parts.push(profile.stage);
  if (profile.effort) parts.push(`${profile.effort} effort`);
  const kits = strings(profile.effective.kits);
  if (kits.length) parts.push(`kits ${kits.join(", ")}`);
  const below = profile.violations.length;
  if (below) parts.push(`${below} choice${below === 1 ? "" : "s"} below a floor`);
  return parts.length > 0 ? parts.join(" · ") : null;
}

export interface ClaimRow {
  id: number;
  /** "reviewer · attempt 1 at Review · handed off", as claimSummary says it. */
  summary: string;
  /** The profile it was made under, or null when it keeps none (standalone). */
  profile: string | null;
}

/** Every claim on a task, oldest first, each with the profile it was made under — not only the
 *  active one's. `summary` says the claim in a line (`claimSummary`). */
export function claimRows<C extends Pick<WorkClaim, "id" | "claimed_at" | "profile">>(
  claims: C[],
  summary: (claim: C) => string,
): ClaimRow[] {
  return [...claims]
    .sort((a, b) => a.claimed_at.localeCompare(b.claimed_at) || a.id - b.id)
    .map((c) => ({ id: c.id, summary: summary(c), profile: claimProfileText(c.profile) }));
}

export interface QACase {
  criterionId: number | null;
  ref: string | null;
  result: "pass" | "fail" | "skipped";
  steps: string;
  expected: string;
  actual: string;
}

/** A QA report's cases, each naming the criterion it sets (if any) and its own reference. */
export function qaCasesOf(data: Record<string, unknown>): QACase[] {
  if (!Array.isArray(data.cases)) return [];
  return data.cases.filter(isRecord).map((c) => ({
    criterionId: typeof c.criterion_id === "number" ? c.criterion_id : null,
    ref: typeof c.ref === "string" && c.ref.trim() ? c.ref.trim() : null,
    result: c.result === "fail" || c.result === "skipped" ? c.result : "pass",
    steps: typeof c.steps === "string" ? c.steps : "",
    expected: typeof c.expected === "string" ? c.expected : "",
    actual: typeof c.actual === "string" ? c.actual : "",
  }));
}

/** "QA-3DS-1 · pass — sets a criterion" — one case in a line. */
export function qaCaseText(c: QACase): string {
  const head = [c.ref ?? "A case", c.result].join(" · ");
  if (c.criterionId == null) return head;
  return c.result === "skipped" ? `${head} — leaves its criterion as it was` : `${head} — sets its criterion`;
}
