// Decision-only boundary for the reviewed package controller. Never deserialize
// these observations from Electron, argv, the release document or a job file.
import { randomBytes } from "node:crypto";
import { authenticated, CHECKPOINT, dailyVerified, digest, version, type Daily, type Transfer } from "./offer";
import { compareVersions } from "./updater";

type Layout = "standard" | "adopted";
type History = "none" | "reserved" | "prepared" | "healthy" | "interrupted" | "restoring";
type Boundary = "inspect" | "before-registration" | "first-start" | "recovery";
type Package = Readonly<{ version: string; sha256: string }>;

// Evidence is reported by the trusted observer only after verification. A raw
// setting with a matching label cannot establish any of these classifications.
type Previous = Readonly<{
  app: Daily; setup: "standard" | "protected"; layout: Layout;
  signedCopy: string; signedSize: number; coldState: string; backup: string; backupReadback: string;
}>;
type TransferRecord = Readonly<{
  phase: Exclude<History, "none">; transaction: string; offer: string;
  oldPackage: string; original: string; archive: string; layout: Layout;
  controller: string; bridge: string; plan: string; evidence: string;
  // Only present in the signed, active restore plan.
  retainedBeforeRestore: string;
}>;
export type Observed = Readonly<{
  nonce: string; verifiedUserAndPackage: boolean; observedFloor: string;
  request: string; packageHash: string; packageSize: number;
  // null means positively absent in the authenticated current-user scope.
  installed: Package | null; previous: Previous | null; record: TransferRecord | null;
  // Independent witness survives record loss. Empty means positively never
  // issued. Registration or dispatch uncertainty cannot be treated as absence.
  witness: string; attempt: "none" | "released" | "uncertain";
  data: "empty" | "original" | "transferred" | "partial";
  desktop: string; database: 0 | 30 | 33 | 35 | "partial";
  snapshot: string; retained: string; retainedReadback: string;
  owner: "none" | Layout; exclusive: boolean; idle: boolean;
  // The independent owner inspection must agree with managed-approval.masterScope.
  // null is valid for a daily-only layout, never for activation or preparation.
  managedLayout: Layout | null;
  pending: number; foreignWriters: number; noOtherInstallState: boolean;
  continuity: "exact" | "unknown"; controllerEvidence: string;
  planDigest: string; stateVerified: boolean;
}>;
export type Observer = (nonce: string, boundary: Boundary) => Observed;
// No returned value authorizes installation, edits, credential use or launch.
// Each review is followed by the relevant independent controller operation.
export type Route =
  | "hold" | "review-clean-daily" | "review-daily-hop" | "prepare-cold"
  | "review-registration" | "complete-transfer" | "recheck" | "reconcile"
  | "review-return-unchanged" | "retain-current" | "review-paired-restore"
  | "resume-paired-restore" | "review-clean-return" | "recover-records";

