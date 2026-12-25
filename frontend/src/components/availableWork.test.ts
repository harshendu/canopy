import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";

import type { AvailableWork as Available, AvailableWorkItem } from "../api/types";
import { askText, availableDetail, availablePath, waitingText } from "../lib/availableWork";
import AvailableWork from "./AvailableWork";

const NOW = new Date("2026-12-25T12:00:00Z");
const ITEM: AvailableWorkItem = {
  task_id: 12,
  key: "INV-12",
  name: "Reserve stock",
  project_id: 3,
  project_key: "INV",
  project_name: "Inventory",
  status: "Review",
  stage: "Review",
  role: "reviewer",
  hands_off: "review",
  built_by: "Jakub Nowak",
  waiting_since: "2026-12-23T11:00:00",
  named: false,
};

function show(data: Available): string {
  const qc = new QueryClient();
  qc.setQueryData(["available-work"], data);
  return renderToStaticMarkup(
    createElement(
      QueryClientProvider,
      { client: qc },
      createElement(MemoryRouter, null, createElement(AvailableWork)),
    ),
  );
}

describe("reviews and checks you can take", () => {
  it("words a row, its wait and what to ask", () => {
    expect(availableDetail(ITEM, NOW)).toBe("Review · built by Jakub Nowak · waiting 2 days");
    expect(availableDetail({ ...ITEM, built_by: null, waiting_since: null }, NOW)).toBe("Review");
    expect(waitingText("2026-12-25T11:30:00", NOW)).toBe("waiting less than an hour");
    expect(waitingText("2026-12-25T10:30:00", NOW)).toBe("waiting 1 hour");
    expect(waitingText("2026-12-24T11:00:00Z", NOW)).toBe("waiting 1 day");
    expect(askText(ITEM)).toBe("review INV-12");
    expect(askText({ hands_off: "qa_report", key: null, task_id: 9 })).toBe("verify task 9");
    expect(availablePath(ITEM)).toBe("/projects/3?tab=board&task=12");
  });

  it("shows five and offers the rest; nothing at all when there is none", () => {
    const items = Array.from({ length: 9 }, (_, i) => ({ ...ITEM, task_id: i + 1, key: `INV-${i + 1}` }));
    const html = show({ total: 9, items });
    expect(html).toContain("Reviews and checks you can take");
    expect(html).toContain("ask Claude: “review INV-1”");
    expect(html.match(/<li/g)).toHaveLength(5);
    expect(html).toContain("Show all (9)");
    expect(html).toContain('href="/projects/3?tab=board&amp;task=1"');
    expect(show({ total: 5, items: items.slice(0, 5) })).not.toContain("Show all");
    expect(show({ total: 0, items: [] })).toBe("");
    // At the claim limit there is work, and a plain line on what frees a place.
    expect(show({ total: 0, items: [], at_claim_limit: true })).toContain(
      "You hold as many claims as you can. Hand one off or release it to take another.",
    );
  });
});
