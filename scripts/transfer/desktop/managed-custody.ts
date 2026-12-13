import type { Transfer } from "./offer";
import type { inspectHeldStart } from "./inspect-held-start";

type Start = Parameters<typeof inspectHeldStart>;
type Holder = Start[2];

// Independent provider under the original continuous lease. The holder owns
// the nonce, spent reservation, active grant, registration and whole scope.
// current() may only attest a successfully consumed, still-current observation.
// It must recheck revocation, writer ownership and the signed pair on every
// call, including the last handoff to the separate gateway controller.
export type Check = Readonly<{
  transaction: string; phase: "prepared" | "healthy"; challenge: string;
  digest: string; headDigest: string; scope: string; observation: string;
  issuedMs: number; expiresMs: number; connectors: string; lease: string;
  offer: string; packageHash: string; desktopHash: string;
  // Only the holder can confirm durable intent for this consumed challenge.
  dispatchRecorded: boolean;
}>;
export type Custody = Readonly<{
  transfer: Transfer;
  custodian: Start[1];
  holder: Holder;
  received: Start[3];
  attestExact?: Start[4];
  current: (consumedNonce: string) => Check;
}>;

// No linked issuer. No settings, file, command, IPC or environment fallback.
// A future signed build must supply an independently reviewed in-process host.
export function openCustody(): Custody | null {
  return null;
}