export type Decision = Readonly<{ route: Route; target: string; reason: string }>;
const protectedVersions = new Set(["0.1.53", "0.1.54", "0.1.55", CHECKPOINT]);
const routes = (route: Route, reason: string, target = ""): Decision => Object.freeze({ route, target, reason });
const hold = (reason: string) => routes("hold", reason);
const missing = () => routes("recover-records", "Retain both generations. Recover the original transfer records and inspect the current data in isolation.");
function safePackage(app: Package) {
  return version(app.version) && digest(app.sha256);
}
function transactionOK(rec: TransferRecord, prior: Previous, t: Transfer, s: Observed) {
  return prior.app.version === CHECKPOINT && ["reserved", "prepared", "healthy", "interrupted", "restoring"].includes(rec.phase) &&
    rec.transaction.length === 32 && /^[0-9a-f]{32}$/.test(rec.transaction) && /[1-9a-f]/.test(rec.transaction) &&
    rec.transaction === s.witness && rec.offer === t.descriptorHash && rec.oldPackage === prior.app.sha256 &&
    rec.original === prior.coldState && rec.archive === prior.backup && rec.layout === prior.layout &&
    rec.controller === t.controller && rec.bridge === t[prior.layout] &&
    digest(rec.plan) && rec.plan === s.planDigest && digest(rec.evidence) && rec.evidence === s.controllerEvidence &&
    (rec.phase === "restoring" ? digest(rec.retainedBeforeRestore) && rec.retainedBeforeRestore === s.retained :
      rec.retainedBeforeRestore === "");
}
function evaluate(t: Transfer, boundary: Boundary, s: Observed, nonce: string): Decision {
  if (s.nonce !== nonce || s.verifiedUserAndPackage !== true || s.stateVerified !== true ||
    s.request !== t.descriptorHash || s.packageHash !== t.packageHash || s.packageSize !== t.bytes ||
    (s.observedFloor !== "" && !version(s.observedFloor))) return hold("Verify the signed pair, account, floor and current state.");
  const floor = s.observedFloor && compareVersions(s.observedFloor, t.signedFloor) > 0 ? s.observedFloor : t.signedFloor;
  if (compareVersions(floor, CHECKPOINT) > 0) return hold("The verified release floor rules out this recovery pair.");
  const installed = s.installed;
  if (installed !== null && !safePackage(installed)) return hold("Verify Windows registration.");
  const target = installed?.version === t.version && installed.sha256 === t.packageHash;
  if ((boundary === "first-start" && !target) || (boundary === "before-registration" && target)) return hold("Reconcile the actual installed version first.");
  if (s.idle !== true || s.exclusive !== true || s.pending !== 0 || s.foreignWriters !== 0 ||
    !["none", "released"].includes(s.attempt)) return hold("Resolve active or uncertain work. Do not retry a dispatch.");
  const rec = s.record;
  if (rec === null && (s.witness !== "" || s.attempt !== "none")) return missing();
  if (s.previous === null) {
    if (!(installed === null || target || installed.version === CHECKPOINT && installed.sha256 === t.checkpointHash) ||
      rec !== null || s.data !== "empty" || s.database !== 0 || s.desktop !== "" ||
      s.owner !== "none" || s.managedLayout !== null || s.noOtherInstallState !== true || s.snapshot !== "" ||
      s.planDigest !== "" || s.retained !== "" || s.retainedReadback !== "" || s.controllerEvidence !== "") return missing();
    return target
      ? routes("review-clean-return", "Confirm the computer has no older installation data. Review returning to the signed daily installer before setup.", CHECKPOINT)
      : routes("review-clean-daily", "Initialize the verified daily app, then check its first healthy start.", CHECKPOINT);
  }
  const old = s.previous, app = old.app;
  if (!dailyVerified(app) || !safePackage(app) || !["standard", "adopted"].includes(old.layout) ||
    old.layout !== s.owner || !(old.setup === "standard" ||
      (old.setup === "protected" && old.layout === "adopted" && protectedVersions.has(app.version))) ||
    old.signedCopy !== app.sha256 || old.signedSize !== app.bytes || app.sha256 === t.packageHash ||
    (app.version === CHECKPOINT && app.sha256 !== t.checkpointHash) ||
    !digest(old.coldState) || !digest(old.backup) || old.backupReadback !== old.backup ||
    !digest(s.snapshot) || s.noOtherInstallState !== false) return hold("Verify the exact prior signed package, installation owner and private rollback snapshot.");
  const original = installed?.version === app.version && installed.sha256 === app.sha256;
  if (!target && !original) return hold("Unknown registration. Retain all releases and data for independent recovery.");
  const unchanged = s.data === "original" && s.database === (app.version === "0.1.43" ? 30 : 33) &&
    s.desktop === app.version && s.snapshot === old.coldState;
  const eligible = compareVersions(app.version, floor) >= 0;
  const same = app.version === CHECKPOINT;
  const supported = s.managedLayout === old.layout &&
    ((old.layout === "standard" && old.setup === "standard") ||
      (old.layout === "adopted" && old.setup === "protected"));
  if (rec === null) {
    if (!unchanged || s.planDigest !== "" || s.controllerEvidence !== "" || s.retained !== "" || s.retainedReadback !== "") return missing();
    if (target) {
      // Even an apparently clean direct update requires independent evidence
      // that this exact pair never dispatched and the original bytes survive.
      if (!eligible) return hold("The original package is below the release floor. Preserve its data for review.");
      return routes("review-return-unchanged", "Recheck the prior signed package and intact matching data. Review package-only recovery before retrying the daily upgrade.", app.version);
    }
    if (old.setup === "protected" && app.version === "0.1.53") {
      if (compareVersions(floor, "0.1.54") > 0) return hold("The protected checkpoint is below the verified floor. Reconcile the original pair.");
      return routes("review-daily-hop", "Check the protected 0.1.54 installation and its exact recovery pair first. Then reassess the daily 0.1.56 update.", "0.1.54");
    }
    if (!same) return routes("review-daily-hop",
      eligible ? "Finish the compatible daily update and verify chats, devices and schedules before preparing the engine."
        : "Review the supported daily upgrade and a floor-compatible recovery path before changing this installation.", CHECKPOINT);
    if (boundary === "recovery") return hold("The original verified daily installation remains registered.");
    if (!supported) return hold("Keep the current daily setup. Its owner, shared locks or learning paths need independent compatibility review.");
    if (s.continuity !== "exact") return hold("Verify the previous and proposed owner, OAuth and capability inventories.");
    return routes("prepare-cold", "Keep the current app registered. Prepare an authenticated reservation and verified private recovery first.", CHECKPOINT);
  }
  if (!transactionOK(rec, old, t, s)) return missing();
  if (boundary === "recovery") {
    // Old files cannot be restored over a later conversation. The independently
    // verified archive must describe the exact state observed while quiescent.
    if (rec.phase === "reserved" && unchanged && s.attempt === "none") {
      if (!target) return hold("The old package and data are intact. Review cancellation of the unused reservation.");
      return routes("review-return-unchanged", "Verify the reservation was never dispatched and review package-only recovery.", CHECKPOINT);
    }
    if (rec.phase === "reserved") return missing();
    if (rec.phase === "restoring") {
      // The snapshot may now be mixed. Use the original retained pre-restore
      // state and recorded member progress, never a fresh archive of the mix.
      if (digest(s.retained) && s.retained === s.retainedReadback && digest(s.controllerEvidence) &&
        s.data === "partial" && s.database === "partial") {
        return routes("resume-paired-restore", "Resume the authenticated rollback from its recorded progress. Preserve the original later-work archive.", CHECKPOINT);
      }
      return missing();
    }
    if (s.data !== "transferred" || s.database !== 35 || ![CHECKPOINT, t.version].includes(s.desktop) ||
      s.snapshot === old.coldState) return missing();
    if (!digest(s.retained) || s.retained !== s.retainedReadback || s.retained !== s.snapshot)
      return routes("retain-current", "Seal and verify the latest database, attachments, settings and conversation history before any recovery.");
    if (!digest(s.controllerEvidence)) return missing();
    return routes("review-paired-restore", "Use the matched recovery controller to restore the exact previous data and signed package. Reconcile later work separately.", CHECKPOINT);
  }
  if (!supported) return hold("The installation layout does not match the reviewed managed desktop.");
  if (s.continuity !== "exact" || !digest(s.controllerEvidence) || s.retained !== "" || s.retainedReadback !== "")
    return hold("Reverify migration evidence, owner and connector access. Do not grant new access.");
  if (rec.phase === "reserved" && s.attempt === "none" && unchanged) {
    if (original && boundary === "before-registration")
      return routes("review-registration", "Recheck the exact package and reservation with the signed operator before any Windows change.", t.version);
    if (target && boundary === "first-start")
      return routes("complete-transfer", "Resume the witnessed cold transfer. Require verified ownership and a prepared journal before startup.", t.version);
    return hold("Wait for the matching handoff boundary. Do not repeat registration.");
  }
  if (!target || boundary !== "first-start" || s.data !== "transferred" || s.database !== 35 ||
    s.snapshot === old.coldState) return hold("Inspect the interrupted transaction before opening either engine.");
  if (rec.phase === "prepared" && s.desktop === CHECKPOINT && s.attempt === "none")
    return routes("recheck", "Request the controller's fresh start checks.", t.version);
  if (rec.phase === "healthy" && s.attempt === "released") {
    if (s.desktop === CHECKPOINT) return routes("reconcile", "Confirm the exact recorded transition before reconciling desktop metadata.", t.version);
    if (s.desktop === t.version) return routes("recheck", "Recheck the verified owner and retained recovery pair.", t.version);
  }
  return missing();
}

