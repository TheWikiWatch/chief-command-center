// Synthetic measurements only. The test issuer and nonce store grant no access.
import test from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import protocol from "../transfer/receipt.cjs";

const { compare, compareExact } = protocol;
const hash = value => createHash("sha256").update(value).digest("hex");
const frame = (domain, fields) => Buffer.from(
  [domain, ...Object.entries(fields).map(([k, v]) => k + "=" + v), ""].join("\n"));
const profiles = [".", "chief"];
const noGrants = hash(JSON.stringify({ domain: "chief.oauth.56.v1", grants: [], profiles }));
const noRoutes = hash(JSON.stringify({ domain: "chief.capabilities.56.v1", profiles, routes: [] }));
const held = fn => assert.throws(fn, /Receipt held for independent review/);

// Generate expected evidence first. Varying the issuer's fields also tests
// internal contradictions even when the applicant has the expected digest.
function sample({ version = 2, phase = "prepared", facts = {}, claimChanges = {}, changes = {} } = {}) {
  const tx = hash("transaction").slice(0, 32), challenge = hash("challenge");
  const scope = facts.scope ?? hash("scope"), observation = facts.observation ?? hash("measurement");
  const generation = "9007199254740993";
  const head = frame("chief.receipt.head.v1", {
    transaction: tx, generation, phase: "spent", seal: hash("seal"),
    reservation: hash("reservation"), intent: hash("intent"), spend: hash("spend"),
  });
  const configured = version === 2;
  const c = {
    transaction: tx, phase, owner: hash("account"), installation: hash("installation"),
    scope, observation, profiles: profiles.join(","), issuedMs: 1000, expiresMs: 3000,
    permissions: configured ? "verified-exact" : "verified-empty",
    previousConnectors: Number(configured), candidateConnectors: Number(configured), unresolved: 0,
    historical: hash("prior authority"), previous: hash("old connector"), candidate: hash("new connector"),
    oauth: configured ? hash("grants") : noGrants, capabilities: configured ? hash("routes") : noRoutes,
    ...facts,
  };
  const inventory = { domain: "chief.connector.inventory.v2", profiles: c.profiles.split(",") };
  if (!configured && facts.profiles) {
    c.oauth = hash(JSON.stringify({ domain: "chief.oauth.56.v1", grants: [], profiles: inventory.profiles }));
    c.capabilities = hash(JSON.stringify({ domain: "chief.capabilities.56.v1", profiles: inventory.profiles, routes: [] }));
  }
  for (const key of ["owner","installation","scope","historical","previous","candidate","oauth","capabilities"]) {
    inventory[key] = c[key];
  }
  c.inventory = hash(JSON.stringify(inventory, Object.keys(inventory).sort()));
  const claim = frame("chief.connector.exact.v2", { ...c, ...claimChanges });
  const expectedDigest = hash(claim);
  const packets = { launch: Buffer.from("launch"), evidence: Buffer.from("proof"), owner: Buffer.from("owner") };
  const receipt = frame("chief.receipt.first-start.v" + version, {
    transaction: tx, phase, challenge, scope, observation, issuedMs: 1000, expiresMs: 3000,
    issuedTicks: "621355968010000000", expiresTicks: "621355968030000000",
    generation, head: hash(head), profiles: c.profiles, inventory: c.inventory,
    previous: hash("cold data"), candidate: hash("package"), permissions: c.permissions,
    previousConnectors: c.previousConnectors, candidateConnectors: c.candidateConnectors,
    unresolved: c.unresolved, oauth: c.oauth, capabilities: c.capabilities,
    ...(configured ? { account: c.owner, installation: c.installation, continuity: expectedDigest } : {}),
    launch: hash(packets.launch), evidence: hash(packets.evidence), owner: hash(packets.owner), ...changes,
  });
  const expected = hash(receipt), latest = hash(head);
  let calls = 0;
  const witness = {
    expectedDigest(...args) { assert.deepEqual(args, [tx, phase, challenge]); return expected; },
    latestHead(...args) { assert.deepEqual(args, [tx]); return Buffer.from(head); },
    useChallengeOnce(...args) {
      assert.deepEqual(args, [tx, phase, challenge, expected, latest]);
      return ++calls === 1;
    },
  };
  const args = [Buffer.from(receipt), packets, tx, phase, challenge, scope, observation, 1000, witness];
  return { args, witness, exact: { claim: Buffer.from(claim), expectedDigest }, calls: () => calls };
}

