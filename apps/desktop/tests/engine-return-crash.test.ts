import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { cpSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

/**
 * The app dies part-way through going back to 0.1.56 (a crash or a power cut), and starts again as 0.1.58. The start
 * (engine-return.ts settleReturnAtStart before the settings are read, finishReturnAtStart in boot) must end with
 * 0.1.58's own data and settings, or with the plain error and an untouched disk: never a mix, never anything started
 * on a half-swapped folder. A death freezes the disk: from that moment every write, rename or delete of this process
 * fails and the engine isn't run again; the engine itself dies inside a command through a sitecustomize
 * (engine-shim.ts). With no journal, the start does one existence check and nothing else.
 */
const world = vi.hoisted(() => ({
  dead: false,
  /** Dies right after a rename for which this says true. */
  dieAfterRename: null as null | ((from: string, to: string) => boolean),
  /** Every fs call, while recording: [function, first argument]. */
  recording: false,
  calls: [] as [string, string][],
}));

vi.mock("node:fs", async (importOriginal) => {
  const real = await importOriginal<typeof import("node:fs")>();
  class Died extends Error {}
  const writes = new Set(["renameSync", "rmSync", "writeSync", "writeFileSync", "mkdirSync", "cpSync", "copyFileSync", "unlinkSync", "rmdirSync", "appendFileSync", "createWriteStream"]);
  const out: Record<string, unknown> = {};
  for (const [name, value] of Object.entries(real)) {
    if (typeof value !== "function" || /^[A-Z]/.test(name)) {
      out[name] = value;
      continue;
    }
    out[name] = (...args: unknown[]) => {
      if (world.recording) world.calls.push([name, String(args[0])]);
      const writing = writes.has(name) || (name === "openSync" && !["r", undefined].includes(args[1] as string | undefined));
      if (world.dead && writing) throw new Died(`the app died before ${name}`);
      const result = (value as (...a: unknown[]) => unknown)(...args);
      if (name === "renameSync" && world.dieAfterRename?.(String(args[0]), String(args[1]))) world.dead = true;
      return result;
    };
  }
  return { ...out, default: out };
});

import { createBoot, type BootDeps } from "../src/boot";
import {
  applyEngineReturn,
  desktopFor,
  finishReturnAtStart,
  readEngineReturn,
  recordEngineReturn,
  RETURN_DAMAGED,
  RETURN_HELD,
  returnUndone,
  settleReturnAtStart,
  stateDirFor,
  type ReturnAtStart,
} from "../src/engine-return";
import { engineRunner, type EngineRunner } from "../src/restore";
import { packageName, Updater, type Release } from "../src/updater";
import { SITECUSTOMIZE } from "./engine-shim";

const repo = path.resolve(__dirname, "../../..");
const python = process.env.CHIEF_TEST_PYTHON || "python";
const hasPython = spawnSync(python, ["-c", "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)"]).status === 0;
const root = mkdtempSync(path.join(tmpdir(), "chief-return-crash-"));
afterAll(() => rmSync(root, { recursive: true, force: true }));

const OLDER_DESKTOP = JSON.stringify({ lastVersion: "0.1.56", healthyVersion: "0.1.56", lastHermes: "old", provisionKey: "0.1.56:abc", dataSchema: 1 });
const NEWER_DESKTOP = JSON.stringify({ lastVersion: "0.1.58", healthyVersion: "0.1.58", lastHermes: "new", dataSchema: 1 });
const NEWER_BAK = JSON.stringify({ lastVersion: "0.1.58", lastHermes: "new", older: 1 });
const DIED = "The backup tool stopped unexpectedly.";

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

let n = 0;
type Pc = { dir: string; hermes: string; appDir: string; safety: string; desktop: string };
const pcAt = (dir: string): Pc => ({ dir, hermes: path.join(dir, "hermes"), appDir: path.join(dir, "app"), safety: path.join(dir, "safety"), desktop: path.join(dir, "app", "desktop.json") });

describe.skipIf(!hasPython)("the app dies part-way through going back, then starts again", () => {
  let shim = "";
  const runner = (env: Record<string, string> = {}) =>
    engineRunner(python, path.join(repo, "backup"), { ...process.env, ...env } as Record<string, string>, [shim]);
  /** The engine command that dies, and after which of its renames. */
  const kill = { at: "", after: 0, env: {} as Record<string, string> };
  const calls: string[] = [];
  /** The engine as the app runs it: never again once the app has died. */
  const engine: EngineRunner = async (args, onProgress) => {
    if (world.dead) throw new Error("the app died");
    calls.push(args[0]);
    if (args[0] === kill.at) {
      kill.at = "";
      const result = await runner({ ...kill.env, CHIEF_TEST_DIE_AFTER_REPLACE: String(kill.after) })(args, onProgress);
      if (result.error === DIED) {
        world.dead = true;
        throw new Error("the app died with the engine");
      }
      return result;
    }
    return runner(kill.env)(args, onProgress);
  };

  let golden = "";
  let refNew: Record<string, string>;
  let refOld: Record<string, string>;

  beforeAll(async () => {
    shim = path.join(root, "shim");
    mkdirSync(shim, { recursive: true });
    writeFileSync(path.join(shim, "sitecustomize.py"), SITECUSTOMIZE);
    // 0.1.58 after its first start: the pre-update backup of 0.1.56's setup, then the migration and newer use.
    golden = path.join(root, "golden");
    const pc = pcAt(golden);
    const chief = path.join(pc.hermes, "profiles", "chief");
    for (const d of ["memories", "cache/inbound"]) mkdirSync(path.join(chief, d), { recursive: true });
    for (const d of [path.join(pc.hermes, "bin"), path.join(pc.hermes, "node_modules", "pkg"), pc.appDir]) mkdirSync(d, { recursive: true });
    writeFileSync(path.join(chief, "SOUL.md"), "before the update\n");
    writeFileSync(path.join(chief, "config.yaml"), "model: old\n");
    writeFileSync(path.join(chief, ".env"), "OPENROUTER_API_KEY=synthetic-openrouter-value\n");
    writeFileSync(path.join(chief, "memories", "MEMORY.md"), Array.from({ length: 2000 }, (_, i) => `memory line ${i}\n`).join(""));
    writeFileSync(path.join(chief, "cache", "inbound", "photo.jpg"), "a photo");
    writeFileSync(path.join(pc.hermes, "bin", "hermes.cmd"), "@echo off\n");
    writeFileSync(path.join(pc.hermes, "node_modules", "pkg", "index.js"), "module\n");
    const made = await runner()(["backup", "--dest", path.join(golden, "backups"), "--parts", "setup", "--kind", "pre-update", "--local", "--keep", "0", "--hermes-root", pc.hermes, "--app-version", "0.1.58"]);
    if (!made.ok) throw new Error(String(made.error));
    writeFileSync(path.join(chief, "config.yaml"), "model: new\nschema: 35\n");
    writeFileSync(path.join(chief, "SOUL.md"), "after the update\n");
    writeFileSync(path.join(chief, "after.md"), "a conversation after the update\n");
    writeFileSync(path.join(chief, "cache", "inbound", "later.jpg"), "a photo after the update");
    writeFileSync(pc.desktop, NEWER_DESKTOP);
    writeFileSync(`${pc.desktop}.bak`, NEWER_BAK);
    recordEngineReturn(pc.appDir, { from: "0.1.56", fromHermes: "old", to: "0.1.58", toHermes: "new", archive: made.path as string, desktop: OLDER_DESKTOP });
    refNew = tree(pc.hermes);
    const ref = copy();
    const result = await applyEngineReturn(readEngineReturn(ref.appDir)!, deps(ref));
    if (!result.ok) throw new Error(result.error);
    await result.commit();
    refOld = tree(ref.hermes);
    expect(refOld).not.toEqual(refNew);
  }, 120_000);

  beforeEach(() => {
    world.dead = false;
    world.dieAfterRename = null;
    world.recording = false;
    world.calls = [];
    Object.assign(kill, { at: "", after: 0, env: {} });
    calls.length = 0;
  });

  function copy(): Pc {
    const dir = path.join(root, `pc-${n++}`);
    cpSync(golden, dir, { recursive: true });
    return pcAt(dir);
  }
  const deps = (pc: Pc) => ({ engine, appDir: pc.appDir, hermesRoot: pc.hermes, safetyDir: pc.safety, appVersion: "0.1.58" });

  /** The next start of 0.1.58: the settings before the store reads them, then boot's step. */
  async function start(pc: Pc): Promise<{ decision: ReturnAtStart; done: Awaited<ReturnType<typeof finishReturnAtStart>> }> {
    world.dead = false;
    world.dieAfterRename = null;
    let decision: ReturnAtStart;
    try {
      decision = settleReturnAtStart(pc.appDir, "0.1.58", () => pc.hermes);
    } catch (e) {
      if (!world.dead) throw e;
      return { decision: { action: "none" }, done: null }; // died while settling
    }
    if (world.dead) return { decision, done: null };
    const done = await finishReturnAtStart(pc.appDir, decision, "0.1.58", pc.hermes, engine).catch((e: unknown) => {
      if (!world.dead) throw e;
      return null; // died while the engine put the data back
    });
    return { decision, done };
  }

  /** 0.1.58's own data and settings; a safety backup, if there is one, whole; and the next start does nothing more. */
  async function expectNewer(pc: Pc) {
    expect(tree(pc.hermes)).toEqual(refNew);
    expect(readFileSync(pc.desktop, "utf8")).toBe(NEWER_DESKTOP);
    expect(readFileSync(`${pc.desktop}.bak`, "utf8")).toBe(NEWER_BAK);
    const journal = path.join(stateDirFor(pc.appDir), "restore-journal.json");
    // Gone (undone, renamed aside), or still "staged" (nothing had moved; the next Go back discards it).
    if (existsSync(journal)) expect(JSON.parse(readFileSync(journal, "utf8")).state).toBe("staged");
    if (existsSync(pc.safety)) {
      const listed = (await runner()(["list", "--dest", pc.safety])).backups as { path: string }[];
      expect(listed.length).toBe(readdirSync(pc.safety).length); // no partial backup beside them
      for (const b of listed) expect(await runner()(["inspect", "--file", b.path, "--app-version", "0.1.58"])).toMatchObject({ ok: true, compatible: true });
    }
    expect(settleReturnAtStart(pc.appDir, "0.1.58", () => pc.hermes)).toEqual({ action: "none" });
  }

  /** Starts until one isn't cut short (at most a few), then the end state. */
  async function startUntilDone(pc: Pc) {
    for (let i = 0; i < 4; i++) {
      const { decision, done } = await start(pc);
      if (world.dead) continue;
      if (decision.action === "undo") expect(done).toEqual({ ok: true, note: returnUndone("0.1.56") });
      else expect(done).toBeNull();
      return decision;
    }
    throw new Error("never finished");
  }

  it("with no journal, a start checks that one file exists and does nothing else", async () => {
    const pc = copy();
    const engineCalls: string[] = [];
    const spy: EngineRunner = async (args) => (engineCalls.push(args[0]), { ok: true });
    const rootAsked = vi.fn(() => pc.hermes);
    world.recording = true;
    const decision = settleReturnAtStart(pc.appDir, "0.1.58", rootAsked);
    const done = await finishReturnAtStart(pc.appDir, decision, "0.1.58", pc.hermes, spy);
    world.recording = false;
    expect(decision).toEqual({ action: "none" });
    expect(done).toBeNull();
    expect(world.calls).toEqual([["existsSync", path.join(stateDirFor(pc.appDir), "restore-journal.json")]]);
    expect(engineCalls).toEqual([]);
    expect(rootAsked).not.toHaveBeenCalled();
  });

  it("with a finished (rolled back) or staged journal, it reads that journal and does nothing else", async () => {
    for (const state of ["rolled-back", "staged"]) {
      const pc = copy();
      const journal = path.join(stateDirFor(pc.appDir), "restore-journal.json");
      mkdirSync(path.dirname(journal), { recursive: true });
      writeFileSync(journal, JSON.stringify({ state, app_version: "0.1.58" }));
      const engineCalls: string[] = [];
      world.calls = [];
      world.recording = true;
      const decision = settleReturnAtStart(pc.appDir, "0.1.58", () => pc.hermes);
      const done = await finishReturnAtStart(pc.appDir, decision, "0.1.58", pc.hermes, async (args) => (engineCalls.push(args[0]), { ok: true }));
      world.recording = false;
      expect(decision).toEqual({ action: "none" });
      expect(done).toBeNull();
      expect(world.calls).toEqual([
        ["existsSync", journal],
        ["readFileSync", journal],
      ]);
      expect(engineCalls).toEqual([]);
    }
  });

  it("dies after each rename of the swap: the next start puts 0.1.58's data back", async () => {
    let died = 0;
    for (let after = 1; after < 40; after++) {
      const pc = copy();
      Object.assign(kill, { at: "apply", after });
      const result = await applyEngineReturn(readEngineReturn(pc.appDir)!, deps(pc)).catch(() => null);
      if (!world.dead) {
        expect(result).toMatchObject({ ok: true }); // every rename passed: the swap finished
        break;
      }
      died++;
      await startUntilDone(pc);
      await expectNewer(pc);
    }
    // The safety backup; each journal write; the two folders; each carried folder; the rollback copy; "applied".
    expect(died).toBeGreaterThanOrEqual(14);
  }, 300_000);

  it("dies after the swap, before the settings are put in place", async () => {
    const pc = copy();
    const real = engine;
    const result = await applyEngineReturn(readEngineReturn(pc.appDir)!, {
      ...deps(pc),
      engine: async (args, p) => {
        const r = await real(args, p);
        if (args[0] === "apply") {
          world.dead = true;
          throw new Error("died");
        }
        return r;
      },
    }).catch(() => null);
    expect(result).toBeNull();
    expect(await startUntilDone(pc)).toMatchObject({ action: "undo" });
    await expectNewer(pc);
  }, 60_000);

  it("dies between the two settings renames", async () => {
    const pc = copy();
    world.dieAfterRename = (from) => from.endsWith(`desktop.json.return`);
    await applyEngineReturn(readEngineReturn(pc.appDir)!, deps(pc)).catch(() => null);
    expect(world.dead).toBe(true);
    expect(readFileSync(pc.desktop, "utf8")).toBe(desktopFor(readEngineReturn(pc.appDir)!)); // half: desktop.json is 0.1.56's
    expect(readFileSync(`${pc.desktop}.bak`, "utf8")).toBe(NEWER_BAK);
    expect(await startUntilDone(pc)).toMatchObject({ action: "undo" });
    await expectNewer(pc);
  }, 60_000);

  function updaterFor(pc: Pc, handOff: () => Promise<{ ok: true; via: "helper" }>) {
    const pkg = Buffer.alloc(1024, 3);
    const older = {
      format: "chief-release", format_version: 1, version: "0.1.56", published: "2026-12-12T00:00:00Z", notes: "",
      package: { file: packageName("0.1.56"), bytes: pkg.length, sha256: createHash("sha256").update(pkg).digest("hex") },
      hermes: { base_version: "0.23.1", commit: "old" }, data: { schema: 1, min_reader: "0.1.56" },
    } as unknown as Release;
    const updates = path.join(pc.dir, "updates");
    mkdirSync(updates, { recursive: true });
    writeFileSync(path.join(updates, older.package.file), pkg);
    return new Updater({
      source: () => null, currentVersion: "0.1.58", publicKey: "", updatesDir: updates, skipped: () => [], freeBytes: async () => 10e9,
      activeWork: async () => ({ busy: false, reasons: [] }), history: () => [older],
      backup: async () => ({ ok: true }), stopChief: async () => undefined, startChief: async () => undefined,
      handOff,
      returnData: () => applyEngineReturn(readEngineReturn(pc.appDir)!, deps(pc)),
    });
  }

  it("dies after the hand-off, before the commit, and 0.1.56 never ran: the next 0.1.58 start undoes it", async () => {
    const pc = copy();
    await updaterFor(pc, async () => {
      world.dead = true;
      return { ok: true, via: "helper" };
    }).rollback("0.1.56");
    expect(existsSync(path.join(stateDirFor(pc.appDir), "restore-journal.json"))).toBe(true); // never committed
    expect(await startUntilDone(pc)).toMatchObject({ action: "undo" });
    await expectNewer(pc);
  }, 60_000);

  it("dies before the commit, 0.1.56 then ran on its data: 0.1.58 later starts and leaves it all alone", async () => {
    const pc = copy();
    await updaterFor(pc, async () => {
      world.dead = true;
      return { ok: true, via: "helper" };
    }).rollback("0.1.56");
    world.dead = false;
    writeFileSync(pc.desktop, JSON.stringify({ ...JSON.parse(OLDER_DESKTOP), bootAttempts: { version: "0.1.56", count: 0 } })); // 0.1.56's start
    const before = tree(pc.dir);
    expect(await startUntilDone(pc)).toEqual({ action: "none" });
    expect(tree(pc.dir)).toEqual(before);
    expect(tree(pc.hermes)).toEqual(refOld);
  }, 60_000);

  it("dies at each step of the start's own recovery, then starts again: still 0.1.58's data and settings", async () => {
    // From the state with the most to undo: the swap done, desktop.json put in place, its backup not yet.
    const setUp = async () => {
      const pc = copy();
      world.dieAfterRename = (from) => from.endsWith(`desktop.json.return`);
      await applyEngineReturn(readEngineReturn(pc.appDir)!, deps(pc)).catch(() => null);
      expect(world.dead).toBe(true);
      return pc;
    };
    // The settings renames, before the store reads them.
    for (let m = 1; ; m++) {
      const pc = await setUp();
      let renames = 0;
      world.dead = false;
      world.dieAfterRename = () => ++renames === m;
      try {
        settleReturnAtStart(pc.appDir, "0.1.58", () => pc.hermes);
      } catch {
        /* died */
      }
      const died = world.dead;
      await startUntilDone(pc);
      await expectNewer(pc);
      if (!died) {
        expect(m).toBe(6); // after each of its five renames: the marker, desktop.json aside and back, its backup aside and back
        break;
      }
      expect(m).toBeLessThan(10);
    }
    // The engine's renames in boot.
    for (let after = 1; ; after++) {
      const pc = await setUp();
      world.dead = false;
      const decision = settleReturnAtStart(pc.appDir, "0.1.58", () => pc.hermes);
      Object.assign(kill, { at: "undo", after });
      await finishReturnAtStart(pc.appDir, decision, "0.1.58", pc.hermes, engine).catch(() => null);
      const died = world.dead;
      await startUntilDone(pc);
      await expectNewer(pc);
      if (!died) {
        // after each rename: the rollback journal into place, three carried folders back, the restored root aside,
        // the old root back, the journal set aside
        expect(after).toBe(8);
        break;
      }
      expect(after).toBeLessThan(15);
    }
  }, 300_000);

  /** Boot with everything but the go-back recovery recorded, as main.ts wires it. */
  function bootFor(pc: Pc, decision: () => ReturnAtStart) {
    const did: string[] = [];
    const steps: string[] = [];
    const note = (name: string) => async () => void did.push(name);
    const deps: BootDeps = {
      setStep: (id, state, detail) => steps.push(`${id} ${state}${detail ? ` ${detail}` : ""}`),
      showBootPage: async () => undefined,
      missing: () => [],
      loadToken: () => undefined,
      newerDataError: () => null,
      endLeftovers: async () => undefined,
      choosePorts: async () => undefined,
      recoverReturn: () => finishReturnAtStart(pc.appDir, decision(), "0.1.58", pc.hermes, engine),
      restoreJournalExists: () => false,
      recover: async () => ({ ok: true }),
      provisionKey: () => "k",
      lastProvisionKey: () => "",
      pluginEdited: async () => false,
      provision: async () => (did.push("provision"), { ok: true }),
      saveProvisionKey: () => undefined,
      backupNeeded: () => "Backing up…",
      backup: async () => (did.push("backup"), { ok: true }),
      recordStart: () => void did.push("record start"),
      claimGateway: async () => "own",
      startGateway: note("gateway"),
      gatewayUp: async () => ({ ok: true }),
      gatewayDetail: () => "",
      startWeb: async () => (did.push("web"), { ok: true }),
      openDashboard: note("dashboard"),
      quit: () => undefined,
      name: () => "Chief",
      now: () => 0,
      log: () => undefined,
    };
    return { boot: createBoot(deps), did, steps };
  }

  it("a file still held open: boot shows the plain error, starts nothing, and Try again finishes it", async () => {
    const pc = copy();
    world.dieAfterRename = (from) => from.endsWith(`desktop.json.return`);
    await applyEngineReturn(readEngineReturn(pc.appDir)!, deps(pc)).catch(() => null);
    world.dead = false;
    world.dieAfterRename = null;
    let decision = settleReturnAtStart(pc.appDir, "0.1.58", () => pc.hermes);
    expect(decision).toMatchObject({ action: "undo" });
    kill.env = { CHIEF_TEST_HELD: ".before-restore-" }; // another program has a file open in 0.1.58's data
    const { boot, did, steps } = bootFor(pc, () => decision);
    expect(await boot.run()).toBe("error");
    expect(steps.at(-1)).toBe(`prepare error ${RETURN_HELD}`);
    expect(did).toEqual([]); // no backup, provisioning, gateway or dashboard
    expect(existsSync(path.join(stateDirFor(pc.appDir), "restore-journal.json"))).toBe(true);
    kill.env = {}; // closed
    expect(await boot.run()).toBe("ready");
    expect(steps).toContain(`prepare working ${returnUndone("0.1.56")}`);
    decision = { action: "none" };
    await expectNewer(pc);
  }, 60_000);

  it("a stale or damaged journal: the plain error, nothing started, nothing on disk changed", async () => {
    const make = async () => {
      const pc = copy();
      world.dieAfterRename = (from) => from.endsWith(`desktop.json.return`);
      await applyEngineReturn(readEngineReturn(pc.appDir)!, deps(pc)).catch(() => null);
      world.dead = false;
      world.dieAfterRename = null;
      return pc;
    };
    const journalOf = (pc: Pc) => path.join(stateDirFor(pc.appDir), "restore-journal.json");
    const edit = (pc: Pc, change: (j: Record<string, unknown>) => void) => {
      const j = JSON.parse(readFileSync(journalOf(pc), "utf8"));
      change(j);
      writeFileSync(journalOf(pc), JSON.stringify(j));
    };
    const kinds: [string, (pc: Pc) => void][] = [
      ["unparsable", (pc) => writeFileSync(journalOf(pc), "{\"state\": \"applied\", \"steps\": [")],
      ["half-written", (pc) => edit(pc, (j) => delete j.steps)],
      ["from an older version (no version)", (pc) => edit(pc, (j) => delete j.app_version)],
      ["from another version", (pc) => edit(pc, (j) => (j.app_version = "0.1.57"))],
      ["an unknown state", (pc) => edit(pc, (j) => (j.state = "half-done"))],
      ["another Hermes root", (pc) => edit(pc, (j) => (j.targets = { hermes: path.join(pc.dir, "elsewhere") }))],
      ["folders that don't exist", (pc) => {
        const j = JSON.parse(readFileSync(journalOf(pc), "utf8"));
        const step = (j.steps as { previous: string }[])[0];
        rmSync(pc.hermes, { recursive: true }); // neither the root nor the folder it names as the old data is there
        cpSync(step.previous, path.join(pc.dir, "moved-by-hand"), { recursive: true });
        rmSync(step.previous, { recursive: true });
      }],
      ["folder names that don't match", (pc) => edit(pc, (j) => ((j.steps as { aside: string }[])[0].aside = path.join(pc.dir, "somewhere")))],
      ["an applied journal without its rollback copy", (pc) => rmSync(path.join(stateDirFor(pc.appDir), "restore-journal.rollback.json"))],
      ["settings record from another version", (pc) => {
        const kept = path.join(pc.appDir, "desktop.json.before-return");
        writeFileSync(kept, JSON.stringify({ ...JSON.parse(readFileSync(kept, "utf8")), by: "0.1.57" }));
      }],
    ];
    for (const [kind, damage] of kinds) {
      const pc = await make();
      damage(pc);
      const before = tree(pc.dir);
      const decision = settleReturnAtStart(pc.appDir, "0.1.58", () => pc.hermes);
      expect(decision, kind).toMatchObject({ action: "blocked", error: RETURN_DAMAGED });
      const { boot, did, steps } = bootFor(pc, () => decision);
      expect(await boot.run(), kind).toBe("error");
      expect(steps.at(-1), kind).toBe(`prepare error ${RETURN_DAMAGED}`);
      expect(did, kind).toEqual([]);
      expect(calls.filter((c) => c === "undo"), kind).toEqual([]);
      expect(tree(pc.dir), kind).toEqual(before); // exactly as it was
    }
  }, 300_000);

  it("the engine refuses a journal that doesn't fit, whatever the app decided", async () => {
    const pc = copy();
    world.dieAfterRename = (from) => from.endsWith(`desktop.json.return`);
    await applyEngineReturn(readEngineReturn(pc.appDir)!, deps(pc)).catch(() => null);
    world.dead = false;
    const journal = path.join(stateDirFor(pc.appDir), "restore-journal.json");
    const j = JSON.parse(readFileSync(journal, "utf8"));
    j.app_version = "0.1.57";
    writeFileSync(journal, JSON.stringify(j));
    const before = tree(pc.dir);
    const done = await finishReturnAtStart(pc.appDir, { action: "undo", to: "0.1.56", root: pc.hermes }, "0.1.58", pc.hermes, engine);
    expect(done).toEqual({ ok: false, error: RETURN_DAMAGED });
    expect(tree(pc.dir)).toEqual(before);
  }, 60_000);

  it("the next Go back clears what the start left beside the data", async () => {
    const pc = copy();
    world.dieAfterRename = (from) => from.endsWith(`desktop.json.return`);
    await applyEngineReturn(readEngineReturn(pc.appDir)!, deps(pc)).catch(() => null);
    await startUntilDone(pc);
    const beside = () => readdirSync(pc.dir).filter((name) => name.includes(".rolled-back-") || name.includes(".chief-restore"));
    expect(beside().length).toBeGreaterThan(0);
    const result = await applyEngineReturn(readEngineReturn(pc.appDir)!, deps(pc));
    if (!result.ok) throw new Error(result.error);
    expect(beside()).toEqual([]);
    expect(readdirSync(stateDirFor(pc.appDir)).filter((name) => name.startsWith("restore-journal.undone-"))).toEqual([]);
    expect(readdirSync(pc.appDir).filter((name) => /\.undone-|\.undoing$/.test(name))).toEqual([]);
    await result.commit();
    expect(tree(pc.hermes)).toEqual(refOld);
  }, 60_000);
});
