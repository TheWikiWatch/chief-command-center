import { readFileSync } from "node:fs";
import path from "node:path";

import { describe, expect, it } from "vitest";

import { applyChromiumSwitches, disableFeaturesValue, NO_DIRECT_COMPOSITION, OCCLUSION_FEATURE } from "../src/chromium-switches";

function commandLine(initial: Record<string, string> = {}) {
  const switches = new Map(Object.entries(initial));
  const appended: [string, string | undefined][] = [];
  return {
    switches,
    appended,
    getSwitchValue: (name: string) => switches.get(name) ?? "",
    hasSwitch: (name: string) => switches.has(name),
    appendSwitch: (name: string, value?: string) => {
      appended.push([name, value]);
      switches.set(name, value ?? "");
    },
  };
}

describe("Chromium switches on Windows", () => {
  it("is turned off on Windows only", () => {
    const win = commandLine();
    expect(applyChromiumSwitches(win, "win32")).toBe(true);
    expect(win.appended).toEqual([
      ["disable-features", OCCLUSION_FEATURE],
      [NO_DIRECT_COMPOSITION, undefined],
    ]);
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

  it("draws into the window itself on Windows (no DirectComposition), once, and keeps a switch already given", () => {
    const win = commandLine({ [NO_DIRECT_COMPOSITION]: "", "disable-features": OCCLUSION_FEATURE });
    expect(applyChromiumSwitches(win, "win32")).toBe(false);
    expect(win.appended).toEqual([]);
    const fresh = commandLine();
    applyChromiumSwitches(fresh, "win32");
    expect(fresh.appended.filter(([name]) => name === NO_DIRECT_COMPOSITION)).toHaveLength(1);
    expect(applyChromiumSwitches(fresh, "win32")).toBe(false);
  });

  it("asks for no accessibility or UIA switch: Chromium answers UI Automation on demand", () => {
    const win = commandLine();
    applyChromiumSwitches(win, "win32");
    expect(win.appended.map(([name]) => name)).not.toContain("enable-features");
    expect(win.appended.map(([name]) => name)).not.toContain("force-renderer-accessibility");
    const shell = ["main.ts", "window.ts"].map((f) => readFileSync(path.join(__dirname, "..", "src", f), "utf8")).join("\n");
    expect(shell).not.toMatch(/setAccessibilitySupportEnabled\(true\)/);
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
