import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

import { afterAll, beforeEach, describe, expect, it } from "vitest";

import { applyEngineReturn, desktopFor, readEngineReturn, recordEngineReturn, returnFor, stateDirFor, type EngineReturn } from "../src/engine-return";
import { engineRunner, type EngineRunner } from "../src/restore";
import { Updater, type Release, type UpdaterDeps } from "../src/updater";

const root = mkdtempSync(path.join(tmpdir(), "chief-engine-return-"));
afterAll(() => rmSync(root, { recursive: true, force: true }));

let dir: string;
let appDir: string;
let archive: string;
beforeEach(() => {
  dir = mkdtempSync(path.join(root, "case-"));
  appDir = path.join(dir, "app");
  mkdirSync(appDir, { recursive: true });
  archive = path.join(dir, "Chief backup (pre-update).chiefbackup");
  writeFileSync(archive, "x");
});

const olderDesktop = JSON.stringify({ lastVersion: "0.1.56", healthyVersion: "0.1.56", lastHermes: "old", provisionKey: "0.1.56:abc", dataSchema: 1, bootAttempts: { version: "0.1.57", count: 1 } });

function transition(over: Partial<Omit<EngineReturn, "schema" | "created">> = {}) {
  return { from: "0.1.56", fromHermes: "old", to: "0.1.57", toHermes: "new", archive, desktop: olderDesktop, ...over };
}

describe("the record a Hermes upgrade keeps for going back", () => {
  it("keeps the first backup of a transition through retries of the first start", () => {
    expect(recordEngineReturn(appDir, transition())).toBe(true);
    const later = path.join(dir, "later.chiefbackup");
    writeFileSync(later, "y");
    // A retry backs up again after the migration may have begun: that backup is no longer the old data.
    expect(recordEngineReturn(appDir, transition({ archive: later }))).toBe(false);
    expect(readEngineReturn(appDir)?.archive).toBe(archive);
  });

  it("records only a real engine change with a backup and the older settings", () => {
    expect(recordEngineReturn(appDir, transition({ toHermes: "old" }))).toBe(false);
    expect(recordEngineReturn(appDir, transition({ desktop: "" }))).toBe(false);
    expect(recordEngineReturn(appDir, transition({ fromHermes: "" }))).toBe(false);
    expect(readEngineReturn(appDir)).toBeNull();
  });

  it("offers going back only to the recorded version, from the Hermes that recorded it, with its backup on disk", () => {
    recordEngineReturn(appDir, transition());
    expect(returnFor(appDir, "0.1.56", "new")?.from).toBe("0.1.56");
    expect(returnFor(appDir, "0.1.55", "new")).toBeNull();
    expect(returnFor(appDir, "0.1.56", "newer")).toBeNull();
    rmSync(archive);
    expect(returnFor(appDir, "0.1.56", "new")).toBeNull();
  });

  it("refuses a damaged record", () => {
    writeFileSync(path.join(appDir, "engine-return.json"), "{\"schema\":1,\"from\":\"0.1.56\"}");
    expect(readEngineReturn(appDir)).toBeNull();
  });

  it("gives the older version its own settings, without this version's start attempts", () => {
    recordEngineReturn(appDir, transition());
    const settings = JSON.parse(desktopFor(readEngineReturn(appDir)!));
    expect(settings).toMatchObject({ lastVersion: "0.1.56", healthyVersion: "0.1.56", provisionKey: "0.1.56:abc" });
    expect(settings.bootAttempts).toBeUndefined();
  });
});

function fakeEngine(fail: string[] = [], calls: string[] = []): EngineRunner {
  return async (args) => {
    calls.push(args[0]);
    if (fail.includes(args[0])) return { ok: false, error: `${args[0]} failed` };
    return { ok: true, action: "none" };
  };
}

