import { createHash, createPublicKey, verify } from "node:crypto";
import { createReadStream, createWriteStream, existsSync, promises as fs, type WriteStream } from "node:fs";
import path from "node:path";
import type { Readable } from "node:stream";

import type { ActiveWork } from "./active-work";
import { SourceError, type ReleaseSource } from "./release-source";

/**
 * "Update available" (PLAN §8 "App update flow"; docs/PLAN-2026-10-07 §1). Nothing restarts without the owner's click.
 *
 * 1. Check: read the feed's release.json and verify its Ed25519 signature against the pinned key. A failed
 *    check says why; the app never claims "up to date" without a successful check.
 * 2. Prepare, while Chief keeps working: download to `updates\` with resume and verify the package's SHA-256
 *    against the signed manifest (a mismatch deletes the file); back up when the release brings a different Hermes;
 *    then have Windows stage the package (unpack it beside the installed one: the slow part of an install).
 * 3. Restart, on the owner's click: never mid-turn unless the owner says so. Chief stops, a small native window
 *    (ChiefUpdater.exe, outside the package) covers the close, Windows registers the staged package (seconds) and
 *    the window opens the new version. If the helper can't run, a hidden installer does the whole install instead.
 *
 * Releases come from a folder (local or network) or a GitHub repository that holds only releases: a public one,
 * read without a key (an optional read-only key is still sent, for a private one) (release-source.ts).
 */
export type Release = {
  format: "chief-release";
  format_version: number;
  version: string;
  published: string;
  notes: string;
  package: { file: string; bytes: number; sha256: string };
  hermes: { base_version: string; commit: string };
  data: { schema: number; min_reader: string };
  /** Which pinned key signed it (release-key.ts); older manifests have none and are checked against every key. */
  signing?: { key_id?: string };
  /**
   * The oldest version that may be installed or gone back to (`--floor` at release): a release that fixes a security
   * problem names itself, so no version with the problem is offered again. The highest floor of any verified release
   * this install has seen applies (`releaseFloor`).
   */
  floor?: string;
};

/**
 * A pinned release key. `through`: the last version it may sign (set when it's retired): a manifest for a later version
 * doesn't verify with it, whatever date it claims. `expires` (ISO date, older): manifests published after it don't
 * verify with this key; the date is the manifest's own, so `through` is what actually bounds a retired key.
 */
export type ReleaseKey = { id: string; publicKey: string; expires?: string; through?: string };
export type ReleaseKeys = string | ReleaseKey[];

export type UpdateState =
  | { status: "idle" }
  | { status: "checking" }
  | { status: "up-to-date"; checkedAt: number }
  | { status: "available"; checkedAt: number; release: Release }
  | { status: "downloading"; release: Release; done: number; total: number }
  /** Backing up (when the release brings a different Hermes) or staging the package; `pct` null while unknown.
   * `older`: going back to a version older than the running one (`current`): the backup keeps the current setup. */
  | { status: "preparing"; release: Release; step: "backup" | "stage"; pct: number | null; older?: boolean; current?: string }
  /** Ready to restart into; `staged`: Windows already unpacked it (the restart takes seconds, not a full install);
   * `older`: a version older than the running one, chosen from the history. */
  | { status: "ready"; release: Release; file: string; staged: boolean; older?: boolean }
  | { status: "busy"; release: Release; file: string; staged: boolean; reasons: string[]; older?: boolean }
  | { status: "restarting"; release: Release; step: string }
  | { status: "error"; error: string; release?: Release };

/** How the restart went: the helper's window took over, the hidden fallback installer started, or nothing did. */
export type HandOffResult = { ok: true; via: "helper" | "fallback" } | { ok: false; error: string };

