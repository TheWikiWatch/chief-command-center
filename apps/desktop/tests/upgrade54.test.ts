import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { Store } from "../src/store";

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

  it.each(["0.1.43", "0.1.50", "0.1.53", "0.1.54"])("opens known prior settings from %s", (version) => {
    const flags = version === "0.1.53" || version === "0.1.54" ? { setup53: "standard" } : {};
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
    const retry = read("0.1.43", { provisionKey: "0.1.55:abcd", setup53: "standard", bootAttempts: { version: "0.1.55", count: 1 } });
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
});
