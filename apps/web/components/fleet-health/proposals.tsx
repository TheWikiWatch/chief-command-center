"use client";

import { friendlyError } from "@/lib/request";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useRef, useState } from "react";
import { CheckIcon, XIcon } from "@/components/icons";
import { approvalMessage, decideProposal, releaseUnsentApproval, type Proposal } from "@/lib/fleet-health";
import { EASE } from "@/lib/motion";
import { showToast } from "@/lib/toast-store";
import { useAssistantName } from "@/lib/identity";
import { btn } from "@/components/ui/button";
import { LEGACY_DISMISSED_KEY, STATUS } from "@/components/fleet-health";
import { EmptyState } from "@/components/ui/surface";

/* Fleet Health → the weekly proposals the owner approves or dismisses. */

export function takeLegacyDismissed(): string[] {
  try {
    const v = JSON.parse(localStorage.getItem(LEGACY_DISMISSED_KEY) || "[]");
    return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : [];
  } catch {
    return [];
  }
}

/** An older external ledger wrote the chief's own name ("sent to Nova"); any name reads as the chief. */
export const statusKey = (s: string) => (/^waiting on /i.test(s) ? "waiting on the chief" : /^sent to /i.test(s) ? "sent to the chief" : s);

const grantExpired = (until: number) => Date.now() >= until;

function CheckReceipt({ heldAt, sending, onCheck }: { heldAt?: number; sending: boolean; onCheck: () => void }) {
  const [available, setAvailable] = useState(false);
  const [opened] = useState(() => Date.now());
  useEffect(() => {
    // Remount for a different reservation. The server checks its own clock again.
    const wait = Math.max(0, (heldAt ? heldAt * 1000 : opened) + 90_000 - Date.now());
    const timer = setTimeout(() => setAvailable(true), wait);
    return () => clearTimeout(timer);
  }, [heldAt, opened]);
  return <button type="button" className="press min-h-11 underline disabled:no-underline" disabled={sending || !available} onClick={onCheck}>
    {available ? "I verified the receipt" : "Confirmation opens after 90 seconds"}
  </button>;
}

