import "server-only";
import { createHash, randomBytes } from "node:crypto";
import type { Proposal, ReviewSummary } from "@/lib/fleet-health";

import { execFile } from "node:child_process";
import { promises as fs } from "node:fs";
import path from "node:path";

import { ledgerConfig } from "@/lib/server/app-config";
import { childEnv } from "@/lib/server/child-env";

/**
 * Fleet Health's optional connector: a learning ledger's report folder and the program that maintains it
 * (see lib/server/app-config.ts). Every function here fails closed when the connector isn't configured.
 */
export class LedgerNotConfigured extends Error {
  constructor() {
    super("Fleet Health is not set up on this install.");
  }
}

function ledger() {
  const config = ledgerConfig();
  if (!config) throw new LedgerNotConfigured();
  return config;
}

export async function readReport(): Promise<Record<string, unknown> | null> {
  try {
    return JSON.parse(await fs.readFile(path.join(ledger().dir, "report.json"), "utf8")) as Record<string, unknown>;
  } catch {
    return null;
  }
}

/** Run the ledger with fixed arguments (never user text); resolves with its stdout. */
export function runLedger(args: string[], timeoutMs = 60_000): Promise<string> {
  const { tool, python } = ledger();
  return new Promise((resolve, reject) => {
    // Diffs carry arrows and dashes: without this, Python on Windows writes cp1252 and fails on them.
    const env = childEnv({ PYTHONIOENCODING: "utf-8" });
    execFile(python, [tool, ...args], { timeout: timeoutMs, windowsHide: true, encoding: "utf8", env }, (error, stdout, stderr) => {
      if (error) reject(new Error((stderr || stdout || error.message).trim().split(/\r?\n/).pop() || "The ledger failed"));
      else resolve(stdout.trim());
    });
  });
}

export type Decision = { decision: "approve" | "dismiss"; at: number; proposalHash?: string };
const DECISIONS = () => path.join(ledger().dir, "decisions.json");
// Older readers atomically rewrite { items } and discard other fields. Keep an independent
// copy of unresolved receipts. It contains only digests and timestamps, never tickets or text.
const RECEIPTS = () => path.join(ledger().dir, "pending-handoffs.v1.json");
type Reservation = { at: number; proposalHash: string; ticketHash: string };
type DecisionFile = { items: Record<string, Decision>; pendingHandoffs?: Record<string, Reservation> };
const SEND_WINDOW_MS = 90_000;

async function loadFile(pathname: string): Promise<DecisionFile> {
  let raw: string;
  try {
    raw = await fs.readFile(pathname, "utf8");
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return { items: {} };
    throw error;
  }
  // Keep unknown metadata when saving. A read or parse failure must never reset other decisions.
  const file = JSON.parse(raw) as DecisionFile;
  if (!file?.items || typeof file.items !== "object" || Array.isArray(file.items) ||
      Object.values(file.items).some(d => (d?.decision !== "approve" && d?.decision !== "dismiss") ||
        !Number.isFinite(d.at) || d.at <= 0 || (d.proposalHash !== undefined && !validDigest(d.proposalHash)))) {
    throw new Error("Invalid decisions file");
  }
  const pending = file.pendingHandoffs;
  if (pending !== undefined && (!pending || typeof pending !== "object" || Array.isArray(pending) ||
      Object.entries(pending).some(([id, r]) => !validProposalId(id) || !validDigest(r?.proposalHash) ||
        !validDigest(r?.ticketHash) || !Number.isFinite(r?.at) || r.at <= 0 || Object.hasOwn(file.items, id)))) {
    throw new Error("Invalid pending handoffs");
  }
  return file;
}

