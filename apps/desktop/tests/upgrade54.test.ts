import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { countedStart } from "../src/boot";
import { readInstalls, recordInstall } from "../src/release-history";
import { CHECKED_RELEASE, Store } from "../src/store";

describe("startup and recovery between released Windows builds", () => {
  let dir: string;
  beforeEach(() => { dir = mkdtempSync(join(tmpdir(), "cc-upgrade-")); });
  afterEach(() => {
    if (dirname(dir) === tmpdir()) rmSync(dir, { recursive: true });
  });

  function read(version: string, more: Record<string, unknown> = {}) {
    writeFileSync(join(dir, "desktop.json"), JSON.stringify({
      adopted: false, sharedGatewayLock: false, hermesRoot: "", ownLedger: false,
      ports: { ui: 3000, bridge: 7790 }, lastVersion: version, healthyVersion: version,
      lastHermes: "prior", provisionKey: version + ":abc123", dataSchema: 1, ...more,
    }));
    return new Store(dir, true);
  }

  it.each(["0.1.43", "0.1.50", "0.1.53", "0.1.54", "0.1.55"])("opens known prior settings from %s", (version) => {
    const flags = ["0.1.53", "0.1.54", "0.1.55"].includes(version) ? { setup53: "standard" } : {};
    expect(read(version, flags).startup53).toBe("standard");
  });

  it("blocks unclassified ownership and refuses to treat a protected profile as an ordinary setup", () => {
    expect(read("0.1.53").startup53).toBe("blocked");
    const adopted = { adopted: true, sharedGatewayLock: true, hermesRoot: "C:\\Synthetic" };
    expect(read("0.1.53", { ...adopted, setup53: "protected" }).startup53).toBe("blocked");
    expect(read("0.1.54").startup53).toBe("blocked");
    expect(read("0.1.55", { ...adopted, setup53: "protected" }).startup53).toBe("protected");
    const protectedSetup = read("0.1.54", { ...adopted, setup53: "protected" });
    expect(protectedSetup.startup53).toBe("protected");
    expect(protectedSetup.rollbackBlock("0.1.50", true)).toMatch(/paired recovery/);
    writeFileSync(join(dir, "update-history.json"), JSON.stringify({ installs: [{ from: "0.1.51" }, { version: "0.1.54" }] }));
    expect(read("0.1.54", { ...adopted, setup53: "standard" }).startup53).toBe("blocked");
  });

  it("requires a paired recovery across engines even before a provisioning failure is recorded", () => {
    expect(read("0.1.43").rollbackBlock("0.1.43", false)).toMatch(/database/);
    const retry = read("0.1.43", { provisionKey: CHECKED_RELEASE + ":abcd", setup53: "standard", bootAttempts: { version: CHECKED_RELEASE, count: 1 } });
    expect(retry.startup53).toBe("standard");
    expect(retry.rollbackBlock("0.1.43", false)).toMatch(/database/);
    expect(read("0.1.54", { setup53: "standard" }).rollbackBlock("0.1.53", true)).toMatch(/settings/);
    expect(read("0.1.54", { setup53: "standard", provisionKey: "0.1.55:abc" }).startup53).toBe("blocked");
    const current = read("0.1.55", { setup53: "standard" });
    expect(current.startup53).toBe("standard");
    expect(current.rollbackBlock("0.1.43", false)).toMatch(/database/);
    expect(current.rollbackBlock("0.1.54", true)).toMatch(/settings/);
    expect(current.rollbackBlock("0.1.53", true)).toMatch(/settings/);
    expect(current.rollbackBlock("0.1.50", true)).toBe("");
    expect(current.rollbackBlock("0.1.52", true)).not.toBe("");
  });

  it("admits a fresh install and each first-start checkpoint but refuses an orphaned install", () => {
    const initial = new Store(dir, true);
    expect(initial.startup53).toBe("standard");
    initial.save({ setup53: "standard", bootAttempts: { version: CHECKED_RELEASE, count: 1 } });
    expect(new Store(dir, true).startup53).toBe("standard");
    initial.save({ provisionKey: CHECKED_RELEASE + ":a1" });
    expect(new Store(dir, true).startup53).toBe("standard");
    initial.save({ lastVersion: CHECKED_RELEASE, lastHermes: "current", dataSchema: 1 });
    expect(new Store(dir, true).startup53).toBe("standard");
    initial.save({ bootAttempts: { version: CHECKED_RELEASE, count: 0 } });
    expect(new Store(dir, true).startup53).toBe("blocked");
    initial.save({ healthyVersion: CHECKED_RELEASE });
    expect(new Store(dir, true).startup53).toBe("standard");
    const orphan = join(dir, "orphan");
    mkdirSync(orphan);
    writeFileSync(join(orphan, "settings.json"), "{}");
    expect(new Store(orphan, true).startup53).toBe("blocked");
  });

  it.each(["0.1.51", "0.1.52", "0.1.57"])("rejects unsupported origin %s even with a familiar marker", (version) => {
    expect(read(version, { setup53: "standard" }).startup53).toBe("blocked");
    expect(read(version, { setup53: "protected", adopted: true, sharedGatewayLock: true, hermesRoot: "C:\\Fixture" }).startup53).toBe("blocked");
  });

  it.each(["0.1.54", "0.1.55", CHECKED_RELEASE])("requires the original protected ownership on %s", (version) => {
    const protectedSetup = { setup53: "protected", adopted: true, sharedGatewayLock: true, hermesRoot: "C:\\Synthetic" };
    const source = read(version, protectedSetup);
    expect(source.startup53).toBe("protected");
    expect(source.deferInstall(CHECKED_RELEASE, "prior")).toBe(true);
    expect(source.rollbackBlock("0.1.55", true)).toMatch(/paired recovery/);
    expect(read(version, { ...protectedSetup, lastHermes: "" }).startup53).toBe("blocked");
    expect(read(version, { ...protectedSetup, healthyVersion: "" }).startup53).toBe("blocked");
    expect(read(version, { ...protectedSetup, sharedGatewayLock: false }).startup53).toBe("blocked");
    expect(read(version, { ...protectedSetup, provisionKey: "0.1.53:dead" }).startup53).toBe("blocked");
    expect(read(version, { ...protectedSetup, ownLedger: true }).startup53).toBe("blocked");
    expect(read(version, { ...protectedSetup, dataSchema: 2 }).startup53).toBe("blocked");
  });

  it.each(["0.1.43", "0.1.50", "0.1.53", "0.1.54", "0.1.55"])("binds the retry key to an active %s upgrade", (from) => {
    const stamped = { setup53: "standard", provisionKey: CHECKED_RELEASE + ":abcd" };
    expect(read(from, stamped).startup53).toBe("blocked");
    expect(read(from, { ...stamped, bootAttempts: { version: "0.1.55", count: 1 } }).startup53).toBe("blocked");
    expect(read(from, { ...stamped, bootAttempts: { version: CHECKED_RELEASE, count: 0 } }).startup53).toBe("blocked");
    expect(read(from, { ...stamped, bootAttempts: { version: CHECKED_RELEASE, count: 1 } }).startup53).toBe("standard");
    const interrupted = { setup53: "standard", healthyVersion: from, bootAttempts: { version: CHECKED_RELEASE, count: 2 } };
    expect(read(CHECKED_RELEASE, interrupted).startup53).toBe("standard");
    expect(read(CHECKED_RELEASE, { ...interrupted, healthyVersion: "0.1.52" }).startup53).toBe("blocked");
    expect(read(CHECKED_RELEASE, { ...interrupted, bootAttempts: null }).startup53).toBe("blocked");
    expect(read(CHECKED_RELEASE, { ...interrupted, provisionKey: from + ":aaa" }).startup53).toBe("blocked");
  });

  it.each(["0.1.53", "0.1.54", "0.1.55"])("keeps the previous healthy %s settings through provisioning, two failures and history append", async (from) => {
    const phoneServe = { port: 443, uiPort: 3000, host: "synthetic.test" };
    const first = read(from, { setup53: "standard", phoneServe });
    expect(first.deferInstall(CHECKED_RELEASE, "prior")).toBe(true);
    expect(first.deferInstall(CHECKED_RELEASE, "different")).toBe(false);
    const offers: string[] = [];
    const complete = (s: Store, count: number, record: () => void) => {
      s.completeInstall({ version: CHECKED_RELEASE, count }, "prior", CHECKED_RELEASE + ":aaa", record);
    };
    for (let attempt = 1; attempt <= 2; attempt++) {
      const s = new Store(dir, true);
      await countedStart({
        version: CHECKED_RELEASE, attempts: () => s.value.bootAttempts, healthyVersion: () => s.value.healthyVersion,
        saveAttempts: (bootAttempts) => { s.save({ bootAttempts, setup53: "standard" }); },
        boot: async () => {
          expect(s.deferInstall(CHECKED_RELEASE, "prior")).toBe(true);
          return "error";
        },
        previous: async () => s.rollbackBlock(from, true) ? "" : from,
        offer: (version) => { offers.push(version); },
      });
      const again = new Store(dir, true);
      expect(again.value).toMatchObject({ lastVersion: from, healthyVersion: from, provisionKey: from + ":abc123",
        bootAttempts: { version: CHECKED_RELEASE, count: attempt }, lastHermes: "prior", phoneServe });
      expect(again.rollbackBlock(from, true)).toBe("");
      expect(again.rollbackBlock(from, false)).toMatch(/database/);
      expect(readInstalls(dir)).toEqual([]);
    }
    expect(offers).toEqual([from]);
    const s = new Store(dir, true);
    const append = () => recordInstall(dir, CHECKED_RELEASE, from);
    expect(() => complete(s, 1, append)).toThrow();
    expect(() => s.completeInstall({ version: CHECKED_RELEASE, count: 0 }, "prior", from + ":ab", append)).toThrow();
    expect(readInstalls(dir)).toEqual([]);
    expect(() => complete(s, 0, () => { append(); throw new Error("interrupted"); })).toThrow("interrupted");
    const resumed = new Store(dir, true);
    expect(resumed.startup53).toBe("standard");
    expect(resumed.rollbackBlock(from, true)).toBe("");
    expect(resumed.value.lastVersion).toBe(from);
    complete(resumed, 0, append);
    const done = new Store(dir, true);
    expect(done.startup53).toBe("standard");
    expect(done.value).toMatchObject({ lastVersion: CHECKED_RELEASE, healthyVersion: CHECKED_RELEASE, phoneServe,
      setup53: "standard", provisionKey: CHECKED_RELEASE + ":aaa", bootAttempts: { version: CHECKED_RELEASE, count: 0 } });
    expect(readInstalls(dir)).toHaveLength(1);
    expect(done.rollbackBlock(from, true)).toMatch(/settings/);
    expect(done.rollbackBlock("0.1.55", true)).toMatch(/settings/);
    expect(done.rollbackBlock("0.1.50", true)).toBe("");
    expect(done.rollbackBlock("0.1.50", false)).toMatch(/database/);
  });

  it("preserves the paired release checkpoint until a protected dashboard is healthy", () => {
    const prior = read("0.1.55", { setup53: "protected", adopted: true, sharedGatewayLock: true, hermesRoot: "C:\\Synthetic" });
    const healthy = { version: CHECKED_RELEASE, count: 0 };
    expect(() => prior.completeInstall(healthy, "prior", "0.1.55:bad", () => {})).toThrow();
    expect(new Store(dir, true).value.healthyVersion).toBe("0.1.55");
    prior.completeInstall(healthy, "prior", CHECKED_RELEASE + ":123", () => recordInstall(dir, CHECKED_RELEASE, "0.1.55"));
    const done = new Store(dir, true);
    expect(done.startup53).toBe("protected");
    expect(done.value.healthyVersion).toBe(CHECKED_RELEASE);
    expect(done.rollbackBlock("0.1.55", true)).toMatch(/paired recovery/);
  });
});
