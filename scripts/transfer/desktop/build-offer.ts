// Offline, in-process input to an independent release review. No command line,
// signer, storage, feed writes, enrollment, registration or activation here.
import { createHash } from "node:crypto";
import { APPROVED } from "./managed-releases";
import { RELEASE_KEYS } from "./release-key";
import { compareVersions } from "./updater";
import { newestRelease, type GithubRelease } from "./release-source";
import { authenticated, CHECKPOINT, digest, isolatedListing, reviewDaily, reviewOffer, SUBJECT, version, type Transfer } from "./offer";
import { decide, type Observer } from "./eligibility";
import { DAILY, ENGINE, UPSTREAM } from "./offer-pins";

// The release reviewer supplies this immutable measurement separately from
// the proposed files, after checking trust, identity, provenance and recovery.
export type Review = Readonly<{
  version: string; key: string; published: string; floor: string;
  packageHash: string; bytes: number; checkpointDescription: string;
  controller: string; standard: string; adopted: string; engine: string; upstream: string;
}>;
// Supply fresh readers under continuous custody. Never reopen an unchecked path.
type Media = Readonly<{ name: string; chunks: Iterable<Buffer> }>;
export type Input = Readonly<{
  review: Review; now: number; observedFloor: string;
  daily: Media; candidate: Media; description: Buffer; signature: string;
}>;
export type Catalog = Readonly<{
  previousLatest: string; latest: GithubRelease; firstPage: readonly GithubRelease[];
}>;
export type Signed = Readonly<{ description: Buffer; signature: string; catalog: Catalog }>;

function requireMatch(condition: unknown): asserts condition {
  if (!condition) throw new Error("Keep the signed daily release. Verify the handoff and both packages.");
}
const sha = (b: Buffer) => createHash("sha256").update(b).digest("hex");
const file = (v: string) => "ChiefCommandCenter-" + v + ".msix";
const time = (s: string) => typeof s === "string" && Number.isFinite(Date.parse(s)) && new Date(s).toISOString() === s;
const canonical = (v: object) => Buffer.from(JSON.stringify(v, Object.keys(v).sort()));
const strictSignature = (s: string) =>
  typeof s === "string" && /^[A-Za-z0-9+/]{86}==\n?$/.test(s) && Buffer.from(s, "base64").toString("base64") === s.trimEnd();

function frozenFields(value: object, fields: string) {
  requireMatch(Object.isFrozen(value) && Object.getPrototypeOf(value) === Object.prototype);
  const names = fields.split(" ");
  requireMatch(Reflect.ownKeys(value).length === names.length);
  for (const key of names) {
    const d = Object.getOwnPropertyDescriptor(value, key);
    requireMatch(d?.enumerable && "value" in d);
  }
}

function measure(media: Media, v: string, bytes: number, pin: string) {
  requireMatch(media.name === file(v) && digest(pin) && Number.isSafeInteger(bytes) && bytes > 0);
  const hash = createHash("sha256");
  let n = 0;
  for (const chunk of media.chunks) {
    requireMatch(Buffer.isBuffer(chunk) && chunk.length > 0 && chunk.buffer instanceof ArrayBuffer && chunk.length <= bytes - n);
    hash.update(chunk);
    n += chunk.length;
  }
  requireMatch(media.name === file(v) && n === bytes && hash.digest("hex") === pin);
}

function policy(r: Review, observedFloor: string, now: number) {
  requireMatch(Object.isFrozen(r) && DAILY.version === CHECKPOINT && version(r.version) && compareVersions(r.version, CHECKPOINT) > 0);
  requireMatch(r.engine === ENGINE && r.upstream === UPSTREAM && version(r.floor) && compareVersions(r.floor, CHECKPOINT) <= 0 &&
    (observedFloor === "" || version(observedFloor) && compareVersions(observedFloor, r.floor) <= 0));
  const pins = [r.packageHash, r.checkpointDescription, DAILY.sha256, r.controller, r.standard, r.adopted];
  requireMatch(pins.every(digest) && new Set(pins).size === pins.length);
  const rows = APPROVED.filter(row => row.version === r.version);
  requireMatch(rows.length === 1 && rows[0].controller === r.controller && rows[0].standard === r.standard && rows[0].adopted === r.adopted);
  const keys = RELEASE_KEYS.filter(k => k.id === r.key);
  requireMatch(typeof r.key === "string" && /^[A-Za-z0-9_.-]{1,128}$/.test(r.key) && keys.length === 1);
  const k = keys[0];
  requireMatch(time(r.published) && Number.isSafeInteger(now) && Date.parse(r.published) <= now &&
    (!k.expires || Date.parse(r.published) <= Date.parse(k.expires)) &&
    (!k.through || version(k.through) && compareVersions(r.version, k.through) <= 0));
}

