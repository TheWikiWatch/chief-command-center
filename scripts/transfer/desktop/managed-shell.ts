import { lifecycle } from "./managed-lifecycle";
import { existsSync, readFileSync, rmSync, statfsSync, writeFileSync } from "node:fs";
import path from "node:path";

import { app, crashReporter, dialog, nativeTheme, protocol, safeStorage, screen, session, shell, utilityProcess } from "electron";

import { createBoot } from "./boot";
import { ManagedPackage } from "./managed-package";
import { RELEASE, requireProof, transferIssue } from "./managed-approval";
import { registerBootScheme, serveBootPage } from "./boot-protocol";
import { bridgeHealth, gatewayOwner, launchGateway, profileGatewayPid, waitFor } from "./gateway";
import { actionFromArgv, lookTheme, navigateDecision, permissionAllowed, permissionCheckAllowed, windowOpenDecision, BOOT_URL } from "./guards";
import { fallbackCommandLine, installScript, launchDetached } from "./install-package";
import { checkForUpdates, registerIpc, sendEngineState, syncHistory } from "./ipc";
import { Notifier } from "./notifier";
import { missing, resolvePaths } from "./paths";
import { ensurePhoneHost, phoneStartupReady, rememberPhonePolicy, resumeServe } from "./phone";
import { decidePorts, isFree } from "./ports";
import { cacheRelease, readReleases, recordInstall } from "./release-history";
import { RELEASE_KEYS } from "./release-key";
import { builtInFeed, builtInReportEmail, effectiveFeed, folderSource, githubSource, parseGithub } from "./release-source";
import { engine, envFor, hermesCommit, hermesUpstream, logLine, preUpdateBackup, provisionKey, runPython, toolEnv } from "./runtime";
import { bridgeToken, legacyTokenFiles, readUpdateKey, rotateBridgeToken } from "./secrets";
import { assistantName, bootSteps, ctx, hiddenLaunch, log, setStep, uiOrigin, uiUrl } from "./state";
import { CHECKED_RELEASE, Store } from "./store";
import { runJsonTool } from "./python";
import { Supervisor, type SupervisorEvent } from "./supervisor";
import { APP_ID, type ChiefLook, handOff, helperCopy, lookFromPage, markReady, PACKAGE_NAME, readResult, resultFile, resultMessage, runStage, updaterDir } from "./update-helper";
import { compareVersions, Updater, type Release } from "./updater";
import { launchWeb, leftoverDashboards, webHealth } from "./web";
import {
  announceUpdate,
  bootPageShown,
  bringToFront,
  createTray,
  createWindow,
  currentWork,
  notify,
  quit,
  refreshTray,
  relaunchAfterQuit,
  runAction,
  setJumpList,
  setSessionCookie,
  showBootPage,
  showWindow,
  shutdown,
} from "./window";

/** The data layout this version writes. A later version that changes it raises this, and an older app
 * refuses to open data with a higher number (PLAN §8 "Schema migrations"). */
const DATA_SCHEMA = 1;

