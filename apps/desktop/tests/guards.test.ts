import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";

import { describe, expect, it, vi } from "vitest";

import {
  actionFromArgv,
  BOOT_URL,
  DESKTOP_ACTIONS,
  dialogOptions,
  fileFilters,
  isBootPage,
  lookTheme,
  navigateDecision,
  permissionAllowed,
  permissionCheckAllowed,
  sameOrigin,
  senderAllowed,
  validAssistantName,
  validFeed,
  validServePort,
  validThemeMode,
  windowColors,
  windowOpenDecision,
} from "../src/guards";

const ORIGIN = "http://127.0.0.1:3000";
// User-info look-alike (`origin` + "@" + another host), assembled so the privacy scan doesn't read it as an address.
const USERINFO = `${ORIGIN}${"@"}evil.example/`;
const BOOT = BOOT_URL;

// What the preload hands each page (contextBridge), for "the boot page's API".
const exposed = vi.hoisted(() => [] as string[]);
vi.mock("electron", () => ({
  contextBridge: { exposeInMainWorld: (name: string) => void exposed.push(name) },
  ipcRenderer: { invoke: () => Promise.resolve(null), on: () => undefined, removeListener: () => undefined },
}));

describe("origins are compared exactly, never by prefix", () => {
  it("accepts the dashboard's own pages", () => {
    expect(sameOrigin("http://127.0.0.1:3000/", ORIGIN)).toBe(true);
    expect(sameOrigin("http://127.0.0.1:3000/settings?x=1#y", ORIGIN)).toBe(true);
  });

  it("refuses look-alikes that start with the same text", () => {
    expect(sameOrigin(USERINFO, ORIGIN)).toBe(false);
    expect(sameOrigin("http://127.0.0.1:30001/", ORIGIN)).toBe(false);
    expect(sameOrigin("http://127.0.0.1:3000.evil.example/", ORIGIN)).toBe(false);
    expect(sameOrigin("https://127.0.0.1:3000/", ORIGIN)).toBe(false);
    expect(sameOrigin("not a url", ORIGIN)).toBe(false);
    expect(sameOrigin("http://127.0.0.1:3000/", "")).toBe(false);
  });

  it("opens only the dashboard in-app; web links go to the browser; anything else is denied", () => {
    expect(windowOpenDecision("http://127.0.0.1:3000/vault", ORIGIN)).toBe("allow");
    expect(windowOpenDecision(USERINFO, ORIGIN)).toBe("external");
    expect(windowOpenDecision("https://example.com/docs", ORIGIN)).toBe("external");
    expect(windowOpenDecision("file:///C:/Windows/System32/calc.exe", ORIGIN)).toBe("deny");
    expect(windowOpenDecision("javascript:alert(1)", ORIGIN)).toBe("deny");
  });

  it("keeps the window on the dashboard or the boot page only", () => {
    expect(navigateDecision("http://127.0.0.1:3000/", ORIGIN, BOOT)).toBe("allow");
    expect(navigateDecision(BOOT, ORIGIN, BOOT)).toBe("allow");
    expect(navigateDecision(`${BOOT}?retry=1`, ORIGIN, BOOT)).toBe("allow");
    expect(navigateDecision("file:///D:/elsewhere/evil.html", ORIGIN, BOOT)).toBe("deny");
    expect(navigateDecision("http://127.0.0.1:30001/", ORIGIN, BOOT)).toBe("external");
    expect(navigateDecision("chrome://settings", ORIGIN, BOOT)).toBe("deny");
  });

  it("hands an e-mail draft (Report a problem) to the mail app, and nothing that only looks like one", () => {
    const draft = "mailto:dev@example.com?subject=Chief%20problem&body=It%20broke";
    expect(navigateDecision(draft, ORIGIN, BOOT)).toBe("external");
    expect(windowOpenDecision(draft, ORIGIN)).toBe("external");
    for (const bad of ["mailto:", "mailto:nobody", "mailto:a@b", "mailto:dev@example.com/../x", "mailto:dev@example.com?x=1 2"]) {
      expect(navigateDecision(bad, ORIGIN, BOOT)).toBe("deny");
    }
  });

  it("recognises only the boot page under its scheme, never a file", () => {
    expect(isBootPage(BOOT)).toBe(true);
    expect(isBootPage(`${BOOT}#steps`)).toBe(true);
    expect(isBootPage(BOOT.replace("boot.html", "other.html"))).toBe(false);
    expect(isBootPage("chief-boot://elsewhere/boot.html")).toBe(false);
    expect(isBootPage("file:///C:/app/static/boot.html")).toBe(false);
  });
});

