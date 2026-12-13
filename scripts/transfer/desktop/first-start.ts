// A recommendation only. No storage writes, setup, controller calls or process launch.
// The signed custodian supplies both callbacks privately under the same exclusive
// lease. Never source a witness from the launch request or the inspected files.
import { decide, firstStart, type Decision, type Observed, type Observer } from "./eligibility";
import { authenticated, CHECKPOINT, digest, type Transfer } from "./offer";
import { DEFAULTS, type Store } from "./store";
import { canonical, sha, masterScope, transferIssue, validateJournal, checkContinuity,
  checkOwner, PREVIOUS, RELEASE, MAX } from "./managed-approval";

type Boundary = Parameters<Observer>[1];
const untouched = [
  "ownedHomes", "alternateHomes", "profiles", "databasesAndMedia", "devices", "priorSetup",
  "jobs", "grants", "nativeConnectors", "portableOrSharedRoutes", "editorOrRuntimeRoutes",
  "recoveryRecords", "otherOwners", "unreadableOrUnknown",
] as const;
type Absence = Readonly<Record<typeof untouched[number], readonly unknown[]>>;
type Permissions = Readonly<{
  kind: "verified-empty" | "verified-exact";
  scope: string; inventory: string; previous: string; candidate: string;
  oauth: string; capabilities: string; profiles: readonly string[];
  prepared: Readonly<{ migration: string; owner: string }> | null;
  issuedAt: number; expiresAt: number;
}>;
type Packet = Readonly<{ launch: Buffer; evidence: Buffer; owner: Buffer }>;
type Frame = Readonly<{
  state: Observed; local: string; user: string;
  store: Pick<Store, "value" | "problem" | "startup53">;
  blank: Absence | null; permissions: Permissions | null;
  // null means all records (including staging and partial files) positively absent.
  packet: Packet | null; unresolved: readonly unknown[];
}>;
type Anchor = Readonly<{ digest: string; issuedAt: number; expiresAt: number }>;
export type Custodian = Readonly<{
  witness: (nonce: string, at: Boundary) => Anchor;
  inspect: (nonce: string, at: Boundary) => Frame;
}>;
type Route = Decision["route"] | "verify-offer" | "verify-owner" | "verify-absence" |
  "verify-permissions" | "recover-journal" | "verify-measurement";
const advice = (route: Route, reason: string, target = "") =>
  Object.freeze({ activation: "stop" as const, route, target, reason });
const records = () => advice("recover-journal", "Preserve both generations. Recover the matching journal and witness before any startup.");
const rights = () => advice("verify-permissions", "Keep current access. Independently recheck all profiles and existing permissions before transfer.");
const unknown = () => advice("verify-measurement", "Check the current installation and the independent, unexpired transfer witness.");
const owner = () => advice("verify-owner", "Verify the original desktop settings, ownership and healthy checkpoint.");
const blank = () => advice("verify-absence", "Existing data or access cannot be ruled out. Preserve the installation for review.");
const fresh = (a: Anchor | Permissions, now: number) =>
  Number.isSafeInteger(a.issuedAt) && Number.isSafeInteger(a.expiresAt) && a.issuedAt > 0 &&
  a.issuedAt <= now && now < a.expiresAt;
const exact = (o: object, names: readonly string[]) =>
  canonical(Object.keys(o).sort()) === canonical([...names].sort());
const empty = (value: unknown) => Array.isArray(value) && value.length === 0;

// Cross-check the independently supplied comparison. No inventory or missing
// owner is converted into a grant. The custodian authenticates the facts.
function rosterMatches(p: Permissions) {
  if (!Array.isArray(p.profiles) || p.profiles.length > 256 || !p.profiles.includes(".") ||
      !p.profiles.includes("chief") || p.profiles.includes("default") ||
      !p.profiles.every(k => typeof k === "string" && (k === "." || /^[a-z0-9_-]{1,64}$/.test(k))) ||
      new Set(p.profiles).size !== p.profiles.length) return false;
  const profiles = [...p.profiles].sort();
  const emptyGrants = sha(canonical({ domain: "chief.oauth.56.v1", profiles, grants: [] }));
  const emptyRoutes = sha(canonical({ domain: "chief.capabilities.56.v1", profiles, routes: [] }));
  const absent = p.kind === "verified-empty";
  return (emptyGrants === p.oauth) === absent && (emptyRoutes === p.capabilities) === absent;
}

function measurement(t: Transfer, at: Boundary, nonce: string, f: Frame, a: Anchor) {
  const packet = f.packet;
  if (packet && (!exact(packet, ["launch", "evidence", "owner"]) ||
    ![packet.launch, packet.evidence, packet.owner].every(b => Buffer.isBuffer(b) && b.length && b.length <= MAX))) return "";
  return sha(canonical({
    domain: "chief.first-start.observation.v1", nonce, at, offer: t.descriptorHash,
    issuedAt: a.issuedAt, expiresAt: a.expiresAt, state: f.state, local: f.local, user: f.user,
    desktop: { settings: f.store.value, problem: f.store.problem, mode: f.store.startup53 },
    blank: f.blank, permissions: f.permissions, unresolved: f.unresolved,
    packet: packet === null ? null :
      { launch: sha(packet.launch), evidence: sha(packet.evidence), owner: sha(packet.owner) },
  }));
}

