import type { TaskArtifact } from "../api/types";
import {
  criteriaMissingText,
  criteriaOf,
  criteriaSummary,
  criterionLine,
  reviewedCommit,
  unmetLine,
} from "../lib/execution";

/**
 * A review's verdict per acceptance criterion, on the task drawer and the gate page: a one-line
 * count that opens to each criterion with its text, a warning when the verdict passed one that
 * isn't met, and the commit the reviewer named. These are the review's words; the spec's
 * criteria are unchanged.
 */
export default function ReviewCriteria({
  artifact,
  hasSpec,
}: {
  artifact: TaskArtifact;
  hasSpec: boolean;
}) {
  if (artifact.kind !== "review") return null;
  const list = criteriaOf(artifact.data);
  const unmet = unmetLine(artifact.verdict, list);
  const commit = reviewedCommit(artifact.data);
  const missing = criteriaMissingText(artifact, hasSpec);
  if (list.length === 0 && !commit && !missing) return null;
  return (
    <div className="mt-1 space-y-1 text-xs text-slate-600">
      {list.length > 0 && (
        <details>
          <summary className="cursor-pointer">{criteriaSummary(list, artifact.must_not_judged)}</summary>
          <ul className="mt-1 space-y-1">
            {list.map((c) => (
              <li key={c.criterion_ref} className="break-words">
                {criterionLine(c)}
                {c.text && <span className="block text-slate-500">{c.text}</span>}
              </li>
            ))}
          </ul>
          <p className="mt-1 text-slate-500">
            These are this review's words. The spec's criteria are unchanged.
          </p>
        </details>
      )}
      {unmet && <p className="rounded bg-amber-50 px-2 py-1 text-amber-900">{unmet}</p>}
      {missing && <p className="text-slate-500">{missing}</p>}
      {commit && <p className="text-slate-500">{commit}</p>}
    </div>
  );
}
