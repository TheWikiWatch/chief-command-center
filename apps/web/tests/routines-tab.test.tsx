import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { RoutinesTab, RUN_WATCH_MS, scheduleText } from "@/components/fleet/routines-tab";
import { permittedOperation } from "@/lib/proxy-policy";
import { lastResult, routinesApi } from "@/lib/routines-client";
import type { TeamRoutine } from "@/lib/routines-client";

const base: Omit<TeamRoutine, "id" | "profile" | "bot" | "name" | "prompt" | "schedule"> = {
  enabled: true,
  state: "scheduled",
  nextRun: null,
  lastRun: null,
  lastStatus: null,
  lastError: null,
  lastOutput: "",
  thread: "main",
  silent: false,
  kind: "agent",
  builtIn: false,
  skills: [],
};
const ROUTINES: TeamRoutine[] = [
  { ...base, id: "a1", profile: "chief", bot: "Chief", name: "Morning brief", prompt: "Summarize today.", schedule: { kind: "weekdays", time: "07:30", text: "Weekdays at 07:30" } },
  {
    ...base,
    id: "b2",
    profile: "research-desk",
    bot: "Sam",
    name: "Source sweep",
    prompt: "Find papers.",
    schedule: { kind: "daily", time: "06:00", text: "Every day at 06:00" },
    lastRun: "2026-10-01T06:00:00",
    lastStatus: "error",
    lastError: "Provider timed out",
    thread: "t-1234abcd",
  },
  { ...base, id: "c3", profile: "chief", bot: "Chief", name: "Second Brain: nightly", prompt: "Tidy.", builtIn: true, schedule: { kind: "daily", time: "22:00", text: "Every day at 22:00" } },
];

function route() {
  const posts: { path: string; body: Record<string, unknown> }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = new URL(String(input), "http://127.0.0.1:3100").pathname.replace("/api/bridge/", "");
      if (init?.method === "POST") {
        const body = JSON.parse(String(init.body)) as Record<string, unknown>;
        posts.push({ path, body });
        const found = ROUTINES.find((r) => r.id === body.id && r.profile === body.profile);
        return Response.json({ ok: true, routine: found ? { ...found, ...("enabled" in body ? { enabled: body.enabled } : {}) } : undefined });
      }
      if (path === "routines")
        return Response.json({ ok: true, routines: ROUTINES, bots: [{ id: "chief", name: "Chief" }, { id: "research-desk", name: "Sam" }] });
      if (path === "threads")
        return Response.json({ ok: true, threads: [{ id: "main", title: "Main", archived: false }, { id: "t-1234abcd", title: "Research", archived: false }] });
      return Response.json({ ok: false }, { status: 404 });
    }),
  );
  return posts;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it("lists the owner's routines and the built-in ones apart, with a failed run called out", async () => {
  route();
  render(<RoutinesTab people={[]} />);
  const mine = (await screen.findByRole("heading", { name: "Your routines" })).closest("section")!;
  expect(within(mine).getByText("Morning brief")).toBeInTheDocument();
  expect(within(mine).getByText(/Every day at 06:00.*Research/)).toBeInTheDocument();
  expect(within(mine).getByText(/Failed/)).toBeInTheDocument();
  const built = screen.getByRole("heading", { name: "Built in" }).closest("section")!;
  expect(within(built).getByText("Nightly")).toBeInTheDocument();
  expect(within(built).getByText(/^Second Brain · Every day at 22:00/)).toBeInTheDocument();
});

