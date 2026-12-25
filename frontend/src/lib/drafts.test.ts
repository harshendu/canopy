import { describe, expect, it } from "vitest";

import type { TrackerBinding, TrackerCapabilities } from "../api/types";
import {
  alreadyFinalized,
  dependencyLabel,
  finalizeBlocker,
  finalizeConfirm,
  finalizeLabel,
  finalizeModeOf,
  finalizeSplit,
  cardWaitLines,
  linkLines,
  linkNoteLines,
  profileLine,
  profileWords,
  storyChoices,
} from "./drafts";

const CAPS: TrackerCapabilities = {
  direct_read: true,
  hierarchy: true,
  status_categories: true,
  status_history: true,
  iterations: true,
  webhooks: true,
  create_items: true,
  update_items: true,
  estimates: true,
  oauth: true,
};

const fresh = { task_id: null, external_id: null };
const native = { task_id: 12, external_id: null };
const pushed = { task_id: null, external_id: "10001" };

describe("finalize mode + split", () => {
  it("follows the project's tracking mode", () => {
    expect(finalizeModeOf({ mode: "native" })).toBe("native");
    expect(finalizeModeOf({ mode: "mirrored" })).toBe("tracker");
  });

  it("counts what already exists in this mode as an update", () => {
    expect(alreadyFinalized(native, "native")).toBe(true);
    expect(alreadyFinalized(native, "tracker")).toBe(false);
    expect(alreadyFinalized(pushed, "tracker")).toBe(true);
    expect(alreadyFinalized(pushed, "native")).toBe(false);
    expect(finalizeSplit([fresh, native, pushed], "native")).toEqual({ creates: 2, updates: 1 });
    expect(finalizeSplit([fresh, native, pushed], "tracker")).toEqual({ creates: 2, updates: 1 });
    expect(finalizeSplit([], "native")).toEqual({ creates: 0, updates: 0 });
  });
});

describe("finalize wording", () => {
  it("creates until everything exists, then updates", () => {
    expect(finalizeLabel("native", "Jira", { creates: 2, updates: 1 })).toBe("Create tasks");
    expect(finalizeLabel("native", "Jira", { creates: 0, updates: 3 })).toBe("Update tasks");
    expect(finalizeLabel("tracker", "Linear", { creates: 1, updates: 0 })).toBe("Create Linear tickets");
    expect(finalizeLabel("tracker", "Jira", { creates: 0, updates: 2 })).toBe("Update Jira tickets");
    expect(finalizeLabel("tracker", "Jira", { creates: 0, updates: 0 })).toBe("Create Jira tickets");
  });

  it("states the split before the write", () => {
    const nativeMsg = finalizeConfirm("Q3 plan", "native", "", { creates: 1, updates: 2 });
    expect(nativeMsg).toContain("• create 1 new task\n");
    expect(nativeMsg).toContain("• update 2 existing tasks");
    expect(nativeMsg).toContain("replans");
    const trackerMsg = finalizeConfirm("Q3 plan", "tracker", "Jira", { creates: 3, updates: 0 });
    expect(trackerMsg.startsWith("Push “Q3 plan” to Jira?")).toBe(true);
    expect(trackerMsg).toContain("• create 3 new tickets");
    expect(trackerMsg).toContain("never status");
    expect(trackerMsg).not.toContain("floor");
    // The floors the finalise writes as the person, stated before it does.
    expect(finalizeConfirm("Q3 plan", "native", "", { creates: 2, updates: 0 }, 1)).toContain(
      "• give 1 task the floor its draft task shows\n",
    );
  });
});

describe("a draft task's profile", () => {
  it("sets the floor apart from the rest", () => {
    const profile = { effort: "heavy", minimum: "heavy", required: ["security", "privacy"], kits: [], note: "Refunds" };
    expect(profileWords(profile)).toEqual({
      floor: "minimum heavy · required security, privacy",
      rest: "effort heavy · note “Refunds”",
    });
    expect(profileWords({ minimum: { build: "heavy", review: "medium" } })).toEqual({
      floor: "minimum build heavy, review medium",
      rest: null,
    });
    expect(profileWords({ effort: "light", stages: ["build", "review"] })).toEqual({
      floor: null,
      rest: "effort light · stages build, review",
    });
    expect(profileWords(null)).toEqual({ floor: null, rest: null });
    expect(profileLine(profile)).toBe("floor: minimum heavy · required security, privacy; effort heavy · note “Refunds”");
    expect(profileLine({})).toBe("empty");
  });
});

