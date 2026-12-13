'use strict';
// Synchronous comparison under a pre-existing, independently authenticated
// lease. Keep this interface private to the controller. No launch or recovery.
const {types} = require('node:util');
const {compare, compareExact} = require('./receipt.cjs');

const ticketKeys = ['transaction','phase','challenge','scope','observation','issuedMs','expiresMs','connectors'];
const extraKeys = ['profiles','inventory','previous','candidate','oauth','capabilities'];
const packets = ['launch','evidence','owner'];
const need = ok => { if (!ok) throw Error('Independent startup comparison unavailable.'); };
const hex = (s,n=64) => typeof s === 'string' && s.length === n &&
  !/[^a-f0-9]/.test(s) && /[a-f1-9]/.test(s);

// Do not run getters or interpret any additional caller-supplied instructions.
function snapshot(input, keys) {
  need(input && !types.isProxy(input) && (Object.getPrototypeOf(input) === Object.prototype ||
       Object.getPrototypeOf(input) === null));
  const descriptors = Object.getOwnPropertyDescriptors(input);
  need(Reflect.ownKeys(descriptors).length === keys.length);
  const result = Object.create(null);
  for (const key of keys) {
    const d = descriptors[key];
    need(Object.hasOwn(descriptors,key) && d.enumerable && Object.hasOwn(d,'value'));
    result[key] = d.value;
  }
  return result;
}
function copy(raw) {
  need(!types.isProxy(raw) && Buffer.isBuffer(raw) && raw.length > 0 && raw.length <= 65536);
  return Buffer.from(raw);
}
function validWindow(q) {
  const now = Date.now();
  need(Number.isSafeInteger(q.issuedMs) && Number.isSafeInteger(q.expiresMs) && q.issuedMs > 0 &&
       q.issuedMs <= now && now < q.expiresMs && q.expiresMs <= 253402300799999);
}

function inspect(holder, observe, received, attestExact) {
  const lease = holder.lease();
  need(hex(lease));
  // The holder selects its own transaction and phase, verifies the spent
  // record, measures under lock and persists this fresh challenge.
  const q = snapshot(holder.issueChallenge(),ticketKeys);
  const {transaction,phase,challenge,scope,observation,issuedMs,expiresMs,connectors} = q;
  need(hex(transaction,32) && (phase === 'prepared' || phase === 'healthy') &&
       hex(challenge) && hex(scope) && hex(observation) && (connectors === '' || hex(connectors)));
  const configured = connectors !== '';
  const checkpoint = Object.freeze({transaction,phase,challenge,observation});
  function live() {
    need(holder.lease() === lease);
    validWindow(q);
  }
  function recheck() {
    live();
    const fresh = snapshot(holder.recheckChallenge(transaction,phase,challenge),ticketKeys);
    need(ticketKeys.every(k => q[k] === fresh[k]));
    live();
  }
  recheck();
  // Only the holder's nonce reaches the observer. The observer must measure
  // its own scope, window, account and permissions without copying the ticket.
  const observed = observe(challenge);
  const keys = [...ticketKeys,...extraKeys,'packets'];
  const m = snapshot(observed,keys);
  need(ticketKeys.every(k => m[k] === q[k]) && typeof m.profiles === 'string' &&
       extraKeys.slice(1).every(k => hex(m[k])) && (!configured || connectors === m.inventory));
  const packet = snapshot(m.packets,packets);
  for (const k of packets) packet[k] = copy(packet[k]);
  function unchanged() {
    const next = snapshot(observed,keys);
    need(keys.every(k => m[k] === next[k]));
    const data = snapshot(next.packets,packets);
    need(packets.every(k => packet[k].equals(copy(data[k]))));
    live();
  }
  recheck();
  const wire = copy(received(checkpoint));
  const exact = configured ? attestExact(checkpoint) : null;
  if (configured) need(exact);
  // The strict reader validates the whole frame and the claim inventory.
  // Also bind the receipt's prior cold state and target package to startup.
  const lines = wire.toString('latin1').split('\n');
  for (const key of [...extraKeys,'issuedMs','expiresMs']) need(lines.includes(key + '=' + m[key]));
  let attempted = false, used = false;
  const reference = {
    expectedDigest: (tx,p,n) => holder.expectedDigest(tx,p,n),
    latestHead: tx => holder.latestHead(tx),
    useChallengeOnce(tx,p,n,digest,headDigest) {
      need(!attempted && tx === transaction && p === phase && n === challenge);
      attempted = true;
      recheck();
      unchanged();
      // Only this call may consume the challenge. Revalidate all fields,
      // revocation, authority and lease atomically on the independent host.
      used = holder.useChallengeOnce(tx,p,n,digest,headDigest,scope,observation,
        issuedMs,expiresMs,connectors) === true;
      return used;
    }
  };
  unchanged();
  const args = [wire,packet,transaction,phase,challenge,scope,observation,Date.now(),reference];
  const result = configured ? compareExact(...args,exact) : compare(...args);
  need(used && result.activation === 'stop');
  unchanged();
  return result;
}

function compareHeld(holder, observe, received, attestExact) {
  try { return inspect(holder,observe,received,attestExact); }
  catch { throw Error('Startup remains stopped pending independent review.'); }
}
module.exports = Object.freeze({compareHeld});