describe("putting the data from before the update back", () => {
  const deps = (engine: EngineRunner) => ({ engine, appDir, hermesRoot: path.join(dir, "hermes"), safetyDir: path.join(dir, "backups"), appVersion: "0.1.57" });

  it("restores the backup's setup, then the older settings; undo puts the newer ones back", async () => {
    recordEngineReturn(appDir, transition());
    const newer = JSON.stringify({ lastVersion: "0.1.57", lastHermes: "new" });
    writeFileSync(path.join(appDir, "desktop.json"), newer);
    const calls: string[] = [];
    const result = await applyEngineReturn(readEngineReturn(appDir)!, deps(fakeEngine([], calls)));
    expect(result.ok).toBe(true);
    expect(calls).toEqual(["recover", "stage", "apply"]);
    expect(JSON.parse(readFileSync(path.join(appDir, "desktop.json"), "utf8"))).toMatchObject({ lastVersion: "0.1.56" });
    expect(JSON.parse(readFileSync(path.join(appDir, "desktop.json.bak"), "utf8"))).toMatchObject({ lastVersion: "0.1.56" });
    if (!result.ok) return;
    expect(await result.undo()).toEqual({ ok: true, error: undefined });
    expect(calls.at(-1)).toBe("rollback");
    expect(readFileSync(path.join(appDir, "desktop.json"), "utf8")).toBe(newer);
  });

  it("commits by finishing the restore once Windows has the older package", async () => {
    recordEngineReturn(appDir, transition());
    const calls: string[] = [];
    const result = await applyEngineReturn(readEngineReturn(appDir)!, deps(fakeEngine([], calls)));
    if (!result.ok) throw new Error(result.error);
    await result.commit();
    expect(calls).toEqual(["recover", "stage", "apply", "finish"]);
  });

  it("a failed apply changes nothing and leaves the settings alone", async () => {
    recordEngineReturn(appDir, transition());
    writeFileSync(path.join(appDir, "desktop.json"), "{\"lastVersion\":\"0.1.57\"}");
    const calls: string[] = [];
    const result = await applyEngineReturn(readEngineReturn(appDir)!, deps(fakeEngine(["apply"], calls)));
    expect(result).toMatchObject({ ok: false, error: "apply failed" });
    expect(calls).toEqual(["recover", "stage", "apply", "rollback"]);
    expect(readFileSync(path.join(appDir, "desktop.json"), "utf8")).toBe("{\"lastVersion\":\"0.1.57\"}");
  });

  it("an earlier attempt that couldn't be undone stops it", async () => {
    recordEngineReturn(appDir, transition());
    const calls: string[] = [];
    expect(await applyEngineReturn(readEngineReturn(appDir)!, deps(fakeEngine(["recover"], calls)))).toMatchObject({ ok: false });
    expect(calls).toEqual(["recover"]);
  });
});

// The real backup engine (backup/chief_backup) on a synthetic setup: the pre-update backup comes back over newer data.
const repo = path.resolve(__dirname, "../../..");
const python = process.env.CHIEF_TEST_PYTHON || "python";
const hasPython = spawnSync(python, ["-c", "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)"]).status === 0;

describe.skipIf(!hasPython)("with the real backup engine", () => {
  it("puts the whole setup from before the migration back and keeps the newer setup in a safety backup", async () => {
    const hermes = path.join(dir, "hermes");
    const chief = path.join(hermes, "profiles", "chief");
    mkdirSync(chief, { recursive: true });
    writeFileSync(path.join(chief, "config.yaml"), "model: old\n");
    writeFileSync(path.join(chief, "SOUL.md"), "before the update\n");
    // What a backup leaves out: a photo sent in chat, npm installs. They stay on this PC across the return.
    mkdirSync(path.join(chief, "cache", "inbound"), { recursive: true });
    writeFileSync(path.join(chief, "cache", "inbound", "photo.jpg"), "a photo");
    mkdirSync(path.join(hermes, "node_modules", "pkg"), { recursive: true });
    writeFileSync(path.join(hermes, "node_modules", "pkg", "index.js"), "module");
    const engine = engineRunner(python, path.join(repo, "backup"), { ...process.env } as Record<string, string>);
    const backups = path.join(dir, "backups");
    const made = await engine(["backup", "--dest", backups, "--parts", "setup", "--kind", "pre-update", "--local", "--keep", "0", "--hermes-root", hermes, "--app-version", "0.1.57"]);
    expect(made).toMatchObject({ ok: true });
    // The new Hermes migrates: files change and new ones appear.
    writeFileSync(path.join(chief, "config.yaml"), "model: new\nschema: 35\n");
    writeFileSync(path.join(chief, "after.md"), "a conversation after the update\n");
    writeFileSync(path.join(chief, "cache", "inbound", "later.jpg"), "a photo after the update");
    writeFileSync(path.join(chief, "state.db-wal"), "newer engine's log");
    mkdirSync(path.join(chief, "runtime"), { recursive: true });
    writeFileSync(path.join(chief, "runtime", "seal.json"), "newer engine's runtime");
    writeFileSync(path.join(appDir, "desktop.json"), "{\"lastVersion\":\"0.1.57\"}");
    recordEngineReturn(appDir, transition({ archive: made.path as string }));

    const result = await applyEngineReturn(readEngineReturn(appDir)!, { engine, appDir, hermesRoot: hermes, safetyDir: backups, appVersion: "0.1.57" });
    if (!result.ok) throw new Error(result.error);
    expect(readFileSync(path.join(chief, "config.yaml"), "utf8")).toBe("model: old\n");
    expect(readFileSync(path.join(chief, "SOUL.md"), "utf8")).toBe("before the update\n");
    expect(existsSync(path.join(chief, "after.md"))).toBe(false);
    // Uploads and npm installs stay; the newer engine's database log and runtime state don't sit beside older data.
    expect(readFileSync(path.join(chief, "cache", "inbound", "photo.jpg"), "utf8")).toBe("a photo");
    expect(readFileSync(path.join(chief, "cache", "inbound", "later.jpg"), "utf8")).toBe("a photo after the update");
    expect(readFileSync(path.join(hermes, "node_modules", "pkg", "index.js"), "utf8")).toBe("module");
    expect(existsSync(path.join(chief, "state.db-wal"))).toBe(false);
    expect(existsSync(path.join(chief, "runtime"))).toBe(false);
    // The newer setup is kept twice until Windows has the older package: beside the root and in the safety backup.
    expect(readdirSync(dir).some((n) => n.startsWith("hermes.before-restore-"))).toBe(true);
    expect(readdirSync(backups).filter((n) => n.endsWith(".chiefbackup")).length).toBeGreaterThanOrEqual(2);

    // Windows refused the older package: everything newer comes back.
    const undone = await result.undo();
    expect(undone.ok).toBe(true);
    expect(readFileSync(path.join(chief, "config.yaml"), "utf8")).toBe("model: new\nschema: 35\n");
    expect(readFileSync(path.join(chief, "after.md"), "utf8")).toBe("a conversation after the update\n");
    expect(readFileSync(path.join(chief, "cache", "inbound", "later.jpg"), "utf8")).toBe("a photo after the update");
    expect(readFileSync(path.join(hermes, "node_modules", "pkg", "index.js"), "utf8")).toBe("module");
    expect(readFileSync(path.join(chief, "state.db-wal"), "utf8")).toBe("newer engine's log");
    expect(readFileSync(path.join(appDir, "desktop.json"), "utf8")).toBe("{\"lastVersion\":\"0.1.57\"}");
    expect(existsSync(path.join(stateDirFor(appDir), "journal.json"))).toBe(false);
  }, 60_000);
});

