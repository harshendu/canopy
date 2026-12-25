import type { ProjectAccess, ProjectPlanner } from "../api/types";

/** What `/projects/{id}/access` says about who may plan a project, in the page's words
 *  (USER_FLOWS §R6). */
type Access = Pick<
  ProjectAccess,
  "planners" | "planner_count" | "any_planner" | "initiative_id"
>;

const REASONS: Record<string, string> = {
  project_owner: "project owner",
  initiative_owner: "initiative owner",
  team_director: "team director",
};

export const ANY_PLANNER =
  "No owner is set, so any architect or engineering manager can plan this project.";
export const ONLY_ADMINS = "Only admins can plan this project.";

/** Why someone may plan: "project owner, initiative owner". */
export function planReasons(planner: ProjectPlanner): string {
  return planner.reasons.map((r) => REASONS[r] ?? r.replace(/_/g, " ")).join(", ");
}

/** Who plans here, for someone who does not: one sentence. */
export function plannedBy(access: Access): string {
  if (access.any_planner) return ANY_PLANNER;
  const people = access.planners.map((p) => `${p.name} (${planReasons(p)})`);
  if (people.length === 0) return ONLY_ADMINS;
  const last = people.pop() ?? "";
  return `Planning changes here are made by ${people.length ? `${people.join(", ")} and ${last}` : last}.`;
}

/** The warning when fewer than two people (admins aside) can plan the project; null otherwise.
 *  Whoever's session did the work may not approve it, so one planner is one too few. */
export function fewPlannersWarning(access: Access): string | null {
  if (access.planner_count >= 2) return null;
  if (access.planner_count === 0) return ONLY_ADMINS;
  const who = access.planners[0]?.name;
  const fix = access.any_planner
    ? "Ask an admin to set an owner."
    : access.initiative_id != null
      ? "Ask an admin to add an initiative owner."
      : "Ask an admin to put the project in an initiative that has an owner.";
  return `Only ${who ?? "one person"} can plan this project. If their own session did the work, only an admin may be left to approve it. ${fix}`;
}
