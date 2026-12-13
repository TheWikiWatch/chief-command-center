import assert from "node:assert/strict";
import test from "node:test";
import { EventEmitter } from "node:events";
import crypto from "node:crypto";
import path from "node:path";
import { types } from "node:util";
import { review } from "./desktop-review.mjs";

// This allowlist loader cannot import the shell's dependencies through Node.
// The tests never call Electron, start a service or load an engine.
function evaluate(code, imports = {}, proc = {}, unexpected = () => {}) {
  const modules = new Map(Object.entries(imports));
  const load = id => {
    if (modules.has(id)) return modules.get(id);
    if (!id.startsWith("./") || !code.has(id.slice(2))) {
      unexpected(id);
      throw new Error("Unexpected review import");
    }
    const module = { exports: {} };
    modules.set(id, module.exports);
    const run = new Function("module", "exports", "require", "process", "fetch", code.get(id.slice(2)));
    run(module, module.exports, load, proc, () => { throw new Error("Network unavailable"); });
    modules.set(id, module.exports);
    return module.exports;
  };
  return load;
}

function deferred() {
  let resolve, reject;
  const promise = new Promise((ok, fail) => { resolve = ok; reject = fail; });
  return { promise, resolve, reject };
}
const turn = () => new Promise(resolve => setImmediate(resolve));