let managed: ManagedPackage;
let preparedKey = "";
const alive = (s: Supervisor | undefined) => !!s && (s.state === "running" || s.state === "starting");
function owned(pid: number | undefined) {
  return !!pid && pid === profileGatewayPid(ctx.hermesRoot);
}
function gatewayReady() {
  const pid = ctx.gateway.child?.pid;
  return !ctx.quitting && ctx.gateway.state === "running" && managed.available(pid) && owned(pid);
}
const recoveryMessage = "Use the verified transfer controller with the matching signed app and private backup. Keep newer conversations separately. Do not open the old app on migrated data.";
const boot = createBoot({
  setStep,
  showBootPage: () => showBootPage(bootSteps()),
  missing: () => missing(ctx.paths),
  loadToken: () => {
    requireProof(!ctx.quitting);
    ctx.hermesRoot = managed.root;
    requireProof(!existsSync(path.join(ctx.paths.appDir, "adopt-token.txt")) && safeStorage.isEncryptionAvailable());
    ctx.token = safeStorage.decryptString(readFileSync(path.join(ctx.paths.secrets, "bridge-token.bin")));
    requireProof(ctx.token.length >= 32);
    log.addSecret(ctx.token);
    log.addSecret(readUpdateKey(ctx.paths.secrets, safeStorage));
  },
  newerDataError: () => {
    if ((ctx.store.value.dataSchema || 0) <= DATA_SCHEMA) return null;
    const newer = ctx.store.value.lastVersion;
    return `Your data was last opened by a newer version of the app${newer ? ` (${newer})` : ""}, which this version can't read. Install ${newer || "that version"} or a newer one, and ${assistantName()} opens as before.`;
  },
  endLeftovers: async () => {},
  choosePorts: async () => {
    const { bridge, ui } = ctx.store.value.ports;
    if (![bridge, ui].every(p => Number.isInteger(p) && p > 0 && p < 65536) ||
        gatewayOwner(ctx.hermesRoot, "").state !== "none" || alive(ctx.gateway) || alive(ctx.web) ||
        !(await isFree(bridge)) || !(await isFree(ui))) throw new Error("The existing app must shut down completely.");
  },
  restoreJournalExists: () => existsSync(path.join(ctx.paths.appDir, "restore", "restore-journal.json")),
  recover: async () => ({ ok: false, action: "blocked", error: recoveryMessage }),
  provisionKey,
  lastProvisionKey: () => "",
  pluginEdited: async () => false,
  // Migration, paired backup, ownership and plugin installation are exclusively
  // the independent offline controller's job. Verify the prepared transaction.
  provision: async () => {
    requireProof(!ctx.quitting && hermesCommit() === RELEASE.engine);
    managed.prepare();
    return { ok: true };
  },
  saveProvisionKey: key => { preparedKey = key; },
  backupNeeded: () => null,
  backup: async () => ({ ok: false, error: recoveryMessage }),
  recordStart: () => {},
  claimGateway: async () => {
    requireProof(!ctx.quitting && gatewayOwner(ctx.hermesRoot, "").state === "none");
    return "own" as const;
  },
  startGateway: () => ctx.gateway.start(),
  gatewayUp: async external => !external && gatewayReady()
    ? bridgeHealth(ctx.store.value.ports.bridge, ctx.token) : { ok: false },
  gatewayDetail: () => ctx.gateway.detail,
  startWeb: async () => {
    requireProof(gatewayReady());
    await ctx.web.start();
    return ctx.web.state === "running" ? { ok: true } : { ok: false, detail: ctx.web.detail };
  },
  openDashboard: async () => {
    requireProof(preparedKey && gatewayReady() && ctx.web.state === "running" && ctx.window && !ctx.window.isDestroyed());
    await managed.healthy(ctx.gateway.child?.pid, preparedKey, () => gatewayReady() && ctx.web.state === "running");
    requireProof(gatewayReady() && ctx.web.state === "running");
    const version = app.getVersion();
    const check = new Store(ctx.paths.appDir, true, version);
    requireProof(!check.problem && check.startup53 === ctx.store.startup53 &&
      check.value.lastHermes === RELEASE.engine && check.value.provisionKey === preparedKey);
    await setSessionCookie();
    requireProof(gatewayReady() && ctx.web.state === "running");
    requireProof(ctx.window && !ctx.window.isDestroyed());
    await ctx.window.loadURL(uiUrl());
    requireProof(gatewayReady() && ctx.web.state === "running");
    requireProof(ctx.window && !ctx.window.isDestroyed());
    markReady(updaterDir(ctx.paths.appDir), version);
    if (phoneStartupReady(version)) void resumeServe();
    ctx.notifier?.stop();
    ctx.notifier = new Notifier({
      port: () => ctx.store.value.ports.bridge,
      token: ctx.token,
      assistant: assistantName,
      shouldNotify: () => !ctx.window || !ctx.window.isVisible() || !ctx.window.isFocused(),
      notify,
    });
    ctx.notifier.start();
    announceUpdate();
    void checkForUpdates().then(() => syncHistory());
  },
  quit: () => void shutdown(),
  name: assistantName,
  now: () => Date.now(),
  log: (event, fields) => log.info(event, fields),
});

async function verifiedStop() {
  const web = await ctx.web?.settled();
  const gateway = await ctx.gateway?.settled();
  const recorded = await managed.stoppedForExit();
  return web !== false && gateway !== false && recorded;
}

// This runs only after the awaited controller, supervisor and boot callbacks
// have returned. Startup never resumes phone serving or probes an unknown
// localhost bridge during its cancellation.
async function drainStartup() {
  ctx.notifier?.stop();
  let clean = true;
  for (const child of [ctx.web, ctx.gateway]) {
    try { await child?.stop(true); } catch { clean = false; }
  }
  ctx.tray?.destroy();
  const verified = await verifiedStop();
  return clean && verified;
}

