import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { BackupGroup, UpdatesGroup } from "@/components/settings/backup";
import { UpdateCard, startGoBack } from "@/components/updates/update-card";
import type { Release, UpdateState } from "@/lib/desktop";

afterEach(() => {
  cleanup();
  startGoBack("");
  vi.unstubAllGlobals();
  delete (window as unknown as { chiefDesktop?: unknown }).chiefDesktop;
});

function desktopWith(options: { version: string; published: string; file: string; download?: boolean }[]) {
  const rollback = vi.fn(async () => ({ status: "restarting", step: "Closing Chief…" }));
  const updates = {
    state: async () => ({ status: "up-to-date", checkedAt: 0 }),
    check: vi.fn(),
    prepare: vi.fn(),
    restart: vi.fn(),
    skip: vi.fn(),
    feed: async () => "",
    setFeed: vi.fn(),
    onState: () => () => undefined,
    rollbackOptions: async () => options,
    rollback,
  };
  (window as unknown as { chiefDesktop: unknown }).chiefDesktop = { updates };
  return rollback;
}

it("offers the previous version when its package is kept; the app's own dialog does the asking", async () => {
  const rollback = desktopWith([{ version: "1.0.0", published: "2026-09-01T00:00:00Z", file: "x" }]);
  render(<UpdatesGroup />);
  expect(await screen.findByText(/backed up first/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Go back…" }));
  await waitFor(() => expect(rollback).toHaveBeenCalledWith("1.0.0"));
});

it("says when going back downloads the earlier version first", async () => {
  const rollback = desktopWith([{ version: "1.0.0", published: "2026-09-01T00:00:00Z", file: "x", download: true }]);
  render(<UpdatesGroup />);
  expect(await screen.findByText("Go back to 1.0.0 · downloads first")).toBeInTheDocument();
  expect(screen.getByText(/downloads that version first/)).toBeInTheDocument();
  const button = screen.getByRole("button", { name: "Go back…" });
  expect(button.className).toMatch(/(^|\s)min-h-11(\s|$)/);
  fireEvent.click(button);
  await waitFor(() => expect(rollback).toHaveBeenCalledWith("1.0.0"));
});

it("a go-back's download is part of it: its failure still shows in the Go back row", async () => {
  const shell = liveShell({ status: "up-to-date", checkedAt: 0 }, [
    { status: "downloading", release: older, done: 0, total: 1 },
    { status: "error", error: "The package for 1.0.0 isn't on this PC any more and has to be downloaded first. Couldn't download the update: offline." },
  ], [{ version: "1.0.0", published: older.published, file: "x", download: true } as never]);
  render(<UpdatesGroup />);
  fireEvent.click(await screen.findByRole("button", { name: "Go back…" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(/has to be downloaded first/);
  // Once, in the Go back row: the Updates line says only that going back didn't finish.
  expect(screen.getAllByText(/has to be downloaded first/)).toHaveLength(1);
  expect(screen.getByText(/Going back to 1\.0\.0 didn't finish/)).toBeInTheDocument();
  // The button comes back once the row is idle again, a moment after the alert.
  expect(await screen.findByRole("button", { name: "Try again" })).toBeInTheDocument();
  expect(shell.prepare).not.toHaveBeenCalled();
});

it("a no in the app's dialog changes nothing and shows no error", async () => {
  const rollback = desktopWith([{ version: "1.0.0", published: "2026-09-01T00:00:00Z", file: "x" }]);
  rollback.mockImplementation(async () => ({ status: "error", error: "x", cancelled: true }) as never);
  render(<UpdatesGroup />);
  fireEvent.click(await screen.findByRole("button", { name: "Go back…" }));
  await waitFor(() => expect(rollback).toHaveBeenCalled());
  expect(screen.queryByText("x")).toBeNull();
  expect(screen.getByRole("button", { name: "Go back…" })).toBeEnabled();
});

it("says nothing when no earlier version is kept", async () => {
  desktopWith([]);
  render(<UpdatesGroup />);
  await new Promise((r) => setTimeout(r, 20));
  expect(screen.queryByRole("button", { name: "Go back…" })).toBeNull();
});

const older: Release = { version: "1.0.0", published: "2026-09-01T00:00:00Z", notes: "", package: { file: "x.msix", bytes: 1, sha256: "a".repeat(64) }, hermes: { base_version: "2026.9.1", commit: "c" } };
const unpackFailed = "1.0.0 wasn't installed: The backup from before the update couldn't be unpacked.";

/** A shell whose rollback() sends the states 0.1.57's updater sends, then answers with the last one. */
function liveShell(initial: UpdateState, steps: UpdateState[], kept = [{ version: "1.0.0", published: older.published, file: "x" }]) {
  let state = initial;
  const listeners = new Set<(s: UpdateState) => void>();
  const emit = (s: UpdateState) => {
    state = s;
    listeners.forEach((fn) => fn(s));
    return s;
  };
  const updates = {
    state: async () => state,
    check: vi.fn(async () => emit({ status: "checking" })),
    prepare: vi.fn(async () => state),
    restart: vi.fn(),
    skip: vi.fn(),
    feed: async () => "",
    setFeed: vi.fn(),
    options: async () => ({ prepare: true, early: false }),
    onState: (fn: (s: UpdateState) => void) => (listeners.add(fn), () => listeners.delete(fn)),
    rollbackOptions: async () => kept,
    rollback: vi.fn(async () => {
      for (const step of steps) {
        emit(step);
        await new Promise((r) => setTimeout(r, 1));
      }
      return state;
    }),
  };
  (window as unknown as { chiefDesktop: unknown }).chiefDesktop = { updates };
  return updates;
}

const goBackFails: UpdateState[] = [
  { status: "preparing", release: older, step: "backup", pct: 40 },
  { status: "ready", release: older, file: "x.msix", staged: true, older: true },
  { status: "restarting", release: older, step: "Closing Chief…" },
  { status: "restarting", release: older, step: "Starting Chief again…" },
  { status: "error", release: older, error: unpackFailed },
];

it("a failed go-back says why once, in its row, and Try again goes back again rather than preparing an update", async () => {
  const shell = liveShell({ status: "up-to-date", checkedAt: 0 }, goBackFails);
  const { container } = render(
    <>
      <UpdatesGroup />
      <div data-testid="floating">
        <UpdateCard compact onLater={() => undefined} />
      </div>
    </>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "Go back…" }));
  await waitFor(() => expect(screen.getAllByText(unpackFailed)).toHaveLength(1));
  // In the Go back row, not the Updates line or the floating card.
  expect(screen.getByRole("alert")).toHaveTextContent(unpackFailed);
  expect(screen.getByText(/Going back to 1\.0\.0 didn't finish/)).toBeInTheDocument();
  expect(screen.getByTestId("floating")).toBeEmptyDOMElement();
  expect(container.textContent?.split(unpackFailed).length).toBe(2);
  fireEvent.click(await screen.findByRole("button", { name: "Try again" }));
  await waitFor(() => expect(shell.rollback).toHaveBeenCalledTimes(2));
  expect(shell.rollback).toHaveBeenLastCalledWith("1.0.0");
  expect(shell.prepare).not.toHaveBeenCalled();
});

it("a page opened after the failure still tells a failed go-back (a kept older release) from a failed update", async () => {
  const shell = liveShell({ status: "error", release: older, error: unpackFailed }, goBackFails);
  render(
    <>
      <UpdatesGroup />
      <div data-testid="floating">
        <UpdateCard compact onLater={() => undefined} />
      </div>
    </>,
  );
  // Once the shell says 1.0.0 is kept to go back to (the floating card may show it until then).
  await waitFor(() => expect(screen.getAllByText(unpackFailed)).toHaveLength(1));
  expect(screen.getByTestId("floating")).toBeEmptyDOMElement();
  fireEvent.click(await screen.findByRole("button", { name: "Try again" }));
  await waitFor(() => expect(shell.rollback).toHaveBeenCalledWith("1.0.0"));
  expect(shell.prepare).not.toHaveBeenCalled();
  await waitFor(() => expect(screen.getAllByText(unpackFailed)).toHaveLength(1));
  expect(screen.getByTestId("floating")).toBeEmptyDOMElement();
});

it("an update's own failure isn't taken for a go-back: it stays in the Updates line and the floating card", async () => {
  const newer: Release = { ...older, version: "1.2.0" };
  const shell = liveShell({ status: "error", release: newer, error: "The download stopped." }, []);
  render(
    <>
      <UpdatesGroup />
      <UpdateCard compact onLater={() => undefined} />
    </>,
  );
  expect(await screen.findAllByText("The download stopped.")).toHaveLength(2);
  expect(await screen.findByRole("button", { name: "Go back…" })).toBeInTheDocument();
  fireEvent.click(screen.getAllByRole("button", { name: "Try again" })[0]);
  await waitFor(() => expect(shell.prepare).toHaveBeenCalled());
  expect(shell.rollback).not.toHaveBeenCalled();
});

it("a go-back error clears once the state moves on (Check now)", async () => {
  liveShell({ status: "up-to-date", checkedAt: 0 }, goBackFails);
  render(<UpdatesGroup />);
  fireEvent.click(await screen.findByRole("button", { name: "Go back…" }));
  fireEvent.click(await screen.findByRole("button", { name: "Check now" }));
  await waitFor(() => expect(screen.queryByText(unpackFailed)).toBeNull());
  expect(screen.getByRole("button", { name: "Go back…" })).toBeInTheDocument();
});

it("every control in Backup & updates is at least 44 px tall, with a mouse as with touch", async () => {
  liveShell({ status: "error", release: older, error: unpackFailed }, [], []);
  const status = { ok: true, settings: { folder: "D:\\Backups", schedule: "weekly", keep: 4, parts: "everything" }, suggestedFolder: "D:\\Backups", lastBackup: null, lastError: null, remind: false, job: null, available: { setup: true, secondBrain: true }, secondBrain: "", appVersion: "1.0.0" };
  const file = { name: "chief-backup.zip", path: "D:\\Backups\\chief-backup.zip", bytes: 1000, mtime: 1790000000, auto: false, encrypted: false };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const p = new URL(String(input), "http://127.0.0.1:3100").pathname.replace("/api/backup/", "");
      return Response.json(p === "status" ? status : p === "list" ? { ok: true, backups: [file] } : { ok: false, error: "no" });
    }),
  );
  render(
    <>
      <BackupGroup />
      <UpdatesGroup />
    </>,
  );
  await screen.findByRole("button", { name: "History" });
  fireEvent.click(screen.getByRole("button", { name: "Open" }));
  await screen.findByRole("button", { name: "Back up now" });
  await screen.findByRole("button", { name: "Restore…" });
  for (const button of screen.getAllByRole("button")) {
    // Switches sit in 48 px rows; the "Use <folder>" link is a word inside a sentence, not a control of its own.
    if (button.getAttribute("role") === "switch" || button.className.includes("underline")) continue;
    const cls = button.className;
    // jsdom has no layout: the height comes from the class (min-h-11 / size-11 = 44 px), never only under hover:none.
    expect(cls, button.textContent ?? "").toMatch(/(^|\s)(min-h-11|min-h-12|size-11|h-11)(\s|$)/);
    expect(cls, button.textContent ?? "").not.toMatch(/(^|\s)(min-h-9|min-h-10|h-9|h-10)(\s|$)/);
  }
});
