// An outcome's check date (docs/LEARNING_SUITE.md §8, USER_FLOWS §Y): when to measure the bet
// and decide its verdict. Mirrors the backend's `outcome_check_due` alert
// (app/services/alerts.py:outcome_alerts) so the panel and the alerts agree.
import type { Outcome, OutcomeStatus } from "../api/types";

const SETTLED: readonly OutcomeStatus[] = ["validated", "invalidated"];

/** Today as YYYY-MM-DD in local time — the form `check_at` and `<input type="date">` use. */
export function todayIso(now: Date = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

/** Whether the check has come (on or after its date) while the verdict is not settled. */
export function checkDue(o: Pick<Outcome, "check_at" | "status">, today: string): boolean {
  return Boolean(o.check_at) && (o.check_at as string) <= today && !SETTLED.includes(o.status);
}

/** "check by 2026-09-01", "check was due 2026-09-01", or null with no date or a settled verdict. */
export function checkText(o: Pick<Outcome, "check_at" | "status">, today: string): string | null {
  if (!o.check_at || SETTLED.includes(o.status)) return null;
  return checkDue(o, today) ? `check was due ${o.check_at}` : `check by ${o.check_at}`;
}
