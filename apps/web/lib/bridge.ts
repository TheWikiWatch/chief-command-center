import type { ApprovalChoice, ChatAttachment, ExecApproval, Person, Snapshot, Transcript, Peek } from "@/lib/types";
import { requestJson, RequestError, friendlyError } from "@/lib/request";
import { VOICE_FALLBACK_EVENT } from "@/lib/voice-events";
import { currentChatThread } from "@/lib/chat-thread";
import { uploadTimeoutMs } from "@/lib/upload-limits";
export { poll as subscribeBridge } from "@/lib/poll";

const PREFIX = "/api/bridge";
const get = <T>(path: string, signal?: AbortSignal, timeout = 10_000) =>
  requestJson<T>(`${PREFIX}/${path}`, { cache: "no-store", signal }, timeout);
const write = <T>(path: string, body: unknown, timeout = 10_000, method = "POST") =>
  requestJson<T>(`${PREFIX}/${path}`, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }, timeout);

// The chat's requests carry the thread it shows (lib/chat-thread.ts), or the one they name.
const withThread = <T extends Record<string, unknown>>(body: T, thread = currentChatThread()): T => (thread === "main" ? body : { ...body, thread });
const threadQuery = () => (currentChatThread() === "main" ? "" : `&thread=${encodeURIComponent(currentChatThread())}`);

export type HealthResult = {
  ok: boolean;
  status: number;
  error?: string;
  voice?: boolean;
  profile?: string;
  /** The bridge's check of the Hermes names it relies on (hermes_api.py); `pending` while it runs. */
  hermes?: HermesCompat;
};

export type HermesCompat = { pending?: boolean; ok?: boolean; missing?: string[]; features?: Record<string, boolean> };

export type VoiceConfig = {
  ok: boolean;
  missing?: boolean;
  stt?: { provider?: string; enabled?: boolean; model?: string };
  tts?: { provider?: string; voice?: string; fallback?: { at: number; reason?: string; voice?: string } };
  error?: string;
};

export type SettingsProvider = {
  id: string;
  name: string;
  status: "ready" | "needs_keys" | "needs_auth" | "needs_setup" | string;
  hint?: string;
  env_key?: string;
  key_url?: string;
};

export type VoiceChoice = { id: string; label: string; group?: string };

export type HermesSettings = {
  ok: boolean;
  source?: string;
  error?: string;
  /** Replies show as they're written (Hermes's streaming switch; takes effect when Chief next starts). */
  streaming?: boolean;
  stt?: {
    provider?: string;
    enabled?: boolean;
    model?: string;
    providers?: SettingsProvider[];
    models?: string[];
  };
  tts?: {
    provider?: string;
    voice?: string;
    providers?: SettingsProvider[];
    voices?: VoiceChoice[];
    /** Set when this engine has a voice picker ("Edge voice", "VoiceStudio voice"). */
    voice_label?: string;
  };
};

export async function fetchHealth(signal?: AbortSignal): Promise<HealthResult> {
  try {
    const data = await get<{ ok: boolean; profile?: string; voice?: boolean }>("health", signal, 4_000);
    return { ...data, ok: data.ok === true && data.profile === "chief", status: 200,
      error: data.profile !== "chief" ? "Bridge is not the chief's gateway" : undefined,
    } as HealthResult;
  } catch (error) {
    return { ok: false, status: error instanceof RequestError ? error.status : 0, error: friendlyError(error, "Health failed") };
  }
}

export async function fetchSnapshot(signal?: AbortSignal): Promise<Snapshot> {
  const data = await get<Snapshot>("snapshot", signal, 17_000);
  if (!data.ok || !Array.isArray(data.roster)) throw new Error("Invalid snapshot");
  return data;
}
/**
 * What the chat already knows, for a long-poll: the bridge holds the request (up to `wait` seconds)
 * until a row lands after `after`, generating differs from `gen`, or the approval differs.
 */
export type TranscriptWait = { wait: number; gen: boolean; approval: string; clarify: string; notice: string; bg?: string; draft?: string; choice?: string };

function checkTranscriptThread(data: Transcript, requested: string) {
  // Older pages can omit the echo. An explicit mismatch is never a valid fallback.
  if (requested !== currentChatThread() || (data.thread !== undefined && data.thread !== requested)) {
    throw new Error("The conversation changed. Refresh this chat before continuing.");
  }
}

