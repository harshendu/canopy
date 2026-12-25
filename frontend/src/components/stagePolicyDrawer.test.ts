import { createElement, type EffectCallback } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { PipelineRead, StageColumn } from "../api/types";
import { PolicyDrawer } from "./StagePolicyPanel";

// The stage-policy drawer closes on Escape and hands focus back, as the other drawers do. There
// is no DOM here, so the component's effects are collected and run by hand.
const effects = vi.hoisted(() => [] as (() => void | (() => void))[]);
vi.mock("react", async (importOriginal) => ({
  ...(await importOriginal<typeof import("react")>()),
  useEffect: (run: EffectCallback) => {
    effects.push(run as () => void | (() => void));
  },
}));

const COLUMN = {
  status: "In Review",
  category: "in_progress",
  position: 2,
  wip_limit: null,
  worked_by: "reviewer",
  hands_off: "review",
  source: "policy",
  policy: { worked_by: "reviewer" },
} as StageColumn;

const PIPELINE: PipelineRead = {
  scope: "project",
  inherited: false,
  workflow_id: 1,
  team_id: null,
  configured: true,
  wip_enforcement: "warn",
  roles: ["reviewer"],
  columns: [COLUMN],
  can_edit: true,
};

/** The drawer's effects run over a stand-in window and document; `opener` had the focus. */
function open(onClose: () => void, column = COLUMN) {
  class HTMLElement {
    focus = vi.fn();
  }
  const opener = new HTMLElement();
  const keys = new Set<(event: { key: string }) => void>();
  vi.stubGlobal("HTMLElement", HTMLElement);
  vi.stubGlobal("document", { activeElement: opener });
  vi.stubGlobal("window", {
    addEventListener: (_type: string, listener: (event: { key: string }) => void) => keys.add(listener),
    removeEventListener: (_type: string, listener: (event: { key: string }) => void) => keys.delete(listener),
  });
  effects.length = 0;
  const html = renderToStaticMarkup(
    createElement(
      QueryClientProvider,
      { client: new QueryClient() },
      createElement(PolicyDrawer, {
        column,
        pipeline: { ...PIPELINE, columns: [column] },
        path: "/projects/1/workflow/policy",
        engineers: [],
        onClose,
        onSaved: () => {},
      }),
    ),
  );
  const cleanups = effects.map((run) => run());
  return {
    html,
    opener,
    press: (key: string) => keys.forEach((listener) => listener({ key })),
    close: () => cleanups.forEach((cleanup) => cleanup?.()),
    listening: () => keys.size,
  };
}

afterEach(() => vi.unstubAllGlobals());

describe("the stage policy drawer", () => {
  it("closes on Escape, and on no other key", () => {
    const onClose = vi.fn();
    const drawer = open(onClose);
    drawer.press("Enter");
    expect(onClose).not.toHaveBeenCalled();
    drawer.press("Escape");
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("can hold the focus while open, and hands it back to what opened it", () => {
    const drawer = open(() => {});
    expect(/<div[^>]*role="dialog"[^>]*>/.exec(drawer.html)?.[0]).toContain('tabindex="-1"');
    expect(drawer.opener.focus).not.toHaveBeenCalled();
    drawer.close();
    expect(drawer.opener.focus).toHaveBeenCalledTimes(1);
    expect(drawer.listening()).toBe(0);
  });

  it("warns that a merge moves a card past a done column's checks, and still saves", () => {
    const done = (check: Record<string, unknown>) =>
      open(() => {}, {
        ...COLUMN,
        status: "Done",
        category: "done",
        worked_by: null,
        policy: { worked_by: null, enter: { checks: [{ enforcement: "block", ...check }] } },
      } as StageColumn).html;
    const html = done({ check: "pr_approved" });
    expect(html).toContain("can’t hold a merged card");
    expect(/<button[^>]*>Save/.exec(html)?.[0]).not.toContain("disabled=\"\"");
    expect(done({ check: "pr_linked", params: { state: "merged" } })).not.toContain("merged card");
  });
});
