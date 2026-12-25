import type { ProjectAccess, ProjectPlanner, UserRole } from "../api/types";

/** What `/projects/{id}/access` says about who may plan a project, in the page's words
 *  (USER_FLOWS §R6). */
type Access = Pick<
  ProjectAccess,
  "planners" | "planner_count" | "any_planner" | "initiative_id" | "can_edit" | "owner_name" | "owner_has_login"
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

/** Why the project's owner is not among those who can plan it: they have no login. */
export function ownerNoLogin(access: Access): string | null {
  if (access.owner_has_login !== false) return null;
  return `The project’s owner, ${access.owner_name ?? "whoever it is"}, has no login, so they can’t plan it. An admin can link one on the Team page.`;
}

/** The warning when fewer than two people (admins aside) can plan the project; null otherwise.
 *  Whoever's session did the work may not approve it, so one planner is one too few. `role` is the reader's: the one
 *  planner is told "you". */
export function fewPlannersWarning(access: Access, role?: UserRole): string | null {
  if (access.planner_count >= 2) return null;
  if (access.planner_count === 0) return ONLY_ADMINS;
  const you = access.can_edit && role !== undefined && role !== "admin"; // admins aren't counted
  const who = you ? "you" : (access.planners[0]?.name ?? "one person");
  const fix = access.any_planner
    ? "Ask an admin to set an owner."
    : access.initiative_id != null
      ? "Ask an admin to add an initiative owner."
      : "Ask an admin to put the project in an initiative that has an owner.";
  return `Only ${who} can plan this project. If ${you ? "your" : "their"} own session did the work, only an admin may be left to approve it. ${fix}`;
}
