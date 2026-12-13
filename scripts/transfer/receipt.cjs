'use strict';
// Comparison only. The authenticated custodian and challenge history are external.
const {createHash} = require('node:crypto');
const {types} = require('node:util');
const need = ok => { if (!ok) throw new Error('Receipt held for independent review.'); };
const sha = data => createHash('sha256').update(data).digest('hex');
const hex = (s,n=64) => typeof s === 'string' && s.length === n &&
  !/[^a-f0-9]/.test(s) && /[1-9a-f]/.test(s);
const epoch = 621355968000000000n, maxMs = 253402300799999n;
const bytes = value => {
  need(Buffer.isBuffer(value) && value.length > 0 && value.length <= 65536);
  return Buffer.from(value);
};
const positive = (s,max=9223372036854775807n) => {
  need(s.length <= 19 && /^[1-9][0-9]*$/.test(s));
  const value = BigInt(s);
  need(value <= max);
  return value;
};
function frame(raw, domain, fields) {
  need(raw.every(c => c === 10 || (c >= 33 && c <= 126)));
  const lines = raw.toString('ascii').split('\n');
  const keys = fields.split(' ');
  need(lines.length === keys.length+2 && lines[0] === domain && lines.at(-1) === '');
  const data = Object.create(null);
  keys.forEach((key,i) => {
    const line = lines[i+1], prefix = key+'=';
    need(line.startsWith(prefix) && line.length > prefix.length && !line.includes('=',prefix.length));
    data[key] = line.slice(prefix.length);
  });
  return data;
}
function fieldsOf(input, keys) {
  need(input && !types.isProxy(input) &&
       (Object.getPrototypeOf(input) === Object.prototype || Object.getPrototypeOf(input) === null));
  const descriptors = Object.getOwnPropertyDescriptors(input);
  need(Reflect.ownKeys(descriptors).length === keys.length);
  const fields = Object.create(null);
  for (const key of keys) {
    const d = descriptors[key];
    need(Object.hasOwn(descriptors,key) && d.enumerable && Object.hasOwn(d, 'value'));
    fields[key] = d.value;
  }
  return fields;
}
function packetHashes(packets) {
  const keys = ['launch','evidence','owner'];
  const hashes = fieldsOf(packets, keys);
  for (const key of keys) hashes[key] = sha(bytes(hashes[key]));
  return hashes;
}
function roster(p) {
  const profiles = p.profiles.split(',');
  need(profiles.length <= 256 && profiles.includes('.') && profiles.includes('chief') &&
       !profiles.includes('default') && profiles.every((v,i) =>
         (v === '.' || /^[a-z0-9_-]{1,64}$/.test(v)) && (!i || profiles[i-1] < v)));
  // Exact canonical domains and ASCII key order from the existing first-start comparison.
  return {
    profiles,
    emptyOAuth: sha(JSON.stringify({domain:'chief.oauth.56.v1', grants:[], profiles})),
    emptyCapabilities: sha(JSON.stringify({domain:'chief.capabilities.56.v1', profiles, routes:[]}))
  };
}
function empty(p) {
  const r = roster(p);
  need(p.permissions === 'verified-empty' && p.previousConnectors === '0' &&
       p.candidateConnectors === '0' && p.unresolved === '0' &&
       p.oauth === r.emptyOAuth && p.capabilities === r.emptyCapabilities);
}

