import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { preUpdateBackup } from "../src/runtime";
import { ctx } from "../src/state";

const engine = vi.hoisted(() => vi.fn());
vi.mock("electron", () => ({ app: { getVersion: () => "0.1.50" } }));
vi.mock("../src/restore", () => ({ engineRunner: () => engine, loggedEngine: (run: unknown) => run }));
vi.mock("../src/env", () => ({ payloadLayout: () => ({ pythonPath: [] }), curatedEnv: () => ({}) }));
vi.mock("../src/state", () => ({ ctx: {} }));

let dir: string, live: string, stale: string;
const written = '{"setting":"current","future":{"a":true}}\n';
const snapshot = (args: string[]) => args[args.indexOf("--app-dir") + 1];

beforeEach(() => {
  engine.mockReset();
  dir = mkdtempSync(path.join(tmpdir(), "settings-trial-"));
  Object.assign(ctx, {
    paths: { appDir: dir, data: dir, payload: path.join(dir, "empty"), plugins: path.join(dir, "plugins") },
    hermesRoot: path.join(dir, "adopted"),
    store: { value: { ports: { bridge: 0 }, webEnv: {}, backupDir: path.join(dir, "owner") } },
  });
  live = path.join(dir, "settings.json");
  stale = path.join(dir, "settings-backup");
  mkdirSync(stale);
  writeFileSync(path.join(stale, "settings.json"), '{"setting":"stale"}');
  writeFileSync(path.join(dir, "desktop.json"), "machine fixture");
  writeFileSync(path.join(stale, ".token"), "placeholder");
});
afterEach(() => rmSync(dir, { force: true, recursive: true }));

it("sends only current settings and freezes those bytes through the private-folder retry", async () => {
  writeFileSync(live, written);
  const destinations: string[] = [];
  let staging = "";
  engine.mockImplementation(async (args: string[]) => {
    staging = snapshot(args);
    expect(path.dirname(staging)).toBe(dir);
    expect(readdirSync(staging)).toEqual(["settings.json"]);
    expect(readFileSync(path.join(staging, "settings.json"), "utf8")).toBe(written);
    expect(args.slice(3, 10)).toEqual(["--parts", "setup", "--kind", "pre-update", "--local", "--keep", "0"]);
    destinations.push(args[args.indexOf("--dest") + 1]);
    writeFileSync(live, '{"setting":"new work"}');
    return destinations.length === 1 ? { ok: false, code: "not-private" } : { ok: true };
  });
  expect((await preUpdateBackup()).ok).toBe(true);
  expect(destinations).toEqual([path.join(dir, "owner"), path.join(dir, "backups")]);
  expect(existsSync(staging)).toBe(false);
  expect(readFileSync(live, "utf8")).toContain("new work");
  expect(readFileSync(path.join(stale, "settings.json"), "utf8")).toContain("stale");
});

it("never rotates away the first checkpoint during repeated pre-update failures", async () => {
  engine.mockResolvedValue({ ok: true });
  for (let i = 0; i < 4; i++) {
    writeFileSync(live, JSON.stringify({ revision: i }));
    expect((await preUpdateBackup()).ok).toBe(true);
  }
  expect(engine).toHaveBeenCalledTimes(4);
  for (const [args] of engine.mock.calls) expect(args[args.indexOf("--keep") + 1]).toBe("0");
});

it("has no stale settings to restore when the app has never written settings", async () => {
  engine.mockImplementation(async (args: string[]) => {
    expect(readdirSync(snapshot(args))).toEqual([]);
    return { ok: false, error: "fixture failure" };
  });
  expect(await preUpdateBackup()).toEqual({ ok: false, error: "fixture failure" });
  expect(engine).toHaveBeenCalledTimes(1);
  expect(existsSync(snapshot(engine.mock.calls[0][0]))).toBe(false);
});

it.each(["truncated", "null", "[]"])("blocks a broken settings snapshot (%s) before backup", async (data) => {
  writeFileSync(live, data);
  expect((await preUpdateBackup()).ok).toBe(false);
  expect(engine).not.toHaveBeenCalled();
  expect(readdirSync(dir).filter(s => s.startsWith(".pre-update-"))).toEqual([]);
});

it("rejects an unexpected directory at the settings path", async () => {
  mkdirSync(live);
  expect((await preUpdateBackup()).ok).toBe(false);
  expect(engine).not.toHaveBeenCalled();
});

it("cleans the copy after an engine exception and leaves the original intact", async () => {
  writeFileSync(live, written);
  engine.mockRejectedValue(new Error("fixture stop"));
  await expect(preUpdateBackup()).rejects.toThrow("fixture stop");
  expect(existsSync(snapshot(engine.mock.calls[0][0]))).toBe(false);
  expect(readFileSync(live, "utf8")).toBe(written);
});
