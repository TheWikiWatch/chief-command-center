import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

vi.mock("streamdown", () => ({ Streamdown: ({ children }: { children: string }) => <div>{children}</div> }));
vi.mock("@/lib/bridge", () => ({
  fetchPreviousConversation: vi.fn(async () => ({
    messages: [
      { id: 1, role: "user", content: "Plan the Lisbon trip", timestamp: "2026-09-20T10:00:00Z" },
      { id: 2, role: "assistant", content: "Here is a first plan.", timestamp: "2026-09-20T10:01:00Z" },
    ],
  })),
}));

import { PreviousConversations } from "@/components/chat/previous-conversations";
import { fetchPreviousConversation } from "@/lib/bridge";
import type { Transcript } from "@/lib/types";

const items = [1, 2, 3].map((n) => ({ id: `s${n}`, title: `Talk ${n}`, started: 1_790_000_000 + n, ended: 1_790_000_100 + n, messages: n }));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

it("lists a thread's earlier conversations, two at first, and opens one read-only", async () => {
  render(<PreviousConversations items={items} chief={undefined} phone={false} />);
  expect(screen.getByText("Earlier in this thread")).toBeInTheDocument();
  expect(screen.queryByText("Talk 3")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Show all 3" }));
  expect(screen.getByText("Talk 3")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /Talk 1/ }));
  expect(fetchPreviousConversation).toHaveBeenCalledWith("s1", undefined, undefined, undefined, expect.any(AbortSignal));
  expect(await screen.findByText("Here is a first plan.")).toBeInTheDocument();
  expect(screen.getByText(/read only/)).toBeInTheDocument();
});

it("searches only this thread’s loaded titles and excerpts, then opens a continued segment read only", async () => {
  const rows = [...items.slice(0, 2), { ...items[2], continuation: true, preview: "Family itinerary for Lisbon" }];
  render(<PreviousConversations items={rows} chief={undefined} phone={true} />);
  const search = screen.getByLabelText("Search titles and previews");
  fireEvent.change(search, { target: { value: "Lisbon talk continued" } });
  expect(screen.getByText("Continued ·")).toBeInTheDocument();
  expect(screen.getByText("Family itinerary for Lisbon")).toBeInTheDocument();
  expect(screen.queryByText("Talk 2")).toBeNull();
  expect(fetchPreviousConversation).not.toHaveBeenCalled();
  fireEvent.keyDown(search, { key: "Escape" });
  expect(search).toHaveValue("");
  expect(screen.getByText("Talk 2")).toBeInTheDocument();
  fireEvent.change(search, { target: { value: "Lisbon" } });
  vi.mocked(fetchPreviousConversation).mockResolvedValueOnce(archived({ sessionKey: "s3", more: false }));
  fireEvent.click(screen.getByRole("button", { name: /Talk 3/ }));
  expect(await screen.findByText("A later reply")).toBeInTheDocument();
  expect(screen.getByText(/Hermes condensed/)).toBeInTheDocument();
  expect(screen.getByText(/read only/)).toBeInTheDocument();
  expect(fetchPreviousConversation).toHaveBeenCalledWith("s3", undefined, undefined, undefined, expect.any(AbortSignal));
});

it("keeps older title-only results available when the list shrinks", () => {
  const view = render(<PreviousConversations items={items} chief={undefined} phone={false} />);
  fireEvent.change(screen.getByLabelText("Search titles"), { target: { value: "3" } });
  expect(screen.getByText("Talk 3")).toBeInTheDocument();
  view.rerender(<PreviousConversations items={items.slice(0, 1)} chief={undefined} phone={false} />);
  expect(screen.getByText("Talk 1")).toBeInTheDocument();
});

it("shows nothing when there is no history", () => {
  const { container } = render(<PreviousConversations items={[]} chief={undefined} phone={false} />);
  expect(container).toBeEmptyDOMElement();
});

function archived(overrides: Partial<Transcript> = {}): Transcript {
  return {
    sessionKey: "s1", conversationId: "generation-1", lastId: 98,
    messages: [{ id: 98, role: "assistant", content: "A later reply" }],
    cursor: 94, cursorDurableId: 42, more: true, ...overrides,
  };
}

it("pages an archive using the scanned pair, even when a page contains only filtered rows", async () => {
  const read = vi.mocked(fetchPreviousConversation)
    .mockResolvedValueOnce(archived())
    .mockResolvedValueOnce(archived({ cursor: 57, cursorDurableId: 9, messages: [] }))
    .mockResolvedValueOnce(archived({ cursor: 8, more: false, messages: [
      { id: 8, role: "user", content: "An earlier detail" },
      { id: 9, role: "assistant", content: "Compacted copy", replay: true },
    ] }));
  render(<PreviousConversations items={items} chief={undefined} phone={true} />);
  fireEvent.click(screen.getByRole("button", { name: /Talk 1/ }));
  fireEvent.click(await screen.findByRole("button", { name: "Load earlier" }));
  expect(read).toHaveBeenLastCalledWith("s1", 94, 42, "generation-1", expect.any(AbortSignal));
  fireEvent.click(await screen.findByRole("button", { name: "Load earlier" }));
  expect(await screen.findByText("An earlier detail")).toBeInTheDocument();
  expect(read).toHaveBeenLastCalledWith("s1", 57, 9, "generation-1", expect.any(AbortSignal));
  expect(screen.getByText("A later reply")).toBeInTheDocument();
  expect(screen.queryByText("Compacted copy")).toBeNull();
  expect(screen.queryByRole("button", { name: "Load earlier" })).toBeNull();
});

it("replaces an archive after a rewind and rejects a cross-session response", async () => {
  vi.mocked(fetchPreviousConversation)
    .mockResolvedValueOnce(archived())
    .mockResolvedValueOnce(archived({ sessionKey: "other", messages: [{ id: 32, role: "user", content: "Different chat" }] }))
    .mockResolvedValueOnce(archived({ conversationId: "generation-2", reset: true, more: false,
      messages: [{ id: 18, role: "user", content: "After rewind" }] }));
  render(<PreviousConversations items={items} chief={undefined} phone={false} />);
  fireEvent.click(screen.getByRole("button", { name: /Talk 1/ }));
  fireEvent.click(await screen.findByRole("button", { name: "Load earlier" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("conversation changed");
  expect(screen.queryByText("Different chat")).toBeNull();
  expect(screen.getByText("A later reply")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Load earlier" }));
  expect(await screen.findByText("After rewind")).toBeInTheDocument();
  expect(screen.queryByText("A later reply")).toBeNull();
});
