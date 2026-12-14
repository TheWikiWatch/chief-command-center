/**
 * What the desktop app's preload exposes to the page (Phase 7). In a plain browser none of it exists, and
 * every caller has a browser fallback.
 */
export type Release = {
  version: string;
  published: string;
  notes: string;
  package: { file: string; bytes: number; sha256: string };
  hermes: { base_version: string; commit: string };
};

export type UpdateState =
  | { status: "idle" }
  | { status: "checking" }
  | { status: "up-to-date"; checkedAt: number }
  | { status: "available"; checkedAt: number; release: Release }
  | { status: "downloading"; release: Release; done: number; total: number }
  /** Backing up (when the release brings a different Hermes) or having Windows unpack it; `pct` null while unknown.
   * `older`: going back to an older version (`current` is the running one); shells before 0.1.58 never say. */
  | { status: "preparing"; release: Release; step: "backup" | "stage"; pct: number | null; older?: boolean; current?: string }
  /** Ready to restart into; `staged`: already unpacked, so the restart takes seconds. */
  | { status: "ready"; release: Release; file: string; staged: boolean; older?: boolean }
  | { status: "busy"; release: Release; file: string; staged: boolean; reasons: string[]; older?: boolean }
  | { status: "restarting"; release: Release; step: string }
  | { status: "error"; error: string; release?: Release };

/**
 * What the shell's own confirmation dialog (apps/desktop/src/owner-confirm.ts) returns when the owner says no: the
 * state as it was, marked. Installing a version, going back, a forced restart and a new update source ask there.
 */
export type MaybeCancelled<T> = T & { cancelled?: true };
export const wasCancelled = (r: unknown): boolean => !!r && typeof r === "object" && (r as { cancelled?: unknown }).cancelled === true;

/** Settings → Updates: prepare in the background (default on), and early updates (prereleases; the owner's soak). */
export type UpdateOptions = { prepare: boolean; early: boolean };

export type DesktopUpdates = {
  state: () => Promise<UpdateState>;
  check: () => Promise<UpdateState>;
  /** Download, back up when needed and stage, while Chief works; ends "ready". */
  prepare: () => Promise<UpdateState>;
  /** `force`: restart although Chief is busy (the owner chose "Restart now"). */
  restart: (force?: boolean) => Promise<UpdateState>;
  options?: () => Promise<UpdateOptions>;
  setOptions?: (options: Partial<UpdateOptions>) => Promise<UpdateState>;
  skip: (version: string) => Promise<UpdateState>;
  feed: () => Promise<string>;
  /** The effective source, whether it differs from the build's default, and the built-in default ("" when none); older shells lack it. */
  feedStatus?: () => Promise<{ feed: string; custom: boolean; defaultFeed: string }>;
  setFeed: (folder: string) => Promise<UpdateState>;
  /** A private GitHub release repository's read-only key (sealed by the shell); older shells lack these. */
  hasKey?: () => Promise<boolean>;
  /** An empty key removes the saved one. */
  setKey?: (key: string) => Promise<UpdateState>;
  /** Whether a key is saved, and whether GitHub refused it while the repository answered without it (0.1.32 on). */
  keyStatus?: () => Promise<{ saved: boolean; refused: boolean }>;
  /** Install one published version, newer or older (Settings → History); 0.1.32 on. */
  installVersion?: (version: string) => Promise<UpdateState>;
  /** Fetch and verify releases not kept yet for the update history; older shells lack it. */
  history?: () => Promise<{ ok: boolean; added?: number; error?: string }>;
  /**
   * Earlier versions whose verified package is still on this PC, and going back to one (backup first). `download`
   * (0.1.58 on): the package is gone but the app can still go back to that version; it downloads the package first.
   */
  rollbackOptions?: () => Promise<{ version: string; published: string; file: string; download?: boolean }[]>;
  rollback?: (version: string) => Promise<UpdateState>;
  onState: (fn: (state: UpdateState) => void) => () => void;
};

export type ServeEntry = { port: number; target: string; ours: boolean };

