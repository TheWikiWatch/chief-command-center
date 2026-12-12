import { EventEmitter } from "node:events";
import { mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import net from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";

import { afterAll, describe, expect, it, vi } from "vitest";

import { activeWork, fromBridgeSnapshot } from "../src/active-work";
import { curatedEnv, leakedKeys, payloadLayout } from "../src/env";
import { resolvePaths } from "../src/paths";
import { envFor } from "../src/runtime";
import { ctx } from "../src/state";
import { gatewayOwner } from "../src/gateway";
import { Notifier, snippet } from "../src/notifier";
import { isFree, pickPort } from "../src/ports";
import { applyRestore } from "../src/restore";
import { bridgeToken, legacyTokenFiles, rotateBridgeToken } from "../src/secrets";
import { Store } from "../src/store";
import { BACKOFF_MS, FAILED_RETRY_MS, HEALTH_EVERY_MS, HEALTH_FAILURES, MAX_RESTARTS, Supervisor, type ChildHandle, type SupervisorEvent } from "../src/supervisor";
import { launchWeb } from "../src/web";

const tmp = mkdtempSync(path.join(tmpdir(), "chief-desktop-"));
afterAll(() => rmSync(tmp, { recursive: true, force: true }));

// runtime.ts (the children's environments) asks Electron only for the app's version.
vi.mock("electron", () => ({ app: { getVersion: () => "1.0.0" } }));

/* ------------------------------------------------------------------ supervisor */

/**
 * `pid`: "late" is Electron's utilityProcess (no pid until 'spawn', which comes a moment after the launch), "never" the
 * dashboard server before the fix (its handle kept the pid read straight after fork(): undefined). Either way the exit
 * arrives while stop() waits for it, as it does from web.ts.
 */
function harness(opts: { failLaunch?: boolean; failReady?: boolean; healthy?: () => boolean; launches?: { n: number }; pid?: "late" | "never" } = {}) {
  let now = 0;
  const timers: { at: number; fn: () => void }[] = [];
  const events: SupervisorEvent[] = [];
  let pid = 100;
  const stops: boolean[] = [];
  const sup: Supervisor = new Supervisor({
    launch: async () => {
      if (opts.launches) opts.launches.n += 1;
      if (opts.failLaunch) throw new Error("no launcher");
      const mine = ++pid;
      if (opts.pid) {
        const child: ChildHandle = {
          pid: undefined,
          stop: async (graceful: boolean) => {
            stops.push(graceful);
            // The exit comes a moment later; a late pid has arrived by then.
            await new Promise((r) => setTimeout(r, 0));
            sup.exited(1, child.pid);
          },
        };
        if (opts.pid === "late") setTimeout(() => (child.pid = mine), 0);
        return child;
      }
      return { pid: mine, stop: async (graceful: boolean) => void stops.push(graceful) };
    },
    ready: async () => {
      if (opts.failReady) throw new Error("never ready");
    },
    ...(opts.healthy ? { health: async () => opts.healthy!() } : {}),
    now: () => now,
    setTimer: (fn, ms) => {
      const t = { at: now + ms, fn };
      timers.push(t);
      return t;
    },
    clearTimer: (t) => {
      const i = timers.indexOf(t as (typeof timers)[number]);
      if (i >= 0) timers.splice(i, 1);
    },
    onEvent: (e) => events.push(e),
  });
  const advance = async (ms: number) => {
    now += ms;
    const due = timers.filter((x) => x.at <= now);
    for (const t of due) timers.splice(timers.indexOf(t), 1);
    for (const t of due) t.fn();
    for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 0));
  };
  return { sup, events, stops, advance, timers, setNow: (n: number) => (now = n), getNow: () => now };
}