function build(input: Input) {
  const { review, now, observedFloor, signature } = input;
  frozenFields(review, "version key published floor packageHash bytes checkpointDescription controller standard adopted engine upstream");
  const r = Object.freeze({ ...review });
  policy(r, observedFloor, now);
  requireMatch(strictSignature(signature) && Buffer.isBuffer(input.description) && input.description.length < 1024 * 1024);
  const previous = Buffer.from(input.description);
  requireMatch(sha(previous) === r.checkpointDescription);
  const daily = reviewDaily(previous, signature);
  const raw = JSON.parse(previous.toString("utf8"));
  // The reviewed distributor writes pretty JSON with exactly one final LF.
  requireMatch(previous.equals(Buffer.from(JSON.stringify(raw, null, 2) + "\n")) &&
    time(raw.published) && Date.parse(raw.published) <= Date.parse(r.published) &&
    daily.version === CHECKPOINT && daily.sha256 === DAILY.sha256 && daily.bytes === DAILY.bytes &&
    (!daily.floor || compareVersions(daily.floor, r.floor) <= 0));
  measure(input.daily, CHECKPOINT, DAILY.bytes, DAILY.sha256);
  measure(input.candidate, r.version, r.bytes, r.packageHash);
  policy(r, input.observedFloor, input.now);
  requireMatch(input.review === review && input.observedFloor === observedFloor && input.now === now &&
    input.signature === signature && previous.equals(input.description));
  const description = canonical({
    format: "chief-engine-handoff.v1", checkpoint: CHECKPOINT, checkpointHash: DAILY.sha256,
    version: r.version, bytes: r.bytes, packageHash: r.packageHash, floor: r.floor, published: r.published,
    key: r.key, engine: ENGINE, upstream: UPSTREAM, controller: r.controller, standard: r.standard, adopted: r.adopted,
  });
  const assets = Object.freeze([SUBJECT, SUBJECT + ".sig", file(r.version)].map(name => Object.freeze({ name })));
  const listing = Object.freeze({ tag_name: "v" + r.version, prerelease: true, draft: false, assets });
  requireMatch(isolatedListing(listing, r.version) && description.length < 65536);
  return { previous, signature, description, listing, target: r.version };
}

// The only output intended for a separate signer is the exact description.
// The listing is a projection for the review harness, never an upload action.
export function describe(input: Input) {
  const { listing, description } = build(input);
  return Object.freeze({ activation: "stop" as const, listing, description, digest: sha(description) });
}

