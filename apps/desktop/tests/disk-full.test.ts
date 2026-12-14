import { spawnSync } from "node:child_process";
import { createHash, generateKeyPairSync, sign } from "node:crypto";
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

/**
 * A full disk ("no space left on device") on the way back to 0.1.56: the package download, the settings files
 * engine-return.ts writes, the hand-off and the commit, with the real backup engine for everything in between. The
 * disk fills part-way through one write and stays full for every write after it, the engine's included (a
 * sitecustomize in its PYTHONPATH makes its writes fail the same way). The data folder must end as exactly the data
 * from before the update or exactly the newer data, desktop.json as the matching version's, and nothing half-written
 * or staged may be left. backup/tests/test_disk_full.py covers every write inside the engine itself.
 */
const disk = vi.hoisted(() => ({
  full: false,
  /** The file whose write fills the disk, and how many bytes of it still fit. */
  match: (_file: string) => false,
  room: 0,
  trippedAt: "",
}));

vi.mock("node:fs", async (importOriginal) => {
  const real = await importOriginal<typeof import("node:fs")>();
  const noSpace = (syscall = "write") => Object.assign(new Error(`ENOSPC: no space left on device, ${syscall}`), { code: "ENOSPC", errno: -28, syscall });
  const names = new Map<number, string>();
  /** How much of `length` bytes headed for `file` fits; throws once nothing does. */
  const fits = (file: string, length: number): number => {
    if (disk.full) throw noSpace();
    if (!disk.match(file)) return length;
    if (length <= disk.room) {
      disk.room -= length;
      return length;
    }
    const part = disk.room;
    disk.room = 0;
    disk.full = true;
    disk.trippedAt = file;
    return part;
  };
  const openSync = (file: import("node:fs").PathLike, flags?: import("node:fs").OpenMode, mode?: import("node:fs").Mode) => {
    const fd = real.openSync(file, flags, mode);
    names.set(fd, String(file));
    return fd;
  };
  const writeSync = (fd: number, data: string | NodeJS.ArrayBufferView, ...rest: unknown[]) => {
    const bytes = typeof data === "string" ? Buffer.from(data) : Buffer.from(data.buffer, data.byteOffset, data.byteLength);
    const part = fits(names.get(fd) ?? "", bytes.length);
    if (part < bytes.length) {
      if (part) real.writeSync(fd, bytes.subarray(0, part));
      throw noSpace();
    }
    return (real.writeSync as (...a: unknown[]) => number)(fd, data, ...rest);
  };
  const writeFileSync = (file: import("node:fs").PathOrFileDescriptor, data: string | NodeJS.ArrayBufferView, options?: import("node:fs").WriteFileOptions) => {
    if (disk.full) {
      real.writeFileSync(file, ""); // created, then nothing fits
      throw noSpace();
    }
    return real.writeFileSync(file, data, options);
  };
  const createWriteStream = (file: import("node:fs").PathLike, options?: Parameters<typeof real.createWriteStream>[1]) => {
    const stream = real.createWriteStream(file, options);
    const write = stream._write.bind(stream);
    // One chunk at a time, so each passes the check (a real WriteStream may batch them through _writev).
    (stream as unknown as { _writev: unknown })._writev = null;
    stream._write = (chunk: Buffer, encoding: BufferEncoding, done: (error?: Error | null) => void) => {
      let part: number;
      try {
        part = fits(String(file), chunk.length);
      } catch (e) {
        return done(e as Error);
      }
      if (part === chunk.length) return write(chunk, encoding, done);
      if (!part) return done(noSpace());
      write(chunk.subarray(0, part), encoding, () => done(noSpace()));
    };
    return stream;
  };
  return { ...real, openSync, writeSync, writeFileSync, createWriteStream, default: { ...real, openSync, writeSync, writeFileSync, createWriteStream } };
});

import { folderSource } from "../src/release-source";
import { applyEngineReturn, desktopFor, readEngineReturn, recordEngineReturn, stateDirFor } from "../src/engine-return";
import { engineRunner, type EngineRunner } from "../src/restore";
import { DISK_FULL, HANDOFF_DISK_FULL, packageName, Updater, type Release, type UpdaterDeps } from "../src/updater";