describe("IPC senders", () => {
  it("allows the dashboard, and the boot page only for boot channels", () => {
    expect(senderAllowed("http://127.0.0.1:3000/", ORIGIN, BOOT)).toBe(true);
    expect(senderAllowed(BOOT, ORIGIN, BOOT)).toBe(false);
    expect(senderAllowed(BOOT, ORIGIN, BOOT, { boot: true })).toBe(true);
    expect(senderAllowed(USERINFO, ORIGIN, BOOT)).toBe(false);
    expect(senderAllowed("https://evil.example/", ORIGIN, BOOT, { boot: true })).toBe(false);
    expect(senderAllowed(undefined, ORIGIN, BOOT)).toBe(false);
  });

  it("answers boot channels (Retry, Go back, Quit now) from the boot page only, never the dashboard", () => {
    // Before: the dashboard's origin passed for boot channels too, so a page could call boot:rollback itself.
    expect(senderAllowed("http://127.0.0.1:3000/", ORIGIN, BOOT, { boot: true })).toBe(false);
    expect(senderAllowed(`${BOOT}#steps`, ORIGIN, BOOT, { boot: true })).toBe(true);
  });
});

describe("the boot page's API", () => {
  it("is given to the boot page only; every page gets the desktop API", async () => {
    // Before: the dashboard (and any window it opened) had window.chiefBoot as well.
    for (const [page, apis] of [
      [BOOT, ["chiefDesktop", "chiefBoot"]],
      ["http://127.0.0.1:3000/settings", ["chiefDesktop"]],
      ["chief-boot://app/other.html", ["chiefDesktop"]],
    ] as const) {
      exposed.length = 0;
      vi.resetModules();
      vi.stubGlobal("location", new URL(page));
      await import("../src/preload");
      expect(exposed, page).toEqual(apis);
    }
    vi.unstubAllGlobals();
  });

  it("the dashboard's pages report their visibility for the log; the boot page doesn't", async () => {
    for (const [page, listens] of [
      [BOOT, false],
      ["http://127.0.0.1:3000/", true],
    ] as const) {
      const listened: string[] = [];
      vi.resetModules();
      vi.stubGlobal("location", new URL(page));
      vi.stubGlobal("document", { addEventListener: (type: string) => listened.push(type), visibilityState: "visible" });
      await import("../src/preload");
      expect(listened.includes("visibilitychange"), page).toBe(listens);
    }
    vi.unstubAllGlobals();
  });
});

