import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { ApprovalSheet } from "@/components/chat/approval-sheet";
import { ChiefChat } from "@/components/chief-chat";
import type { ChatMessage } from "@/lib/types";

const api = vi.hoisted(() => ({ messages: [] as unknown[], generating: false, takeBack: vi.fn() }));
vi.mock("@blobatar/react/gaze", () => ({ useGaze: () => ({ ref: null, lookAt: () => {} }) }));
vi.mock("@/lib/dashboard-prefs", () => ({
  VOICE_EVENT: "voice",
  fullPhotosOn: () => true,
  useDashboardPrefs: () => ({ fontPx: 16, speakOn: false, compactChat: false }),
}));
vi.mock("@/lib/bridge", () => ({
  fetchTranscript: async () => ({ sessionKey: "s", lastId: 9, generating: api.generating, messages: api.messages }),
  fetchVoiceConfig: async () => ({ ok: true }),
  takeBack: api.takeBack,
  sendToChief: vi.fn(),
  resolveApproval: vi.fn(),
}));
vi.mock("@/components/bot-face", () => ({ BotFace: () => null, FaceRing: ({ children }: { children: unknown }) => children }));
vi.mock("@/components/emoji-picker", () => ({ EmojiPicker: () => null }));
vi.mock("@/components/mic-button", () => ({ MicButton: () => null }));
vi.mock("streamdown", () => ({ Streamdown: ({ children }: { children: unknown }) => children }));

const at = "2026-12-01T11:00:00Z";
const said = (id: number, role: string, content: string, more: Partial<ChatMessage> = {}) => ({ id, role, content, timestamp: at, ...more });
const EDIT = { name: "Edit your last message and send it again" };

afterEach(() => {
  cleanup();
  api.generating = false;
  api.takeBack.mockReset();
  localStorage.clear();
});

it("takes the last message back into the message box, after asking", async () => {
  api.messages = [said(1, "user", "Plan my week"), said(2, "assistant", "Done"), said(3, "user", "Book the blue room", { durableId: 41 }), said(4, "assistant", "Booked")];
  api.takeBack.mockResolvedValue({ ok: true });
  render(<ChiefChat chief={undefined} lookAtEl={null} connected compact />);
  fireEvent.click(await screen.findByRole("button", EDIT));
  expect(api.takeBack).not.toHaveBeenCalled();
  expect(screen.getByText(/Anything already done stays done/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Take it back" }));
  await waitFor(() => expect(screen.getByRole("textbox", { name: /^Message / })).toHaveValue("Book the blue room"));
  expect(api.takeBack).toHaveBeenCalledWith(41);
});

it("says why when it can't, and leaves the draft alone", async () => {
  api.messages = [said(3, "user", "Book the blue room")];
  api.takeBack.mockResolvedValue({ ok: false, code: "gone", error: "Only your last message can be taken back, and this one isn't it any more." });
  render(<ChiefChat chief={undefined} lookAtEl={null} connected compact />);
  fireEvent.click(await screen.findByRole("button", EDIT));
  fireEvent.click(screen.getByRole("button", { name: "Take it back" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Only your last message");
  expect(screen.getByRole("textbox", { name: /^Message / })).toHaveValue("");
  fireEvent.click(screen.getByRole("button", { name: "Keep it" }));
  expect(screen.queryByRole("alert")).toBeNull();
});

it("isn't offered while the chief works, nor once background results came in after it", async () => {
  api.messages = [said(3, "user", "Book the blue room")];
  api.generating = true;
  const view = render(<ChiefChat chief={undefined} lookAtEl={null} connected compact />);
  await screen.findByText("Book the blue room");
  expect(screen.queryByRole("button", EDIT)).toBeNull();
  view.unmount();
  api.generating = false;
  api.messages = [said(3, "user", "Book the blue room"), said(5, "user", "[ASYNC DELEGATION BATCH COMPLETE — 1 task]\nResults follow.")];
  render(<ChiefChat chief={undefined} lookAtEl={null} connected compact />);
  await screen.findByText("Book the blue room");
  expect(screen.queryByRole("button", EDIT)).toBeNull();
});

it("a denial can carry a reason, and plain Deny stays one tap", () => {
  const onChoose = vi.fn();
  const approval = { requestId: "r1", command: "git push", reason: "push", patternKey: "git_push", allowPermanent: true, allowSession: true };
  const { container } = render(<ApprovalSheet approval={approval} minimized={false} resolving={false} error="" onMinimize={() => {}} onExpand={() => {}} onChoose={onChoose} />);
  fireEvent.click(screen.getByRole("button", { name: "Deny" }));
  expect(onChoose).toHaveBeenLastCalledWith("deny");
  fireEvent.click(screen.getByRole("button", { name: "Deny and say why" }));
  const send = screen.getByRole("button", { name: "Deny and send" });
  expect(send).toBeDisabled();
  fireEvent.change(screen.getByRole("textbox"), { target: { value: " wait until Friday " } });
  fireEvent.click(send);
  expect(onChoose).toHaveBeenLastCalledWith("deny", "wait until Friday");
  // Enter sends the reason, and only that: the sheet is inside the chat's form, whose submit would send the draft.
  onChoose.mockClear();
  expect(fireEvent.keyDown(screen.getByRole("textbox"), { key: "Enter" })).toBe(false);
  expect(onChoose).toHaveBeenCalledExactlyOnceWith("deny", "wait until Friday");
  expect(container.querySelector("form")).toBeNull();
});
