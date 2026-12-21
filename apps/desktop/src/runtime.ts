import { appendFileSync, closeSync, existsSync, fstatSync, lstatSync, mkdirSync, mkdtempSync, openSync, readdirSync, readFileSync, rmdirSync, rmSync, statSync, writeFileSync } from "node:fs";
import { rm } from "node:fs/promises";
import path from "node:path";

import { app } from "electron";

import { curatedEnv, payloadLayout } from "./env";
import { runJsonTool, type ToolResult } from "./python";
import { engineRunner, loggedEngine } from "./restore";
import { sessionCookieName, sessionCookieValue } from "./session";
import { ctx, log, uiUrl } from "./state";

/* The bundled runtime: environments for the children, the payload's install stamp, one-off Python tools. */

function toolDirs(payload: string): string[] {
  const tools = path.join(payload, "tools");
  if (!existsSync(tools)) return [];
  const dirs: string[] = [];
  for (const name of readdirSync(tools)) {
    const dir = path.join(tools, name);
    for (const sub of ["", "bin", "cmd", "Scripts"]) if (existsSync(path.join(dir, sub))) dirs.push(sub ? `${name}\\${sub}` : name);
  }
  return dirs;
}

function stamp(): { baseVersion?: string; displayVersion?: string; upstreamCommit?: string; commit?: string; patches?: string[] } {
  try {
    return JSON.parse(readFileSync(path.join(ctx.paths.payload, "hermes-agent", "install-stamp.json"), "utf8"));
  } catch {
    return {};
  }
}

/** The bundled Hermes, from its install stamp: "2026.9.24 · upstream 41cd311 · 3 app patches" (Settings → About). */
export function hermesVersion(): string {
  const s = stamp();
  const patches = s.patches?.length || 0;
  return [s.baseVersion || s.displayVersion || "", s.upstreamCommit ? `upstream ${s.upstreamCommit.slice(0, 7)}` : "", patches ? `${patches} app patch${patches === 1 ? "" : "es"}` : ""]
    .filter(Boolean)
    .join(" · ");
}

/** The bundled Hermes build (the payload's install stamp): a backup before an update matters only when it changes. */
export function hermesCommit(): string {
  return String(stamp().commit || "");
}

/** The upstream Hermes commit this build bundles (a release manifest's `hermes.commit`). */
export function hermesUpstream(): string {
  return String(stamp().upstreamCommit || "");
}

/** Fleet Health's data folder: an adopted install's own, else beside the Hermes profiles. */
export function learningDir(): string {
  return ctx.store.value.learningDir || path.join(ctx.hermesRoot, "learning");
}

/** Where the app's backups go: the owner's choice (an adopted install keeps them off a full drive), else beside the data. */
export function backupsDir(): string {
  return ctx.store.value.backupDir || path.join(ctx.paths.data, "backups");
}

/**
 * Where compiled Python goes. A package carries its own, beside the sources (build/bytecode.cjs), and Python reads
 * those only when no other place is named, so nothing is set then. A build without them (development, an older
 * payload) keeps the app's data folder: the package is read-only, and every start would compile Hermes again.
 */
export function pycacheEnv(payload: string, data: string): Record<string, string> {
  return existsSync(path.join(payload, "bytecode.json")) ? {} : { PYTHONPYCACHEPREFIX: path.join(data, "pycache") };
}

/** The compiled copies earlier versions kept there (hundreds of MB, one set per version): nothing reads them now. */
export async function dropOldPycache(payload: string, data: string): Promise<boolean> {
  if ("PYTHONPYCACHEPREFIX" in pycacheEnv(payload, data)) return false;
  const old = path.join(data, "pycache");
  if (!existsSync(old)) return false;
  await rm(old, { recursive: true, force: true }).catch(() => undefined); // in use: gone at a later start
  return !existsSync(old);
}

