import type { IconName } from "../components/icons";

/**
 * The project cockpit's two-level navigation, kept pure (no React) so the grouping, feature-gating,
 * and `?tab=` deep-link resolution are unit-testable — `ProjectView` just renders what these return.
 *
 * The 24 leaf views map onto the backend's own feature domains (`app/services/features.py`:
 * planning / tracking / architecture / governance / integrations), plus an at-a-glance **Overview**
 * entry. Leaf keys are unchanged from the old flat tab bar, so every existing `?tab=<leaf>` deep
 * link (the preview drawer, the Drift Sentinel, shared URLs) keeps working and just auto-selects the
 * parent group.
 */

export type ProjectTab =
  | "gantt"
  | "board"
  | "specs"
  | "deps"
  | "capacity"
  | "decisions"
  | "docs"
  | "architecture"
  | "drift"
  | "roadmap"
  | "tracking"
  | "drafts"
  | "trackerlinks"
  | "burndown"
  | "delivery"
  | "risk"
  | "raid"
  | "retros"
  | "activity"
  | "agents"
  | "rules"
  | "notifications"
  | "repositories"
  | "lifecycle"
  | "knowledge";

export type ProjectGroupKey =
  | "overview"
  | "schedule"
  | "execution"
  | "architecture"
  | "governance"
  | "integrations";

export interface ProjectGroupDef {
  key: ProjectGroupKey;
  label: string;
  icon: IconName;
  /** Leaf views under this group, in display order. Empty for Overview (it is its own view). */
  tabs: ProjectTab[];
}

/** Top-level groups in display order. Overview first — it is the default entry surface. */
export const PROJECT_GROUPS: ProjectGroupDef[] = [
  { key: "overview", label: "Overview", icon: "overview", tabs: [] },
  { key: "schedule", label: "Schedule", icon: "gantt", tabs: ["gantt", "deps", "roadmap"] },
  {
    key: "execution",
    label: "Execution",
    icon: "board",
    // "lifecycle" is the feature board (docs/LEARNING_SUITE.md §4.8): features by stage, above
    // the stories the board moves.
    tabs: ["board", "lifecycle", "agents", "capacity", "delivery", "burndown", "activity"],
  },
  {
    key: "architecture",
    label: "Architecture",
    icon: "architecture",
    tabs: ["decisions", "architecture", "drift"],
  },
  {
    key: "governance",
    label: "Governance",
    // "risk" is the computed score dashboard; "raid" is the human-tracked risk register (a ledger)
    // — two genuinely different jobs, split into two sub-views instead of stacked on one tab.
    icon: "governance",
    // "knowledge" is the learning suite's knowledge index (docs/LEARNING_SUITE.md §7): shown
    // only while the suite is connected.
    tabs: ["risk", "raid", "specs", "rules", "knowledge", "docs", "retros"],
  },
  {
    key: "integrations",
    label: "Integrations",
    icon: "links",
    // How the project is tracked (native or mirrored) is core to read, so the group never
    // vanishes; changing it is gated inside the view.
    // The repository map is core too (docs/LEARNING_SUITE.md §2.3): how a session finds the
    // project from a checkout, in either mode; the development profile joins it when connected.
    tabs: ["tracking", "repositories", "drafts", "trackerlinks", "notifications"],
  },
];

/** The feature gate each leaf sits behind (absent = core, always on). Mirrors the backend catalog. */
export const TAB_FEATURES: Partial<Record<ProjectTab, string>> = {
  board: "tracking.board",
  lifecycle: "planning.lifecycle",
  agents: "ai.work_queue",
  rules: "ai.stage_policy",
  notifications: "integrations.outbound",
  specs: "governance.specs",
  capacity: "tracking.capacity",
  decisions: "architecture",
  docs: "governance.docs",
  knowledge: "governance.docs",
  architecture: "architecture",
  drift: "architecture.drift",
  drafts: "planning.draft_plans",
  trackerlinks: "integrations",
  burndown: "tracking.burndown",
  delivery: "tracking.delivery",
  risk: "governance.risk",
  raid: "governance.risk", // the RAID register lives under the same gate as the computed score
  retros: "governance.retros",
};

