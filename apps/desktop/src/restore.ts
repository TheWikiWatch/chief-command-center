import { runJsonTool } from "./python";

/**
 * Applying a staged restore (PLAN §16 steps 4–7), which only the shell can do because Chief must be stopped:
 * stop the gateway, `chief_backup apply` (safety backup + journaled swap + remap), start the gateway, wait
 * for health, then `finish` through the dashboard (which also merges the restored app settings). If Chief
 * doesn't come back healthy, `rollback` puts the previous data back and Chief is started again.
 */
/** `onProgress` gets the engine's progress (0 to 1) when it reports one ({"progress": [done, total]} on stderr). */
export type EngineRunner = (args: string[], onProgress?: (fraction: number) => void) => Promise<{ ok: boolean; error?: string; [key: string]: unknown }>;

export function engineRunner(python: string, engineDir: string, env: Record<string, string>, pythonPath: string[] = []): EngineRunner {
  return (args, onProgress) =>
    runJsonTool(python, ["-m", "chief_backup", ...args], {
      onLine: (line) => {
        if (!onProgress) return;
        try {
          const p = (JSON.parse(line) as { progress?: [number, number] }).progress;
          if (p && p[1] > 0) onProgress(Math.min(1, p[0] / p[1]));
        } catch {
          /* not a progress line */
        }
      },
      cwd: engineDir,
      env: { ...env, PYTHONPATH: [engineDir, ...pythonPath].join(";"), PYTHONIOENCODING: "utf-8" },
      startError: "The backup tool couldn't start.",
      badAnswer: "The backup tool stopped unexpectedly.",
    }) as ReturnType<EngineRunner>;
}

/** Only `module.py:line:function`: what the engine's `fault` may put in the log (no folders, no values). */
const FRAME = /^[\w.-]{1,80}\.py:\d{1,6}:[\w<>.-]{1,80}$/;

/**
 * Where an unexpected engine failure happened (__main__.py `fault`): its exception type and innermost frame, and the
 * innermost frame in the engine when that one is elsewhere. Null for an ordinary failure, or a malformed report.
 */
export function engineFault(result: { [key: string]: unknown }): { type: string; at?: string; in?: string } | null {
  const f = result.fault as { type?: unknown; at?: unknown; in?: unknown } | undefined;
  if (!f || typeof f !== "object" || typeof f.type !== "string" || !/^\w{1,80}$/.test(f.type)) return null;
  const frame = (v: unknown) => (typeof v === "string" && FRAME.test(v) ? v : undefined);
  return { type: f.type, at: frame(f.at), in: frame(f.in) };
}

/**
 * The engine, with every failed command in the app's log: the command, the plain message the owner saw and, for an
 * unexpected failure ("Something went wrong (TypeError)"), the exception type and where it happened.
 */
export function loggedEngine(run: EngineRunner, warn: (event: string, fields: Record<string, unknown>) => void): EngineRunner {
  return async (args, onProgress) => {
    const result = await run(args, onProgress);
    if (!result.ok) {
      const fault = engineFault(result);
      warn("engine.failed", { command: args[0], error: result.error, ...(fault ? { fault } : {}) });
    }
    return result;
  };
}

export type RestoreDeps = {
  engine: EngineRunner;
  stateDir: string;
  safetyDir: string;
  appVersion: string;
  stopGateway: () => Promise<void>;
  startGateway: () => Promise<void>;
  gatewayHealthy: () => Promise<boolean>;
  finishInDashboard: () => Promise<{ ok: boolean; error?: string }>;
  /** What the restore is doing, for the page; `fraction` (0 to 1) while the engine reports how far it is. */
  progress?: (step: string, fraction?: number) => void;
};

export type RestoreReport = { remapped: string[]; review: { file: string; line: number; text: string }[]; missing_secrets: string[] };

export async function applyRestore(deps: RestoreDeps): Promise<{ ok: boolean; error?: string; report?: RestoreReport }> {
  deps.progress?.("Stopping Chief…");
  await deps.stopGateway();
  deps.progress?.("Restoring…");
  const applied = await deps.engine(["apply", "--state-dir", deps.stateDir, "--safety-dir", deps.safetyDir, "--app-version", deps.appVersion], (fraction) =>
    deps.progress?.("Restoring…", fraction),
  );
  if (!applied.ok) {
    await deps.startGateway().catch(() => undefined);
    return { ok: false, error: applied.error || "The restore couldn't be applied; nothing was changed." };
  }
  deps.progress?.("Starting Chief…");
  let healthy = false;
  try {
    await deps.startGateway();
    healthy = await deps.gatewayHealthy();
  } catch {
    healthy = false;
  }
  if (!healthy) {
    deps.progress?.("Chief didn't start cleanly; putting the previous setup back…");
    await deps.stopGateway().catch(() => undefined);
    const rolledBack = await deps.engine(["rollback", "--state-dir", deps.stateDir]);
    // Never start Chief on a folder only partly put back: the engine keeps its journal, and the next start finishes it.
    if (!rolledBack.ok) {
      return {
        ok: false,
        error: `Chief didn't start with the restored data, and putting the previous setup back isn't finished: ${rolledBack.error || "a file may be open"} Restart Chief Command Center to finish it.`,
      };
    }
    await deps.startGateway().catch(() => undefined);
    return { ok: false, error: "Chief didn't start with the restored data, so the previous setup was put back. The backup may be from an incompatible setup." };
  }
  const finished = await deps.finishInDashboard();
  if (!finished.ok) return { ok: false, error: finished.error || "The restore finished, but tidying up failed." };
  return { ok: true, report: { remapped: (applied.remapped as string[]) || [], review: (applied.review as RestoreReport["review"]) || [], missing_secrets: (applied.missing_secrets as string[]) || [] } };
}
