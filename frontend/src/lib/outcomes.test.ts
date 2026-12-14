import { describe, expect, it } from "vitest";

import { checkDue, checkText, todayIso } from "./outcomes";

describe("an outcome's check date", () => {
  const today = "2026-12-13";

  it("is due on its date and after, like the backend's alert", () => {
    expect(checkDue({ check_at: "2026-12-13", status: "on_track" }, today)).toBe(true);
    expect(checkDue({ check_at: "2026-12-01", status: "pending" }, today)).toBe(true);
    expect(checkDue({ check_at: "2026-12-14", status: "pending" }, today)).toBe(false);
    expect(checkDue({ check_at: null, status: "pending" }, today)).toBe(false);
    expect(checkDue({ status: "pending" }, today)).toBe(false);
  });

  it("is never due once a person settled the verdict", () => {
    expect(checkDue({ check_at: "2026-12-01", status: "validated" }, today)).toBe(false);
    expect(checkDue({ check_at: "2026-12-01", status: "invalidated" }, today)).toBe(false);
    expect(checkText({ check_at: "2026-12-01", status: "validated" }, today)).toBeNull();
  });

  it("says when", () => {
    expect(checkText({ check_at: "2027-01-05", status: "at_risk" }, today)).toBe("check by 2027-01-05");
    expect(checkText({ check_at: "2026-12-01", status: "at_risk" }, today)).toBe("check was due 2026-12-01");
    expect(checkText({ check_at: null, status: "at_risk" }, today)).toBeNull();
  });

  it("writes today as the UTC date, as the backend decides due", () => {
    expect(todayIso(new Date(Date.UTC(2026, 0, 5, 23, 30)))).toBe("2026-01-05");
    expect(todayIso(new Date(Date.UTC(2026, 0, 6, 0, 30)))).toBe("2026-01-06");
  });
});