test("Both receipt versions permit one stopped inspection per challenge", () => {
  for (const version of [1, 2]) for (const phase of ["prepared", "healthy"]) {
    const { args, exact, calls } = sample({ version, phase });
    const read = () => version === 1 ? compare(...args) : compareExact(...args, exact);
    const result = read();
    assert.equal(result.activation, "stop");
    assert.equal(result.generation, "9007199254740993");
    assert.ok(Object.isFrozen(result));
    held(read);
    assert.equal(calls(), 2);
  }
});

test("No version fallback, missing authority, substitute digest or self-approval", () => {
  const v1 = sample({ version: 1 }), v2 = sample();
  held(() => compare(...v2.args));
  held(() => compareExact(...v1.args, v2.exact));
  for (const exact of [undefined, null, true, {}, { ...v2.exact, accepted: true },
    { ...v2.exact, expectedDigest: hash("other") }, { ...v2.exact, claim: Buffer.from("other") },
    { ...v2.exact, get claim() { throw Error("should never run"); } }]) {
    held(() => compareExact(...v2.args, exact));
  }
  assert.equal(v1.calls() + v2.calls(), 0);
});

test("Exact inventory binds every connector commitment and forbids ambiguous or empty history", () => {
  const bad = [
    { permissions: "verified-empty" }, { previousConnectors: 0 }, { candidateConnectors: 2 }, { unresolved: 1 },
    { oauth: noGrants }, { capabilities: noRoutes }, { owner: hash("installation") },
    { owner: hash("scope") }, { installation: hash("measurement") }, { scope: hash("measurement") },
    { historical: "0".repeat(64) }, { previous: hash("new connector") },
    { capabilities: hash("grants") }, { profiles: "chief,." }, { profiles: ".,chief,chief" },
  ];
  for (const facts of bad) {
    const { args, exact, calls } = sample({ facts });
    held(() => compareExact(...args, exact));
    assert.equal(calls(), 0);
  }
  for (const key of ["transaction","phase","owner","installation","scope","observation","profiles",
    "issuedMs","expiresMs","permissions","previousConnectors","candidateConnectors","unresolved",
    "historical","previous","candidate","oauth","capabilities","inventory","extra"]) {
    const { args, exact, calls } = sample({ claimChanges: { [key]: hash("altered") } });
    held(() => compareExact(...args, exact));
    assert.equal(calls(), 0);
  }
});

test("Only exact access applies the stricter profile naming rule", () => {
  for (const profiles of ["-old,.,chief", ".,_old,chief", ".,a__b,chief"]) {
    const ordinary = sample({ version: 1, facts: { profiles } });
    assert.equal(compare(...ordinary.args).activation, "stop");
    const { args, exact } = sample({ facts: { profiles } });
    held(() => compareExact(...args, exact));
  }
  const named = sample({ facts: { profiles: ".,1_team,chief,default" } });
  held(() => compareExact(...named.args, named.exact));
  const allowed = sample({ facts: { profiles: ".,1_team,chief,team-2" } });
  assert.equal(compareExact(...allowed.args, allowed.exact).activation, "stop");
});

test("Exact receipts enforce identity, chronology, original packet bytes and the latest spent record", () => {
  for (const changes of [{ challenge: hash("prior") }, { account: hash("other") }, { installation: hash("other") },
    { continuity: hash("other") }, { issuedTicks: "621355968010000001" }, { head: hash("old") }]) {
    const { args, exact, calls } = sample({ changes });
    held(() => compareExact(...args, exact));
    assert.equal(calls(), 0);
  }
  for (const mutate of [
    a => { a[0][0] ^= 1; }, a => { a[1].evidence[0] ^= 1; },
    a => { a[7] = 999; }, a => { a[7] = 3000; },
    a => { a[8].expectedDigest = () => hash("other"); }, a => { a[8].useChallengeOnce = () => false; },
  ]) {
    const { args, exact } = sample();
    mutate(args);
    held(() => compareExact(...args, exact));
  }
});
