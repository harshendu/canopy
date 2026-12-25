import type { ProjectAccess, UserRole } from "../api/types";
import { ANY_PLANNER, fewPlannersWarning, ownerNoLogin, planReasons } from "../lib/planAccess";

/** The project page's "Who can plan" list: each person and why, and a word when they are too few
 *  (USER_FLOWS §R6). */
export default function WhoCanPlan({
  access,
  id,
  role,
}: {
  access: ProjectAccess;
  id: string;
  /** the reader's */
  role: UserRole | undefined;
}) {
  const warning = fewPlannersWarning(access, role);
  const noLogin = ownerNoLogin(access);
  return (
    <section
      id={id}
      aria-label="Who can plan"
      className="space-y-2 rounded-lg border border-slate-200 bg-white px-4 py-3 text-sm text-slate-600"
    >
      <h2 className="font-medium text-slate-700">Who can plan</h2>
      {access.any_planner && <p>{ANY_PLANNER}</p>}
      {access.planners.length > 0 && (
        <ul className="space-y-1">
          {access.planners.map((p, i) => (
            <li key={i}>
              <span className="font-medium text-slate-700">{p.name}</span>{" "}
              <span className="text-slate-500">· {planReasons(p)}</span>
            </li>
          ))}
        </ul>
      )}
      {noLogin && <p>{noLogin}</p>}
      {warning && <p className="text-amber-800">{warning}</p>}
      {access.planner_count > 0 && <p className="text-xs text-slate-500">Admins can plan too.</p>}
    </section>
  );
}