// The adapter is local trusted code. Supply no defaults for missing facts. Keep
// the original exclusive lease across remeasurement and the indicated review.
export function decide(t: Transfer, boundary: Boundary, observe: Observer, held?: () => string): Decision {
  if (!authenticated(t) || !["inspect", "before-registration", "first-start", "recovery"].includes(boundary))
    return hold("A registered signed handoff is required.");
  try {
    if (held !== undefined && boundary !== "first-start")
      return hold("The challenge belongs to a first-start observation.");
    const nonce = held === undefined ? randomBytes(32).toString("hex") : held();
    if (!digest(nonce)) return hold("The independent challenge is unavailable.");
    return evaluate(t, boundary, observe(nonce, boundary), nonce);
  } catch {
    return hold("The independent installation check did not complete.");
  }
}

// Call locally on EVERY activation before setup, automatic retries, helpers or
// network listeners. A direct MSIX launch has no implied migration consent.
// The two permitted continuations still require the existing signed controller.
export function firstStart(t: Transfer | null, observe: Observer, held?: () => string) {
  const decision = t && authenticated(t) ? decide(t, "first-start", observe, held) :
    hold("The signed handoff is missing. Keep the original data. Open the matching recovery operator to verify the previous app and its backup.");
  const next = decision.route === "recheck" ? "controller-recheck" :
    decision.route === "reconcile" ? "controller-reconcile" : "stop";
  return Object.freeze({ next, decision });
}
