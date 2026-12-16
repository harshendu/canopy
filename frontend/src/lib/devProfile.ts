import type {
  DevProfile,
  DevProfileWrite,
  EffectiveProfileRead,
  LearningSuiteLink,
  ProfileRaised,
  ProfileViolation,
} from "../api/types";
import { timeAgo } from "./proposals";

/**
 * Pure helpers for development profiles (docs/LEARNING_SUITE.md §3): a profile for display,
 * where each value came from, and the editor's form ⇄ the API's write body. The profile editors
 * (project and task) and the admin card render what these return.
 */

export const LEVELS = ["light", "medium", "heavy"] as const;

/** The fields only a project's planners change (the floor). */
export const FLOOR_FIELDS = ["minimum", "required"] as const;

/** Whether the link reads as connected. A missing answer (the gate off, a 403) is standalone. */
export function isConnected(link: Pick<LearningSuiteLink, "mode"> | null | undefined): boolean {
  return link?.mode === "connected";
}

/** Why canopy works alone, in words. */
export function standaloneReason(reason: string | null | undefined): string {
  switch (reason) {
    case "gate_off":
      return "The learning-suite link is switched off in Feature gates.";
    case "link_off":
      return "An admin has not connected the learning suite.";
    default:
      return "canopy works alone.";
  }
}

/** "a, b  c,,a" → ["a", "b", "c"]: names split on commas and spaces, each once. */
export function parseNames(text: string): string[] {
  const out: string[] = [];
  for (const raw of text.split(/[\s,]+/)) {
    const name = raw.trim();
    if (name && !out.includes(name)) out.push(name);
  }
  return out;
}

/** "review=heavy, verify=heavy" → {review: "heavy", verify: "heavy"}; null when an entry is
 *  not `stage=level` (the editor says so instead of sending it). */
export function parseStages(text: string): Record<string, string> | null {
  const out: Record<string, string> = {};
  for (const entry of text.split(/[\s,]+/).filter(Boolean)) {
    const [stage, level, extra] = entry.split("=");
    if (!stage || !level || extra !== undefined) return null;
    out[stage.trim()] = level.trim();
  }
  return out;
}

export function formatStages(stages: Record<string, string> | null | undefined): string {
  return Object.entries(stages ?? {})
    .map(([stage, level]) => `${stage}=${level}`)
    .join(", ");
}

/** A floor: a plain level ("medium"), or a level per stage ("review=heavy"). */
export function parseMinimum(text: string): string | Record<string, string> | null {
  const trimmed = text.trim();
  if (!trimmed) return null;
  return trimmed.includes("=") ? parseStages(trimmed) : trimmed;
}

export function formatMinimum(minimum: DevProfile["minimum"] | null | undefined): string {
  if (minimum == null) return "";
  return typeof minimum === "string" ? minimum : formatStages(minimum);
}

/** What the editor's inputs hold: every field as text. */
export interface ProfileForm {
  effort: string;
  stages: string;
  kits: string;
  skip: string;
  lead: string;
  minimum: string;
  required: string;
  verify_on: string;
  note: string;
}

export function toForm(profile: DevProfile | null | undefined): ProfileForm {
  const p = profile ?? {};
  return {
    effort: p.effort ?? "",
    stages: formatStages(p.stages),
    kits: (p.kits ?? []).join(", "),
    skip: (p.skip ?? []).join(", "),
    lead: p.lead ?? "",
    minimum: formatMinimum(p.minimum),
    required: (p.required ?? []).join(", "),
    verify_on: (p.verify_on ?? []).join(", "),
    note: p.note ?? "",
  };
}

export interface FormResult {
  /** the write body: only the fields that changed; null clears one */
  body: DevProfileWrite;
  /** inputs the editor could not read */
  problems: string[];
}

function sameValue(a: unknown, b: unknown): boolean {
  return JSON.stringify(a ?? null) === JSON.stringify(b ?? null);
}

