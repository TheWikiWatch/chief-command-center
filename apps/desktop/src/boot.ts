/**
 * Starting Chief (PLAN §4 "Boot"), as a sequence over injected dependencies so the order, the shortcuts and the
 * failure exits are tested without Electron or processes (tests/boot.test.ts).
 *
 * - One boot at a time: Retry while a boot is running joins it.
 * - What an earlier run left running on this data folder is ended before the ports are chosen.
 * - An interrupted restore is recovered only when its journal exists; an unfinished go-back (engine-return.ts) first.
 * - Provisioning is skipped when nothing it depends on changed since it last succeeded and the profile's copy of the
 *   bridge plugin is still the app's.
 * - The dashboard server starts beside Chief's gateway rather than after it, and on an install that has started before
 *   the window shows the dashboard as soon as it answers (`openEarly`): Home and the chat as last seen, with "starting"
 *   said by the page, instead of a start screen for as long as Hermes takes to load. The boot still ends, and counts as
 *   healthy, only when Chief answers; if it doesn't, the start screen comes back with the reason and Try again.
 */
export type StepState = "waiting" | "working" | "done" | "error";

export type BootDeps = {
  setStep: (id: "runtime" | "prepare" | "gateway" | "web", state: StepState, detail?: string) => void;
  /** `keep`: with the steps as they stand (a failure to show), not a fresh start's. */
  showBootPage: (keep?: boolean) => Promise<void>;
  /** Files the install needs that aren't there. */
  missing: () => string[];
  /** Loads (or creates) the bridge token; throws when it can't. */
  loadToken: () => void;
  /** Set when this data was written by a newer app. */
  newerDataError: () => string | null;
  /** Ends the gateway and dashboard server an earlier run of this app left on this data folder, and waits for their ports. */
  endLeftovers: () => Promise<void>;
  choosePorts: () => Promise<void>;
  /**
   * An engine return this version began and never finished (engine-return.ts): its data goes back before anything
   * else touches the Hermes root. Null when there was none; a failure stops the boot with its plain sentence.
   */
  recoverReturn?: () => Promise<{ ok: boolean; note?: string; error?: string } | null>;
  restoreJournalExists: () => boolean;
  recover: () => Promise<{ ok: boolean; action?: string; error?: string }>;
  provisionKey: () => string;
  lastProvisionKey: () => string;
  /** The profile's copy of the bridge plugin (the one the gateway loads) isn't the app's any more. */
  pluginEdited: () => Promise<boolean>;
  provision: () => Promise<{ ok: boolean; error?: string }>;
  saveProvisionKey: (key: string) => void;
  /** A first start of a newer version with a different Hermes: the backup message, or null when none is needed. */
  backupNeeded: () => string | null;
  backup: (onProgress?: (fraction: number) => void) => Promise<{ ok: boolean; error?: string }>;
  recordStart: () => void;
  /** Another launcher's gateway: take it over, use it as is, or quit. Resolves "own" when there was none. */
  claimGateway: () => Promise<"own" | "external" | "quit">;
  startGateway: () => Promise<void>;
  gatewayUp: (external: boolean) => Promise<{ ok: boolean; voice?: boolean; detail?: string }>;
  gatewayDetail: () => string;
  startWeb: () => Promise<{ ok: boolean; detail?: string }>;
  /** Shows the dashboard while Chief is still starting; false when this start should keep the start screen. */
  openEarly?: () => Promise<boolean>;
  /** `shown`: `openEarly` already put the page there, so it isn't loaded again. */
  openDashboard: (shown: boolean) => Promise<void>;
  quit: () => void;
  /** The assistant's name, for what the steps say. */
  name: () => string;
  now: () => number;
  log: (event: string, fields?: Record<string, unknown>) => void;
};

export type BootResult = "ready" | "error" | "quit";

type StepId = Parameters<BootDeps["setStep"]>[0];

/**
 * A supervisor that came back on its own (its restart after a crash, or the slow retry) while the start screen shows
 * a failure: the boot runs again without anyone pressing Retry. Nothing happens while the window shows the dashboard
 * (it has its own "restarted and is back" banner, and a boot would load the start screen over it, losing drafts),
 * or while a boot is already under way (it will see the recovery itself).
 */
