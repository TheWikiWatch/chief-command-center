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

function writeDurably(file: string, text: string) {
  const tmp = `${file}.tmp`;
  const fd = openSync(tmp, "w");
  try {
    writeSync(fd, text);
    fsyncSync(fd);
  } finally {
    closeSync(fd);
  }
  renameSync(tmp, file);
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

/** Each settings file back as it was before the return: its old text, or gone when the return created it. */
function putSettingsBack(desktopFile: string, kept: KeptSettings) {
  for (const [file, text] of [
    [desktopFile, kept.desktop],
    [`${desktopFile}.bak`, kept.bak],
  ] as const) {
    if (text === null) rmSync(file, { force: true });
    else writeDurably(file, text);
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
  deps.progress?.(UNPACKING);
  const staged = await deps.engine(
    ["stage", "--file", r.archive, "--parts", "setup", "--state-dir", stateDir, "--hermes-root", deps.hermesRoot, "--app-version", deps.appVersion],
    (fraction) => deps.progress?.(UNPACKING, fraction),
  );
  if (!staged.ok) {
    await deps.engine(["recover", "--state-dir", stateDir]).catch(() => undefined);
    return { ok: false, error: staged.error || "The backup from before the update couldn't be unpacked." };
  }
  deps.progress?.(PUTTING_BACK);
  const applied = await deps.engine(["apply", "--state-dir", stateDir, "--safety-dir", deps.safetyDir, "--app-version", deps.appVersion, "--keep-local"], (fraction) =>
    deps.progress?.(PUTTING_BACK, fraction),
  );
  if (!applied.ok) {
    await deps.engine(["rollback", "--state-dir", stateDir]).catch(() => undefined);
    return { ok: false, error: applied.error || "Your data from before the update couldn't be put back; nothing was changed." };
  }
  const safetyBackup = typeof applied.safety_backup === "string" ? applied.safety_backup : "";
  let kept: KeptSettings | null = null;
  try {
    kept = { desktop: readIfThere(desktopFile), bak: readIfThere(`${desktopFile}.bak`) };
    writeDurably(keptFile, JSON.stringify(kept));
    const older = desktopFor(r);
    writeDurably(desktopFile, older);
    writeDurably(`${desktopFile}.bak`, older);
  } catch (e) {
    const undone = await deps.engine(["rollback", "--state-dir", stateDir]);
    try {
      if (kept) putSettingsBack(desktopFile, kept);
      rmSync(keptFile, { force: true });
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
      rmSync(keptFile, { force: true });
    },
    undo: async () => {
      const undone = await deps.engine(["rollback", "--state-dir", stateDir]);
      try {
        putSettingsBack(desktopFile, JSON.parse(readFileSync(keptFile, "utf8")) as KeptSettings);
        rmSync(keptFile, { force: true });
      } catch (e) {
        return { ok: false, error: e instanceof Error ? e.message : String(e) };
      }
      return { ok: !!undone.ok, error: undone.error };
    },
  };
}
