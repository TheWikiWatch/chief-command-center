import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { UpdateCard } from "@/components/updates/update-card";
import type { UpdateOptions, UpdateState } from "@/lib/desktop";

const release = { version: "1.1.0", published: "", notes: "Faster startup.", package: { file: "x.msix", bytes: 150_000_000, sha256: "a".repeat(64) }, hermes: { base_version: "2026.10.1", commit: "c" } };

function fakeShell(
  initial: UpdateState,
  script: Partial<Record<"prepare" | "restart" | "skip" | "check", (arg?: unknown) => UpdateState>> = {},
  options: UpdateOptions = { prepare: true, early: false },
) {
  let state = initial;
  const listeners = new Set<(s: UpdateState) => void>();
  const set = (s: UpdateState) => {
    state = s;
    listeners.forEach((fn) => fn(s));
    return s;
  };
  const calls: string[] = [];
  const api = {
    state: async () => state,
    check: async () => (calls.push("check"), set(script.check?.() ?? state)),
    prepare: async () => (calls.push("prepare"), set(script.prepare?.() ?? state)),
    restart: async (force?: boolean) => (calls.push(`restart${force ? " now" : ""}`), set(script.restart?.(force) ?? state)),
    skip: async (v: string) => (calls.push(`skip ${v}`), set(script.skip?.(v) ?? state)),
    feed: async () => "E:\\Releases",
    setFeed: async () => state,
    options: async () => options,
    setOptions: async (patch: Partial<UpdateOptions>) => (calls.push(`options ${JSON.stringify(patch)}`), state),
    onState: (fn: (s: UpdateState) => void) => (listeners.add(fn), () => listeners.delete(fn)),
    emit: set,
  };
  (window as unknown as { chiefDesktop: unknown }).chiefDesktop = { updates: api };
  // `emit` pushes a state from the shell; non-enumerable so `calls` still compares as a plain list.
  return Object.defineProperty(calls, "emit", { value: set }) as string[] & { emit: (s: UpdateState) => UpdateState };
}

afterEach(() => {
  cleanup();
  delete (window as unknown as { chiefDesktop?: unknown }).chiefDesktop;
});

it("shows nothing outside the desktop app", () => {
  const { container } = render(<UpdateCard />);
  expect(container.textContent).toBe("");
});

