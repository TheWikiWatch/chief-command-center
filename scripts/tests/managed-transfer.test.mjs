// No package APIs or installed app are needed. The Windows tests compile the
// managed controls with a recorder in a private, disposable working directory.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";

const tests = import.meta.dirname;
const managed = path.resolve(tests, "../../apps/desktop/updater-helper/Managed");

function replaceOne(source, original, replacement) {
  assert.equal(source.split(original).length, 2, "Review the registration recorder boundary");
  return source.replace(original, replacement);
}

// Keep the actual registration reads, binding, liveness, ordering, ambiguous
// result and settlement paths. Substitute only the media and OS operations.
// If any boundary moves, stop before compiling the fixture.
function recordOnly(raw) {
  let source = raw.replaceAll("\r\n", "\n");
  function span(start, end, text = "") {
    const a = source.indexOf(start);
    const b = source.indexOf(end);
    assert.ok(a >= 0 && b > a && a === source.lastIndexOf(start) && b === source.lastIndexOf(end));
    source = source.slice(0, a) + text + source.slice(b);
  }
  span("    static void Media(", "    static Observation Read(");
  span("    static InstalledPackage Inspect(", "    static async Task Settle(");
  const replace = (a, b) => { source = replaceOne(source, a, b); };
  replace([
    "            string from = restore ? plan.version : Previous;",
    "            string to = restore ? Previous : plan.version;",
    "            var deployment = new WindowsDeployment();",
    "            Inspect(deployment, from, plan.store);",
    "            Media(plan.prior, Previous, PriorBytes);",
    "            Media(plan.file, plan.version, plan.bytes);",
    "            prior = LockedPackage.Open(plan.prior, PriorPin, false);",
    "            next = LockedPackage.Open(plan.file, plan.hash, false);",
  ].join("\n"), [
    "            var deployment = Fixture.Active;",
    "            prior = new MemoryStream();",
    "            next = new MemoryStream();",
  ].join("\n"));
  replace("LockedPackage? prior", "IDisposable? prior");
  replace("            var current = Inspect(deployment, from, plan.store);\n", "");
  replace("deployment.AddClosedAsync(restore ? plan.prior : plan.file, current, restore)", "deployment.RequestSeen(restore)");
  replace("            Inspect(deployment, to, plan.store);\n", "");
  for (const field of ["PriorPin", "PreviousEngine", "ManagedEngine"]) {
    replace("    const string " + field + " =", "    internal const string " + field + " =");
  }
  assert.doesNotMatch(source, /WindowsDeployment|InstalledPackage|LockedPackage|AddClosedAsync|\.msix|System\.Diagnostics/);
  return source;
}

function compiler() {
  const roots = [process.env.DOTNET_ROOT, process.env.ProgramFiles && path.join(process.env.ProgramFiles, "dotnet")];
  for (const dir of roots.filter(Boolean)) {
    const command = path.join(dir, "dotnet.exe");
    const sdk = path.join(dir, "sdk");
    if (!existsSync(command) || !existsSync(sdk)) continue;
    const versions = readdirSync(sdk).filter(v => /^\d+\.\d+\.\d+$/.test(v) && Number(v.split(".")[0]) >= 8);
    for (const version of versions.sort((a, b) => b.localeCompare(a, "en", { numeric: true }))) {
      const csc = path.join(sdk, version, "Roslyn", "bincore", "csc.dll");
      if (existsSync(csc)) return { command, csc };
    }
  }
  assert.fail("Install a Windows .NET SDK 8 or later to run the managed regression test.");
}

function run(cwd, command, args) {
  const system = process.env.SystemRoot;
  const env = {
    SystemRoot: system, WINDIR: system, PATH: path.join(system, "System32"),
    DOTNET_NOLOGO: "1", DOTNET_CLI_TELEMETRY_OPTOUT: "1", DOTNET_SKIP_FIRST_TIME_EXPERIENCE: "1",
    DOTNET_GENERATE_ASPNET_CERTIFICATE: "false", DOTNET_CLI_WORKLOAD_UPDATE_NOTIFY_DISABLE: "1",
    DOTNET_MULTILEVEL_LOOKUP: "0", DOTNET_ADD_GLOBAL_TOOLS_TO_PATH: "false",
  };
  for (const key of ["TEMP", "TMP", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "DOTNET_CLI_HOME", "NUGET_PACKAGES"]) {
    env[key] = cwd;
  }
  const result = spawnSync(command, args, { cwd, windowsHide: true, timeout: 90000, encoding: "utf8", env });
  // Never print a local root, compiler command, exception or record contents.
  const messages = [result.stdout, result.stderr].join("\n");
  const errors = messages.match(/(?:error CS\d+|failed [a-z0-9-]+)/g) || [];
  assert.equal(result.status, 0, "Managed fixture failed " + (errors.join(", ") || result.error?.code || "without a result"));
  return result.stdout.trim();
}

