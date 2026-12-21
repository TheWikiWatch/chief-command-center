import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync, existsSync } from "node:fs";
import { createRequire } from "node:module";
import os from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("electron", () => ({ app: { getVersion: () => "1.0.0", getPath: () => "" }, safeStorage: {}, dialog: {} }));

import { dropOldPycache, pycacheEnv } from "../src/runtime";

type Run = (python: string, args: string[]) => { status: number; stderr: string; error?: Error };
const { compile } = createRequire(import.meta.url)("../build/bytecode.cjs") as { compile: (resources: string, run: Run) => { py: number; pyc: number } };

let dir: string;
const put = (rel: string, text = "") => {
  mkdirSync(path.dirname(path.join(dir, rel)), { recursive: true });
  writeFileSync(path.join(dir, rel), text);
};
beforeEach(() => {
  dir = mkdtempSync(path.join(os.tmpdir(), "chief-bytecode-"));
  put("payload/tools/python-3.14.9-win32-x64/python.exe");
  put("payload/tools/python-3.14.9-win32-x64/Lib/os.py");
  put("payload/hermes-agent/run.py");
  put("plugins/bridge/server.py");
});
afterEach(() => rmSync(dir, { recursive: true, force: true }));

describe("compiled Python in the package", () => {
  it("is made by the package's own Python, never date-checked, and marked only when it worked", () => {
    let seen: string[] = [];
    const total = compile(dir, (python, args) => {
      seen = [python, ...args];
      for (const rel of ["payload/tools/python-3.14.9-win32-x64/Lib/os", "payload/hermes-agent/run", "plugins/bridge/server"])
        put(`${path.dirname(rel)}/__pycache__/${path.basename(rel)}.cpython-314.pyc`);
      return { status: 0, stderr: "" };
    });
    expect(total).toEqual({ py: 3, pyc: 3 });
    expect(seen[0]).toBe(path.join(dir, "payload", "tools", "python-3.14.9-win32-x64", "python.exe"));
    expect(seen[seen.indexOf("--invalidation-mode") + 1]).toBe("unchecked-hash");
    expect(seen).toContain(path.join(dir, "plugins"));
    expect(JSON.parse(readFileSync(path.join(dir, "payload", "bytecode.json"), "utf8"))).toMatchObject({ files: 3 });
  });

  it("fails the build when most of it didn't compile, and leaves no mark", () => {
    expect(() => compile(dir, () => ({ status: 1, stderr: "boom" }))).toThrow(/only 0 of 3 Python files compiled.*boom/);
    expect(existsSync(path.join(dir, "payload", "bytecode.json"))).toBe(false);
  });

  it("is what Python reads when it is there; otherwise the app's data folder keeps its own", async () => {
    const payload = path.join(dir, "payload");
    const data = path.join(dir, "data");
    put("data/pycache/old.pyc", "x");
    expect(pycacheEnv(payload, data)).toEqual({ PYTHONPYCACHEPREFIX: path.join(data, "pycache") });
    expect(await dropOldPycache(payload, data)).toBe(false);
    expect(existsSync(path.join(data, "pycache"))).toBe(true);
    put("payload/bytecode.json", "{}");
    expect(pycacheEnv(payload, data)).toEqual({});
    expect(await dropOldPycache(payload, data)).toBe(true);
    expect(existsSync(path.join(data, "pycache"))).toBe(false);
  });
});
