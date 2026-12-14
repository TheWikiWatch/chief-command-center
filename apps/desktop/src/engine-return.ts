import { closeSync, existsSync, fsyncSync, openSync, readFileSync, renameSync, rmSync, writeSync } from "node:fs";
import path from "node:path";
import type { EngineRunner } from "./restore";

/**
 * Going back across a Hermes upgrade. A release with a different upstream Hermes migrates the Hermes data on its
 * first start, and the older version can't read the migrated data (store.ts rollbackBlock). So that first start
 * records what going back needs, once, before Hermes runs: the backup it took just before the migration and the
 * desktop settings the older version wrote. Going back puts both back while Chief is stopped, then Windows installs
 * the older package, which starts on exactly the data it left. The restore's safety backup keeps everything newer.
 * If Windows then refuses the older package, the restore is undone and this version starts again on its own data.
 */
export type EngineReturn = {
  schema: 1;
  /** The version (and Hermes build) that wrote the data in `archive`. */
  from: string;
  fromHermes: string;
  /** The version (and Hermes build) whose first start took the backup. */
  to: string;
  toHermes: string;
  /** The pre-update backup: the whole setup as it was before the migration. */
  archive: string;
  /** `from`'s desktop.json, as it was when `to` first started. */
  desktop: string;
  created: string;
};

const RECORD = "engine-return.json";
const KEEP_DESKTOP = "desktop.json.before-return";

export function stateDirFor(appDir: string): string {
  return path.join(appDir, "engine-return");
}

/** Whole or not at all: a write cut short (a full disk) leaves the file as it was and no temporary file beside it. */
function writeDurably(file: string, text: string) {
  const tmp = `${file}.tmp`;
  try {
    const fd = openSync(tmp, "w");
    try {
      writeSync(fd, text);
      fsyncSync(fd);
    } finally {
      closeSync(fd);
    }
    renameSync(tmp, file);
  } catch (e) {
    rmSync(tmp, { force: true });
    throw e;
  }
}

export function readEngineReturn(appDir: string): EngineReturn | null {
  try {
    const r = JSON.parse(readFileSync(path.join(appDir, RECORD), "utf8")) as Partial<EngineReturn>;
    const text = (v: unknown) => typeof v === "string" && v.length > 0;
    if (r.schema !== 1 || ![r.from, r.fromHermes, r.to, r.toHermes, r.archive, r.desktop, r.created].every(text)) return null;
    JSON.parse(r.desktop as string);
    return r as EngineReturn;
  } catch {
    return null;
  }
}

/**
 * Called by the first start of a new Hermes after its pre-update backup succeeded. A retry of that start can follow
 * a migration that already began, so its backup is no longer the old data: the first record for a transition stays.
 */
export function recordEngineReturn(appDir: string, r: Omit<EngineReturn, "schema" | "created">, now = new Date()): boolean {
  const existing = readEngineReturn(appDir);
  if (existing && existing.from === r.from && existing.to === r.to && existing.toHermes === r.toHermes && existsSync(existing.archive)) return false;
  if (!r.from || !r.fromHermes || r.fromHermes === r.toHermes || !r.archive || !r.desktop) return false;
  writeDurably(path.join(appDir, RECORD), JSON.stringify({ schema: 1, ...r, created: now.toISOString() }, null, 2));
  return true;
}

/** The record that lets this install go back to `version`: made by this Hermes build, its backup still on disk. */
export function returnFor(appDir: string, version: string, currentHermes: string): EngineReturn | null {
  const r = readEngineReturn(appDir);
  return r && r.from === version && !!currentHermes && r.toHermes === currentHermes && existsSync(r.archive) ? r : null;
}

/** The older version's settings, without this version's start attempts (the older one counts its own). */
export function desktopFor(r: EngineReturn): string {
  const settings = JSON.parse(r.desktop) as Record<string, unknown>;
  delete settings.bootAttempts;
  return JSON.stringify(settings, null, 2);
}

export type ReturnDeps = {
  engine: EngineRunner;
  appDir: string;
  hermesRoot: string;
  /** Where the restore keeps its safety backup of the current (newer) data. */
  safetyDir: string;
  appVersion: string;
  progress?: (step: string, fraction?: number) => void;
};

export type ReturnResult =
  | {
      ok: true;
      /** The restore's safety backup of the newer data ("" when there was nothing to keep). */
      safetyBackup: string;
      commit: () => Promise<void>;
      undo: () => Promise<{ ok: boolean; error?: string }>;
    }
  | { ok: false; error: string };

const UNPACKING = "Unpacking the backup from before the update…";
const PUTTING_BACK = "Putting your data from before the update back…";

/** desktop.json and its backup as they were before the return; null: the file wasn't there. */
type KeptSettings = { desktop: string | null; bak: string | null };

function readIfThere(file: string): string | null {
  return existsSync(file) ? readFileSync(file, "utf8") : null;
}

/**
 * The settings files a return swaps, and the copies it writes for them before any data moves: `.return` holds the
 * older version's text, `.newer` this version's. Once the data is swapped, putting either set in place is a rename,
 * which a full disk can't stop: no settings file is written after the restore has begun to move folders.
 */
function settingsFiles(desktopFile: string) {
  return [desktopFile, `${desktopFile}.bak`].map((file) => ({ file, older: `${file}.return`, newer: `${file}.newer` }));
}

