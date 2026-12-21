import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { NowPanel } from "@/components/today/now-panel";
import { inProgress, needsYou, readDismissed, writeDismissed } from "@/lib/home-now";
import { liveWakeEvery, resetLiveForTests } from "@/lib/live";
import type { TeamRoutine } from "@/lib/routines-client";
import type { ChatThread } from "@/lib/threads-client";
import type { ExecApproval, Person } from "@/lib/types";

const thread = (id: string, extra: Partial<ChatThread> = {}): ChatThread => ({ id, title: id === "main" ? "Main chat" : `Thread ${id}`, named: true, created: 1, archived: false, lastActivity: 1, working: false, question: false, approval: false, ...extra });
const person = (id: string, extra: Partial<Person> = {}) => ({ id, name: `${id} - Helper`, title: id, isChief: false, ring: "idle", jobTitle: "", shape: "", color: "#30a46c", ...extra }) as Person;
const routine = (id: string, extra: Partial<TeamRoutine> = {}) => ({ id, profile: "ada", bot: "Ada", name: `Routine ${id}`, enabled: true, builtIn: false, lastRun: "2026-12-21T07:30:00Z", lastStatus: "ok", running: null, ...extra }) as TeamRoutine;
const approval: ExecApproval = { requestId: "r1", command: "git push\n --force", reason: "Rewrites history", allowPermanent: true, allowSession: true };
const nothing = { assistant: "Nova", threads: [], current: "main", approval: null, people: [], routines: [], fleetFlags: 0 };

beforeEach(() => localStorage.clear());
afterEach(cleanup);

it("puts approvals first, then questions, then what stopped, and says each once", () => {
  const items = needsYou({
    ...nothing,
    threads: [thread("a", { question: true }), thread("main", { approval: true, question: true }), thread("b", { approval: true }), thread("old", { question: true, archived: true })],
    approval,
    people: [person("chief", { isChief: true, ring: "failed" }), person("Otto", { ring: "failed", jobTitle: "Invoice check" }), person("Ada")],
    routines: [routine("x", { lastStatus: "error" }), routine("y"), routine("off", { lastStatus: "error", enabled: false }), routine("again", { lastStatus: "error", running: { since: null } })],
    fleetFlags: 1,
  });
  expect(items.map((i) => [i.title, i.tone, i.dismissible])).toEqual([
    ["Nova needs your approval", "warn", false],
    ["Nova needs your approval", "warn", false],
    ["Nova asked you a question", "warn", false],
    ["Otto is blocked", "danger", true],
    ["Routine x didn't finish", "danger", true],
    ["1 suggestion in Fleet Health", "neutral", true],
  ]);
  expect(items[0]).toMatchObject({ detail: "Rewrites history", target: { kind: "thread", thread: "main", approval: true } });
  expect(items[1].detail).toBe("Thread b");
  expect(items[3].detail).toBe("Invoice check");
});

it("the open chat's approval shows before the thread list knows about it", () => {
  expect(needsYou({ ...nothing, approval, threads: [] })[0].target).toEqual({ kind: "thread", thread: "main", approval: true });
});

it("a failure put away stays away until it happens again", () => {
  const key = (lastRun: string) => needsYou({ ...nothing, routines: [routine("x", { lastStatus: "error", lastRun })] })[0].key;
  writeDismissed([key("2026-12-21T07:30:00Z")]);
  expect(readDismissed()).toContain(key("2026-12-21T07:30:00Z"));
  expect(readDismissed()).not.toContain(key("2026-12-22T07:30:00Z"));
});

it("in progress: the chief's threads, the helpers at work and running routines, never what waits on the owner", () => {
  const work = inProgress({
    assistant: "Nova",
    threads: [thread("a", { working: true }), thread("b", { working: true, approval: true })],
    people: [person("chief", { isChief: true, ring: "working" }), person("Ada", { ring: "working", jobTitle: "Compare quotes" })],
    routines: [routine("x", { running: { since: null } })],
  });
  expect(work.map((w) => [w.title, w.detail])).toEqual([["Nova", "Thread a"], ["Ada", "Compare quotes"], ["Routine x", "Routine · Ada"]]);
});

it("each row opens the thing itself; only what stopped can be put away", () => {
  const onGo = vi.fn();
  const dismiss = vi.fn();
  const needs = needsYou({ ...nothing, approval, people: [person("Otto", { ring: "failed" })] });
  render(<NowPanel now={{ needs, work: [], status: "ready", dismiss }} onGo={onGo} />);
  fireEvent.click(screen.getByRole("button", { name: /needs your approval/ }));
  expect(onGo).toHaveBeenCalledWith({ kind: "thread", thread: "main", approval: true });
  expect(screen.getAllByRole("button", { name: /^Dismiss/ })).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "Dismiss: Otto is blocked" }));
  expect(dismiss).toHaveBeenCalledWith("blocked:Otto:");
});

it("never says all clear while the chief isn't answering", () => {
  const view = render(<NowPanel now={{ needs: [], work: [], status: "stale", dismiss: vi.fn() }} onGo={vi.fn()} />);
  expect(screen.getByRole("status")).toHaveTextContent("Not connected to Nova yet, so this may be out of date.");
  view.rerender(<NowPanel now={{ needs: [], work: [], status: "ready", dismiss: vi.fn() }} onGo={vi.fn()} />);
  expect(screen.getByRole("status")).toHaveTextContent("Nothing needs you right now.");
});

it("a streamed reply's changes refresh the lists once a second, and once more at the end", () => {
  vi.useFakeTimers();
  let change = () => {};
  vi.stubGlobal("EventSource", class {
    addEventListener(_: string, fn: () => void) { change = fn; }
    close() {}
  });
  try {
    const fire = vi.fn();
    const off = liveWakeEvery(1000)(fire);
    change();
    vi.advanceTimersByTime(60);
    const first = fire.mock.calls.length;
    expect(first).toBeGreaterThan(0);
    for (let i = 0; i < 20; i++) { change(); vi.advanceTimersByTime(60); }
    vi.advanceTimersByTime(1000);
    expect(fire.mock.calls.length - first).toBeGreaterThan(0);
    expect(fire.mock.calls.length - first).toBeLessThanOrEqual(3);
    off();
  } finally {
    resetLiveForTests();
    vi.unstubAllGlobals();
    vi.useRealTimers();
  }
});