describe("Supervisor", () => {
  it("starts, restarts after crashes with 1 s / 5 s / 30 s backoff, and ignores stale exits", async () => {
    const h = harness();
    await h.sup.start();
    expect(h.sup.state).toBe("running");
    const first = h.sup.child!.pid;
    h.sup.exited(1, 9999); // not our child
    expect(h.sup.state).toBe("running");
    h.sup.exited(1, first);
    expect(h.sup.state).toBe("backoff");
    expect(h.events.filter((e) => e.type === "restart-scheduled").map((e) => (e as { inMs: number }).inMs)).toEqual([BACKOFF_MS[0]]);
    await h.advance(1000);
    expect(h.sup.state).toBe("running");
    h.sup.exited(1, h.sup.child!.pid);
    await h.advance(5000);
    h.sup.exited(1, h.sup.child!.pid);
    await h.advance(30_000);
    h.sup.exited(1, h.sup.child!.pid);
    expect(h.events.filter((e) => e.type === "restart-scheduled").map((e) => (e as { inMs: number }).inMs)).toEqual([1000, 5000, 30_000, 30_000]);
  });

  it(`gives up after ${MAX_RESTARTS} restarts in 10 minutes, and Retry starts over`, async () => {
    const h = harness();
    await h.sup.start();
    for (let i = 0; i < MAX_RESTARTS; i++) {
      h.sup.exited(1, h.sup.child!.pid);
      await h.advance(30_000);
    }
    h.sup.exited(1, h.sup.child!.pid);
    expect(h.sup.state).toBe("failed");
    await h.sup.start();
    expect(h.sup.state).toBe("running");
  });

  it("an old crash leaves the 10-minute window", async () => {
    const h = harness();
    await h.sup.start();
    for (let i = 0; i < MAX_RESTARTS; i++) {
      h.sup.exited(1, h.sup.child!.pid);
      await h.advance(30_000);
    }
    await h.advance(11 * 60_000);
    h.sup.exited(1, h.sup.child!.pid);
    expect(h.sup.state).toBe("backoff");
  });

  it("an exit it asked for is never restarted, and stop is graceful", async () => {
    const h = harness();
    await h.sup.start();
    const pid = h.sup.child!.pid;
    await h.sup.stop(true);
    h.sup.exited(0, pid);
    expect(h.sup.state).toBe("stopped");
    expect(h.stops).toEqual([true]);
    expect(h.timers).toHaveLength(0);
  });

  it("a launch or readiness failure counts as a crash", async () => {
    const launch = harness({ failLaunch: true });
    await launch.sup.start();
    expect(launch.sup.state).toBe("backoff");
    // A plain sentence for the screen; what went wrong goes to the log.
    expect(launch.sup.detail).toBe("It couldn't start.");
    expect(launch.events).toContainEqual({ type: "crashed", reason: "no launcher" });
    const ready = harness({ failReady: true });
    await ready.sup.start();
    expect(ready.sup.state).toBe("backoff");
    expect(ready.stops).toEqual([false]); // the half-started child is ended
    // That child's exit, when it arrives, is expected: not a second crash.
    const before = ready.events.length;
    ready.sup.exited(1, 101);
    expect(ready.events.length).toBe(before);
  });

  it("start is idempotent: a second call while starting or running launches nothing", async () => {
    const launches = { n: 0 };
    const h = harness({ launches });
    await Promise.all([h.sup.start(), h.sup.start()]);
    await h.sup.start();
    expect(h.sup.state).toBe("running");
    expect(launches.n).toBe(1);
  });

  it(`restarts a child that stops answering (${HEALTH_FAILURES} failed probes in a row)`, async () => {
    let healthy = true;
    const h = harness({ healthy: () => healthy });
    await h.sup.start();
    const first = h.sup.child!.pid;
    await h.advance(HEALTH_EVERY_MS);
    expect(h.sup.state).toBe("running");
    healthy = false;
    for (let i = 0; i < HEALTH_FAILURES - 1; i++) await h.advance(HEALTH_EVERY_MS);
    expect(h.sup.state).toBe("running");
    await h.advance(HEALTH_EVERY_MS);
    expect(h.sup.state).toBe("backoff");
    expect(h.sup.detail).toBe("It stopped answering.");
    expect(h.stops).toEqual([false]);
    h.sup.exited(1, first); // the ended child's exit
    expect(h.sup.state).toBe("backoff");
    healthy = true;
    await h.advance(BACKOFF_MS[0]);
    expect(h.sup.state).toBe("running");
  });

  it("a child it ended that never had a pid isn't a second crash: one restart, not two (the dashboard server's loop)", async () => {
    // Before: the dashboard's handle had no pid, so its own health restart also counted the exit as a crash; two restarts
    // were scheduled, the second hit EADDRINUSE, and the loop could end in "failed" beside an untracked server.
    let healthy = true;
    const h = harness({ pid: "never", healthy: () => healthy });
    await h.sup.start();
    healthy = false;
    for (let i = 0; i < HEALTH_FAILURES; i++) await h.advance(HEALTH_EVERY_MS);
    expect(h.sup.state).toBe("backoff");
    expect(h.sup.detail).toBe("It stopped answering.");
    expect(h.events.filter((e) => e.type === "restart-scheduled")).toHaveLength(1);
    expect(h.timers).toHaveLength(1);
    healthy = true;
    await h.advance(BACKOFF_MS[0]);
    expect(h.sup.state).toBe("running");
  });

  it("a child whose pid comes after its launch (Electron sets it at 'spawn') is recognised when it is ended", async () => {
    // Not ready: ended before its pid was known, its exit then carries the pid it learned meanwhile. Before: nothing was
    // recorded for it, so that exit was a second crash (two restarts).
    const notReady = harness({ pid: "late", failReady: true });
    await notReady.sup.start();
    await notReady.advance(0);
    expect(notReady.events.filter((e) => e.type === "crashed")).toEqual([{ type: "crashed", reason: "never ready" }]);
    expect(notReady.timers).toHaveLength(1);
    // Stopped: no crash, no restart.
    const stopped = harness({ pid: "late" });
    await stopped.sup.start();
    await stopped.advance(0);
    await stopped.sup.stop(true);
    expect(stopped.sup.state).toBe("stopped");
    expect(stopped.events.some((e) => e.type === "crashed")).toBe(false);
    expect(stopped.timers).toHaveLength(0);
  });

  it("a start while it stops owns the state: stop doesn't report 'stopped' over it", async () => {
    let release!: () => void;
    let n = 0;
    const sup = new Supervisor({
      launch: async () => {
        const mine = ++n;
        // The first child takes its time to end.
        return { pid: mine, stop: () => (mine === 1 ? new Promise<void>((r) => (release = r)) : Promise.resolve()) };
      },
      ready: async () => undefined,
    });
    await sup.start();
    const stopping = sup.stop(true);
    await sup.start(); // Try now, meanwhile
    expect(sup.state).toBe("running");
    release();
    await stopping;
    // Before: "stopped", with the new child running and nobody watching it.
    expect(sup.state).toBe("running");
  });

  it("after failing, it tries again every 10 minutes", async () => {
    const launches = { n: 0 };
    const h = harness({ failLaunch: true, launches });
    await h.sup.start();
    for (let i = 0; i < MAX_RESTARTS; i++) await h.advance(30_000);
    expect(h.sup.state).toBe("failed");
    expect(h.events.some((e) => e.type === "retry-scheduled")).toBe(true);
    expect(h.sup.nextAttemptAt).toBe(h.getNow() + FAILED_RETRY_MS);
    const n = launches.n;
    await h.advance(FAILED_RETRY_MS);
    expect(launches.n).toBe(n + 1);
    expect(h.sup.state).toBe("backoff");
  });
});

