// No package APIs or installed app are needed. The Windows tests compile the
// managed controls with a recorder in a private, disposable working directory.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";
import { createHash } from "node:crypto";
import held from "../transfer/held-start.cjs";
const { compareHeld } = held;
import holderTests from "./fixtures/holder-tests.cjs";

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
  replace("            var current = Inspect(deployment, from, plan.store);\n", "            deployment.FinalInspection();\n");
  replace("deployment.AddClosedAsync(restore ? plan.prior : plan.file, current, restore)", "deployment.RequestSeen(restore)");
  replace("            Inspect(deployment, to, plan.store);\n", "");
  for (const field of ["PriorPin", "PreviousEngine", "ManagedEngine"]) {
    replace("    const string " + field + " =", "    internal const string " + field + " =");
  }
  assert.doesNotMatch(source, /WindowsDeployment|InstalledPackage|LockedPackage|AddClosedAsync|\.msix|System\.Diagnostics/);
  return source;
}

// Python produced the four claims. The C# test issuer holds the protected
// journal outside its simulated restore root. Each method below runs in a
// fresh process. The JS reader cannot mint a challenge or an expected pin.
function crossRuntime(root, layout, claims) {
  const call = (...args) => run(root, path.join(root, "Fixture.exe"), [layout, ...args.map(String)]);
  const hash = data => createHash("sha256").update(data).digest("hex");
  assert.equal(call("prepare","forward"), "spent");
  for (const phase of ["prepared","healthy"]) {
    const claim = Buffer.from(claims[phase]);
    const source = Object.fromEntries(claim.toString("ascii").trimEnd().split("\n").slice(1).map(line => line.split("=")));
    const tx = source.transaction;
    const ticket = s => {
      const [transaction, p, challenge, scope, observation, issuedMs, expiresMs, connectors] = s.split("|");
      assert.equal(transaction, tx);
      assert.equal(p, phase);
      return {transaction,phase:p,challenge,scope,observation,issuedMs:Number(issuedMs),expiresMs:Number(expiresMs),connectors};
    };
    let used;
    const holder = {
      lease: () => hash("independent test lease"),
      issueChallenge: () => ticket(call("issue",phase)),
      recheckChallenge: (transaction,p,n) => ticket(call("recheck",p,n)),
      expectedDigest: (transaction,p,n) => call("expected",p,n),
      latestHead: () => Buffer.from(call("head",phase),"base64"),
      useChallengeOnce(transaction,p,n,...fields) {
        used = ["use",p,n,transaction,...fields];
        return call(...used) === "used";
      },
    };
    const observe = challenge => {
      const [previous,candidate] = call("observed",phase,challenge).split("|");
      const {scope,observation,profiles,inventory,oauth,capabilities} = source;
      const packets = { launch:Buffer.from("test launch"), evidence:Buffer.from("test evidence"), owner:Buffer.from("test owner") };
      return {transaction:tx,phase,challenge,scope,observation,issuedMs:Number(source.issuedMs),expiresMs:Number(source.expiresMs),
        connectors:inventory,profiles,inventory,previous,candidate,oauth,capabilities,packets};
    };
    const wire = q => Buffer.from(call("wire",phase,q.challenge),"base64");
    const result = compareHeld(holder,observe,wire,()=>({claim,expectedDigest:hash(claim)}));
    assert.equal(result.activation,"stop");
    assert.equal(result.digest,used[4]);
    assert.throws(()=>call(...used), /failed startup-bridge/);
  }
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
}, async t => {
  const { command, csc } = compiler();
  const root = mkdtempSync(path.join(tmpdir(), "chief-review-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const framework = path.join(process.env.SystemRoot, "Microsoft.NET", "Framework64", "v4.0.30319");
  const refs = ["mscorlib", "System", "System.Core", "System.Security"].map(name => path.join(framework, name + ".dll"));
  assert.ok(refs.every(name => existsSync(name)), "Windows .NET Framework 4.8 is required");
  const names = ["AuthorityStore", "Reservation", "Observe103", "ManagedTransfer", "PairedRegistration", "ExactAccess", "ReceiptProtocol", "DurableWitness"];
  for (const name of names) {
    const raw = readFileSync(path.join(managed, name + ".cs"), "utf8");
    const code = name === "PairedRegistration" ? recordOnly(raw) : raw;
    assert.doesNotMatch(code, /Windows\.Management|Windows\.ApplicationModel|PackageManager|System\.Net\b|Process\.Start/);
    writeFileSync(path.join(root, name + ".cs"), code);
  }
  const fixture = readFileSync(path.join(tests, "fixtures", "managed-transfer.cs.in"), "utf8");
  writeFileSync(path.join(root, "Fixture.cs"), fixture);
  writeFileSync(path.join(root, "Exact.cs"), readFileSync(path.join(tests, "fixtures", "managed-exact.cs.in")));
  const host = readFileSync(path.join(tests, "../transfer/authority/StartupSession.cs"), "utf8");
  assert.doesNotMatch(host, /Windows\.Management|Windows\.ApplicationModel|PackageManager|System\.Net\b|Process\.Start/);
  writeFileSync(path.join(root, "StartupSession.cs"), host);
  const compile = [
    "exec", csc, "/noconfig", "/nostdlib+", "/nologo", "/langversion:latest", "/nullable:enable",
    "/define:CHIEF_PAIR_ONLY;CHIEF_AUTHORITY_HOST", "StartupSession.cs", "/target:exe", "/deterministic+",
    ...refs.map(file => "/reference:" + file), ...names.map(name => name + ".cs"), "Fixture.cs", "Exact.cs",
  ];
  run(root, command, [...compile, "/out:Fixture.exe", "/main:ChiefUpdater.Fixture"]);
  // The only inputs are synthetic records from the Python contract test.
  // Use the same interpreter available to the repository's Python suite.
  const synthetic = path.resolve(tests, "../../hermes/tests/test_transfer_exact.py");
  const python = [process.env.pythonLocation, ...(process.env.PATH || "").split(path.delimiter)]
    .filter(dir => dir && path.isAbsolute(dir) && !/\\WindowsApps(?:\\|$)/i.test(dir))
    .map(dir => path.join(dir, "python.exe")).find(existsSync);
  assert.ok(python, "Use the same Python installation as the repository tests.");
  const claims = JSON.parse(run(root, python, ["-I","-B","-S","-c", [
    "import runpy,sys,time,json,hashlib",
    "produce=runpy.run_path(sys.argv[1])['fixture_claim']",
    "now=int(time.time()*1000)",
    "phases=['forward','return','prepared','healthy']",
    "print(json.dumps({p:produce(phase=p,transaction='a'*32,issued_ms=now-2000,expires_ms=now+3600000,observation=hashlib.sha256(p.encode()).hexdigest()).decode('ascii') for p in phases}))",
  ].join("\n"), synthetic]));
  for (const phase of ["forward","return","prepared","healthy"]) {
    assert.match(claims[phase], /^chief\.connector\.exact\.v2\n/);
    writeFileSync(path.join(root, phase + ".wire"), claims[phase]);
  }
  for (const layout of ["standard", "adopted"]) {
    const report = run(root, path.join(root, "Fixture.exe"), [layout]);
    assert.match(report, /^passed [1-9]\d* checks$/);
    t.diagnostic(layout + " " + report);
    crossRuntime(root,layout,claims);
    t.diagnostic(layout + " exact Python, C# and JavaScript startup receipts held and replay blocked");
  }
  writeFileSync(path.join(root, "HolderProbe.cs"), readFileSync(path.join(tests, "fixtures", "HolderProbe.cs.in")));
  run(root, command, [...compile, "HolderProbe.cs", "/out:HolderProbe.exe", "/main:ChiefUpdater.HolderProbe"]);
  const result = await holderTests.exercise(path.join(root, "HolderProbe.exe"), root);
  assert.equal(result.races, 2);
  assert.equal(result.cases, 34);
  assert.equal(result.refusalChecks, 71);
  t.diagnostic(result.processes + " Windows processes, " + result.refusalChecks + " expected refusals");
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