export async function loadDecisionFile(): Promise<DecisionFile> {
  const [file, recovery] = await Promise.all([loadFile(DECISIONS()), loadFile(RECEIPTS())]);
  for (const [id, hold] of Object.entries(recovery.pendingHandoffs ?? {})) {
    const decision = file.items[id];
    if (decision) {
      // A successful completion may precede the final mirror cleanup. Only its exact
      // timestamp and revision can discharge a claim. An older writer's collision is unsafe.
      if (decision.decision === "approve" && decision.proposalHash === hold.proposalHash && decision.at === hold.at) continue;
      throw new Error("A previous version changed an unresolved approval. Check the decision history.");
    }
    const current = file.pendingHandoffs?.[id];
    if (current && (current.ticketHash !== hold.ticketHash || current.at !== hold.at || current.proposalHash !== hold.proposalHash)) {
      throw new Error("Approval recovery conflict");
    }
    file.pendingHandoffs ??= {};
    file.pendingHandoffs[id] = hold;
  }
  return file;
}

export class DecisionConflict extends Error {}
export class ProposalUnavailable extends Error {}
export class HandoffHeld extends Error {}
export class DecisionsBusy extends Error {}
let writing: Promise<unknown> = Promise.resolve();

export function validProposalId(id: unknown): id is string {
  return typeof id === "string" && /^[\w.-]{1,64}$/.test(id) && !(id in Object.prototype);
}

export function validDigest(value: unknown): value is string {
  return typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
}

/** Shared with the ledger. Compact JSON, UTF-8 and no ASCII escaping. */
function proposalDigest(p: Proposal) {
  const fields = [p.id, p.kind, p.target, p.change, p.scope ?? "", p.why ?? ""];
  return createHash("sha256").update(JSON.stringify(fields)).digest("hex");
}

function reportedProposals(report: Record<string, unknown>): Proposal[] {
  return (Array.isArray(report.proposals) ? report.proposals as Proposal[] : []).filter(p =>
    validProposalId(p?.id) && [p.kind, p.target, p.change].every(s => typeof s === "string" && s.trim()) &&
    [p.scope, p.why].every(s => s == null || typeof s === "string"));
}

type Feed = { source: "distill"; items: Proposal[]; generatedAt?: number } | { source: "report" | "unavailable" };

/** The scheduled report only includes its first twelve proposals. Read all current IDs from the
 * distill, never its decisions or other metadata. Older installations only have report.json. */
export async function readProposalFeed(): Promise<Feed> {
  try {
    const doc = JSON.parse(await fs.readFile(path.join(ledger().dir, "proposals.json"), "utf8"));
    const raw: unknown = Array.isArray(doc) ? doc : doc?.items;
    if (!Array.isArray(raw)) return { source: "unavailable" };
    const ids = new Set<string>();
    const items: Proposal[] = [];
    for (const p of raw) {
      if (!validProposalId(p?.id) || ids.has(p.id) ||
          ![p.kind, p.target, p.change].every((value) => typeof value === "string" && value.trim()) ||
          (p.scope != null && typeof p.scope !== "string") ||
          (p.why != null && typeof p.why !== "string")) return { source: "unavailable" };
      ids.add(p.id);
      items.push({ id: p.id, kind: p.kind, target: p.target, change: p.change, scope: p.scope ?? undefined, why: p.why ?? undefined });
    }
    const at = typeof doc.generatedAt === "string" ? Date.parse(doc.generatedAt) / 1000 : doc.generatedAt;
    return { source: "distill", items, generatedAt: Number.isFinite(at) && at > 0 ? at : undefined };
  } catch (error) {
    return { source: (error as NodeJS.ErrnoException).code === "ENOENT" ? "report" : "unavailable" };
  }
}

/** Serialize short local file transactions. Never hold this lock across a chat request.
 * Different server workers may load different instances of this module. Exclusive creation
 * protects the read/modify/replace across those workers, including an overlapping restart.
 * A crash can leave a lock. Fail closed instead of stealing a potentially active writer. */
