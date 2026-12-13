import { closeSync, copyFileSync, fsyncSync, lstatSync, mkdirSync, openSync, readFileSync, renameSync, writeSync } from "node:fs";
import path from "node:path";

/**
 * The shell's own settings: `app\desktop.json` (separate from the dashboard's settings.json, so the two
 * processes never write the same file).
 *
 * A damaged file used to reset the app silently, and the next save wrote the defaults over it (an adopted install lost
 * its Hermes root). Each save now goes through a temporary file that reaches the disk before it replaces the real one,
 * the previous file stays as `desktop.json.bak`, a file that can't be read is read from that backup, and a file that
 * can't be read either way is never saved over.
 */
export type DesktopSettings = {
  /** Persistent provenance for public installs and the separate protected 0.1.51 handoff. */
  setup53?: "protected" | "standard";
  /** An adopted Hermes root (the migration); empty = the app's own `hermes\` folder. */
  hermesRoot: string;
  /** An adopted install shares its gateway lock with its other launchers; a new install has its own. */
  sharedGatewayLock: boolean;
  /** Pass the user's PATH to Hermes (adopted installs whose skills rely on it). */
  inheritUserPath: boolean;
  /** An existing Hermes install the app took over (packaging/migrate/adopt.py): the owner's own skills, routines,
   * toolkit and Fleet Health jobs are kept, and the app adds none of its own alongside them. */
  adopted: boolean;
  /** Fleet Health's report folder and ledger, when the install already has them; empty = the app's own. */
  learningDir: string;
  learningTool: string;
  /** Run `learningTool` instead of the app's ledger. Off: an adopted install keeps its report folder and history,
   * but its ledger job runs the app's ledger, so ledger fixes arrive with updates (the bridge switches the job). */
  ownLedger: boolean;
  /** Where the app's own backups go (the pre-update one included); empty = beside the app's data. */
  backupDir: string;
  ports: { ui: number; bridge: number };
  /** Extra settings for the dashboard server (optional connectors), e.g. CHIEF_OPS_URL. Never secrets. */
  webEnv: Record<string, string>;
  closeNoticeShown: boolean;
  startAtLogin: boolean;
  /** Where updates come from, when the owner chose a source (a GitHub releases repository or a folder on this PC).
   * Empty = the source this build ships with, the public releases repository (release-source.ts effectiveFeed). */
  updateFeed: string;
  skippedVersions: string[];
  /** Download, back up and stage a new release in the background as soon as a check finds it (the restart stays the owner's click). */
  prepareUpdates: boolean;
  /** Early updates: also take releases published as prereleases (the owner's soak before testers get them). */
  earlyUpdates: boolean;
  /** The app version that last opened this data, and the data schema it wrote. */
  lastVersion: string;
  dataSchema: number;
  /** The Hermes build (payload commit) that last opened this data: an update that keeps it can't migrate anything. */
  lastHermes: string;
  /** What the last successful provisioning depended on (runtime.ts provisionKey); unchanged, a start skips it. */
  provisionKey: string;
  /** Starts of this version that haven't reached the dashboard yet, and the last version that did (a healthy start). */
  bootAttempts: { version: string; count: number } | null;
  healthyVersion: string;
  /** Phone access while it's on: Serve's port, the dashboard port it points at, and this PC's Tailscale name (the
   * only Host the dashboard accepts phone requests for). */
  phoneServe: { port: number; uiPort: number; host?: string } | null;
  /** The app's look's mode (the dashboard says it, app_look.py): the window's background and title-bar symbols at the next start. */
  themeMode: "dark" | "light" | "system";
  /** The assistant's name the dashboard last said (guards.ts validAssistantName), for notifications, the tray and
   * dialogs at the next start too; empty = "Chief". */
  assistantName: string;
};

export const DEFAULTS: DesktopSettings = {
  hermesRoot: "",
  sharedGatewayLock: false,
  inheritUserPath: false,
  adopted: false,
  learningDir: "",
  learningTool: "",
  ownLedger: false,
  backupDir: "",
  ports: { ui: 3000, bridge: 7790 },
  webEnv: {},
  closeNoticeShown: false,
  startAtLogin: true,
  updateFeed: "",
  skippedVersions: [],
  prepareUpdates: true,
  earlyUpdates: false,
  themeMode: "dark",
  assistantName: "",
  lastVersion: "",
  dataSchema: 0,
  lastHermes: "",
  provisionKey: "",
  bootAttempts: null,
  healthyVersion: "",
  phoneServe: null,
};

function parse(text: string): Partial<DesktopSettings> {
  const value: unknown = JSON.parse(text);
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("not a settings object");
  return value as Partial<DesktopSettings>;
}

/** `text` into a temporary file that is on the disk before it replaces `file`: a crash or a power cut leaves the old file or the new one, never half of one. */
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

// Installation ownership is fixed before the first boot attempt. The version and
// provisioning key alone change during an ordinary retry and cannot identify its origin.
export type Setup53 = "standard" | "protected" | "blocked";
export const CHECKED_RELEASE = "0.1.56";
const checkedPredecessors = ["0.1.53", "0.1.54", "0.1.55"];