it("offers the update with versions and size; Get update prepares it while Chief keeps working", async () => {
  const calls = fakeShell({ status: "available", checkedAt: 1, release }, { prepare: () => ({ status: "preparing", release, step: "stage", pct: 62 }) });
  render(<UpdateCard />);
  expect(await screen.findByText("Update available")).toBeTruthy();
  expect(screen.getByText(/Version 1\.1\.0 · Hermes 2026\.10\.1 · 150 MB\. It gets ready while .* keeps working; you choose when to restart\./)).toBeTruthy();
  expect(screen.getByText("Faster startup.")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Get update" }));
  await waitFor(() => expect(calls).toEqual(["prepare"]));
  expect(await screen.findByText("Getting 1.1.0 ready…")).toBeTruthy();
  const bar = screen.getByRole("progressbar");
  expect(bar.getAttribute("aria-valuenow")).toBe("62");
  expect(screen.getByText("62%")).toBeTruthy();
});

it("a backup of unknown length shows a sweep, not a made-up percentage", async () => {
  fakeShell({ status: "preparing", release, step: "backup", pct: null });
  render(<UpdateCard />);
  expect(await screen.findByText("Backing up before 1.1.0…")).toBeTruthy();
  expect(screen.getByRole("progressbar").hasAttribute("aria-valuenow")).toBe(false);
  expect(screen.queryByText(/%$/)).toBeNull();
});

it("the backup before going back says it's for going back, and that the current version's setup is kept", async () => {
  const older = { ...release, version: "1.0.0" };
  fakeShell({ status: "preparing", release: older, step: "backup", pct: 40, older: true, current: "1.1.0" });
  render(<UpdateCard />);
  expect(await screen.findByText("Backing up before going back to 1.0.0…")).toBeTruthy();
  expect(screen.getByText(/^Your current setup is saved first, so nothing from 1\.1\.0 is lost\. .* keeps working\.$/)).toBeTruthy();
  expect(screen.queryByText(/brings a new Hermes/)).toBeNull();
  cleanup();
  // A shell before 0.1.58 doesn't say it's going back: the forward wording stays.
  fakeShell({ status: "preparing", release: older, step: "backup", pct: 40 });
  render(<UpdateCard />);
  expect(await screen.findByText("Backing up before 1.0.0…")).toBeTruthy();
  expect(screen.getByText(/It brings a new Hermes, so your setup is saved first\./)).toBeTruthy();
});

it("once ready, Restart to update restarts; the time it takes depends on whether Windows unpacked it already", async () => {
  const calls = fakeShell({ status: "ready", release, file: "x.msix", staged: true }, { restart: () => ({ status: "restarting", release, step: "Closing Chief…" }) });
  render(<UpdateCard />);
  expect(await screen.findByText("Version 1.1.0 is ready")).toBeTruthy();
  expect(screen.getByText(/about twenty seconds/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Restart to update" }));
  await waitFor(() => expect(calls).toEqual(["restart"]));
  expect(await screen.findByText("Closing Chief…")).toBeTruthy();
  cleanup();
  fakeShell({ status: "ready", release, file: "x.msix", staged: false });
  render(<UpdateCard />);
  expect(await screen.findByText(/about a minute/)).toBeTruthy();
});

it("while Chief is busy it offers to wait, restart now, or later", async () => {
  const onLater = vi.fn();
  const calls = fakeShell(
    { status: "busy", release, file: "x.msix", staged: true, reasons: ["Nova is writing a reply."] },
    { restart: (force) => (force ? { status: "restarting", release, step: "Closing Chief…" } : { status: "busy", release, file: "x.msix", staged: true, reasons: ["Nova is writing a reply."] }) },
  );
  render(<UpdateCard onLater={onLater} />);
  expect(await screen.findByText(/Nova is writing a reply\. Restarting stops/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Later" }));
  expect(onLater).toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Restart now" }));
  await waitFor(() => expect(calls).toContain("restart now"));
});

it("Skip this version, and a failed check shows its reason with Retry", async () => {
  const calls = fakeShell({ status: "available", checkedAt: 1, release }, { skip: () => ({ status: "up-to-date", checkedAt: Date.now() }) });
  render(<UpdateCard />);
  fireEvent.click(await screen.findByRole("button", { name: "Skip this version" }));
  await waitFor(() => expect(calls).toEqual(["skip 1.1.0"]));
  expect(await screen.findByText(/Up to date/)).toBeTruthy();
  cleanup();
  fakeShell({ status: "error", error: "Couldn't check for updates: the release folder (E:\\Releases) isn't reachable." });
  render(<UpdateCard />);
  expect((await screen.findByRole("alert")).textContent).toMatch(/isn't reachable/);
  expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
});

it("an update that didn't finish is said plainly, and Try again prepares it again", async () => {
  const calls = fakeShell({ status: "error", error: "The update to 1.1.0 didn't finish: files in use. You're still on 1.0.0; nothing was changed.", release });
  render(<UpdateCard compact onLater={() => undefined} />);
  expect((await screen.findByRole("alert")).textContent).toMatch(/didn't finish/);
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  await waitFor(() => expect(calls).toEqual(["prepare"]));
});

it("the floating card stays quiet while an update prepares in the background, and speaks up once it's ready", async () => {
  const shell = fakeShell({ status: "preparing", release, step: "stage", pct: 30 });
  const { container } = render(<UpdateCard compact />);
  await new Promise((r) => setTimeout(r, 10));
  expect(container.textContent).toBe("");
  shell.emit({ status: "ready", release, file: "x.msix", staged: true });
  expect(await screen.findByRole("region", { name: "App update" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Restart to update" })).toBeTruthy();
});

it("with the background prepare off, the floating card offers the update itself", async () => {
  fakeShell({ status: "available", checkedAt: 1, release }, {}, { prepare: false, early: false });
  render(<UpdateCard compact />);
  expect(await screen.findByRole("button", { name: "Get update" })).toBeTruthy();
});

it("the floating card stays out of the way when there's nothing to do", async () => {
  fakeShell({ status: "up-to-date", checkedAt: 1 });
  const { container } = render(<UpdateCard compact />);
  await new Promise((r) => setTimeout(r, 10));
  expect(container.textContent).toBe("");
});

it("Settings offers the background prepare and early updates as switches", async () => {
  const calls = fakeShell({ status: "up-to-date", checkedAt: 1 }, {}, { prepare: true, early: false });
  const { UpdatesPanel } = await import("@/components/updates/update-card");
  render(<UpdatesPanel />);
  const early = await screen.findByRole("switch", { name: "Early updates" });
  expect(early.getAttribute("aria-checked")).toBe("false");
  expect(screen.getByRole("switch", { name: "Get updates ready in the background" }).getAttribute("aria-checked")).toBe("true");
  fireEvent.click(early);
  await waitFor(() => expect(calls).toContain('options {"early":true}'));
  expect(screen.getByRole("switch", { name: "Early updates" }).getAttribute("aria-checked")).toBe("true");
});

it("fresh install shows only the three normal rows (status, background prepare, early updates) with no Advanced fold, and updates without a key", async () => {
  let state: UpdateState = { status: "up-to-date", checkedAt: 1 };
  const calls: string[] = [];
  (window as unknown as { chiefDesktop: unknown }).chiefDesktop = {
    updates: {
      state: async () => state,
      check: async () => (calls.push("check"), (state = { status: "available", checkedAt: 2, release }), state),
      prepare: async () => (calls.push("prepare"), (state = { status: "ready", release, file: "x.msix", staged: true }), state),
      restart: async () => (calls.push("restart"), state),
      skip: async () => state,
      feed: async () => "github:example/chief-releases",
      feedStatus: async () => ({ feed: "github:example/chief-releases", custom: false, defaultFeed: "github:example/chief-releases" }),
      setFeed: async () => state,
      options: async () => ({ prepare: true, early: false }),
      setOptions: async () => state,
      hasKey: async () => false,
      keyStatus: async () => ({ saved: false, refused: false }),
      setKey: async (k: string) => (calls.push(`setKey ${JSON.stringify(k)}`), state),
      onState: () => () => undefined,
    },
  };
  const { UpdatesPanel } = await import("@/components/updates/update-card");
  render(<UpdatesPanel />);
  expect(await screen.findByText(/Up to date/)).toBeTruthy();
  expect(await screen.findByRole("switch", { name: "Get updates ready in the background" })).toBeTruthy();
  expect(screen.getByRole("switch", { name: "Early updates" })).toBeTruthy();
  await new Promise((r) => setTimeout(r, 10));
  expect(screen.queryByRole("button", { name: "Advanced" })).toBeNull();
  expect(screen.queryByLabelText("Update source")).toBeNull();
  expect(screen.queryByLabelText(/^Update key/)).toBeNull();
  expect(screen.queryByRole("button", { name: "Remove key" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Check now" }));
  await waitFor(() => expect(calls).toEqual(["check"]));
});

it("a saved key shows a closed Advanced fold, never removes the key by itself, and updating still works with it saved", async () => {
  const calls: string[] = [];
  let hasKey = true;
  const listeners = new Set<(s: UpdateState) => void>();
  let state: UpdateState = { status: "available", checkedAt: 1, release };
  const set = (next: UpdateState) => {
    state = next;
    listeners.forEach((fn) => fn(next));
    return next;
  };
  (window as unknown as { chiefDesktop: unknown }).chiefDesktop = {
    updates: {
      state: async () => state,
      check: async () => state,
      prepare: async () => (calls.push("prepare"), set({ status: "ready", release, file: "x.msix", staged: true })),
      restart: async () => (calls.push("restart"), set({ status: "restarting", release, step: "Closing Chief…" })),
      skip: async () => state,
      feed: async () => "github:example/chief-releases",
      feedStatus: async () => ({ feed: "github:example/chief-releases", custom: false, defaultFeed: "github:example/chief-releases" }),
      setFeed: async () => state,
      options: async () => ({ prepare: true, early: false }),
      setOptions: async () => state,
      hasKey: async () => hasKey,
      keyStatus: async () => ({ saved: hasKey, refused: false }),
      setKey: async (k: string) => (calls.push(`setKey ${JSON.stringify(k)}`), (hasKey = k !== ""), state),
      onState: (fn: (s: UpdateState) => void) => (listeners.add(fn), () => listeners.delete(fn)),
    },
  };
  const { UpdatesPanel } = await import("@/components/updates/update-card");
  render(<UpdatesPanel />);
  const fold = await screen.findByRole("button", { name: "Advanced" });
  expect(fold.getAttribute("aria-expanded")).toBe("false");
  expect(screen.queryByLabelText("Update source")).toBeNull();
  expect(screen.queryByRole("button", { name: "Remove key" })).toBeNull();
  // Updating still works with the key saved, and never deletes the saved key automatically.
  fireEvent.click(screen.getByRole("button", { name: "Get update" }));
  await waitFor(() => expect(calls).toEqual(["prepare"]));
  expect(await screen.findByText("Version 1.1.0 is ready")).toBeTruthy();
  expect(calls).not.toContain('setKey ""');
  // Opening Advanced offers Remove key; clicking it removes the key and hides the fold on the default source.
  fireEvent.click(fold);
  expect(fold.getAttribute("aria-expanded")).toBe("true");
  expect(screen.getByLabelText("Update source")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Remove key" }));
  await waitFor(() => expect(calls).toEqual(["prepare", 'setKey ""']));
  expect(screen.queryByRole("button", { name: "Advanced" })).toBeNull();
});

it("a refused key shows a closed Advanced fold that opens to explain and offer Remove key", async () => {
  const calls: string[] = [];
  let hasKey = true;
  (window as unknown as { chiefDesktop: unknown }).chiefDesktop = {
    updates: {
      state: async () => ({ status: "up-to-date", checkedAt: 1 }),
      check: async () => ({ status: "up-to-date", checkedAt: 1 }),
      prepare: async () => ({ status: "idle" }),
      restart: async () => ({ status: "idle" }),
      skip: async () => ({ status: "idle" }),
      feed: async () => "github:example/chief-releases",
      feedStatus: async () => ({ feed: "github:example/chief-releases", custom: false, defaultFeed: "github:example/chief-releases" }),
      setFeed: async () => ({ status: "idle" }),
      options: async () => ({ prepare: true, early: false }),
      setOptions: async () => ({ status: "idle" }),
      hasKey: async () => hasKey,
      keyStatus: async () => ({ saved: hasKey, refused: hasKey }),
      setKey: async (k: string) => (calls.push(`setKey ${JSON.stringify(k)}`), (hasKey = k !== ""), { status: "idle" }),
      onState: () => () => undefined,
    },
  };
  const { UpdatesPanel } = await import("@/components/updates/update-card");
  render(<UpdatesPanel />);
  const fold = await screen.findByRole("button", { name: "Advanced" });
  expect(fold.getAttribute("aria-expanded")).toBe("false");
  expect(screen.queryByText(/GitHub no longer accepts the saved key/)).toBeNull();
  fireEvent.click(fold);
  expect(screen.getByText(/GitHub no longer accepts the saved key/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Remove key" }));
  await waitFor(() => expect(calls).toEqual(['setKey ""']));
  expect(screen.queryByRole("button", { name: "Advanced" })).toBeNull();
});

it("a custom update source shows a closed Advanced fold that lets the owner edit or clear back to default", async () => {
  const savedFeeds: string[] = [];
  const defaultFeed = "github:example/chief-releases";
  let currentFeed = "E:\\Releases";
  let custom = true;
  (window as unknown as { chiefDesktop: unknown }).chiefDesktop = {
    updates: {
      state: async () => ({ status: "up-to-date", checkedAt: 1 }),
      check: async () => ({ status: "up-to-date", checkedAt: 1 }),
      prepare: async () => ({ status: "idle" }),
      restart: async () => ({ status: "idle" }),
      skip: async () => ({ status: "idle" }),
      feed: async () => currentFeed,
      feedStatus: async () => ({ feed: currentFeed, custom, defaultFeed }),
      setFeed: async (next: string) => {
        savedFeeds.push(next);
        currentFeed = next || defaultFeed;
        custom = !!next && next !== defaultFeed;
        return { status: "up-to-date", checkedAt: 1 };
      },
      options: async () => ({ prepare: true, early: false }),
      setOptions: async () => ({ status: "idle" }),
      hasKey: async () => false,
      keyStatus: async () => ({ saved: false, refused: false }),
      setKey: async () => ({ status: "idle" }),
      onState: () => () => undefined,
    },
  };
  const { UpdatesPanel } = await import("@/components/updates/update-card");
  render(<UpdatesPanel />);
  const fold = await screen.findByRole("button", { name: "Advanced" });
  expect(fold.getAttribute("aria-expanded")).toBe("false");
  expect(screen.queryByLabelText("Update source")).toBeNull();
  fireEvent.click(fold);
  const input = screen.getByLabelText("Update source") as HTMLInputElement;
  expect(input.value).toBe("E:\\Releases");
  expect(screen.getByText(/Clear and save to return to the default update source/)).toBeTruthy();
  fireEvent.change(input, { target: { value: "" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(savedFeeds).toEqual([""]));
  await waitFor(() => expect(screen.queryByRole("button", { name: "Advanced" })).toBeNull());
});

it("a custom private GitHub release source asks for its key inside Advanced, and keeps it sealed in the shell", async () => {
  const saved: string[] = [];
  let hasKey = false;
  (window as unknown as { chiefDesktop: unknown }).chiefDesktop = {
    updates: {
      state: async () => ({ status: "idle" }),
      check: async () => ({ status: "idle" }),
      prepare: async () => ({ status: "idle" }),
      restart: async () => ({ status: "idle" }),
      skip: async () => ({ status: "idle" }),
      feed: async () => "github:me/private-releases",
      feedStatus: async () => ({ feed: "github:me/private-releases", custom: true, defaultFeed: "github:example/chief-releases" }),
      setFeed: async () => ({ status: "idle" }),
      hasKey: async () => hasKey,
      setKey: async (k: string) => (saved.push(k), (hasKey = true), { status: "idle" }),
      onState: () => () => undefined,
    },
  };
  const { UpdatesPanel, isGithubFeed } = await import("@/components/updates/update-card");
  expect(isGithubFeed("https://github.com/me/r")).toBe(true);
  expect(isGithubFeed("E:\\Releases")).toBe(false);
  render(<UpdatesPanel />);
  fireEvent.click(await screen.findByRole("button", { name: "Advanced" }));
  const field = (await screen.findByLabelText(/^Update key/)) as HTMLInputElement;
  expect(field.type).toBe("password");
  fireEvent.change(field, { target: { value: " github_pat_abc " } });
  fireEvent.click(screen.getByRole("button", { name: "Save key" }));
  await waitFor(() => expect(saved).toEqual(["github_pat_abc"]));
  expect(field.value).toBe(""); // never kept in the page
  expect(await screen.findByText(/Saved and protected by Windows/)).toBeTruthy();
});

it("the floating card has its own surface while it restarts, never bare text over the page", async () => {
  fakeShell({ status: "restarting", release: release as never, step: "Closing Chief…" });
  render(<UpdateCard compact />);
  const card = await screen.findByRole("region", { name: "App update" });
  expect(card.className).toMatch(/bg-raised/);
  expect(card.textContent).toMatch(/Closing Chief….* will be back in a moment\./);
});
