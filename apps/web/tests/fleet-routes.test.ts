// @vitest-environment node
// Route handlers run under Node: happy-dom's Request drops the Origin header these routes check.
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

import { afterEach, beforeEach, expect, it, vi } from "vitest";

// The routes answer "not set up" unless the Fleet Health connector is configured.
beforeEach(() => {
  process.env.CHIEF_LEARNING_DIR = process.env.CHIEF_LEARNING_DIR || path.join(tmpdir(), "fleet-health-unset");
});
afterEach(() => {
  delete process.env.CHIEF_LEARNING_DIR;
});

it("every Fleet Health route says it is not set up when no ledger is configured", async () => {
  delete process.env.CHIEF_LEARNING_DIR;
  vi.resetModules();
  const { GET } = await import("@/app/api/fleet/health/route");
  const res = await GET(new Request("http://127.0.0.1:3000/api/fleet/health"));
  expect(res.status).toBe(404);
  expect((await res.json()).setup).toBe(true);
  const { POST } = await import("@/app/api/fleet/revert/route");
  const { NextRequest } = await import("next/server");
  const req = new NextRequest("http://127.0.0.1:3000/api/fleet/revert", { method: "POST", headers: { origin: "http://127.0.0.1:3000", host: "127.0.0.1:3000" }, body: JSON.stringify({ id: 7 }) });
  expect((await POST(req)).status).toBe(404);
});

it("serves the report read-only and refuses a revert without the dashboard's origin or a real id", async () => {
  const dir = mkdtempSync(path.join(tmpdir(), "fleet-health-"));
  try {
    writeFileSync(path.join(dir, "report.json"), JSON.stringify({ generatedAt: Date.now() / 1000 - 60, desks: [] }));
    process.env.CHIEF_LEARNING_DIR = dir;
    vi.resetModules();
    const { GET } = await import("@/app/api/fleet/health/route");
    const body = await (await GET(new Request("http://127.0.0.1:3000/api/fleet/health"))).json();
    expect(body.ok).toBe(true);
    expect(body.ageSeconds).toBeGreaterThanOrEqual(59);

    const { POST } = await import("@/app/api/fleet/revert/route");
    const { NextRequest } = await import("next/server");
    const cross = new NextRequest("http://127.0.0.1:3000/api/fleet/revert", { method: "POST", headers: { origin: "https://evil.example", host: "127.0.0.1:3000" }, body: JSON.stringify({ id: 7 }) });
    expect((await POST(cross)).status).toBe(403);
    const bad = new NextRequest("http://127.0.0.1:3000/api/fleet/revert", { method: "POST", headers: { origin: "http://127.0.0.1:3000", host: "127.0.0.1:3000" }, body: JSON.stringify({ id: "7; rm -rf" }) });
    expect((await POST(bad)).status).toBe(400);
  } finally {
    delete process.env.CHIEF_LEARNING_DIR;
    rmSync(dir, { recursive: true, force: true });
  }
});

it("passes the later-edit count the viewer saw to the ledger, and rejects a bad count", async () => {
  const runLedger = vi.fn(async () => "reverted #7: ada/x is back");
  vi.resetModules();
  vi.doMock("@/lib/server/fleet", () => ({ runLedger }));
  try {
    const { POST } = await import("@/app/api/fleet/revert/route");
    const { NextRequest } = await import("next/server");
    const req = (body: unknown) => new NextRequest("http://127.0.0.1:3000/api/fleet/revert", { method: "POST", headers: { origin: "http://127.0.0.1:3000", host: "127.0.0.1:3000" }, body: JSON.stringify(body) });
    const expectedSha = "c".repeat(64);
    expect((await POST(req({ id: 7, discardNewer: 2 }))).status).toBe(409);
    expect((await POST(req({ id: 7, discardNewer: 2, expectedSha }))).status).toBe(200);
    expect(runLedger).toHaveBeenLastCalledWith(["revert", "7", "--discard-newer", "2", "--expected-sha", expectedSha]);
    expect((await POST(req({ id: 8, expectedSha }))).status).toBe(200);
    expect(runLedger).toHaveBeenLastCalledWith(["revert", "8", "--expected-sha", expectedSha]);
    expect((await POST(req({ id: 7, discardNewer: "all" }))).status).toBe(400);
  } finally {
    vi.doUnmock("@/lib/server/fleet");
  }
});