function matchesKey(key: unknown, version: string) {
  return typeof key === "string" && key.startsWith(version + ":") && /^[0-9a-f]{1,8}$/.test(key.slice(version.length + 1));
}

function hasDuplicateKeys(source: string, parsed: unknown) {
  // JSON.parse accepts repeated keys. Count actual member separators, excluding strings.
  const members = (text: string) => text.replace(/"(?:\\.|[^"\\])*"/g, "").split(":").length;
  return members(source) !== members(JSON.stringify(parsed));
}

function setup53(appDir: string, text: string | null, raw: Partial<DesktopSettings> | null): Setup53 {
  const present = (name: string) => {
    try {
      lstatSync(path.join(appDir, name));
      return true;
    } catch (err) {
      if ((err as NodeJS.ErrnoException).code === "ENOENT") return false;
      throw err;
    }
  };
  try {
    if (present("desktop.json.tmp")) return "blocked";
    if (!raw || text === null) {
      const prior = ["desktop.json", "desktop.json.bak", "settings.json", "secrets", "update-history.json",
        "adopt-token.txt", "phone-devices.json", "../hermes/profiles/chief"];
      return prior.some(present) ? "blocked" : "standard";
    }
    const metadata = lstatSync(path.join(appDir, "desktop.json"));
    if (!metadata.isFile() || metadata.nlink !== 1 || hasDuplicateKeys(text, raw)) return "blocked";
    if (typeof raw.adopted !== "boolean" || typeof raw.sharedGatewayLock !== "boolean" ||
        typeof raw.hermesRoot !== "string" || raw.adopted !== raw.sharedGatewayLock ||
        raw.adopted !== !!raw.hermesRoot || (raw.ownLedger !== undefined && typeof raw.ownLedger !== "boolean") ||
        (raw.adopted && (!path.win32.isAbsolute(raw.hermesRoot) || raw.hermesRoot.split(/[\\/]/).includes(".."))) ||
        !raw.ports || ![raw.ports.ui, raw.ports.bridge].every(p => Number.isInteger(p) && p > 0 && p < 65536) ||
        raw.ports.ui === raw.ports.bridge) return "blocked";

    const origin = raw.setup53;
    if (origin !== undefined && origin !== "standard" && origin !== "protected") return "blocked";
    const version = raw.lastVersion;
    const released = (v: unknown) => typeof v === "string" && /^0\.1\.(?:[1-9]|[1-4]\d|50)$/.test(v);
    const previous = (v: unknown) => released(v) || (typeof v === "string" && checkedPredecessors.includes(v) && origin === "standard");
    const retry = origin === "standard" && raw.bootAttempts?.version === CHECKED_RELEASE &&
      Number.isSafeInteger(raw.bootAttempts.count) && raw.bootAttempts.count > 0;
    const matchingKey = (v: string) => matchesKey(raw.provisionKey, v);

    // Never silently turn the guarded upgrade into a regular adoption on a later launch.
    let from51 = false;
    if (present("update-history.json")) {
      const history = readFileSync(path.join(appDir, "update-history.json"), "utf8");
      const parsed = JSON.parse(history);
      if (hasDuplicateKeys(history, parsed) || !Array.isArray(parsed?.installs)) return "blocked";
      // A later install can move the protected .51 to .53 handoff out of the last record.
      from51 = parsed.installs.some((entry: unknown) => {
        const row = entry as { version?: string; from?: string };
        return row?.version === "0.1.51" || row?.from === "0.1.51";
      });
    }
    if (origin === "protected" || from51) {
      return origin === "protected" && (version === "0.1.54" || version === "0.1.55" || version === CHECKED_RELEASE) &&
        raw.adopted && raw.ownLedger === false && raw.healthyVersion === version &&
        raw.dataSchema === 1 && typeof raw.lastHermes === "string" && !!raw.lastHermes && matchingKey(version) ? "protected" : "blocked";
    }

    // A fresh migration from packaging/migrate/adopt.py hands over an existing token.
    if (version === undefined || version === "") {
      const adopting = raw.adopted && present("adopt-token.txt") && origin === undefined;
      return (adopting || retry) && !raw.dataSchema && !raw.healthyVersion && !raw.lastHermes &&
        (!raw.provisionKey || (retry && matchingKey(CHECKED_RELEASE))) ? "standard" : "blocked";
    }
    if (raw.dataSchema !== 1 || !raw.lastHermes || typeof raw.lastHermes !== "string") return "blocked";
    if (typeof version === "string" && previous(version) && raw.healthyVersion === version &&
        (matchingKey(version) || (retry && matchingKey(CHECKED_RELEASE)))) return "standard";
    if (version === CHECKED_RELEASE && origin === "standard" && matchingKey(version) &&
        (raw.healthyVersion === version || (retry && (!raw.healthyVersion || previous(raw.healthyVersion))))) return "standard";
    return "blocked";
  } catch {
    return "blocked";
  }
}