/** The write a form makes against the stored profile: only the fields the person changed (their
 *  text differs from what was loaded, and so does the value), each set whole, an emptied one
 *  cleared. A field left as loaded is never sent, so a stored empty list (`kits: []`, no kits;
 *  `verify_on: []`) stays as it is; an emptied kits input reads as unset (every kit the suite's
 *  routing picks). The floor's fields are left out when the editor may not change them. */
export function formToWrite(
  form: ProfileForm,
  original: DevProfile | null | undefined,
  options: { floor: boolean }
): FormResult {
  const before = original ?? {};
  const loaded = toForm(original);
  const changed = (key: keyof ProfileForm) => form[key] !== loaded[key];
  const problems: string[] = [];
  const list = (text: string) => {
    const names = parseNames(text);
    return names.length ? names : null;
  };
  const stages = parseStages(form.stages);
  if (stages === null && changed("stages")) {
    problems.push("Stages: write each as stage=level, e.g. review=heavy.");
  }
  const minimum = parseMinimum(form.minimum);
  if (form.minimum.trim() && minimum === null && changed("minimum")) {
    problems.push("Floor: a level, or stage=level entries.");
  }
  const next: DevProfileWrite = {
    effort: form.effort.trim() || null,
    stages: stages && Object.keys(stages).length ? stages : null,
    kits: list(form.kits),
    skip: list(form.skip),
    lead: form.lead.trim() || null,
    verify_on: list(form.verify_on),
    note: form.note.trim() || null,
  };
  if (options.floor) {
    next.minimum = minimum;
    next.required = list(form.required);
  }
  const body: DevProfileWrite = {};
  for (const [key, value] of Object.entries(next) as [keyof ProfileForm & keyof DevProfile, unknown][]) {
    if (changed(key) && !sameValue(value, before[key])) {
      (body as Record<string, unknown>)[key] = value;
    }
  }
  return { body, problems };
}

/** "project PAY": the level a value came from, with that layer's key. */
export function fromText(read: Pick<EffectiveProfileRead, "layers">, level: string | undefined): string {
  if (!level) return "";
  const layer = read.layers.find((l) => l.level === level);
  return layer ? `${level} ${layer.key}` : level;
}

export interface ProfileRow {
  label: string;
  value: string;
  from: string;
  /** a floor's row (shown apart: people set it) */
  floor: boolean;
}

/** The effective profile as rows a panel lists, each with where it came from. Unset values
 *  read as the suite's defaults. */
export function effectiveRows(read: EffectiveProfileRead): ProfileRow[] {
  const e = read.effective;
  const from = (key: string) => fromText(read, read.from[key]);
  const rows: ProfileRow[] = [
    { label: "Effort", value: e.effort ?? "medium (the suite's default)", from: from("effort"), floor: false },
  ];
  for (const [stage, level] of Object.entries(e.stages ?? {})) {
    rows.push({ label: `Effort at ${stage}`, value: level, from: from(`stages.${stage}`), floor: false });
  }
  rows.push({
    label: "Kits",
    value: e.kits === null ? "every kit the suite picks" : e.kits.length ? e.kits.join(", ") : "none",
    from: from("kits"),
    floor: false,
  });
  if (e.lead) rows.push({ label: "Lead kit", value: e.lead, from: from("lead"), floor: false });
  if (e.skip.length) {
    rows.push({
      label: "Left out",
      value: e.skip.join(", "),
      from: [...new Set(e.skip.map((name) => from(`skip.${name}`)).filter(Boolean))].join(", "),
      floor: false,
    });
  }
  if (e.verify_on) {
    rows.push({ label: "Verify runs on", value: e.verify_on.join(", "), from: from("verify_on"), floor: false });
  }
  if (e.minimum) rows.push({ label: "Floor", value: e.minimum, from: from("minimum"), floor: true });
  for (const [stage, level] of Object.entries(e.minimum_stages ?? {})) {
    rows.push({
      label: `Floor at ${stage}`,
      value: level,
      from: from(`minimum_stages.${stage}`),
      floor: true,
    });
  }
  if (e.required.length) {
    rows.push({
      label: "Never skipped",
      value: e.required.join(", "),
      from: [...new Set(e.required.map((name) => from(`required.${name}`)).filter(Boolean))].join(", "),
      floor: true,
    });
  }
  return rows;
}

