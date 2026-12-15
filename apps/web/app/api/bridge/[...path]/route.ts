import { NextRequest } from "next/server";
import { deniedFilePath, fileSecurityHeaders, permittedOperation, protectFileHeaders, validMutationOrigin } from "@/lib/proxy-policy";
import { uploadTimeoutMs } from "@/lib/upload-limits";
import { bridgeUrl } from "@/lib/server/app-config";
import { isDirectLoopback } from "@/lib/tailnet-guard";
import { invalidateSecondBrain } from "@/lib/server/second-brain";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

function bridgeBase() {
  return bridgeUrl();
}

/** Choosing a folder (the Second Brain's, the local models') names a folder on the PC, which the bridge creates or
 * writes into: only from the PC's own window. */
const PC_ONLY = new Map([
  ["POST setup/second-brain", "Choose the Second Brain folder on the PC."],
  ["POST setup/second-brain/inspect", "Choose the Second Brain folder on the PC."],
  ["POST local-models/folder", "Choose the folder for local models on the PC."],
]);

function token() {
  return process.env.CHIEF_DASHBOARD_TOKEN || "";
}

const FILE_ROUTES = new Set(["file", "preview", "thumb"]);

async function proxy(req: NextRequest, path: string[]) {
  const res = await forward(req, path);
  // next.config.ts leaves the file routes out of the app-wide headers: every answer they give, a refusal too, carries
  // the file set (lib/proxy-policy.ts).
  if (path.length === 1 && FILE_ROUTES.has(path[0])) fileSecurityHeaders(res.headers);
  return res;
}

async function forward(req: NextRequest, path: string[]) {
  if (!permittedOperation("bridge", req.method, path)) return Response.json({ ok: false, error: "Unsupported operation" }, { status: 404 });
  if (req.method !== "GET" && !validMutationOrigin(req.headers, req.url)) return Response.json({ ok: false, error: "Invalid request origin" }, { status: 403 });
  const pcOnly = PC_ONLY.get(`${req.method} ${path.join("/")}`);
  if (pcOnly && !isDirectLoopback(req.headers)) return Response.json({ ok: false, error: pcOnly }, { status: 403 });
  const url = new URL(req.url);
  if (FILE_ROUTES.has(path[0])) {
    const file = url.searchParams.get("path") || "";
    if (deniedFilePath(file)) return Response.json({ ok: false, error: "not found" }, { status: 404 });
  }
  const rel = path.join("/");
  // The live channel (lib/live.ts): streamed through, closed when the page goes away. A gateway that is down
  // answers at once (502), and the page backs off before trying again, so nothing floods.
  if (path[0] === "events") {
    try {
      const upstream = await fetch(`${bridgeBase()}/events`, {
        headers: { Authorization: `Bearer ${token()}` },
        cache: "no-store",
        signal: AbortSignal.any([AbortSignal.timeout(3000 + 6 * 3600 * 1000), req.signal]),
      });
      if (!upstream.ok || !upstream.body) return new Response(null, { status: 502 });
      return new Response(upstream.body, {
        status: 200,
        headers: { "content-type": "text/event-stream", "cache-control": "no-cache, no-transform", "x-accel-buffering": "no" },
      });
    } catch {
      return new Response(null, { status: 502 });
    }
  }
  const target = `${bridgeBase()}/${rel}${url.search}`;
  const headers = new Headers();
  headers.set("Authorization", `Bearer ${token()}`);
  const contentType = req.headers.get("content-type");
  if (contentType) headers.set("Content-Type", contentType);
  const range = req.headers.get("range");
  if (range) headers.set("Range", range);

  // Bodies stream through (an 80 MB send isn't held in this process a second time).
  const body = req.method !== "GET" && req.method !== "HEAD" ? req.body : null;
  const length = req.headers.get("content-length");
  if (length) headers.set("Content-Length", length);

  // A long-poll (/transcript?wait=N) is held by the bridge for up to N seconds (at most 25).
  const wait = path[0] === "transcript" ? Math.min(25, Math.max(0, Number(url.searchParams.get("wait")) || 0)) : 0;
  const timeoutMs = wait ? (wait + 10) * 1000 : answerWithin(path, Number(length) || 0);

  // The time limit is for the bridge to start answering. Once it has, the answer streams to the browser for as long
  // as that takes: a limit over the whole body cut big answers off half-way to a phone ("failed to pipe response"),
  // and the page then asked again from the start. A body that stalls is still ended, after BODY_GRACE_MS.
  const controller = new AbortController();
  const stop = (reason: unknown) => controller.abort(reason);
  let timer = setTimeout(() => stop(new DOMException("The bridge didn't answer in time", "TimeoutError")), timeoutMs);
  // A long-poll the browser gave up on (tab closed, app backgrounded) is not waited out here.
  const onGone = () => stop(req.signal.reason);
  if (wait) req.signal.addEventListener("abort", onGone, { once: true });
  const finish = () => {
    clearTimeout(timer);
    req.signal.removeEventListener("abort", onGone);
  };
  const profile = req.method === "GET" && path[0] === "profile";
  let upstream: Response;
  try {
    upstream = await fetch(target, {
      method: req.method,
      headers,
      body,
      // Required by Node's fetch for a streamed request body.
      ...(body ? { duplex: "half" as const } : {}),
      cache: "no-store",
      signal: controller.signal,
      ...(profile ? { redirect: "manual" as const } : {}),
    });
  } catch {
    finish();
    return Response.json({ ok: false, error: "bridge unreachable" }, { status: 502 });
  }
  clearTimeout(timer);
  timer = setTimeout(() => stop(new DOMException("The answer stalled", "TimeoutError")), Math.max(timeoutMs, BODY_GRACE_MS));
  if (profile) {
    try {
      return await profileResponse(upstream, path[1]);
    } finally {
      finish();
    }
  }
  // A new Second Brain folder takes effect in Today and Vault on the next request.
  if (req.method === "POST" && rel === "setup/second-brain") invalidateSecondBrain();

  const out = new Headers();
  const pass = [
    "content-type",
    "cache-control",
    "content-length",
    "accept-ranges",
    "content-range",
    "content-disposition",
  ];
  for (const key of pass) {
    const v = upstream.headers.get(key);
    if (v) out.set(key, v);
  }
  if (FILE_ROUTES.has(path[0])) protectFileHeaders(out, upstream.ok ? path[0] : "file");
  return new Response(upstream.body ? passThrough(upstream.body, rel, finish) : null, { status: upstream.status, headers: out });
}

