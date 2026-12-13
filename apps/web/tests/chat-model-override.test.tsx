import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { ChiefChat } from "@/components/chief-chat";
import { readSessionGoal } from "@/components/chat/goal-status";
import type { SessionGoal } from "@/lib/types";

const api = vi.hoisted(() => ({ pinned: true as boolean, reset: vi.fn(async () => ({ ok: true })), goal: undefined as SessionGoal | null | undefined, send: vi.fn() }));
vi.mock("@blobatar/react/gaze", () => ({ useGaze: () => ({ ref: null, lookAt: () => {} }) }));
vi.mock("@/lib/dashboard-prefs", () => ({
  VOICE_EVENT: "voice",
  fullPhotosOn: () => true,
  useDashboardPrefs: () => ({ fontPx: 16, speakOn: false, compactChat: false }),
}));
vi.mock("@/lib/bridge", () => ({
  fetchTranscript: async () => ({
    sessionKey: "s",
    goal: api.goal,
    lastId: 1,
    generating: false,
    messages: [{ id: 1, role: "assistant", content: "Switched to the plan's model to keep going.", timestamp: "2026-11-10T11:00:00Z" }],
    modelOverride: api.pinned ? { model: "nova-small", provider: "nous" } : null,
  }),
  fetchVoiceConfig: async () => ({ ok: true }),
  resetChatModel: api.reset,
  sendToChief: api.send,
  resolveApproval: vi.fn(),
}));
vi.mock("@/components/bot-face", () => ({ BotFace: () => null, FaceRing: ({ children }: { children: unknown }) => children }));
vi.mock("@/components/emoji-picker", () => ({ EmojiPicker: () => null }));
vi.mock("@/components/mic-button", () => ({ MicButton: () => null }));
vi.mock("streamdown", () => ({ Streamdown: ({ children }: { children: unknown }) => children }));

afterEach(() => {
  cleanup();
  api.goal = undefined;
  api.pinned = true;
  localStorage.clear();
});

it("leaves a blocked goal under the owner’s control and preserves the current draft", async () => {
  api.goal = { status: "blocked", title: "Find a time for the review", reason: "Which team should attend?", turns: 2, maxTurns: 8 };
  render(<ChiefChat chief={undefined} lookAtEl={null} connected compact />);
  const badge = await screen.findByRole("button", { name: /Goal blocked/ });
  const draft = screen.getByRole("textbox", { name: /^Message / });
  fireEvent.change(draft, { target: { value: "My existing draft" } });
  fireEvent.click(badge);
  expect(screen.getByText("Which team should attend?")).toBeInTheDocument();
  expect(screen.getByText("2 of 8 turns used")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Write a reply" }));
  expect(draft).toHaveFocus();
  expect(draft).toHaveValue("My existing draft");
  expect(api.send).not.toHaveBeenCalled();
  api.goal = null;
  await waitFor(() => expect(screen.queryByLabelText("Conversation goal")).toBeNull(), { timeout: 6000 });
}, 9000);

it("ignores unsupported goal shapes and only accepts real turn counters", () => {
  for (const status of ["constructor", "unknown", {}, false]) expect(readSessionGoal({ status, title: "Goal" })).toBeNull();
  expect(readSessionGoal({ status: "blocked", title: " " })).toBeNull();
  expect(readSessionGoal({ status: "active", title: "Goal", turns: -2, maxTurns: "30" })).toMatchObject({ turns: undefined, maxTurns: undefined });
});

it("a chat switched to another model says which, and goes back to the usual one", async () => {
  localStorage.clear();
  render(<ChiefChat chief={undefined} lookAtEl={null} connected compact />);
  expect(await screen.findByText("nova-small")).toBeInTheDocument();
  expect(screen.queryByLabelText("Conversation goal")).toBeNull();
  api.pinned = false;
  fireEvent.click(screen.getByRole("button", { name: "Back to your usual model" }));
  await waitFor(() => expect(api.reset).toHaveBeenCalledTimes(1));
  await waitFor(() => expect(screen.queryByText("nova-small")).toBeNull(), { timeout: 8000 });
}, 15_000);
