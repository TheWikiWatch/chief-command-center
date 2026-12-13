// This module has no environment, storage or IPC authority. The package adapter
// supplies an independently verified controller, trusted release and fresh pipe.
import { createHash, randomBytes } from "node:crypto";
import { win32 as path } from "node:path";
import type { DesktopSettings, Setup53 } from "./store";

export const DOMAIN = "chief.gateway.managed.v1";
export const PREDECESSOR = "0.1.56";
export const PREVIOUS = "53d13abe4a546fb5619e07034a761e55508dab7c";
export const RELEASE = Object.freeze({
  engine: "a6bc8bfa0e5f0423ee5244c39e2aa9b426e0a3bd",
  tree: "9d5616ac2d2bbe2a73e47134cb25a134b0f905dbc2861ad41ce42cdc4f6cdb0b",
  stamp: "ccf95c00da6d6fe527e78244a068540938154248d0c4b289501387cc06591c4f",
  manifest: "e1a4db9476c2c8b071b6694f00ae7292bfc54750ab10548935b1cebec8f9c78f",
  launcher: "e72db960dcd4b059067a98444f3df36d2c7d89517f32446109ec6a830ebf048f",
  interpreter: "ee82dfc67da9339850a0e89b618f1b04437837ed3e39ca36c7e7d33a3a7900b7",
});
export type Layout = "standard" | "adopted";
export function transferIssue(settings: DesktopSettings, mode: Setup53, version: string) {
  const prior = settings.lastVersion;
  if (!prior && mode === "standard") {
    return "No verified setup was found. For a new installation, start with an available supported release. This engine requires a verified 0.1.56 transfer. If data already exists, recover its matching settings before opening it.";
  }
  if (prior === "0.1.43") {
    return "The older Hermes 2026.9.24 setup needs its own backup and the supported 0.1.56 upgrade first. Verify saved conversations and schedules before preparing a managed transfer.";
  }
  if (prior !== PREDECESSOR && prior !== version) {
    return "This setup requires its matching previous app and data. Complete and verify the supported 0.1.56 upgrade before a managed transfer.";
  }
  return "";
}
export type Scope = { layout: Layout; root: string; host: string; learningDir: string; learningTool: string };
export type Journal = {
  request: { domain: string; transaction: string; challenge: string; scope: string; backup: string;
    layout: Layout; source: string; release: typeof RELEASE & { bridge: string } };
  receipt: string; evidence: string; schedules: string; phase: "prepared" | "healthy";
};
export const MAX = 65536;
export function requireProof(ok: unknown): asserts ok {
  if (!ok) throw new Error("Chief needs a verified transfer or matching recovery. The engine is on hold.");
}
export const sha = (data: string | Buffer) => createHash("sha256").update(data).digest("hex");
export const hex = (data: unknown, length = 64) => typeof data === "string" &&
  data.length === length && !/[^0-9a-f]/.test(data) && /[1-9a-f]/.test(data);
