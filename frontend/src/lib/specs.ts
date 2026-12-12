/**
 * Requirements as records (docs/LEARNING_SUITE.md §5, USER_FLOWS §W), kept pure: a spec's
 * criteria under their stories with the feature-wide ones last, who set a verdict, and a
 * criterion's history in words.
 */
import type { CriterionEvent, SpecCriterion, SpecStory } from "../api/types";

/** What grouping needs of a story and a criterion: a spec's detail and a feature's cockpit
 *  both carry it. */
export interface StoryLike {
  id: number;
  ref: string;
  title: string;
}
export interface CriterionLike {
  story_id?: number | null;
}

export interface CriteriaGroup<S extends StoryLike = SpecStory, C extends CriterionLike = SpecCriterion> {
  /** null: the feature-wide criteria of a spec with stories, or every criterion of one without. */
  story: S | null;
  criteria: C[];
}

/** Each story with its criteria, in the stories' order, then the feature-wide criteria (a
 *  criterion naming no story, or a story not on the spec). A spec without stories has one
 *  group; a story without criteria keeps its (empty) group, so the gap shows. */
export function groupCriteria<S extends StoryLike, C extends CriterionLike>(
  stories: readonly S[],
  criteria: readonly C[],
): CriteriaGroup<S, C>[] {
  if (stories.length === 0) return criteria.length > 0 ? [{ story: null, criteria: [...criteria] }] : [];
  const known = new Set(stories.map((s) => s.id));
  const groups: CriteriaGroup<S, C>[] = stories.map((story) => ({
    story,
    criteria: criteria.filter((c) => c.story_id === story.id),
  }));
  const wide = criteria.filter((c) => c.story_id == null || !known.has(c.story_id));
  if (wide.length > 0) groups.push({ story: null, criteria: wide });
  return groups;
}

/** A group's heading: "S-2 Export refunds", "Feature-wide", or none (a spec without stories). */
export function groupHeading(group: CriteriaGroup<StoryLike, CriterionLike>, hasStories: boolean): string | null {
  if (group.story) return `${group.story.ref} ${group.story.title}`;
  return hasStories ? "Feature-wide" : null;
}

const ACTORS: Record<string, string> = { human: "a person", agent: "a session", system: "canopy" };

/** Who made a change, in words (a session acts for the person whose token it holds). */
export function actorWord(kind: string | null | undefined): string {
  return ACTORS[kind ?? ""] ?? "someone";
}

/** The day of a naive UTC timestamp, as canopy stores them: "2026-12-11". */
export function dayOf(at: string): string {
  return at.slice(0, 10);
}

/** "met by a session on 2026-12-11": who set the verdict, and when (null until one is set). */
export function verdictBy(
  c: Pick<SpecCriterion, "status" | "verified_at" | "verified_by_kind">,
): string | null {
  if (!c.verified_at) return null;
  return `${c.status} by ${actorWord(c.verified_by_kind)} on ${dayOf(c.verified_at)}`;
}

/** One change of a verdict: "open → met · a session · 2026-12-11 · V-3, V-4" (evidence only,
 *  when the verdict stayed: "met (evidence) · …"). */
export function eventLine(e: CriterionEvent): string {
  const move =
    e.from_status && e.from_status !== e.to_status
      ? `${e.from_status} → ${e.to_status}`
      : e.from_status === e.to_status
        ? `${e.to_status} (evidence)`
        : e.to_status;
  const parts = [move, actorWord(e.actor_kind), dayOf(e.at)];
  if (e.source === "seed") parts.push("seeded");
  if (e.source === "qa_report") parts.push("from a QA report");
  if (e.case_refs && e.case_refs.length > 0) parts.push(e.case_refs.join(", "));
  return parts.join(" · ");
}

/** A criterion's evidence as a spec's bundle carries it, in words: its note (cut to 280
 *  characters there, so "…" ends a cut one) and how many case references it names. */
export function evidenceWords(
  c: Pick<SpecCriterion, "evidence_note" | "evidence_note_cut" | "case_refs" | "case_refs_count">,
): string | null {
  const parts: string[] = [];
  if (c.evidence_note) parts.push(c.evidence_note_cut ? `${c.evidence_note}…` : c.evidence_note);
  const cases = c.case_refs_count ?? c.case_refs?.length ?? 0;
  if (cases > 0) parts.push(`${cases} case${cases === 1 ? "" : "s"}`);
  return parts.length > 0 ? parts.join(" · ") : null;
}

/** How many criteria do not yet say where the design meets them (`criteria_mapped`). */
export function unmappedCount(criteria: readonly Pick<SpecCriterion, "design_ref">[]): number {
  return criteria.filter((c) => !(c.design_ref ?? "").trim()).length;
}

/** The stories without a criterion of their own (`stories_have_criteria`), by reference. */
export function storiesWithoutCriteria(groups: readonly CriteriaGroup<StoryLike, CriterionLike>[]): string[] {
  return groups.flatMap((g) => (g.story && g.criteria.length === 0 ? [g.story.ref] : []));
}