const root = mkdtempSync(path.join(tmpdir(), "chief-disk-full-"));
afterAll(() => rmSync(root, { recursive: true, force: true }));
let n = 0;
const fresh = (name: string) => {
  const dir = path.join(root, `${name}-${n++}`);
  mkdirSync(dir, { recursive: true });
  return dir;
};

function roomy() {
  disk.full = false;
  disk.match = () => false;
  disk.room = 0;
  disk.trippedAt = "";
}
beforeEach(roomy);
afterEach(roomy);

/** Every folder and file under `dir`, files by their SHA-256: equal maps, the same data. */
function tree(dir: string): Record<string, string> {
  const out: Record<string, string> = {};
  const walk = (at: string) => {
    for (const name of readdirSync(at)) {
      const full = path.join(at, name);
      const rel = path.relative(dir, full).split(path.sep).join("/");
      if (statSync(full).isDirectory()) {
        out[`${rel}/`] = "dir";
        walk(full);
      } else out[rel] = createHash("sha256").update(readFileSync(full)).digest("hex");
    }
  };
  if (existsSync(dir)) walk(dir);
  return out;
}

/** Files and folders anywhere under `dir` that a return in progress makes: none may be left once it's over. */
function leftovers(dir: string): string[] {
  const marks = [".chief-restore", ".before-restore-", ".rolled-back-", ".tmp", ".partial", ".return", ".newer", ".before-return", "restore-journal"];
  return Object.keys(tree(dir)).filter((rel) => marks.some((m) => path.posix.basename(rel.replace(/\/$/, "")).includes(m)));
}

const OLDER_DESKTOP = JSON.stringify({ lastVersion: "0.1.56", healthyVersion: "0.1.56", lastHermes: "old", provisionKey: "0.1.56:abc", dataSchema: 1 });
const NEWER_DESKTOP = JSON.stringify({ lastVersion: "0.1.58", healthyVersion: "0.1.58", lastHermes: "new", dataSchema: 1 });
const NEWER_BAK = JSON.stringify({ lastVersion: "0.1.58", lastHermes: "new", older: 1 });

