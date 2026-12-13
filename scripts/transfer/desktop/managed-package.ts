// Distribution-only admission for the one reviewed managed payload. There is
// deliberately no fallback to the old provisioning script or a supplied key.
import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { closeSync, existsSync, fstatSync, lstatSync, openSync, readFileSync, realpathSync } from "node:fs";
import { win32 as path } from "node:path";
import { app, safeStorage } from "electron";
import { payloadLayout, type PayloadLayout } from "./env";
import type { GatewayConfig } from "./gateway";
import type { DesktopPaths } from "./paths";
import type { Store } from "./store";
import { recordInstall } from "./release-history";
import { DOMAIN, PREDECESSOR, PREVIOUS, RELEASE, MAX, canonical, checkContinuity, checkOwner, fixedDir, hex, masterScope, recheck,
  requireProof, scopedEnvironment, sha, validateJournal, type Journal, type Scope } from "./managed-approval";
import { take, type Entry, type EntryCheckpoint } from "./entry-gate";
import { APPROVED } from "./managed-releases";

const SOURCE = PREDECESSOR;
const FAMILY = "ChiefCommandCenter";
const PUBLISHER = "r5zc1yrh12rm4";
const ACTIONS = ["recheck", "attest", "healthy", "reconcile", "released", "hold", "restore", "restore-before-start"] as const;
type Action = typeof ACTIONS[number];
type IO = (action: Action, input: Buffer) => Promise<Buffer>;

function localFile(name: string, limit: number, unique = false): Buffer {
  fixedDir(name);
  const old = lstatSync(name,{bigint:true});
  requireProof(old.isFile() && !old.isSymbolicLink() && (!unique || old.nlink === 1n) &&
    old.size > 0n && old.size <= BigInt(limit) && realpathSync.native(name).toLowerCase() === name.toLowerCase());
  const fd = openSync(name,"r");
  try {
    const bytes = readFileSync(fd);
    const current = fstatSync(fd, {bigint:true});
    requireProof(current.ino === old.ino && (!old.dev || current.dev === old.dev) && current.mtimeNs === old.mtimeNs &&
      (!unique || current.nlink === 1n) && current.size === old.size && BigInt(bytes.length) === old.size);
    return bytes;
  } finally {
    closeSync(fd);
  }
}

function releaseFor(version: string) {
  const rows = APPROVED.filter(row => row.version === version);
  const parts = version.split(".");
  requireProof(rows.length === 1 && /^(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)$/.test(version) &&
    parts.every(n => Number(n) <= 65535) && (Number(parts[0]) > 0 || Number(parts[1]) > 1 ||
      (Number(parts[1]) === 1 && Number(parts[2]) > 56)));
  const row = rows[0];
  requireProof(hex(row.controller) && hex(row.standard) && hex(row.adopted));
  return row;
}

function packagedPaths(paths: DesktopPaths, version: string) {
  const tag = releaseFor(version);
  const dir = fixedDir(process.resourcesPath);
  const family = FAMILY+"_"+version+".0_x64__"+PUBLISHER;
  const packageDir = path.dirname(path.dirname(dir));
  requireProof(process.platform === "win32" && process.windowsStore === true && app.isPackaged &&
    app.getVersion() === version && path.basename(packageDir) === family &&
    path.basename(path.dirname(packageDir)) === "WindowsApps" &&
    dir === path.join(packageDir,"app","resources") && process.execPath === path.join(packageDir,"app","Chief Command Center.exe") &&
    paths.payload === path.join(dir,"payload"));
  const helper = path.join(dir, "python", "chief_managed_controller.py");
  const layout = payloadLayout(paths.payload);
  requireProof(layout.python === path.join(paths.payload,"tools","python-3.14.9+20261021-win32-x64","python.exe") &&
    layout.launcher === path.join(paths.payload,"bin","hermes.exe") &&
    canonical(layout.pythonPath) === canonical([path.join(paths.payload,"venv","Lib","site-packages"),path.join(paths.payload,"hermes-agent")]));
  const checks: [string,string][] = [
    [helper,tag.controller], [layout.python,RELEASE.interpreter], [layout.launcher,RELEASE.launcher],
    [path.join(paths.payload,"manifest.json"),RELEASE.manifest],
    [path.join(paths.payload,"hermes-agent","install-stamp.json"), RELEASE.stamp],
  ];
  for (const [file, pin] of checks) requireProof(sha(localFile(file, 16 * 1024 * 1024)) === pin);
  return { tag, layout, helper };
}

