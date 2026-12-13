// Isolated projection beside the first-start classifier. A retained holder
// supplies the only challenge. This adapter cannot prepare, grant or launch.
import { classify, type Custodian } from "./first-start";
import { authenticated, type Transfer } from "./offer";
import { canonical, sha } from "./managed-approval";

type Phase = "prepared" | "healthy";
type Checkpoint = Readonly<{
  transaction: string; phase: Phase; challenge: string; observation: string;
}>;
type Ticket = Checkpoint & Readonly<{
  scope: string; issuedMs: number; expiresMs: number; connectors: string;
}>;
type Frame = ReturnType<Custodian["inspect"]>;
type Anchor = ReturnType<Custodian["witness"]>;
type Measured = Ticket & Readonly<{
  profiles: string; inventory: string; previous: string; candidate: string;
  oauth: string; capabilities: string; packets: NonNullable<Frame["packet"]>;
}>;
type Lookup = [tx: string, phase: Phase, nonce: string];
type Holder = Readonly<{
  lease: () => string;
  issueChallenge: () => Ticket;
  recheckChallenge: (...args: Lookup) => Ticket;
  expectedDigest: (...args: Lookup) => string;
  latestHead: (tx: string) => Buffer;
  useChallengeOnce: (...args: [...Lookup, digest: string, head: string, scope: string,
    observation: string, issuedMs: number, expiresMs: number, connectors: string]) => boolean;
}>;
type Receive = (expected: Checkpoint) => Buffer;
type Attest = (expected: Checkpoint) => Readonly<{claim: Buffer; expectedDigest: string}> | null;
type Compare = (holder: Holder, observe: (nonce: string) => Measured, receive: Receive, attest?: Attest) =>
  Readonly<{activation: "stop"}>;
const { compareHeld } = require("./held-start.cjs") as {compareHeld: Compare};
const stop = (route: "hold" | "inspect-prepared" | "inspect-healthy" | "inspect-publication") =>
  Object.freeze({activation:"stop" as const,route});

function pin(f: Frame) {
  const packet=f.packet;
  return sha(canonical({
    desktop:{settings:f.store.value,problem:f.store.problem,mode:f.store.startup53},
    state:f.state,local:f.local,user:f.user,blank:f.blank,permissions:f.permissions,
    unresolved:f.unresolved,packet:packet && [sha(packet.launch),sha(packet.evidence),sha(packet.owner)]
  }));
}

export function inspectHeldStart(t: Transfer | null, custodian: Custodian, holder: Holder,
  receive: Receive, attest?: Attest) {
  try {
    if (!t || !authenticated(t)) return stop("hold");
    let review=stop("hold"), observed=false;
    let verify: () => void = () => {};
    const observe = (nonce: string): Measured => {
      if (observed) throw Error();
      observed=true;
      let issued=false, anchor: Anchor | undefined, frame: Frame | undefined, before="";
      const decision=classify(t,"first-start",{
        witness(n,at) {
          if (!issued || anchor || n!==nonce || at!=="first-start") throw Error();
          anchor=Object.freeze({...custodian.witness(n,at)});
          return anchor;
        },
        inspect(n,at) {
          if (!anchor || frame || n!==nonce || at!=="first-start") throw Error();
          frame=custodian.inspect(n,at);
          before=pin(frame);
          return frame;
        }
      }, () => {
        if (issued) throw Error();
        issued=true;
        return nonce;
      });
      if (!frame || !anchor || decision.activation!=="stop" ||
          (decision.route!=="recheck" && decision.route!=="reconcile")) throw Error();
      const f=frame, a=anchor, p=f.permissions, record=f.state.record;
      if (!p || !record || !f.packet || f.state.nonce!==nonce || f.state.witness!==record.transaction ||
          (record.phase!=="prepared" && record.phase!=="healthy") ||
          (p.kind!=="verified-empty" && p.kind!=="verified-exact") ||
          a.issuedAt!==p.issuedAt || a.expiresAt!==p.expiresAt) throw Error();
      verify=() => {
        const now=Date.now();
        if (pin(f)!==before || now<a.issuedAt || now>=a.expiresAt) throw Error();
      };
      verify();
      review=stop(decision.route==="reconcile" ? "inspect-publication" :
        record.phase==="prepared" ? "inspect-prepared" : "inspect-healthy");
      return {
        transaction:record.transaction,phase:record.phase,challenge:nonce,scope:p.scope,
        observation:a.digest,issuedMs:a.issuedAt,expiresMs:a.expiresAt,
        connectors:p.kind==="verified-exact" ? p.inventory : "",
        profiles:[...p.profiles].sort().join(","),inventory:p.inventory,
        previous:p.previous,candidate:p.candidate,oauth:p.oauth,capabilities:p.capabilities,packets:f.packet
      };
    };
    const result=compareHeld({
      lease() { const token=holder.lease(); verify(); return token; },
      issueChallenge:()=>holder.issueChallenge(),
      recheckChallenge:(...args)=>holder.recheckChallenge(...args),
      expectedDigest:(...args)=>holder.expectedDigest(...args),
      latestHead:tx=>holder.latestHead(tx),
      useChallengeOnce(...args) { verify(); return holder.useChallengeOnce(...args); }
    }, observe, receive, attest);
    verify();
    if (observed && result.activation==="stop") return review;
  } catch { /* Missing or uncertain custody always holds. */ }
  return stop("hold");
}