function assess(t: Transfer, decision: Decision, f: Frame, now: number) {
  const s = f.state, p = f.permissions, d = f.store.value, mode = f.store.startup53;
  const route = decision.route;
  const original = () => advice(route, decision.reason, decision.target);
  // The existing classifier owns recovery and skipped-build rules. Never
  // turn a stop into startup, even if a file or receipt appears plausible.
  if (route === "hold" || route === "recover-records") return original();
  if (!empty(f.unresolved)) return unknown();
  if (route === "review-clean-return" || route === "review-clean-daily") {
    if (!f.blank || !exact(f.blank, untouched) || !untouched.every(k => empty(f.blank![k])) ||
        f.packet !== null || p !== null || f.store.problem !== "" || mode !== "standard" ||
        canonical(d) !== canonical(DEFAULTS) || !transferIssue(d, mode, t.version)) return blank();
    return original();
  }
  if (f.blank !== null || !s.previous) return owner();
  if (route === "retain-current" || route === "resume-paired-restore" || route === "review-paired-restore") {
    return original(); // Never demand a new grant to preserve later work.
  }
  if (s.record === null && f.packet !== null) return records();
  if (f.store.problem !== "" || d.lastVersion !== s.desktop || d.healthyVersion !== s.desktop) return owner();
  // A direct registration without witnessed transfer always stops. The
  // existing operator must verify the unchanged package/data pair for return.
  if (route === "review-return-unchanged" || route === "review-daily-hop") {
    if (f.packet !== null) return records();
    // The managed Store deliberately rejects older versions. Preserve the
    // daily review route for a known older layout, never for a conflicting
    // owner or incomplete checkpoint. No future consent is needed to return.
    const adopted = s.previous.layout === "adopted";
    if ((s.desktop === CHECKPOINT && mode === "blocked") ||
        (d.bootAttempts && (d.bootAttempts.count !== 0 || d.bootAttempts.version !== d.lastVersion)) ||
        (d.setup53 !== undefined && d.setup53 !== s.previous.setup) ||
        d.adopted !== adopted || d.sharedGatewayLock !== adopted || !!d.hermesRoot !== adopted ||
        p?.prepared) return owner();
    return original();
  }
  if (s.previous.app.version !== CHECKPOINT || mode === "blocked" ||
      transferIssue(d, mode, t.version) || d.bootAttempts?.version !== d.lastVersion ||
      d.bootAttempts.count !== 0 || d.dataSchema !== 1 ||
      d.lastHermes !== (d.lastVersion === CHECKPOINT ? PREVIOUS : RELEASE.engine) ||
      !d.provisionKey.startsWith(d.lastVersion + ":") ||
      !/^[0-9a-f]{1,8}$/.test(d.provisionKey.slice(d.lastVersion.length + 1))) return owner();
  let scope;
  try { scope = masterScope(f.local, f.user, d, mode); } catch { return owner(); }
  if (scope.layout !== s.owner || scope.layout !== s.managedLayout) return owner();
  if (!p || !fresh(p, now) || (p.kind !== "verified-empty" && p.kind !== "verified-exact") ||
      p.scope !== sha(canonical(scope)) || p.previous !== s.previous.coldState || p.candidate !== t.packageHash ||
      ![p.inventory, p.oauth, p.capabilities].every(digest) || !rosterMatches(p) ||
      p.oauth === p.capabilities || s.continuity !== "exact") return rights();
  if (route === "prepare-cold" || route === "review-registration" || route === "complete-transfer") {
    // The access review is an offline comparison. A reservation is never a
    // prepared launch. No missing journal is created by this component.
    return f.packet === null && p.prepared === null ? original() : records();
  }
  if ((route !== "recheck" && route !== "reconcile") || !s.record || !f.packet) return records();
  if (!p.prepared || !digest(p.prepared.migration) || !digest(p.prepared.owner)) return rights();
  const evidence = sha(canonical({ version: 1, source: CHECKPOINT, migration: p.prepared.migration,
    owner: p.prepared.owner, oauth: p.oauth, capabilities: p.capabilities }));
  if (s.record.evidence !== evidence) return rights();
  try {
    const j = validateJournal(f.packet.launch, scope, t[scope.layout]);
    if (j.phase !== s.record.phase || j.request.transaction !== s.witness ||
        j.request.backup !== s.previous.backup || j.receipt !== p.prepared.owner ||
        j.evidence !== evidence || j.evidence !== s.controllerEvidence) return records();
    checkContinuity(j, f.packet.evidence);
    checkOwner(j, scope, f.packet.owner);
    const owners = JSON.parse(f.packet.owner.toString("utf8")).profiles as string[];
    if (canonical(owners.map(name => name.replace(/^profiles\\/, "")).sort()) !== canonical([...p.profiles].sort())) return rights();
  } catch { return records(); }
  return original();
}

export function classify(t: Transfer | null, at: Boundary, custodian: Custodian, held?: () => string) {
  if (!t || !authenticated(t)) return advice("verify-offer",
    "A signed, dedicated transfer offer is required. Keep the daily installer and recovery data.");
  let measured: { frame: Frame; witness: Anchor; nonce: string } | undefined;
  const observe: Observer = (nonce, boundary) => {
    const witness = custodian.witness(nonce, boundary);
    const frame = custodian.inspect(nonce, boundary);
    measured = { frame, witness, nonce };
    return frame.state;
  };
  try {
    const result = at === "first-start" ? firstStart(t, observe, held) : null;
    const decision = result?.decision ?? decide(t, at, observe, held);
    if (!measured) return unknown();
    const { frame, witness, nonce } = measured;
    const now = Date.now();
    if (!fresh(witness, now) || !digest(witness.digest) ||
        witness.digest !== measurement(t, at, nonce, frame, witness)) return unknown();
    if ((decision.route === "recheck" && result?.next !== "controller-recheck") ||
        (decision.route === "reconcile" && result?.next !== "controller-reconcile")) return records();
    return assess(t, decision, frame, now);
  } catch { return unknown(); }
}