export type UpdaterDeps = {
  /** Where releases come from: a folder or a GitHub releases repository (release-source.ts); null when none is set. */
  source: () => ReleaseSource | null;
  currentVersion: string;
  /** The data layout the data was last written in (desktop.json `dataSchema`): a release whose `data.schema` is older
   * can't read it, so it is never gone back to. */
  dataSchema?: () => number;
  /** Extra compatibility check for earlier packages. Never replaces the signed release floor or schema. */
  rollbackBlock?: (release: Release) => string;
  publicKey: ReleaseKeys;
  updatesDir: string;
  skipped: () => string[];
  freeBytes: (dir: string) => Promise<number>;
  activeWork: () => Promise<ActiveWork>;
  /** A backup before the release, when it needs one; `onProgress` gets 0..1. */
  backup: (release: Release, onProgress?: (fraction: number) => void) => Promise<{ ok: boolean; error?: string }>;
  /** Windows stages the package while the app runs (ChiefUpdater.exe stage); `onProgress` gets 0..100. */
  stage?: (file: string, release: Release, onProgress: (pct: number) => void) => Promise<{ ok: boolean; error?: string }>;
  stopChief: () => Promise<void>;
  /** Brings Chief back after `stopChief` when the restart fails, so a failed update never leaves it stopped. */
  startChief?: () => Promise<void>;
  /** Hands over to the helper's window (or the hidden fallback installer); on success the app is about to quit. */
  handOff: (file: string, release: Release, staged: boolean) => Promise<HandOffResult>;
  /**
   * Going back to a version on a different Hermes (engine-return.ts): with Chief stopped, put that version's data and
   * settings back before Windows gets the package. `undo` when Windows then refuses it; `commit` once it has it.
   */
  returnData?: (
    release: Release,
    /** Each step as it starts ("Unpacking the backup from before the update…"), and how far it is (0..1) when known. */
    progress?: (step: string, fraction?: number) => void,
  ) => Promise<{ ok: true; safetyBackup?: string; commit: () => Promise<void>; undo: () => Promise<{ ok: boolean; error?: string }> } | { ok: false; error: string } | null>;
  /**
   * The version an engine-return record (engine-return.ts `returnFor`) lets this install go back to, "" when none
   * matches. Its package is never pruned, and Go back offers it even when the package is gone (0.1.57 pruned 0.1.56's
   * when it downloaded the next update): it is then downloaded first.
   */
  returnVersion?: () => string;
  onState?: (state: UpdateState) => void;
  /** The verified release descriptions this install keeps (release-history.ts), for "Go back to X.Y.Z". */
  history?: () => Release[];
  now?: () => number;
  /** Each release description that verified (newer or not): the update history keeps it. */
  onVerified?: (bytes: Buffer, signature: string, release: Release) => void;
};

export function compareVersions(a: string, b: string): number {
  const pa = a.split(/[.+-]/).map((x) => Number.parseInt(x, 10) || 0);
  const pb = b.split(/[.+-]/).map((x) => Number.parseInt(x, 10) || 0);
  for (let i = 0; i < Math.max(pa.length, pb.length, 3); i++) {
    const d = (pa[i] || 0) - (pb[i] || 0);
    if (d) return Math.sign(d);
  }
  return 0;
}

function verifiesWith(bytes: Buffer, signatureB64: string, publicKeyB64: string): boolean {
  try {
    const key = createPublicKey({ key: Buffer.from(publicKeyB64, "base64"), format: "der", type: "spki" });
    return verify(null, bytes, key, Buffer.from(signatureB64.trim(), "base64"));
  } catch {
    return false;
  }
}

/**
 * Check a release description's signature against the pinned key(s), then its shape. With a key list, the
 * manifest's `signing.key_id` picks the key (an unknown id fails); a manifest without one is tried against every
 * key; a key whose `expires` is before the manifest's `published` date doesn't count.
 */