export function canonical(obj: unknown): string {
  const encoded = JSON.stringify(obj, (_key, value) => {
    if (typeof value === "number") requireProof(Number.isSafeInteger(value));
    if (value && typeof value === "object" && !Array.isArray(value)) {
      return Object.fromEntries(Object.keys(value).sort().map(k => [k, value[k]] as const));
    }
    return value;
  });
  return encoded.replace(/[\u007f-\uffff]/g, ch => "\\u"+ch.charCodeAt(0).toString(16).padStart(4,"0"));
}
function exactKeys(obj: unknown, fields: string) {
  requireProof(obj && typeof obj === "object" && !Array.isArray(obj) &&
    Object.keys(obj).sort().join(" ") === fields.split(" ").sort().join(" ") &&
    Object.keys(obj).length === fields.split(" ").length);
}
function parse(buf: Buffer, strict = true) {
  requireProof(Buffer.isBuffer(buf) && buf.length > 0 && buf.length <= MAX);
  const text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(buf);
  const value = JSON.parse(text);
  // Windows directory identities may be unsigned 64-bit. Exact owner bytes are
  // pinned below. Leave inode comparison to the controller's integer-safe reader.
  const fields = (s: string) => s.replace(/"(?:\\.|[^"\\])*"/g, "").split(":").length;
  requireProof(strict ? text === canonical(value) : fields(text) === fields(JSON.stringify(value)));
  return value;
}
export function fixedDir(value: string) {
  requireProof(typeof value === "string" && /^[A-Za-z]:\\[^\\]/.test(value) &&
    path.normalize(value) === value && !/[:*?"<>|\x00-\x1f]/.test(value.slice(2)) &&
    value.slice(3).split("\\").every(p => p && !/[ .]$/.test(p) &&
      !/^(?:CON|AUX|NUL|PRN|COM[1-9]|LPT[1-9])(?:\.|$)/i.test(p)));
  return value;
}
export function masterScope(local: string, user: string, settings: DesktopSettings, mode: Setup53): Scope {
  const workspace = path.join(fixedDir(local), "ChiefCommandCenter");
  fixedDir(user);
  const adopted = mode === "protected";
  const root = path.join(adopted ? local : workspace, "hermes");
  const host = adopted ? path.join(user, ".local", "state", "hermes", "gateway-locks") : path.join(workspace, "locks");
  const { learningDir, learningTool, ports } = settings;
  requireProof(mode !== "blocked" && settings.setup53 === mode && settings.adopted === adopted &&
    settings.sharedGatewayLock === adopted && settings.ownLedger === false &&
    settings.hermesRoot === (adopted ? root : "") &&
    typeof learningDir === "string" && typeof learningTool === "string" &&
    (adopted || !(learningDir || learningTool)) && ports.ui !== ports.bridge &&
    [ports.bridge, ports.ui].every(n => Number.isSafeInteger(n) && n > 0 && n <= 65535));
  if (learningDir) fixedDir(learningDir);
  if (learningTool) requireProof(path.basename(fixedDir(learningTool)) === "learning_ledger.py");
  return { layout: adopted ? "adopted" : "standard", root, host, learningDir, learningTool };
}
export function validateJournal(bytes: Buffer, scope: Scope, bridge: string): Journal {
  const journal: Journal = parse(bytes);
  exactKeys(journal, "request receipt evidence schedules phase");
  const r = journal.request;
  exactKeys(r, "domain transaction challenge scope backup release source layout");
  requireProof((journal.phase === "prepared" || journal.phase === "healthy") &&
    r.domain === DOMAIN && r.layout === scope.layout && r.scope === sha(canonical(scope)) &&
    hex(r.transaction,32) && hex(r.challenge) && hex(r.backup) && hex(bridge) &&
    r.source === PREVIOUS && canonical(r.release) === canonical({...RELEASE, bridge}) &&
    hex(journal.receipt) && hex(journal.evidence) && hex(journal.schedules));
  return journal;
}
// This record binds the original authenticated installation proof to the
// precise owner bytes and the two independently verified authority inventories.
// The signed controller re-measures all four inputs before issuing its reply.
// Do not infer OAuth authority from connection status or a matching URL.
export function checkContinuity(journal: Journal, bytes: Buffer) {
  const proof = parse(bytes);
  exactKeys(proof, "version source migration owner oauth capabilities");
  requireProof(proof.version === 1 && proof.source === PREDECESSOR && proof.owner === journal.receipt &&
    hex(proof.migration) && hex(proof.oauth) && hex(proof.capabilities) &&
    proof.oauth !== proof.capabilities && sha(bytes) === journal.evidence);
}

export function checkOwner(journal: Journal, scope: Scope, bytes: Buffer) {
  requireProof(sha(bytes) === journal.receipt);
  const data = parse(bytes, false);
  exactKeys(data, "version phase schema transaction runtime firstSchedules layout root host directoryIds profiles learningDir learningTool learningId"+
    (scope.learningTool ? " toolDigest" : ""));
  const pair = (x: unknown) => Array.isArray(x) && x.length === 2 && x.every(n => Number.isInteger(n) && n >= 0);
  requireProof(data.version === 1 && data.schema === 35 && data.phase === "ready" &&
    data.transaction === journal.request.transaction && data.runtime === RELEASE.engine &&
    data.firstSchedules === journal.schedules && Object.entries(scope).every(([k,v]) => data[k] === v) &&
    (!scope.learningTool || hex(data.toolDigest)) && pair(data.learningId) &&
    Array.isArray(data.profiles) && data.profiles.includes(".") && data.profiles.includes("profiles\\chief") &&
    data.profiles.every((n: string) => n === "." || (typeof n === "string" && /^profiles\\[a-z0-9_-]{1,64}$/.test(n))) &&
    new Set(data.profiles).size === data.profiles.length && Array.isArray(data.directoryIds) &&
    data.directoryIds.length === 1 + data.profiles.length && data.directoryIds.every(pair));
}
export type Recheck = (input: Buffer) => Promise<Buffer>;
export async function recheck(journal: Journal, scope: Scope, send: Recheck, readOwner: () => Buffer) {
  const challenge = randomBytes(32).toString("hex");
  requireProof(hex(challenge) && challenge !== journal.request.challenge);
  const expected = canonical({
    domain: DOMAIN, journal: sha(canonical(journal)), nonce: challenge, transaction: journal.request.transaction,
    state: "rechecked", phase: journal.phase, receipt: journal.receipt, engine: RELEASE.engine,
  });
  const bytes = await send(Buffer.from(canonical({journal, challenge}),"ascii"));
  requireProof(Buffer.isBuffer(bytes) && bytes.equals(Buffer.from(expected,"ascii")));
  checkOwner(journal, scope, readOwner());
  return { CHIEF_ENGINE_COMMIT: RELEASE.engine, CHIEF_OWNER_RECEIPT: journal.receipt };
}
export function scopedEnvironment(scope: Scope, workspace: string): Record<string,string> {
  return {
    CHIEF_ENGINE_WORKSPACE: workspace, CHIEF_APP_DATA: path.join(workspace,"app"),
    HERMES_HOME: scope.root, CHIEF_HERMES_ROOT: scope.root,
    CHIEF_ENGINE_COMMIT: RELEASE.engine, CHIEF_LEARNING_DIR: scope.learningDir || path.join(scope.root,"learning"),
    CHIEF_ENGINE_GUARD:"1", CHIEF_PRESERVE_SETUP:"1", HERMES_GATEWAY_EXTERNAL_SUPERVISOR:"1",
    ...(scope.layout === "adopted" ? { CHIEF_ADOPTED:"1" } : { HERMES_GATEWAY_LOCK_DIR:scope.host }),
  };
}