async function decisionTransaction<T>(fn: (file: DecisionFile) => Promise<T>) {
  const lock = DECISIONS() + ".lock";
  const handle = await fs.open(lock, "wx", 0o600).catch(error => {
    if (error.code === "EEXIST") throw new DecisionsBusy();
    throw error;
  });
  try {
    return await fn(await loadDecisionFile());
  } finally {
    await handle.close();
    await fs.unlink(lock);
  }
}

async function writeAtomic(pathname: string, file: DecisionFile) {
  const tmp = pathname + "." + randomBytes(12).toString("hex") + ".tmp";
  const handle = await fs.open(tmp, "wx", 0o600);
  try {
    try {
      await handle.writeFile(JSON.stringify(file, null, 1), "utf8");
      await handle.sync();
    } finally {
      await handle.close();
    }
    await fs.rename(tmp, pathname);
  } finally {
    await fs.unlink(tmp).catch(() => undefined);
  }
}

async function save(file: DecisionFile, reserving = false) {
  // Reserve before dispatch. Clear the recovery record only after the decision is durable.
  // An interrupted pair of writes therefore leaves an extra hold, never an extra send.
  const mirror = { items: {}, pendingHandoffs: file.pendingHandoffs ?? {} };
  if (reserving) await writeAtomic(RECEIPTS(), mirror);
  await writeAtomic(DECISIONS(), file);
  if (!reserving) await writeAtomic(RECEIPTS(), mirror);
}

const ticketHash = (ticket: string) => createHash("sha256").update(ticket).digest("hex");
type Grant = { ticket?: string; validUntil?: number };

/** Only a fresh reservation may trigger one send. Expiry prevents a late dispatch.
 * It never releases an uncertain delivery for replay, even after a server restart.
 * The external ledger reads only items, so a reservation cannot count as approval. */
export function recordDecision(id: string, decision: Decision["decision"], proposalHash?: string,
  checkOnly = false, ticket?: string, confirmReceipt = false, releaseUnsent = false): Promise<Grant> {
  const run = writing.then(() => decisionTransaction<Grant>(async file => {
    const { items } = file;
    const [feed, report] = await Promise.all([readProposalFeed(), readReport()]);
    if (!report || feed.source === "unavailable" || !validDigest(proposalHash)) throw new ProposalUnavailable();
    const reported = reportedProposals(report);
    const proposals = feed.source === "distill" ? feed.items : reported;
    const rows = proposals.filter(p => p.id === id);
    if (rows.length !== 1 || proposalDigest(rows[0]) !== proposalHash || rows[0].decisionConflict) throw new ProposalUnavailable();
    if (Object.hasOwn(items, id)) {
      if (checkOnly || releaseUnsent || items[id].decision !== decision || (items[id].proposalHash && items[id].proposalHash !== proposalHash)) {
        throw new DecisionConflict();
      }
      // A lost save response must not cause a second send or move the original timestamp.
      return {};
    }
    if (reported.some(p => p.id === id && (p.decision || p.decisionConflict) && proposalDigest(p) === proposalHash)) {
      throw new DecisionConflict();
    }
    const held = file.pendingHandoffs?.[id];
    const now = Date.now();
    if (checkOnly) {
      if (held || decision !== "approve") throw new HandoffHeld();
      const grant = randomBytes(32).toString("hex");
      file.pendingHandoffs ??= {};
      file.pendingHandoffs[id] = { at: now / 1000, proposalHash, ticketHash: ticketHash(grant) };
      await save(file, true);
      return { ticket: grant, validUntil: now + SEND_WINDOW_MS };
    }
    if (decision === "approve") {
      if (!held || held.proposalHash !== proposalHash) throw new HandoffHeld();
      const fromSender = validDigest(ticket) && ticketHash(ticket) === held.ticketHash;
      if (releaseUnsent) {
        if (!fromSender || now >= Math.round(held.at * 1000) + SEND_WINDOW_MS) throw new HandoffHeld();
        delete file.pendingHandoffs![id];
        await save(file);
        return {};
      }
      const reviewed = confirmReceipt && !ticket && now >= Math.round(held.at * 1000) + SEND_WINDOW_MS;
      if (!fromSender && !reviewed) throw new HandoffHeld();
      delete file.pendingHandoffs![id];
    } else if (held) {
      throw new HandoffHeld();
    }
    items[id] = { decision, at: held?.at ?? now / 1000, proposalHash };
    await save(file);
    return {};
  }));
  writing = run.catch(() => undefined);
  return run;
}

