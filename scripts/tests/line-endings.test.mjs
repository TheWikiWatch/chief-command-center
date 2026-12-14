// scripts/line-endings.mjs: a release refuses a checkout whose files have other line endings than the index.
// Run: node --test "scripts/tests/*.test.mjs"
import assert from "node:assert/strict";
import test from "node:test";
import { convertedFiles, lineEndingProblem } from "../line-endings.mjs";

const listing = [
  "i/lf    w/lf    attr/                 \tapps/desktop/src/main.ts",
  "i/lf    w/crlf  attr/                 \tapps/desktop/src/updater.ts",
  "i/crlf  w/crlf  attr/                 \tapps/desktop/src/ipc.ts",
  "i/crlf  w/lf    attr/                 \tapps/web/app/page.tsx",
  "i/-text w/-text attr/-text            \thermes/patches/0002-windows-dm-profile.patch",
  "i/lf    w/crlf  attr/text eol=crlf    \tpackaging/tester/update-chief.template.cmd",
  "i/mixed w/mixed attr/                 \t.gitattributes",
  "i/none  w/none  attr/                 \tempty.txt",
  "",
].join("\n");

test("names the files whose working copy differs from the index, either way", () => {
  assert.deepEqual(convertedFiles(listing), ["apps/desktop/src/updater.ts", "apps/web/app/page.tsx"]);
});

test("a checkout with the committed bytes passes: CRLF files in the index, and eol attributes, included", () => {
  const clean = listing
    .split("\n")
    .filter((l) => !l.endsWith("updater.ts") && !l.endsWith("page.tsx"))
    .join("\n");
  assert.deepEqual(convertedFiles(clean), []);
  assert.equal(lineEndingProblem(clean), "");
});

test("the refusal says how many files and how to fix the checkout", () => {
  const problem = lineEndingProblem(listing);
  assert.match(problem, /2 files differ/);
  assert.match(problem, /core\.autocrlf false/);
});