describe("the dashboard server's handle", () => {
  it("learns the pid when Electron reports 'spawn', and its exit carries it", async () => {
    // Electron's utilityProcess has no pid until 'spawn'. Before: the handle kept the undefined read straight after
    // fork(), so the supervisor could match neither the exit of a server it ended nor a stale one's.
    const events = new EventEmitter();
    const child = Object.assign(events, { pid: undefined as number | undefined, stdout: null, stderr: null, kill: () => events.emit("exit", 0) });
    const exits: (number | undefined)[] = [];
    // The log is a folder, so it can't be written: the server runs regardless (and the test keeps no file open).
    const logFile = path.join(tmp, "dashboard-log-folder");
    mkdirSync(logFile, { recursive: true });
    const handle = launchWeb({ fork: () => child } as never, { serverJs: path.join(tmp, "web", "server.js"), port: 3999, env: {}, logFile }, (_code, pid) => exits.push(pid));
    expect(handle.pid).toBeUndefined();
    child.pid = 4321;
    child.emit("spawn");
    expect(handle.pid).toBe(4321);
    await handle.stop(true);
    expect(exits).toEqual([4321]);
  });
});

/* ------------------------------------------------------------------ environment */

describe("curatedEnv", () => {
  const payload = payloadLayout("C:\\App\\payload", ["git\\cmd", "ffmpeg\\bin"]);
  const ambient = {
    SystemRoot: "C:\\Windows",
    USERPROFILE: "D:\\Home\\someone",
    LOCALAPPDATA: "D:\\Home\\someone\\AppData\\Local",
    TEMP: "C:\\Temp",
    PATH: "D:\\Home\\someone\\bin;C:\\Program Files\\GitHub CLI",
    HERMES_HOME: "C:\\old\\hermes",
    OPENAI_API_KEY: "sk-ambient",
    GH_TOKEN: "ghp-ambient",
    GITHUB_TOKEN: "ambient",
    ANTHROPIC_API_KEY: "ambient",
    NODE_OPTIONS: "--require evil.js",
    HTTPS_PROXY: "http://proxy:8080",
  };

  it("never puts the payload venv's launchers on PATH (they name the release PC's folder: exit 103 elsewhere)", () => {
    const env = curatedEnv(ambient, { payload, set: {} });
    expect(env.PATH.split(";")).not.toContain("C:\\App\\payload\\venv\\Scripts");
    expect(env.PATH.split(";").slice(0, 2)).toEqual(["C:\\App\\payload\\bin", "C:\\App\\payload\\tools\\git\\cmd"]);
  });

  it("passes Windows basics and proxies, drops ambient credentials and Hermes settings, and sets its own", () => {
    const env = curatedEnv(ambient, { payload, set: { HERMES_HOME: "C:\\App\\data\\hermes", CHIEF_DASHBOARD_TOKEN: "app-token" } });
    expect(env.HERMES_HOME).toBe("C:\\App\\data\\hermes");
    expect(env.SystemRoot).toBe("C:\\Windows");
    expect(env.HTTPS_PROXY).toBe("http://proxy:8080");
    for (const k of ["OPENAI_API_KEY", "GH_TOKEN", "GITHUB_TOKEN", "ANTHROPIC_API_KEY", "NODE_OPTIONS"]) expect(env[k]).toBeUndefined();
    expect(leakedKeys(env)).toEqual(["HERMES_HOME", "CHIEF_DASHBOARD_TOKEN"]); // only what the app set itself
    const pathParts = env.PATH.split(";");
    expect(pathParts[0]).toBe("C:\\App\\payload\\bin");
    expect(pathParts).toContain("C:\\App\\payload\\tools\\git\\cmd");
    expect(pathParts).toContain("C:\\Windows\\System32");
    expect(env.PATH).not.toContain("GitHub CLI");
  });

  it("an adopted install may keep the user's PATH", () => {
    const env = curatedEnv(ambient, { payload, set: {}, inheritUserPath: true });
    expect(env.PATH).toContain("GitHub CLI");
    expect(env.GH_TOKEN).toBeUndefined();
  });

  it("leaves the per-user site-packages out of the dashboard's Python children, never out of the gateway's", () => {
    // The gateway hands its environment on to the agent's terminal, whose `python` must keep the owner's packages; the
    // gateway's own Python gets -s instead (gateway.ts launchGateway).
    const data = path.join(tmp, "env-data");
    ctx.paths = resolvePaths({ packaged: false, resourcesPath: tmp, appPath: path.join(tmp, "desktop"), env: { LOCALAPPDATA: tmp, CHIEF_DESKTOP_DATA: data, CHIEF_PAYLOAD_DIR: path.join(tmp, "env-payload") } });
    ctx.store = new Store(ctx.paths.appDir);
    ctx.hermesRoot = path.join(data, "hermes");
    expect(envFor("web").PYTHONNOUSERSITE).toBe("1");
    expect(envFor("gateway").PYTHONNOUSERSITE).toBeUndefined();
    expect(curatedEnv({ ...ambient, PYTHONNOUSERSITE: "1" }, { payload, set: {} }).PYTHONNOUSERSITE).toBeUndefined(); // nor from the user's session
  });
});

