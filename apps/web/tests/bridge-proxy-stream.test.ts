// @vitest-environment node
import { NextRequest } from "next/server";
import { afterEach, expect, it, vi } from "vitest";

import { GET, POST } from "@/app/api/bridge/[...path]/route";

// A tester's phone loaded slowly, and the PC logged "failed to pipe response ... TimeoutError" 18 times an hour:
// the proxy's time limit covered the whole answer, so a big one streaming to a phone was cut off half-way.

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const ctx = (...path: string[]) => ({ params: Promise.resolve({ path }) });

const readProfile = () => GET(new NextRequest("http://127.0.0.1:3000/api/bridge/profile/test_bot"), ctx("profile", "test_bot"));

it("returns only public profile fields from an older paired bridge", async () => {
  const old = {
    ok: true, id: "test_bot", soul: "Description", memory: "Notes", user_memory: "Preferences",
    model: { provider: "local", default: "example", api_key: "private-value", headers: { authorization: "private-value" } },
    job: { title: "Work", kanban_status: "ready", details: "private-value" },
    flavor: { statusNote: "Available", secret: "private-value" },
    toolsets: ["read", { token: "private-value" }], skills: ["example"], extra: "private-value",
  };
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json(old, {
    headers: { "Content-Length": "777", "Content-Disposition": "private-value", "ETag": "private-value" },
  })));
  const response = await readProfile();
  expect(response.status).toBe(200);
  expect(response.headers.get("cache-control")).toBe("private, no-store");
  for (const h of ["content-disposition", "content-length", "etag"]) expect(response.headers.has(h)).toBe(false);
  expect(await response.json()).toEqual({
    ok: true, id: "test_bot", soul: "Description", memory: "Notes", userMemory: "Preferences",
    model: { provider: "local", default: "example" }, job: { title: "Work", kanbanStatus: "ready" },
    flavor: { status_note: "Available" }, toolsets: ["read"], skills: ["example"],
  });
});

it("does not forward profile errors, malformed model fields, foreign IDs or malformed JSON", async () => {
  const upstream = vi.fn()
    .mockResolvedValueOnce(Response.json({ ok: true, id: "someone_else", soul: "private-value" }))
    .mockResolvedValueOnce(new Response("private-value"))
    .mockResolvedValueOnce(Response.json({ error: "private-value" }, { status: 403 }))
    .mockResolvedValueOnce(Response.json({ ok: true, id: "test_bot", model: { default: { token: "private-value" } } }))
    .mockResolvedValueOnce(Response.json({ ok: true, id: "test_bot", model: "model name", provider: "local" }));
  vi.stubGlobal("fetch", upstream);
  for (const status of [502, 502, 403, 200]) {
    const response = await readProfile();
    expect(response.status).toBe(status);
    expect(await response.text()).not.toContain("private-value");
  }
  expect((await (await readProfile()).json()).model).toEqual({ default: "model name", provider: "local" });
});

it("lets an answer that has started finish streaming, however long past the limit", async () => {
  vi.useFakeTimers();
  const chunks = ['{"ok":true,', '"lastId":7,', '"messages":[],"sessionKey":"s"}'];
  const body = new ReadableStream<Uint8Array>({
    async pull(ctrl) {
      await new Promise((r) => setTimeout(r, 6_000)); // 18 s in all: past the 8 s limit
      const next = chunks.shift();
      if (next) ctrl.enqueue(new TextEncoder().encode(next));
      else ctrl.close();
    },
  });
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(body, { headers: { "content-type": "application/json" } })));
  const res = await GET(new NextRequest("http://127.0.0.1:3000/api/bridge/transcript?after=0"), ctx("transcript"));
  const text = res.text();
  await vi.advanceTimersByTimeAsync(30_000);
  expect(JSON.parse(await text)).toEqual({ ok: true, lastId: 7, messages: [], sessionKey: "s" });
});

it("still gives up on a bridge that doesn't start answering", async () => {
  vi.useFakeTimers();
  vi.stubGlobal(
    "fetch",
    vi.fn((_url: string, init: RequestInit) => new Promise((_, reject) => init.signal?.addEventListener("abort", () => reject(init.signal?.reason)))),
  );
  const res = GET(new NextRequest("http://127.0.0.1:3000/api/bridge/snapshot"), ctx("snapshot"));
  await vi.advanceTimersByTimeAsync(16_000);
  expect((await res).status).toBe(502);
});

it("gives the chief's report summary a minute", async () => {
  vi.useFakeTimers();
  let signal: AbortSignal | undefined;
  vi.stubGlobal(
    "fetch",
    vi.fn((_url: string, init: RequestInit) => {
      signal = init.signal ?? undefined;
      return new Promise((resolve) => setTimeout(() => resolve(Response.json({ ok: true, summary: "s" })), 30_000));
    }),
  );
  const req = new NextRequest("http://127.0.0.1:3000/api/bridge/report/draft", {
    method: "POST",
    headers: { host: "127.0.0.1:3000", origin: "http://127.0.0.1:3000", "content-type": "application/json" },
    body: JSON.stringify({ message: "m" }),
  });
  const res = POST(req, ctx("report", "draft"));
  await vi.advanceTimersByTimeAsync(31_000);
  expect((await res).status).toBe(200);
  expect(signal?.aborted).toBe(false);
});

it("waits as long as the page's own client for the slow fleet and local-model routes", async () => {
  vi.useFakeTimers();
  const seen: Record<string, boolean> = {};
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init: RequestInit) => {
      const route = new URL(url).pathname.slice(1);
      return new Promise((resolve, reject) => {
        init.signal?.addEventListener("abort", () => reject(init.signal?.reason));
        // Each answers a little before its client gives up (lib/fleet-client.ts, lib/local-models.ts).
        const after = { "fleet/retire": 110_000, "local-models/server": 110_000, "fleet/models": 55_000, "threads/fresh": 18_000 }[route] ?? 0;
        setTimeout(() => {
          seen[route] = true;
          resolve(Response.json({ ok: true }));
        }, after);
      });
    }),
  );
  const post = (...path: string[]) =>
    POST(
      new NextRequest(`http://127.0.0.1:3000/api/bridge/${path.join("/")}`, {
        method: "POST",
        headers: { host: "127.0.0.1:3000", origin: "http://127.0.0.1:3000", "content-type": "application/json" },
        body: "{}",
      }),
      ctx(...path),
    );
  const answers = [
    post("fleet", "retire"),
    post("local-models", "server"),
    post("threads", "fresh"),
    GET(new NextRequest("http://127.0.0.1:3000/api/bridge/fleet/models?refresh=1"), ctx("fleet", "models")),
  ];
  await vi.advanceTimersByTimeAsync(115_000);
  expect((await Promise.all(answers)).map((r) => r.status)).toEqual([200, 200, 200, 200]);
  expect(Object.keys(seen).sort()).toEqual(["fleet/models", "fleet/retire", "local-models/server", "threads/fresh"]);
});

it("chooses the local models' folder only from the PC itself", async () => {
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  const viaPhone = new NextRequest("https://pc.example.ts.net/api/bridge/local-models/folder", {
    method: "POST",
    headers: { host: "pc.example.ts.net", origin: "https://pc.example.ts.net", "x-forwarded-for": "100.64.0.9", "x-forwarded-proto": "https", "content-type": "application/json" },
    body: JSON.stringify({ path: "E:/Models" }),
  });
  const res = await POST(viaPhone, ctx("local-models", "folder"));
  expect(res.status).toBe(403);
  expect((await res.json()).error).toMatch(/on the PC/);
  expect(fetch).not.toHaveBeenCalled();
});
