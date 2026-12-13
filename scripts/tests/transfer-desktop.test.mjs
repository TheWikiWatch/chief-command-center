import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { checkDesktop } from "./fixtures/managed-start.mjs";

// The managed transfer controller is merged but off (the ordinary release path ships Hermes upgrades). Its overlay
// was reviewed against the daily desktop of this commit, hunk by hunk with exact hashes, so it is checked against
// exactly those sources; the daily desktop has moved on since, and using the overlay again needs a new review.
const REVIEWED_DAILY = "905854ed52024cf66705033c6706237172d87f11";
const repo = fileURLToPath(new URL("../..", import.meta.url));
const desktop = path.join(repo, "apps", "desktop");

function reviewedDesktop() {
  const out = mkdtempSync(path.join(tmpdir(), "chief-reviewed-desktop-"));
  const show = (file) => execFileSync("git", ["-C", repo, "show", `${REVIEWED_DAILY}:apps/desktop/${file}`], { maxBuffer: 64 << 20 });
  const names = execFileSync("git", ["-C", repo, "ls-tree", "--name-only", `${REVIEWED_DAILY}:apps/desktop/src`], { encoding: "utf8" })
    .split("\n").filter((name) => name.endsWith(".ts"));
  mkdirSync(path.join(out, "src"));
  for (const name of names) writeFileSync(path.join(out, "src", name), show(`src/${name}`));
  for (const file of ["package.json", "tsconfig.json", "electron-builder.config.cjs"]) writeFileSync(path.join(out, file), show(file));
  return out;
}

checkDesktop({ desktop: reviewedDesktop(), dependencies: desktop, readers: fileURLToPath(new URL("../transfer", import.meta.url)) });

test("the daily desktop never loads the managed controller", () => {
  for (const name of readdirSync(path.join(desktop, "src")).filter((file) => file.endsWith(".ts"))) {
    assert.doesNotMatch(readFileSync(path.join(desktop, "src", name), "utf8"), /scripts[\\/]transfer|\.\/managed-(?:shell|custody|lifecycle)/, name);
  }
  assert.equal(JSON.parse(readFileSync(path.join(desktop, "package.json"), "utf8")).main, "dist/main.js");
  assert.doesNotMatch(readFileSync(path.join(desktop, "electron-builder.config.cjs"), "utf8"), /scripts["', /\\]+transfer/);
});