export function verifyRelease(bytes: Buffer, signatureB64: string, keys: ReleaseKeys): Release {
  const list: ReleaseKey[] = typeof keys === "string" ? [{ id: "", publicKey: keys }] : keys;
  let claimed: Partial<Release> = {};
  try {
    claimed = JSON.parse(bytes.toString("utf8")) as Partial<Release>;
  } catch {
    claimed = {};
  }
  const keyId = claimed.signing?.key_id;
  const published = Date.parse(String(claimed.published || ""));
  const claimedVersion = String(claimed.version || "");
  const usable = list
    .filter((k) => (keyId && typeof keys !== "string" ? k.id === keyId : true))
    .filter((k) => !k.expires || !(published > Date.parse(k.expires)))
    .filter((k) => !k.through || (/^\d+\.\d+\.\d+$/.test(claimedVersion) && compareVersions(claimedVersion, k.through) <= 0));
  if (!usable.some((k) => verifiesWith(bytes, signatureB64, k.publicKey))) {
    throw new UpdateError("This update couldn't be verified (its signature doesn't match). Nothing was downloaded.");
  }
  const release = JSON.parse(bytes.toString("utf8")) as Release;
  if (release.format !== "chief-release" || !/^\d+\.\d+\.\d+$/.test(release.version) || !/^[a-f0-9]{64}$/.test(release.package?.sha256 || "")) {
    throw new UpdateError("This update's description is malformed.");
  }
  if (path.basename(release.package.file) !== release.package.file) throw new UpdateError("This update's description is malformed.");
  return release;
}

export class UpdateError extends Error {}

/**
 * The oldest version this app may install or go back to: the highest `floor` any verified release names (a release
 * that fixes a security problem names itself, so no version with the problem is offered again). "" when none does.
 */
export function releaseFloor(history: readonly { floor?: string }[]): string {
  let floor = "";
  for (const r of history) {
    const f = typeof r.floor === "string" && /^\d+\.\d+\.\d+$/.test(r.floor) ? r.floor : "";
    if (f && (!floor || compareVersions(f, floor) > 0)) floor = f;
  }
  return floor;
}

export function belowFloor(version: string, floor: string): boolean {
  return !!floor && compareVersions(version, floor) < 0;
}

/** A release's package file name (packaging/release/release-tool.mjs names them so). */
export function packageName(version: string): string {
  return `ChiefCommandCenter-${version}.msix`;
}

/** Download progress reaches the page at most this often. */
export const PROGRESS_EVERY_MS = 250;

/**
 * An earlier version this PC can go back to: its verified description and its package, still on disk. `download`: the
 * package is gone but an engine-return record still goes back to it, so going back downloads it first (`file` is where
 * it will be).
 */
export type RollbackOption = { version: string; published: string; file: string; download?: boolean };

/** Which release a package download reads: the latest, one the owner chose (by tag, GitHub only), or an earlier one
 * going back needs (by tag when the source can, otherwise from the source as it is). */
type Fetch = "latest" | "chosen" | "earlier";
type Fetched = { ok: true; file: string } | { ok: false; error: string };

/** What the owner reads when the disk fills up during a download (the partial file is deleted). */
export const DISK_FULL = "The disk filled up during the download, so the partial download was deleted. Free some space and try again.";

/** What the owner reads when the disk is full at the restart: Windows was never handed the package. */
export const HANDOFF_DISK_FULL = "The disk is full, so the update couldn't be handed to Windows. Free some space and try again; this version is still installed.";

/** Resolves once the file stream has let go of its file (at once when it never opened one, or already has). */
function closed(stream: WriteStream | null): Promise<void> {
  if (!stream || stream.closed) return Promise.resolve();
  return new Promise((resolve) => {
    stream.once("close", () => resolve());
    stream.destroy();
  });
}

async function sha256(file: string): Promise<string> {
  const hash = createHash("sha256");
  for await (const chunk of createReadStream(file)) hash.update(chunk as Buffer);
  return hash.digest("hex");
}

export class Updater {
  state: UpdateState = { status: "idle" };

  constructor(private readonly deps: UpdaterDeps) {}

  private now(): number {
    return this.deps.now ? this.deps.now() : Date.now();
  }

  /**
   * Checking, preparing, installing a chosen version and going back take turns: each one sets the release in hand that a
   * restart acts on, and going back used to back up and stage beside a prepare under way.
   */
  private turn: Promise<unknown> = Promise.resolve();

  private exclusive<T>(run: () => Promise<T>): Promise<T> {
    const next = this.turn.then(run);
    this.turn = next.catch(() => undefined);
    return next;
  }