// One fixed executable, one immutable program, no shell and a single, anonymous
// inherited pipe exchange. No bridge secret, login, user PATH or credential IPC.
export function exchange(python: string, helper: string, env: Record<string,string>, cwd: string): IO {
  return (action, input) => new Promise((resolve, reject) => {
    requireProof(ACTIONS.includes(action) && input.length > 0 && input.length <= MAX);
    const child = spawn(python,["-I","-B","-S",helper,action], {
      shell:false, windowsHide:true, env, cwd, stdio:["pipe","pipe","ignore"],
    });
    const chunks: Buffer[] = [];
    let bytes = 0;
    let ended = false;
    const fail = () => {
      if (ended) return;
      ended = true;
      clearTimeout(timer);
      child.stdin.destroy();
      child.stdout.resume();
      reject(new Error("The managed controller did not verify this operation."));
    };
    // An uncertain controller may still hold the lease. Do not signal it or retry.
    const timer = setTimeout(fail, 90_000);
    child.once("error", fail);
    child.stdin.once("error", fail);
    child.stdout.once("error", fail);
    child.stdout.on("data", (chunk: Buffer) => {
      if (ended) return;
      bytes += chunk.length;
      if (bytes > MAX) return fail();
      chunks.push(chunk);
    });
    child.once("close", (code, signal) => {
      if (ended) return;
      if (code !== 0 || signal || !bytes) return fail();
      ended = true;
      clearTimeout(timer);
      resolve(Buffer.concat(chunks));
    });
    child.stdin.end(input);
  });
}

const tickets = new WeakMap<object, { config: GatewayConfig; consume: () => void }>();
export type GatewayTicket = { readonly transaction: string };
export function consumeGateway(ticket: GatewayTicket): GatewayConfig {
  const grant = tickets.get(ticket);
  tickets.delete(ticket);
  requireProof(grant);
  // The next instruction might enter spawn and lose its reply. From this point
  // even a synchronous exception or no child.pid is an uncertain launch.
  grant.consume();
  return grant.config;
}

type Restore = { transactionId:string; receiptSha256:string; newerBackup:string };
type Transition = { before:string; after:string; version:string; key:string };
type Active = "idle" | "checking" | "issued" | "online" | "healthy" | "released" | "hold";

export class ManagedPackage {
  private state: Active = "idle";
  private activePid = 0;
  private stopped = false;
  private locksReleased = false;
  private recoveryChecked = false;
  private admissionUncertain = false;
  private dispatched = false;
  private holdAck?: Promise<boolean>;
  private outstanding?: GatewayTicket;
  private readonly scope: Scope;
  private journal: Journal;
  private readonly layout: PayloadLayout;
  private readonly io: IO;
  private readonly ownerFile: string;
  private readonly bridge: string;
  private readonly version: string;
  private readonly originalDesktop: string;
  private interrupted: boolean;