export function recoversBoot(event: { type: string; state?: string }, steps: { state: string }[], bootRunning: boolean, bootPageShown: boolean): boolean {
  return bootPageShown && event.type === "state" && event.state === "running" && !bootRunning && steps.some((s) => s.state === "error");
}

/** What the start screen says when something the app needs isn't there (the list goes to the log). */
export const MISSING_FILES = "Some of the app's files are missing. Reinstall Chief from its setup folder.";

export type StartDeps = {
  version: string;
  /** Starts of a version that haven't reached the dashboard yet (desktop.json `bootAttempts`). */
  attempts: () => { version: string; count: number } | null;
  healthyVersion: () => string;
  /** `healthy`: this version reached the dashboard. */
  saveAttempts: (attempts: { version: string; count: number }, healthy: boolean) => void;
  boot: () => Promise<BootResult>;
  /** The newest earlier version whose package is still on this PC, or "". */
  previous: () => Promise<string>;
  /** "Go back to `version`" on the boot page; "" withdraws it. */
  offer: (version: string, attempts: number) => void;
};

/**
 * A start, counted per version: a version that reaches the dashboard is "healthy", and an offer to go back ends there
 * (the boot page could still ask for it later: quitting, a page that didn't load). One that fails to start twice (and
 * never did) gets "Go back to X.Y.Z" on the boot page, when that version's package is still on this PC.
 */
export async function countedStart(deps: StartDeps): Promise<BootResult> {
  const last = deps.attempts();
  const count = last?.version === deps.version ? last.count + 1 : 1;
  deps.saveAttempts({ version: deps.version, count }, false);
  const result = await deps.boot();
  if (result === "ready") {
    deps.saveAttempts({ version: deps.version, count: 0 }, true);
    deps.offer("", 0);
    return result;
  }
  if (result === "error" && count >= 2 && deps.healthyVersion() !== deps.version) {
    const previous = await deps.previous();
    if (previous) deps.offer(previous, count);
  }
  return result;
}