  /** A release that can't read the data any more: a later version wrote it in a newer layout. */
  private readsOlderData(release: Release): boolean {
    return (Number(release.data?.schema) || 0) < (this.deps.dataSchema?.() ?? 0);
  }

  private rollbackBlock(release: Release): string {
    if (compareVersions(release.version, this.deps.currentVersion) >= 0) return "";
    return this.deps.rollbackBlock?.(release) || "";
  }

  private olderDataError(version: string): UpdateState {
    return this.set({ status: "error", error: `Version ${version} can't read your data any more (a later version changed how it's saved), so the app can't go back to it.` });
  }

  /** The version an engine-return record goes back to ("" when none matches, or it can't be read). */
  private returnVersion(): string {
    try {
      return this.deps.returnVersion?.() || "";
    } catch {
      return "";
    }
  }

  /**
   * Earlier versions whose verified package is still in `updates\`, newest first (Settings → "Go back to X.Y.Z"); and
   * the version an engine-return record goes back to even when its package is gone (`download`).
   */
  async rollbackOptions(): Promise<RollbackOption[]> {
    const out: RollbackOption[] = [];
    const floor = releaseFloor(this.deps.history?.() ?? []);
    const back = this.returnVersion();
    for (const release of this.deps.history?.() ?? []) {
      if (compareVersions(release.version, this.deps.currentVersion) >= 0) continue;
      if (belowFloor(release.version, floor)) continue;
      if (this.readsOlderData(release) || this.rollbackBlock(release)) continue;
      const file = path.join(this.deps.updatesDir, release.package.file);
      let kept = false;
      try {
        kept = (await fs.stat(file)).size === release.package.bytes;
      } catch {
        kept = false;
      }
      if (kept) out.push({ version: release.version, published: release.published, file });
      else if (release.version === back) out.push({ version: release.version, published: release.published, file, download: true });
    }
    return out.sort((a, b) => compareVersions(b.version, a.version));
  }

  /**
   * Go back to an earlier version: its package is checked against its signed description again, then it installs
   * like an update (backup first, Chief stopped, Windows installs it and relaunches the app). Never to one that can't
   * read the data, and never beside a prepare: the restart that follows is for this version only. A version an
   * engine-return record goes back to whose package is gone (`download`) is downloaded first, from its own release,
   * and verified against the kept signed description like any update.
   */
  rollback(version: string, force = false): Promise<UpdateState> {
    return this.exclusive(async () => {
      const release = this.deps.history?.().find((r) => r.version === version);
      if (release && this.readsOlderData(release)) return this.olderDataError(version);
      const blocked = release && this.rollbackBlock(release);
      if (blocked) return this.set({ status: "error", error: blocked });
      const option = (await this.rollbackOptions()).find((o) => o.version === version);
      if (!option || !release) return this.set({ status: "error", error: `Version ${version} isn't kept on this PC any more, so the app can't go back to it.` });
      let file = option.file;
      if (option.download) {
        const fetched = await this.fetchPackage(release, "earlier");
        if (!fetched.ok) return this.set({ status: "error", error: `The package for ${version} isn't on this PC any more and has to be downloaded first. ${fetched.error}` });
        file = fetched.file;
      } else if ((await sha256(option.file)) !== release.package.sha256) {
        await fs.rm(option.file, { force: true });
        return this.set({ status: "error", error: `The kept package for ${version} doesn't match its description, so it was deleted.` });
      }
      const prepared = await this.backupAndStage(release, file);
      if (prepared.status !== "ready") return prepared;
      return this.restart(force, version);
    });
  }

  private source(): ReleaseSource | null {
    return this.deps.source();
  }

  private set(state: UpdateState): UpdateState {
    if ((state.status === "ready" || state.status === "busy") && compareVersions(state.release.version, this.deps.currentVersion) < 0) state = { ...state, older: true };
    // Going back: the card says the backup keeps this version's setup, not that the release brings a new Hermes.
    if (state.status === "preparing" && compareVersions(state.release.version, this.deps.currentVersion) < 0) state = { ...state, older: true, current: this.deps.currentVersion };
    this.state = state;
    this.deps.onState?.(state);
    return state;
  }