export function envFor(kind: "gateway" | "web"): Record<string, string> {
  const { paths, store, hermesRoot, token, sessionSecret } = ctx;
  const layout = payloadLayout(paths.payload, toolDirs(paths.payload));
  const preserve = store.startup53 === "protected";
  if (kind === "gateway" && !preserve) {
    // 0.1.22 to 0.1.24 kept a copy of the venv's launchers here; inside an installed app they couldn't start its
    // Python (Access is denied), and the agent's `python` is the interpreter itself now (env.ts).
    try {
      rmSync(path.join(paths.data, "python-env"), { recursive: true, force: true });
    } catch {
      /* in use: gone at a later start */
    }
  }
  const common = { PYTHONIOENCODING: "utf-8", ...pycacheEnv(paths.payload, paths.data) };
  if (kind === "gateway") {
    return curatedEnv(process.env, {
      payload: layout,
      inheritUserPath: store.value.inheritUserPath,
      set: {
        ...common,
        HERMES_HOME: hermesRoot,
        ...(store.value.sharedGatewayLock ? {} : { HERMES_GATEWAY_LOCK_DIR: paths.locks }),
        HERMES_BIN: layout.launcher,
        ...(preserve ? { CHIEF_PRESERVE_SETUP: "1" } : {}),
        CHIEF_DASHBOARD_TOKEN: token,
        CHIEF_DASHBOARD_PORT: String(store.value.ports.bridge),
        CHIEF_LEARNING_DIR: learningDir(),
        // Google on this PC (connections.py): only when this build carries the Chief Google app's client.
        ...(paths.googleClient && existsSync(paths.googleClient) ? { CHIEF_GOOGLE_CLIENT_FILE: paths.googleClient } : {}),
        ...(store.value.adopted ? { CHIEF_ADOPTED: "1" } : {}),
        ...(store.value.adopted && store.value.ownLedger ? { CHIEF_OWN_LEDGER: "1" } : {}),
      },
    });
  }
  return curatedEnv(process.env, {
    payload: layout,
    set: {
      ...common,
      ...store.value.webEnv,
      // Phone access (proxy.ts): requests that came through Tailscale Serve are accepted only while it's on, only for
      // this PC's own Tailscale name, and only for the allowed account (or the whole tailnet, when chosen).
      ...(store.value.phoneServe?.host
        ? {
            CHIEF_PHONE_HOST: store.value.phoneServe.host,
            CHIEF_PHONE_ACCESS: String(store.value.webEnv.CHIEF_DASHBOARD_TAILSCALE_USER || "").trim() ? "owner" : "tailnet",
          }
        : {}),
      CHIEF_BRIDGE_URL: `http://127.0.0.1:${store.value.ports.bridge}`,
      CHIEF_DASHBOARD_TOKEN: token,
      CHIEF_SESSION_SECRET: sessionSecret,
      CHIEF_APP_DATA: paths.appDir,
      CHIEF_HERMES_ROOT: hermesRoot,
      CHIEF_PYTHON: layout.python,
      // Fleet Health: the bundled learning ledger (its report folder, the program and the Python that runs it).
      CHIEF_LEARNING_DIR: learningDir(),
      CHIEF_LEARNING_TOOL:
        store.value.ownLedger && store.value.learningTool ? store.value.learningTool : path.join(paths.plugins, "chief-dashboard-bridge", "ledger", "learning_ledger.py"),
      CHIEF_HERMES_PYTHON: layout.python,
      CHIEF_PYTHONPATH: layout.pythonPath.join(";"),
      // The dashboard's own Python children (a backup from Settings, the ledger) leave the per-user site-packages out,
      // like the shell's (-s). Never in the gateway's environment: the agent's terminal inherits that one, and its
      // `python` keeps the owner's own packages.
      PYTHONNOUSERSITE: "1",
      CHIEF_BACKUP_ENGINE: paths.backupEngine,
      CHIEF_APP_VERSION: app.getVersion(),
      ...(ctx.reportEmail ? { CHIEF_REPORT_EMAIL: ctx.reportEmail } : {}),
      CHIEF_HERMES_VERSION: hermesVersion(),
    },
  });
}

/** The same environment for a one-off Python tool (provisioning, the backup engine, a scoped stop), without the
 * bridge token and session secret: none of them talks to the bridge or the dashboard. */
export function toolEnv(kind: "gateway" | "web"): Record<string, string> {
  const { CHIEF_DASHBOARD_TOKEN: _token, CHIEF_SESSION_SECRET: _session, ...rest } = envFor(kind);
  return rest;
}

export function runPython(script: string, args: string[], env: Record<string, string>): Promise<ToolResult> {
  return runJsonTool(payloadLayout(ctx.paths.payload).python, [script, ...args], { env, startError: "The runtime's Python couldn't start.", badAnswer: "Preparing Hermes failed." });
}

/**
 * The backup and restore engine (backup/chief_backup) under the bundled Python. A failed command is logged with where
 * it failed (the first-start backup, going back, a restore).
 */
export function engine() {
  const layout = payloadLayout(ctx.paths.payload);
  return loggedEngine(engineRunner(layout.python, ctx.paths.backupEngine, toolEnv("web"), layout.pythonPath), (event, fields) => log.warn(event, fields));
}