describe("going back to a version on a different Hermes", () => {
  const pkg = Buffer.alloc(1024, 3);
  const older = {
    format: "chief-release", format_version: 1, version: "0.1.56", published: "2026-12-13T00:00:00Z", notes: "",
    package: { file: "ChiefCommandCenter-0.1.56.msix", bytes: pkg.length, sha256: createHash("sha256").update(pkg).digest("hex") },
    hermes: { base_version: "0.23.1", commit: "old" }, data: { schema: 1, min_reader: "0.1.56" },
  } as unknown as Release;

  function make(over: Partial<UpdaterDeps>) {
    const updates = path.join(dir, "updates");
    mkdirSync(updates, { recursive: true });
    writeFileSync(path.join(updates, older.package.file), pkg);
    const log: string[] = [];
    const updater = new Updater({
      source: () => null, currentVersion: "0.1.57", publicKey: "", updatesDir: updates, skipped: () => [], freeBytes: async () => 10e9,
      activeWork: async () => ({ busy: false, reasons: [] }), history: () => [older],
      backup: async () => (log.push("backup"), { ok: true }),
      stopChief: async () => void log.push("stop"),
      startChief: async () => void log.push("start"),
      handOff: async () => (log.push("hand off"), { ok: true, via: "helper" }),
      returnData: async () => (log.push("return"), { ok: true, commit: async () => void log.push("commit"), undo: async () => (log.push("undo"), { ok: true }) }),
      ...over,
    });
    return { updater, log };
  }

  it("puts the data back with Chief stopped, before Windows gets the package", async () => {
    const { updater, log } = make({});
    expect(await updater.rollback("0.1.56")).toMatchObject({ status: "restarting" });
    expect(log).toEqual(["backup", "stop", "return", "hand off", "commit"]);
  });

  it("undoes it and starts this version again when Windows refuses the package", async () => {
    const { updater, log } = make({ handOff: async () => (log.push("hand off"), { ok: false, error: "Windows said no." }) });
    expect(await updater.rollback("0.1.56")).toMatchObject({ status: "error", error: "Windows said no." });
    expect(log).toEqual(["backup", "stop", "return", "hand off", "undo", "start"]);
  });

  it("never hands Windows the package when the data couldn't be put back", async () => {
    const { updater, log } = make({ returnData: async () => (log.push("return"), { ok: false, error: "the backup is damaged." }) });
    expect(await updater.rollback("0.1.56")).toMatchObject({ status: "error", error: "0.1.56 wasn't installed: the backup is damaged." });
    expect(log).toEqual(["backup", "stop", "return", "start"]);
  });
});