function shown(value: unknown): string {
  if (value == null) return "unset";
  if (Array.isArray(value)) return value.length ? value.join(", ") : "none";
  return String(value);
}

function fieldWords(field: string, stage: string | null): string {
  const name: Record<string, string> = {
    effort: "Effort",
    stages: "Effort",
    kits: "The kits",
    skip: "Leaving out",
  };
  const base = name[field] ?? field;
  return stage ? `${base} at ${stage}` : base;
}

/** "Effort light at task PAY-43 is below the floor medium set at project PAY." */
export function violationText(
  v: ProfileViolation,
  read?: Pick<EffectiveProfileRead, "layers">
): string {
  const at = (level: string) => (read ? fromText(read, level) : level);
  const what = fieldWords(v.field, v.stage);
  if (v.field === "kits") {
    return `${what} chosen at ${at(v.chosen_at)} leave out ${shown(v.floor)}, which ${at(v.floor_at)} requires.`;
  }
  if (v.field === "skip") {
    return `${what} ${shown(v.value)} at ${at(v.chosen_at)} skips what ${at(v.floor_at)} requires.`;
  }
  return `${what} ${shown(v.value)} at ${at(v.chosen_at)} is below the floor ${shown(v.floor)} set at ${at(v.floor_at)}.`;
}

/** "Effort raised from light to medium by the floor at project PAY." */
export function raisedText(r: ProfileRaised, read?: Pick<EffectiveProfileRead, "layers">): string {
  const at = read ? fromText(read, r.floor_at) : r.floor_at;
  const what = fieldWords(r.field, r.stage);
  if (r.field === "kits") return `${shown(r.to)} added to the kits by the floor at ${at}.`;
  if (r.field === "skip") return `${shown(r.value)} kept in by the floor at ${at}.`;
  return `${what} raised from ${shown(r.value)} to ${shown(r.to)} by the floor at ${at}.`;
}

/**
 * The vocabulary's last change, in a line ("" when there is none). A kit a handshake leaves out
 * is kept (bound in other sessions), so what was dropped is a lens a kit no longer lists, a list
 * name, or a kit no handshake has carried for the keep window. The versions show only when they
 * differ: two sessions at the same version can carry different kits.
 */
export function vocabularyChangeText(change: LearningSuiteLink["vocabulary_change"]): string {
  const lost = change.lost ?? [];
  const added = change.added ?? [];
  if (!lost.length && !added.length) return "";
  const parts = [];
  if (lost.length) parts.push(`dropped ${lost.join(", ")}`);
  if (added.length) parts.push(`added ${added.join(", ")}`);
  const versions =
    change.from_version && change.to_version && change.from_version !== change.to_version
      ? ` (${change.from_version} → ${change.to_version})`
      : "";
  return `The suite's vocabulary ${parts.join("; ")}${versions}.`;
}

/** How long canopy keeps a kit no handshake carries, when the API does not say. */
export const KIT_KEEP_DAYS = 30;

/**
 * The kits kept from earlier handshakes, in a line ("" when there are none): a kit bound in some
 * sessions only (on one machine, in one repository) stays in canopy's vocabulary until no
 * handshake has carried it for the keep window.
 */
export function keptKitsText(
  link: Pick<LearningSuiteLink, "kits_not_in_last_handshake" | "kit_keep_days">,
  now: Date = new Date()
): string {
  const kept = link.kits_not_in_last_handshake ?? [];
  if (!kept.length) return "";
  const days = link.kit_keep_days ?? KIT_KEEP_DAYS;
  const kits = kept.map(
    (k) => `${k.kit} (last seen ${timeAgo(k.last_seen, now)}${k.repo ? `, in ${k.repo}` : ""})`
  );
  return `Kits bound in other sessions, kept until ${days} days unseen: ${kits.join(", ")}.`;
}