  /** A version the owner chose from the history (newer or older); the daily check keeps it rather than the latest. */
  private chosen = "";

  /**
   * Install one particular published version, newer or older than this one (Settings → History → Install). Its
   * description comes from the kept, verified history; its package from that version's release (or `updates\` when
   * it's still there), checked against the description; then it prepares and restarts like any update.
   */
  installVersion(version: string): Promise<UpdateState> {
    return this.exclusive(async () => {
      if (version === this.deps.currentVersion) return this.set({ status: "error", error: `Version ${version} is the one running.` });
      const release = this.deps.history?.().find((r) => r.version === version);
      if (!release) return this.set({ status: "error", error: `Version ${version} isn't known on this PC yet. Check for updates first, then try again.` });
      const floor = releaseFloor(this.deps.history?.() ?? []);
      if (belowFloor(version, floor)) return this.set({ status: "error", error: `Version ${version} can't be installed any more: a later release fixed a security problem in it. ${floor} is the oldest you can go back to.` });
      if (this.readsOlderData(release)) return this.olderDataError(version);
      const blocked = this.rollbackBlock(release);
      if (blocked) return this.set({ status: "error", error: blocked });
      this.chosen = version;
      this.set({ status: "available", checkedAt: this.now(), release });
      return this.runPrepare();
    });
  }

  check(): Promise<UpdateState> {
    return this.exclusive(() => this.runCheck());
  }

  private async runCheck(): Promise<UpdateState> {
    const inHandState = this.state;
    const inHand = ["downloading", "preparing", "ready", "busy", "restarting"].includes(inHandState.status) ? (inHandState as { release: Release }).release : null;
    if (inHandState.status === "restarting") return inHandState;
    // A version the owner chose stands until it's installed or they choose another.
    if (this.chosen && inHand?.version === this.chosen) return inHandState;
    const source = this.source();
    if (!source) return this.set({ status: "error", error: "Couldn't check for updates: no update source is set." });
    if (!inHand) this.set({ status: "checking" });
    let bytes: Buffer;
    let sig: string;
    try {
      await source.refresh();
      bytes = await source.read("release.json");
      sig = (await source.read("release.json.sig")).toString("utf8");
    } catch (e) {
      if (inHand) return this.state; // offline for a moment: what's in hand still stands
      const why = e instanceof SourceError ? e.message : `the release source (${source.label}) isn't reachable.`;
      return this.set({ status: "error", error: `Couldn't check for updates: ${why}` });
    }
    let release: Release;
    try {
      release = verifyRelease(bytes, sig, this.deps.publicKey);
    } catch (e) {
      return this.set({ status: "error", error: e instanceof Error ? e.message : "This update couldn't be verified." });
    }
    this.deps.onVerified?.(bytes, sig, release);
    const newer = compareVersions(release.version, this.deps.currentVersion) > 0;
    if (!newer || this.deps.skipped().includes(release.version)) return this.set({ status: "up-to-date", checkedAt: Date.now() });
    // A daily check (or "Check now") never knocks a release that is downloading, prepared or restarting back to
    // "available"; a newer release than the one in hand does replace it.
    if (inHand && inHand.version === release.version) return this.set(inHandState);
    return this.set({ status: "available", checkedAt: Date.now(), release });
  }

  /**
   * The helper's verdict on the last update, read at start: an update that didn't finish is shown as an error the
   * owner can retry from (with the release, when this install still has its description).
   */
  noteFailedUpdate(message: string, version: string): UpdateState {
    const release = this.deps.history?.().find((r) => r.version === version);
    return this.set({ status: "error", error: message, ...(release && compareVersions(version, this.deps.currentVersion) > 0 ? { release } : {}) });
  }

  private preparing: Promise<UpdateState> | null = null;

  /**
   * Download, back up when needed and stage, while Chief keeps working; ends "ready" to restart. One at a time: a
   * second call (the card, Settings, the automatic prepare after a check) joins the one running.
   */
  prepare(): Promise<UpdateState> {
    if (this.preparing) return this.preparing;
    this.preparing = this.exclusive(() => this.runPrepare()).finally(() => {
      this.preparing = null;
    });
    return this.preparing;
  }