it("names unavailable profiles and refreshes a partial list without suggesting all schedules vanished", async () => {
  const posts = route();
  vi.spyOn(routinesApi, "list").mockResolvedValueOnce({
    ok: true, partial: true, unavailableProfiles: ["research-desk"], bots: [{ id: "research-desk", name: "Sam" }], routines: [],
  });
  render(<RoutinesTab people={[]} />);
  expect(await screen.findByText(/Routines may be missing for Sam/)).toBeInTheDocument();
  expect(screen.queryByText("No routines yet.")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Check again" }));
  expect(await screen.findByText("Source sweep")).toBeInTheDocument();
  expect(screen.queryByText(/Routines may be missing/)).toBeNull();
  expect(posts).toHaveLength(0);
});

it("switches a routine off from the list", async () => {
  const posts = route();
  render(<RoutinesTab people={[]} />);
  fireEvent.click(await screen.findByRole("switch", { name: "Morning brief on" }));
  await waitFor(() => expect(posts).toEqual([{ path: "routines/update", body: { profile: "chief", id: "a1", enabled: false } }]));
  expect(screen.getByRole("switch", { name: "Morning brief off" })).toHaveAttribute("aria-checked", "false");
});

it("changes only the correct profile when two bots have the same job ID, even after an older poll resolves", async () => {
  ROUTINES.push({ ...ROUTINES[1], id: "a1", name: "Peer review" });
  try {
    const posts = route();
    render(<RoutinesTab people={[]} />);
    const toggle = await screen.findByRole("switch", { name: "Peer review on" });
    const stale = Promise.withResolvers<Awaited<ReturnType<typeof routinesApi.list>>>();
    vi.spyOn(routinesApi, "list").mockReturnValueOnce(stale.promise);
    fireEvent(document, new Event("visibilitychange"));
    expect(routinesApi.list).toHaveBeenCalledTimes(1);
    fireEvent.click(toggle);
    await waitFor(() => expect(screen.getByRole("switch", { name: "Peer review off" })).toBeEnabled());
    stale.resolve({ ok: true, routines: ROUTINES, bots: [] });
    await stale.promise;
    expect(screen.getByRole("switch", { name: "Morning brief on" })).toBeEnabled();
    expect(screen.getByRole("switch", { name: "Peer review off" })).toBeEnabled();
    expect(posts).toEqual([{ path: "routines/update", body: { profile: "research-desk", id: "a1", enabled: false } }]);
  } finally {
    ROUTINES.pop();
  }
});

it("never applies a different bot’s receipt or retries the write", async () => {
  route();
  const action = vi.spyOn(routinesApi, "update").mockResolvedValue({ ok: true, routine: { ...ROUTINES[0], enabled: false, profile: "other" } });
  render(<RoutinesTab people={[]} />);
  fireEvent.click(await screen.findByRole("switch", { name: "Morning brief on" }));
  expect(await screen.findByText(/confirm this routine/)).toBeInTheDocument();
  expect(await screen.findByRole("switch", { name: "Morning brief on" })).toBeEnabled();
  expect(action).toHaveBeenCalledTimes(1);
});

it("warns before resuming a paused schedule and never claims a queued job already started", async () => {
  ROUTINES.push({ ...ROUTINES[0], id: "paused", name: "Paused work", enabled: false, state: "paused" });
  try {
    const posts = route();
    render(<RoutinesTab people={[]} />);
    fireEvent.click(await screen.findByRole("button", { name: /Paused work/ }));
    expect(await screen.findByText(/turns its schedule back on/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Run now" })).toBeNull();
    expect(posts).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Resume and run" }));
    expect(await screen.findByText(/Waiting for the scheduler/)).toBeInTheDocument();
    expect(posts).toEqual([{ path: "routines/run", body: { profile: "chief", id: "paused" } }]);
  } finally {
    ROUTINES.pop();
  }
});

it("keeps a completed one-off readable and prevents silent reactivation or recreation when it expires", async () => {
  ROUTINES.push({ ...ROUTINES[0], id: "past", name: "One-off scan", enabled: false, state: "completed" });
  try {
    const posts = route();
    render(<RoutinesTab people={[]} />);
    const row = await screen.findByRole("button", { name: /One-off scan/ });
    expect(screen.queryByRole("switch", { name: /One-off scan/ })).toBeNull();
    fireEvent.click(row);
    expect(await screen.findByText("Completed")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Resume and run|Run now/ })).toBeNull();
    vi.spyOn(routinesApi, "list").mockResolvedValueOnce({ ok: true, routines: ROUTINES.slice(0, -1), bots: [] });
    fireEvent(document, new Event("visibilitychange"));
    expect(await screen.findByRole("button", { name: "Back to routines" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Create routine" })).toBeNull();
    expect(posts).toHaveLength(0);
  } finally {
    ROUTINES.pop();
  }
});

it("distinguishes an unconfirmed delivery from a quiet run without retrying either", async () => {
  const last = { ...ROUTINES[0], lastRun: "2026-10-01T06:00:00", lastStatus: "ok" };
  ROUTINES.push({ ...last, id: "quiet", name: "Monitor", lastRunSilent: true, lastOutput: "An old report" },
    { ...last, id: "unconfirmed", name: "Weekly report", deliveryUnverified: true });
  try {
    const posts = route();
    render(<RoutinesTab people={[]} />);
    expect(await screen.findByText("Quiet run")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Weekly report.*Delivery unconfirmed/ }));
    expect(await screen.findByText(/Check there before running it again/)).toBeInTheDocument();
    expect(screen.queryByText(/Delivery pending|Ran fine/)).toBeNull();
    expect(posts).toHaveLength(0);
  } finally {
    ROUTINES.splice(-2);
  }
});

it("creates a weekly routine for a bot that reports into a thread", async () => {
  const posts = route();
  render(<RoutinesTab people={[]} />);
  fireEvent.click(await screen.findByRole("button", { name: "New routine" }));
  const create = await screen.findByRole("button", { name: "Create routine" });
  expect(create).toBeDisabled();
  fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Friday review" } });
  fireEvent.change(screen.getByLabelText("What it should do"), { target: { value: "Review the week." } });
  fireEvent.click(screen.getByRole("radio", { name: "Weekly" }));
  const days = screen.getByRole("group", { name: "Days" });
  fireEvent.click(within(days).getByRole("button", { name: "Mo" })); // Monday was the default: now off
  fireEvent.click(within(days).getByRole("button", { name: "Fr" }));
  fireEvent.change(screen.getByLabelText("At"), { target: { value: "16:00" } });
  expect(screen.getByText(/Fri at 16:00/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("radio", { name: "Sam" }));
  await waitFor(() => expect(screen.getByRole("option", { name: "Research" })).toBeInTheDocument());
  fireEvent.change(screen.getByLabelText("Reports to"), { target: { value: "t-1234abcd" } });
  fireEvent.click(create);
  await waitFor(() =>
    expect(posts[0]).toEqual({
      path: "routines",
      body: { profile: "research-desk", name: "Friday review", prompt: "Review the week.", schedule: { kind: "weekly", time: "16:00", days: [5] }, thread: "t-1234abcd", paused: false, pin: false, alerts: "on", catchUp: true },
    }),
  );
  expect(await screen.findByText("Friday review is scheduled.")).toBeInTheDocument();
});

it("a new routine can start paused, pinned to the bot's model, with failure alerts muted", async () => {
  const posts = route();
  render(<RoutinesTab people={[]} />);
  fireEvent.click(await screen.findByRole("button", { name: "New routine" }));
  fireEvent.change(await screen.findByLabelText("Name"), { target: { value: "Digest" } });
  fireEvent.change(screen.getByLabelText("What it should do"), { target: { value: "Digest the news." } });
  fireEvent.click(screen.getByRole("radio", { name: "Sam" }));
  expect(screen.getByRole("radio", { name: "Follows Sam" })).toBeChecked();
  fireEvent.click(screen.getByRole("radio", { name: "Pinned" }));
  expect(screen.getByText(/Keeps the model Sam has now/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("switch", { name: "Tell me when it fails" }));
  fireEvent.click(screen.getByRole("switch", { name: "Start the schedule now" }));
  fireEvent.click(screen.getByRole("button", { name: "Create routine" }));
  await waitFor(() => expect(posts[0]?.body).toMatchObject({ profile: "research-desk", paused: true, pin: true, alerts: "muted" }));
  expect(await screen.findByText(/saved, paused/)).toBeInTheDocument();
});

it("pinning or muting a routine later sends only that", async () => {
  ROUTINES[0].model = { pinned: false, model: "example/model-a", provider: "openrouter" };
  const posts = route();
  render(<RoutinesTab people={[]} />);
  fireEvent.click(await screen.findByRole("button", { name: /Morning brief/ }));
  expect(await screen.findByText(/now example\/model-a/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("radio", { name: "Pinned" }));
  fireEvent.click(screen.getByRole("switch", { name: "Tell me when it fails" }));
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(posts[0]).toEqual({ path: "routines/update", body: { profile: "chief", id: "a1", pin: true, alerts: "muted" } }));
  delete ROUTINES[0].model;
});

it("a built-in routine keeps its words; only what changed is sent", async () => {
  const posts = route();
  render(<RoutinesTab people={[]} />);
  fireEvent.click(await screen.findByRole("button", { name: /Nightly/ }));
  expect(await screen.findByLabelText("Name")).toBeDisabled();
  expect(screen.getByLabelText("What it should do")).toBeDisabled();
  expect(screen.queryByRole("button", { name: "Delete…" })).toBeNull();
  const save = screen.getByRole("button", { name: "Save changes" });
  expect(save).toBeDisabled();
  fireEvent.change(screen.getByLabelText("At"), { target: { value: "21:15" } });
  fireEvent.click(save);
  await waitFor(() => expect(posts[0]).toEqual({ path: "routines/update", body: { profile: "chief", id: "c3", schedule: { kind: "daily", time: "21:15" } } }));
});

it("shows why the last run failed, runs now, and deletes only after confirming", async () => {
  const posts = route();
  render(<RoutinesTab people={[]} />);
  fireEvent.click(await screen.findByRole("button", { name: /Source sweep/ }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Provider timed out");
  fireEvent.click(screen.getByRole("button", { name: "Run now" }));
  await waitFor(() => expect(posts[0]).toEqual({ path: "routines/run", body: { profile: "research-desk", id: "b2" } }));
  fireEvent.click(screen.getByRole("button", { name: "Delete…" }));
  expect(posts).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "Delete routine" }));
  await waitFor(() => expect(posts[1]).toEqual({ path: "routines/delete", body: { profile: "research-desk", id: "b2" } }));
});

it("describes schedules and results in plain words", () => {
  expect(scheduleText({ kind: "weekly", time: "09:00", days: [5, 1] })).toBe("Mon, Fri at 09:00");
  expect(scheduleText({ kind: "hourly", every: 1 })).toBe("Every hour");
  expect(scheduleText({ kind: "weekly", time: "09:00", days: [] })).toBe("Pick at least one day");
  expect(lastResult({ lastRun: null, lastStatus: null })).toBeNull();
  expect(lastResult({ lastRun: "x", lastStatus: null })?.text).toBe("Result unknown");
  expect(lastResult({ lastRun: "x", lastStatus: "delivery_queued", deliveryUnverified: true })?.text).toBe("Delivery pending");
  expect(lastResult({ lastRun: "x", lastStatus: "delivery_failed", lastRunSilent: true })?.bad).toBe(true);
  expect(lastResult({ lastRun: "x", lastStatus: "success", lastRunSilent: true, deliveryUnverified: true })?.text).toBe("Quiet run");
  expect(lastResult({ lastRun: "x", lastStatus: "ok" })).toEqual({ text: "Ran fine", bad: false });
  expect(lastResult({ lastRun: "x", lastStatus: "blocked_config" })).toEqual({ text: "Blocked", bad: true });
  expect(lastResult({ lastRun: "x", lastStatus: "delivery_failed" })?.bad).toBe(true);
  expect(lastResult({ lastRun: "x", lastStatus: "delivery_queued" })).toEqual({ text: "Delivery pending", bad: false, pending: true });
  // Hermes 0.23: a run the owner stopped is not a failure.
  expect(lastResult({ lastRun: "x", lastStatus: "cancelled" })).toEqual({ text: "Stopped", bad: false, stopped: true });
});

it("a queued result stays pending in the list and details until Hermes confirms delivery", async () => {
  ROUTINES.push({ ...ROUTINES[0], id: "q5", name: "Queued result", lastRun: "2026-10-01T06:00:00", lastStatus: "delivery_queued", lastError: null });
  try {
    route();
    render(<RoutinesTab people={[]} />);
    const row = await screen.findByRole("button", { name: /Queued result/ });
    expect(within(row).getByText("Delivery pending")).toBeTruthy();
    fireEvent.click(row);
    await waitFor(() => expect(screen.getByText("Delivery pending")).toHaveClass("text-fg-3"));
    expect(screen.queryByText(/^(Failed|Ran fine)$/)).toBeNull();
  } finally {
    ROUTINES.pop();
  }
});

it.each(["ok", "delivery_failed"])("refreshes a previously queued delivery until it becomes %s, then stops", async (status) => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const before = ROUTINES[0];
  try {
    ROUTINES[0] = { ...before, lastRun: "2026-10-01T06:00:00", lastStatus: "delivery_queued" };
    route();
    const reads = () => vi.mocked(fetch).mock.calls.filter(([input]) => String(input).endsWith("/routines")).length;
    render(<RoutinesTab people={[]} />);
    fireEvent.click(await screen.findByRole("button", { name: /Morning brief/ }));
    await waitFor(() => expect(screen.getByText("Delivery pending")).toHaveClass("text-fg-3"));
    const pending = reads();
    ROUTINES[0] = { ...ROUTINES[0], lastStatus: status };
    await vi.advanceTimersByTimeAsync(RUN_WATCH_MS * 4);
    expect(await screen.findByText(status === "ok" ? "Ran fine" : "Ran, not delivered")).toBeTruthy();
    expect(reads()).toBe(pending + 1);
    await vi.advanceTimersByTimeAsync(RUN_WATCH_MS * 8);
    expect(reads()).toBe(pending + 1);
  } finally {
    ROUTINES[0] = before;
    vi.useRealTimers();
  }
});

it("a run the owner stopped says Stopped, not Failed", async () => {
  ROUTINES.push({ ...ROUTINES[0], id: "e5", name: "Long research", lastRun: "2026-10-01T06:00:00", lastStatus: "cancelled", lastError: null });
  try {
    route();
    render(<RoutinesTab people={[]} />);
    const mine = (await screen.findByRole("heading", { name: "Your routines" })).closest("section")!;
    const row = within(mine).getByRole("button", { name: /Long research/ });
    expect(within(row).queryByText(/Failed|Stopped/)).toBeNull(); // the list calls out only what went wrong
    fireEvent.click(row);
    const said = await screen.findByText("Stopped");
    expect(said).toHaveClass("text-fg-3");
    expect(screen.queryByText("Failed")).toBeNull();
  } finally {
    ROUTINES.pop();
  }
});

it("a running routine says so, and Stop takes the place of Run now", async () => {
  ROUTINES.push({ ...ROUTINES[0], id: "f6", name: "Big crawl", running: { since: "2026-11-10T08:02:00" } });
  try {
    const posts = route();
    render(<RoutinesTab people={[]} />);
    const row = await screen.findByRole("button", { name: /Big crawl/ });
    expect(within(row).getByText("Running now")).toBeInTheDocument();
    fireEvent.click(row);
    expect(await screen.findByText("Running")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Run now" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Stop this run" }));
    await waitFor(() => expect(posts[0]).toEqual({ path: "routines/stop", body: { profile: "chief", id: "f6" } }));
    expect(await screen.findByText(/keeps its schedule/)).toBeInTheDocument();
  } finally {
    ROUTINES.pop();
  }
});

