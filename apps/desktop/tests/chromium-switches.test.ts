import { readFileSync } from "node:fs";
import path from "node:path";

import { describe, expect, it } from "vitest";

import { applyChromiumSwitches, disableFeaturesValue, OCCLUSION_FEATURE } from "../src/chromium-switches";

function commandLine(initial: Record<string, string> = {}) {
  const switches = new Map(Object.entries(initial));
  const appended: [string, string | undefined][] = [];
  return {
    switches,
    appended,
    getSwitchValue: (name: string) => switches.get(name) ?? "",
    appendSwitch: (name: string, value?: string) => {
      appended.push([name, value]);
      switches.set(name, value ?? "");
    },
  };
}

describe("Chromium's occlusion parking", () => {
  it("is turned off on Windows only", () => {
    const win = commandLine();
    expect(applyChromiumSwitches(win, "win32")).toBe(true);
    expect(win.appended).toEqual([["disable-features", OCCLUSION_FEATURE]]);
    for (const platform of ["darwin", "linux"] as const) {
      const other = commandLine();
      expect(applyChromiumSwitches(other, platform)).toBe(false);
      expect(other.appended).toEqual([]);
    }
  });

  it("merges with features something else already disabled, once", () => {
    const win = commandLine({ "disable-features": "HardwareMediaKeyHandling, SpareRendererForSitePerProcess" });
    applyChromiumSwitches(win, "win32");
    expect(win.switches.get("disable-features")).toBe(`HardwareMediaKeyHandling,SpareRendererForSitePerProcess,${OCCLUSION_FEATURE}`);
    expect(applyChromiumSwitches(win, "win32")).toBe(false);
    expect(disableFeaturesValue("win32", OCCLUSION_FEATURE)).toBeNull();
  });

  it("is applied before the app is ready, and minimised windows are still throttled", () => {
    const main = readFileSync(path.join(__dirname, "..", "src", "main.ts"), "utf8");
    const applied = main.indexOf("applyChromiumSwitches(app.commandLine)");
    expect(applied).toBeGreaterThan(0);
    expect(applied).toBeLessThan(main.indexOf("app.whenReady("));
    const shell = ["main.ts", "window.ts"].map((f) => readFileSync(path.join(__dirname, "..", "src", f), "utf8")).join("\n");
    expect(shell).not.toMatch(/disable-renderer-backgrounding|backgroundThrottling/);
  });
});
