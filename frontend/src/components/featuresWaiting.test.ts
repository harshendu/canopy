import { createElement, type ReactElement } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";

import type { MyFeature } from "../api/types";
import FeaturesWaiting, { SignoffsWaiting } from "./FeaturesWaiting";

const feature = (n: number): MyFeature => ({
  feature_id: n,
  key: `INVENTORY-F${n}`,
  title: `Stock holds ${n}`,
  project_id: 7,
  stage: "requirements",
  kind: "approval",
  action: "Approve the requirements",
  since: "2026-06-01T09:00:00",
});

function render(el: ReactElement, features?: MyFeature[]): string {
  const qc = new QueryClient();
  if (features) qc.setQueryData(["my-features"], features);
  return renderToStaticMarkup(
    createElement(QueryClientProvider, { client: qc }, createElement(MemoryRouter, null, el)),
  );
}

describe("Features waiting for you", () => {
  it("shows one row per feature, linked to it, with its step", () => {
    const html = render(createElement(FeaturesWaiting), [feature(1)]);
    expect(html).toContain('href="/projects/7/features/INVENTORY-F1"');
    expect(html).toContain("Stock holds 1");
    expect(html).toContain("Approve the requirements");
    expect(html).not.toContain("Show all");
  });

  it("shows five, then the rest on request", () => {
    const html = render(createElement(FeaturesWaiting), Array.from({ length: 9 }, (_, i) => feature(i + 1)));
    expect(html.match(/<li>/g)).toHaveLength(5);
    // It stays when opened, as "Show fewer", so the focus does; and a row wraps on a phone.
    expect(html).toMatch(/<button[^>]*aria-expanded="false"[^>]*>Show all \(9\)</);
    expect(html.match(/class="flex flex-wrap /g)).toHaveLength(5);
  });

  it("is hidden while loading and when nothing waits", () => {
    expect(render(createElement(FeaturesWaiting))).toBe("");
    expect(render(createElement(FeaturesWaiting), [])).toBe("");
  });
});

describe("the sign-offs line", () => {
  it("counts them and links to where they are decided", () => {
    expect(render(createElement(SignoffsWaiting, { count: 0 }))).toBe("");
    expect(render(createElement(SignoffsWaiting, { count: 1 }))).toContain("1 decision on agent work waits for you");
    const html = render(createElement(SignoffsWaiting, { count: 3 }));
    expect(html).toContain("3 decisions on agent work wait for you");
    expect(html).toContain('href="/reviews?tab=decisions"');
  });
});
