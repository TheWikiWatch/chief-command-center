import { ledgerConfig } from "@/lib/server/app-config";
import { NextRequest } from "next/server";

import { validMutationOrigin } from "@/lib/proxy-policy";
import { DecisionConflict, DecisionsBusy, HandoffHeld, ProposalUnavailable, recordDecision, validDigest, validProposalId } from "@/lib/server/fleet";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/** Approve or dismiss one distill proposal, for every device (decisions.json next to the report). */
export async function POST(req: NextRequest) {
  if (!ledgerConfig()) return Response.json({ ok: false, error: "Fleet Health is not set up on this install.", setup: true }, { status: 404, headers: { "Cache-Control": "no-store" } });
  if (!validMutationOrigin(req.headers, req.url)) return Response.json({ ok: false, error: "Invalid request origin" }, { status: 403 });
  const body = (await req.json().catch(() => ({}))) as {
    id?: unknown; decision?: unknown; proposalHash?: unknown; checkOnly?: unknown;
    ticket?: unknown; confirmReceipt?: unknown; releaseUnsent?: unknown;
  };
  const id = typeof body?.id === "string" ? body.id : "";
  if (!validProposalId(id)) return Response.json({ ok: false, error: "Which proposal? (id)" }, { status: 400 });
  if (body.decision !== "approve" && body.decision !== "dismiss") return Response.json({ ok: false, error: "decision must be approve or dismiss" }, { status: 400 });
  if (!validDigest(body.proposalHash)) return Response.json({ ok: false, error: "Reload Fleet Health to review the current proposal." }, { status: 409 });
  if (body.checkOnly !== undefined && typeof body.checkOnly !== "boolean") return Response.json({ ok: false, error: "Invalid decision request." }, { status: 400 });
  if ((body.ticket !== undefined && !validDigest(body.ticket)) ||
      (body.confirmReceipt !== undefined && typeof body.confirmReceipt !== "boolean") ||
      (body.releaseUnsent !== undefined && (body.releaseUnsent !== true || !body.ticket)) ||
      [body.ticket, body.checkOnly, body.confirmReceipt].filter(Boolean).length > (body.decision === "approve" ? 1 : 0)) {
    return Response.json({ ok: false, error: "Invalid handoff confirmation." }, { status: 400 });
  }
  try {
    const grant = await recordDecision(id, body.decision, body.proposalHash, body.checkOnly, body.ticket, body.confirmReceipt, body.releaseUnsent);
    return Response.json({ ok: true, ...grant }, { headers: { "Cache-Control": "private, no-store" } });
  } catch (error) {
    if (error instanceof DecisionsBusy) return Response.json({ ok: false, error: "The decision file is locked. Refresh Fleet before continuing." }, { status: 409 });
    if (error instanceof HandoffHeld) return Response.json({ ok: false, error: "Approval needs a delivery check. Review the chief's conversation before continuing." }, { status: 409 });
    if (error instanceof DecisionConflict) return Response.json({ ok: false, error: "Another device has already decided this proposal." }, { status: 409 });
    if (error instanceof ProposalUnavailable) return Response.json({ ok: false, error: "The current queue changed or could not be verified. Reload Fleet Health." }, { status: 409 });
    return Response.json({ ok: false, error: "Could not save the decision. Check the shared decisions file." }, { status: 500 });
  }
}
