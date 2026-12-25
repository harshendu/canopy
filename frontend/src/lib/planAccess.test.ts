import { describe, expect, it } from "vitest";

import { ANY_PLANNER, ONLY_ADMINS, fewPlannersWarning, ownerNoLogin, plannedBy } from "./planAccess";

const YARA = { name: "Yara Haddad", reasons: ["project_owner"] };
const OLIVER = { name: "Oliver Grant", reasons: ["initiative_owner", "team_director"] };
const access = (planners: (typeof YARA)[], over = {}) => ({
  planners,
  planner_count: planners.length,
  any_planner: false,
  initiative_id: 1 as number | null,
  can_edit: false,
  owner_name: "Yara Haddad" as string | null,
  owner_has_login: true as boolean | null,
  ...over,
});

describe("who can plan a project", () => {
  it("names people with their reasons", () => {
    expect(plannedBy(access([YARA]))).toBe(
      "Planning changes here are made by Yara Haddad (project owner).",
    );
    expect(plannedBy(access([YARA, OLIVER]))).toBe(
      "Planning changes here are made by Yara Haddad (project owner) and Oliver Grant (initiative owner, team director).",
    );
  });

  it("says when nobody governs it, or only admins can", () => {
    expect(plannedBy(access([], { any_planner: true, planner_count: 4 }))).toBe(ANY_PLANNER);
    expect(plannedBy(access([]))).toBe(ONLY_ADMINS);
  });

  it("warns when fewer than two people can", () => {
    expect(fewPlannersWarning(access([YARA, OLIVER]))).toBeNull();
    expect(fewPlannersWarning(access([], { any_planner: true, planner_count: 2 }))).toBeNull();
    expect(fewPlannersWarning(access([]))).toBe(ONLY_ADMINS);
    expect(fewPlannersWarning(access([YARA]))).toBe(
      "Only Yara Haddad can plan this project. If their own session did the work, only an admin may be left to approve it. Ask an admin to add an initiative owner.",
    );
    expect(fewPlannersWarning(access([YARA], { initiative_id: null }))).toContain(
      "put the project in an initiative that has an owner",
    );
    expect(fewPlannersWarning(access([], { any_planner: true, planner_count: 1 }))).toMatch(
      /^Only one person can plan this project\..*set an owner\.$/,
    );
  });

  it("calls the one planner you, and names them to anyone else, an admin included", () => {
    const mine = access([YARA], { can_edit: true });
    expect(fewPlannersWarning(mine, "engineer")).toBe(
      "Only you can plan this project. If your own session did the work, only an admin may be left to approve it. Ask an admin to add an initiative owner.",
    );
    expect(fewPlannersWarning(mine, "admin")).toMatch(/^Only Yara Haddad can plan/);
    expect(fewPlannersWarning(access([YARA]), "architect")).toMatch(/^Only Yara Haddad can plan/);
  });

  it("says when the project's owner has no login", () => {
    expect(ownerNoLogin(access([OLIVER], { owner_has_login: false }))).toBe(
      "The project’s owner, Yara Haddad, has no login, so they can’t plan it. An admin can link one on the Team page.",
    );
    expect(ownerNoLogin(access([YARA]))).toBeNull();
    expect(ownerNoLogin(access([], { owner_name: null, owner_has_login: null }))).toBeNull();
  });
});
