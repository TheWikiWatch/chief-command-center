// In-memory holder only. No issuer keys, live data, deployment or activation.
import test from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import adapter from "../transfer/held-start.cjs";

const sha = s => createHash("sha256").update(s).digest("hex");
const wire = (domain, fields) =>
  Buffer.from([domain, ...Object.entries(fields).map(([k,v]) => k + "=" + v), ""].join("\n"));
const ticks = ms => (621355968000000000n + 10000n * BigInt(ms)).toString();
const held = fn => assert.throws(fn, /Startup remains stopped/);

function example(configured) {
  const transaction = sha("transaction").slice(0,32), phase = "healthy", challenge = sha("issued challenge");
  const scope = sha("scope"), observation = sha("observation"), profiles = [".","chief"];
  const issuedMs = Date.now() - 1000, expiresMs = issuedMs + 60000;
  const owner = sha("account"), installation = sha("installation");
  const oauth = configured ? sha("grant") :
    sha(JSON.stringify({domain:"chief.oauth.56.v1",grants:[],profiles}));
  const capabilities = configured ? sha("routes") :
    sha(JSON.stringify({domain:"chief.capabilities.56.v1",profiles,routes:[]}));
  const source = {historical:sha("historical"), previous:sha("old route"), candidate:sha("new route")};
  const facts = {domain:"chief.connector.inventory.v2",owner,installation,scope,profiles,...source,oauth,capabilities};
  const inventory = configured ? sha(JSON.stringify(facts,Object.keys(facts).sort())) : sha("verified empty");
  const connectors = configured ? inventory : "";
  const ticket = {transaction,phase,challenge,scope,observation,issuedMs,expiresMs,connectors};
  const permissions = {
    permissions:configured ? "verified-exact" : "verified-empty",
    previousConnectors:Number(configured),candidateConnectors:Number(configured),unresolved:0,
  };
  const claim = wire("chief.connector.exact.v2",{
    transaction,phase,owner,installation,scope,observation,profiles:profiles.join(","),issuedMs,expiresMs,
    ...permissions,...source,oauth,capabilities,inventory,
  });
  const exact = {claim,expectedDigest:sha(claim)};
  const packets = {launch:Buffer.from("launch"),evidence:Buffer.from("proof"),owner:Buffer.from("owner")};
  const measured = {...ticket,profiles:profiles.join(","),inventory,previous:sha("cold"),candidate:sha("package"),
    oauth,capabilities,packets};
  const generation = "9007199254740993";
  const head = wire("chief.receipt.head.v1",{
    transaction,generation,phase:"spent",seal:sha("seal"),reservation:sha("reservation"),
    intent:sha("intent"),spend:sha("spend"),
  });
  const receipt = wire("chief.receipt.first-start.v" + (configured ? 2 : 1),{
    transaction,phase,challenge,scope,observation,issuedMs,expiresMs,issuedTicks:ticks(issuedMs),
    expiresTicks:ticks(expiresMs),generation,head:sha(head),profiles:measured.profiles,inventory,
    previous:measured.previous,candidate:measured.candidate,...permissions,oauth,capabilities,
    ...(configured ? {account:owner,installation,continuity:exact.expectedDigest} : {}),
    launch:sha(packets.launch),evidence:sha(packets.evidence),owner:sha(packets.owner),
  });
  const digest = sha(receipt), expected = [transaction,phase,challenge];
  const counts = {issued:0,observed:0,claims:0,consumed:0};
  const holder = {
    lease:()=>sha("retained lease"),
    issueChallenge(...args) { assert.deepEqual(args,[]); counts.issued++; return {...ticket}; },
    recheckChallenge(...args) { assert.deepEqual(args,expected); return {...ticket}; },
    expectedDigest(...args) { assert.deepEqual(args,expected); return digest; },
    latestHead(tx) { assert.equal(tx,transaction); return Buffer.from(head); },
    useChallengeOnce(...args) {
      assert.deepEqual(args,[...expected,digest,sha(head),scope,observation,issuedMs,expiresMs,connectors]);
      return ++counts.consumed === 1;
    },
  };
  const observe = (...args) => {
    counts.observed++;
    assert.deepEqual(args,[challenge]);
    return measured;
  };
  const received = q => {
    assert.ok(Object.isFrozen(q));
    assert.deepEqual(q,{transaction,phase,challenge,observation});
    return Buffer.from(receipt);
  };
  const attest = () => { counts.claims++; return exact; };
  const inspect = () => adapter.compareHeld(holder,observe,received,attest);
  return {inspect,holder,counts,ticket,measured,exact};
}

for (const configured of [false,true]) {
  const version = configured ? "v2" : "v1";
  test(version + " binds the holder challenge and consumes all ten fields once", () => {
    const {inspect,counts} = example(configured);
    assert.equal(inspect().activation,"stop");
    assert.deepEqual(counts,{issued:1,observed:1,claims:Number(configured),consumed:1});
    held(inspect);
    assert.equal(counts.consumed,2);
  });
  test(version + " cannot generate its own challenge or proceed with a changed ticket or lease", () => {
    for (const change of [
      x => { x.holder.issueChallenge = () => null; },
      x => { x.holder.issueChallenge = () => { throw Error("custody lost"); }; },
      x => { x.ticket.challenge = "0".repeat(64); },
      x => { x.ticket.expiresMs = Date.now(); },
      x => { x.holder.recheckChallenge = () => ({...x.ticket,scope:sha("other")}); },
      x => { x.holder.lease = () => x.counts.issued ? sha("other") : sha("first"); },
    ]) {
      const x = example(configured);
      change(x);
      held(x.inspect);
      assert.equal(x.counts.observed + x.counts.consumed,0);
    }
  });
  test(version + " rejects conflicting observations and uncertain consumption", () => {
    for (const key of ["scope","challenge","observation","issuedMs","expiresMs","connectors","previous","candidate","inventory"]) {
      const x = example(configured);
      const prior = x.measured[key];
      x.measured[key] = typeof prior === "number" ? prior + 1 : sha("other");
      held(x.inspect);
      assert.equal(x.counts.consumed,0);
    }
    const x = example(configured);
    x.holder.lease = () => sha(x.counts.consumed ? "released" : "retained");
    held(x.inspect);
    assert.equal(x.counts.consumed,1);
  });
}

test("The spent authorization must agree with the observed access mode and exact claim", () => {
  for (const configured of [true,false]) {
    const x = example(configured);
    x.ticket.connectors = x.measured.connectors = configured ? "" : x.measured.inventory;
    held(x.inspect);
    assert.equal(x.counts.consumed,0);
  }
  const x = example(true);
  x.exact.expectedDigest = sha("unrelated");
  held(x.inspect);
  assert.equal(x.counts.consumed,0);
});