/** A count of each kind of name the suite's vocabulary carries, for the admin card. */
export function vocabularySummary(vocabulary: Record<string, unknown>): string {
  const count = (key: string) => {
    const value = vocabulary[key];
    if (Array.isArray(value)) return value.length;
    if (value && typeof value === "object") return Object.keys(value).length;
    return 0;
  };
  const parts = [
    ["kits", "kit"],
    ["concerns", "concern"],
    ["dimensions", "risk dimension"],
    ["sources", "source"],
  ]
    .map(([key, word]) => [count(key), word] as const)
    .filter(([n]) => n > 0)
    .map(([n, word]) => `${n} ${word}${n === 1 ? "" : "s"}`);
  return parts.length ? parts.join(" · ") : "no names yet";
}

/** A profile as stored at one scope, as rows (only the fields it sets). */
export function ownRows(profile: DevProfile | null | undefined): ProfileRow[] {
  const p = profile ?? {};
  const rows: ProfileRow[] = [];
  const add = (label: string, value: string, floor = false) =>
    rows.push({ label, value, from: "", floor });
  if (p.effort) add("Effort", p.effort);
  if (p.stages && Object.keys(p.stages).length) add("Effort by stage", formatStages(p.stages));
  if (p.kits) add("Kits", p.kits.length ? p.kits.join(", ") : "none");
  if (p.lead) add("Lead kit", p.lead);
  if (p.skip?.length) add("Left out", p.skip.join(", "));
  if (p.verify_on?.length) add("Verify runs on", p.verify_on.join(", "));
  if (p.minimum != null) add("Floor", formatMinimum(p.minimum), true);
  if (p.required?.length) add("Never skipped", p.required.join(", "), true);
  if (p.note) add("Why", p.note);
  return rows;
}

/** A value the API's schema refused (FastAPI's 422 list), in the editor's words. */
function schemaProblem(raw: unknown): { field?: string; value?: unknown; problem?: string } {
  const e = (raw ?? {}) as { loc?: unknown; msg?: unknown; input?: unknown; type?: unknown };
  const loc = Array.isArray(e.loc) ? e.loc.filter((part) => part !== "body") : [];
  return {
    field: loc.join(".") || undefined,
    value: e.input,
    problem:
      e.type === "string_pattern_mismatch"
        ? "use letters, digits, . _ and - (a path or component also / * @ +), at most 200"
        : typeof e.msg === "string"
          ? e.msg
          : undefined,
  };
}

/** What a refused profile write says: its message, and the violations or problems it lists. */
export function refusalDetail(error: unknown): {
  message: string;
  violations: ProfileViolation[];
  problems: { field?: string; value?: unknown; problem?: string }[];
} {
  const raw = error instanceof Error ? error.message : String(error ?? "");
  try {
    const detail = (JSON.parse(raw) as { detail?: unknown }).detail;
    if (typeof detail === "string") return { message: detail, violations: [], problems: [] };
    if (Array.isArray(detail)) {
      return {
        message: "The profile holds values canopy does not take; nothing was saved.",
        violations: [],
        problems: detail.map(schemaProblem),
      };
    }
    if (detail && typeof detail === "object") {
      const d = detail as { message?: unknown; violations?: unknown; problems?: unknown };
      return {
        message: typeof d.message === "string" ? d.message : raw,
        violations: Array.isArray(d.violations) ? (d.violations as ProfileViolation[]) : [],
        problems: Array.isArray(d.problems)
          ? (d.problems as { field?: string; value?: unknown; problem?: string }[])
          : [],
      };
    }
  } catch {
    // not JSON — fall through
  }
  return { message: raw, violations: [], problems: [] };
}