/** `noticeSince`: the newest notice the chat has (epoch seconds), so only newer ones come back. */
export async function fetchTranscript(after = 0, signal?: AbortSignal, live?: TranscriptWait, noticeSince = 0, durable?: number, conversation?: string): Promise<Transcript> {
  const q = new URLSearchParams({ after: String(after) });
  // A conversation with no rows yet (after 0) is held too: the bridge waits for its first one.
  if (after && durable) q.set("durable", String(durable));
  if (after && conversation) q.set("conversation", conversation);
  const hold = !!live;
  if (hold && live) {
    q.set("wait", String(live.wait));
    q.set("gen", live.gen ? "1" : "0");
    q.set("approval", live.approval);
    q.set("clarify", live.clarify);
    q.set("notice", live.notice);
    if (live.bg !== undefined) q.set("bg", live.bg);
    if (live.draft !== undefined) q.set("draft", live.draft);
    if (live.choice !== undefined) q.set("choice", live.choice);
  }
  if (noticeSince) q.set("nsince", String(noticeSince));
  const thread = currentChatThread();
  if (thread !== "main") q.set("thread", thread);
  const data = await get<Transcript>(`transcript?${q}`, signal, hold && live ? (live.wait + 15) * 1000 : 10_000);
  checkTranscriptThread(data, thread);
  if (data.rebind || (data.bind && data.bind.sessionKey !== data.sessionKey)) {
    // Do not forward any pending action, draft or cursor from a mismatched snapshot.
    return { thread, reset: true, rebind: true, messages: [], lastId: 0, sessionKey: "", approval: null, clarify: null, choice: null };
  }
  if (!Array.isArray(data.messages) || typeof data.lastId !== "number" || typeof data.sessionKey !== "string") throw new Error("Invalid transcript");
  return data;
}

/** Load earlier: the page of rows before `before` (oldest first), and whether older ones remain. */
export async function fetchEarlier(before: number, signal?: AbortSignal, durable?: number, conversation?: string): Promise<Transcript> {
  const q = new URLSearchParams({ before: String(before) });
  if (durable) q.set("durable", String(durable));
  if (conversation) q.set("conversation", conversation);
  const thread = currentChatThread();
  const data = await get<Transcript>(`transcript?${q}${threadQuery()}`, signal, 15_000);
  checkTranscriptThread(data, thread);
  if (!Array.isArray(data.messages)) throw new Error("Invalid transcript");
  return data;
}
/** One of the thread's earlier conversations (before a fresh start), read-only. */
export async function fetchPreviousConversation(session: string, before?: number, durable?: number, conversation?: string, signal?: AbortSignal): Promise<Transcript> {
  const q = new URLSearchParams({ after: "0", session });
  if (before) q.set("before", String(before));
  if (durable) q.set("durable", String(durable));
  if (conversation) q.set("conversation", conversation);
  const thread = currentChatThread();
  const data = await get<Transcript>(`transcript?${q}${threadQuery()}`, signal, 20_000);
  checkTranscriptThread(data, thread);
  if (!Array.isArray(data.messages)) throw new Error("That conversation couldn't be read.");
  return data;
}
export const fetchPeek = (id: string) => get<Peek>(`profile/${encodeURIComponent(id)}`);
export async function fetchApprovals(signal?: AbortSignal): Promise<{ ok: boolean; approval: ExecApproval | null }> {
  const data = await get<{ ok: boolean; approval: ExecApproval | null }>(`approvals?x=1${threadQuery()}`, signal);
  if (!data.ok) throw new Error("Approvals unavailable");
  return data;
}
/** Answer the chief's open question: a choice's text, several choices (multi-select), or the owner's own words. */
export const answerQuestion = (id: string, answer: string | string[], thread = currentChatThread()) =>
  write<{ ok: boolean; error?: string; code?: string }>("clarify", withThread({ id, answer }, thread));
/** Pick one of the choices Hermes offered as buttons: Hermes acts on it and says what it did in the chat. */
export const chooseOption = (id: string, value: string) => write<{ ok: boolean; error?: string; code?: string; message?: string }>("choice", withThread({ id, value }), 60_000);
/** Rename a bot (the chief too): its title, and unless `updateSoul` is false, its SOUL's "You are …". */
export const renameProfile = (profile: string, name: string, role: string, updateSoul = true) =>
  write<{ ok: boolean; error?: string; title?: string; name?: string; role?: string; soul?: string }>(
    "profile/rename",
    { profile, name, role, update_soul: updateSoul },
    20_000,
  );
