#!/usr/bin/env node
// `npm run check`: every check. They don't depend on each other, so up to four run side by side (`--serial`: one at a
// time), each one's output is printed whole when it ends, and all of them run even when one fails. Each starts from a
// slim PATH (scripts/slim-env.mjs) so the nested npm runs inside them still find their tools on a PC with a long PATH.
import { spawn } from "node:child_process";
import os from "node:os";
import path from "node:path";

import { slimEnv } from "./slim-env.mjs";

const repo = path.resolve(import.meta.dirname, "..");
const env = slimEnv();
// Longest first, so the short ones fill in behind them.
const steps = [
  "npm --prefix apps/desktop test",
  // The bridge's tests in two halves by file name (test_a… to test_l…, then the rest).
  'python -B -m unittest discover -s hermes/tests -p "test_[a-l]*.py"',
  'python -B -m unittest discover -s hermes/tests -p "test_[!a-l]*.py"',
  "npm --prefix apps/web test",
  // The release and repository tools (scripts/tests): Node's own test runner, which expands the pattern itself.
  'node --test "scripts/tests/*.test.mjs"',
  "npm --prefix apps/web run lint",
  "npm --prefix apps/web run typecheck",
  "npm run lint:python",
  "npm --prefix apps/desktop run typecheck",
  "python -B -m unittest discover -s backup/tests",
  "npm run privacy",
];
const lanes = process.argv.includes("--serial") ? 1 : Math.min(4, Math.max(1, Math.floor(os.availableParallelism() / 4)));

const run = (step) =>
  new Promise((resolve) => {
    const began = Date.now();
    const out = [];
    const child = spawn(step, { cwd: repo, shell: true, env, stdio: ["ignore", "pipe", "pipe"], windowsHide: true });
    child.stdout.on("data", (d) => out.push(d));
    child.stderr.on("data", (d) => out.push(d));
    const end = (code) => {
      const took = `${Math.round((Date.now() - began) / 1000)}s`;
      process.stdout.write(`\n── ${step} (${took})\n`);
      process.stdout.write(Buffer.concat(out));
      console.log(code === 0 ? `✓ ${step} (${took})` : `✗ ${step} failed (exit ${code}, ${took}).`);
      resolve({ step, code });
    };
    child.on("error", (e) => (out.push(Buffer.from(`${e.message}\n`)), end(1)));
    child.on("close", (code) => end(code ?? 1));
  });

const queue = [...steps];
const results = [];
await Promise.all(
  Array.from({ length: lanes }, async () => {
    while (queue.length) results.push(await run(queue.shift()));
  }),
);
const failed = results.filter((r) => r.code !== 0);
if (failed.length) {
  console.error(`\n✗ ${failed.length} of ${steps.length} checks failed:\n${failed.map((r) => `  ${r.step} (exit ${r.code})`).join("\n")}`);
  process.exitCode = 1;
}
