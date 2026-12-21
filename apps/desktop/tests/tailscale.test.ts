import { EventEmitter } from "node:events";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

import { afterAll, describe, expect, it, vi } from "vitest";

import { phonePolicy, phoneStartupReady, rememberPhonePolicy, restartWeb } from "../src/phone";
import { ctx } from "../src/state";
import { choosePort, consentUrl, disableServe, enableServe, findTailscale, parseServe, parseStatus, phoneUrl, readState, type Exec } from "../src/tailscale";

const STATUS = JSON.stringify({
  BackendState: "Running",
  Self: { DNSName: "desk.example-tailnet.ts.net.", UserID: 42 },
  User: { "42": { LoginName: "owner@example.com" }, "7": { LoginName: "guest@example.com" } },
  CertDomains: ["desk.example-tailnet.ts.net"],
});

const SERVE = JSON.stringify({
  TCP: { "443": { HTTPS: true }, "8443": { HTTPS: true } },
  Web: {
    "desk.example-tailnet.ts.net:443": { Handlers: { "/": { Proxy: "http://127.0.0.1:3000" } } },
    "desk.example-tailnet.ts.net:8443": { Handlers: { "/": { Proxy: "http://127.0.0.1:7420" } } },
  },
});

describe("reading Tailscale", () => {
  it("finds this PC's name, owner and whether HTTPS certificates are on", () => {
    expect(parseStatus(STATUS)).toEqual({ backend: "Running", dnsName: "desk.example-tailnet.ts.net", login: "owner@example.com", https: true });
    expect(parseStatus(JSON.stringify({ BackendState: "NeedsLogin", CertDomains: null }))).toEqual({ backend: "NeedsLogin", dnsName: "", login: "", https: false });
  });

  it("lists HTTPS Serve entries and marks the one that serves the dashboard", () => {
    expect(parseServe(SERVE, 3000)).toEqual([
      { port: 443, target: "http://127.0.0.1:3000", ours: true },
      { port: 8443, target: "http://127.0.0.1:7420", ours: false },
    ]);
    expect(parseServe(SERVE, 3001).every((e) => !e.ours)).toBe(true);
    expect(parseServe(JSON.stringify({ Web: { "h:443": { Handlers: { "/": { Proxy: "localhost:3000" } } } } }), 3000)[0].ours).toBe(true);
    expect(parseServe("{}", 3000)).toEqual([]);
    expect(parseServe("", 3000)).toEqual([]);
  });

  it("reads the state through the CLI, and only asks about Serve when Tailscale runs", async () => {
    const calls: string[][] = [];
    const exec: Exec = async (_f, args) => (calls.push(args), { code: 0, out: args[0] === "status" ? STATUS : SERVE });
    const state = await readState(3000, "tailscale.exe", exec);
    expect(state.serve.find((e) => e.ours)?.port).toBe(443);
    expect(calls).toEqual([["status", "--json"], ["serve", "status", "--json"]]);
    expect((await readState(3000, "", exec)).installed).toBe(false);
    const stopped = await readState(3000, "tailscale.exe", async () => ({ code: 0, out: JSON.stringify({ BackendState: "Stopped" }) }));
    expect(stopped).toMatchObject({ installed: true, backend: "Stopped", serve: [] });
    expect((await readState(3000, "tailscale.exe", async () => ({ code: 1, out: "failed to connect" }))).error).toMatch(/isn't answering/);
  });
});

describe("choosing the Serve port", () => {
  const entries = parseServe(SERVE, 3001);
  it("keeps the dashboard's own port, else takes 443, else the first free Serve port", () => {
    expect(choosePort(parseServe(SERVE, 3000))).toBe(443);
    expect(choosePort([])).toBe(443);
    expect(choosePort(entries)).toBe(10000); // 443 and 8443 serve other things
    expect(choosePort([...entries, { port: 10000, target: "x", ours: false }])).toBeNull();
  });
  it("accepts a chosen port only when Serve allows it and it's free", () => {
    expect(choosePort(entries, 10000)).toBe(10000);
    expect(choosePort(entries, 8443)).toBeNull();
    expect(choosePort(entries, 3000)).toBeNull();
  });
  it("builds the phone's address", () => {
    expect(phoneUrl("desk.example-tailnet.ts.net", 443)).toBe("https://desk.example-tailnet.ts.net");
    expect(phoneUrl("desk.example-tailnet.ts.net", 8443)).toBe("https://desk.example-tailnet.ts.net:8443");
    expect(phoneUrl("", 443)).toBe("");
  });
});

/** A child process stand-in for `tailscale serve`. */
function fakeSpawn(script: (child: EventEmitter & { stdout: EventEmitter; stderr: EventEmitter; exitCode: number | null; kill: () => void }) => void) {
  const seen: string[][] = [];
  const impl = ((_file: string, args: string[]) => {
    seen.push(args);
    const child = Object.assign(new EventEmitter(), { stdout: new EventEmitter(), stderr: new EventEmitter(), exitCode: null as number | null, killed: false, kill() {
      this.killed = true;
    } });
    setTimeout(() => script(child), 0);
    return child;
  }) as never;
  return { impl, seen };
}

describe("changing Serve", () => {
  it("adds only the dashboard's entry, in the background, without prompts", async () => {
    const sp = fakeSpawn((c) => {
      c.exitCode = 0;
      c.emit("close", 0);
    });
    expect(await enableServe("tailscale.exe", 443, 3000, sp.impl)).toEqual({ ok: true, port: 443 });
    expect(sp.seen[0]).toEqual(["serve", "--bg", "--yes", "--https=443", "http://127.0.0.1:3000"]);
  });

  it("returns Tailscale's consent link instead of waiting on it", async () => {
    const sp = fakeSpawn((c) => c.stdout.emit("data", "Serve is not enabled on your tailnet.\nTo enable, visit:\n\n         https://login.tailscale.com/f/serve?node=abc123\n"));
    const r = await enableServe("tailscale.exe", 443, 3000, sp.impl, 2000);
    expect(r).toEqual({ ok: false, error: "Tailscale needs your permission first.", consentUrl: "https://login.tailscale.com/f/serve?node=abc123" });
    expect(consentUrl("nothing here")).toBe("");
  });

  it("explains a refusal in plain words", async () => {
    const sp = fakeSpawn((c) => {
      c.stderr.emit("data", "Access denied: serve config denied\n");
      c.exitCode = 1;
      c.emit("close", 1);
    });
    const r = await enableServe("tailscale.exe", 443, 3000, sp.impl);
    expect(r.ok).toBe(false);
    expect(!r.ok && r.error).toMatch(/refused the change for this Windows account/);
  });

  it("turns off only its own port's entry", async () => {
    const calls: string[][] = [];
    const r = await disableServe("tailscale.exe", 443, 3000, async (_f, args) => (calls.push(args), { code: 0, out: "" }));
    expect(r).toEqual({ ok: true, port: 443 });
    expect(calls[0]).toEqual(["serve", "--yes", "--https=443", "http://127.0.0.1:3000", "off"]);
    expect(calls.flat()).not.toContain("reset");
  });
});

describe("finding tailscale.exe", () => {
  const root = mkdtempSync(path.join(tmpdir(), "chief-tailscale-"));
  afterAll(() => rmSync(root, { recursive: true, force: true }));
  const folder = (name: string, exe?: string) => {
    const dir = path.join(root, name);
    mkdirSync(exe ? path.dirname(path.join(dir, exe)) : dir, { recursive: true });
    if (exe) writeFileSync(path.join(dir, exe), "");
    return dir;
  };

  it("takes it from its install folder under Program Files, never from PATH", () => {
    const programFiles = folder("pf", "Tailscale\\tailscale.exe");
    const x86 = folder("pf86");
    const onPath = folder("bin", "tailscale.exe");
    expect(findTailscale({ ProgramFiles: programFiles, "ProgramFiles(x86)": x86, PATH: onPath })).toBe(path.join(programFiles, "Tailscale", "tailscale.exe"));
    // Before: a tailscale.exe anywhere on PATH was run, and handed the dashboard's port.
    expect(findTailscale({ ProgramFiles: folder("empty"), "ProgramFiles(x86)": x86, PATH: onPath })).toBe("");
  });
});

describe("a phone-access change while a backup runs", () => {
  const calls: string[] = [];
  ctx.web = { stop: async () => void calls.push("stop"), start: async () => void calls.push("start") } as never;

  it("preserves protected settings if the web server is ready but the gateway failed", () => {
    const prior = ctx.store;
    const value = { lastVersion: "0.1.54", healthyVersion: "0.1.54" };
    const save = vi.fn();
    ctx.store = { value, startup53: "protected", save } as never;
    try {
      const frozen = JSON.stringify(value);
      if (phoneStartupReady("0.1.55")) save();
      expect(save).not.toHaveBeenCalled();
      expect(JSON.stringify(value)).toBe(frozen);
      value.lastVersion = "0.1.55";
      expect(phoneStartupReady("0.1.55")).toBe(false);
      value.healthyVersion = "0.1.55";
      expect(phoneStartupReady("0.1.55")).toBe(true);
    } finally {
      ctx.store = prior;
    }
  });

  it("keeps reporting the running policy until the new child is healthy", () => {
    const prior = ctx.web;
    const server = { child: {}, state: "running" };
    ctx.web = server as never;
    try {
      const host = "desk.example.ts.net";
      const owner = "owner@example.com";
      const policy = { CHIEF_PHONE_HOST: host, CHIEF_PHONE_ACCESS: "tailnet" };
      rememberPhonePolicy(server.child, policy);
      expect(phonePolicy(host, "")).toMatchObject({ pending: false, effectiveAccess: "tailnet" });
      expect(phonePolicy(host, owner)).toMatchObject({ pending: true, effectiveAccess: "tailnet" });
      expect(phonePolicy("", owner).pending).toBe(true);
      server.state = "starting";
      server.child = {};
      rememberPhonePolicy(server.child, { ...policy, CHIEF_PHONE_ACCESS: "owner", CHIEF_DASHBOARD_TAILSCALE_USER: owner });
      expect(phonePolicy(host, owner)).toMatchObject({ pending: true, effectiveAccess: "unknown" });
      server.state = "running";
      expect(phonePolicy(host, owner)).toEqual({ pending: false, effectiveAccess: "owner", effectiveAllowed: owner });
      expect(phonePolicy(host, "someone-else").pending).toBe(true);
      expect(phonePolicy("changed", owner).pending).toBe(true);
      server.child = {};
      rememberPhonePolicy(server.child, {});
      expect(phonePolicy("", owner)).toMatchObject({ pending: false, effectiveAccess: "off" });
    } finally {
      ctx.web = prior;
    }
  });

  it("restarts the dashboard server at once when nothing is running", async () => {
    calls.length = 0;
    expect(await restartWeb(async () => false, 5)).toEqual({ deferred: false });
    expect(calls).toEqual(["stop", "start"]);
  });

  it("waits for the backup (it would end with the server), and makes one restart for every change meanwhile", async () => {
    calls.length = 0;
    let running = true;
    const busy = async () => running;
    expect(await restartWeb(busy, 5)).toEqual({ deferred: true });
    expect(await restartWeb(busy, 5)).toEqual({ deferred: true }); // another change while it waits
    await new Promise((r) => setTimeout(r, 30));
    expect(calls).toEqual([]);
    running = false;
    await vi.waitFor(() => expect(calls).toEqual(["stop", "start"]), { timeout: 10_000 });
    await new Promise((r) => setTimeout(r, 30));
    expect(calls).toEqual(["stop", "start"]);
  });

  it("doesn't restart anything once the app is closing", async () => {
    calls.length = 0;
    let running = true;
    await restartWeb(async () => running, 5);
    ctx.quitting = true;
    running = false;
    await new Promise((r) => setTimeout(r, 40));
    expect(calls).toEqual([]);
    ctx.quitting = false;
  });
});