export const TAB_LABELS: Record<ProjectTab, string> = {
  gantt: "Gantt",
  board: "Board",
  specs: "Specs",
  deps: "Dependencies",
  capacity: "Capacity",
  decisions: "Decisions",
  docs: "Docs",
  architecture: "Architecture",
  drift: "Drift",
  roadmap: "Roadmap",
  tracking: "Tracking",
  drafts: "Draft plans",
  trackerlinks: "Tracker links",
  burndown: "Burndown",
  delivery: "Delivery",
  risk: "Risk score",
  raid: "Risk register",
  retros: "Retros",
  activity: "Activity",
  agents: "Agents",
  rules: "Rules",
  notifications: "Notifications",
  repositories: "Repositories",
  lifecycle: "Features",
  knowledge: "Knowledge",
};

export const TAB_ICONS: Record<ProjectTab, IconName> = {
  gantt: "gantt",
  board: "board",
  specs: "specs",
  deps: "deps",
  capacity: "capacity",
  decisions: "decisions",
  docs: "docs",
  architecture: "architecture",
  drift: "drift",
  roadmap: "roadmap",
  tracking: "tracking",
  drafts: "drafts",
  trackerlinks: "links",
  burndown: "burndown",
  delivery: "delivery",
  risk: "risk",
  raid: "alerts", // register/ledger — a distinct mark from the score's gauge icon
  retros: "retros",
  activity: "activity",
  agents: "agent-setup",
  rules: "specs",
  notifications: "alerts",
  repositories: "links",
  lifecycle: "lifecycle",
  knowledge: "docs",
};

/**
 * A pseudo-gate the project view answers from the learning-suite link: on while the suite is
 * connected (which needs `integrations.learning_suite` on as well).
 */
export const SUITE_CONNECTED = "learning_suite.connected";

/** What a leaf needs beside its feature gate, all of it on. */
export const TAB_ALSO_NEEDS: Partial<Record<ProjectTab, string[]>> = {
  knowledge: [SUITE_CONNECTED],
};

/** Leaf view → the group it lives under (derived from PROJECT_GROUPS). */
export const TAB_GROUP: Record<ProjectTab, ProjectGroupKey> = (() => {
  const map: Partial<Record<ProjectTab, ProjectGroupKey>> = {};
  for (const group of PROJECT_GROUPS) {
    for (const tab of group.tabs) map[tab] = group.key;
  }
  return map as Record<ProjectTab, ProjectGroupKey>;
})();

export type IsFeatureOn = (feature: string) => boolean;

/** Whether a leaf view is enabled (its feature gate is on, or it is core). */
export function tabEnabled(tab: ProjectTab, isOn: IsFeatureOn): boolean {
  const gate = TAB_FEATURES[tab];
  return (gate === undefined || isOn(gate)) && (TAB_ALSO_NEEDS[tab] ?? []).every(isOn);
}

export interface VisibleGroup {
  group: ProjectGroupDef;
  /** The group's enabled leaf views, in display order. */
  tabs: ProjectTab[];
}

/**
 * The nav to render: Overview always, plus each group that still has at least one enabled leaf.
 * A whole group disappears when every one of its features is gated off — so the group headers
 * stay honest without hard-coding group-level gates (a group with a core child never vanishes).
 */
export function visibleProjectNav(isOn: IsFeatureOn): VisibleGroup[] {
  const out: VisibleGroup[] = [];
  for (const group of PROJECT_GROUPS) {
    if (group.key === "overview") {
      out.push({ group, tabs: [] });
      continue;
    }
    const tabs = group.tabs.filter((t) => tabEnabled(t, isOn));
    if (tabs.length > 0) out.push({ group, tabs });
  }
  return out;
}

export interface ResolvedTab {
  group: ProjectGroupKey;
  /** The active leaf, or null when the Overview is active. */
  tab: ProjectTab | null;
}

/**
 * Resolve a requested `?tab=` value (+ the effective feature map) into the active group + leaf.
 * A known (or aliased), enabled leaf selects that leaf and its parent group; anything else —
 * "overview", absent, unknown, or a gated-off leaf — falls back to the Overview (never a jarring
 * snap to the Gantt).
 */
export function resolveProjectTab(requested: string | null, isOn: IsFeatureOn): ResolvedTab {
  if (requested && Object.hasOwn(TAB_GROUP, requested)) {
    const tab = requested as ProjectTab;
    if (tabEnabled(tab, isOn)) return { group: TAB_GROUP[tab], tab };
  }
  return { group: "overview", tab: null };
}

/** The default (first enabled) leaf for a group — where a click on the group header lands. */
export function defaultTabForGroup(key: ProjectGroupKey, isOn: IsFeatureOn): ProjectTab | null {
  const group = PROJECT_GROUPS.find((g) => g.key === key);
  if (!group) return null;
  return group.tabs.find((t) => tabEnabled(t, isOn)) ?? null;
}