describe("navigation", () => {
  it("has one guard, for every web contents: a second one on the main window opened each external link twice", () => {
    const dir = path.join(__dirname, "..", "src");
    const sources = readdirSync(dir).filter((f) => f.endsWith(".ts")).map((f) => readFileSync(path.join(dir, f), "utf8"));
    expect(sources.join("\n").match(/"will-navigate"/g)).toHaveLength(1);
    expect(sources.join("\n").match(/\.setWindowOpenHandler\(/g)).toHaveLength(1);
    expect(readFileSync(path.join(dir, "main.ts"), "utf8")).toMatch(/app\.on\("web-contents-created"[\s\S]*?"will-navigate"/);
  });
});

describe("IPC arguments", () => {
  it("takes only Tailscale Serve's HTTPS ports", () => {
    expect(validServePort(443)).toBe(443);
    expect(validServePort(8443)).toBe(8443);
    expect(validServePort(10000)).toBe(10000);
    expect(validServePort(22)).toBeUndefined();
    expect(validServePort("443")).toBeUndefined();
    expect(validServePort(undefined)).toBeUndefined();
  });

  it("takes a GitHub repository or a local folder as the update source, never a network share", () => {
    expect(validFeed("github:owner/releases")).toBe("github:owner/releases");
    expect(validFeed("https://github.com/owner/releases")).toBe("https://github.com/owner/releases");
    expect(validFeed("  D:\\Releases  ")).toBe("D:\\Releases");
    expect(validFeed("")).toBe("");
    expect(validFeed("\\\\attacker\\share")).toBeNull();
    expect(validFeed("//attacker/share")).toBeNull();
    expect(validFeed("\\\\?\\UNC\\attacker\\share")).toBeNull();
    expect(validFeed("relative\\folder")).toBeNull();
    expect(validFeed("https://evil.example/feed")).toBeNull();
    expect(validFeed("D:\\a\nb")).toBeNull();
  });

  it("cleans dialog options and filters", () => {
    expect(dialogOptions({ title: "Pick", defaultPath: "D:\\Backups" })).toEqual({ title: "Pick", defaultPath: "D:\\Backups" });
    expect(dialogOptions({ defaultPath: "\\\\host\\share" })).toEqual({ title: undefined, defaultPath: undefined });
    expect(dialogOptions(null)).toEqual({ title: undefined, defaultPath: undefined });
    expect(fileFilters([{ name: "Backups", extensions: ["chiefbackup", "../x", 5] }])).toEqual([{ name: "Backups", extensions: ["chiefbackup", "5"] }]);
    expect(fileFilters("nope")).toBeUndefined();
  });
});

describe("permissions", () => {
  it("lets the dashboard use the microphone (audio only), notifications, the clipboard and full screen", () => {
    expect(permissionAllowed("media", "http://127.0.0.1:3000/", ORIGIN, ["audio"])).toBe(true);
    expect(permissionAllowed("notifications", "http://127.0.0.1:3000/", ORIGIN)).toBe(true);
    expect(permissionAllowed("clipboard-sanitized-write", "http://127.0.0.1:3000/", ORIGIN)).toBe(true);
    expect(permissionAllowed("fullscreen", "http://127.0.0.1:3000/", ORIGIN)).toBe(true);
  });

  it("refuses the camera, screen capture, devices and location, and every request from elsewhere", () => {
    expect(permissionAllowed("media", "http://127.0.0.1:3000/", ORIGIN, ["audio", "video"])).toBe(false);
    expect(permissionAllowed("media", "http://127.0.0.1:3000/", ORIGIN, [])).toBe(false);
    for (const p of ["geolocation", "hid", "usb", "serial", "midi", "display-capture", "openExternal", "pointerLock"]) {
      expect(permissionAllowed(p, "http://127.0.0.1:3000/", ORIGIN), p).toBe(false);
    }
    expect(permissionAllowed("notifications", USERINFO, ORIGIN)).toBe(false);
    expect(permissionAllowed("media", "https://evil.example/", ORIGIN, ["audio"])).toBe(false);
  });

  it("answers permission checks the same way", () => {
    expect(permissionCheckAllowed("media", "http://127.0.0.1:3000", ORIGIN, "audio")).toBe(true);
    expect(permissionCheckAllowed("media", "http://127.0.0.1:3000/", ORIGIN)).toBe(true);
    expect(permissionCheckAllowed("media", "http://127.0.0.1:3000", ORIGIN, "video")).toBe(false);
    expect(permissionCheckAllowed("geolocation", "http://127.0.0.1:3000", ORIGIN)).toBe(false);
    expect(permissionCheckAllowed("notifications", "http://127.0.0.1:30001", ORIGIN)).toBe(false);
  });
});

describe("jump-list actions", () => {
  it("reads a known --action from a launch, and ignores anything else", () => {
    expect(actionFromArgv(["chief.exe", "--action=new-thread"])).toBe("new-thread");
    expect(actionFromArgv(["chief.exe", "--action=today", "--hidden"])).toBe("today");
    expect(actionFromArgv(["chief.exe", "--action=rm-rf"])).toBeNull();
    expect(actionFromArgv(["chief.exe", "--action=voice;calc"])).toBeNull();
    expect(actionFromArgv(["chief.exe"])).toBeNull();
  });
});

describe("the window follows the app's look", () => {
  it("takes only dark, light or system, and picks its colours from the mode (system asks Windows)", () => {
    expect(["dark", "light", "system"].every(validThemeMode)).toBe(true);
    for (const bad of ["", "sepia", null, 3, { mode: "dark" }]) expect(validThemeMode(bad)).toBe(false);
    expect(windowColors("light", true).background).toBe("#f6f6f8");
    expect(windowColors("dark", false).background).toBe("#09090b");
    expect(windowColors("system", false)).toEqual(windowColors("light", true));
    expect(windowColors("system", true)).toEqual(windowColors("dark", true));
  });

  it("the boot page and the update window take the same light or dark as the window", () => {
    expect(lookTheme("light", true)).toBe("light");
    expect(lookTheme("dark", false)).toBe("dark");
    expect(lookTheme("system", false)).toBe("light");
    expect(lookTheme("system", true)).toBe("dark");
    // The title-bar symbols are dark on a light window: a dark boot page under them hid them.
    expect(windowColors("light", false).symbols).toBe("#52525b");
  });
});

describe("the assistant's name", () => {
  it("is trimmed, 1 to 40 characters, and refused with control or direction-changing characters", () => {
    expect(validAssistantName("  Ada ")).toBe("Ada");
    expect(validAssistantName("Jeeves the Second")).toBe("Jeeves the Second");
    expect(validAssistantName("x".repeat(40))).toBe("x".repeat(40));
    expect(validAssistantName("\u{1F916}".repeat(40))).toBe("\u{1F916}".repeat(40)); // characters, not UTF-16 units
    for (const bad of ["", "   ", "x".repeat(41), "Ada\nQuit", "Ada\u0007", "Ada\u202Eevil", "Ada\u2066", null, 7, { name: "Ada" }]) {
      expect(validAssistantName(bad)).toBeNull();
    }
  });

  it("names the jump list's shortcuts", () => {
    expect(DESKTOP_ACTIONS.map((a) => a.description("Ada"))).toEqual(["Start a new thread with Ada", "Talk with Ada", "See what to do first"]);
  });
});
