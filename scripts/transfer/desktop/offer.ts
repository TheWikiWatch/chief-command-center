// Proposed for an authenticated, in-package migration coordinator. No I/O here.
// Keep these bytes out of the ordinary updater and release-history cache.
import { createHash, createPublicKey, verify } from "node:crypto";
import { APPROVED } from "./managed-releases";
import { RELEASE_KEYS } from "./release-key";
import { compareVersions, verifyRelease } from "./updater";

export const CHECKPOINT = "0.1.56";
const PREVIOUS = "3b421578588243f920886e6fe79a6faa87ea026e";
const BEFORE_43 = "41cd3117ae62a689c2b37a137e78eee21bc7650c";
const UPSTREAM = "0d1146454c1f98757ec420f14ab480c29dc8367e";
const ENGINE = "a6bc8bfa0e5f0423ee5244c39e2aa9b426e0a3bd";
export const SUBJECT = "chief-engine-handoff.json";
const SIGNATURE = SUBJECT + ".sig";
const ANALYZED = new WeakSet<object>();
const PRIOR = new WeakSet<object>();
const DAILY = new Set(["0.1.43", "0.1.50", "0.1.53", "0.1.54", "0.1.55", CHECKPOINT]);

export function version(v: unknown): v is string {
  return typeof v === "string" && /^(?:0|[1-9]\d{0,4})\.(?:0|[1-9]\d{0,4})\.(?:0|[1-9]\d{0,4})$/.test(v) &&
    !/\s/.test(v) && v.split(".").every(n => Number(n) <= 65535);
}
export function digest(v: unknown): v is string {
  return typeof v === "string" && v.length === 64 && !/[^a-f0-9]/.test(v) && /[1-9a-f]/.test(v);
}

function requireVerified(ok: unknown): asserts ok {
  if (!ok) throw new Error("The signed engine handoff could not be verified.");
}
function ordered(v: object) {
  return Object.fromEntries(Object.entries(v).sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0));
}

export type Transfer = Readonly<{
  version: string; packageHash: string; bytes: number; checkpointHash: string; signedFloor: string;
  standard: string; adopted: string; controller: string; descriptorHash: string;
}>;

// No JSON record, IPC field or string version can masquerade as a verified descriptor.
export function authenticated(value: Transfer): boolean { return ANALYZED.has(value); }
export type Daily = Readonly<{ version: string; sha256: string; bytes: number; floor: string }>;
export function dailyVerified(value: Daily): boolean { return PRIOR.has(value); }

// Match one prior release to an independent verification of the retained file.
// Neither an updater history entry alone nor an editable filename is sufficient.
export function reviewDaily(bytes: Buffer, signature: string): Daily {
  requireVerified(bytes.length > 0 && bytes.length < 1024 * 1024);
  const signed = verifyRelease(bytes, signature, RELEASE_KEYS);
  const v = signed.version;
  const base = v === "0.1.43" ? "2026.9.24" : "0.23.1";
  const commit = v === "0.1.43" ? BEFORE_43 : PREVIOUS;
  requireVerified(DAILY.has(v) && signed.format_version === 1 &&
    signed.hermes.base_version === base && signed.hermes.commit === commit &&
    signed.data.schema === 1 && signed.data.min_reader === v &&
    signed.package.file === "ChiefCommandCenter-" + v + ".msix" && digest(signed.package.sha256) &&
    Number.isSafeInteger(signed.package.bytes) && signed.package.bytes > 0 &&
    Number.isFinite(Date.parse(signed.published)) &&
    (signed.floor === undefined || version(signed.floor) && compareVersions(signed.floor, v) <= 0));
  const receipt = Object.freeze({ version: v, sha256: signed.package.sha256, bytes: signed.package.bytes, floor: signed.floor || "" });
  PRIOR.add(receipt);
  return receipt;
}

export type Listing = {
  tag_name: string; prerelease: boolean; draft: boolean; assets: readonly { name: string }[];
};

// A separate, non-latest entry in the existing distribution repository.
// Even a renamed descriptor fails the older chief-release format test.
export function isolatedListing(r: Listing, target: string): boolean {
  if (!version(target) || compareVersions(target, CHECKPOINT) <= 0 || !r || r.tag_name !== "v" + target ||
    r.draft !== false || r.prerelease !== true || !Array.isArray(r.assets)) return false;
  const names = new Set([SUBJECT, SIGNATURE, "ChiefCommandCenter-" + target + ".msix"]);
  return r.assets.length === names.size && r.assets.every(a => a && names.delete(a.name)) && !names.size;
}

// The deployment operator separately validates the installed Windows identity,
// publisher, trust chain, exact files and current signed floor. The signed files
// here are inputs to a decision, never permission to call PackageManager.
export function reviewOffer(
  listing: Listing, bytes: Buffer, signature: string,
  priorBytes: Buffer, priorSignature: string,
): Transfer {
  requireVerified(bytes.length > 0 && bytes.length < 65536 && priorBytes.length > 0 && priorBytes.length < 1024 * 1024);
  const m = JSON.parse(bytes.toString("utf8"));
  const fields = "adopted bytes checkpoint checkpointHash controller engine floor format key packageHash published standard upstream version";
  requireVerified(m && typeof m === "object" && Object.keys(m).sort().join(" ") === fields &&
    bytes.equals(Buffer.from(JSON.stringify(ordered(m)), "utf8")) &&
    m.format === "chief-engine-handoff.v1" && m.engine === ENGINE && m.upstream === UPSTREAM &&
    m.checkpoint === CHECKPOINT && version(m.floor) && compareVersions(m.floor, CHECKPOINT) <= 0 &&
    [m.adopted, m.standard, m.controller, m.checkpointHash, m.packageHash].every(digest) &&
    m.checkpointHash !== m.packageHash && Number.isSafeInteger(m.bytes) && m.bytes > 0 &&
    typeof m.published === "string" && Number.isFinite(Date.parse(m.published)) &&
    new Date(m.published).toISOString() === m.published && isolatedListing(listing, m.version));
  const keys = RELEASE_KEYS.filter(k => k.id === m.key);
  const rows = APPROVED.filter(r => r.version === m.version);
  requireVerified(rows.length === 1 && rows[0].controller === m.controller &&
    rows[0].standard === m.standard && rows[0].adopted === m.adopted && keys.length === 1);
  const k = keys[0];
  requireVerified((!k.through || (version(k.through) && compareVersions(m.version, k.through) <= 0)) &&
    (!k.expires || Date.parse(m.published) <= Date.parse(k.expires)));
  const key = createPublicKey({ key: Buffer.from(k.publicKey, "base64"), format: "der", type: "spki" });
  const sig = Buffer.from(signature.trim(), "base64");
  requireVerified(key.asymmetricKeyType === "ed25519" && sig.length === 64 && sig.toString("base64") === signature.trim() &&
    verify(null, bytes, key, sig));
  const prior = reviewDaily(priorBytes, priorSignature);
  requireVerified(prior.version === CHECKPOINT && prior.sha256 === m.checkpointHash &&
    (!prior.floor || compareVersions(prior.floor, m.floor) <= 0));
  const result = Object.freeze({
    version: m.version as string, packageHash: m.packageHash as string, bytes: m.bytes as number,
    checkpointHash: m.checkpointHash as string, signedFloor: m.floor as string,
    standard: m.standard as string, adopted: m.adopted as string, controller: m.controller as string,
    descriptorHash: createHash("sha256").update(bytes).digest("hex"),
  });
  ANALYZED.add(result);
  return result;
}