/** How long an answer that has started may take to finish streaming. */
const BODY_GRACE_MS = 5 * 60_000;

/**
 * How long the bridge may take to start answering a route: at least as long as the page's own client waits for it
 * (lib/*-client.ts, lib/local-models.ts), so a slow answer reaches the page instead of a cut-off from here. `bytes` is
 * the request body's size: a send streams its files through here first.
 */
function answerWithin(path: string[], bytes = 0): number {
  const top = path[0];
  const rel = path.join("/");
  // A generated portrait waits on the image service (the bridge allows it 150 s); installing a pet downloads its
  // sprite sheet; the pet gallery's first read fetches its whole manifest.
  if (top === "look") return path[2] === "portrait" ? 170_000 : path[2] === "pet" || path[2] === "avatar" ? 70_000 : 8_000;
  if (top === "pets" || top === "pet") return 30_000;
  // Starting a connection waits for the service's sign-in link (Nous and an MCP server each allow 30 s).
  if (rel === "connections/connect") return 75_000;
  if (top === "connections") return 30_000;
  // Provider setup fetches catalogs (setup/models asks the provider afresh) and runs one test completion (60 s).
  if (top === "setup") return 65_000;
  // The fleet's models list asks every connected provider on a refresh (60 s); retiring exports the bot's profile
  // and restoring imports it (120 s).
  if (rel === "fleet/retire" || rel === "fleet/restore") return 125_000;
  if (top === "fleet") return 65_000;
  // Local models: starting the server waits for it to come up (120 s); the catalog prices every model for this PC.
  if (rel === "local-models/server") return 125_000;
  if (top === "local-models") return 65_000;
  // A fresh start waits for Hermes to ask for its confirmation (8 s), right after start-up for the chat to attach.
  if (top === "threads") return 25_000;
  // Routines read every bot's store, and change one in it (15-20 s).
  if (top === "routines") return 25_000;
  if (rel === "tools/test") return 180_000;
  if (rel === "report/draft") return 60_000;
  if (top === "tools") return 30_000;
  if (FILE_ROUTES.has(top) || top === "transcribe" || top === "speak") return 180_000;
  if (top === "snapshot" || top === "settings") return 15_000;
  if (top === "health") return 2_000;
  // As long as the page waits for a send with files of this size (lib/bridge.ts), and a little more.
  if (top === "send") return uploadTimeoutMs(bytes) + 5_000;
  return 8_000;
}

/** The bridge's answer streamed on, with its timers cleared when it ends, and a cut-off logged with its route. */
function passThrough(body: ReadableStream<Uint8Array>, route: string, done: () => void): ReadableStream<Uint8Array> {
  // Taken on the first read, not now: the body stays unlocked until the answer is actually sent.
  let reader: ReadableStreamDefaultReader<Uint8Array> | null = null;
  return new ReadableStream<Uint8Array>({
    async pull(ctrl) {
      reader ??= body.getReader();
      try {
        const { value, done: end } = await reader.read();
        if (end) {
          done();
          ctrl.close();
        } else ctrl.enqueue(value);
      } catch (error) {
        done();
        console.warn(`bridge proxy: the answer to ${route} was cut off (${(error as Error)?.name || "error"})`);
        ctrl.error(error);
      }
    },
    cancel(reason) {
      done();
      void (reader ?? body).cancel(reason).catch(() => undefined);
    },
  });
}