describe("the 0.1.56 package download fills the disk", () => {
  const pkg = Buffer.alloc(512 * 1024, 5);
  const older = {
    format: "chief-release", format_version: 1, version: "0.1.56", published: "2026-12-12T00:00:00Z", notes: "",
    package: { file: packageName("0.1.56"), bytes: pkg.length, sha256: createHash("sha256").update(pkg).digest("hex") },
    hermes: { base_version: "0.23.1", commit: "old" }, data: { schema: 1, min_reader: "0.1.56" },
  } as unknown as Release;
  const previous = { ...older, version: "0.1.57", package: { ...older.package, file: packageName("0.1.57") }, hermes: { base_version: "1.0.3", commit: "new" } } as Release;

  it("deletes the partial download, says so, and changes nothing else", async () => {
    const dir = fresh("download");
    const appDir = path.join(dir, "app");
    const hermes = path.join(dir, "hermes");
    const updates = path.join(dir, "updates");
    const feed = path.join(dir, "feed");
    for (const d of [appDir, path.join(hermes, "profiles", "chief"), updates, feed]) mkdirSync(d, { recursive: true });
    writeFileSync(path.join(hermes, "profiles", "chief", "SOUL.md"), "after the update\n");
    writeFileSync(path.join(appDir, "desktop.json"), NEWER_DESKTOP);
    const archive = path.join(dir, "Chief backup (before update).chiefbackup");
    writeFileSync(archive, "x");
    recordEngineReturn(appDir, { from: "0.1.56", fromHermes: "old", to: "0.1.57", toHermes: "new", archive, desktop: OLDER_DESKTOP });
    writeFileSync(path.join(feed, older.package.file), pkg);
    const data = { hermes: tree(hermes), app: tree(appDir) };

    const log: string[] = [];
    const engine: EngineRunner = async (args) => (log.push(`engine ${args[0]}`), { ok: true });
    const deps: UpdaterDeps = {
      source: () => folderSource(feed), currentVersion: "0.1.58", publicKey: "", updatesDir: updates, skipped: () => [], freeBytes: async () => 10e9,
      activeWork: async () => ({ busy: false, reasons: [] }), history: () => [previous, older],
      returnVersion: () => "0.1.56",
      backup: async () => (log.push("backup"), { ok: true }),
      stopChief: async () => void log.push("stop"),
      startChief: async () => void log.push("start"),
      handOff: async () => (log.push("hand off"), { ok: true, via: "helper" }),
      returnData: async (release) => applyEngineReturn(readEngineReturn(appDir)!, { engine, appDir, hermesRoot: hermes, safetyDir: path.join(dir, "safety"), appVersion: "0.1.58" }).then((r) => (log.push(`return ${release.version}`), r)),
    };
    const updater = new Updater(deps);
    expect(await updater.rollbackOptions()).toEqual([expect.objectContaining({ version: "0.1.56", download: true })]);

    disk.match = (file) => file.endsWith(".part");
    disk.room = 200 * 1024; // part-way: some 64 KB chunks fit, then the disk is full
    const state = await updater.rollback("0.1.56");
    expect(disk.trippedAt).toBe(path.join(updates, `${older.package.file}.part`));
    expect(state).toEqual({ status: "error", error: `The package for 0.1.56 isn't on this PC any more and has to be downloaded first. ${DISK_FULL}` });
    expect(updater.state).toEqual(state);
    expect(readdirSync(updates)).toEqual([]); // no .part kept to resume: it held the space to free
    expect(log).toEqual([]); // no backup, no stop, no engine call, no hand-off
    expect({ hermes: tree(hermes), app: tree(appDir) }).toEqual(data);

    // Space freed: the next try downloads it whole and goes back.
    disk.full = false;
    disk.match = () => false;
    expect(await updater.rollback("0.1.56")).toMatchObject({ status: "restarting" });
    expect(readFileSync(path.join(updates, older.package.file)).equals(pkg)).toBe(true);
    expect(log).toEqual(["backup", "stop", "engine recover", "engine stage", "engine apply", "return 0.1.56", "hand off", "engine finish"]);
  });

  it("an ordinary update's download does the same", async () => {
    const { publicKey, privateKey } = generateKeyPairSync("ed25519");
    const dir = fresh("update");
    const feed = path.join(dir, "feed");
    const updates = path.join(dir, "updates");
    mkdirSync(feed, { recursive: true });
    const file = packageName("0.1.59");
    writeFileSync(path.join(feed, file), pkg);
    const manifest = Buffer.from(JSON.stringify({ ...older, version: "0.1.59", package: { ...older.package, file } }));
    writeFileSync(path.join(feed, "release.json"), manifest);
    writeFileSync(path.join(feed, "release.json.sig"), sign(null, manifest, privateKey).toString("base64"));
    const updater = new Updater({
      source: () => folderSource(feed), currentVersion: "0.1.58", publicKey: publicKey.export({ type: "spki", format: "der" }).toString("base64"),
      updatesDir: updates, skipped: () => [], freeBytes: async () => 10e9, activeWork: async () => ({ busy: false, reasons: [] }),
      backup: async () => ({ ok: true }), stopChief: async () => undefined, handOff: async () => ({ ok: true, via: "helper" }),
    });
    expect((await updater.check()).status).toBe("available");
    disk.match = (f) => f.endsWith(".part");
    disk.room = 100 * 1024;
    expect(await updater.download()).toMatchObject({ status: "error", error: DISK_FULL });
    expect(readdirSync(updates)).toEqual([]);
  });
});

// The real backup engine, as in engine-return.test.ts.
const repo = path.resolve(__dirname, "../../..");
const python = process.env.CHIEF_TEST_PYTHON || "python";
const hasPython = spawnSync(python, ["-c", "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)"]).status === 0;

