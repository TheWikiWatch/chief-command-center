// @vitest-environment node
import { readFileSync, writeFileSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { NextRequest } from "next/server";
import { beforeEach, afterEach, expect, it, vi } from "vitest";
import { POST } from "@/app/api/fleet/decide/route";
import { GET } from "@/app/api/fleet/health/route";

const base = "http://127.0.0.1:3100/api/fleet/";
const row = { id: "review-23", kind: "skill", target: "notes/summary", change: "Verify receipts", scope: "studio" };
const queue = Array.from({ length: 15 }, (_, i) => ({ ...row, id: "p" + i }));
const post = (body: object) => POST(new NextRequest(base + "decide", { method: "POST", headers: { host: "127.0.0.1:3100", origin: "http://127.0.0.1:3100" }, body: JSON.stringify(body) }));
const get = async () => (await GET(new Request(base + "health"))).json();
let dir: string;
function put(file: string, data: object) { writeFileSync(path.join(dir, file), JSON.stringify(data)); }
function read(file: string) { return JSON.parse(readFileSync(path.join(dir, file), "utf8")); }
beforeEach(() => {
  dir = mkdtempSync(path.join(tmpdir(), "cc-receipts-"));
  vi.stubEnv("CHIEF_LEARNING_DIR", dir);
  put("report.json", { generatedAt: Date.now() / 1000, proposals: queue.slice(0, 12), flags: [] });
  put("proposals.json", { items: queue });
});
afterEach(() => { vi.unstubAllEnvs(); vi.useRealTimers(); rmSync(dir, { recursive: true, force: true }); });

it("reserves once across clients and survives a lost save reply and an older reader rewriting items", async () => {
  const feed = await get();
  expect(feed.proposals).toHaveLength(15);
  const { id, proposalHash } = feed.proposals[14];
  const cmd = { id, proposalHash, decision: "approve" };
  const claim = () => post({ ...cmd, checkOnly: true });
  const replies = await Promise.all([claim(), claim()]);
  expect(replies.map(r => r.status).sort()).toEqual([200, 409]);
  const { ticket } = await replies.find(r => r.ok)!.json();
  expect(ticket).toMatch(/^[a-f0-9]{64}$/);
  expect(JSON.stringify(await get())).not.toContain(ticket);
  expect(read("pending-handoffs.v1.json").pendingHandoffs[id].ticketHash).not.toBe(ticket);
  // Exact 0.1.50 writer shape. An unrelated decision must not undo the held handoff.
  put("decisions.json", { items: { legacy: { decision: "dismiss", at: 123 } } });
  expect((await get()).proposals[14].handoffAt).toBeGreaterThan(0);
  expect((await claim()).status).toBe(409);
  expect((await post({ ...cmd, ticket })).ok).toBe(true);
  const stamp = read("decisions.json").items[id].at;
  expect((await post({ ...cmd, ticket })).ok).toBe(true);
  expect(read("decisions.json").items).toMatchObject({ legacy: { decision: "dismiss" }, [id]: { at: stamp, decision: "approve", proposalHash } });
  expect((await claim()).status).toBe(409);
});
it("refuses stale revisions and keeps unresolved sends even across a restart", async () => {
  const { id, proposalHash } = (await get()).proposals[0];
  const cmd = { id, proposalHash, decision: "approve" };
  const res = await post({ ...cmd, checkOnly: true });
  const { ticket } = await res.json();
  expect((await post({ ...cmd, confirmReceipt: true })).status).toBe(409);
  expect((await post({ ...cmd, ticket: "f".repeat(64), releaseUnsent: true })).status).toBe(409);
  expect((await post({ ...cmd, ticket, releaseUnsent: true })).status).toBe(200);
  expect((await post({ ...cmd, checkOnly: true })).status).toBe(200);
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(Date.now() + 100_000);
  expect((await post({ ...cmd, checkOnly: true })).status).toBe(409);
  expect((await post({ ...cmd, confirmReceipt: true })).status).toBe(200);
  put("proposals.json", { items: [{ ...queue[0], scope: "other" }] });
  expect((await get()).proposals[0].status).toBe("conflict");
  expect((await post({ ...cmd, checkOnly: true })).status).toBe(409);
});
it("prevents a stale report from releasing an approval during recovery", async () => {
  const { id, proposalHash } = (await get()).proposals[0];
  const body = { id, proposalHash, decision: "approve", checkOnly: true };
  expect((await post(body)).status).toBe(200);
  put("decisions.json", { items: { [id]: { decision: "dismiss", at: 123 } } });
  expect((await GET(new Request(base + "health"))).status).toBe(503);
  expect((await post(body)).ok).toBe(false);
});