export function Proposals({ items, onSendToChief, onDecided }: { items: Proposal[]; onSendToChief?: (text: string) => Promise<void>; onDecided: () => void }) {
  const assistant = useAssistantName();
  const [sending, setSending] = useState<string | null>(null);
  // Decided here, before the next poll brings the server's status.
  const [local, setLocal] = useState<Record<string, "approve" | "dismiss">>({});
  const [showDecided, setShowDecided] = useState(false);
  const guarding = useRef(false);
  const [notice, setNotice] = useState("");
  const [pending, setPending] = useState<Record<string, boolean>>({});
  const keyOf = (p: Proposal) => p.id + ":" + p.proposalHash;

  // An old local id carries no revision. Never convert it to a shared decision
  // or purge another device's evidence without the owner's explicit review.
  const [legacy] = useState(() => new Set(takeLegacyDismissed()));

  const statusOf = (p: Proposal) => (local[keyOf(p)] ? (local[keyOf(p)] === "approve" ? "sent to the chief" : "dismissed") : p.status || "open");
  const open = items.filter((p) => statusOf(p) === "open");
  const decided = items.filter((p) => statusOf(p) !== "open");

  async function decide(p: Proposal, decision: "approve" | "dismiss", receipt = false) {
    if (guarding.current || !p.proposalHash || (!receipt && (pending[keyOf(p)] || p.handoffAt))) return;
    guarding.current = true;
    setSending(p.id);
    setNotice("");
    let ticket: string | undefined;
    let dispatched = false;
    try {
      if (decision === "approve" && !receipt) {
        if (!onSendToChief) return;
        const grant = await decideProposal(p, decision, true);
        if (!grant.ok || !grant.ticket || !grant.validUntil || grantExpired(grant.validUntil)) {
          throw new Error("Approval could not be reserved. Refresh the review queue.");
        }
        ticket = grant.ticket;
        dispatched = true;
        setPending(m => ({ ...m, [keyOf(p)]: true }));
        await onSendToChief(approvalMessage(p));
      }
      const res = await decideProposal(p, decision, undefined, ticket, receipt || undefined);
      if (!res.ok) throw new Error(res.error || "Couldn't save the decision");
      setLocal(m => ({ ...m, [keyOf(p)]: decision }));
      onDecided();
    } catch (e) {
      if (ticket && (e as { unsent?: boolean })?.unsent === true) {
        const released = await releaseUnsentApproval(p, ticket).catch(() => null);
        if (released?.ok) {
          dispatched = false;
          setPending(m => ({ ...m, [keyOf(p)]: false }));
        }
      }
      const detail = dispatched ? "Receipt missing. Check the chat before confirming. This request will not be sent again."
        : receipt ? "The receipt could not be confirmed. Wait 90 seconds from the original request and refresh."
        : friendlyError(e, "Refresh the review queue.");
      setNotice(detail);
      showToast({ title: "Decision needs attention", body: detail, tone: "warn", icon: "alert" });
      onDecided();
    } finally {
      guarding.current = false;
      setSending(null);
    }
  }

  return (
    <>
      {notice ? <p className="py-2 text-callout text-warn" role="alert">{notice}</p> : null}
      {open.length ? (
        <ul className="space-y-2">
          <AnimatePresence initial={false}>
            {open.map((p) => (
              <motion.li
                key={p.id}
                layout
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0, transition: { duration: 0.22, ease: EASE.enter } }}
                exit={{ opacity: 0, height: 0, transition: { duration: 0.18 } }}
                className="rounded-card border border-line bg-card px-3.5 py-3"
              >
                <div className="flex items-baseline gap-2">
                  <span className="shrink-0 rounded-full bg-fill-2 px-1.5 py-0.5 text-caption font-medium text-fg-2">{p.kind}</span>
                  <span className="min-w-0 break-words text-body font-medium text-fg">{p.target}</span>
                </div>
                <p className="mt-1.5 text-callout text-fg">{p.change}</p>
                {p.why ? <p className="mt-1 text-caption text-fg-3">Why: {p.why}</p> : null}
                {legacy.has(p.id) ? <p className="mt-1 text-caption text-warn">Previously dismissed on this device. Review the current revision before deciding.</p> : null}
                <p className="mt-2 text-caption text-fg-2">{p.scope || "Scope needs confirmation"} · {p.id}</p>
                {(p.handoffAt || pending[keyOf(p)]) ? (
                  <div className="mt-3 rounded-ctl border border-warn/40 bg-warn/10 p-3 text-callout">
                    <p>Check the conversation for this exact approval. A second send is blocked. Confirm only after you see the matching request.</p>
                    <CheckReceipt key={String(p.handoffAt)} heldAt={p.handoffAt} sending={!!sending} onCheck={() => void decide(p, "approve", true)} />
                  </div>
                ) : (
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={!onSendToChief || !!sending || !p.proposalHash}
                    onClick={() => void decide(p, "approve")}
                    className={btn("primary", "md", "inline-flex items-center gap-1.5 disabled:text-fg-3")}
                  >
                    <CheckIcon size={15} />
                    {sending === p.id ? "Sending…" : "Approve"}
                  </button>
                  <button type="button" disabled={!!sending || !p.proposalHash} onClick={() => void decide(p, "dismiss")} className="press inline-flex min-h-10 items-center gap-1.5 rounded-full px-3 text-callout text-fg-3 hover:text-fg">
                    <XIcon size={15} />
                    Dismiss
                  </button>
                </div>
                )}
              </motion.li>
            ))}
          </AnimatePresence>
        </ul>
      ) : (
        <EmptyState icon={<CheckIcon size={20} />} title={items.length ? "All proposals handled" : "No proposals yet"} className="max-w-none rounded-card border border-dashed border-line-2 py-6">
          {items.length ? "Your devices share these decisions. A sent request still needs a verified outcome." : "The weekly review adds suggested skill and memory changes here."}
        </EmptyState>
      )}
      {decided.length ? (
        <div className="mt-2">
          <button type="button" onClick={() => setShowDecided((v) => !v)} aria-expanded={showDecided} className="press min-h-9 px-1 text-caption text-fg-3 hover:text-fg">
            {showDecided ? "Hide" : "Show"} {decided.length} decided
          </button>
          {showDecided ? (
            <ul className="mt-1 overflow-hidden rounded-card border border-line bg-card">
              {decided.map((p) => {
                const s = STATUS[statusKey(statusOf(p))] || STATUS["sent to the chief"];
                return (
                  <li key={p.id} className="flex items-center gap-2 border-b border-line px-3 py-2 last:border-b-0">
                    <span className="min-w-0 flex-1 truncate text-callout text-fg-2">{p.target}</span>
                    <span className={`shrink-0 rounded-full px-1.5 py-0.5 text-caption font-medium ${s.tone}`}>{s.label.replace("{name}", assistant)}</span>
                  </li>
                );
              })}
            </ul>
          ) : null}
        </div>
      ) : null}
    </>
  );
}