/** Makes every write of the engine's process fail with ENOSPC once CHIEF_TEST_DISK_FULL bytes are down (test only). */
const SITECUSTOMIZE = `
import builtins, errno, io, os
_left = os.environ.get("CHIEF_TEST_DISK_FULL")
if _left is not None:
    _room = [int(_left)]
    _open = io.open

    class _Filling:
        def __init__(self, handle):
            self._handle = handle

        def write(self, data):
            if len(data) > _room[0]:
                if _room[0]:
                    self._handle.write(data[: _room[0]])
                _room[0] = 0
                raise OSError(errno.ENOSPC, "No space left on device")
            _room[0] -= len(data)
            return self._handle.write(data)

        def __getattr__(self, name):
            return getattr(self._handle, name)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self._handle.close()

        def __iter__(self):
            return iter(self._handle)

    def _filling_open(file, mode="r", *args, **kwargs):
        handle = _open(file, mode, *args, **kwargs)
        return _Filling(handle) if any(c in mode for c in "wax+") else handle

    builtins.open = io.open = _filling_open
`;

describe.skipIf(!hasPython)("going back with the real engine on a disk that fills up", () => {
  const backupDir = path.join(repo, "backup");
  let shim = "";
  const runner = (room: number | null) =>
    engineRunner(python, backupDir, { ...process.env, ...(room === null ? {} : { CHIEF_TEST_DISK_FULL: String(room) }) } as Record<string, string>, [shim]);
  /** The engine: on a full disk once it is; `fillsAt`: the command whose writes fill it, after `room` bytes. */
  const fill = { at: "", room: 0, calls: [] as string[] };
  const engine: EngineRunner = async (args, onProgress) => {
    fill.calls.push(args[0]);
    if (args[0] === fill.at && !disk.full) {
      const result = await runner(fill.room)(args, onProgress);
      disk.full = true;
      return result;
    }
    return runner(disk.full ? 0 : null)(args, onProgress);
  };

  type Pc = { dir: string; hermes: string; appDir: string; safety: string; desktop: string };

  async function upgradedPc(): Promise<Pc> {
    const dir = fresh("pc");
    const hermes = path.join(dir, "hermes");
    const chief = path.join(hermes, "profiles", "chief");
    const appDir = path.join(dir, "app");
    for (const d of ["memories", "cache/inbound"]) mkdirSync(path.join(chief, d), { recursive: true });
    for (const d of [path.join(hermes, "bin"), path.join(hermes, "node_modules", "pkg"), appDir]) mkdirSync(d, { recursive: true });
    writeFileSync(path.join(chief, "SOUL.md"), "before the update\n");
    writeFileSync(path.join(chief, "config.yaml"), "model: old\n");
    writeFileSync(path.join(chief, ".env"), "OPENROUTER_API_KEY=synthetic-openrouter-value\n");
    writeFileSync(path.join(chief, "memories", "MEMORY.md"), Array.from({ length: 20000 }, (_, i) => `memory line ${i}\n`).join(""));
    writeFileSync(path.join(chief, "cache", "inbound", "photo.jpg"), "a photo");
    writeFileSync(path.join(hermes, "bin", "hermes.cmd"), "@echo off\n");
    writeFileSync(path.join(hermes, "node_modules", "pkg", "index.js"), "module\n");
    const made = await runner(null)(["backup", "--dest", path.join(dir, "backups"), "--parts", "setup", "--kind", "pre-update", "--local", "--keep", "0", "--hermes-root", hermes, "--app-version", "0.1.58"]);
    if (!made.ok) throw new Error(String(made.error));
    // 0.1.58's Hermes migrated it, and the owner kept using it.
    writeFileSync(path.join(chief, "config.yaml"), "model: new\nschema: 35\n");
    writeFileSync(path.join(chief, "SOUL.md"), "after the update\n");
    writeFileSync(path.join(chief, "after.md"), "a conversation after the update\n");
    writeFileSync(path.join(chief, "cache", "inbound", "later.jpg"), "a photo after the update");
    mkdirSync(path.join(chief, "runtime"));
    writeFileSync(path.join(chief, "runtime", "seal.json"), "newer engine's runtime");
    writeFileSync(path.join(appDir, "desktop.json"), NEWER_DESKTOP);
    writeFileSync(path.join(appDir, "desktop.json.bak"), NEWER_BAK);
    recordEngineReturn(appDir, { from: "0.1.56", fromHermes: "old", to: "0.1.58", toHermes: "new", archive: made.path as string, desktop: OLDER_DESKTOP });
    return { dir, hermes, appDir, safety: path.join(dir, "safety"), desktop: path.join(appDir, "desktop.json") };
  }

  const returnDeps = (pc: Pc) => ({ engine, appDir: pc.appDir, hermesRoot: pc.hermes, safetyDir: pc.safety, appVersion: "0.1.58" });
  let refNew: Record<string, string>;
  let refOld: Record<string, string>;
  /** The size of the safety backup an undisturbed return writes. */
  let safetySize = 0;

  beforeAll(async () => {
    shim = path.join(root, "shim");
    mkdirSync(shim, { recursive: true });
    writeFileSync(path.join(shim, "sitecustomize.py"), SITECUSTOMIZE);
    // The two references: the newer data as the owner left it, and the data a return that nothing disturbed ends with.
    const pc = await upgradedPc();
    refNew = tree(pc.hermes);
    const result = await applyEngineReturn(readEngineReturn(pc.appDir)!, returnDeps(pc));
    if (!result.ok) throw new Error(result.error);
    await result.commit();
    refOld = tree(pc.hermes);
    safetySize = statSync(result.safetyBackup).size;
    expect(refOld).not.toEqual(refNew);
  }, 120_000);

  beforeEach(() => {
    fill.at = "";
    fill.calls = [];
  });

  /** One whole version of the data, its own settings, no leftovers, and a safety backup (when there is one) that opens. */
  async function expectEnd(pc: Pc, version: "0.1.56" | "0.1.58", safetyBackups: number) {
    expect(tree(pc.hermes)).toEqual(version === "0.1.58" ? refNew : refOld);
    const older = desktopFor(readEngineReturn(pc.appDir)!);
    expect(readFileSync(pc.desktop, "utf8")).toBe(version === "0.1.58" ? NEWER_DESKTOP : older);
    expect(readFileSync(`${pc.desktop}.bak`, "utf8")).toBe(version === "0.1.58" ? NEWER_BAK : older);
    expect([...leftovers(pc.dir), ...readdirSync(pc.dir).filter((name) => name.startsWith("chief-backup-"))]).toEqual([]);
    expect(existsSync(stateDirFor(pc.appDir)) ? readdirSync(stateDirFor(pc.appDir)) : []).toEqual([]);
    const listed = existsSync(pc.safety) ? ((await runner(null)(["list", "--dest", pc.safety])).backups as { path: string }[]) : [];
    expect(listed.length).toBe(safetyBackups);
    expect(existsSync(pc.safety) ? readdirSync(pc.safety).length : 0).toBe(safetyBackups); // nothing else there
    for (const b of listed) expect(await runner(null)(["inspect", "--file", b.path, "--app-version", "0.1.58"])).toMatchObject({ ok: true, compatible: true });
  }

  it.each([
    ["the copy of the newer settings kept for undo", "desktop.json.before-return.tmp"],
    ["the older settings put ready", "desktop.json.return.tmp"],
    ["the older settings' backup put ready", "desktop.json.bak.return.tmp"],
    ["the copy of the newer settings", "desktop.json.newer.tmp"],
    ["the copy of the newer settings' backup", "desktop.json.bak.newer.tmp"],
  ])("writing %s fills the disk: nothing changes", async (_what, file) => {
    const pc = await upgradedPc();
    disk.match = (f) => f.endsWith(file);
    disk.room = 10;
    const result = await applyEngineReturn(readEngineReturn(pc.appDir)!, returnDeps(pc));
    expect(disk.trippedAt).toBe(path.join(pc.appDir, file));
    expect(result).toMatchObject({ ok: false, error: expect.stringMatching(/^The settings of 0\.1\.56 couldn't be prepared \(ENOSPC.*\); nothing was changed\.$/) });
    expect(fill.calls).toEqual(["recover", "stage", "recover"]); // the staged copy discarded; apply never ran
    await expectEnd(pc, "0.1.58", 0);
  }, 60_000);

  it("unpacking the backup fills the disk part-way: nothing changes", async () => {
    const pc = await upgradedPc();
    Object.assign(fill, { at: "stage", room: 150_000 });
    const result = await applyEngineReturn(readEngineReturn(pc.appDir)!, returnDeps(pc));
    expect(result).toEqual({ ok: false, error: "There isn't enough free space to restore this backup." });
    expect(fill.calls).toEqual(["recover", "stage", "recover"]);
    await expectEnd(pc, "0.1.58", 0);
  }, 60_000);

  it("the safety backup fills the disk part-way: nothing changes, and no partial backup is left", async () => {
    const pc = await upgradedPc();
    Object.assign(fill, { at: "apply", room: 4_000 });
    const result = await applyEngineReturn(readEngineReturn(pc.appDir)!, returnDeps(pc));
    expect(result).toEqual({ ok: false, error: "There isn't enough free space for the backup. Free some space or choose another folder." });
    expect(fill.calls).toEqual(["recover", "stage", "apply", "recover"]);
    await expectEnd(pc, "0.1.58", 0);
  }, 60_000);

  it("after the safety backup, the swap's journal fills the disk: rolled back, the safety backup kept whole", async () => {
    const pc = await upgradedPc();
    // Room for the whole safety backup (give or take its folder names), not for the journal after it.
    Object.assign(fill, { at: "apply", room: safetySize + 300 });
    const result = await applyEngineReturn(readEngineReturn(pc.appDir)!, returnDeps(pc));
    expect(result).toMatchObject({ ok: false });
    expect(fill.calls).toEqual(["recover", "stage", "apply", "recover"]);
    await expectEnd(pc, "0.1.58", 1);
  }, 60_000);

  function updaterFor(pc: Pc, handOff: UpdaterDeps["handOff"]) {
    const pkg = Buffer.alloc(1024, 3);
    const older = {
      format: "chief-release", format_version: 1, version: "0.1.56", published: "2026-12-12T00:00:00Z", notes: "",
      package: { file: packageName("0.1.56"), bytes: pkg.length, sha256: createHash("sha256").update(pkg).digest("hex") },
      hermes: { base_version: "0.23.1", commit: "old" }, data: { schema: 1, min_reader: "0.1.56" },
    } as unknown as Release;
    const updates = path.join(pc.dir, "updates");
    mkdirSync(updates, { recursive: true });
    writeFileSync(path.join(updates, older.package.file), pkg);
    const log: string[] = [];
    const updater = new Updater({
      source: () => null, currentVersion: "0.1.58", publicKey: "", updatesDir: updates, skipped: () => [], freeBytes: async () => 10e9,
      activeWork: async () => ({ busy: false, reasons: [] }), history: () => [older],
      backup: async () => (log.push("backup"), { ok: true }),
      stopChief: async () => void log.push("stop"),
      startChief: async () => void log.push("start"),
      handOff,
      returnData: (_release, progress) => applyEngineReturn(readEngineReturn(pc.appDir)!, { ...returnDeps(pc), progress }),
    });
    return { updater, log };
  }

  it("the hand-off fills the disk (its job file): the return is undone without writing a byte", async () => {
    const pc = await upgradedPc();
    const { updater, log } = updaterFor(pc, async () => {
      disk.full = true; // what was left went to the safety backup
      mkdirSync(path.join(pc.dir, "updater"), { recursive: true });
      writeFileSync(path.join(pc.dir, "updater", "job-0.1.56.json"), "{}");
      return { ok: true, via: "helper" };
    });
    expect(await updater.rollback("0.1.56")).toEqual(expect.objectContaining({ status: "error", error: HANDOFF_DISK_FULL }));
    expect(fill.calls).toEqual(["recover", "stage", "apply", "rollback"]);
    expect(log).toEqual(["backup", "stop", "start"]);
    rmSync(path.join(pc.dir, "updater"), { recursive: true, force: true }); // the helper's folder, not the data
    await expectEnd(pc, "0.1.58", 1);
  }, 60_000);

  it("the commit on a full disk: the data from before the update, with its settings", async () => {
    const pc = await upgradedPc();
    const { updater, log } = updaterFor(pc, async () => {
      disk.full = true;
      return { ok: true, via: "helper" };
    });
    expect(await updater.rollback("0.1.56")).toMatchObject({ status: "restarting" });
    expect(fill.calls).toEqual(["recover", "stage", "apply", "finish"]);
    expect(log).toEqual(["backup", "stop"]);
    await expectEnd(pc, "0.1.56", 1);
  }, 60_000);
});