type Ctx = { params: Promise<{ path: string[] }> };

export async function GET(req: NextRequest, ctx: Ctx) {
  const { path } = await ctx.params;
  return proxy(req, path);
}

export async function POST(req: NextRequest, ctx: Ctx) {
  const { path } = await ctx.params;
  return proxy(req, path);
}

export async function PATCH(req: NextRequest, ctx: Ctx) {
  const { path } = await ctx.params;
  return proxy(req, path);
}

/** A bot's photo (`look/<id>/avatar`): the image itself is the body. */
export async function PUT(req: NextRequest, ctx: Ctx) {
  const { path } = await ctx.params;
  return proxy(req, path);
}

/** Installed bridges can return the entire model configuration in Look.
 * Copy only fields used by the profile view and known job metadata. Never
 * forward upstream errors or headers from the unsanitized representation. */
const headers = { "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff" };

function unavailable(status = 502) {
  return Response.json({ ok: false, error: "Profile unavailable." }, { status, headers });
}

function record(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === "object" && !Array.isArray(value);
}

function text(value: unknown) {
  return typeof value === "string" ? value : undefined;
}

function names(value: unknown) {
  return Array.isArray(value) ? value.filter(item => typeof item === "string") : [];
}

function vaultLevel(value: unknown): "none" | "read" | "write" | undefined {
  return value === "none" || value === "read" || value === "write" ? value : undefined;
}

function sanitizeSetup(value: unknown) {
  if (!record(value)) return undefined;
  const bornAt = typeof value.bornAt === "number" && Number.isFinite(value.bornAt) ? value.bornAt : null;
  const probation = value.probation === "passed" || value.probation === "needs work" || value.probation === "pending" || value.probation === "" ? value.probation : "";
  const vault = vaultLevel(value.vault) ?? "none";
  const vaultAsked = vaultLevel(value.vaultAsked);
  const toolsOff = Array.isArray(value.toolsOff)
    ? value.toolsOff.flatMap((entry) => {
        if (!record(entry)) return [];
        const toolset = text(entry.toolset);
        const label = text(entry.label);
        if (!toolset || !label || typeof entry.off !== "boolean") return [];
        const warning = text(entry.warning);
        const locked = typeof entry.locked === "boolean" ? entry.locked : undefined;
        return [{ toolset, label, off: entry.off, ...(warning ? { warning } : {}), ...(locked !== undefined ? { locked } : {}) }];
      })
    : [];
  return {
    roleType: text(value.roleType) ?? "",
    roleLabel: text(value.roleLabel) ?? "",
    bornAt,
    probation,
    firstJob: text(value.firstJob) ?? "",
    acceptance: names(value.acceptance),
    vault,
    ...(vaultAsked ? { vaultAsked } : {}),
    ...(typeof value.vaultConfigured === "boolean" ? { vaultConfigured: value.vaultConfigured } : {}),
    pinned: names(value.pinned),
    toolsOff,
    reportTo: text(value.reportTo) ?? "chief",
    guards: Boolean(value.guards),
  };
}

async function profileResponse(upstream: Response, id: string) {
  if (upstream.status !== 200) {
    await upstream.body?.cancel().catch(() => undefined);
    return unavailable(upstream.status >= 400 && upstream.status < 600 ? upstream.status : 502);
  }
  const data: unknown = await upstream.json().catch(() => null);
  if (!record(data)) return unavailable();
  if (data.ok === false) return unavailable(200);
  if (data.ok !== true || data.id !== id) return unavailable();

  const model = record(data.model) ? data.model : {};
  const flavor = record(data.flavor) ? data.flavor : {};
  const job = record(data.job) ? data.job : null;
  const started = job?.startedAt ?? job?.started_at;
  const setup = sanitizeSetup(data.setup);
  return Response.json({
    ok: true, id,
    description: text(data.description),
    soul: text(data.soul),
    memory: text(data.memory),
    userMemory: text(data.userMemory ?? data.user_memory),
    toolsets: names(data.toolsets),
    skills: names(data.skills),
    model: {
      default: text(model.default) ?? text(data.model),
      provider: text(model.provider) ?? text(data.provider),
    },
    flavor: {
      flavor: text(flavor.flavor) ?? text(data.flavor),
      pin: text(flavor.pin),
      status_note: text(flavor.status_note ?? flavor.statusNote),
    },
    job: job && {
      title: text(job.title),
      status: text(job.status),
      kanbanStatus: text(job.kanbanStatus ?? job.kanban_status),
      taskId: text(job.taskId ?? job.task_id),
      startedAt: typeof started === "number" && Number.isFinite(started) ? started : text(started),
    },
    ...(setup ? { setup } : {}),
  }, { headers });
}