  private async runPrepare(): Promise<UpdateState> {
    // Ready but not staged in this session means the backup already ran and only staging failed: try that again.
    if (this.state.status === "ready" && !this.state.staged) return this.stage(this.state.release, this.state.file);
    const downloaded = await this.download();
    if (downloaded.status !== "ready" || downloaded.staged) return downloaded;
    return this.backupAndStage(downloaded.release, downloaded.file);
  }

  /** The backup (when the release needs one), then staging; a failed backup stops here, with nothing changed. */
  private async backupAndStage(release: Release, file: string): Promise<UpdateState> {
    this.set({ status: "preparing", release, step: "backup", pct: null });
    let shown = -1;
    const backup = await this.deps.backup(release, (fraction) => {
      const pct = Math.floor(fraction * 100);
      if (pct !== shown) this.set({ status: "preparing", release, step: "backup", pct });
      shown = pct;
    });
    if (!backup.ok) return this.set({ status: "error", release, error: `The update wasn't prepared because the backup before it failed: ${(backup.error || "unknown error").replace(/\.+$/, "")}.` });
    return this.stage(release, file);
  }

  /**
   * Windows unpacks the package beside the installed one. A failure isn't fatal: the restart then installs the whole
   * package itself (longer, with its own progress), so it only costs time.
   */
  private async stage(release: Release, file: string): Promise<UpdateState> {
    if (!this.deps.stage) return this.set({ status: "ready", release, file, staged: false });
    this.set({ status: "preparing", release, step: "stage", pct: 0 });
    let shown = 0;
    let reported = 0;
    const staged = await this.deps
      .stage(file, release, (pct) => {
        const now = this.now();
        if (pct !== shown && (now - reported >= PROGRESS_EVERY_MS || pct >= 100)) {
          reported = now;
          shown = pct;
          this.set({ status: "preparing", release, step: "stage", pct });
        }
      })
      .catch((e: unknown) => ({ ok: false, error: e instanceof Error ? e.message : String(e) }));
    return this.set({ status: "ready", release, file, staged: staged.ok });
  }

  async download(): Promise<UpdateState> {
    if (this.state.status === "ready" || this.state.status === "busy") return this.state;
    if (this.state.status !== "available" && this.state.status !== "error") return this.state;
    const release = this.state.release;
    if (!release) return this.state;
    const fetched = await this.fetchPackage(release, this.chosen === release.version ? "chosen" : "latest");
    if (!fetched.ok) return this.set({ status: "error", release, error: fetched.error });
    return this.set({ status: "ready", release, file: fetched.file, staged: false });
  }

