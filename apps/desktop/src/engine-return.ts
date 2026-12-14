import { closeSync, existsSync, fsyncSync, openSync, readdirSync, readFileSync, renameSync, rmSync, writeSync } from "node:fs";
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
/** KEEP_DESKTOP renamed once an undo has begun: while the journal is there, the next start finishes the undo. */
const UNDOING = "desktop.json.undoing";
/** The engine's journal (backup/chief_backup/restore.py JOURNAL, ROLLBACK_READY). */
const JOURNAL = "restore-journal.json";
const ROLLBACK_READY = "restore-journal.rollback.json";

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

/**
 * desktop.json and its backup as they were before the return (null: the file wasn't there), the version that began
 * the return (`by`), the one it goes back to (`to`) and the older settings it puts in place (`older`).
 */
type KeptSettings = { desktop: string | null; bak: string | null; by?: string; to?: string; older?: string };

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
  const dir = path.dirname(desktopFile);
  rmSync(path.join(dir, UNDOING), { force: true });
  // What an undo at the start set aside (it never deletes): the settings files the return had put in place.
  for (const name of existsSync(dir) ? readdirSync(dir) : []) if (/^desktop\.json(\.bak)?\.undone-\d{8}-\d{6}$/.test(name)) rmSync(path.join(dir, name), { force: true });
}

/**
 * Undo a return whose data was put in place: the settings first (the marker, then renames), then the data. Cut short
 * anywhere, the journal is still there with the marker beside it, and the next start finishes it
 * (`settleReturnAtStart`); the settings never end up the older version's over this version's data.
 */
async function undoReturn(deps: ReturnDeps, stateDir: string, desktopFile: string, keptFile: string): Promise<{ ok: boolean; error?: string }> {
  const undoing = path.join(deps.appDir, UNDOING);
  try {
    if (existsSync(keptFile)) renameSync(keptFile, undoing);
    putSettingsBack(desktopFile, JSON.parse(readFileSync(undoing, "utf8")) as KeptSettings);
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : String(e) };
  }
  const undone = await deps.engine(["rollback", "--state-dir", stateDir]).catch((e: unknown) => ({ ok: false, error: e instanceof Error ? e.message : String(e) }));
  if (!undone.ok) return { ok: false, error: String(undone.error || "") }; // the journal and the marker stay: the next start goes on
  removeCopies(desktopFile, keptFile);
  return { ok: true };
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
    const older = desktopFor(r);
    kept = { desktop: readIfThere(desktopFile), bak: readIfThere(`${desktopFile}.bak`), by: deps.appVersion, to: r.from, older };
    writeDurably(keptFile, JSON.stringify(kept));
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
    const undone = await undoReturn(deps, stateDir, desktopFile, keptFile);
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
    undo: () => undoReturn(deps, stateDir, desktopFile, keptFile),
  };
}

// ---------------------------------------------------------------- at the next start

/** What the next start of the version that began a return does about it (main.ts, before the settings are read). */
export type ReturnAtStart =
  | { action: "none" }
  /** The settings are back already; boot puts the data back (`finishReturnAtStart`) before anything else runs. */
  | { action: "undo"; to: string; root: string }
  /** Nothing may start, and nothing was changed: the plain error, with Try again. */
  | { action: "blocked"; error: string; reason: string };

export const RETURN_DAMAGED =
  "Going back to an earlier version didn't finish, and what it wrote down doesn't match what is on this PC, so Chief changed nothing and hasn't started. Try again; if this stays, contact support with the app's log.";
export const RETURN_HELD =
  "Going back to an earlier version didn't finish, and your data couldn't all be put back yet: a file in it is still open in another program. Nothing was deleted. Close other programs (or restart the PC), then press Try again.";
export const returnUndone = (to: string) => `Going back to ${to} didn't finish, so Chief put your data back as it was.`;

function samePath(a: unknown, b: string): boolean {
  if (typeof a !== "string" || !a || !b) return false;
  const norm = (p: string) => (process.platform === "win32" ? path.resolve(p).toLowerCase() : path.resolve(p));
  return norm(a) === norm(b);
}

function under(a: unknown, root: string): boolean {
  if (typeof a !== "string") return false;
  const rel = path.relative(path.resolve(root), path.resolve(a));
  return rel === "" || (!!rel && !rel.startsWith("..") && !path.isAbsolute(rel));
}

/**
 * Why an unfinished engine-return journal can't be undone safely at the start ("" when it can): it must be this
 * version's, for this Hermes root, with folder names a swap makes and data where it says. The engine checks the same
 * before it moves anything (restore.py `_check_unfinished`).
 */
