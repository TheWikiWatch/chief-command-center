// electron-builder afterPack: compiles the packaged Python once, here, so nobody's PC has to.
//
// The installed package is read-only and its folder's name changes with every version, so until 0.1.63 the first start
// after each update compiled Hermes again into the app's data folder: 62 to 68 seconds instead of 25 to 29. The
// compiled files sit beside their sources, made from the very files the package carries by the Python it carries.
//
// `unchecked-hash`: Windows gives installed files its own dates, which would make ordinary (date-checked) compiled files
// look stale. The package can't be edited after it is signed, so there is nothing to check them against.
const { spawnSync } = require("node:child_process");
const { existsSync, readdirSync, writeFileSync } = require("node:fs");
const path = require("node:path");

/** What the gateway, the dashboard's Python children and the setup tools load, under resources/. */
const FOLDERS = ["payload/hermes-agent", "payload/venv/Lib/site-packages", "plugins", "backup", "python"];
/** Written last: src/runtime.ts reads the compiled files from the package only when it is there. */
const MARKER = "bytecode.json";
/** A few sources never compile (templates, tests of broken files); most of them missing means something went wrong. */
const ENOUGH = 0.95;

const isPython = (dir) => (name) => /^python-3\.\d+/.test(name) && existsSync(path.join(dir, name, "python.exe"));

function count(dir, found = { py: 0, pyc: 0 }) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    if (entry.isDirectory()) count(path.join(dir, entry.name), found);
    else if (entry.name.endsWith(".py")) found.py++;
    else if (entry.name.endsWith(".pyc")) found.pyc++;
  }
  return found;
}

function compile(resources, run = spawnSync) {
  const tools = path.join(resources, "payload", "tools");
  const home = readdirSync(tools).find(isPython(tools));
  if (!home) throw new Error("bytecode: the package has no Python to compile with.");
  const python = path.join(tools, home, "python.exe");
  const folders = [...FOLDERS.map((f) => path.join(resources, f)), path.join(tools, home, "Lib")].filter((f) => existsSync(f));
  // -s/-p: this PC's build folder stays out of the compiled files (tracebacks use the installed path either way).
  const done = run(python, ["-I", "-m", "compileall", "-qq", "-j", "4", "--invalidation-mode", "unchecked-hash", "-s", resources, "-p", "chief", ...folders], { encoding: "utf8", windowsHide: true });
  if (done.error) throw done.error;
  const total = folders.map((f) => count(f)).reduce((a, b) => ({ py: a.py + b.py, pyc: a.pyc + b.pyc }));
  if (!total.py || total.pyc < total.py * ENOUGH) {
    throw new Error(`bytecode: only ${total.pyc} of ${total.py} Python files compiled. ${String(done.stderr || "").slice(-500)}`);
  }
  writeFileSync(path.join(resources, "payload", MARKER), JSON.stringify({ python: home, files: total.pyc }));
  return total;
}

exports.compile = compile;
exports.default = async (context) => {
  const started = Date.now();
  const total = compile(path.join(context.appOutDir, "resources"));
  console.log(`  • compiled Python  files=${total.pyc} seconds=${Math.round((Date.now() - started) / 1000)}`);
};