export const resolveApproval = (requestId: string, choice: ApprovalChoice, reason = "") =>
  write<{ ok: boolean; resolved?: number; error?: string; reasonSent?: boolean }>("approve", withThread({ request_id: requestId, choice, ...(reason ? { reason } : {}) }));
export type OutboundAttachment = { name: string; mime: string; data_url: string };
/**
 * `clientId` lets the bridge drop a retry of a send that already reached the chief before timing out. `thread` is the one
 * it was written in, which by the time it goes may not be the one on screen (a send that waited behind another, or was
 * queued). Files get time in proportion to their size (lib/upload-limits.ts).
 */
export function sendToChief(text: string, attachments: OutboundAttachment[] = [], clientId = "", thread = currentChatThread()) {
  const bytes = attachments.reduce((n, a) => n + a.data_url.length, text.length);
  return write<{ ok: boolean; error?: string; duplicate?: boolean; uncertain?: boolean }>("send", withThread({ text, attachments, client_id: clientId }, thread), attachments.length ? uploadTimeoutMs(bytes) : 20_000);
}

export async function fetchVoiceConfig(): Promise<VoiceConfig> {
  try { return await get<VoiceConfig>("voice-config"); }
  catch (error) {
    if (error instanceof RequestError && error.status === 404) return { ok: false, missing: true };
    throw error;
  }
}
export async function fetchSettings(): Promise<HermesSettings> {
  const data = await get<HermesSettings>("settings", undefined, 17_000);
  if (!data.ok) throw new Error(data.error || "Settings unavailable");
  return data;
}
export async function patchSettings(body: {
  stt?: { provider?: string; model?: string; api_key?: string };
  tts?: { provider?: string; voice?: string; api_key?: string };
  secrets?: Record<string, string>;
  streaming?: boolean;
}): Promise<HermesSettings> {
  const data = await write<HermesSettings>("settings", body, 17_000, "PATCH");
  if (!data.ok) throw new Error(data.error || "The settings weren't saved. Try again.");
  return data;
}
/* Settings → Tools: the services the chief uses to make images and search the web (bridge tools_settings.py). */
export type ToolKey = { key: string; label: string; url: string; set: boolean };
export type ToolService = {
  name: string;
  label: string;
  blurb: string;
  badge: string;
  status: "ready" | "needs_keys" | "needs_auth" | "needs_setup" | string;
  hint: string;
  keys: ToolKey[];
  active: boolean;
  recommended: boolean;
  /** Web only: it searches but can't read pages (reading stays with the service that does). */
  searchOnly?: boolean;
};
export type ToolModelChoice = { id: string; label: string; detail: string };
export type ToolsState = {
  ok: boolean;
  error?: string;
  image: { active: string | null; providers: ToolService[]; model: { current: string; options: ToolModelChoice[] } | null };
  web: { active: string | null; providers: ToolService[]; backends: { search: string; extract: string } };
};
export type ToolName = "image" | "web";
export type ToolTestResult = { ok: boolean; error?: string; image?: ChatAttachment; results?: { title: string; url: string }[] };

export async function fetchTools(): Promise<ToolsState> {
  const data = await get<ToolsState>("tools", undefined, 30_000);
  if (!data.ok) throw new Error(data.error || "Tools unavailable");
  return data;
}
export async function patchTools(body: { tool: ToolName; provider?: string; model?: string; keys?: Record<string, string> }): Promise<ToolsState> {
  const data = await write<ToolsState>("tools", body, 30_000, "PATCH");
  if (!data.ok) throw new Error(data.error || "That wasn't saved. Try again.");
  return data;
}
/** Runs the real tool once (one image can take a minute or two on the slower models). */
export const testTool = (tool: ToolName) => write<ToolTestResult>("tools/test", { tool }, 190_000);

/* What the chief can do (bridge abilities.py). "On" and "ready" are separate: Hermes hides a tool that can't run. */
export type AbilityStatus = "ready" | "setup" | "update" | "service" | "model" | "unknown";
export type Ability = { id: string; on: boolean; status: AbilityStatus; /** Another ability it can't work without, now off. */ blockedBy: string };
export type ToolSetup = { id: string; state: "running" | "done" | "error"; stage: "download" | "install" | "check"; received: number; total: number; error: string };
export type AbilitiesState = { ok: boolean; error?: string; abilities: Ability[]; setup: ToolSetup | null };

