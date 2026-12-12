import { NextRequest } from "next/server";

import { validMutationOrigin } from "@/lib/proxy-policy";
import { runLedger } from "@/lib/server/fleet";

import { ledgerConfig } from "@/lib/server/app-config";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/**
 * Put back the version before one recorded skill change (the ledger backs up the current file first).
 * `discardNewer` is the number of later edits the viewer was shown; the ledger refuses unless it still matches.
 */
export async function POST(req: NextRequest) {
  if (!ledgerConfig()) return Response.json({ ok: false, error: "Fleet Health is not set up on this install.", setup: true }, { status: 404, headers: { "Cache-Control": "no-store" } });
  if (!validMutationOrigin(req.headers, req.url)) return Response.json({ ok: false, error: "Invalid request origin" }, { status: 403 });
  const body = (await req.json().catch(() => ({}))) as { id?: unknown; discardNewer?: unknown; expectedSha?: unknown };
  const id = body?.id;
  const sha = body?.expectedSha;
  const discard = body?.discardNewer ?? 0;
  if (typeof id !== "number" || !Number.isSafeInteger(id) || id <= 0) return Response.json({ ok: false, error: "Which change? (id)" }, { status: 400 });
  if (typeof discard !== "number" || !Number.isSafeInteger(discard) || discard < 0) return Response.json({ ok: false, error: "discardNewer must be a count" }, { status: 400 });
  if (typeof sha !== "string" || !/^[a-f0-9]{64}$/.test(sha)) {
    return Response.json({ ok: false, error: "Reload the change and check the current revision before reverting." }, { status: 409 });
  }
  try {
    const message = await runLedger(["revert", String(id), ...(discard ? ["--discard-newer", String(discard)] : []), "--expected-sha", sha]);
    return Response.json({ ok: true, message: message.split(/\r?\n/)[0] });
  } catch {
    return Response.json({ ok: false, error: "The ledger could not safely revert this revision. Refresh the history and check for newer edits." }, { status: 409 });
  }
}