  /**
   * The release's package in `updates\`: resumed when part of it is there, checked against the signed size and SHA-256
   * (a mismatch deletes it). Progress goes out as "downloading"; the outcome is the caller's to set.
   */
  private async fetchPackage(release: Release, from: Fetch): Promise<Fetched> {
    const source = this.source();
    if (!source) return { ok: false, error: "Couldn't download the update: no update source is set." };
    const target = path.join(this.deps.updatesDir, release.package.file);
    const part = `${target}.part`;
    await fs.mkdir(this.deps.updatesDir, { recursive: true });
    if (existsSync(target) && (await sha256(target)) === release.package.sha256) return { ok: true, file: target };
    let have = 0;
    try {
      have = (await fs.stat(part)).size;
    } catch {
      have = 0;
    }
    if (have > release.package.bytes) {
      await fs.rm(part, { force: true });
      have = 0;
    }
    const need = release.package.bytes - have;
    if ((await this.deps.freeBytes(this.deps.updatesDir)) < need + 64 * 1024 * 1024) {
      return { ok: false, error: `Not enough free space to download the update: it needs about ${Math.ceil(need / 1e6)} MB.` };
    }
    this.set({ status: "downloading", release, done: have, total: release.package.bytes });
    let input: Readable | null = null;
    let output: WriteStream | null = null;
    try {
      // A GitHub source learns the release's files here: the latest, the version the owner chose, or the earlier one
      // going back needs (a folder source has no tags: its package is read from the folder as it is).
      if (from === "chosen") {
        if (!source.select) throw new SourceError("installing a chosen version needs a GitHub release source.");
        await source.select(release.version);
      } else if (from === "earlier" && source.select) await source.select(release.version);
      else await source.refresh();
      const body = await source.open(release.package.file, have);
      input = body;
      await new Promise<void>((resolve, reject) => {
        const to = createWriteStream(part, { flags: "a" });
        output = to;
        let done = have;
        let reported = 0;
        body.on("data", (chunk) => {
          done += (chunk as Buffer).length;
          if (done > release.package.bytes) body.destroy(new UpdateError("The update is larger than its description says."));
          // A few progress messages a second is plenty for the card (an 850 MB download is thousands of chunks).
          const now = this.now();
          if (now - reported >= PROGRESS_EVERY_MS || done >= release.package.bytes) {
            reported = now;
            this.set({ status: "downloading", release, done, total: release.package.bytes });
          }
        });
        body.on("error", reject);
        to.on("error", reject);
        to.on("finish", resolve);
        body.pipe(to);
      });
    } catch (e) {
      // Both ends closed before the partial file is touched: the source stops reading, the file is let go.
      (input as Readable | null)?.destroy();
      await closed(output);
      // A full disk: the partial download is deleted, not kept to resume; it holds the very space the owner has to free.
      const full = (e as NodeJS.ErrnoException).code === "ENOSPC";
      if (e instanceof UpdateError || full) await fs.rm(part, { force: true });
      if (full) return { ok: false, error: DISK_FULL };
      if (e instanceof SourceError) return { ok: false, error: `Couldn't download the update: ${e.message}` };
      return { ok: false, error: e instanceof UpdateError ? e.message : "The download stopped. Try again; it resumes where it stopped." };
    }
    if ((await fs.stat(part)).size !== release.package.bytes) {
      return { ok: false, error: "The download is incomplete. Try again; it resumes where it stopped." };
    }
    if ((await sha256(part)) !== release.package.sha256) {
      await fs.rm(part, { force: true });
      return { ok: false, error: "This update couldn't be verified (the download didn't match its checksum), so it was deleted." };
    }
    await fs.rename(part, target);
    await this.prune([release.package.file]);
    return { ok: true, file: target };
  }

  /**
   * Packages kept in `updates\`: the one being installed, the installed version's own (what "Go back" needs) and the
   * one an engine-return record goes back to (`returnVersion`). Older packages and abandoned partial downloads go;
   * files that aren't app packages are never touched.
   */
  async prune(keep: string[] = []): Promise<string[]> {
    const back = this.returnVersion();
    if (back) keep = [...keep, packageName(back)];
    const wanted = new Set([...keep, packageName(this.deps.currentVersion)]);
    const removed: string[] = [];
    let names: string[] = [];
    try {
      names = await fs.readdir(this.deps.updatesDir);
    } catch {
      return removed;
    }
    for (const name of names) {
      const base = name.replace(/\.part$/, "");
      if (!/^ChiefCommandCenter-\d+\.\d+\.\d+\.msix$/.test(base)) continue;
      if (wanted.has(base) && !name.endsWith(".part")) continue;
      if (name.endsWith(".part") && keep.includes(base)) continue; // a download that resumes
      await fs.rm(path.join(this.deps.updatesDir, name), { force: true }).catch(() => undefined);
      removed.push(name);
    }
    return removed;
  }

  private restarting: Promise<UpdateState> | null = null;
  /** The version the restart under way installs. */
  private restartingTo = "";

  /**
   * Restart into the prepared release. `force`: the owner chose "Restart now" although Chief is busy. One at a time:
   * a second click (or the card's "restart when Chief's done" retry, or the same card in Settings) joins the first
   * instead of handing Windows the package twice. `intended`: the version this restart is for (going back); when
   * another release is in hand, or restarting, it is refused and that one is left as it is.
   */
  restart(force = false, intended?: string): Promise<UpdateState> {
    if (this.restarting) return intended && intended !== this.restartingTo ? Promise.resolve(this.notInHand(intended)) : this.restarting;
    const state = this.state;
    const inHand = state.status === "ready" || state.status === "busy" ? state.release.version : "";
    if (intended && intended !== inHand) return Promise.resolve(this.notInHand(intended));
    this.restartingTo = inHand;
    this.restarting = this.runRestart(force).finally(() => {
      this.restarting = null;
    });
    return this.restarting;
  }