/* ------------------------------------------------------------------ ports */

describe("ports", () => {
  it("keeps a free preferred port, skips taken and avoided ones", async () => {
    const taken = new Set([3000, 3001]);
    expect(await pickPort(3000, [3002], async (p) => !taken.has(p))).toBe(3003);
    expect(await pickPort(7790, [], async () => true)).toBe(7790);
    await expect(pickPort(4000, [], async () => false, 3)).rejects.toThrow(/No free port/);
  });

  it("sees a real listener", async () => {
    const server = net.createServer().listen(0, "127.0.0.1");
    await new Promise((r) => server.once("listening", r));
    const port = (server.address() as net.AddressInfo).port;
    expect(await isFree(port)).toBe(false);
    await new Promise((r) => server.close(r));
    expect(await isFree(port)).toBe(true);
  });
});

/* ------------------------------------------------------------------ quitting */

describe("activeWork", () => {
  it("names each reason to wait, from the bridge snapshot", () => {
    const snap = fromBridgeSnapshot({ generating: true, approval: { requestId: "a1" }, roster: [{ name: "Chief", ring: "idle" }, { name: "Scout", ring: "working" }] });
    expect(activeWork(snap, "Nova")).toEqual({
      busy: true,
      reasons: ["Nova is writing a reply.", "Nova is waiting for your approval.", "Scout is working on a task."],
    });
    expect(activeWork(fromBridgeSnapshot({ generating: false, roster: [] }))).toEqual({ busy: false, reasons: [] });
    expect(activeWork(null).busy).toBe(false);
  });
});

