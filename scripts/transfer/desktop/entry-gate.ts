import { app } from "electron";
import { readFileSync } from "node:fs";
import { win32 as path } from "node:path";
import { types } from "node:util";
import { resolvePaths, type DesktopPaths } from "./paths";
import { Store } from "./store";
import { authenticated } from "./offer";
import { type Custody, type Check } from "./managed-custody";
import { inspectHeldStart } from "./inspect-held-start";
import { canonical, hex, requireProof, sha, transferIssue } from "./managed-approval";

type Observed = ReturnType<Custody["custodian"]["inspect"]>;
type Sealed = Readonly<{launch:Buffer; evidence:Buffer; owner:Buffer}>;
export type Entry = Readonly<{paths: DesktopPaths; store: Store}>;
export type EntryCheckpoint = "clear" | "grant" | "dispatch";
type Confirm = (files: Sealed, interrupted: boolean, at: EntryCheckpoint) => void;
const pending = new WeakMap<Entry,Confirm>();

// No transferable token. Only the same in-process, single-use object can
// reach the package check. The actual controller still authorizes each action.
export function take(entry: Entry, paths: DesktopPaths, store: Store): Confirm {
  const confirm=pending.get(entry);
  pending.delete(entry);
  requireProof(confirm && entry.paths===paths && entry.store===store);
  return confirm;
}

function desktop(s: Pick<Store,"value"|"problem"|"startup53">) {
  return canonical({settings:s.value,problem:s.problem,mode:s.startup53});
}

// Compare the holder's readback with the consumed fields under this lease.
// Never execute a getter or toJSON, coerce values or ignore hidden properties.
function matchesCurrent(actual: unknown, expected: Check): boolean {
  if (!actual || typeof actual !== "object" || types.isProxy(actual)) return false;
  const prototype = Object.getPrototypeOf(actual);
  if (prototype !== Object.prototype && prototype !== null) return false;
  const keys = Object.keys(expected) as (keyof Check)[];
  if (Reflect.ownKeys(actual).length !== keys.length) return false;
  return keys.every(key => {
    const field = Object.getOwnPropertyDescriptor(actual, key);
    return field?.enumerable === true && Object.hasOwn(field, "value") &&
      Object.is(field.value, expected[key]);
  });
}

export function inspect(channel: Custody): Entry {
  const {transfer,holder,custodian}=channel;
  const version=app.getVersion();
  requireProof(authenticated(transfer) && version===transfer.version && app.isPackaged &&
    process.windowsStore===true && process.platform==="win32");
  const paths=Object.freeze(resolvePaths({packaged:true, resourcesPath:process.resourcesPath,
    appPath:app.getAppPath(), env:process.env}));
  const store=new Store(paths.appDir,true,version);
  requireProof(!store.problem && store.startup53!=="blocked" &&
    !transferIssue(store.value,store.startup53,version));
  const desktopFile=path.join(paths.appDir,"desktop.json");
  const desktopHash=sha(readFileSync(desktopFile)), settings=desktop(store);
  const lease=holder.lease();
  requireProof(hex(lease));
  let consumed: Check | undefined, submitted: Sealed | undefined;
  const inspectOwner=(frame: Observed) => {
    requireProof(!submitted && frame.local===process.env.LOCALAPPDATA && frame.user===process.env.USERPROFILE &&
      frame.packet && desktop(frame.store)===settings);
    submitted=Object.freeze({launch:Buffer.from(frame.packet.launch),evidence:Buffer.from(frame.packet.evidence),
      owner:Buffer.from(frame.packet.owner)});
    return frame;
  };
  const result=inspectHeldStart(transfer,{
    witness:(n,at)=>custodian.witness(n,at),
    inspect:(n,at)=>inspectOwner(custodian.inspect(n,at))
  },{
    lease:() => {requireProof(holder.lease()===lease); return lease;},
    issueChallenge:()=>holder.issueChallenge(),
    recheckChallenge:(...args)=>holder.recheckChallenge(...args),
    expectedDigest:(...args)=>holder.expectedDigest(...args),
    latestHead:tx=>holder.latestHead(tx),
    useChallengeOnce(...args) {
      const [transaction,phase,challenge,digest,headDigest,scope,observation,issuedMs,expiresMs,connectors]=args;
      requireProof(!consumed && holder.useChallengeOnce(...args)===true);
      consumed=Object.freeze({transaction,phase,challenge,digest,headDigest,scope,observation,issuedMs,
        expiresMs,connectors,lease,offer:transfer.descriptorHash,packageHash:transfer.packageHash,desktopHash,
        dispatchRecorded:false});
      return true;
    }
  },q=>channel.received(q),q=>channel.attestExact?.(q) ?? null);
  const check=consumed, packet=submitted;
  requireProof(check && packet && result.activation==="stop" &&
    (result.route==="inspect-publication" || result.route==="inspect-healthy" || result.route==="inspect-prepared"));
  const split=result.route==="inspect-publication";
  requireProof(check.phase===(result.route==="inspect-prepared"?"prepared":"healthy"));
  function current(expected: Check) {
    requireProof(holder.lease()===lease && matchesCurrent(channel.current(expected.challenge), expected) &&
      holder.lease()===lease && Date.now()>=expected.issuedMs && Date.now()<expected.expiresMs &&
      app.getVersion()===version && desktop(store)===settings &&
      sha(readFileSync(desktopFile))===desktopHash && desktop(new Store(paths.appDir,true,version))===settings);
  }
  current(check);
  const entry=Object.freeze({paths,store});
  const marked=Object.freeze({...check,dispatchRecorded:true});
  let position: EntryCheckpoint="clear";
  pending.set(entry,(actual,interrupted,at)=>{
    requireProof(interrupted===split && actual.launch.equals(packet.launch) &&
      actual.evidence.equals(packet.evidence) && actual.owner.equals(packet.owner));
    // A reconciliation must never see a launch intent. A gateway needs two
    // affirmative reads, after the controller reply and just before dispatch.
    requireProof((at==="clear" && position==="clear") ||
      (!split && at==="grant" && position==="clear") ||
      (!split && at==="dispatch" && position==="grant"));
    current(at==="clear" ? check : marked);
    position=at;
  });
  return entry;
}