/** Overlay shared decisions on the current queue. Only the ledger can supply evidence of a later
 * edit. Don't carry an observation over to a changed proposal or an unrelated decision date. */
export function withDecisions(report: Record<string, unknown>, decisions: Record<string, Decision>,
  feed: Feed = { source: "report" }, pending: Record<string, Reservation> = {}) {
  const reported = reportedProposals(report);
  const byId = new Map(reported.map(p => [p.id, p]));
  const proposals = (feed.source === "distill" ? feed.items : reported).map((item): Proposal => {
    const { id, kind, target, change, why, scope } = item;
    const p = { id, kind, target, change, why, scope, proposalHash: proposalDigest(item) };
    const d = Object.hasOwn(decisions, p.id) ? decisions[p.id] : undefined;
    const held = Object.hasOwn(pending, p.id) ? pending[p.id] : undefined;
    if (held) return held.proposalHash === p.proposalHash
      ? { ...p, status: "open", handoffAt: held.at } : { ...p, status: "conflict" };
    const old = byId.get(p.id);
    const sameContent = old && proposalDigest(old) === p.proposalHash;
    if (sameContent && old.decisionConflict && !d?.proposalHash) return { ...p, status: "conflict" };
    if (!d) return { ...p, status: sameContent && old.decision ? "conflict" : "open" };
    if (d.proposalHash ? d.proposalHash !== p.proposalHash : old && !sameContent) {
      return { ...p, status: "conflict" };
    }
    const row = { ...p, decision: d.decision, decidedAt: d.at, legacyDecision: !d.proposalHash };
    if (d.decision === "dismiss") return { ...row, status: "dismissed" };
    const same = old && sameContent && old.decision === "approve" && old.decidedAt === d.at && d.proposalHash === p.proposalHash;
    const validObservation = (at: unknown): at is number => typeof at === "number" && at > d.at && at <= Number(report.generatedAt);
    if (same && !old.decisionConflict && old.proposalHash === p.proposalHash && validObservation(old.editObservedAt) &&
        typeof old.editVersion === "number" && Number.isSafeInteger(old.editVersion) && old.editVersion > 0) {
      return { ...row, status: "edit observed", editObservedAt: old.editObservedAt, editVersion: old.editVersion };
    }
    // The older ledger's name-only match is weaker than a scoped version. Do not upgrade it.
    if (same && !old.proposalHash && old.status === "applied" && validObservation(old.appliedAt)) {
      return { ...row, status: "applied", appliedAt: old.appliedAt };
    }
    const waiting = same && (old.status === "waiting on the chief" || old.status?.startsWith("waiting on "));
    return { ...row, status: waiting ? "waiting on the chief" : "sent to the chief" };
  });
  const current = new Set(proposals.filter(p => p.status !== "conflict").map(p => p.id));
  const review: ReviewSummary = {
    source: feed.source,
    generatedAt: feed.source === "distill" ? feed.generatedAt : undefined,
    reported: reported.length, unmatchedApproved: 0, unmatchedDismissed: 0,
  };
  for (const [id, d] of Object.entries(decisions)) {
    if (current.has(id)) continue;
    if (d.decision === "approve") review.unmatchedApproved++;
    else review.unmatchedDismissed++;
    review.lastUnmatchedAt = Math.max(review.lastUnmatchedAt || 0, d.at);
  }
  const open = new Set(proposals.filter(p => !p.status || p.status === "open").map(p => p.id));
  const flags = Array.isArray(report.flags)
    ? (report.flags as { kind?: unknown; proposal?: unknown }[]).filter((f) => f.kind !== "proposal" || open.has(String(f.proposal)))
    : report.flags;
  return { ...report, generatedAt: report.generatedAt, proposals, review, flags };
}