export function journalProblem(journal: Record<string, unknown>, stateDir: string, version: string, root: string): string {
  if (journal.app_version !== version) return `journal from version ${String(journal.app_version ?? "unknown")}`;
  const targets = journal.targets as Record<string, unknown> | undefined;
  if (!targets || typeof targets !== "object" || Object.keys(targets).join() !== "hermes" || !samePath(targets.hermes, root)) return "targets";
  if (!samePath(journal.live_root, root)) return "live root";
  const name = path.basename(root);
  const parent = path.dirname(root);
  const staged = journal.staged as Record<string, unknown> | undefined;
  if (!staged || typeof staged !== "object" || Object.keys(staged).some((k) => k !== "hermes") || Object.values(staged).some((v) => !samePath(v, path.join(parent, `.${name}.chief-restore`)))) return "staged";
  const steps = journal.steps;
  if (!Array.isArray(steps) || steps.length > 1) return "steps";
  if (journal.state === "applied" && !existsSync(path.join(stateDir, ROLLBACK_READY))) return "rollback journal";
  for (const step of steps as Record<string, unknown>[]) {
    if (!step || typeof step !== "object" || step.key !== "hermes" || !samePath(step.target, root) || step.had_old !== true) return "step";
    const previous = typeof step.previous === "string" ? step.previous : "";
    const stamp = new RegExp(`^${name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\.before-restore-(\\d{8}-\\d{6})$`, "i").exec(path.basename(previous));
    if (!stamp || !samePath(path.dirname(previous), parent) || !samePath(step.aside, path.join(parent, `${name}.rolled-back-${stamp[1]}`))) return "step folders";
    const carried = step.carried ?? [];
    if (!Array.isArray(carried) || !carried.every((c) => Array.isArray(c) && c.length === 2 && under(c[0], previous) && under(c[1], root))) return "carried";
    const [target, old, aside] = [existsSync(root), existsSync(previous), existsSync(step.aside as string)];
    if (!target && !old) return "the data isn't where the journal says";
    if (target && old && aside) return "folders in all three places";
  }
  return "";
}

/**
 * At start-up, before the settings are read: an engine return this version began and never finished (the app closed,
 * or the PC lost power, part-way) is undone. With no journal this is one existence check and nothing else; a journal
 * that is staged, rolled back or finished is left alone. For one that is unfinished (swapping, rolling back, or
 * applied with the older version never having run on it), the settings go back here, by renames only (what the return
 * had put in place is set aside as `<file>.undone-<time>`, never overwritten), and boot puts the data back
 * (`finishReturnAtStart`). Anything that doesn't fit exactly is "blocked": nothing is changed and nothing starts.
 */
export function settleReturnAtStart(appDir: string, version: string, hermesRoot: () => string, now = new Date()): ReturnAtStart {
  const stateDir = stateDirFor(appDir);
  const journalFile = path.join(stateDir, JOURNAL);
  if (!existsSync(journalFile)) return { action: "none" };
  const blocked = (reason: string): ReturnAtStart => ({ action: "blocked", error: RETURN_DAMAGED, reason });
  let journal: Record<string, unknown>;
  try {
    journal = JSON.parse(readFileSync(journalFile, "utf8")) as Record<string, unknown>;
    if (!journal || typeof journal !== "object" || Array.isArray(journal)) return blocked("journal not an object");
  } catch {
    return blocked("journal unreadable");
  }
  if (journal.state === "staged" || journal.state === "rolled-back") return { action: "none" };
  if (!["swapping", "rolling-back", "applied"].includes(journal.state as string)) return blocked(`journal state ${String(journal.state)}`);
  const root = hermesRoot();
  const problem = journalProblem(journal, stateDir, version, root);
  if (problem) return blocked(problem);

  const desktopFile = path.join(appDir, "desktop.json");
  const keptFile = path.join(appDir, KEEP_DESKTOP);
  const undoing = path.join(appDir, UNDOING);
  const marker = existsSync(undoing) ? undoing : existsSync(keptFile) ? keptFile : "";
  let kept: KeptSettings | null = null;
  try {
    kept = marker ? (JSON.parse(readFileSync(marker, "utf8")) as KeptSettings) : null;
  } catch {
    kept = null;
  }
  const text = (v: unknown) => v === null || typeof v === "string";
  if (!kept || kept.by !== version || typeof kept.older !== "string" || typeof kept.to !== "string" || !text(kept.desktop) || !text(kept.bak)) return blocked("settings record");
  const files = settingsFiles(desktopFile);
  // Applied, its settings in place and never changed since: Windows may have had the package, but the older version
  // hasn't run (its first start saves the settings). Changed: it has run on that data, which is its now; left alone.
  if (journal.state === "applied" && marker !== undoing && !files.some((f) => existsSync(f.older)) && readIfThere(desktopFile) !== kept.older) return { action: "none" };

  try {
    if (marker === keptFile) renameSync(keptFile, undoing);
    const stamp = now.toISOString().replace(/[-:]/g, "").replace("T", "-").slice(0, 15);
    for (const [f, before] of [
      [files[0], kept.desktop],
      [files[1], kept.bak],
    ] as const) {
      if (existsSync(f.newer)) {
        if (existsSync(f.file)) renameSync(f.file, `${f.file}.undone-${stamp}`);
        renameSync(f.newer, f.file);
      } else if (before === null && existsSync(f.file)) renameSync(f.file, `${f.file}.undone-${stamp}`);
    }
  } catch (e) {
    return { action: "blocked", error: RETURN_HELD, reason: e instanceof Error ? e.message : String(e) };
  }
  return { action: "undo", to: kept.to, root };
}

/**
 * In boot, before anything touches the Hermes root: the data of an unfinished return goes back (the engine's `undo`:
 * renames only, nothing deleted). Null when there is nothing to do; an error leaves Chief stopped, with Try again.
 */
export async function finishReturnAtStart(
  appDir: string,
  decision: ReturnAtStart,
  version: string,
  hermesRoot: string,
  engine: EngineRunner,
): Promise<{ ok: boolean; note?: string; error?: string } | null> {
  if (decision.action === "none") return null;
  if (decision.action === "blocked") return { ok: false, error: decision.error };
  if (!samePath(hermesRoot, decision.root)) return { ok: false, error: RETURN_DAMAGED };
  const done = await engine(["undo", "--state-dir", stateDirFor(appDir), "--hermes-root", hermesRoot, "--app-version", version]);
  if (!done.ok) return { ok: false, error: done.code === "damaged" ? RETURN_DAMAGED : RETURN_HELD };
  return { ok: true, note: returnUndone(decision.to) };
}