function catalogEntry(catalog: Catalog, target: string) {
  const { previousLatest, latest, firstPage } = catalog;
  requireMatch(version(previousLatest) && compareVersions(previousLatest, CHECKPOINT) <= 0 &&
    latest.tag_name === "v" + previousLatest && latest.draft === false && latest.prerelease === false &&
    Array.isArray(firstPage) && firstPage.length > 1 && firstPage.length <= 100);
  const rows = new Map<string, GithubRelease>();
  const names = (r: GithubRelease) => {
    requireMatch(Array.isArray(r.assets));
    const values = r.assets.map(a => a.name);
    requireMatch(new Set(values.map(v => v.toLowerCase())).size === values.length);
    return values;
  };
  for (const row of firstPage) {
    requireMatch(typeof row.tag_name === "string" && !rows.has(row.tag_name));
    rows.set(row.tag_name, row);
    const assets = names(row);
    if (row.tag_name !== "v" + target) {
      requireMatch(!assets.some(a => [SUBJECT, SUBJECT + ".sig", file(target)].some(n => n.toLowerCase() === a.toLowerCase())));
    }
    if (!row.draft && assets.includes("release.json")) {
      const v = row.tag_name.slice(1);
      requireMatch(row.tag_name === "v" + v && version(v) && compareVersions(v, CHECKPOINT) <= 0 &&
        assets.includes("release.json.sig") && assets.includes(file(v)));
    }
  }
  const primary = rows.get(latest.tag_name);
  requireMatch(primary && primary.draft === false && primary.prerelease === false &&
    names(latest).includes("release.json") && JSON.stringify(names(primary).sort()) === JSON.stringify(names(latest).sort()));
  // Match the actual 20-entry Early Updates selector and require the signed
  // checkpoint to remain available to the 100-entry history scanner.
  requireMatch(newestRelease(firstPage.slice(0, 20))?.tag_name === "v" + CHECKPOINT);
  const entry = rows.get("v" + target);
  requireMatch(entry && entry.draft === false && entry.prerelease === true && Array.isArray(entry.assets));
  const listing = { tag_name: entry.tag_name, draft: entry.draft, prerelease: entry.prerelease, assets: names(entry).map(name => ({ name })) };
  requireMatch(isolatedListing(listing, target));
  return listing;
}

// Rebuild from an independent review and fresh package streams. A previous
// successful comparison, local pathname or cached updater record is insufficient.
export function validate(input: Input, signed: Signed): Transfer {
  const { description, signature, catalog } = signed;
  requireMatch(Buffer.isBuffer(description) && description.length < 65536 && strictSignature(signature));
  const copy = Buffer.from(description);
  const snapshot = JSON.stringify(catalog);
  const checked = build(input);
  requireMatch(copy.equals(checked.description) && copy.equals(description) && signed.description === description &&
    signed.signature === signature && signed.catalog === catalog && JSON.stringify(catalog) === snapshot);
  const listing = catalogEntry(catalog, checked.target);
  const result = reviewOffer(listing, copy, signature, checked.previous, checked.signature);
  requireMatch(authenticated(result) && result.descriptorHash === sha(copy));
  return result;
}

// Registration and recovery are outside this interface. The authenticated
// owner supplies independent permission evidence under the same observation
// lease. A missing grant or a comparison reconstructed from the listing cannot
// establish continuity. The signed description contains no owner evidence.
type Comparison = Readonly<{
  nonce: string; request: string; cold: string; owner: "standard" | "adopted";
  mode: "verified-exact" | "verified-empty"; inventory: string;
}>;
export type Access = Readonly<{
  expected: (nonce: string, request: string) => Comparison;
  measure: (nonce: string, request: string) => Comparison;
}>;

export function inspect(input: Input, signed: Signed, observe: Observer, access?: Access) {
  const stop = (route: string, target = "") => Object.freeze({ activation: "stop" as const, route, target });
  try {
    const offer = validate(input, signed);
    const result = decide(offer, "inspect", (nonce, at) => {
      const state = observe(nonce, at);
      if (state.previous?.app.version !== CHECKPOINT || state.continuity !== "exact") return state;
      requireMatch(access);
      const before = JSON.stringify(state);
      const approved = access.expected(nonce, offer.descriptorHash);
      const current = access.measure(nonce, offer.descriptorHash);
      for (const claim of [approved, current]) {
        frozenFields(claim, "nonce request cold owner mode inventory");
        requireMatch(claim.nonce === nonce && claim.request === offer.descriptorHash &&
          claim.cold === state.snapshot && claim.owner === state.owner && digest(claim.inventory) &&
          (claim.mode === "verified-exact" || claim.mode === "verified-empty"));
      }
      requireMatch(approved !== current && approved.mode === current.mode &&
        approved.inventory === current.inventory && JSON.stringify(state) === before);
      return state;
    });
    return ["review-clean-daily", "review-daily-hop", "prepare-cold"].includes(result.route)
      ? stop(result.route, result.target) : stop("hold");
  } catch { return stop("hold"); }
}