export function createBoot(deps: BootDeps) {
  let running: Promise<BootResult> | null = null;
  // The step under way, so a throw from inside it (a port search that found none, a window that wouldn't load) is
  // shown on that step with Retry, instead of a spinner that never ends.
  let current: StepId = "runtime";

  async function sequence(): Promise<BootResult> {
    const started = deps.now();
    const timed = new Map<string, number>();
    const step = (id: StepId, state: StepState, detail = "") => {
      if (state === "working") current = id;
      if (state === "working" && !timed.has(id)) timed.set(id, deps.now());
      if (state === "done" || state === "error") deps.log(`boot.${id}.${state}`, { ms: deps.now() - (timed.get(id) ?? started), ...(detail ? { detail } : {}) });
      deps.setStep(id, state, detail);
    };
    // A plain sentence on the screen; the technical reason, when there is one, in the log only.
    const fail = (id: StepId, detail: string, reason = ""): BootResult => {
      if (reason) deps.log(`boot.${id}.reason`, { reason });
      step(id, "error", detail);
      return "error";
    };

    await deps.showBootPage();
    const name = deps.name();

    step("runtime", "working");
    const gone = deps.missing();
    if (gone.length) return fail("runtime", MISSING_FILES, gone.join("; "));
    try {
      deps.loadToken();
    } catch (e) {
      return fail("runtime", "Windows couldn't open the app's saved keys for this account. Restart the PC, then try again.", e instanceof Error ? e.message : String(e));
    }
    step("runtime", "done");

    step("prepare", "working");
    const newer = deps.newerDataError();
    if (newer) return fail("prepare", newer);
    await deps.endLeftovers();
    await deps.choosePorts();
    const returned = deps.recoverReturn ? await deps.recoverReturn() : null;
    // Never provision, migrate or start Chief on a folder an unfinished return left half swapped.
    if (returned && !returned.ok) return fail("prepare", returned.error || "Going back to an earlier version didn't finish. Try again.", "engine-return recovery");
    if (returned?.note) step("prepare", "working", returned.note);
    if (deps.restoreJournalExists()) {
      const recovered = await deps.recover();
      if (recovered.ok && recovered.action === "rolled-back") step("prepare", "working", "An interrupted restore was undone.");
      // Never start on a folder an interrupted restore left partly put back; the engine keeps its journal for the next try.
      if (!recovered.ok) return fail("prepare", recovered.error || "An interrupted restore couldn't be undone yet. Try again.", `restore recovery: ${recovered.action || "failed"}`);
    }
    // Provisioning can open the session database and migrate it before the gateway starts.
    const backupMessage = deps.backupNeeded();
    if (backupMessage) {
      step("prepare", "working", backupMessage);
      // A large setup takes minutes: the step shows how far it is, so a long backup visibly moves.
      let shown = -1;
      const saved = await deps.backup((fraction) => {
        const pct = Math.floor(fraction * 100);
        if (pct !== shown) deps.setStep("prepare", "working", `${backupMessage} ${pct}%`);
        shown = pct;
      });
      if (!saved.ok) return fail("prepare", `The backup before this version's first start failed: ${saved.error}. ${name} hasn't started. Free up space or check the backup folder, then try again.`);
    }
    const key = deps.provisionKey();
    // The key covers the packaged plugin only; the agent's file tools can reach the profile's copy, which the gateway
    // loads, so an edited copy is put back even when nothing else changed.
    const edited = key === deps.lastProvisionKey() && (await deps.pluginEdited());
    if (edited) deps.log("boot.provision.plugin-edited", { reason: "the profile's copy of the bridge plugin isn't the app's; putting it back" });
    if (key !== deps.lastProvisionKey() || edited) {
      const provisioned = await deps.provision();
      if (!provisioned.ok) return fail("prepare", `The app couldn't get ${name} ready for this start. Try again.`, provisioned.error || "provisioning failed");
      deps.saveProvisionKey(key);
    } else deps.log("boot.provision.skipped");
    deps.recordStart();
    step("prepare", "done");

    // Chief's gateway and the dashboard server start together.
    let gatewaySettled = false;
    let shown = false;
    const gateway = (async (): Promise<BootResult> => {
      step("gateway", "working");
      const claim = await deps.claimGateway();
      if (claim === "quit") return "quit";
      if (claim === "own") await deps.startGateway();
      const up = await deps.gatewayUp(claim === "external");
      if (!up.ok) return fail("gateway", deps.gatewayDetail() || `${name} didn't answer. Try again.`, up.detail);
      step("gateway", "done", up.voice ? "" : "Voice isn't available yet; text chat works.");
      return "ready";
    })().finally(() => (gatewaySettled = true));
    const web = (async (): Promise<BootResult> => {
      step("web", "working");
      const r = await deps.startWeb();
      if (!r.ok) return fail("web", r.detail || "The dashboard didn't start.");
      step("web", "done");
      if (!gatewaySettled && deps.openEarly) {
        shown = await deps.openEarly().catch(() => false); // the ordinary opening below tries again
        if (shown) deps.log("boot.early", { ms: deps.now() - started });
      }
      return "ready";
    })();
    // The reason and Try again are on the start screen: it comes back over a page that was opened early.
    const backToStart = async () => {
      if (shown) await deps.showBootPage(true);
    };
    const [g, w] = await Promise.all([gateway, web]).catch(async (e) => {
      await web.catch(() => undefined);
      await backToStart();
      throw e;
    });
    if (g === "quit") {
      deps.quit();
      return "quit";
    }
    if (g !== "ready" || w !== "ready") {
      await backToStart();
      return "error";
    }
    await deps.openDashboard(shown);
    deps.log("boot.ready", { ms: deps.now() - started });
    return "ready";
  }

  return {
    /** Start (or retry). A call while a boot is running returns that boot. */
    run(): Promise<BootResult> {
      if (!running) {
        running = sequence()
          .catch((e): BootResult => {
            const message = e instanceof Error ? e.message : String(e);
            deps.log("boot.unhandled", { step: current, error: message });
            deps.setStep(current, "error", message);
            return "error";
          })
          .finally(() => {
            running = null;
          });
      }
      return running;
    },
    get running() {
      return running !== null;
    },
  };
}