/** Supervisor events: logged, sent to the page's banner, and a Windows notification when Chief stops for good. */
function onSupervisorEvent(name: "gateway" | "web", e: SupervisorEvent) {
  if (e.type === "state") log.write(e.state === "failed" ? "error" : e.state === "backoff" ? "warn" : "info", `${name}.${e.state}`, e.detail ? { detail: e.detail } : {});
  else {
    const { type, ...fields } = e;
    log.info(`${name}.${type}`, fields);
  }
  if (ctx.quitting) return;
  sendEngineState();
  if (e.type === "state" && e.state === "failed") {
    ctx.notifier?.stop();
    if (bootPageShown()) setStep(name, "error", e.detail || recoveryMessage);
    if (!boot.running) {
      if (name === "gateway") void ctx.web.stop(true);
      else void ctx.gateway.stop(true);
    }
  }
}

/* ------------------------------------------------------------------ start */

export async function start(input: import("./entry-gate").Entry) {
  ctx.paths=input.paths;
  ctx.store=input.store;
  managed=new ManagedPackage(input.paths,input.store,input);
  ctx.hermesRoot=managed.root;
  lifecycle.bind({
    abort: () => { ctx.quitting = true; managed.cancelStart(); },
    drain: drainStartup,
    verify: verifiedStop,
    quit,
  });
  await managed.reconcile(provisionKey());
  if (managed.reconciled) {
    // Publication changes the measured desktop. It needs a new challenged start.
    return "published" as const;
  }
  if (lifecycle.cancelled) return "aborted" as const;
  managed.prepare();
  crashReporter.start({uploadToServer:false});
  process.on("unhandledRejection", () => log.error("process.unhandled-rejection"));
  process.on("uncaughtException", () => log.error("process.uncaught-exception"));

// Every web contents, not only the main window's: exact-origin navigation and window rules, no webviews. The only
// guard: a second one on the main window (window.ts had one) opened each external link twice.
app.on("web-contents-created", (_event, contents) => {
  contents.setWindowOpenHandler(({ url }) => {
    const decision = windowOpenDecision(url, uiOrigin());
    if (decision === "external") void shell.openExternal(url);
    return { action: decision === "allow" ? "allow" : "deny" };
  });
  const guard = (event: Electron.Event, url: string) => {
    const decision = navigateDecision(url, uiOrigin(), BOOT_URL);
    if (decision === "allow") return;
    event.preventDefault();
    if (decision === "external") void shell.openExternal(url);
  };
  contents.on("will-navigate", guard);
  contents.on("will-redirect", guard);
  contents.on("will-attach-webview", (event) => event.preventDefault());
});

  // A second launch shows the window; `--quit` (an installer or updater) asks this instance to quit cleanly.
  app.on("second-instance", (_event, argv) => {
    if (argv.includes("--quit") || !lifecycle.ready) return;
    // Closing already: the launch isn't lost, the app opens again once it has closed.
    if (ctx.quitting) return relaunchAfterQuit(argv);
    const action = actionFromArgv(argv);
    if (action) runAction(action);
    else showWindow();
  });
  ctx.pendingAction = actionFromArgv(process.argv);
    log.info("app.start", { version: app.getVersion(), packaged: app.isPackaged, hidden: hiddenLaunch() });
    serveBootPage(protocol, ctx.paths.staticDir);
    ctx.shippedFeed = builtInFeed(app.getAppPath());
    ctx.reportEmail = builtInReportEmail(app.getAppPath());
    const last = ctx.store.value.lastVersion;
    ctx.updatedFrom = last && compareVersions(app.getVersion(), last) > 0 ? last : "";
    // A graphics process that dies leaves a blank window behind: note it, so an empty window after an update can be told apart.
    app.on("child-process-gone", (_e, d) => {
      if (d.type === "GPU") log.warn("gpu.gone", { reason: d.reason, exitCode: d.exitCode });
    });
    ctx.gateway = new Supervisor({
      managedHold: () => managed.hold(),
      launch: async () => {
        requireProof(!ctx.quitting);
        const ticket = await managed.ticket(envFor("gateway"), path.join(ctx.paths.logs, "gateway.log"));
        requireProof(!ctx.quitting);
        return launchGateway(ticket, (code, pid) => ctx.gateway.exited(code, pid), pid => managed.released(pid));
      },
      ready: async child => {
        const up = await waitFor(async () => {
          requireProof(!ctx.quitting);
          return owned(child.pid) ? bridgeHealth(ctx.store.value.ports.bridge, ctx.token) : { ok: false };
        }, 90_000);
        requireProof(up.ok && !ctx.quitting && owned(child.pid));
        await managed.attest(child.pid);
        requireProof(!ctx.quitting && owned(child.pid));
      },
      health: async child => gatewayReady() && owned(child.pid) &&
        (await bridgeHealth(ctx.store.value.ports.bridge, ctx.token, 5_000)).ok,
      onEvent: (e) => onSupervisorEvent("gateway", e),
    });
    ctx.web = new Supervisor({
      managedHold: () => managed.hold(),
      launch: async () => {
        requireProof(gatewayReady());
        const env = envFor("web");
        const child = launchWeb(utilityProcess as never, { serverJs: ctx.paths.webServer, port: ctx.store.value.ports.ui, env, logFile: path.join(ctx.paths.logs, "dashboard.log") }, (code, pid) => ctx.web.exited(code, pid));
        rememberPhonePolicy(child, env);
        return child;
      },
      ready: async () => {
        const up = await waitFor(async () => {
          requireProof(gatewayReady());
          return webHealth(ctx.store.value.ports.ui);
        }, 60_000);
        requireProof(gatewayReady());
        if (!up.ok) throw new Error(up.detail || "The dashboard didn't answer.");
      },
      health: async () => (await webHealth(ctx.store.value.ports.ui, 5_000)).ok,
      onEvent: (e) => onSupervisorEvent("web", e),
    });
    ctx.updater = new Updater({
      source: () => {
        const feed = effectiveFeed(ctx.store.value.updateFeed, ctx.shippedFeed);
        if (!feed) return null;
        const repo = parseGithub(feed);
        ctx.updateSource = repo ? githubSource(repo.owner, repo.repo, readUpdateKey(ctx.paths.secrets, safeStorage), fetch, { early: () => ctx.store.value.earlyUpdates }) : folderSource(feed);
        return ctx.updateSource;
      },
      currentVersion: app.getVersion(),
      // The layout the data was last written in: a release that reads only an older one can't be gone back to.
      dataSchema: () => ctx.store.value.dataSchema || 0,
      transferRequired: recoveryMessage,
      rollbackBlock: () => recoveryMessage,
      publicKey: RELEASE_KEYS,
      // Beside the backups when the owner moved those off a full system drive.
      updatesDir: ctx.store.value.backupDir ? path.join(path.dirname(ctx.store.value.backupDir), "updates") : path.join(ctx.paths.data, "updates"),
      skipped: () => ctx.store.value.skippedVersions,
      freeBytes: async (dir) => {
        const s = statfsSync(existsSync(dir) ? dir : ctx.paths.data);
        return s.bavail * s.bsize;
      },
      activeWork: () => currentWork(),
      // No predecessor helper can roll back a migrated database or authorize another engine.
      backup: async () => ({ ok: false, error: recoveryMessage }),
      stage: async () => ({ ok: false, error: recoveryMessage }),
      stopChief: async () => { throw new Error(recoveryMessage); },
      startChief: async () => { throw new Error(recoveryMessage); },
      handOff: async () => ({ ok: false as const, error: recoveryMessage }),
      history: () => readReleases(ctx.paths.appDir, RELEASE_KEYS),
      onState: (state) => ctx.window?.webContents.send("updates:state", state),
      // Every verified release is kept for the update history (a folder feed's included).
      onVerified: (bytes, signature) => {
        try {
          cacheRelease(ctx.paths.appDir, bytes, signature, RELEASE_KEYS);
        } catch {
          /* the check already reported it */
        }
      },
    });
    // Default deny (guards.ts): Electron grants every permission unless a handler says otherwise.
    session.defaultSession.setPermissionRequestHandler((wc, permission, callback, details) => {
      const media = (details as { mediaTypes?: string[] }).mediaTypes || [];
      callback(permissionAllowed(permission, details.requestingUrl || wc.getURL(), uiOrigin(), media));
    });
    session.defaultSession.setPermissionCheckHandler((_wc, permission, requestingOrigin, details) =>
      permissionCheckAllowed(permission, requestingOrigin, uiOrigin(), (details as { mediaType?: string }).mediaType),
    );
    // Retry cannot consume the same admission a second time.
    registerIpc({ run: async () => "A new verified start is required." });
    createWindow();
    createTray();
    setJumpList();
    if (ctx.updatedFrom && !hiddenLaunch()) {
      logLine("update-install.log", `reopened ${app.getVersion()} (replacing ${ctx.updatedFrom})`);
      bringToFront();
    }
  if (lifecycle.cancelled) return "aborted" as const;
  const result = await boot.run();
  return result === "ready" ? "ready" as const : "failed" as const;
}
