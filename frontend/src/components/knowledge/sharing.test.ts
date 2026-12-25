import { createElement } from "react";
import { renderToString } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import { ApiError } from "../../api/client";
import type {
  ComponentKnowledge,
  FeatureTrace,
  KnowledgeEntry,
  KnowledgeIndex,
  KnowledgeIndexTitle,
  KnowledgeList,
} from "../../api/types";
import {
  actionFor,
  afterRefusal,
  listedIndexes,
  noticeText,
  shareBody,
  shareRefusalText,
  sharedNotice,
  sharingRow,
  stopConfirm,
  stoppedNotice,
} from "../../lib/knowledge";
import { wrapFocus } from "../../lib/useDialogFocus";
import FeatureTraceability from "../lifecycle/FeatureTraceability";
import ComponentKnowledgePanel from "./ComponentKnowledgePanel";
import KnowledgeSharing, { SharingSection } from "./KnowledgeSharing";
import KnowledgeTab from "./KnowledgeTab";
import ShareIndexDialog from "./ShareIndexDialog";

// Sharing your own knowledge index (spec 2026-12-22-high-gaps-design §6.4): the Sharing section's
// row states, the share dialog, the stop confirm and the chips on every row an entry shows in.

const AT = "2026-12-20T12:00:00";
/** A date as the screens write it (the API's times are naive UTC). */
const day = (iso: string): string =>
  new Date(`${iso}Z`).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });

const SHEET = "https://docs.google.com/spreadsheets/d/abc/edit#gid=0";

function title(over: Partial<KnowledgeIndexTitle>): KnowledgeIndexTitle {
  return {
    ref: "lesson:refunds-retry",
    kind: "lesson",
    title: "Retry a refund with its idempotency key",
    state: "active",
    home_url: SHEET,
    targets: [],
    ...over,
  };
}

function index(over: Partial<KnowledgeIndex>): KnowledgeIndex {
  return {
    index_key: "k1",
    scope_label: "example-shop/checkout",
    owner: "Rahul Iyer",
    yours: true,
    shared: false,
    share_id: null,
    shared_at: null,
    stopped_at: null,
    stopped_by: null,
    stopped_by_owner: false,
    entries: 3,
    titles: [title({})],
    digest: "d1",
    can_share: true,
    can_stop: false,
    paused: false,
    ...over,
  };
}

const LEO = index({
  index_key: "k2",
  owner: "Leo Martins",
  yours: false,
  shared: true,
  share_id: 5,
  shared_at: AT,
  entries: 2,
  titles: [],
  digest: null,
  can_share: false,
});

function entry(over: Partial<KnowledgeEntry>): KnowledgeEntry {
  return {
    id: 1,
    source: "learning-suite",
    ref: "house.money-minor-units",
    kind: "house_rule",
    title: "Money is an integer number of cents",
    level: null,
    state: "active",
    shown_state: "active",
    scope_level: "project",
    scope_id: 7,
    scope_label: "example-shop/checkout",
    adr_id: null,
    home_url: SHEET,
    home_provider: null,
    home_doc_id: null,
    source_version: "9d41c07ab2e5",
    counts: {},
    personal: false,
    component_ids: [],
    targets: [],
    pushed_at: null,
    shared_by: null,
    yours: false,
    ...over,
  };
}

