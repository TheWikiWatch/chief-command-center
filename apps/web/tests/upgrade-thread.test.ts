import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { setChatThread } from "@/lib/chat-thread";
import { fetchTranscript, fetchPreviousConversation, fetchEarlier } from "@/lib/bridge";
import { loadOutbox, saveOutbox } from "@/lib/outbox";
import { useOutbox } from "@/components/chat/use-outbox";
import { pushCapability } from "@/lib/web-push";
afterEach(() => { cleanup(); setChatThread("main"); vi.unstubAllGlobals(); localStorage.clear(); });

it("rejects a mismatched thread before accepting approvals, goals or older pages", async () => {
  const request = vi.fn(async () => Response.json({ thread: "other", ok: true, sessionKey: "example", messages: [], lastId: 8 }));
  vi.stubGlobal("fetch", request);
  await expect(fetchTranscript()).rejects.toThrow(/conversation changed/);
  await expect(fetchEarlier(8)).rejects.toThrow(/conversation changed/);
  await expect(fetchPreviousConversation("example")).rejects.toThrow(/conversation changed/);
});

it("discards in-flight replies after a thread switch even when an old bridge omitted its echo", async () => {
  vi.stubGlobal("fetch", async () => {
    setChatThread("t-abcdef12");
    return Response.json({ sessionKey: "example", messages: [], lastId: 8 });
  });
  await expect(fetchTranscript()).rejects.toThrow(/conversation changed/);
});

it("pairs stored cursors with the correct thread and conversation, leaving older URLs intact", async () => {
  const request = vi.fn(async (_path: string) => Response.json({ ok: true, sessionKey: "example", messages: [], lastId: 8 }));
  vi.stubGlobal("fetch", request);
  await fetchTranscript(8);
  expect(request.mock.calls[0][0]).toBe("/api/bridge/transcript?after=8");
  setChatThread("museum");
  await fetchTranscript(8, undefined, undefined, 0, 71, "a+b");
  await fetchEarlier(8, undefined, 71, "a+b");
  await fetchPreviousConversation("last", 8, 71, "a+b");
  for (const [path] of request.mock.calls.slice(1)) {
    const q = new URL(path, "http://example.invalid").searchParams;
    expect(Object.fromEntries(q)).toMatchObject({ durable: "71", conversation: "a+b", thread: "museum" });
  }
});

it("a held earlier upload in one thread cannot block or be released by another chat", async () => {
  const queued = (id: string, thread: string, held = false) => ({ id, thread, text: id, at: Date.now(), attempts: 0, held, files: [] });
  saveOutbox([queued("first", "main", true), queued("next", "main"), queued("ready", "studio")]);
  const calls: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (_: string, info: RequestInit) => {
    const body = JSON.parse(String(info.body)); calls.push(body.text);
    return Response.json({ ok: true });
  }));
  const { result } = renderHook(() => useOutbox({ thread: "studio", ready: true, onDropped: vi.fn(), onDelivered: vi.fn() }));
  await waitFor(() => expect(calls).toEqual(["ready"]));
  act(() => result.current.retryNow());
  expect(loadOutbox().map(x => x.id)).toEqual(["first", "next"]);
  expect(loadOutbox()[0].held).toBe(true);
});
it.each([" /approve", "/ALWAYS 1", "/new", "/deny", "/model-reset"])("never releases an old queued command %s, even on retry", async text => {
  saveOutbox([{ id: "cmd", thread: "main", text, at: Date.now(), attempts: 1, files: [] }]);
  const request = vi.fn();
  vi.stubGlobal("fetch", request);
  const { result } = renderHook(() => useOutbox({ thread: "main", ready: true, onDropped: vi.fn(), onDelivered: vi.fn() }));
  await waitFor(() => expect(loadOutbox()[0].held).toBe(true));
  await expect(result.current.enqueue("new", text, [])).rejects.toThrow(/Commands/);
  act(() => result.current.retryNow());
  expect(loadOutbox()[0]).toMatchObject({ text, held: true });
  expect(request).not.toHaveBeenCalled();
});

it.each([{ rebind: true }, { bind: { sessionKey: "different", bound: true } }])("drops mixed binding and controls from a long poll", async flags => {
  vi.stubGlobal("fetch", async () => Response.json({ ...flags, thread:"main", sessionKey:"old", messages:[{id:1}], lastId:1, approval:{requestId:"old"}, draft:{text:"old"} }));
  const response = await fetchTranscript(1);
  expect(response).toMatchObject({ rebind:true, lastId:0, messages:[], sessionKey:"", approval:null });
  expect(response.draft).toBeUndefined();
});
it("a capability read never generates a new device key", async () => {
  const methods: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (_: string, args: RequestInit) => {
    methods.push(args.method || "GET");
    return Response.json({ publicKey: args.method === "POST" ? "synthetic" : "", canCreate: true });
  }));
  expect((await pushCapability()).available).toBe(true);
  expect(methods).toEqual(["GET"]);
  expect((await pushCapability(true)).publicKey).toBe("synthetic");
  expect(methods).toEqual(["GET", "GET", "POST"]);
});