  private readonly entry: ReturnType<typeof take>;
  constructor(private paths: DesktopPaths, private store: Store, input: Entry) {
    this.entry = take(input,paths,store);
    this.version = app.getVersion();
    const parts = packagedPaths(paths, this.version);
    const local = fixedDir(process.env.LOCALAPPDATA || "");
    const user = fixedDir(process.env.USERPROFILE || "");
    const workspace = path.join(local, "ChiefCommandCenter");
    requireProof(!store.problem && paths.data === workspace && paths.appDir === path.join(workspace,"app") &&
      paths.locks === path.join(workspace,"locks") && paths.secrets === path.join(paths.appDir,"secrets") &&
      safeStorage.isEncryptionAvailable());
    this.scope = masterScope(local,user,store.value,store.startup53);
    this.ownerFile = path.join(paths.appDir,"engine-owner.json");
    this.bridge = parts.tag[this.scope.layout];
    this.layout = parts.layout;
    this.journal = this.readJournal();
    // A committed controller receipt plus .56 metadata is recoverable only
    // with the independently recorded transition. It cannot admit a child.
    this.interrupted = this.journal.phase === "healthy" && store.value.lastVersion === SOURCE;
    this.originalDesktop = this.desktopHash();
    const previous = this.journal.phase === "prepared" || this.interrupted;
    const expected = previous ? SOURCE : this.version;
    const s = store.value;
    requireProof(s.lastVersion === expected && s.healthyVersion === expected && s.bootAttempts?.version === expected &&
      s.bootAttempts.count === 0 && s.lastHermes === (previous ? PREVIOUS : RELEASE.engine) &&
      s.dataSchema === 1 && s.provisionKey.startsWith(expected+":") && /^[0-9a-f]{1,8}$/.test(s.provisionKey.slice(expected.length+1)));
    checkOwner(this.journal,this.scope,this.owner());
    const env: Record<string,string> = {
      ...scopedEnvironment(this.scope,workspace), CHIEF_OWNER_RECEIPT:this.journal.receipt,
      HERMES_BIN:this.layout.launcher, LOCALAPPDATA:local, USERPROFILE:user, PYTHONIOENCODING:"utf-8",
    };
    for (const name of ["SystemRoot","WINDIR","TEMP","TMP","APPDATA"]) {
      const value = process.env[name];
      if (value) env[name] = value;
    }
    this.confirmEntry("clear");
    this.io = exchange(this.layout.python, parts.helper, env, path.dirname(parts.helper));
  }
  get root() { return this.scope.root; }
  private phase(): Active { return this.state; }
  private desktopHash() {
    return sha(localFile(path.join(this.paths.appDir,"desktop.json"), 4 * 1024 * 1024, true));
  }
  private transition(key:string) {
    requireProof(key.startsWith(this.version+":") && /^[0-9a-f]{1,8}$/.test(key.slice(this.version.length+1)) &&
      this.originalDesktop === this.desktopHash() && !existsSync(path.join(this.paths.appDir,"desktop.json.tmp")) &&
      !existsSync(path.join(this.paths.appDir,"update-history.json.tmp")) &&
      !existsSync(path.join(this.paths.appDir,"restore","restore-journal.json")));
    const version = this.version;
    const change = { bootAttempts:{version,count:0}, lastVersion:version, healthyVersion:version,
      lastHermes:RELEASE.engine, dataSchema:1, provisionKey:key };
    const after = sha(JSON.stringify({...this.store.value,...change},null,2));
    return { proof:{before:this.originalDesktop,after,version,key}, change };
  }
  private commit(proof:Transition) {
    this.unchanged();
    const plan = this.transition(proof.key);
    requireProof(canonical(plan.proof) === canonical(proof));
    // recordInstall is idempotent if the previous interruption occurred
    // between recording this installation and replacing desktop.json.
    recordInstall(this.paths.appDir,this.version,SOURCE);
    requireProof(this.originalDesktop === this.desktopHash());
    this.store.save(plan.change);
    requireProof(this.desktopHash() === proof.after);
    this.interrupted = false;
  }
  private repaired=false;
  get reconciled() {return this.repaired;}
  async reconcile(key:string) {
    if (!this.interrupted) return;
    requireProof(this.state === "idle" && !this.dispatched && !this.stopped);
    this.state = "checking";
    try {
      this.unchanged();
      this.confirmEntry("clear");
      const {proof} = this.transition(key);
      await this.confirm("reconcile",undefined,undefined,proof);
      requireProof(this.phase() === "checking" && !this.stopped);
      this.confirmEntry("clear");
      this.commit(proof);
      this.repaired=true;
      this.state = "idle";
    } catch (e) { this.hold(); throw e; }
  }
  prepare() {
    requireProof(!this.interrupted && this.state === "idle" && !this.stopped);
    packagedPaths(this.paths,this.version);
    this.unchanged();
    this.confirmEntry("clear");
  }
  available(pid: number | undefined) {
    return !this.stopped && pid === this.activePid && (this.state === "online" || this.state === "healthy");
  }
  private cancelled = false;
  private lostReply = false;
  cancelStart() { this.cancelled = true; }
  async stoppedForExit() {
    if (this.state === "released") return !this.lostReply && this.stopped && this.locksReleased;
    this.hold();
    const held = await this.holdAck;
    // A missing launch PID after an admission request is ambiguous. Keep
    // both copies for independent recovery even with a confirmed hold.
    return !this.lostReply && held === true && (this.dispatched
      ? this.stopped && this.locksReleased : !this.admissionUncertain);
  }
  private confirmEntry(at: EntryCheckpoint) {
    requireProof(!this.cancelled);
    const read = (name: string) => {
      const file=path.join(this.paths.appDir,name);
      requireProof(!existsSync(file+".tmp") && !existsSync(file+".staging"));
      return localFile(file,MAX+4096,true);
    };
    const clear=(name: string) => Buffer.from(safeStorage.decryptString(read(name)), "utf8");
    this.entry({launch:clear("engine-launch.dpapi"), evidence:clear("engine-evidence.dpapi"),
      owner:read("engine-owner.json")},this.interrupted,at);
    requireProof(this.desktopHash()===this.originalDesktop);
  }
  private owner() { return localFile(this.ownerFile,MAX,true); }
  private readJournal() {
    const raw = localFile(path.join(this.paths.appDir,"engine-launch.dpapi"),MAX+4096,true);
    const journal = validateJournal(Buffer.from(safeStorage.decryptString(raw),"utf8"),this.scope,this.bridge);
    const evidence = path.join(this.paths.appDir,"engine-evidence.dpapi");
    requireProof(!existsSync(evidence+".tmp") && !existsSync(evidence+".staging"));
    const sealed = localFile(evidence,MAX+4096,true);
    checkContinuity(journal,Buffer.from(safeStorage.decryptString(sealed),"utf8"));
    return journal;
  }
  private unchanged() {
    requireProof(canonical(this.readJournal()) === canonical(this.journal) &&
      canonical(masterScope(process.env.LOCALAPPDATA || "",process.env.USERPROFILE || "",
        this.store.value,this.store.startup53)) === canonical(this.scope));
    checkOwner(this.journal,this.scope,this.owner());
  }
  async ticket(env: Record<string,string>, logFile: string): Promise<GatewayTicket> {
    requireProof(!this.interrupted && this.state === "idle" && !this.stopped);
    this.state = "checking";
    try {
      packagedPaths(this.paths,this.version);
      this.unchanged();
      const required = scopedEnvironment(this.scope,this.paths.data);
      for (const [key,value] of Object.entries(required)) requireProof(env[key] === value);
      const allowed = new Set([...Object.keys(required),"HERMES_BIN","CHIEF_DASHBOARD_TOKEN","CHIEF_DASHBOARD_PORT","CHIEF_GOOGLE_CLIENT_FILE"]);
      for (const key of Object.keys(env)) {
        if (/^(?:CHIEF_|HERMES_|XDG_|PYTHONPATH$|PYTHONHOME$|NODE_OPTIONS$)/i.test(key)) requireProof(allowed.has(key));
      }
      requireProof(env.USERPROFILE === process.env.USERPROFILE && env.LOCALAPPDATA === process.env.LOCALAPPDATA &&
        env.HERMES_BIN === this.layout.launcher && env.CHIEF_DASHBOARD_PORT === String(this.store.value.ports.bridge) &&
        typeof env.CHIEF_DASHBOARD_TOKEN === "string" && env.CHIEF_DASHBOARD_TOKEN.length >= 32);
      const before = this.desktopHash();
      requireProof(!existsSync(path.join(this.paths.appDir,"desktop.json.tmp")) &&
        !existsSync(path.join(this.paths.appDir,"update-history.json.tmp")) &&
        !existsSync(path.join(this.paths.appDir,"restore","restore-journal.json")));
      const snapshot = {...env};
      this.confirmEntry("clear");
      this.admissionUncertain = true;
      const grant = await recheck(this.journal,this.scope,bytes => this.io("recheck",bytes),() => this.owner());
      // The controller records possible dispatch when issuing its reply. Even
      // an unused ticket now requires independent stopped-state recovery.
      this.unchanged();
      requireProof(this.phase() === "checking" && !this.stopped &&
        snapshot.CHIEF_DASHBOARD_PORT === String(this.store.value.ports.bridge));
      this.confirmEntry("grant");
      const ticket = Object.freeze({ transaction:this.journal.request.transaction });
      this.outstanding = ticket;
      tickets.set(ticket, {
        consume: () => {
          requireProof(this.state === "issued" && !this.stopped && !this.dispatched && this.outstanding === ticket);
          try {
            // Recheck after asynchronous handoff, immediately before spawn.
            this.unchanged();
            requireProof(before === this.desktopHash() &&
              !existsSync(path.join(this.paths.appDir,"desktop.json.tmp")) &&
              !existsSync(path.join(this.paths.appDir,"update-history.json.tmp")) &&
              !existsSync(path.join(this.paths.appDir,"restore","restore-journal.json")));
            this.confirmEntry("dispatch");
            this.dispatched = true;
          } catch (error) { this.hold(); throw error; }
        },
        config:{ python:this.layout.python, launcher:this.layout.launcher, pythonPath:[...this.layout.pythonPath],
          profile:"chief", hermesRoot:this.root, env:{...snapshot,...grant}, logFile },
      });
      this.state = "issued";
      return ticket;
    } catch {
      this.hold();
      throw new Error("Gateway admission failed. Preserve both recovery copies.");
    }
  }
  private async confirm(action: Exclude<Action,"recheck"|"hold">, pid: number | undefined,
      recovery?: Restore, transition?: Transition) {
    const journal = this.journal;
    const challenge = randomBytes(32).toString("hex");
    const beforeStart = action === "restore-before-start";
    const repair = action === "reconcile";
    requireProof((beforeStart || repair ? pid === undefined && (repair ? transition : recovery) : pid && Number.isSafeInteger(pid) && pid > 0 && pid < 2**32) &&
      hex(challenge) && challenge !== journal.request.challenge);
    const identity = beforeStart || repair ? {} : {pid};
    // Only Electron can mint a safeStorage envelope. The controller must stage
    // exactly these bytes after independent verification, never a journal path.
    const envelope = action === "healthy" && journal.phase === "prepared"
      ? safeStorage.encryptString(canonical({...journal,phase:"healthy"})) : undefined;
    if (envelope) requireProof(envelope.length > 0 && envelope.length < MAX);
    const expected = {
      domain:DOMAIN, transaction:journal.request.transaction, journal:sha(canonical(journal)), nonce:challenge,
      receipt:journal.receipt, engine:RELEASE.engine, phase:journal.phase, ...identity, state:action,
      ...(beforeStart ? { noOwner:true, noGatewayActivity:true, noPendingWork:true,
        neverDispatched:true, locksReleased:true, transferVerified:true } : {}),
      ...(transition ? { transition:sha(canonical(transition)), transitionRecorded:true } : {}),
      ...(envelope ? { envelopeSha256:sha(envelope) } : {}),
      ...(repair ? { writersStopped:true, transferVerified:true, historyVerified:true,
            activatedReceiptVerified:true, noPendingWork:true, rollbackReady:true } :
          recovery ? { recovery:sha(canonical(recovery)), writersStopped:true, matchedRestoreVerified:true } :
          action === "released" ? { locksReleased:true } : {
            profile:"chief", actorVerified:true, ownedProcess:true, historyVerified:true, settingsVerified:true,
            scheduleOwnership:true, phoneMappingVerified:true, rollbackReady:true,
          }),
    };
    try {
      const response = await this.io(action, Buffer.from(canonical({journal,challenge,...identity,
        ...(envelope ? {envelope:envelope.toString("base64")} : {}), ...(transition ? {transition} : {}),
        ...(recovery ? {recovery} : {})})));
      requireProof(response.equals(Buffer.from(canonical(expected))));
    } catch (error) {
      this.lostReply = true;
      throw error;
    }
  }
  async attest(pid: number | undefined) {
    requireProof(pid && Number.isSafeInteger(pid) && pid > 0 && pid < 2**32 &&
      this.dispatched && this.outstanding && !tickets.has(this.outstanding) &&
      (this.state === "issued" || this.state === "online" || this.state === "healthy") &&
      (!this.activePid || this.activePid === pid));
    this.activePid = pid;
    try {
      await this.confirm("attest", pid);
      this.unchanged();
      requireProof(!this.cancelled && !this.stopped && this.activePid === pid && this.phase() !== "hold");
      if (this.state === "issued") this.state = "online";
    } catch (e) {this.hold();throw e;}
  }
  async healthy(pid: number | undefined, key:string, stillOwned:()=>boolean) {
    requireProof(pid && this.state === "online" && pid === this.activePid);
    try {
      const proof = this.journal.phase === "prepared" ? this.transition(key).proof : undefined;
      if (!proof) requireProof(this.store.value.provisionKey === key);
      await this.confirm("healthy", pid,undefined,proof);
      // The controller commits the phase in protected state with atomic readback.
      const updated = this.readJournal();
      requireProof(!this.stopped && this.phase() === "online" && canonical(updated) === canonical({...this.journal,phase:"healthy"}));
      this.journal = updated;
      this.unchanged();
      requireProof(stillOwned());
      if (proof) this.commit(proof);
      this.state = "healthy";
    } catch (e) {this.hold();throw e;}
  }
  async released(pid: number) {
    requireProof(!this.stopped && this.dispatched && this.outstanding && !tickets.has(this.outstanding) &&
      pid && (!this.activePid || this.activePid === pid));
    this.stopped = true;
    const prior = this.state;
    this.activePid = pid;
    try {
      await this.confirm("released",pid);
      this.unchanged();
      this.locksReleased = true;
      if (prior === "healthy" && this.phase() === "healthy") this.state = "released";
      else this.hold();
    } catch (e) {this.hold();throw e;}
  }
  async permitRestore(recovery: Restore) {
    // A suitability verdict only. This never invokes Windows registration or a prior data writer.
    const neverStarted = !this.dispatched && !this.admissionUncertain && !this.stopped &&
      this.activePid === 0 && this.state === "hold" && this.journal.phase === "prepared";
    const drained = this.dispatched && this.stopped && this.locksReleased && this.activePid > 0 &&
      (this.state === "released" || this.state === "hold");
    requireProof(!this.recoveryChecked && (neverStarted || drained) &&
      Object.keys(recovery).sort().join(",") === "newerBackup,receiptSha256,transactionId" &&
      recovery.transactionId === this.journal.request.transaction && hex(recovery.receiptSha256) &&
      hex(recovery.newerBackup) && recovery.newerBackup !== this.journal.request.backup);
    this.recoveryChecked = true;
    const evidence = Object.freeze({...recovery});
    if (this.state === "hold") requireProof(this.holdAck && await this.holdAck);
    this.unchanged();
    if (neverStarted) await this.confirm("restore-before-start",undefined,evidence);
    else await this.confirm("restore",this.activePid,evidence);
    this.unchanged();
    return Object.freeze({ transaction:evidence.transactionId, backup:this.journal.request.backup });
  }
  hold() {
    if (this.state === "hold") return;
    if (this.outstanding) tickets.delete(this.outstanding);
    this.state = "hold";
    const { transaction } = this.journal.request;
    const challenge = randomBytes(32).toString("hex");
    const expected = Buffer.from(canonical({domain:DOMAIN, transaction, nonce:challenge, state:"hold",
      journal:sha(canonical(this.journal)), receipt:this.journal.receipt, engine:RELEASE.engine, phase:this.journal.phase}));
    this.holdAck = this.io("hold",Buffer.from(canonical({journal:this.journal,challenge})))
      .then(bytes => bytes.equals(expected), () => false);
  }
}