export async function preUpdateBackup(onProgress?: (fraction: number) => void): Promise<{ ok: boolean; error?: string; path?: string }> {
  // The dashboard's settings-backup can belong to a much older manual backup
  // or an in-progress restore. Never reuse it or archive the whole app directory.
  let snapshot: string | undefined;
  try {
    try {
      mkdirSync(ctx.paths.appDir, { recursive: true });
      snapshot = mkdtempSync(path.join(ctx.paths.appDir, ".pre-update-"));
      const file = path.join(ctx.paths.appDir, "settings.json");
      const entry = lstatSync(file, { throwIfNoEntry: false, bigint: true });
      if (entry) {
        if (!entry.isFile() || entry.nlink !== 1n) throw new Error();
        const fd = openSync(file, "r");
        try {
          // Windows lstat can return zero for dev even when fstat has the volume number.
          const current = fstatSync(fd, { bigint: true });
          if ((entry.dev && current.dev !== entry.dev) || current.ino !== entry.ino || current.nlink !== 1n) throw new Error();
          const bytes = readFileSync(fd);
          const settings = JSON.parse(bytes.toString("utf8"));
          if (!settings || typeof settings !== "object" || Array.isArray(settings)) throw new Error();
          writeFileSync(path.join(snapshot, "settings.json"), bytes, { flag: "wx", mode: 0o600 });
        } finally {
          closeSync(fd);
        }
      }
    } catch {
      return { ok: false, error: "Chief couldn't make a current copy of shared settings. Check settings.json and try the backup again." };
    }
    const appDir = snapshot;
    const run = (dest: string) =>
      engine()([
        // A failed launch can retry after the database has already changed. Keep the
        // first verified archive through all retries. Scheduled backup rotation is separate.
        "backup", "--dest", dest, "--parts", "setup", "--kind", "pre-update", "--local", "--keep", "0",
        "--hermes-root", ctx.hermesRoot, "--app-dir", appDir, "--app-version", app.getVersion(),
      ], onProgress);
    let result = await run(backupsDir());
    // Keep the same immutable snapshot if the owner's folder cannot protect this private archive.
    const own = path.join(ctx.paths.data, "backups");
    if (!result.ok && result.code === "not-private" && path.resolve(backupsDir()) !== path.resolve(own)) result = await run(own);
    return { ok: !!result.ok, error: result.error, path: typeof result.path === "string" ? result.path : undefined };
  } finally {
    if (snapshot) {
      try {
        rmSync(path.join(snapshot, "settings.json"), { force: true });
        rmdirSync(snapshot);
      } catch {
        // Never remove unexpected contents. This temporary directory stays in the app's own data folder.
      }
    }
  }
}

/**
 * What provisioning depends on: the app and Hermes builds, the bundled plugins (names, sizes and times, so a dev
 * checkout that edits a plugin re-provisions), the bridge port and adoption. Unchanged, the start skips it.
 */
export function provisionKey(): string {
  const parts = [app.getVersion(), hermesCommit(), String(ctx.store.value.ports.bridge), ctx.store.value.adopted ? "adopted" : "", ctx.hermesRoot];
  const walk = (dir: string, depth: number) => {
    if (depth > 4 || !existsSync(dir)) return;
    for (const name of readdirSync(dir).sort()) {
      if (name === "__pycache__" || name === ".token") continue;
      const full = path.join(dir, name);
      const s = statSync(full);
      if (s.isDirectory()) walk(full, depth + 1);
      else parts.push(`${path.relative(ctx.paths.plugins, full)}:${s.size}:${Math.round(s.mtimeMs)}`);
    }
  };
  walk(ctx.paths.plugins, 0);
  let h = 2166136261;
  for (const ch of parts.join("|")) h = Math.imul(h ^ ch.charCodeAt(0), 16777619);
  return `${app.getVersion()}:${(h >>> 0).toString(16)}`;
}

/** Fetch with the window's session cookie: the desktop app calling its own dashboard (proxy.ts requires the cookie). */
export function dashboardHeaders(): Record<string, string> {
  return { Origin: uiUrl(), Host: `127.0.0.1:${ctx.store.value.ports.ui}`, Cookie: `${sessionCookieName(ctx.store.value.ports.ui)}=${sessionCookieValue(ctx.sessionSecret)}` };
}

/** One line in a plain-text log under logs\ (the installer's log), with a local timestamp like the installer's. */
export function logLine(file: string, text: string) {
  try {
    const d = new Date();
    const at = new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 19);
    mkdirSync(ctx.paths.logs, { recursive: true });
    appendFileSync(path.join(ctx.paths.logs, file), `${at} ${text}\r\n`);
  } catch {
    /* logging never stops the app */
  }
}