function removeCopies(desktopFile: string, keptFile: string) {
  for (const f of settingsFiles(desktopFile)) for (const copy of [f.older, f.newer, `${f.older}.tmp`, `${f.newer}.tmp`]) rmSync(copy, { force: true });
  rmSync(keptFile, { force: true });
  rmSync(`${keptFile}.tmp`, { force: true });
}

/** Each settings file back as it was before the return: its `.newer` copy renamed back, or gone when the return created it. */
function putSettingsBack(desktopFile: string, kept: KeptSettings) {
  const [desktop, bak] = settingsFiles(desktopFile);
  for (const [f, text] of [
    [desktop, kept.desktop],
    [bak, kept.bak],
  ] as const) {
    if (text === null) rmSync(f.file, { force: true });
    else if (existsSync(f.newer)) renameSync(f.newer, f.file);
    else writeDurably(f.file, text); // a copy someone removed: only then is a byte written
  }
}

/** With Chief stopped: the pre-update data and the older version's settings go back in place. */
export async function applyEngineReturn(r: EngineReturn, deps: ReturnDeps): Promise<ReturnResult> {
  const stateDir = stateDirFor(deps.appDir);
  const desktopFile = path.join(deps.appDir, "desktop.json");
  const keptFile = path.join(deps.appDir, KEEP_DESKTOP);
  // An earlier attempt cut short: put that back first (`recover` rolls back a half-done swap, drops a staged one).
  const recovered = await deps.engine(["recover", "--state-dir", stateDir]);
  if (!recovered.ok) return { ok: false, error: recovered.error || "An earlier attempt to go back couldn't be undone." };
  // Applied but never finished (the app closed before Windows took the package): that data is the live data now.
  if (recovered.action === "awaiting-finish") await deps.engine(["finish", "--state-dir", stateDir]);
  removeCopies(desktopFile, keptFile); // an earlier attempt's, if it stopped before cleaning up
  deps.progress?.(UNPACKING);
  const staged = await deps.engine(
    ["stage", "--file", r.archive, "--parts", "setup", "--state-dir", stateDir, "--hermes-root", deps.hermesRoot, "--app-version", deps.appVersion],
    (fraction) => deps.progress?.(UNPACKING, fraction),
  );
  if (!staged.ok) {
    await deps.engine(["recover", "--state-dir", stateDir]).catch(() => undefined);
    return { ok: false, error: staged.error || "The backup from before the update couldn't be unpacked." };
  }
  // Every settings byte is written now, while nothing live has changed: a full disk here only discards the staged copy.
  let kept: KeptSettings;
  try {
    kept = { desktop: readIfThere(desktopFile), bak: readIfThere(`${desktopFile}.bak`) };
    writeDurably(keptFile, JSON.stringify(kept));
    const older = desktopFor(r);
    for (const [f, text] of settingsFiles(desktopFile).map((f, i) => [f, i === 0 ? kept.desktop : kept.bak] as const)) {
      writeDurably(f.older, older);
      if (text !== null) writeDurably(f.newer, text);
    }
  } catch (e) {
    removeCopies(desktopFile, keptFile);
    await deps.engine(["recover", "--state-dir", stateDir]).catch(() => undefined);
    return { ok: false, error: `The settings of ${r.from} couldn't be prepared (${e instanceof Error ? e.message : String(e)}); nothing was changed.` };
  }
  deps.progress?.(PUTTING_BACK);
  const applied = await deps.engine(["apply", "--state-dir", stateDir, "--safety-dir", deps.safetyDir, "--app-version", deps.appVersion, "--keep-local"], (fraction) =>
    deps.progress?.(PUTTING_BACK, fraction),
  );
  if (!applied.ok) {
    // `recover` finishes whatever apply's own rollback left: a swap it couldn't undo, the staged copy, the journal.
    await deps.engine(["recover", "--state-dir", stateDir]).catch(() => undefined);
    removeCopies(desktopFile, keptFile);
    return { ok: false, error: applied.error || "Your data from before the update couldn't be put back; nothing was changed." };
  }
  const safetyBackup = typeof applied.safety_backup === "string" ? applied.safety_backup : "";
  try {
    for (const f of settingsFiles(desktopFile)) renameSync(f.older, f.file);
  } catch (e) {
    const undone = await deps.engine(["rollback", "--state-dir", stateDir]);
    try {
      putSettingsBack(desktopFile, kept);
      removeCopies(desktopFile, keptFile);
    } catch {
      /* the store falls back to defaults or its backup; the data itself is back */
    }
    return { ok: false, error: `The settings of ${r.from} couldn't be put back (${e instanceof Error ? e.message : String(e)}).${undone.ok ? "" : " " + (undone.error || "")}` };
  }
  return {
    ok: true,
    safetyBackup,
    // Windows has the older package: the swapped-out (newer) folders go; the safety backup still holds them.
    commit: async () => {
      await deps.engine(["finish", "--state-dir", stateDir]).catch(() => undefined);
      removeCopies(desktopFile, keptFile);
    },
    undo: async () => {
      const undone = await deps.engine(["rollback", "--state-dir", stateDir]);
      try {
        putSettingsBack(desktopFile, JSON.parse(readFileSync(keptFile, "utf8")) as KeptSettings);
        removeCopies(desktopFile, keptFile);
      } catch (e) {
        return { ok: false, error: e instanceof Error ? e.message : String(e) };
      }
      return { ok: !!undone.ok, error: undone.error };
    },
  };
}