/* ------------------------------------------------------------------ notifications */

describe("Notifier", () => {
  function fakeBridge(pages: unknown[]) {
    const calls: string[] = [];
    const fetchImpl = vi.fn(async (url: string) => {
      calls.push(String(url));
      return new Response(JSON.stringify(pages.shift() ?? { messages: [] }));
    });
    return { calls, fetchImpl: fetchImpl as unknown as typeof fetch };
  }

  it("starts from the newest message, then notifies only new replies and approvals while hidden", async () => {
    const bridge = fakeBridge([
      { messages: [{ id: 5, role: "assistant", content: "old reply" }], approval: null },
      { messages: [{ id: 6, role: "user", content: "hi" }, { id: 7, role: "assistant", content: "Here is the plan.\nStep one." }], approval: null },
      { messages: [], approval: { requestId: "r9", description: "Run the backup script" } },
      { messages: [{ id: 8, role: "assistant", content: "Done." }], approval: null },
    ]);
    const shown: [string, string][] = [];
    let hidden = true;
    const n = new Notifier({ port: () => 7790, token: "t", assistant: () => "Chief", shouldNotify: () => hidden, notify: (a, b) => shown.push([a, b]), fetchImpl: bridge.fetchImpl });
    await n.step();
    expect(shown).toEqual([]); // history is never announced
    await n.step();
    expect(bridge.calls[1]).toContain("after=5&wait=25");
    expect(shown).toEqual([["Chief", "Here is the plan. Step one."]]);
    await n.step();
    expect(shown[1]).toEqual(["Chief needs your approval", "Open the app to review this request."]);
    hidden = false;
    await n.step();
    expect(shown).toHaveLength(2); // the window is in front: no notification
    expect(bridge.calls[3]).toContain("after=7");
  });

  it("keeps approval commands and descriptions off Windows notifications, including the lock screen", async () => {
    const request = { requestId: "r1", command: "private command", reason: "private reason" };
    const bridge = fakeBridge([{}, { approval: request }, { approval: request },
      { approval: { ...request, requestId: "r2", description: "private description" } }]);
    const notify = vi.fn();
    const n = new Notifier({ port: () => 7790, token: "t", assistant: () => "Chief", shouldNotify: () => true, notify, fetchImpl: bridge.fetchImpl });
    for (let i = 0; i < 4; i++) await n.step();
    const safe = ["Chief needs your approval", "Open the app to review this request."];
    expect(notify.mock.calls).toEqual([safe, safe]);
  });

  it("an empty conversation waits for its first message (no request loop) and announces it", async () => {
    const bridge = fakeBridge([{ messages: [], approval: null }, { messages: [{ id: 1, role: "assistant", content: "Hello, I'm Chief." }], approval: null }]);
    const shown: [string, string][] = [];
    const n = new Notifier({ port: () => 7790, token: "t", assistant: () => "Ada", shouldNotify: () => true, notify: (a, b) => shown.push([a, b]), fetchImpl: bridge.fetchImpl });
    await n.step();
    expect(bridge.calls[0]).toMatch(/after=0$/);
    await n.step();
    // Before: `after` stayed 0, so every round counted as the first one and returned at once, without a wait.
    expect(bridge.calls[1]).toContain("after=0&wait=25");
    expect(shown).toEqual([["Ada", "Hello, I'm Chief."]]);
  });

  it("stop ends the open long-poll, so a stop and a start never leave two loops (or two notifications)", async () => {
    type Open = { url: string; resolve: (r: Response) => void; aborted: boolean; done: boolean };
    const requests: Open[] = [];
    const fetchImpl = ((url: string, init?: RequestInit) =>
      new Promise<Response>((resolve, reject) => {
        const entry: Open = { url: String(url), resolve: (r) => ((entry.done = true), resolve(r)), aborted: false, done: false };
        requests.push(entry);
        init?.signal?.addEventListener("abort", () => {
          entry.aborted = true;
          reject(new Error("aborted"));
        });
      })) as unknown as typeof fetch;
    const answer = (i: number, ids: number[]) => requests[i].resolve(new Response(JSON.stringify({ messages: ids.map((id) => ({ id, role: "assistant", content: `reply ${id}` })) })));
    const open = () => requests.filter((r) => !r.aborted && !r.done);
    const settle = async () => {
      for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 0));
    };
    const shown: string[] = [];
    const n = new Notifier({ port: () => 7790, token: "t", assistant: () => "Chief", shouldNotify: () => true, notify: (_a, b) => shown.push(b), fetchImpl });
    n.start();
    await settle();
    answer(0, [3]);
    await settle();
    expect(requests[1].url).toContain("after=3&wait=25"); // the long-poll is open
    n.stop();
    n.start();
    n.start(); // a second start while running changes nothing
    await settle();
    expect(requests[1].aborted).toBe(true);
    expect(open()).toHaveLength(1); // the new loop's first round
    answer(2, [3]);
    await settle();
    expect(open()).toHaveLength(1);
    answer(3, [3, 4]);
    await settle();
    expect(shown).toEqual(["reply 4"]);
    n.stop();
    await settle();
    expect(open()).toHaveLength(0);
  });

  it("keeps notifications short", () => {
    expect(snippet("x".repeat(300)).length).toBe(140);
    expect(snippet("  a \n b ")).toBe("a b");
  });
});