describe("finalizeBlocker", () => {
  const binding: TrackerBinding = {
    id: 1,
    connection_id: 1,
    connection_name: "Jira Cloud",
    provider: "jira",
    label: "Jira",
    scope_kind: "project",
    scope: { project_key: "SHOP" },
    mapping: {},
    status_map: [],
    sync_iterations: false,
    active: true,
    last_synced_at: null,
    detached_at: null,
    created_at: "2026-11-01T09:00:00",
  };
  const bound = { binding };
  const conn = { write_strategy: "direct" as const, authorized: true, user_connected: false };

  it("never blocks a native finalise", () => {
    expect(
      finalizeBlocker({ mode: "native", tracking: { binding: null }, trackerLabel: "", capabilities: null, connection: null }),
    ).toBeNull();
  });

  it("needs a binding, item creation, direct writes and a credential", () => {
    const input = { mode: "tracker" as const, tracking: bound, trackerLabel: "Jira", capabilities: CAPS, connection: conn };
    expect(finalizeBlocker(input)).toBeNull();
    expect(finalizeBlocker({ ...input, tracking: { binding: null } })).toMatchObject({
      fix: "tracking",
      message: expect.stringContaining("no tracker bound"),
    });
    expect(finalizeBlocker({ ...input, capabilities: { ...CAPS, create_items: false } })).toMatchObject({
      fix: null,
      message: expect.stringContaining("can't create items"),
    });
    expect(finalizeBlocker({ ...input, connection: { ...conn, write_strategy: "mcp" } })?.message).toContain("via Claude");
    expect(finalizeBlocker({ ...input, connection: { ...conn, write_strategy: "disabled" } })).toEqual({
      message: "Jira writes are disabled by integration policy.",
      fix: null,
    });
    expect(finalizeBlocker({ ...input, connection: { ...conn, authorized: false } })).toEqual({
      message: "The Jira connection isn't authorized yet.",
      fix: "connectors",
    });
    expect(finalizeBlocker({ ...input, connection: { ...conn, authorized: false, user_connected: true } })).toBeNull();
    // Unknown connection (integrations off): the server decides.
    expect(finalizeBlocker({ ...input, connection: null })).toBeNull();
  });
});

describe("dependencies, links and stories", () => {
  const names = new Map([
    [1, "Export"],
    [2, "Email"],
  ]);

  it("words a dependency with its type and lag", () => {
    expect(dependencyLabel({ predecessor_id: 1, successor_id: 2, type: "FS", lag: 0 }, names)).toBe(
      "Export → Email (FS)",
    );
    expect(dependencyLabel({ predecessor_id: 1, successor_id: 2, type: "SS", lag: 2 }, names)).toBe(
      "Export → Email (SS +2d)",
    );
    expect(dependencyLabel({ predecessor_id: 1, successor_id: 9, type: "FF", lag: -1 }, names)).toBe(
      "Export → #9 (FF −1d)",
    );
  });

  it("says what finalising linked, then what it did not", () => {
    const links = {
      stories: ["S-1 → PAY-1"],
      specs: 2,
      dependencies: 1,
      dependencies_updated: 2,
      profiles: 1,
      delegated: 2,
      intake: "on",
      notes: ["Email was not delegated: it is a summary."],
    };
    expect(linkLines(links)).toEqual([
      "Stories: S-1 → PAY-1",
      "1 dependency made",
      "2 dependencies brought up to date",
      "1 task profile written",
      "2 tasks delegated to agents",
      "The project's agent intake is on.",
      "Email was not delegated: it is a summary.",
    ]);
    expect(linkLines(null, true)).toEqual([
      "The tasks are delegated to agents when the sync brings them back.",
    ]);
    expect(linkLines(undefined)).toEqual([]);
    // What the delegated cards still wait for, and who does it, the shared waits once: a list
    // under one heading.
    const move = { code: "not_in_stage", what: "Move it to Ready", who: "a planner of the project" };
    const waits = [
      { task_id: 1, task_key: "PAY-1", waits: [move] },
      {
        task_id: 2,
        task_key: "PAY-2",
        waits: [move, { code: "waiting_on_dependencies", what: "Waits for PAY-1 first", who: null }],
      },
    ];
    expect(cardWaitLines(waits)).toEqual([
      "PAY-1 and PAY-2: Move it to Ready (a planner of the project)",
      "PAY-2: Waits for PAY-1 first",
    ]);
    expect(linkLines({ ...links, waits })).toEqual(linkLines(links));
    expect(cardWaitLines(undefined)).toEqual([]);
    // Each profile written, with its task and floor, when canopy lists them.
    const listed = {
      ...links,
      profiles: 2,
      applied_profiles: [
        { task_id: 41, task_key: "PAY-41", profile: { effort: "heavy", minimum: "heavy" } },
        { task_id: 42, task_key: null, profile: { effort: "light" } },
      ],
    };
    expect(linkLines(listed).slice(3, 5)).toEqual([
      "PAY-41's profile written: floor: minimum heavy; effort heavy",
      "Task #42's profile written: effort light",
    ]);
  });

  it("shows the notes the plan kept, newest first, with where each came from", () => {
    const notes = [
      { at: "2026-06-01T09:00:00", source: "finalise", text: "Email was not delegated: it is a summary." },
      { at: "2026-06-02T10:30:00", source: "sync", text: "1 task(s) not delegated: the agent work queue (ai.work_queue) is switched off." },
    ];
    expect(linkNoteLines(notes)).toEqual([
      "After a sync, 2026-06-02: 1 task(s) not delegated: the agent work queue (ai.work_queue) is switched off.",
      "At the finalise, 2026-06-01: Email was not delegated: it is a summary.",
    ]);
    expect(linkNoteLines(undefined)).toEqual([]);
  });

  it("offers the project's stories, marking those the plan already delivers", () => {
    const specs = [
      { title: "Refunds", stories: [{ id: 5, ref: "S-1", title: "Export" }, { id: 6, ref: "S-2", title: "Email" }] },
    ];
    expect(storyChoices(specs, [{ story_id: 6 }, { story_id: null }])).toEqual([
      { id: 5, label: "S-1 Export", taken: false },
      { id: 6, label: "S-2 Email", taken: true },
    ]);
    const two = [...specs, { title: "Search", stories: [{ id: 9, ref: "S-1", title: "Facets" }] }];
    expect(storyChoices(two, []).map((c) => c.label)).toEqual([
      "S-1 Export (Refunds)",
      "S-2 Email (Refunds)",
      "S-1 Facets (Search)",
    ]);
  });
});