it("decisions are shared through decisions.json and show before the ledger runs again", async () => {
  const dir = mkdtempSync(path.join(tmpdir(), "fleet-decide-"));
  try {
    writeFileSync(path.join(dir, "report.json"), JSON.stringify({
      generatedAt: Date.now() / 1000,
      proposals: [{ id: "20260927-1", kind: "skill", target: "alpha", change: "fix", status: "open" }, { id: "20260927-2", kind: "skill", target: "beta", change: "verify", status: "applied", decision: "approve" }],
      flags: [{ id: "proposal:20260927-1", kind: "proposal", proposal: "20260927-1" }, { id: "churn:x", kind: "churn" }],
    }));
    process.env.CHIEF_LEARNING_DIR = dir;
    vi.resetModules();
    const { POST } = await import("@/app/api/fleet/decide/route");
    const { GET } = await import("@/app/api/fleet/health/route");
    const { NextRequest } = await import("next/server");
    const req = (body: unknown) => new NextRequest("http://127.0.0.1:3000/api/fleet/decide", { method: "POST", headers: { origin: "http://127.0.0.1:3000", host: "127.0.0.1:3000" }, body: JSON.stringify(body) });
    expect((await POST(req({ id: "../../etc", decision: "approve" }))).status).toBe(400);
    expect((await POST(req({ id: "20260927-1", decision: "maybe" }))).status).toBe(400);
    const current = await (await GET(new Request("http://127.0.0.1:3000/api/fleet/health"))).json();
    expect((await POST(req({ id: "20260927-1", decision: "dismiss" }))).status).toBe(409);
    expect((await POST(req({ id: "20260927-1", proposalHash: current.proposals[0].proposalHash, decision: "dismiss" }))).status).toBe(200);
    expect((await POST(req({ id: "20260927-2", proposalHash: current.proposals[1].proposalHash, decision: "approve" }))).status).toBe(409);
    const saved = JSON.parse(readFileSync(path.join(dir, "decisions.json"), "utf8"));
    expect(saved.items["20260927-1"].decision).toBe("dismiss");

    const body = await (await GET(new Request("http://127.0.0.1:3000/api/fleet/health"))).json();
    expect(body.proposals.map((p: { status: string }) => p.status)).toEqual(["dismissed", "conflict"]); // a disappearing decision cannot turn a stale applied row into a new authorization
    expect(body.flags.map((f: { id: string }) => f.id)).toEqual(["churn:x"]); // a decided proposal is no longer waiting
    const flagsOnly = await (await GET(new Request("http://127.0.0.1:3000/api/fleet/health?only=flags"))).json();
    expect(Object.keys(flagsOnly).sort()).toEqual(["ageSeconds", "flags", "generatedAt", "ok"]);
  } finally {
    delete process.env.CHIEF_LEARNING_DIR;
    rmSync(dir, { recursive: true, force: true });
  }
});

it("serves a diff only for change numbers", async () => {
  const runLedger = vi.fn(async () => "@@ -1 +1 @@\n-a\n+b");
  vi.resetModules();
  vi.doMock("@/lib/server/fleet", () => ({ runLedger }));
  try {
    const { GET } = await import("@/app/api/fleet/diff/route");
    const { NextRequest } = await import("next/server");
    const get = (q: string) => GET(new NextRequest(`http://127.0.0.1:3000/api/fleet/diff?${q}`));
    expect((await get("id=9&from=4")).status).toBe(200);
    expect(runLedger).toHaveBeenLastCalledWith(["diff", "9", "--from", "4"], 20_000);
    expect((await get("id=9")).status).toBe(200);
    expect(runLedger).toHaveBeenLastCalledWith(["diff", "9"], 20_000);
    expect((await get("id=9;rm")).status).toBe(400);
    expect((await get("id=4&from=9")).status).toBe(400);
  } finally {
    vi.doUnmock("@/lib/server/fleet");
  }
});