/** Settings → Phone: Tailscale on this PC, and the Serve entry the app manages (apps/desktop/src/tailscale.ts). */
export type PhoneState = {
  installed: boolean;
  /** Running, NeedsLogin, Stopped… ("" when unknown). */
  backend: string;
  dnsName: string;
  login: string;
  https: boolean;
  serve: ServeEntry[];
  error: string;
  uiPort: number;
  /** The phone's address when the dashboard is served ("" when it isn't). */
  url: string;
  /** The Serve port in use, or the one Turn on would use (null when all are taken). */
  port: number | null;
  /** Serve still points at the dashboard's previous port. */
  moved: boolean;
  /** owner: only the allow-listed login(s); tailnet: anyone on the tailnet. */
  access: "owner" | "tailnet";
  allowed: string;
  /** Saved settings can differ from the active child until a deferred restart finishes. */
  pending?: boolean;
  effectiveAccess?: "owner" | "tailnet" | "off" | "unknown";
  effectiveAllowed?: string;
};

export type PhoneResult = { ok: boolean; error?: string; consentUrl?: string; url?: string; cancelled?: true; deferred?: boolean };

export type DesktopPhone = {
  state: () => Promise<PhoneState>;
  enable: (port?: number) => Promise<PhoneResult>;
  disable: () => Promise<PhoneResult>;
  setAccess: (mode: "owner" | "tailnet") => Promise<PhoneResult>;
  /** Opens Tailscale's pages and the phone app stores in the default browser (nothing else). */
  open: (url: string) => Promise<boolean>;
};

/** Chief's engine (the gateway) and the dashboard server, as the desktop app supervises them (apps/desktop/src/ipc.ts). */
export type EnginePart = { state: "stopped" | "starting" | "running" | "backoff" | "failed" | "stopping"; detail: string; retryInMs: number };
export type EngineState = { gateway: EnginePart; web: EnginePart; external: boolean };

export type ChiefDesktop = {
  updates?: DesktopUpdates;
  /** The app's look's mode, for the window's colours; older shells lack it. */
  setThemeMode?: (mode: "dark" | "light" | "system") => Promise<boolean>;
  /** The assistant's name, for the shell's notifications, tray menu, jump list and dialogs (kept for the next start).
   * Trimmed, 1 to 40 characters, no control characters; resolves false when refused. Older shells lack it. */
  setAssistantName?: (name: string) => Promise<boolean>;
  /** Older shells lack it. */
  phone?: DesktopPhone;
  /** A native folder picker; resolves to the chosen folder, or null when cancelled. */
  pickFolder?: (options?: { title?: string; defaultPath?: string }) => Promise<string | null>;
  /** A native file picker for opening a file; resolves to its path, or null when cancelled. */
  pickFile?: (options?: { title?: string; filters?: { name: string; extensions: string[] }[] }) => Promise<string | null>;
  /**
   * Apply the staged restore: stop Chief (asking about work in progress first), swap in the restored data,
   * start Chief and check its health, then finish or roll back. Only the desktop app can stop Chief.
   */
  /** Logs, crash dumps and versions in a zip the owner saves (a save dialog); older shells lack it. */
  diagnostics?: () => Promise<{ ok: boolean; path?: string; error?: string }>;
  reportDiagnostics?: () => Promise<{ ok: boolean; path?: string; name?: string; error?: string }>;
  engine?: () => Promise<EngineState>;
  onEngine?: (fn: (state: EngineState) => void) => () => void;
  /** Start Chief again now (the banner's "Try now"). */
  retryChief?: () => Promise<EngineState>;
  /** Opens the third-party notices shipped with the app ("missing" in a build without them). */
  openNotices?: () => Promise<string>;
  /** Opens the app's logs folder in Explorer; older shells lack it. */
  openLogs?: () => Promise<string>;
  /** Taskbar jump-list and tray shortcuts ("new-thread", "voice", "today"); returns an unsubscribe. */
  onAction?: (fn: (action: string) => void) => () => void;
  applyRestore?: () => Promise<{ ok: boolean; error?: string; cancelled?: true; report?: { remapped: string[]; review: { file: string; line: number; text: string }[]; missing_secrets: string[] } }>;
  /** While applyRestore runs: its step ("Stopping Chief…", "Restoring…", "Starting Chief…", …) and, while the
   * restore engine reports it, how far it is (0 to 1; null otherwise). Returns an unsubscribe; older shells lack it. */
  onRestoreProgress?: (fn: (progress: RestoreProgress) => void) => () => void;
};

export type RestoreProgress = { step: string; fraction: number | null };

export function desktop(): ChiefDesktop | null {
  if (typeof window === "undefined") return null;
  return (window as unknown as { chiefDesktop?: ChiefDesktop }).chiefDesktop ?? null;
}