/** Server-rendered markup as a reader sees it: React's text separators and escapes undone. */
function text(html: string): string {
  return html
    .replace(/<!-- -->/g, "")
    .replace(/&#x27;/g, "'")
    .replace(/&quot;/g, '"')
    .replace(/&gt;/g, ">")
    .replace(/&lt;/g, "<")
    .replace(/&amp;/g, "&");
}

function render(qc: QueryClient, element: ReturnType<typeof createElement>): string {
  return text(renderToString(createElement(QueryClientProvider, { client: qc }, element)));
}

describe("a row of the Sharing section", () => {
  it("offers to share an index only its owner sees", () => {
    expect(sharingRow(index({}))).toEqual({
      text: "Only you can see 3 entries your sessions pushed for example-shop/checkout.",
      button: "Share with everyone…",
    });
  });

  it("says why an owner without a part in the project cannot share", () => {
    expect(sharingRow(index({ can_share: false }))).toEqual({
      text:
        "Only you can see 3 entries your sessions pushed for example-shop/checkout. " +
        "Sharing takes a part in this project, and a viewer can’t share.",
      button: null,
    });
  });

  it("says you share it, and offers to stop", () => {
    expect(sharingRow(index({ shared: true, share_id: 4, shared_at: AT, can_stop: true }))).toEqual({
      text: `example-shop/checkout: shared by you on ${day(AT)} · 3 entries.`,
      button: "Stop sharing",
    });
  });

  it("says who shares another's index, and whose sheet its links open", () => {
    const words =
      `example-shop/checkout: shared by Leo Martins on ${day(AT)} · 2 entries. ` +
      "Links open Leo Martins's knowledge sheet. If you cannot open one, ask Leo Martins for access.";
    expect(sharingRow(LEO)).toEqual({ text: words, button: null });
    expect(sharingRow({ ...LEO, can_stop: true })).toEqual({ text: words, button: "Stop sharing" });
  });

  it("says who stopped your share, and offers to share again", () => {
    const stopped = index({ share_id: 4, shared_at: AT, stopped_at: AT, stopped_by: "Priya Nair" });
    expect(sharingRow(stopped)).toEqual({
      text: `example-shop/checkout: Priya Nair stopped sharing it on ${day(AT)}. Only you see it.`,
      button: "Share again…",
    });
    expect(sharingRow({ ...stopped, stopped_by: "Rahul Iyer", stopped_by_owner: true }).text).toBe(
      `example-shop/checkout: you stopped sharing it on ${day(AT)}. Only you see it.`,
    );
    expect(sharingRow({ ...stopped, can_share: false }).button).toBeNull();
  });

  it("says you only of your own stop: a namesake is named, and so is another owner", () => {
    const stopped = index({ share_id: 4, shared_at: AT, stopped_at: AT, stopped_by: "Rahul Iyer" });
    const named = `example-shop/checkout: Rahul Iyer stopped sharing it on ${day(AT)}. Only you see it.`;
    expect(sharingRow(stopped).text).toBe(named);
    expect(sharingRow({ ...stopped, yours: false, stopped_by_owner: true }).text).toBe(named);
  });

  it("says there is nothing live to share", () => {
    for (const over of [{}, { share_id: 4, stopped_at: AT, stopped_by: "Rahul Iyer" }]) {
      expect(sharingRow(index({ entries: 0, titles: [], ...over }))).toEqual({
        text: "example-shop/checkout: nothing live to share.",
        button: null,
      });
    }
  });

  it("keeps Stop sharing on a shared index whose entries are all retired: later pushes are shared", () => {
    expect(sharingRow(index({ entries: 0, titles: [], shared: true, shared_at: AT, can_stop: true })).button).toBe(
      "Stop sharing",
    );
  });

  it("names a scope without a repository, and one entry as one entry", () => {
    expect(sharingRow(index({ scope_label: null, entries: 1 })).text).toBe(
      "Only you can see 1 entry your sessions pushed for this project (no repository named).",
    );
  });
});

describe("the stop confirm", () => {
  it("tells the owner only they will see the entries", () => {
    expect(stopConfirm(index({ shared: true }))).toBe(
      "Stop sharing example-shop/checkout?\nOnly you will see these entries again. Nothing is deleted.",
    );
  });

  it("tells a planner or admin whose entries they stop sharing", () => {
    expect(stopConfirm(LEO)).toBe(
      "Stop sharing Leo Martins's entries from example-shop/checkout?\n" +
        "Only Leo Martins will see them. Nothing is deleted, and Leo Martins can share them again.",
    );
  });
});

describe("after stopping a share", () => {
  it("tells a planner or admin whose entries are theirs alone again, as their row is gone", () => {
    expect(stoppedNotice(LEO)).toBe(
      "Stopped sharing Leo Martins's entries from example-shop/checkout. Only Leo Martins sees them.",
    );
    expect(stoppedNotice({ ...LEO, scope_label: null })).toBe(
      "Stopped sharing Leo Martins's entries from this project (no repository named). Only Leo Martins sees them.",
    );
  });

  it("says nothing of your own: your row stays and says so", () => {
    expect(stoppedNotice(index({ shared: true, share_id: 4, shared_at: AT, can_stop: true }))).toBeNull();
  });
});

describe("after a share", () => {
  it("says the links open only for people given access, when an entry has a link", () => {
    expect(sharedNotice(index({}))).toBe(
      "Shared. The links open only for people you give access to your knowledge sheet.",
    );
    expect(sharedNotice(index({ titles: [title({ home_url: null })] }))).toBeNull();
    expect(sharedNotice(index({ titles: [title({ home_url: "javascript:alert(1)" })] }))).toBeNull();
  });

  it("says the entries changed on a changed list, and canopy's words for any other refusal", () => {
    const refusal = (code: string, message: string): ApiError =>
      new ApiError(409, JSON.stringify({ detail: { code, message } }));
    expect(shareRefusalText(refusal("index_changed", "These entries changed since they were listed."))).toBe(
      "The entries changed while this was open. Check the new list, then share.",
    );
    expect(shareRefusalText(refusal("nothing_to_share", "There is nothing to share."))).toBe(
      "There is nothing to share.",
    );
    expect(shareRefusalText(new ApiError(502, "Bad gateway"))).toBe("Bad gateway");
  });
});

describe("sharing an index", () => {
  it("sends what was listed: that index's key and digest", () => {
    expect(shareBody(7, index({ index_key: "k9", digest: "d9" }))).toEqual({
      project_id: 7,
      index_key: "k9",
      digest: "d9",
    });
  });

  it("keeps the dialog open on the list read after a 409", () => {
    const changed = index({ digest: "d2", entries: 4 });
    expect(afterRefusal("k1", [LEO, changed], "The entries changed.")).toEqual({
      dialog: { index: changed, error: "The entries changed." },
      problem: null,
    });
  });

  // a stopped index whose entries are all retired is still listed, with nothing to share
  it("closes the dialog and keeps the reason when the index has no live entry left", () => {
    const retired = index({ entries: 0, titles: [], share_id: 4, stopped_at: AT, stopped_by: "Rahul Iyer" });
    expect(afterRefusal("k1", [LEO, retired], "There is nothing to share.")).toEqual({
      dialog: null,
      problem: "There is nothing to share.",
    });
  });

  it("closes the dialog and keeps the reason when the index is not listed any more", () => {
    expect(afterRefusal("k1", [LEO], "There is nothing to share.")).toEqual({
      dialog: null,
      problem: "There is nothing to share.",
    });
  });
});

describe("a row's button", () => {
  const unasked = (): boolean => {
    throw new Error("nothing to confirm");
  };
  const shared = index({ shared: true, share_id: 4, shared_at: AT, can_stop: true });

  it("opens the share dialog for an index that is not shared", () => {
    expect(actionFor(index({}), unasked)).toBe("dialog");
    expect(actionFor(index({ share_id: 4, stopped_at: AT, stopped_by: "Rahul Iyer" }), unasked)).toBe("dialog");
  });

  it("stops a share only once the person confirms", () => {
    const asked: string[] = [];
    const answer = (yes: boolean) => (question: string) => {
      asked.push(question);
      return yes;
    };
    expect(actionFor(shared, answer(false))).toBeNull();
    expect(actionFor(shared, answer(true))).toEqual({ stop: 4 });
    expect(asked).toEqual([stopConfirm(shared), stopConfirm(shared)]);
  });
});

describe("the dialog's Tab key", () => {
  it("wraps within the dialog", () => {
    expect(wrapFocus(3, 2, false)).toBe(0);
    expect(wrapFocus(3, 0, true)).toBe(2);
    expect(wrapFocus(3, -1, false)).toBe(0); // focus got out: back in at the start
    expect(wrapFocus(3, -1, true)).toBe(2);
    expect(wrapFocus(3, 1, false)).toBeNull(); // the browser moves it
    expect(wrapFocus(0, -1, false)).toBeNull();
  });
});

describe("the share dialog", () => {
  const listed = index({
    entries: 4,
    titles: [
      title({ ref: "l1", title: "Retry a refund with its idempotency key" }),
      title({ ref: "h1", kind: "house_rule", title: "Money is cents", state: "proposed", home_url: null }),
      title({ ref: "d1", kind: "decision_check", title: "Events carry a version", state: "stale" }),
      title({
        ref: "r1",
        kind: "run_recipe",
        title: "workstation (compose)",
        home_url: "https://sheet.example.com/x",
        targets: [{ name: "compose", kind: "compose", on: "machine:workstation", service: "services/pay" }],
      }),
    ],
  });

  function dialog(over: Partial<KnowledgeIndex> = {}, error: string | null = null, pending = false): string {
    return render(
      new QueryClient(),
      createElement(ShareIndexDialog, {
        index: { ...listed, ...over },
        pending,
        error,
        onCancel: () => {},
        onConfirm: () => {},
      }),
    );
  }

  it("says how many and from where, and is a modal labelled by its title", () => {
    const html = dialog();
    expect(html).toContain("Share 4 entries with everyone who uses canopy?");
    expect(html).toContain("From example-shop/checkout. They appear on this project.");
    expect(html).toContain('role="dialog"');
    expect(html).toContain('aria-modal="true"');
    const labelled = /aria-labelledby="([^"]+)"/.exec(html)?.[1];
    expect(labelled).toBeTruthy();
    expect(html).toContain(`id="${labelled}"`);
    expect(html).toMatch(new RegExp(`<h2[^>]*id="${labelled}"[^>]*>Share 4 entries`));
  });

  it("lists every title by kind, with its state and where its link goes, in a focusable region", () => {
    const html = dialog();
    expect(html).toContain('aria-label="Entries to share"');
    expect(html).toMatch(/role="region"[^>]*aria-label="Entries to share"[^>]*tabindex="0"/);
    for (const t of listed.titles) expect(html).toContain(t.title);
    expect(html).toContain("(proposed)");
    expect(html).toContain("(stale)");
    expect(html.split("docs.google.com").length - 1).toBe(2);
    expect(html).toContain("sheet.example.com");
    expect(html).toContain("runs: compose, on workstation, services/pay");
    // kinds in the index's order
    const at = (s: string): number => html.indexOf(s);
    expect(at("House rules")).toBeLessThan(at("Decision checks"));
    expect(at("Decision checks")).toBeLessThan(at("Lessons"));
    expect(at("Lessons")).toBeLessThan(at("Run recipes"));
  });

  it("says what sharing covers and what it does not", () => {
    const html = dialog();
    for (const line of [
      "What your sessions push for example-shop/checkout later is shared too, until sharing stops.",
      "Sharing here does not give anyone access to your knowledge sheet. To let teammates open the links, share the sheet with them in Google Drive.",
      "To leave one out, retire it in your knowledge sheet, let your session push again, then share.",
      "Retired entries stay yours.",
      "You, a planner of this project or an admin can stop sharing at any time.",
    ]) {
      expect(html).toContain(line);
    }
    expect(html).toContain(">Cancel<");
    expect(html).toContain(">Share 4 entries<");
  });

  it("names a scope without a repository", () => {
    const html = dialog({ scope_label: null });
    expect(html).toContain("From this project (no repository named). They appear on this project.");
    expect(html).toContain("What your sessions push for this project (no repository named) later is shared too");
  });

  it("shows why a share was refused", () => {
    const message = "The entries changed while this was open. Check the new list, then share.";
    const html = dialog({}, message);
    expect(html).toContain('role="alert"');
    expect(html).toContain(message);
    expect(dialog()).not.toContain('role="alert"');
  });

  it("cannot share an empty list", () => {
    expect(dialog({ titles: [], digest: null, entries: 0 })).toMatch(/<button[^>]*disabled=""[^>]*>Share 0 entries</);
    expect(dialog()).not.toContain('disabled=""');
  });
});

