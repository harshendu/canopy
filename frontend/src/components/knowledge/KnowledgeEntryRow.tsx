import type { KnowledgeEntry } from "../../api/types";
import { countsText, scopeText, shareChip, stateBadge, targetText } from "../../lib/knowledge";
import { httpUrl } from "../../lib/traceability";

/** Who sees an entry ("only you", "shared by …"); nothing where its home document says it. */
export function ShareChip({
  entry,
  className = "",
}: {
  entry: Parameters<typeof shareChip>[0];
  className?: string;
}) {
  const chip = shareChip(entry);
  if (!chip) return null;
  return (
    <span title={chip.title} className={`rounded px-1.5 py-0.5 text-xs ${chip.tone} ${className}`}>
      {chip.label}
    </span>
  );
}

/**
 * One knowledge-index entry: its title (a link to where it lives in the suite), its reference,
 * level, state and counts. The text itself stays in the suite (docs/LEARNING_SUITE.md §7).
 */
export default function KnowledgeEntryRow({
  entry,
  componentNames,
  adrLabel,
  showScope = true,
}: {
  entry: KnowledgeEntry;
  componentNames?: string[];
  adrLabel?: string;
  showScope?: boolean;
}) {
  const href = httpUrl(entry.home_url);
  const badge = stateBadge(entry);
  const counts = countsText(entry.counts);
  return (
    <li className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 py-1.5 text-sm">
      {href ? (
        <a href={href} target="_blank" rel="noreferrer" className="text-canopy-700 hover:underline">
          {entry.title}
        </a>
      ) : (
        <span className="text-slate-800">{entry.title}</span>
      )}
      <code className="text-xs text-slate-400">{entry.ref}</code>
      {entry.level && (
        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-600">{entry.level}</span>
      )}
      {badge && (
        <span title={badge.title} className={`rounded px-1.5 py-0.5 text-xs ${badge.tone}`}>
          {badge.label}
        </span>
      )}
      <ShareChip entry={entry} />
      {counts && <span className="text-xs text-slate-500">{counts}</span>}
      {entry.targets.length > 0 && (
        <span className="text-xs text-slate-500">runs: {entry.targets.map(targetText).join(" · ")}</span>
      )}
      {adrLabel && <span className="text-xs text-slate-500">from {adrLabel}</span>}
      {componentNames && componentNames.length > 0 && (
        <span className="text-xs text-slate-500">· {componentNames.join(", ")}</span>
      )}
      {showScope && <span className="ml-auto text-xs text-slate-400">{scopeText(entry)}</span>}
    </li>
  );
}