  /** Not set as the state: the release in hand stays offered. */
  private notInHand(version: string): UpdateState {
    return { status: "error", error: `${version} wasn't installed: another update got ready in the meantime. Try again.` };
  }

  private async runRestart(force: boolean): Promise<UpdateState> {
    const state = this.state;
    if (state.status !== "ready" && state.status !== "busy") return state;
    const { release, file, staged } = state;
    if (!force) {
      const work = await this.deps.activeWork();
      if (work.busy) return this.set({ status: "busy", release, file, staged, reasons: work.reasons });
    }
    // A prepared rollback can outlive the startup state in which it was requested.
    const blocked = this.rollbackBlock(release);
    if (blocked) return this.set({ status: "error", error: blocked });
    this.set({ status: "restarting", release, step: "Closing Chief…" });
    await this.deps.stopChief();
    // Only for going back: an older release whose data has to come back first (null: nothing to put back).
    let returned: Awaited<ReturnType<NonNullable<UpdaterDeps["returnData"]>>> = null;
    if (compareVersions(release.version, this.deps.currentVersion) < 0 && this.deps.returnData) {
      const shown = { step: "", pct: -1 };
      const progress = (step: string, fraction?: number) => {
        const pct = fraction === undefined ? -1 : Math.floor(Math.min(1, Math.max(0, fraction)) * 100);
        if (step === shown.step && pct === shown.pct) return;
        shown.step = step;
        shown.pct = pct;
        this.set({ status: "restarting", release, step: pct < 0 ? step : `${step} ${pct}%` });
      };
      progress("Putting your data from before the update back…");
      try {
        returned = await this.deps.returnData(release, progress);
      } catch (e) {
        returned = { ok: false, error: e instanceof Error ? e.message : String(e) };
      }
      if (returned && !returned.ok) {
        this.set({ status: "restarting", release, step: "Starting Chief again…" });
        await this.deps.startChief?.().catch(() => undefined);
        return this.set({ status: "error", release, error: `${release.version} wasn't installed: ${returned.error}` });
      }
    }
    let result: HandOffResult;
    try {
      const reason = returned ? "" : this.rollbackBlock(release);
      result = reason ? { ok: false, error: reason } : await this.deps.handOff(file, release, staged);
    } catch (e) {
      // A full disk (the helper's job file, its copy out of the package): a plain sentence, not the system's message.
      result = { ok: false, error: (e as NodeJS.ErrnoException)?.code === "ENOSPC" ? HANDOFF_DISK_FULL : e instanceof Error ? e.message : String(e) };
    }
    if (!result.ok) {
      if (returned?.ok) {
        const undone = await returned.undo().catch((e: unknown) => ({ ok: false, error: e instanceof Error ? e.message : String(e) }));
        const safety = returned.safetyBackup ? ` (${path.basename(returned.safetyBackup)}, in the backups folder)` : "";
        if (!undone.ok) {
          // Never start Chief on a folder only partly put back: the next start of the app finishes it (engine-return.ts).
          return this.set({ status: "error", release, error: `${result.error || "Windows couldn't install the update."} Your newer data is in the safety backup${safety}; putting it back isn't finished (${undone.error || "unknown error"}). Restart Chief Command Center to finish it.` });
        }
      }
      this.set({ status: "restarting", release, step: "Starting Chief again…" });
      await this.deps.startChief?.().catch(() => undefined);
      return this.set({ status: "error", release, error: result.error || "Windows couldn't install the update. The current version is still installed." });
    }
    if (returned?.ok) await returned.commit().catch(() => undefined);
    return this.set({ status: "restarting", release, step: result.via === "helper" ? "Updating…" : "Installing… it reopens by itself in about a minute." });
  }
}