export async function fetchAbilities(): Promise<AbilitiesState> {
  const data = await get<AbilitiesState>("tools/abilities", undefined, 30_000);
  if (!data.ok) throw new Error(data.error || "Tools unavailable");
  return data;
}
export async function setAbility(id: string, on: boolean): Promise<AbilitiesState> {
  const data = await write<AbilitiesState>("tools/ability", { id, on }, 30_000);
  if (!data.ok) throw new Error(data.error || "That wasn't saved. Try again.");
  return data;
}
type SetupAnswer = { ok: boolean; error?: string; setup: ToolSetup | null };
export const fetchToolSetup = () => get<SetupAnswer>("tools/setup", undefined, 15_000);
export async function startToolSetup(id: string): Promise<SetupAnswer> {
  const data = await write<SetupAnswer>("tools/setup", { id }, 15_000);
  if (!data.ok) throw new Error(data.error || "The set-up didn't start. Try again.");
  return data;
}

/** A reply flagged as a problem: recent errors from the chief's logs and its short summary for the developer. */
export type ReportDraft = { ok: boolean; error?: string; summary?: string; summaryError?: string; errors?: string[] };
export const draftReport = (body: { message: string; previous?: string; note?: string }) => write<ReportDraft>("report/draft", body, 45_000);

/** Stop what the chief is doing now (Hermes's own /stop for this chat). */
export const stopTurn = () => write<{ ok: boolean; error?: string; generating?: boolean }>("stop", withThread({}), 15_000);
export type HelperTail = { ok: boolean; error?: string; id?: string; text?: string; truncated?: boolean; toolCount?: number };
/** One helper's live log (Hermes redacts it), a note to it, or stopping it: only helpers of the current thread. */
export const helperTail = (task: string, signal?: AbortSignal) => get<HelperTail>(`background/tail?task=${encodeURIComponent(task)}${threadQuery()}`, signal);
export const steerHelper = (task: string, text: string) => write<{ ok: boolean; error?: string }>("background/steer", withThread({ task, text }), 15_000);
export const stopHelper = (task: string) => write<{ ok: boolean; error?: string }>("background/stop", withThread({ task }), 15_000);
/** Hermes's /retry: it resends the conversation's last message itself (after a failed turn). */
export const retryTurn = () => write<{ ok: boolean; error?: string }>("retry", withThread({}), 15_000);
/** Take the owner's last message back, with the answer to it (Hermes's /undo). `message` is its stored row: the bridge
 * refuses any message but the last one. */
export const takeBack = (message: number) => write<{ ok: boolean; error?: string; code?: string }>("take-back", withThread({ message }), 25_000);
/** A conversation Hermes paused after a restart cut a reply off: drop that reply (never re-run) and go on. */
export const discardLostTurn = () => write<{ ok: boolean; error?: string }>("discard", withThread({}), 15_000);
/** Hermes's `/model reset` (0.23): the chat leaves a model it was switched to (a one-tap limit switch, /model) for the
 * one chosen in Settings → Models. */
export const resetChatModel = () => write<{ ok: boolean; error?: string; action?: string; generating?: boolean }>("model-reset", withThread({}), 15_000);
export const transcribeAudio = (dataUrl: string, mimeType: string) =>
  write<{ ok: boolean; transcript?: string; error?: string; code?: string; filtered?: boolean; no_speech?: boolean }>("transcribe", { data_url: dataUrl, mime_type: mimeType }, 185_000);
export async function speakText(text: string, timeoutMs = 185_000) {
  const res = await write<{ ok: boolean; data_url?: string; data_urls?: string[]; error?: string; fallback?: boolean; fallback_reason?: string }>(
    "speak",
    { text },
    timeoutMs,
  );
  if (res.ok && res.fallback && typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent(VOICE_FALLBACK_EVENT, { detail: { at: Date.now(), reason: res.fallback_reason || "" } }));
  }
  return res;
}

export function workingPeople(people: Person[]): Person[] {
  return people
    .filter((p) => p.ring === "working" && !p.isChief)
    .sort((a, b) => String(b.startedAt || "").localeCompare(String(a.startedAt || "")));
}