export class Store {
  private file: string;
  value: DesktopSettings;
  /** "restored": desktop.json couldn't be read and its backup was used; "unreadable": neither could be, so the app runs
   * on defaults and never saves over the file (it may still be fixed by hand). */
  readonly problem: "" | "restored" | "unreadable" = "";
  /** The file on disk is one this store read or wrote, so it may become the backup. */
  private sound = false;

  readonly startup53: Setup53;

  constructor(appDir: string, release53 = false) {
    this.file = path.join(appDir, "desktop.json");
    let text: string | null = null;
    let failed = false;
    try {
      text = readFileSync(this.file, "utf8");
    } catch (e) {
      failed = (e as NodeJS.ErrnoException).code !== "ENOENT"; // there, but locked or out of reach
    }
    let raw: Partial<DesktopSettings> | null = null;
    if (text?.trim()) {
      try {
        raw = parse(text);
        this.sound = true;
      } catch {
        failed = true;
      }
    }
    if (!raw && (failed || text !== null)) {
      // Damaged, out of reach or empty: the last good file, when there is one.
      try {
        raw = parse(readFileSync(`${this.file}.bak`, "utf8"));
        this.problem = "restored";
      } catch {
        // An empty file held nothing to keep (a first run, then); anything else may still be fixed by hand.
        if (failed) this.problem = "unreadable";
      }
    }
    this.startup53 = !release53 ? "standard" : this.problem || failed ? "blocked" : setup53(appDir, text, raw);
    raw ??= {};
    this.value = { ...DEFAULTS, ...raw, ports: { ...DEFAULTS.ports, ...(raw.ports || {}) }, webEnv: { ...(raw.webEnv || {}) } };
  }

  /** Keep the previous same-engine install readable until the new dashboard actually opens.
   * A different engine still needs its original early migration checkpoint and backup. */
  deferInstall(version: string, engine: string): boolean {
    if (this.startup53 === "protected") return true;
    const s = this.value;
    return this.startup53 === "standard" && version === CHECKED_RELEASE && checkedPredecessors.includes(s.lastVersion) &&
      s.lastVersion === s.healthyVersion && matchesKey(s.provisionKey, s.lastVersion) &&
      !!engine && s.lastHermes === engine && s.setup53 === "standard";
  }

  /** Save the version, engine, provision key and healthy marker together. The install-history
   * append is idempotent if power was lost between it and the atomic desktop.json replacement. */
  completeInstall(bootAttempts: NonNullable<DesktopSettings["bootAttempts"]>, engine: string, key: string, record: () => void) {
    const version = bootAttempts.version;
    if (version !== CHECKED_RELEASE || bootAttempts.count !== 0 || !engine || !matchesKey(key, version) ||
        !this.deferInstall(version, engine)) throw new Error("The previous installation checkpoint no longer matches.");
    record();
    this.save({ bootAttempts, lastVersion: version, healthyVersion: version, lastHermes: engine, dataSchema: 1,
      provisionKey: key, setup53: this.startup53 === "protected" ? "protected" : "standard" });
  }

  /** A compatible database alone doesn't mean the previous desktop can open this setup. */
  /** `pairedReturn`: this install kept the backup from before its Hermes migration and `version`'s settings (engine-return.ts). */
  rollbackBlock(version: string, sameEngine: boolean, pairedReturn = false): string {
    if (this.startup53 !== "standard") {
      return "This protected setup needs paired recovery. Restore the signed previous app with its matching bridge manifest and desktop version settings. Keep newer conversations and device data.";
    }
    if (version === "0.1.51" || version === "0.1.52") return "This build wasn't released for standard installations.";
    const s = this.value;
    // Provisioning can open and migrate the database before recordStart persists its new version.
    if (!sameEngine && pairedReturn) return "";
    if (!sameEngine) {
      return "This release uses a different Hermes database version. Keep newer conversations separately and recover it with its matching pre-update backup.";
    }
    if (checkedPredecessors.includes(version)) {
      // These desktops refuse a later version stamp or provision key even on the same engine.
      const known = checkedPredecessors.indexOf(s.lastVersion);
      const canRead = known >= 0 ? known <= checkedPredecessors.indexOf(version) && s.setup53 === "standard"
        : /^0\.1\.(?:[1-9]|[1-4]\d|50)$/.test(s.lastVersion);
      if (s.lastVersion !== s.healthyVersion || !canRead || !matchesKey(s.provisionKey, s.lastVersion)) {
        return version + " cannot open the current desktop settings. Use a compatible release or recover the previous app with its matching pre-update settings.";
      }
    }
    return "";
  }

  save(change: Partial<DesktopSettings>): DesktopSettings {
    this.value = { ...this.value, ...change };
    if (this.problem === "unreadable") return this.value;
    mkdirSync(path.dirname(this.file), { recursive: true });
    if (this.sound) {
      try {
        copyFileSync(this.file, `${this.file}.bak`);
      } catch {
        /* no backup this time; the save still goes ahead */
      }
    }
    writeDurably(this.file, JSON.stringify(this.value, null, 2));
    this.sound = true;
    return this.value;
  }
}