// ------------------------------------------------------------------ what the owner did about flags

export type FlagAction = "fine" | "asked";
export type FlagAck = { action: FlagAction; at: number };
export type FlagAcks = { items: Record<string, FlagAck>; asked: Record<string, number[]> };

/** "Looks fine" on a flag with no per-event evidence (a full memory) lasts this long; mirrors the ledger. */
const ACK_EXPIRY_SECONDS = 7 * 86400;
const ASKED_KEPT = 5;
const ACKS = () => path.join(ledger().dir, "flag-acks.json");

/** flag-acks.json: per flag subject, the owner's "Looks fine" or "Ask"; per skill, when they asked the chief. */
export async function readFlagAcks(): Promise<FlagAcks> {
  try {
    const data = JSON.parse(await fs.readFile(ACKS(), "utf8")) as Partial<FlagAcks>;
    const items = data.items && typeof data.items === "object" ? data.items : {};
    const asked = data.asked && typeof data.asked === "object" ? data.asked : {};
    return { items, asked };
  } catch {
    return { items: {}, asked: {} };
  }
}

/**
 * Record what the owner did about one flag (`null` = "Show again"): every device sees it, and the ledger reads it
 * on its next run. Asking about a skill also notes the time, so the chief's tidy-up isn't counted as rework.
 */
export function recordFlagAck(subject: string, action: FlagAction | null, skill?: string): Promise<FlagAcks> {
  const run = writing.then(async () => {
    const acks = await readFlagAcks();
    const now = Date.now() / 1000;
    if (action) acks.items[subject] = { action, at: now };
    else delete acks.items[subject];
    if (action === "asked" && skill) acks.asked[skill] = [...(acks.asked[skill] || []), now].slice(-ASKED_KEPT);
    const tmp = `${ACKS()}.${process.pid}.tmp`;
    await fs.writeFile(tmp, JSON.stringify(acks, null, 1), "utf8");
    await fs.rename(tmp, ACKS());
    return acks;
  });
  writing = run.catch(() => undefined);
  return run;
}

type ReportFlag = { id?: unknown; subject?: unknown; evidenceAt?: unknown; ack?: unknown };

/** The ledger's rule (learning_ledger.acknowledged): hidden until evidence newer than the acknowledgement. */
export function acknowledged(flag: ReportFlag, ack: FlagAck | undefined, now = Date.now() / 1000): boolean {
  if (!ack) return false;
  const evidence = typeof flag.evidenceAt === "number" ? flag.evidenceAt : null;
  return evidence == null ? now - ack.at < ACK_EXPIRY_SECONDS : evidence <= ack.at;
}

/**
 * Acknowledgements made since the ledger last ran apply at once: a flag the owner just marked moves to
 * `hiddenFlags`, and one they asked to see again comes back. Flags from an older ledger (no subject) use their id.
 */
export function withFlagAcks<T extends { flags?: unknown; hiddenFlags?: unknown }>(report: T, acks: FlagAcks, now = Date.now() / 1000): T {
  const all = [...(Array.isArray(report.flags) ? report.flags : []), ...(Array.isArray(report.hiddenFlags) ? report.hiddenFlags : [])] as ReportFlag[];
  const flags: ReportFlag[] = [];
  const hiddenFlags: ReportFlag[] = [];
  for (const raw of all) {
    const { ack: _old, ...flag } = raw;
    const ack = acks.items[String(flag.subject ?? flag.id)];
    if (acknowledged(flag, ack, now)) hiddenFlags.push({ ...flag, ack });
    else flags.push(flag);
  }
  return { ...report, flags, hiddenFlags };
}