export function checkDesktop(options) {
  const code = review(options);

  test("managed desktop typechecks independently and leaves release tooling out", () => {
    assert.equal(code.size, 47);
    assert(!code.has("build-offer") && !code.has("offer-pins"));
    assert(code.has("held-start.cjs") && code.has("receipt.cjs"));
    const load = evaluate(code);
    const rows = load("./managed-releases").APPROVED;
    assert(Object.isFrozen(rows));
    assert.deepEqual(rows, []);
    assert.equal(load("./managed-custody").openCustody(), null);
  });

  test("a laboratory witness cannot satisfy the application measurement domain", () => {
    // Isolate the measurement comparison. The upstream decision double always
    // holds and the witness never grants authority in either namespace.
    const nonce = "a".repeat(64), offer = { descriptorHash: "b".repeat(64) };
    const load = evaluate(code, {
      "node:crypto": crypto, "node:path": path, "./store": {},
      "./offer": {
        authenticated: value => value === offer,
        digest: value => /^[a-f0-9]{64}$/.test(value),
      },
      "./eligibility": { firstStart(_offer, observe) {
        observe(nonce, "first-start");
        return { decision: { route: "hold", reason: "review required" } };
      } },
    });
    const { classify } = load("./first-start");
    const { canonical, sha } = load("./managed-approval");
    const issuedAt = Date.now() - 1000, expiresAt = issuedAt + 60000;
    const desktop = { settings: {}, problem: "", mode: "standard" };
    const shared = { state: { nonce }, local: "", user: "", blank: null, permissions: null, unresolved: [], packet: null };
    for (const domain of ["chief.first-start.observation.v1", "chief.first-start.synthetic.v1"]) {
      const digest = sha(canonical({ domain, nonce, at: "first-start", offer: offer.descriptorHash,
        issuedAt, expiresAt, desktop, ...shared }));
      const result = classify(offer, "first-start", {
        witness: () => ({ issuedAt, expiresAt, digest }),
        inspect: () => ({ ...shared, store: { value: {}, problem: "", startup53: "standard" } }),
      });
      assert.equal(result.activation, "stop");
      assert.equal(result.route, domain.endsWith("observation.v1") ? "hold" : "verify-measurement");
    }
  });

  test("consumed holder measurements must be exact plain data on every read", () => {
    // Exercise the compiled entry and its final package recheck. Stub only
    // the already-verified observation and the desktop's read-only inputs.
    const hash = s => crypto.createHash("sha256").update(s).digest("hex");
    const now = Date.now(), version = "0.99.1";
    const data = Buffer.from("desktop");
    const packet = { launch: Buffer.from("a"), evidence: Buffer.from("b"), owner: Buffer.from("c") };
    const transfer = { version, descriptorHash: hash("offer"), packageHash: hash("package") };
    class Store {
      value = { lastVersion: "0.1.56" };
      problem = "";
      startup53 = "standard";
    }
    const routes = ["inspect-prepared", "inspect-healthy", "inspect-publication"];
    for (const connectors of ["", hash("inventory")]) for (const route of routes) {
      const split = route === "inspect-publication";
      const phase = route === "inspect-prepared" ? "prepared" : "healthy";
      const first = {
        transaction: "a".repeat(32), phase, challenge: hash("nonce"), digest: hash("receipt"),
        headDigest: hash("head"), scope: hash("scope"), observation: hash("observation"),
        issuedMs: now - 1000, expiresMs: now + 60000, connectors,
      };
      const expected = Object.freeze({ ...first, lease: hash("lease"), offer: transfer.descriptorHash,
        packageHash: transfer.packageHash, desktopHash: hash(data), dispatchRecorded: false });
      const recorded = Object.freeze({ ...expected, dispatchRecorded: true });
      const load = evaluate(code, {
        "node:crypto": crypto, "node:path": path, "node:util": { types },
        "node:fs": { readFileSync: () => data },
        electron: { app: { getVersion: () => version, isPackaged: true, getAppPath: () => "fixture" } },
        "./paths": { resolvePaths: () => ({ appDir: "fixture" }) }, "./store": { Store },
        "./offer": { authenticated: value => value === transfer },
        "./inspect-held-start": { inspectHeldStart(_offer, owner, holder) {
          owner.inspect(first.challenge, "first-start");
          holder.useChallengeOnce(...Object.values(first));
          return { activation: "stop", route };
        } },
      }, { windowsStore: true, platform: "win32", env: { LOCALAPPDATA: "local", USERPROFILE: "user" } });
      const { inspect, take } = load("./entry-gate");
      let traps = 0, consumed = 0, current;
      const trap = () => { traps++; throw new Error("Unexpected access to untrusted data"); };
      const channel = {
        transfer, current: nonce => { assert.equal(nonce, first.challenge); return current; },
        holder: { lease: () => expected.lease, useChallengeOnce: () => { consumed++; return true; } },
        custodian: { inspect: () => ({ local: "local", user: "user", packet, store: new Store() }) },
      };
      const hold = /verified transfer/;
      current = Object.freeze(Object.fromEntries(Object.entries(expected).reverse()));
      const entry = inspect(channel);
      const confirm = take(entry, entry.paths, entry.store);
      assert.throws(() => take(entry, entry.paths, entry.store), hold);
      current = Object.assign(Object.create(null), expected);
      confirm(packet, split, "clear");
      const revoked = Proxy.revocable({ ...expected }, {});
      revoked.revoke();
      const proxy = new Proxy({ ...expected }, {
        get: trap, getPrototypeOf: trap, ownKeys: trap, getOwnPropertyDescriptor: trap,
      });
      const bad = [
        { ...expected, extra: undefined }, { ...expected, [Symbol("extra")]: true },
        null, false, JSON.stringify(expected), revoked.proxy, proxy, { ...expected, lease: proxy },
        Object.create(expected), Object.assign(Object.create({ extra: true }), expected),
        Object.assign(Object.create({ get toJSON() { return trap(); } }), expected),
        Object.defineProperty({ ...expected }, "challenge", { get: trap }),
        Object.defineProperty({ ...expected }, "lease", { set: trap }),
        Object.defineProperty({ ...expected }, "digest", { enumerable: false }),
        Object.defineProperty({ ...expected }, "hidden", { value: 1 }),
        { ...expected, toJSON: trap }, { ...expected, get toJSON() { return trap(); } },
        { ...expected, issuedMs: String(first.issuedMs) }, { ...expected, expiresMs: NaN },
        { ...expected, scope: new String(first.scope) }, { ...expected, offer: { toJSON: trap, valueOf: trap } },
        { ...expected, get dispatchRecorded() { return trap(); } },
        recorded, { ...expected, dispatchRecorded: 0 },
      ];
      for (const field of Object.keys(expected)) {
        const missing = { ...expected };
        delete missing[field];
        bad.push(missing, { ...expected, [field]: typeof expected[field] === "number" ?
          expected[field] + 1 : expected[field] + "x" });
      }
      for (current of bad) assert.throws(() => confirm(packet, split, "clear"), hold);
      const premature = () => confirm(packet, split, "grant");
      const dispatch = () => confirm(packet, split, "dispatch");
      current = recorded;
      assert.throws(dispatch, hold); // cannot skip the post-controller check
      if (split) {
        assert.throws(premature, hold);
        assert.throws(() => confirm(packet, true, "clear"), hold);
        assert.throws(() => confirm(packet, false, "grant"), hold);
        current = expected;
        confirm(packet, true, "clear"); // verify again before the repair commit
      } else {
        const absent = { ...expected };
        delete absent.dispatchRecorded;
        const wrong = [expected, absent, { ...expected, dispatchRecorded: 1 },
          { ...expected, dispatchRecorded: "true" }, { ...recorded, headDigest: hash("stale") },
          { ...expected, get dispatchRecorded() { return trap(); } }];
        for (current of wrong) assert.throws(premature, hold);
        current = recorded;
        confirm(packet, false, "grant");
        assert.throws(premature, hold);
        for (current of wrong) assert.throws(dispatch, hold);
        current = expected;
        assert.throws(() => confirm(packet, false, "clear"), hold);
        current = recorded;
        dispatch();
        assert.throws(dispatch, hold);
      }
      assert.equal(consumed, 1);
      current = recorded;
      assert.throws(() => inspect(channel), hold);
      current = proxy;
      assert.throws(() => inspect(channel), hold);
      assert.equal(traps, 0);
    }
  });

  test("a missing release or independent authority exits before the app lock", () => {
    for (const row of [false, true]) {
      const unexpected = [], exits = [];
      const forbidden = name => {
        unexpected.push(name);
        throw new Error("Unexpected startup side effect");
      };
      const strict = obj => new Proxy(obj, {
        get(target, key) { return Object.hasOwn(target, key) ? target[key] : forbidden(key); },
      });
      const app = { exit: code => exits.push(code) };
      const deps = { electron: strict({ app: strict(app) }) };
      if (row) {
        Object.assign(app, { getVersion: () => "0.99.1", isPackaged: true, commandLine: { hasSwitch: () => false } });
        deps["./managed-releases"] = { APPROVED: [{ version: "0.99.1" }] };
      }
      evaluate(code, deps, strict({ windowsStore: true, platform: "win32" }), forbidden)("./main");
      assert.deepEqual(exits, [1]);
      assert.deepEqual(unexpected, []);
    }
  });

  test("closing before readiness prevents observation, setup or dispatch", async () => {
    for (const event of ["before-quit", "window-all-closed", "second-instance"]) {
      const ready = deferred(), trace = [], exits = [];
      const app = Object.assign(new EventEmitter(), {
        commandLine: { hasSwitch: () => false }, isPackaged: true, getVersion: () => "0.99.1",
        requestSingleInstanceLock: () => true, setAppUserModelId() {}, whenReady: () => ready.promise,
        exit: status => exits.push(status),
      });
      const load = evaluate(code, {
        electron: { app },
        "./managed-releases": { APPROVED: [{ version: "0.99.1" }] },
        "./managed-custody": { openCustody: () => ({}) },
        "./boot-protocol": { registerBootScheme() {} },
        "./entry-gate": { inspect() { trace.push("inspection"); } },
        "./managed-shell": { start() { trace.push("dispatch"); } },
      }, { windowsStore: true, platform: "win32", argv: [] });
      load("./main");
      const e = { preventDefault() { trace.push("prevented"); } };
      app.emit(event, e, ["--quit"]);
      app.emit("before-quit", e);
      ready.resolve();
      await turn();
      assert.deepEqual(exits, [0]);
      assert.deepEqual(trace, event === "before-quit" ? ["prevented", "prevented"] : ["prevented"]);
    }
  });

  test("a pending start cannot publish readiness after cancellation and waits for verified teardown", async () => {
    for (const verified of [false, true]) {
      const { lifecycle } = evaluate(code)("./managed-lifecycle");
      const launch = deferred(), stop = deferred(), trace = [];
      lifecycle.arm({ exit: () => trace.push("exit"), held: () => trace.push("hold") });
      const result = lifecycle.run(async () => {
        lifecycle.bind({
          abort: () => trace.push("cancel"),
          drain: () => { trace.push("drain"); return stop.promise; },
          verify: async () => false, quit: async () => { trace.push("work"); },
        });
        await launch.promise;
        return "ready";
      });
      lifecycle.requestStop();
      lifecycle.requestStop();
      assert.deepEqual(trace, ["cancel"]);
      launch.resolve();
      await turn();
      assert(!lifecycle.ready);
      assert.deepEqual(trace, ["cancel", "drain"]);
      stop.resolve(verified);
      await result;
      assert.deepEqual(trace, ["cancel", "drain", verified ? "exit" : "hold"]);
    }
  });

  test("a late child must finish its scoped drain before shutdown can be verified", async () => {
    for (const success of [true, false]) {
      const { Supervisor } = evaluate(code)("./supervisor");
      const launch = deferred(), stop = deferred(), trace = [];
      const worker = new Supervisor({
        launch: () => launch.promise,
        ready: async () => { trace.push("unexpected-ready"); },
        managedHold: () => trace.push("hold"),
      });
      const start = worker.start();
      await worker.stop(true);
      const settled = worker.settled().then(ok => { trace.push("finished"); return ok; });
      launch.resolve({ pid: 7, stop: graceful => { trace.push(graceful); return stop.promise; } });
      await turn();
      assert.deepEqual(trace, [true]);
      await worker.stop(true);
      assert.deepEqual(trace, [true]);
      if (success) stop.resolve();
      else stop.reject(new Error("Unverified child exit"));
      await start;
      assert.equal(await settled, success);
      assert.deepEqual(trace, success ? [true, "finished"] : [true, "hold", "finished"]);
    }
  });
}