it("reports a stop that arrived after completion without claiming it cancelled work", async () => {
  ROUTINES.push({ ...ROUTINES[0], id: "ended", name: "Short job", running: { since: null } });
  try {
    route();
    vi.spyOn(routinesApi, "stop").mockResolvedValue({ ok: true, stopped: false });
    render(<RoutinesTab people={[]} />);
    fireEvent.click(await screen.findByRole("button", { name: /Short job/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Stop this run" }));
    expect(await screen.findByText(/already finished/)).toBeInTheDocument();
    expect(screen.queryByText(/Stopping this run/)).toBeNull();
  } finally {
    ROUTINES.pop();
  }
});

it("after Run now the list is re-read until the run shows, and again until it ends", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const before = ROUTINES[0];
  try {
    const posts = route();
    const reads = () => vi.mocked(fetch).mock.calls.filter(([input]) => String(input).endsWith("/routines")).length;
    render(<RoutinesTab people={[]} />);
    fireEvent.click(await screen.findByRole("button", { name: /Morning brief/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Run now" }));
    await waitFor(() => expect(posts[0]).toEqual({ path: "routines/run", body: { profile: "chief", id: "a1" } }));
    // The scheduler picks it up at its next tick.
    ROUTINES[0] = { ...before, running: { since: "2026-11-10T08:02:00" } };
    await vi.advanceTimersByTimeAsync(RUN_WATCH_MS);
    expect(await screen.findByRole("button", { name: "Stop this run" })).toBeInTheDocument();
    ROUTINES[0] = { ...before, lastRun: "2026-11-10T08:03:00", lastStatus: "ok" };
    await vi.advanceTimersByTimeAsync(RUN_WATCH_MS);
    expect(await screen.findByRole("button", { name: "Run now" })).toBeInTheDocument();
    // Done and past the watch: no more reading.
    await vi.advanceTimersByTimeAsync(120_000);
    const settled = reads();
    await vi.advanceTimersByTimeAsync(RUN_WATCH_MS * 3);
    expect(reads()).toBe(settled);
  } finally {
    ROUTINES[0] = before;
    vi.useRealTimers();
  }
});

it("a time the PC was off can be skipped, and only that is sent", async () => {
  const posts = route();
  render(<RoutinesTab people={[]} />);
  fireEvent.click(await screen.findByRole("button", { name: /Morning brief/ }));
  const catchUp = await screen.findByRole("switch", { name: "Catch up after the PC was off" });
  expect(catchUp).toHaveAttribute("aria-checked", "true");
  fireEvent.click(catchUp);
  expect(screen.getByText(/missed is skipped/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(posts[0]).toEqual({ path: "routines/update", body: { profile: "chief", id: "a1", catchUp: false } }));
});

it("stops a routine's run in progress through the bridge", async () => {
  const posts = route();
  await expect(routinesApi.stop("research-desk", "b2")).resolves.toMatchObject({ ok: true });
  expect(posts).toEqual([{ path: "routines/stop", body: { profile: "research-desk", id: "b2" } }]);
});

it("the proxy forwards the routine routes and nothing else under routines", () => {
  expect(permittedOperation("bridge", "GET", ["routines"])).toBe(true);
  for (const op of ["routines", "routines/update", "routines/run", "routines/stop", "routines/delete"]) expect(permittedOperation("bridge", "POST", op.split("/"))).toBe(true);
  expect(permittedOperation("bridge", "POST", ["routines", "purge"])).toBe(false);
  expect(permittedOperation("bridge", "GET", ["routines", "run"])).toBe(false);
});

it("says when a job sends its results outside the app, runs a script, or was made by a bot in a chat", async () => {
  ROUTINES.push({
    ...ROUTINES[0],
    id: "d4",
    name: "Inbox digest",
    deliver: "telegram:555",
    external: true,
    createdByBot: true,
    script: "collect.py",
    silent: false,
  });
  try {
    route();
    render(<RoutinesTab people={[]} />);
    expect(await screen.findByText("made by Chief in a chat · sends results to telegram:555 · runs collect.py")).toBeInTheDocument();
    expect(screen.getAllByText(/sends results to/)).toHaveLength(1); // the others stay in the app
  } finally {
    ROUTINES.pop();
  }
});
