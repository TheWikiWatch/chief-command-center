import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

import { afterAll, beforeEach, describe, expect, it } from "vitest";

import { folderSource } from "../src/release-source";
import { applyEngineReturn, desktopFor, readEngineReturn, recordEngineReturn, returnFor, stateDirFor, type EngineReturn } from "../src/engine-return";
import { engineFault, engineRunner, loggedEngine, type EngineRunner } from "../src/restore";
import { packageName, Updater, type Release, type UpdaterDeps, type UpdateState } from "../src/updater";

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
  return async (args, onProgress) => {
    calls.push(args[0]);
    if (fail.includes(args[0])) return { ok: false, error: `${args[0]} failed` };
    onProgress?.(0.5);
    return { ok: true, action: "none", ...(args[0] === "apply" ? { safety_backup: path.join(dir, "backups", "Chief backup (safety).chiefbackup") } : {}) };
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

  it("shows each step as it starts and how far it is, always as \"your data\"", async () => {
    recordEngineReturn(appDir, transition());
    const steps: string[] = [];
    const result = await applyEngineReturn(readEngineReturn(appDir)!, { ...deps(fakeEngine()), progress: (step, fraction) => steps.push(fraction === undefined ? step : `${step} ${fraction}`) });
    expect(result.ok).toBe(true);
    expect(steps).toEqual([
      "Unpacking the backup from before the update…",
      "Unpacking the backup from before the update… 0.5",
      "Putting your data from before the update back…",
      "Putting your data from before the update back… 0.5",
    ]);
  });

  it("says where the safety backup of the newer data is", async () => {
    recordEngineReturn(appDir, transition());
    const result = await applyEngineReturn(readEngineReturn(appDir)!, deps(fakeEngine()));
    expect(result).toMatchObject({ ok: true, safetyBackup: path.join(dir, "backups", "Chief backup (safety).chiefbackup") });
  });

  it("undo removes the settings it wrote when there were none before", async () => {
    recordEngineReturn(appDir, transition());
    const result = await applyEngineReturn(readEngineReturn(appDir)!, deps(fakeEngine()));
    if (!result.ok) throw new Error(result.error);
    expect(existsSync(path.join(appDir, "desktop.json"))).toBe(true);
    expect(await result.undo()).toMatchObject({ ok: true });
    expect(existsSync(path.join(appDir, "desktop.json"))).toBe(false);
    expect(existsSync(path.join(appDir, "desktop.json.bak"))).toBe(false);
    expect(existsSync(path.join(appDir, "desktop.json.before-return"))).toBe(false);
  });

  it("undo puts the settings backup back as it was, apart from the settings", async () => {
    recordEngineReturn(appDir, transition());
    writeFileSync(path.join(appDir, "desktop.json"), "{\"lastVersion\":\"0.1.57\"}");
    writeFileSync(path.join(appDir, "desktop.json.bak"), "{\"lastVersion\":\"0.1.57\",\"older\":1}");
    const result = await applyEngineReturn(readEngineReturn(appDir)!, deps(fakeEngine()));
    if (!result.ok) throw new Error(result.error);
    await result.undo();
    expect(readFileSync(path.join(appDir, "desktop.json"), "utf8")).toBe("{\"lastVersion\":\"0.1.57\"}");
    expect(readFileSync(path.join(appDir, "desktop.json.bak"), "utf8")).toBe("{\"lastVersion\":\"0.1.57\",\"older\":1}");
  });

  it("commits by finishing the restore once Windows has the older package", async () => {
    recordEngineReturn(appDir, transition());
    const calls: string[] = [];
    const result = await applyEngineReturn(readEngineReturn(appDir)!, deps(fakeEngine([], calls)));
    if (!result.ok) throw new Error(result.error);
    await result.commit();
    expect(calls).toEqual(["recover", "stage", "apply", "finish"]);
    expect(existsSync(path.join(appDir, "desktop.json.before-return"))).toBe(false);
  });

  it("a failed apply changes nothing and leaves the settings alone", async () => {
    recordEngineReturn(appDir, transition());
    writeFileSync(path.join(appDir, "desktop.json"), "{\"lastVersion\":\"0.1.57\"}");
    const calls: string[] = [];
    const result = await applyEngineReturn(readEngineReturn(appDir)!, deps(fakeEngine(["apply"], calls)));
    expect(result).toMatchObject({ ok: false, error: "apply failed" });
    expect(calls).toEqual(["recover", "stage", "apply", "recover"]); // finishes apply's own rollback, drops the staged copy
    expect(readFileSync(path.join(appDir, "desktop.json"), "utf8")).toBe("{\"lastVersion\":\"0.1.57\"}");
    expect(readdirSync(appDir).sort()).toEqual(["desktop.json", "engine-return.json"]); // no settings copies left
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
    expect(path.dirname(result.safetyBackup)).toBe(backups);
    expect(existsSync(result.safetyBackup)).toBe(true);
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

  it("shows each step of putting the data back on the update card", async () => {
    const states: UpdateState[] = [];
    const { updater } = make({
      onState: (s) => states.push(s),
      returnData: async (_release, progress) => {
        progress?.("Unpacking the backup from before the update…");
        progress?.("Unpacking the backup from before the update…", 0.42);
        progress?.("Unpacking the backup from before the update…", 0.421); // same percent: not shown again
        progress?.("Putting your data from before the update back…");
        return { ok: true, commit: async () => undefined, undo: async () => ({ ok: true }) };
      },
    });
    await updater.rollback("0.1.56");
    const steps = states.filter((s) => s.status === "restarting").map((s) => (s as { step: string }).step);
    expect(steps).toEqual([
      "Closing Chief…",
      "Putting your data from before the update back…",
      "Unpacking the backup from before the update…",
      "Unpacking the backup from before the update… 42%",
      "Putting your data from before the update back…",
      "Updating…",
    ]);
  });

  it("backs up for going back as a going-back step, not as a new Hermes", async () => {
    const states: UpdateState[] = [];
    const { updater } = make({ onState: (s) => states.push(s) });
    await updater.rollback("0.1.56");
    expect(states.find((s) => s.status === "preparing")).toMatchObject({ step: "backup", older: true, current: "0.1.57" });
  });

  it("names the safety backup when the newer data couldn't be put back, and leaves Chief stopped", async () => {
    const { updater, log } = make({
      handOff: async () => ({ ok: false, error: "Windows said no." }),
      returnData: async () => ({
        ok: true,
        safetyBackup: path.join(dir, "backups", "Chief backup (safety) 1.chiefbackup"),
        commit: async () => undefined,
        undo: async () => ({ ok: false, error: "a file is open" }),
      }),
    });
    expect(await updater.rollback("0.1.56")).toMatchObject({
      status: "error",
      error: "Windows said no. Your newer data is in the safety backup (Chief backup (safety) 1.chiefbackup, in the backups folder); putting it back isn't finished (a file is open). Restart Chief Command Center to finish it.",
    });
    expect(log).toEqual(["backup", "stop"]); // never started on a folder only partly put back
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

describe("going back when the package it needs is gone (0.1.57 pruned it)", () => {
  const pkg = Buffer.alloc(2048, 5);
  const older = {
    format: "chief-release", format_version: 1, version: "0.1.56", published: "2026-12-12T00:00:00Z", notes: "",
    package: { file: packageName("0.1.56"), bytes: pkg.length, sha256: createHash("sha256").update(pkg).digest("hex") },
    hermes: { base_version: "0.23.1", commit: "old" }, data: { schema: 1, min_reader: "0.1.56" },
  } as unknown as Release;
  const previous = { ...older, version: "0.1.57", package: { ...older.package, file: packageName("0.1.57") }, hermes: { base_version: "1.0.3", commit: "new" } } as Release;

  /** As main.ts wires it: the record's version, while `returnFor` matches it on this Hermes build. */
  const returnVersion = (hermes: string) => () => {
    const r = readEngineReturn(appDir);
    return r && returnFor(appDir, r.from, hermes) ? r.from : "";
  };

  function make(over: Partial<UpdaterDeps> = {}, feedBody: Buffer | null = pkg) {
    const updates = path.join(dir, "updates");
    const feed = path.join(dir, "feed");
    mkdirSync(updates, { recursive: true });
    mkdirSync(feed, { recursive: true });
    if (feedBody) writeFileSync(path.join(feed, older.package.file), feedBody);
    const log: string[] = [];
    const states: UpdateState[] = [];
    const deps: UpdaterDeps = {
      source: () => folderSource(feed), currentVersion: "0.1.58", publicKey: "", updatesDir: updates, skipped: () => [], freeBytes: async () => 10e9,
      activeWork: async () => ({ busy: false, reasons: [] }), history: () => [previous, older],
      returnVersion: returnVersion("new"),
      backup: async () => (log.push("backup"), { ok: true }),
      stopChief: async () => void log.push("stop"),
      startChief: async () => void log.push("start"),
      handOff: async (file) => (log.push(`hand off ${path.basename(file)}`), { ok: true, via: "helper" }),
      returnData: async (release) => (log.push(`return ${release.version}`), { ok: true, commit: async () => void log.push("commit"), undo: async () => ({ ok: true }) }),
      onState: (s) => states.push(s),
      ...over,
    };
    return { updater: new Updater(deps), deps, log, states, updates };
  }

  it("a download never prunes the package the record goes back to", async () => {
    recordEngineReturn(appDir, transition());
    const { updates } = make();
    for (const v of ["0.1.55", "0.1.56", "0.1.57", "0.1.58"]) writeFileSync(path.join(updates, packageName(v)), "x");
    writeFileSync(path.join(updates, `${packageName("0.1.56")}.part`), "x"); // going back's own download, resuming
    // 0.1.57's prune, downloading 0.1.58, had removed 0.1.56; with the record it stays.
    const on57 = new Updater({ ...make().deps, currentVersion: "0.1.57" });
    expect(await on57.prune([packageName("0.1.58")])).toEqual([packageName("0.1.55")]);
    expect(readdirSync(updates).sort()).toEqual([packageName("0.1.56"), `${packageName("0.1.56")}.part`, packageName("0.1.57"), packageName("0.1.58")].sort());
    // Without a record that matches (another Hermes made it), it goes as before.
    const other = new Updater({ ...make().deps, currentVersion: "0.1.57", returnVersion: returnVersion("newer") });
    expect((await other.prune([packageName("0.1.58")])).sort()).toEqual([packageName("0.1.56"), `${packageName("0.1.56")}.part`].sort());
  });

  it("Go back offers the recorded version with a download when its package is gone, and only then", async () => {
    const { updater, updates } = make();
    // No record: nothing to go back to without the package.
    expect(await updater.rollbackOptions()).toEqual([]);
    recordEngineReturn(appDir, transition());
    expect(await updater.rollbackOptions()).toEqual([{ version: "0.1.56", published: older.published, file: path.join(updates, older.package.file), download: true }]);
    // Kept after all: offered as kept.
    writeFileSync(path.join(updates, older.package.file), pkg);
    expect((await updater.rollbackOptions())[0]).not.toHaveProperty("download");
    rmSync(path.join(updates, older.package.file));
    // A record another Hermes build made, or whose backup is gone, doesn't count.
    expect(await make({ returnVersion: returnVersion("newer") }).updater.rollbackOptions()).toEqual([]);
    rmSync(archive);
    expect(await updater.rollbackOptions()).toEqual([]);
  });

  it("the floor and the compatibility checks still apply to a version that would be downloaded", async () => {
    recordEngineReturn(appDir, transition());
    expect(await make({ rollbackBlock: () => "Blocked." }).updater.rollbackOptions()).toEqual([]);
    expect(await make({ dataSchema: () => 2 }).updater.rollbackOptions()).toEqual([]);
    expect(await make({ history: () => [{ ...previous, floor: "0.1.57" } as Release, older] }).updater.rollbackOptions()).toEqual([]);
  });

  it("going back downloads it, verifies it and goes through the engine return", async () => {
    recordEngineReturn(appDir, transition());
    const { updater, log, states, updates } = make();
    expect(await updater.rollback("0.1.56")).toMatchObject({ status: "restarting", release: { version: "0.1.56" } });
    expect(readFileSync(path.join(updates, older.package.file)).equals(pkg)).toBe(true);
    expect(states.some((s) => s.status === "downloading" && s.release.version === "0.1.56")).toBe(true);
    expect(log).toEqual(["backup", "stop", "return 0.1.56", `hand off ${older.package.file}`, "commit"]);
  });

  it("a download that doesn't match the signed checksum is deleted, and nothing else happens", async () => {
    recordEngineReturn(appDir, transition());
    const { updater, log, updates } = make({}, Buffer.alloc(pkg.length, 9));
    expect(await updater.rollback("0.1.56")).toMatchObject({ status: "error", error: expect.stringMatching(/has to be downloaded first\. .*didn't match its checksum/) });
    expect(readdirSync(updates)).toEqual([]);
    expect(log).toEqual([]);
  });

  it("with no update source, or offline, it says the package must be downloaded first", async () => {
    recordEngineReturn(appDir, transition());
    const none = make({ source: () => null });
    expect(await none.updater.rollback("0.1.56")).toMatchObject({
      status: "error",
      error: "The package for 0.1.56 isn't on this PC any more and has to be downloaded first. Couldn't download the update: no update source is set.",
    });
    const offline = make({ source: () => folderSource(path.join(dir, "unreachable")) }, null);
    expect(await offline.updater.rollback("0.1.56")).toMatchObject({ status: "error", error: expect.stringMatching(/^The package for 0\.1\.56 isn't on this PC any more and has to be downloaded first\./) });
    expect([...none.log, ...offline.log]).toEqual([]);
  });
});

describe("an engine failure in the app's log", () => {
  it("names the command, the plain message and where an unexpected failure happened", async () => {
    const logged: [string, Record<string, unknown>][] = [];
    const engine = loggedEngine(
      async () => ({ ok: false, error: "Something went wrong (TypeError).", fault: { type: "TypeError", at: "decoder.py:12:decode", in: "restore.py:640:recover" } }),
      (event, fields) => logged.push([event, fields]),
    );
    expect(await engine(["recover", "--state-dir", "x"])).toMatchObject({ ok: false, error: "Something went wrong (TypeError)." });
    expect(logged).toEqual([
      ["engine.failed", { command: "recover", error: "Something went wrong (TypeError).", fault: { type: "TypeError", at: "decoder.py:12:decode", in: "restore.py:640:recover" } }],
    ]);
  });

  it("logs nothing when the command worked, and no fault for an ordinary failure", async () => {
    const logged: unknown[] = [];
    await loggedEngine(async () => ({ ok: true }), (...a) => logged.push(a))(["finish"]);
    expect(logged).toEqual([]);
    await loggedEngine(async () => ({ ok: false, error: "Chief is still running." }), (...a) => logged.push(a))(["apply"]);
    expect(logged).toEqual([["engine.failed", { command: "apply", error: "Chief is still running." }]]);
  });

  it("keeps only module:line:function frames out of the engine's report", () => {
    expect(engineFault({ fault: { type: "TypeError", at: "engine\\restore.py:1:f", in: "restore.py:2:apply" } })).toEqual({ type: "TypeError", at: undefined, in: "restore.py:2:apply" });
    expect(engineFault({ fault: { type: "not a type!" } })).toBeNull();
    expect(engineFault({})).toBeNull();
  });
});

describe.skipIf(!hasPython)("an unexpected failure in the real engine", () => {
  it("reaches the app's log with its type and innermost frame", async () => {
    const state = path.join(dir, "state");
    mkdirSync(state, { recursive: true });
    writeFileSync(path.join(state, "restore-journal.json"), "[1]");
    const logged: Record<string, unknown>[] = [];
    const engine = loggedEngine(engineRunner(python, path.join(repo, "backup"), { ...process.env } as Record<string, string>), (_e, fields) => logged.push(fields));
    expect(await engine(["recover", "--state-dir", state])).toMatchObject({ ok: false, error: "Something went wrong (AttributeError)." });
    expect(logged[0]).toMatchObject({ command: "recover", fault: { type: "AttributeError", at: expect.stringMatching(/^restore\.py:\d+:recover$/) } });
    // No folders: file names only.
    expect(JSON.stringify(logged[0].fault)).not.toMatch(/[\\/]/);
  }, 30_000);
});

describe("the app's wiring of going back (main.ts)", () => {
  const main = readFileSync(path.join(__dirname, "..", "src", "main.ts"), "utf8");
  const wiring = main.slice(main.indexOf("returnData: async"), main.indexOf("publicKey: RELEASE_KEYS"));

  it("passes the update card's progress to each step", () => {
    expect(wiring).toMatch(/returnData: async \(release, progress\)/);
    expect(wiring).toMatch(/applyEngineReturn\(paired, \{[\s\S]*?\bprogress,?\s*\}\)/);
  });

  it("keeps the package the record goes back to, and offers it, while returnFor matches", () => {
    expect(main).toMatch(/returnVersion: \(\) => \{[\s\S]*?readEngineReturn\(ctx\.paths\.appDir\)[\s\S]*?returnFor\(ctx\.paths\.appDir, record\.from, hermesCommit\(\)\) \? record\.from : ""/);
  });

  it("settles an unfinished go-back before the store reads the settings, and boot puts the data back first", () => {
    expect(main.indexOf("settleReturnAtStart(ctx.paths.appDir, app.getVersion(), hermesRootOnDisk)")).toBeGreaterThan(-1);
    expect(main.indexOf("settleReturnAtStart(ctx.paths.appDir")).toBeLessThan(main.indexOf("ctx.store = new Store("));
    expect(main).toMatch(/recoverReturn: async \(\) => \{[\s\S]*?finishReturnAtStart\(ctx\.paths\.appDir, decision, app\.getVersion\(\), ctx\.hermesRoot, engine\(\)\)/);
    // A start that can't undo it safely leaves the settings on disk exactly as they are.
    expect(main).toMatch(/saveAttempts: \(bootAttempts, healthy\) => \{\s*\/\/[^\n]*\n\s*if \(ctx\.returnAtStart\.action === "blocked"\) return;/);
  });

  it("logs where the safety backup is once the older version has the package", () => {
    expect(wiring).toMatch(/commit: async \(\) => \{[\s\S]*?await returned\.commit\(\);[\s\S]*?log\.info\("engine-return\.committed", \{[^}]*safetyBackup/);
  });
});
