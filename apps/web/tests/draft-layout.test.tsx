import { readFileSync } from "node:fs";
import path from "node:path";

import { render, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";

vi.mock("streamdown", () => ({
  Streamdown: ({ children, className }: { children: string; className?: string }) => (
    <div data-testid="markdown" className={className}>
      {children}
    </div>
  ),
}));

import { Thread } from "@/components/chat/thread";
import type { ChatMessage } from "@/lib/types";

const reply = (id: number, content: string): ChatMessage => ({ id, role: "assistant", content, timestamp: "2026-09-23T20:00:00Z" });
const text = "Here's the plan:\n\n1. **6 pm**: doors open\n2. **7 pm**: a walk-through";

/** The markdown box and the column it sits in, as classes: what decides where the text lays out. */
function layout(md: HTMLElement) {
  return { md: md.className.split(/\s+/).sort(), column: md.parentElement!.className, row: md.parentElement!.parentElement!.className.replace(/\bgroup\b|\bmt-\S+/g, "").trim() };
}

it("the draft and the stored reply that replaces it lay out in the same container, the draft only marked for its cursor", async () => {
  const first = [reply(1, "Can you outline it?")];
  const view = render(<Thread messages={first} chief={undefined} awaiting waitingApproval={false} connected onSuggestion={() => undefined} draft={{ id: 9, text, at: 1 }} />);
  const writing = view.getByLabelText("Nova is writing");
  const boxes = writing.querySelectorAll<HTMLElement>("[data-testid=markdown]");
  // One markdown box, no wrapper of its own around it and no cursor element beside it (the cursor is CSS).
  expect(boxes).toHaveLength(1);
  expect(writing.querySelector(".draft-cursor, .draft-text")).toBeNull();
  const draft = layout(boxes[0]);

  view.rerender(<Thread messages={[...first, reply(2, text)]} chief={undefined} awaiting={false} waitingApproval={false} connected onSuggestion={() => undefined} draft={null} />);
  await waitFor(() => expect(view.queryByLabelText("Nova is writing")).toBeNull());
  const stored = view.getAllByTestId("markdown").find((el) => el.textContent === text)!;
  const final = layout(stored);

  expect(draft.md).toEqual([...final.md, "draft-md"].sort());
  expect(draft.column).toBe(final.column);
  expect(draft.row).toBe(final.row);
});

it("the draft's marker only hangs a ::after cursor on the text, never changes the layout", () => {
  const css = readFileSync(path.join(__dirname, "..", "app", "globals.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
  const rules = [...css.matchAll(/([^{}]*\.draft-md[^{}]*)\{([^{}]*)\}/g)].map(([, selector, body]) => ({ selector: selector.trim(), body }));
  expect(rules.length).toBeGreaterThan(0);
  for (const { selector, body } of rules) {
    // Either the cursor itself (every selector ends in ::after) or the switch that stops its blink.
    const cursor = selector.split(/,(?![^(]*\))/).every((part) => part.trim().endsWith("::after"));
    const blinkOnly = body.trim().replace(/\s+/g, " ") === "--draft-blink: none;";
    expect(cursor || blinkOnly, selector).toBe(true);
  }
  expect(css).not.toMatch(/\.draft-text|\.draft-cursor/);
});
