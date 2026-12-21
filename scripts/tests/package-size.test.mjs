import assert from "node:assert/strict";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";

import { growth, previousPackage } from "../package-size.mjs";

test("compares with the newest older package, by version and not by name", () => {
  const dir = mkdtempSync(path.join(tmpdir(), "chief-size-"));
  try {
    for (const [v, n] of [["0.1.9", 5], ["0.1.10", 7], ["0.1.12", 9]]) writeFileSync(path.join(dir, `Chief Command Center ${v}.appx`), "x".repeat(n));
    assert.deepEqual(previousPackage(dir, "0.1.12"), { version: "0.1.10", size: 7 });
    assert.equal(previousPackage(dir, "0.1.9"), null);
    assert.equal(previousPackage(path.join(dir, "absent"), "1.0.0"), null);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("refuses more than a tenth of growth, and says both sizes", () => {
  const before = { version: "0.1.56", size: 768 * 1048576 };
  assert.equal(growth(800 * 1048576, before), "");
  assert.equal(growth(500 * 1048576, before), "");
  assert.match(growth(1358 * 1048576, before), /1,358 MB; 0\.1\.56 was 768 MB/);
});

test("the package leaves out Hermes's build cache, as a folder and as one file", () => {
  process.env.CHIEF_PAYLOAD_DIR ||= tmpdir();
  const config = createRequire(import.meta.url)("../../apps/desktop/electron-builder.config.cjs");
  const filter = config.extraResources.find((r) => r.to === "payload").filter;
  assert.ok(filter.includes("!uv-cache/**") && filter.includes("!uv-cache.hpkg"));
});