/* ------------------------------------------------------------------ restore orchestration */

describe("applyRestore", () => {
  function deps(over: Partial<Parameters<typeof applyRestore>[0]> = {}) {
    const log: string[] = [];
    const base: Parameters<typeof applyRestore>[0] = {
      engine: async (args) => {
        log.push(`engine ${args[0]}`);
        return args[0] === "apply" ? { ok: true, remapped: ["x"], review: [], missing_secrets: ["KEY"] } : { ok: true };
      },
      stateDir: "s",
      safetyDir: "f",
      appVersion: "1.0.0",
      stopGateway: async () => void log.push("stop"),
      startGateway: async () => void log.push("start"),
      gatewayHealthy: async () => true,
      finishInDashboard: async () => (log.push("finish"), { ok: true }),
    };
    return { log, deps: { ...base, ...over } };
  }

  it("stops, applies, starts, checks health, then finishes", async () => {
    const { log, deps: d } = deps();
    const res = await applyRestore(d);
    expect(log).toEqual(["stop", "engine apply", "start", "finish"]);
    expect(res).toEqual({ ok: true, report: { remapped: ["x"], review: [], missing_secrets: ["KEY"] } });
  });

  it("rolls back and restarts Chief when the restored setup doesn't come up", async () => {
    const { log, deps: d } = deps({ gatewayHealthy: async () => false });
    const res = await applyRestore(d);
    expect(log).toEqual(["stop", "engine apply", "start", "stop", "engine rollback", "start"]);
    expect(res.ok).toBe(false);
    expect(res.error).toMatch(/previous setup was put back/);
  });

  it("doesn't start Chief on a setup only partly put back, and says a restart finishes it", async () => {
    const { log, deps: d } = deps({
      gatewayHealthy: async () => false,
      engine: async (args) => {
        log.push(`engine ${args[0]}`);
        return args[0] === "apply" ? { ok: true } : { ok: false, action: "rollback-failed", error: "A file in it may be open." };
      },
    });
    const res = await applyRestore(d);
    expect(log).toEqual(["stop", "engine apply", "start", "stop", "engine rollback"]);
    expect(res.ok).toBe(false);
    expect(res.error).toMatch(/isn't finished: A file in it may be open\. Restart Chief Command Center/);
  });

  it("a refused apply changes nothing and restarts Chief", async () => {
    const { log, deps: d } = deps({ engine: async (args) => (log.push(`engine ${args[0]}`), { ok: false, error: "Chief is still running. Stop it before restoring." }) });
    const res = await applyRestore(d);
    expect(log).toEqual(["stop", "engine apply", "start"]);
    expect(res).toEqual({ ok: false, error: "Chief is still running. Stop it before restoring." });
  });

  it("says where it is, with the engine's own progress while it restores", async () => {
    const seen: [string, number | undefined][] = [];
    const { deps: d } = deps({
      engine: async (args, onProgress) => {
        onProgress?.(0.5);
        return args[0] === "apply" ? { ok: true, remapped: [], review: [], missing_secrets: [] } : { ok: true };
      },
      progress: (step, fraction) => seen.push([step, fraction]),
    });
    await applyRestore(d);
    expect(seen).toEqual([
      ["Stopping Chief…", undefined],
      ["Restoring…", undefined],
      ["Restoring…", 0.5],
      ["Starting Chief…", undefined],
    ]);
  });
});

/* ------------------------------------------------------------------ gateway ownership, secrets, settings */

describe("gatewayOwner", () => {
  const root = path.join(tmp, "hermes");
  const pidFile = path.join(root, "profiles", "chief", "gateway.pid");
  mkdirSync(path.dirname(pidFile), { recursive: true });
  const ours = "C:\\App\\payload\\bin\\hermes.exe";

  it("tells none, ours (an orphan) and another launcher's apart", () => {
    expect(gatewayOwner(root, ours)).toEqual({ state: "none" });
    writeFileSync(pidFile, JSON.stringify({ pid: 4242, argv: ["c:\\app\\payload\\bin\\HERMES.exe", "gateway", "run"] }));
    expect(gatewayOwner(root, ours, "chief", () => true)).toEqual({ state: "ours", pid: 4242 });
    expect(gatewayOwner(root, ours, "chief", () => false)).toEqual({ state: "none" });
    writeFileSync(pidFile, JSON.stringify({ pid: 4243, argv: ["D:\\Home\\x\\AppData\\Local\\hermes\\hermes-agent\\venv\\Scripts\\hermes.exe", "gateway", "run"] }));
    expect(gatewayOwner(root, ours, "chief", () => true)).toMatchObject({ state: "foreign", pid: 4243 });
  });
});

describe("secrets and settings", () => {
  const sealer = { isEncryptionAvailable: () => true, encryptString: (s: string) => Buffer.from(`sealed:${s}`), decryptString: (b: Buffer) => b.toString().replace(/^sealed:/, "") };

  it("creates the bridge token once, sealed, and keeps it", () => {
    const dir = path.join(tmp, "secrets");
    const first = bridgeToken(dir, sealer);
    expect(first.length).toBeGreaterThanOrEqual(32);
    expect(readFileSync(path.join(dir, "bridge-token.bin"), "utf8")).toBe(`sealed:${first}`);
    expect(bridgeToken(dir, sealer)).toBe(first);
    expect(bridgeToken(dir, sealer, "adopted-token-from-existing-install-000000")).toBe("adopted-token-from-existing-install-000000");
    expect(() => bridgeToken(dir, { ...sealer, isEncryptionAvailable: () => false })).toThrow(/DPAPI/);
    // A token sealed under a key the app can no longer reach is replaced, not a dead end at start.
    const broken = { ...sealer, decryptString: () => { throw new Error("Error while decrypting the ciphertext"); } };
    const fresh = bridgeToken(dir, broken);
    expect(fresh.length).toBeGreaterThanOrEqual(32);
    expect(readdirSync(dir).some((f) => f.startsWith("bridge-token.unreadable-"))).toBe(true);
  });

  it("finds a plain-text token an older install left, and replaces the sealed token", () => {
    const root = path.join(tmp, "hermes-legacy");
    expect(legacyTokenFiles(root)).toEqual([]);
    const file = path.join(root, "profiles", "chief", "plugins", "chief-dashboard-bridge", ".token");
    mkdirSync(path.dirname(file), { recursive: true });
    writeFileSync(file, "synthetic-not-a-credential");
    expect(legacyTokenFiles(root)).toEqual([file]);
    const dir = path.join(tmp, "secrets-rotate");
    const old = bridgeToken(dir, sealer);
    const rotated = rotateBridgeToken(dir, sealer);
    expect(rotated).not.toBe(old);
    expect(rotated.length).toBeGreaterThanOrEqual(32);
    expect(bridgeToken(dir, sealer)).toBe(rotated); // the new one is what the next start reads
  });

  it("stores the shell's settings with defaults", () => {
    const dir = path.join(tmp, "app");
    const store = new Store(dir);
    expect(store.value.ports).toEqual({ ui: 3000, bridge: 7790 });
    store.save({ ports: { ui: 3004, bridge: 7791 }, closeNoticeShown: true });
    expect(new Store(dir).value).toMatchObject({ ports: { ui: 3004, bridge: 7791 }, closeNoticeShown: true, startAtLogin: true });
  });

  it("keeps the previous file as a backup and leaves no temporary file behind", () => {
    const dir = path.join(tmp, "app-bak");
    const store = new Store(dir);
    store.save({ hermesRoot: "D:\\Adopted\\hermes" });
    store.save({ hermesRoot: "D:\\Adopted\\hermes", closeNoticeShown: true });
    expect(JSON.parse(readFileSync(path.join(dir, "desktop.json.bak"), "utf8"))).toMatchObject({ hermesRoot: "D:\\Adopted\\hermes", closeNoticeShown: false });
    expect(readdirSync(dir).sort()).toEqual(["desktop.json", "desktop.json.bak"]);
  });

  it("reads a damaged file from its backup, and never saves over one it can't read at all", () => {
    // Before: a damaged desktop.json silently reset the app, and the next save wrote the defaults over it (an adopted
    // install lost its Hermes root).
    const dir = path.join(tmp, "app-damaged");
    mkdirSync(dir, { recursive: true });
    writeFileSync(path.join(dir, "desktop.json"), '{"hermesRoot": "D:\\\\Adop');
    writeFileSync(path.join(dir, "desktop.json.bak"), JSON.stringify({ hermesRoot: "D:\\Adopted\\hermes", adopted: true }));
    const restored = new Store(dir);
    expect(restored.problem).toBe("restored");
    expect(restored.value).toMatchObject({ hermesRoot: "D:\\Adopted\\hermes", adopted: true });
    restored.save({ closeNoticeShown: true });
    // The damaged file was never copied over the good backup.
    expect(JSON.parse(readFileSync(path.join(dir, "desktop.json.bak"), "utf8")).closeNoticeShown).toBeUndefined();
    expect(new Store(dir).value).toMatchObject({ hermesRoot: "D:\\Adopted\\hermes", closeNoticeShown: true });

    const lost = path.join(tmp, "app-lost");
    mkdirSync(lost, { recursive: true });
    writeFileSync(path.join(lost, "desktop.json"), "{ not json");
    const store = new Store(lost);
    expect(store.problem).toBe("unreadable");
    expect(store.value.hermesRoot).toBe("");
    store.save({ ports: { ui: 3001, bridge: 7791 } });
    expect(readFileSync(path.join(lost, "desktop.json"), "utf8")).toBe("{ not json");
    expect(store.value.ports.ui).toBe(3001); // still used for this run
  });

  it("an empty file held nothing to keep: it's a first run, and saves go ahead", () => {
    const dir = path.join(tmp, "app-empty");
    mkdirSync(dir, { recursive: true });
    writeFileSync(path.join(dir, "desktop.json"), "");
    const store = new Store(dir);
    expect(store.problem).toBe("");
    store.save({ closeNoticeShown: true });
    expect(new Store(dir).value.closeNoticeShown).toBe(true);
  });
});