it("flag acknowledgements are shared through flag-acks.json and apply before the ledger runs again", async () => {
  const dir = mkdtempSync(path.join(tmpdir(), "fleet-flag-"));
  try {
    const now = Date.now() / 1000;
    writeFileSync(path.join(dir, "report.json"), JSON.stringify({
      generatedAt: now,
      flags: [
        { id: "churn:ada/x:41", subject: "churn:ada/x", evidenceAt: now - 3600, kind: "churn", skill: "ada/x" },
        { id: "memory:ada:memory", subject: "memory:ada:memory", evidenceAt: null, kind: "memory" },
      ],
      hiddenFlags: [{ id: "bloat:ada/y:2", subject: "bloat:ada/y", evidenceAt: now - 7200, kind: "bloat", ack: { action: "fine", at: now - 60 } }],
    }));
    writeFileSync(path.join(dir, "flag-acks.json"), JSON.stringify({ items: { "bloat:ada/y": { action: "fine", at: now - 60 } }, asked: {} }));
    process.env.CHIEF_LEARNING_DIR = dir;
    vi.resetModules();
    const { POST } = await import("@/app/api/fleet/flag/route");
    const { GET } = await import("@/app/api/fleet/health/route");
    const { NextRequest } = await import("next/server");
    const req = (body: unknown, origin = "http://127.0.0.1:3000") =>
      new NextRequest("http://127.0.0.1:3000/api/fleet/flag", { method: "POST", headers: { origin, host: "127.0.0.1:3000" }, body: JSON.stringify(body) });
    expect((await POST(req({ subject: "churn:ada/x", action: "fine" }, "https://evil.example"))).status).toBe(403);
    expect((await POST(req({ subject: "churn ada/x; rm", action: "fine" }))).status).toBe(400);
    expect((await POST(req({ subject: "churn:ada/x", action: "ignore" }))).status).toBe(400);

    expect((await POST(req({ subject: "churn:ada/x", action: "asked", skill: "ada/x" }))).status).toBe(200);
    expect((await POST(req({ subject: "memory:ada:memory", action: "fine" }))).status).toBe(200);
    expect((await POST(req({ subject: "bloat:ada/y", action: "clear" }))).status).toBe(200);
    const saved = JSON.parse(readFileSync(path.join(dir, "flag-acks.json"), "utf8"));
    expect(saved.items["churn:ada/x"].action).toBe("asked");
    expect(saved.asked["ada/x"]).toHaveLength(1); // the chief's tidy-up won't count as rework
    expect(saved.items["bloat:ada/y"]).toBeUndefined();

    const body = await (await GET(new Request("http://127.0.0.1:3000/api/fleet/health"))).json();
    expect(body.flags.map((f: { id: string }) => f.id)).toEqual(["bloat:ada/y:2"]); // shown again
    expect(body.hiddenFlags.map((f: { id: string; ack: { action: string } }) => [f.id, f.ack.action])).toEqual([
      ["churn:ada/x:41", "asked"],
      ["memory:ada:memory", "fine"],
    ]);
  } finally {
    delete process.env.CHIEF_LEARNING_DIR;
    rmSync(dir, { recursive: true, force: true });
  }
});

it("an acknowledgement holds until newer evidence, or a week for a flag without any", async () => {
  vi.resetModules();
  const { acknowledged } = await import("@/lib/server/fleet");
  const now = 1_000_000;
  const ack = { action: "fine" as const, at: now - 100 };
  expect(acknowledged({ evidenceAt: now - 200 }, ack, now)).toBe(true);
  expect(acknowledged({ evidenceAt: now - 50 }, ack, now)).toBe(false); // something new since
  expect(acknowledged({ evidenceAt: null }, { action: "fine", at: now - 6 * 86400 }, now)).toBe(true);
  expect(acknowledged({ evidenceAt: null }, { action: "fine", at: now - 8 * 86400 }, now)).toBe(false);
  expect(acknowledged({ evidenceAt: now - 200 }, undefined, now)).toBe(false);
});
