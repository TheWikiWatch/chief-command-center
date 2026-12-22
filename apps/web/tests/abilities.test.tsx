import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import type { AbilitiesState, Ability, ToolSetup } from "@/lib/bridge";

vi.mock("@/lib/bridge", () => ({ fetchAbilities: vi.fn(), setAbility: vi.fn(), fetchToolSetup: vi.fn(), startToolSetup: vi.fn() }));

import { Abilities } from "@/components/settings/abilities";
import { fetchAbilities, fetchToolSetup, setAbility, startToolSetup } from "@/lib/bridge";
import { OPEN_SETTINGS_EVENT } from "@/lib/settings-nav";

const IDS = ["web", "browser", "computer", "files", "commands", "see", "images", "speech", "helpers", "routines", "history", "watch", "videos", "x"];
const state = (over: Record<string, Partial<Ability>> = {}, setup: ToolSetup | null = null): AbilitiesState => ({
  ok: true,
  abilities: IDS.map((id) => ({ id, on: !["watch", "videos", "x"].includes(id), status: "ready", blockedBy: "", ...over[id] })),
  setup,
});
const job = (over: Partial<ToolSetup> = {}): ToolSetup => ({ id: "computer", state: "running", stage: "download", received: 0, total: 0, error: "", ...over });

beforeEach(() => vi.mocked(fetchAbilities).mockResolvedValue(state()));
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.clearAllMocks();
});

it("shows every ability with its switch, and nothing to fix when all is well", async () => {
  render(<Abilities />);
  await screen.findByRole("switch", { name: "Use apps on this PC" });
  expect(screen.getAllByRole("switch")).toHaveLength(IDS.length);
  expect(screen.getByRole("switch", { name: "Search the web" }).getAttribute("aria-checked")).toBe("true");
  expect(screen.getByRole("switch", { name: "Search X" }).getAttribute("aria-checked")).toBe("false");
  expect(screen.queryByRole("button", { name: "Set up" })).toBeNull();
  expect(screen.getByText(/Always on, because the app relies on them/)).toBeTruthy();
});

it("a tool that is on but can't run says so, and its set-up shows the download through to ready", async () => {
  vi.mocked(fetchAbilities).mockResolvedValue(state({ computer: { status: "setup" } }));
  vi.mocked(startToolSetup).mockResolvedValue({ ok: true, setup: job() });
  render(<Abilities />);
  expect(await screen.findByText(/Not set up yet/)).toBeTruthy();
  vi.useFakeTimers();
  await act(async () => void fireEvent.click(screen.getByRole("button", { name: "Set up" })));
  expect(startToolSetup).toHaveBeenCalledWith("computer");
  expect(screen.getByText("Starting the download…")).toBeTruthy();
  expect((screen.getByRole("switch", { name: "Use apps on this PC" }) as HTMLButtonElement).disabled).toBe(true);

  vi.mocked(fetchToolSetup).mockResolvedValue({ ok: true, setup: job({ received: 10_000_000, total: 40_000_000 }) });
  await act(async () => void (await vi.advanceTimersByTimeAsync(1_000)));
  expect(screen.getByText("Downloading… 10 of 40 MB")).toBeTruthy();
  expect(screen.getByRole("progressbar").getAttribute("aria-valuenow")).toBe("25");

  vi.mocked(fetchToolSetup).mockResolvedValue({ ok: true, setup: job({ state: "done", stage: "check" }) });
  // Until the rows are read again, the row keeps showing the set-up: never "not set up" for a moment.
  let answer: (next: AbilitiesState) => void = () => undefined;
  vi.mocked(fetchAbilities).mockReturnValue(new Promise((resolve) => (answer = resolve)));
  await act(async () => void (await vi.advanceTimersByTimeAsync(1_000)));
  expect(screen.getByRole("progressbar")).toBeTruthy();
  expect(screen.queryByText(/Not set up yet/)).toBeNull();
  await act(async () => answer(state({}, job({ state: "done", stage: "check" }))));
  await act(async () => void (await vi.advanceTimersByTimeAsync(1_000)));
  expect(screen.queryByRole("progressbar")).toBeNull();
  expect(screen.queryByText(/Not set up yet/)).toBeNull();
  expect(screen.getByText("Ready. Start a new conversation to use it.")).toBeTruthy();
  // Nothing asks any more once it is done.
  const asked = vi.mocked(fetchToolSetup).mock.calls.length;
  await act(async () => void (await vi.advanceTimersByTimeAsync(5_000)));
  expect(fetchToolSetup).toHaveBeenCalledTimes(asked);
});

it("one that an upgrade left behind asks for an update, and a failed one says why and can be tried again", async () => {
  vi.mocked(fetchAbilities).mockResolvedValue(state({ computer: { status: "update" } }, job({ state: "error", error: "There isn't enough free space on this PC." })));
  render(<Abilities />);
  expect(await screen.findByText("Stopped working: it needs a newer version.")).toBeTruthy();
  expect(screen.getByRole("alert").textContent).toBe("There isn't enough free space on this PC.");
  expect((screen.getByRole("button", { name: "Update" }) as HTMLButtonElement).disabled).toBe(false);
});

it("switching commands off shows that the browser stopped with it", async () => {
  vi.mocked(setAbility).mockResolvedValue(state({ commands: { on: false }, browser: { blockedBy: "commands" } }));
  render(<Abilities />);
  fireEvent.click(await screen.findByRole("switch", { name: "Run commands and code" }));
  await waitFor(() => expect(setAbility).toHaveBeenCalledWith("commands", false));
  expect(await screen.findByText(/Doesn’t work while “Run commands and code” is off/)).toBeTruthy();
});

it("computer use off is honest about what a command can still do", async () => {
  vi.mocked(fetchAbilities).mockResolvedValue(state({ computer: { on: false, status: "setup" } }));
  const { unmount } = render(<Abilities />);
  expect(await screen.findByText(/could still move the mouse with a command/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Set up" })).toBeNull(); // nothing to set up while it's off
  unmount();
  vi.mocked(fetchAbilities).mockResolvedValue(state({ computer: { on: false }, commands: { on: false } }));
  render(<Abilities />);
  await screen.findByRole("switch", { name: "Use apps on this PC" });
  expect(screen.queryByText(/could still move the mouse/)).toBeNull();
});

it("a change that wasn't saved leaves the switch where it was and says so at that row", async () => {
  vi.mocked(setAbility).mockRejectedValue(new Error("That wasn't saved. Try again."));
  render(<Abilities />);
  fireEvent.click(await screen.findByRole("switch", { name: "Work with files" }));
  expect((await screen.findByRole("alert")).textContent).toContain("wasn't saved");
  expect(screen.getByRole("switch", { name: "Work with files" }).getAttribute("aria-checked")).toBe("true");
});

it("a missing model leads to Models, and a list that can't be read can be asked for again", async () => {
  vi.mocked(fetchAbilities).mockRejectedValueOnce(new Error("Tools unavailable"));
  vi.mocked(fetchAbilities).mockResolvedValue(state({ see: { status: "model" } }));
  const opened = vi.fn();
  window.addEventListener(OPEN_SETTINGS_EVENT, opened);
  render(<Abilities />);
  fireEvent.click(await screen.findByRole("button", { name: "Try again" }));
  const group = await screen.findByRole("group", { name: "Finding things out" });
  fireEvent.click(within(group).getByRole("button", { name: "Models" }));
  expect((opened.mock.calls[0][0] as CustomEvent).detail).toEqual({ category: "models" });
  window.removeEventListener(OPEN_SETTINGS_EVENT, opened);
});