describe("the Sharing section", () => {
  function section(indexes: KnowledgeIndex[], hasPersonalGlobal = false): string {
    const qc = new QueryClient();
    qc.setQueryData(["knowledge", 7, "indexes"], { indexes });
    return render(qc, createElement(KnowledgeSharing, { projectId: 7, hasPersonalGlobal }));
  }

  const FOOTNOTE =
    "Your library (Global) entries stay yours: canopy keeps one per person, across repositories, so a project cannot share it.";

  it("lists a row per index with its button", () => {
    const html = section([index({}), { ...LEO, can_stop: true }]);
    expect(html).toContain(">Sharing<");
    expect(html).toContain("Only you can see 3 entries your sessions pushed for example-shop/checkout.");
    expect(html).toContain(">Share with everyone…<");
    expect(html).toContain("shared by Leo Martins on");
    expect(html).toContain(">Stop sharing<");
    expect(html).not.toContain(FOOTNOTE);
  });

  it("is not there when the list has no rows", () => {
    expect(section([])).toBe("");
  });

  it("still tells a viewer with library entries that those stay theirs, with no section", () => {
    const html = section([], true);
    expect(html).toContain(FOOTNOTE);
    expect(html).not.toContain(">Sharing<");
    expect(html).not.toContain("<section");
  });

  it("tells a viewer with library entries that those stay theirs", () => {
    expect(section([index({})], true)).toContain(FOOTNOTE);
  });

  // a refused share can leave no row: the last entry retired after the list was read
  function emptied(problem: string | null, dialog: string | null, hasPersonalGlobal = true): string {
    return renderToString(
      createElement(
        SharingSection,
        { rows: [], hasPersonalGlobal, notice: "", problem, onAct: () => {} },
        dialog && createElement("div", { role: "dialog" }, dialog),
      ),
    );
  }

  it("still says why a share was refused when the list has emptied", () => {
    const html = text(emptied("There is nothing to share.", null));
    expect(html).toMatch(/<p[^>]*role="alert"[^>]*>There is nothing to share\.<\/p>/);
    expect(html).not.toContain("<ul");
    expect(html).toContain(FOOTNOTE);
  });

  it("keeps an open dialog when the list empties under it", () => {
    const html = emptied(null, "Share 1 entry");
    expect(html).toContain('<div role="dialog">Share 1 entry</div>');
    expect(html).not.toContain("<ul");
  });

  // a planner or admin stopping another's share takes its row, and maybe the last one
  it("still says what a stop did when the list has emptied, where focus can go", () => {
    const notice = "Stopped sharing Leo Martins's entries from example-shop/checkout. Only Leo Martins sees them.";
    const html = text(
      renderToString(
        createElement(SharingSection, { rows: [], hasPersonalGlobal: true, notice, problem: null, onAct: () => {} }),
      ),
    );
    expect(html).toContain(">Sharing<");
    expect(html).toMatch(/<p[^>]*tabindex="-1"[^>]*role="status"[^>]*>Stopped sharing Leo Martins's entries/);
    expect(html).toContain(notice);
    expect(html).not.toContain("<ul");
    expect(html).toContain(FOOTNOTE);
  });

  it("is nothing with no row, no refusal and no dialog", () => {
    expect(emptied(null, null, false)).toBe("");
    expect(text(emptied(null, null))).not.toContain("<section");
  });
});

describe("the Knowledge tab", () => {
  function tab(list: KnowledgeList, indexes: KnowledgeIndex[] = []): string {
    const qc = new QueryClient();
    qc.setQueryData(["features"], { features: {} });
    qc.setQueryData(["knowledge", 7, "", false], list);
    qc.setQueryData(["knowledge", 7, "indexes"], { indexes });
    qc.setQueryData(["components", 7], []);
    qc.setQueryData(["adrs", 7], []);
    return render(qc, createElement(KnowledgeTab, { projectId: 7 }));
  }

  it("points at Sharing only when that section shows", () => {
    const html = tab({ entries: [], summary: null });
    expect(html).toContain("until you share them, unless their knowledge document is itself shared.");
    expect(html).not.toContain("see Sharing below");
  });

  it("says library entries stay yours even when nothing can be shared", () => {
    const mine = entry({ id: 2, personal: true, yours: true, scope_level: "workspace", scope_label: "Global" });
    const html = tab({ entries: [mine], summary: null });
    expect(html).toContain("Your library (Global) entries stay yours");
    expect(html).not.toContain(">Sharing<");
    expect(html).not.toContain("see Sharing below");
  });

  it("says who sees pushed entries, and that a teammate's appear once shared", () => {
    const html = tab({ entries: [], summary: null }, [index({})]);
    expect(html).toContain(
      "Entries your sessions push are visible only to you until you share them (see Sharing below), " +
        "unless their knowledge document is itself shared.",
    );
    expect(html).not.toContain("Entries pushed with no shared home document");
    expect(html).toContain(
      "Entries a teammate's sessions pushed appear here only once that teammate shares them.",
    );
  });

  it("shows Sharing, with the library footnote only when the viewer has personal library entries", () => {
    const mine = entry({ id: 2, personal: true, yours: true, scope_level: "workspace", scope_label: "Global" });
    const html = tab({ entries: [mine], summary: null }, [index({})]);
    expect(html).toContain(">Sharing<");
    expect(html).toContain("Your library (Global) entries stay yours");
    const other = tab({ entries: [entry({ personal: true, yours: true })], summary: null }, [index({})]);
    expect(other).not.toContain("Your library (Global) entries stay yours");
  });

  it("chips each row and drops the personal suffix", () => {
    const html = tab({
      entries: [
        entry({ id: 1, personal: true, yours: true }),
        entry({ id: 2, personal: true, yours: true, shared_by: "Rahul Iyer" }),
        entry({ id: 3, shared_by: "Leo Martins" }),
      ],
      summary: null,
    });
    expect(html).toContain(">only you<");
    expect(html).toContain('title="Only you see this entry."');
    expect(html).toContain(">shared by you<");
    expect(html).toContain(">shared by Leo Martins<");
    expect(html).toContain('title="Shared by its owner; the link goes to docs.google.com."');
    expect(html).not.toContain("· personal");
  });
});

describe("chips where else an entry shows", () => {
  it("chips the component panel's profile and rows", () => {
    const known: ComponentKnowledge = {
      component_id: 4,
      component_name: "refunds",
      house_rules: [entry({ id: 1, shared_by: "Leo Martins" })],
      decision_checks: [],
      profiles: [entry({ id: 2, kind: "component_profile", title: "refunds", personal: true, yours: true })],
      lessons: [],
      run_recipes: [],
    };
    const qc = new QueryClient();
    qc.setQueryData(["component-knowledge", 4], known);
    const html = render(
      qc,
      createElement(ComponentKnowledgePanel, {
        components: [{ id: 4, name: "refunds" } as never],
        selectedId: 4,
        onSelect: () => {},
      }),
    );
    expect(html).toContain(">only you<");
    expect(html).toContain(">shared by Leo Martins<");
  });

  it("chips a feature's suite checks", () => {
    const check = {
      id: 11,
      ref: "check.events-versioned",
      title: "Events carry a version",
      level: null,
      shown_state: "active",
      home_url: SHEET,
      personal: false,
      shared_by: "Leo Martins",
      yours: false,
    };
    const trace = {
      totals: { stories: 0, by_verdict: {}, criteria: 0, met: 0, unmet: 0, open: 0, prs: 0, merged: 0, decisions: 1 },
      stories: [],
      spec_tasks: [],
      feature_criteria: [],
      other_tasks: [],
      decisions: [
        {
          adr_id: 3,
          number: 3,
          title: "Events",
          verdict: "honoured",
          reason: "All checks pass",
          implementing: 0,
          done: 0,
          prs: 0,
          merged: 0,
          fitness: 0,
          violated: 0,
          reviews_checked: 0,
          cited: 0,
          open_drift: 0,
          fitness_rules: [],
          checks: [check, { ...check, id: 12, ref: "c2", title: "Mine", shared_by: null, personal: true, yours: true }],
        },
      ],
    } as unknown as FeatureTrace;
    const qc = new QueryClient();
    qc.setQueryData(["feature-trace", "PAY-F1"], trace);
    const html = render(qc, createElement(FeatureTraceability, { featureKey: "PAY-F1" }));
    expect(html).toContain("Events carry a version");
    expect(html).toContain(">shared by Leo Martins<");
    expect(html).toContain(">only you<");
  });

  it("leaves no gap before the comma after a check without a chip", () => {
    const check = { ref: "c", level: null, shown_state: "active", home_url: null, personal: false, shared_by: null, yours: false };
    const trace = {
      totals: { stories: 0, by_verdict: {}, criteria: 0, met: 0, unmet: 0, open: 0, prs: 0, merged: 0, decisions: 1 },
      stories: [],
      spec_tasks: [],
      feature_criteria: [],
      other_tasks: [],
      decisions: [
        {
          adr_id: 3,
          number: 3,
          title: "Events",
          verdict: "honoured",
          reason: "All checks pass",
          implementing: 0,
          done: 0,
          prs: 0,
          merged: 0,
          fitness: 0,
          violated: 0,
          reviews_checked: 0,
          cited: 0,
          open_drift: 0,
          fitness_rules: [],
          checks: [
            { ...check, id: 1, title: "First" },
            { ...check, id: 2, title: "Second" },
          ],
        },
      ],
    } as unknown as FeatureTrace;
    const qc = new QueryClient();
    qc.setQueryData(["feature-trace", "PAY-F1"], trace);
    const html = render(qc, createElement(FeatureTraceability, { featureKey: "PAY-F1" }));
    expect(html.replace(/<[^>]*>/g, "")).toContain("Suite checks: First, Second");
  });
});

describe("what a share or a stop said", () => {
  const said = { key: "k1", shared: true, text: "Shared." };

  it("goes once the row no longer says it", () => {
    expect(noticeText(said, [index({ shared: true })])).toBe("Shared.");
    // someone else stopped the share: the row now says so
    expect(noticeText(said, [index({ shared: false, stopped_at: AT, stopped_by: "Petra Q" })])).toBe("");
    const stopped = { key: "k2", shared: false, text: "Stopped sharing." };
    // another's stopped share leaves the list; shared again, the row says that instead
    expect(noticeText(stopped, [])).toBe("Stopped sharing.");
    expect(noticeText(stopped, [LEO])).toBe("");
  });

  it("is nothing before anything was done", () => {
    expect(noticeText(null, [LEO])).toBe("");
  });
});

describe("a paused share", () => {
  const mine = index({ paused: true, share_id: 9, shared_at: AT, can_share: false, can_stop: true });
  const theirs = index({ ...LEO, shared: false, paused: true, entries: 0, can_stop: true });

  it("tells its owner why nobody else sees it, and that it comes back", () => {
    expect(sharingRow(mine)).toEqual({
      text:
        "example-shop/checkout: sharing is paused. Sharing takes a part in this project, and a viewer can’t " +
        "share. Only you see its 3 entries, which show to everyone again once you may share here.",
      button: "Stop sharing",
    });
    expect(sharingRow({ ...mine, entries: 1 }).text).toContain("its 1 entry, which shows to everyone again");
  });

  it("is listed to who may stop it, without a count", () => {
    expect(listedIndexes([theirs])).toEqual([theirs]);
    expect(sharingRow(theirs)).toEqual({
      text:
        "example-shop/checkout: Leo Martins's sharing is paused, as they may no longer share on this project. " +
        "Only they see their entries, which show to everyone again once they may.",
      button: "Stop sharing",
    });
  });

  it("is stopped for good, not shared again, by its button", () => {
    const asked: string[] = [];
    const yes = (q: string) => Boolean(asked.push(q));
    expect(actionFor(mine, yes)).toEqual({ stop: 9 });
    expect(actionFor(theirs, yes)).toEqual({ stop: 5 });
    expect(asked[0]).toContain("does not start again by itself");
    expect(asked[1]).toContain("Leo Martins's entries from example-shop/checkout");
  });
});