test("Managed reservations and recovery use the recorded Windows boundary", {
  skip: process.platform !== "win32" && "Windows file identities and current-user data protection are required",
}, t => {
  const { command, csc } = compiler();
  const root = mkdtempSync(path.join(tmpdir(), "chief-review-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const framework = path.join(process.env.SystemRoot, "Microsoft.NET", "Framework64", "v4.0.30319");
  const refs = ["mscorlib", "System", "System.Core", "System.Security"].map(name => path.join(framework, name + ".dll"));
  assert.ok(refs.every(name => existsSync(name)), "Windows .NET Framework 4.8 is required");
  const names = ["AuthorityStore", "Reservation", "Observe103", "ManagedTransfer", "PairedRegistration"];
  for (const name of names) {
    const raw = readFileSync(path.join(managed, name + ".cs"), "utf8");
    const code = name === "PairedRegistration" ? recordOnly(raw) : raw;
    assert.doesNotMatch(code, /Windows\.Management|Windows\.ApplicationModel|PackageManager|System\.Net\b|Process\.Start/);
    writeFileSync(path.join(root, name + ".cs"), code);
  }
  const fixture = readFileSync(path.join(tests, "fixtures", "managed-transfer.cs.in"), "utf8");
  writeFileSync(path.join(root, "Fixture.cs"), fixture);
  run(root, command, [
    "exec", csc, "/noconfig", "/nostdlib+", "/nologo", "/langversion:latest", "/nullable:enable",
    "/define:CHIEF_PAIR_ONLY", "/target:exe", "/deterministic+", "/out:Fixture.exe", "/main:ChiefUpdater.Fixture",
    ...refs.map(file => "/reference:" + file), ...names.map(name => name + ".cs"), "Fixture.cs",
  ]);
  for (const layout of ["standard", "adopted"]) {
    const report = run(root, path.join(root, "Fixture.exe"), [layout]);
    assert.match(report, /^passed [1-9]\d* checks$/);
    t.diagnostic(layout + " " + report);
  }
});

// The alternate helper cannot be selected by an ordinary job, ambient build
// property or environment variable. The actual deployment path needs a later
// reviewed provider. Keep the fixture under scripts/tests, outside the helper.
test("The normal updater excludes the paired controller", () => {
  const source = relative => readFileSync(path.resolve(managed, "..", relative), "utf8").replaceAll("\r\n", "\n");
  const project = source("ChiefUpdater.csproj");
  const script = source("../scripts/build-updater.mjs");
  const startup = source("Program.cs");
  assert.match(script, /"build", project, "-c", "Release", "-p:ChiefPairedBuild=false"/);
  assert.match(project, /<ItemGroup Condition="'\$\(ChiefPairedBuild\)' != 'true'">\s*<Compile Remove="Managed\/\*\*\/\*\.cs" \/>/);
  assert.match(project, /<AssemblyName>ChiefTransferController<\/AssemblyName>/);
  assert.match(project, /<OutputPath>bin\/Transfer\/\$\(Configuration\)\/<\/OutputPath>/);
  assert.match(startup, /#if CHIEF_PAIR_ONLY\s+\/\/[^\n]*\n\s*return args\.Length == 0 \? ManagedTransfer\.Run\(\) : 3;\n#else\s+var options = Options\.Parse/);
  for (const file of readdirSync(managed).filter(s => s.endsWith(".cs"))) {
    const managedFile = source("Managed/" + file);
    assert.match(managedFile, /^#if CHIEF_PAIR_ONLY\s/);
    assert.doesNotMatch(managedFile, /partial void OpenAuthorized\([^)]*\)\s*(\{|=>)/);
  }
});