// Both inputs come from an authenticated custodian. The caller must validate
// the issuer and retain the original lease through the witness's atomic check.
function readExact(exact) {
  const {claim, expectedDigest} = fieldsOf(exact, ['claim','expectedDigest']);
  const raw = bytes(claim);
  need(hex(expectedDigest) && sha(raw) === expectedDigest);
  const data = frame(raw, 'chief.connector.exact.v2',
    'transaction phase owner installation scope observation profiles issuedMs expiresMs permissions '+
    'previousConnectors candidateConnectors unresolved historical previous candidate oauth capabilities inventory');
  return {data, expectedDigest};
}
function configured(p, exact) {
  const c = exact.data;
  need(p.permissions === 'verified-exact' && p.previousConnectors === '1' &&
       p.candidateConnectors === '1' && p.unresolved === '0' &&
       p.continuity === exact.expectedDigest && p.account === c.owner &&
       hex(c.owner) && hex(c.installation) &&
       new Set([c.owner,c.installation,c.scope,c.observation]).size === 4);
  // previous and candidate in this claim describe connector evidence. The
  // startup classifier independently checks the cold state and package.
  for (const key of ['transaction','phase','installation','scope','observation','profiles',
    'issuedMs','expiresMs','permissions','previousConnectors','candidateConnectors',
    'unresolved','oauth','capabilities','inventory']) need(p[key] === c[key]);
  const commitments = [c.historical,c.previous,c.candidate,c.oauth,c.capabilities,c.inventory];
  need(commitments.every(v => hex(v)) && new Set(commitments).size === commitments.length);
  const {profiles, emptyOAuth, emptyCapabilities} = roster(p);
  need(profiles.every(v => v === '.' || (/^[a-z0-9][a-z0-9_-]{0,63}$/.test(v) && !v.includes('__'))));
  need(c.oauth !== emptyOAuth && c.capabilities !== emptyCapabilities);
  // Compact sorted-key ASCII JSON. The only non-hex values are the domain
  // and the restricted, ordered profile names checked by roster().
  need(c.inventory === sha(JSON.stringify({
    candidate:c.candidate, capabilities:c.capabilities, domain:'chief.connector.inventory.v2',
    historical:c.historical, installation:c.installation, oauth:c.oauth, owner:c.owner,
    previous:c.previous, profiles, scope:c.scope
  })));
}

function check(receipt, packets, transaction, phase, challenge, scope, observation, nowUnixMs, witness, exact) {
  need(hex(transaction,32) && (phase === 'prepared' || phase === 'healthy') && hex(challenge) &&
       hex(scope) && hex(observation) && Number.isSafeInteger(nowUnixMs) &&
       nowUnixMs > 0 && BigInt(nowUnixMs) <= maxMs);
  const raw = bytes(receipt), hashes = packetHashes(packets);
  // No candidate material or calculated digest reaches either independent lookup.
  const expected = witness.expectedDigest(transaction,phase,challenge);
  need(hex(expected));
  const latest = bytes(witness.latestHead(transaction));
  const digest = sha(raw), headDigest = sha(latest);
  need(digest === expected);
  const h = frame(latest,'chief.receipt.head.v1','transaction generation phase seal reservation intent spend');
  const p = frame(raw, exact ? 'chief.receipt.first-start.v2' : 'chief.receipt.first-start.v1',
    'transaction phase challenge scope observation issuedMs expiresMs issuedTicks expiresTicks generation head profiles '+
    'inventory previous candidate permissions previousConnectors candidateConnectors unresolved oauth capabilities '+
    (exact ? 'account installation continuity ' : '') + 'launch evidence owner');
  need(h.transaction === transaction && h.phase === 'spent' && h.generation === p.generation &&
       [h.seal,h.reservation,h.intent,h.spend,p.inventory,p.previous,p.candidate].every(v => hex(v)));
  positive(p.generation);
  need(p.transaction === transaction && p.phase === phase && p.challenge === challenge &&
       p.scope === scope && p.observation === observation && p.head === headDigest);
  const start = positive(p.issuedMs,maxMs), end = positive(p.expiresMs,maxMs);
  need(start <= BigInt(nowUnixMs) && BigInt(nowUnixMs) < end &&
       p.issuedTicks === String(epoch + start * 10000n) &&
       p.expiresTicks === String(epoch + end * 10000n));
  if (exact) configured(p,exact);
  else empty(p);
  need(p.launch === hashes.launch && p.evidence === hashes.evidence && p.owner === hashes.owner);
  // Atomic, durable replay and latest-head check under the original independent lease.
  need(witness.useChallengeOnce(transaction,phase,challenge,digest,headDigest) === true);
  return Object.freeze({activation:'stop',digest,headDigest,generation:p.generation,
    issuedTicks:p.issuedTicks,expiresTicks:p.expiresTicks});
}
// Protocol selection is explicit. Never infer it from an applicant's frame,
// retry another reader on failure or let a missing claim select the empty path.
function compare(receipt, packets, transaction, phase, challenge, scope, observation, nowUnixMs, witness) {
  return check(receipt, packets, transaction, phase, challenge, scope, observation, nowUnixMs, witness, null);
}
function compareExact(receipt, packets, transaction, phase, challenge, scope, observation, nowUnixMs, witness, exact) {
  return check(receipt, packets, transaction, phase, challenge, scope, observation, nowUnixMs, witness, readExact(exact));
}
module.exports = Object.freeze({compare, compareExact});
