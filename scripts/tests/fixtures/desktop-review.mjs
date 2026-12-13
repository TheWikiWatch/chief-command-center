// In-memory source review. This has no file output or application startup path.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync, readdirSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const overlay = fileURLToPath(new URL("../../transfer/desktop", import.meta.url));
const source = file => readFileSync(file, "utf8").replaceAll("\r\n", "\n");
const hash = text => createHash("sha256").update(text).digest("hex");
const modules = [
  "eligibility", "entry-gate", "first-start", "inspect-held-start", "main", "managed-approval",
  "managed-custody", "managed-lifecycle", "managed-package", "managed-releases", "managed-shell", "offer",
];
const edits = ["boot", "gateway", "ipc", "quitting", "runtime", "store", "supervisor", "updater", "web", "window"];

// Apply only known hunks, in order, with exact context and both normalized
// file hashes. A drifted baseline requires a new review, never fuzzy matching.
function applyReview(table, patch) {
  assert(patch.endsWith("\n"));
  const lines = patch.slice(0, -1).split("\n");
  let i = 0;
  for (const name of edits) {
    const input = table.get(name);
    const [from, before] = lines[i++].split("\t");
    const [to, after] = lines[i++].split("\t");
    assert.equal(from, "--- daily/" + name + ".ts");
    assert.equal(to, "+++ managed/" + name + ".ts");
    assert.equal(hash(input), before, name + " baseline changed");
    const prior = input.split("\n");
    const result = [];
    let pos = 0;
    while (lines[i]?.startsWith("@@ ")) {
      const h = /^@@ -(\d+),(\d+) \+(\d+),(\d+) @@$/.exec(lines[i++]);
      assert(h);
      const [, start, size, next, count] = h.map(Number);
      assert(pos <= start - 1 && start <= prior.length);
      result.push(...prior.slice(pos, start - 1));
      pos = start - 1;
      assert.equal(result.length, next - 1);
      while (pos < start - 1 + size || result.length < next - 1 + count) {
        const line = lines[i++];
        const op = line === "" ? " " : line[0];
        assert([" ", "+", "-"].includes(op));
        if (op !== "+") assert.equal(prior[pos++], line.slice(1));
        if (op !== "-") result.push(line.slice(1));
      }
      assert.equal(pos, start - 1 + size);
      assert.equal(result.length, next - 1 + count);
    }
    result.push(...prior.slice(pos));
    const text = result.join("\n");
    assert.equal(hash(text), after, name + " review changed");
    table.set(name, text);
  }
  assert.equal(i, lines.length);
}

// The review overlay is intentionally excluded from the desktop's normal
// tsconfig, Electron builder and updater. A separate host overlays only the
// named sources in memory and exercises the ordinary TypeScript compiler.
export function review({ desktop, readers, dependencies = desktop }) {
  const ts = createRequire(path.join(dependencies, "package.json"))("typescript");
  const daily = path.join(desktop, "src");
  const sourceRoot = path.join(dependencies, "src");
  const files = new Map();
  for (const name of readdirSync(daily).filter(file => file.endsWith(".ts"))) {
    files.set(name.slice(0, -3), source(path.join(daily, name)));
  }
  assert.equal(files.size, 34);
  for (const body of files.values()) assert.doesNotMatch(body, /scripts[\\/]transfer|\.\/managed-(?:shell|custody|lifecycle)/);
  const dailyEntry = files.get("main");
  assert.match(dailyEntry, /requestSingleInstanceLock/);
  assert.equal(JSON.parse(source(path.join(desktop, "package.json"))).main, "dist/main.js");
  assert.doesNotMatch(source(path.join(desktop, "electron-builder.config.cjs")), /scripts["', /\\]+transfer/);
  const inputs = readdirSync(overlay).filter(file => file.endsWith(".ts") &&
    file !== "build-offer.ts" && file !== "offer-pins.ts").sort();
  assert.deepEqual(inputs, modules.map(name => name + ".ts").sort());
  applyReview(files, source(path.join(overlay, "daily.patch")));
  for (const name of modules) {
    assert.equal(files.has(name), name === "main");
    files.set(name, source(path.join(overlay, name + ".ts")));
  }
  assert.equal(files.size, 45);
  const config = JSON.parse(source(path.join(desktop, "tsconfig.json")));
  const options = ts.convertCompilerOptionsFromJson(config.compilerOptions, dependencies);
  assert.deepEqual(options.errors, []);
  const opts = { ...options.options, typeRoots: [path.join(dependencies, "node_modules/@types")] };
  const input = new Map([...files].map(([id, text]) => [path.join(sourceRoot, id + ".ts"), text]));
  const host = ts.createCompilerHost(opts);
  const fallback = { ...host };
  const key = file => path.normalize(file);
  host.getCurrentDirectory = () => dependencies;
  host.fileExists = file => input.has(key(file)) || fallback.fileExists(file);
  host.readFile = file => input.get(key(file)) ?? fallback.readFile(file);
  host.getSourceFile = (file, ver, ...args) => input.has(key(file)) ?
    ts.createSourceFile(file, input.get(key(file)), ver, true) : fallback.getSourceFile(file, ver, ...args);
  const program = ts.createProgram([...input.keys()], opts, host);
  for (const [file, text] of input) assert.equal(program.getSourceFile(file)?.text, text);
  const errors = ts.getPreEmitDiagnostics(program);
  if (errors.length) throw new Error(ts.formatDiagnostics(errors, host));
  const output = new Map();
  const result = program.emit(undefined, (file, body, bom, _, sources) => {
    const name = path.basename(file, ".js");
    assert.equal(path.extname(file), ".js");
    assert(!bom && !output.has(name) && files.has(name) && sources.length === 1);
    assert.equal(sources[0].text, files.get(name));
    output.set(name, body);
  });
  assert(!result.emitSkipped && !result.diagnostics.length);
  assert.deepEqual([...output.keys()].sort(), [...files.keys()].sort());
  for (const file of ["held-start.cjs", "receipt.cjs"]) output.set(file, source(path.join(readers, file)));
  assert.equal(source(path.join(daily, "main.ts")), dailyEntry);
  return output;
}
