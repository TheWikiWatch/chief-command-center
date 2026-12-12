import { execFileSync } from "node:child_process";
import { existsSync, mkdtempSync, readdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { expect, it } from "vitest";

// Run in a separate process so temp@0.9.4 captures our disposable directory,
// including its real exit listener. No Electron launch, signing or publication.
it("packs through electron-builder and cleans Windows installer scratch directories", () => {
  const base = mkdtempSync(join(tmpdir(), "chief-archive-"));
  try {
    const script = String.raw`
      const { mkdirSync, writeFileSync, statSync, existsSync, symlinkSync, unlinkSync } = require("node:fs");
      const { join } = require("node:path");
      const assert = require("node:assert/strict");
      const { createRequire } = require("node:module");
      const asar = require("@electron/asar");
      const { AsarPackager } = require("app-builder-lib/out/asar/asarUtil");
      const { checkFileInArchive } = require("app-builder-lib/out/asar/asarFileChecker");
      const { createTempDir } = require("electron-winstaller/lib/temp-utils");
      const temp = require("temp");
      const cleanup = createRequire(require.resolve("temp"))("rimraf");
      const root = require("node:os").tmpdir();
      (async () => {
        const src = join(root, "app");
        mkdirSync(src);
        const files = ["main.js", "package.json"].map(name => join(src, name));
        writeFileSync(files[0], "module.exports = 42;");
        writeFileSync(files[1], JSON.stringify({ main: "main.js" }));
        const pack = new AsarPackager({ info: { getWorkspaceRoot: async () => src } },
          { resourcePath: root, defaultDestination: src, options: { smartUnpack: false } });
        await pack.pack([{ src, destination: src, files, metadata: new Map(files.map(f => [f, statSync(f)])) }]);
        const out = join(root, "app.asar");
        await checkFileInArchive(out, "main.js", "fixture");
        assert.equal(JSON.parse(asar.extractFile(out, "package.json")).main, "main.js");
        assert.equal(asar.extractFile(out, "main.js").toString(), "module.exports = 42;");
        const other = join(root, "unrelated");
        mkdirSync(other);
        assert.throws(() => cleanup.sync(other, { maxBusyTries: 6 }), /Unexpected/);
        await assert.rejects(require("node:util").promisify(cleanup)(other, { maxBusyTries: 6 }), /Unexpected/);
        const wrongProcess = join(root, "si-20261212-0-other");
        const validName = "si-20261212-" + process.pid + "-example";
        const nested = join(other, validName);
        for (const dir of [root, wrongProcess, nested]) {
          if (dir !== root) mkdirSync(dir);
          assert.throws(() => cleanup.sync(dir, { maxBusyTries: 6 }), /Unexpected/);
          assert.ok(existsSync(dir));
        }
        const link = join(root, validName);
        symlinkSync(other, link, "junction");
        assert.throws(() => cleanup.sync(link, { maxBusyTries: 6 }), /Unexpected/);
        assert.ok(existsSync(other));
        unlinkSync(link);
        const a = await createTempDir("si-");
        writeFileSync(join(a, "artifact"), "fixture");
        await temp.cleanup();
        assert.equal(existsSync(a), false);
        const b = await createTempDir("si-");
        temp.cleanupSync();
        assert.equal(existsSync(b), false);
        const c = await createTempDir("si-");
        writeFileSync(join(c, "artifact"), "fixture");
      })().catch(err => { console.error(err); process.exitCode = 1; });
    `;
    execFileSync(process.execPath, ["-e", script], {
      env: { ...process.env, TMPDIR: base, TEMP: base, TMP: base },
      windowsHide: true, timeout: 20_000,
    });
    expect(existsSync(join(base, "app.asar"))).toBe(true);
    expect(existsSync(join(base, "unrelated"))).toBe(true);
    expect(readdirSync(base).filter(name => name.startsWith("si-"))).toEqual(["si-20261212-0-other"]);
  } finally {
    if (dirname(base) === tmpdir()) rmSync(base, { recursive: true, force: true });
  }
}, 25_000);
