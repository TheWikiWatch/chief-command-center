"use client";

import { useAttentiveGaze } from "@/lib/use-attentive-gaze";
import dynamic from "next/dynamic";
import { FormEvent, useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore, type ComponentProps, type CSSProperties, type ReactNode } from "react";
import "blobatar/gaze.css";

import { poll } from "@/lib/poll";
import { useResourceHealth } from "@/components/resource-status";
import { staleWindow } from "@/lib/health-store";
import { ChiefPresence } from "@/components/presence";
import { ApprovalSheet } from "@/components/chat/approval-sheet";
import { chiefColor } from "@/lib/bot-identity";
import { ChatHeader, type ChiefMood } from "@/components/chat/chat-header";
import { FollowupCards, followupAsk, useFollowupWatch } from "@/components/chat/followup-cards";
import { Composer, type PendingFile } from "@/components/chat/composer";
import { Thread } from "@/components/chat/thread";
import { PreviousConversations } from "@/components/chat/previous-conversations";
import { GoalStatus, readSessionGoal } from "@/components/chat/goal-status";
import { CheckIcon, PaperclipIcon, XIcon, ZapIcon } from "@/components/icons";
import { btn } from "@/components/ui/button";
import { openSettings } from "@/lib/settings-nav";
import { type MicStatus } from "@/components/mic-button";
import { meterStream } from "@/lib/audio-level";
import { fx } from "@/lib/fx";
import { answerQuestion, chooseOption, fetchEarlier, fetchTranscript, fetchVoiceConfig, resetChatModel, resolveApproval, sendToChief, stopTurn, type OutboundAttachment } from "@/lib/bridge";
import { VOICE_FALLBACK_EVENT } from "@/lib/voice-events";
import { SHOW_APPROVAL_EVENT } from "@/lib/open-target";
import { chatTone, isMachineNote } from "@/lib/chat-tone";
import { computeThinkingChrome, messageTimeMs, shouldClearPendingReply } from "@/lib/thinking-chrome";
import { visibleMessages } from "@/lib/compact-filter";
import { fullPhotosOn, useDashboardPrefs, VOICE_EVENT } from "@/lib/dashboard-prefs";
import { getSpeechPhase, blobToDataUrl, stopSpeech, subscribeSpeaking, toggleSpeechPause } from "@/lib/voice-client";
import type { ApprovalChoice, ChatAttachment, ChatMessage, ChatNotice, ExecApproval, PendingChoice, PendingQuestion, Person, PreviousConversation, ReplyDraft, Transcript, TurnActivity, BackgroundUnit } from "@/lib/types";
import { BackgroundWork, backgroundTaskCount } from "@/components/chat/background-work";
import { admitFiles } from "@/lib/upload-limits";
import { shrinkImage } from "@/lib/image-shrink";
import { isChatCommand, queuedThread, retryable, timedOut, type QueuedSend } from "@/lib/outbox";
import { useOutbox } from "@/components/chat/use-outbox";
import { logSpeech } from "@/lib/speech-log";
import { dropReplays, sameText } from "@/lib/replay-guard";
import { useAssistantName, assistantName } from "@/lib/identity";
import { createDraftStore, useDraft, type DraftStore } from "@/lib/draft-store";
import { speechFailureReason, useReplySpeech } from "@/components/chat/use-reply-speech";
import { focusComposer, OPEN_VOICE_MODE_EVENT, SET_DRAFT_EVENT } from "@/lib/app-events";
import { approvalChoices } from "@/lib/mail-approval";
import { ReportReplySheet } from "@/components/chat/report-reply-sheet";
import { readStart, writeStart } from "@/lib/start-cache";
import { markStart } from "@/lib/startup-timing";
import { currentChatThread } from "@/lib/chat-thread";
import { fetchAbout } from "@/lib/about-client";
import { friendlyError } from "@/lib/request";

/** How many of the chat's latest rows this device keeps for an instant start. */
const KEPT_ON_DEVICE = 40;

// Voice mode loads the first time it is opened.
const VoiceMode = dynamic(() => import("@/components/chat/voice-mode").then((m) => m.VoiceMode), { ssr: false });

/**
 * The unsent message, and the messages waiting to "send after", survive a reload (Android can drop the app from
 * memory mid-thought). Each thread keeps its own: a draft written in one thread must not turn up in the next one
 * opened, where it's easy to send by mistake. The main thread keeps the old key, so a draft from before stays.
 */
const draftKey = (thread: string) => (thread === "main" ? "chief-chat-draft" : `chief-chat-draft:${thread}`);
const afterKey = (thread: string) => `chief-chat-after:${thread}`;

/** Text back in another thread's saved draft (a chat holds only its own), unless that thread has a draft already. */
function restoreDraft(thread: string, text: string) {
  try {
    if (!localStorage.getItem(draftKey(thread))) localStorage.setItem(draftKey(thread), text);
  } catch {
    /* private mode */
  }
}

type AfterItem = { id: string; text: string };
function readAfter(thread: string): AfterItem[] {
  try {
    const saved = JSON.parse(localStorage.getItem(afterKey(thread)) || "[]");
    return Array.isArray(saved) ? saved.filter((x): x is AfterItem => typeof x?.id === "string" && typeof x?.text === "string").slice(0, 20) : [];
  } catch {
    return [];
  }
}

export type ChatSend = (text: string) => Promise<void>;

export function ChiefChat({
  chief,
  people = [],
  lookAtEl,
  connected,
  authFailed,
  approval,
  onSendReady,
  compact,
  onThinkingChange,
  onApprovalResolved,
  onApprovalUpdate,
  onOpenSettings,
  threadSwitcher,
  onOpenStatus,
  missingModel,
  onConnectModel,
}: {
  chief: Person | undefined;
  /** The fleet, for faces on follow-up reminders. */
  people?: Person[];
  lookAtEl: HTMLElement | null;
  connected: boolean;
  authFailed?: boolean;
  approval?: ExecApproval | null;
  onSendReady?: (send: ChatSend | null) => void;
  compact?: boolean;
  onThinkingChange?: (thinking: boolean) => void;
  onApprovalResolved?: (requestId: string) => void;
  /** The pending approval as the bridge reported it with the transcript (so the shell needn't poll it). */
  onApprovalUpdate?: (approval: ExecApproval | null) => void;
  onOpenSettings?: () => void;
  /** The thread switcher shown in the chat header (threads: separate conversations with the chief). */
  threadSwitcher?: ReactNode;
  onOpenStatus?: () => void;
  /** Setup status loaded and the chief still has no working model (e.g. "Set up later"): show a calm guardrail bar. */
  missingModel?: boolean;
  /** Opens the model setup flow directly from the no-model guardrail bar. */
  onConnectModel?: () => void;
}) {
  const assistant = useAssistantName();
  const lookAtRef = useRef(lookAtEl);
  lookAtRef.current = lookAtEl;
  const faceBusyRef = useRef<"thinking" | null>(null);
  const { ref } = useAttentiveGaze(() => lookAtRef.current, () => faceBusyRef.current);
  // A cold start (a phone discarded the page) shows the chat as it was, then the first answer replaces it.
  const [cachedChat] = useState(() => readStart<ChatMessage[]>("chat", currentChatThread()) ?? []);
  const [messages, setMessages] = useState<ChatMessage[]>(cachedChat);
  const lastIdRef = useRef(0);
  // The flag under a reply (components/chat/report-reply-sheet.tsx): only where a report address is built in.
  const [reportSetup, setReportSetup] = useState<{ email: string; versions: { app: string; hermes: string } } | null>(null);
  const [reporting, setReporting] = useState<{ reply: string; previous: string } | null>(null);
  const [reportKey, setReportKey] = useState(0);
  const messagesRef = useRef(messages);
  messagesRef.current = messages;
  useEffect(() => {
    let live = true;
    fetchAbout()
      .then((a) => live && a.reportEmail && setReportSetup({ email: a.reportEmail, versions: { app: a.app, hermes: a.hermes } }))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, []);
  const reportReply = useCallback((m: ChatMessage) => {
    const list = messagesRef.current;
    const at = list.findIndex((x) => x.id === m.id);
    const before = list.slice(0, at < 0 ? list.length : at).reverse().find((x) => x.role === "user" && chatTone(x) === "reply");
    setReporting({ reply: m.content || "", previous: before?.content || "" });
    setReportKey((k) => k + 1); // a fresh sheet per report; closing keeps it, so it animates out
  }, []);
  // The draft lives in a store only the message box subscribes to (lib/draft-store.ts): typing doesn't
  // re-render the chat. Sends read it with draft.get().
  const [draft] = useState(() => createDraftStore(""));
  const setText = draft.set;
  // The chat is mounted per thread (command-shell keys it), so the thread it opened with is its own for life.
  const [thread] = useState(() => currentChatThread());
  useEffect(() => {
    try {
      const saved = localStorage.getItem(draftKey(thread));
      if (saved) setText((current) => current || saved);
    } catch {
      /* private mode */
    }
  }, [setText, thread]);
  useEffect(() => {
    let timer: number | undefined;
    const unsubscribe = draft.subscribe(() => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        try {
          const text = draft.get();
          if (text) localStorage.setItem(draftKey(thread), text);
          else localStorage.removeItem(draftKey(thread));
        } catch {
          /* private mode */
        }
      }, 300);
    });
    return () => {
      unsubscribe();
      window.clearTimeout(timer);
    };
  }, [draft, thread]);
  // Files dragged over the chat (desktop): a drop target over the whole pane.
  const [dropping, setDropping] = useState(false);
  const dragDepth = useRef(0);
  const [busy, setBusy] = useState(false);
  const [pendingReply, setPendingReply] = useState(false);
  /** When the reply being waited for was asked for (epoch seconds, like a notice's `at`). */
  const pendingSince = useRef(0);
  const busyRef = useRef(false);
  const [generating, setGenerating] = useState(false);
  const generatingRef = useRef(false);
  generatingRef.current = generating;
  // Messages to send once the chief finishes the current turn ("Send after"), oldest first; kept on this device.
  const [afterQueue, setAfterQueue] = useState<AfterItem[]>(() => (typeof window === "undefined" ? [] : readAfter(currentChatThread())));
  useEffect(() => {
    try {
      if (afterQueue.length) localStorage.setItem(afterKey(thread), JSON.stringify(afterQueue));
      else localStorage.removeItem(afterKey(thread));
    } catch {
      /* private mode */
    }
  }, [afterQueue, thread]);
  // What was added to running work this session, so its stored copy keeps the "Added while working" tag.
  const steeredTexts = useRef(new Set<string>());
  const [stopping, setStopping] = useState(false);
  const [resolving, setResolving] = useState(false);
  const resolvingRef = useRef(false);
  const [approvalError, setApprovalError] = useState("");
  const [sendError, setSendError] = useState("");
  const [sendNotice, setSendNotice] = useState("");
  // Once the bridge can hold requests (?wait=), the chat long-polls: a reply shows the moment it
  // lands, and an idle chat makes one request every 25s instead of one every 2.5s.
  const [longpoll, setLongpoll] = useState(false);
  const longpollRef = useRef(false);
  const bridgeState = useRef<{ generating: boolean; approval: string; clarify: string; notice: string; bg?: string; draft?: string; choice?: string }>({ generating: false, approval: "", clarify: "", notice: "" });
  // The chief's open question (its turn waits for the answer), notices that aren't replies, and its current step.
  const [question, setQuestion] = useState<PendingQuestion | null>(null);
  // A choice Hermes offers as buttons (a plan limit's model switch, its /model and /reasoning pickers).
  const [choice, setChoice] = useState<PendingChoice | null>(null);
  /** A model this chat was switched to (a limit's one-tap switch, or /model): it outlasts Settings → Models until reset. */
  const [modelOverride, setModelOverride] = useState<Transcript["modelOverride"]>(null);
  const [resettingModel, setResettingModel] = useState(false);
  const questionRef = useRef<PendingQuestion | null>(null);
  questionRef.current = question;
  const [notices, setNotices] = useState<ChatNotice[]>([]);
  const noticeSince = useRef(0);
  // A refusal (Hermes 0.23) marks the owner's message it answers `refused`, a row this page has already: the next read
  // is from the top, applied like a reset, so that row shows its marker.
  const reread = useRef(false);
  // Bumped whenever what's shown is replaced (a reset, a new conversation): a Load earlier answer from before then
  // belongs to rows no longer there.
  const generation = useRef(0);
  // The owner loaded earlier rows and is reading them: nothing is trimmed (MAX_KEPT_MESSAGES) until they're back at the
  // newest, or the oldest rows, the ones just loaded, would go from under them.
  const readingEarlier = useRef(false);
  const [activity, setActivity] = useState<TurnActivity | null>(null);
  // The reply as it's being written (Hermes's draft frames); gone once the stored reply lands.
  const [replyDraft, setReplyDraft] = useState<ReplyDraft | null>(null);
  const settledDraft = useRef(0);
  const [background, setBackground] = useState<BackgroundUnit[]>([]);
  const [previous, setPrevious] = useState<PreviousConversation[]>([]);
  const [goal, setGoal] = useState<Transcript["goal"]>(null);
  const quickReturns = useRef(0);
  const failStreak = useRef(0);
  const approvalUpdate = useRef(onApprovalUpdate);
  approvalUpdate.current = onApprovalUpdate;
  const transcriptHealth = useResourceHealth("Chat", longpoll ? 40_000 : staleWindow(2500));
  const [earlier, setEarlier] = useState<{ more: boolean; loading: boolean; error: string }>({ more: true, loading: false, error: "" });
  const awaitingRef = useRef(false);
  useEffect(() => { setApprovalError(""); }, [approval?.requestId]);
  const [approvalMin, setApprovalMin] = useState(false);
  useEffect(() => { setApprovalMin(false); }, [approval?.requestId]);
  // A tapped approval notification brings the sheet back up if it was minimized to the pill.
  useEffect(() => {
    const show = () => setApprovalMin(false);
    window.addEventListener(SHOW_APPROVAL_EVENT, show);
    return () => window.removeEventListener(SHOW_APPROVAL_EVENT, show);
  }, []);
  const stopMicMeter = useRef<(() => void) | undefined>(undefined);
  useEffect(() => () => stopMicMeter.current?.(), []);
  const prefs = useDashboardPrefs(!!compact);
  const fontPx = prefs.fontPx;
  const speakOn = prefs.speakOn;
  const [voiceHint, setVoiceHint] = useState("");
  const [voiceOpen, setVoiceOpen] = useState(false);
  // Mounted from the first open on (it keeps its exit animation); before that, not even loaded.
  const [voiceMounted, setVoiceMounted] = useState(false);
  if (voiceOpen && !voiceMounted) setVoiceMounted(true);
  // The command palette and shortcuts open voice mode, and put text in the message box (never sending it).
  useEffect(() => {
    const openVoice = () => setVoiceOpen(true);
    const fill = (e: Event) => {
      const text = String((e as CustomEvent<{ text?: string }>).detail?.text || "");
      if (!text) return;
      draft.set(text);
      window.setTimeout(focusComposer, 0);
    };
    window.addEventListener(OPEN_VOICE_MODE_EVENT, openVoice);
    window.addEventListener(SET_DRAFT_EVENT, fill);
    return () => {
      window.removeEventListener(OPEN_VOICE_MODE_EVENT, openVoice);
      window.removeEventListener(SET_DRAFT_EVENT, fill);
    };
  }, [draft]);
  const [voiceLabel, setVoiceLabel] = useState("");
  // Until the first transcript arrives, the thread shows it is loading, not "no messages yet".
  const [loadedOnce, setLoadedOnce] = useState(cachedChat.length > 0);
  const [micStatus, setMicStatus] = useState<MicStatus>({ state: "idle", cancelling: false });
  const micPrev = useRef<MicStatus>({ state: "idle", cancelling: false });
  const [pendingFiles, setPendingFiles] = useState<PendingFile[]>([]);
  const approvalChime = useRef("");
  useEffect(() => {
    if (!approval?.requestId || approvalChime.current === approval.requestId) return;
    approvalChime.current = approval.requestId;
    fx("approval");
  }, [approval?.requestId]);
  const questionChime = useRef("");
  useEffect(() => {
    if (!question?.id || questionChime.current === question.id) return;
    questionChime.current = question.id;
    fx("approval");
  }, [question?.id]);
  const retrySend = useRef<{ signature: string; id: string } | null>(null);
  // Messages waiting for the chief (lib/outbox.ts): sent in order when it is reachable again, each to its own thread.
  const onQueuedDelivered = useCallback((item: QueuedSend, previews: string[]) => {
    // Written in another thread: that one shows it (its stored copy lands there).
    if (queuedThread(item) !== thread) {
      for (const url of previews) URL.revokeObjectURL(url);
      return;
    }
    const images = item.files.filter(f => f.mime.startsWith("image/"));
    const bubble: ChatMessage = {
      id: Date.now(),
      // The queued bubble's row, so it stays the same one (lib/types.ts rowKey).
      rowKey: `q-${item.id}`,
      role: "user",
      content: item.text,
      timestamp: new Date().toISOString(),
      delivery: "sent",
      attachments: previews.map((path, i) => ({ path, name: images[i]?.name || "photo", kind: "image", mime: images[i]?.mime || "image/jpeg" })),
    };
    if (previews.length) sentPreviews.current.set(bubble.id, previews);
    setMessages(m => [...m, bubble]);
    pendingSince.current = Date.now() / 1000;
    setPendingReply(true);
    fx("send");
  }, [thread]);
  const onQueuedDropped = useCallback((item: QueuedSend, reason: string) => {
    const own = queuedThread(item) === thread;
    setSendError(`A queued message wasn't sent: ${reason}${item.text ? (own ? " Its text is back in your draft." : " Its text is back in its thread's draft.") : ""}`);
    if (item.text && own) setText(current => (current.trim() ? current : item.text));
    else if (item.text) restoreDraft(queuedThread(item), item.text);
    fx("error");
  }, [setText, thread]);
  const outbox = useOutbox({ thread, ready: connected && !authFailed, onDelivered: onQueuedDelivered, onDropped: onQueuedDropped });
  const cancelQueued = useCallback(
    (queueId: string) => {
      const item = outbox.cancel(queueId);
      if (item?.text) setText(current => (current.trim() ? current : item.text));
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [outbox.cancel],
  );
  // Previews of sent files (blob: URLs) are released once their "Sending…" bubble is replaced.
  const sentPreviews = useRef(new Map<number, string[]>());
  useEffect(() => {
    for (const [id, urls] of sentPreviews.current) {
      if (messages.some((m) => m.id === id)) continue;
      for (const url of urls) URL.revokeObjectURL(url);
      sentPreviews.current.delete(id);
    }
  }, [messages]);
  useEffect(
    () => () => {
      for (const urls of sentPreviews.current.values()) for (const url of urls) URL.revokeObjectURL(url);
      sentPreviews.current.clear();
    },
    [],
  );
  // "preparing" (voice being made, no sound yet) is shown apart from "playing" (sound coming out).
  const speechPhase = useSyncExternalStore(subscribeSpeaking, getSpeechPhase, () => "idle" as const);
  const paused = speechPhase === "paused";

  const visible = useMemo(
    () => visibleMessages(messages, prefs.compactChat),
    [messages, prefs.compactChat],
  );
  // Reading replies aloud: the speak floor, what was spoken, failures and retry (components/chat/use-reply-speech.ts).
  const { speechFailures, setSpeechFailures, retrySpeech, raiseSpeakFloor, primeFromSnapshot, historyPrimed, sessionKeyRef } = useReplySpeech({
    visible,
    messages,
    speakOn,
    connected,
    approval,
    question,
  });
  useEffect(() => {
    // The conversation as the PC last sent it, for the next start: its last rows, never local drafts or queued sends.
    if (historyPrimed.current) writeStart("chat", messages.filter((m) => m.id > 0 && m.id < 1e12 && !m.queueId).slice(-KEPT_ON_DEVICE), currentChatThread());
  }, [messages, historyPrimed]);
  // Messages waiting in the outbox show after the thread, with Cancel.
  const threadMessages = useMemo(() => {
    const tagged = steeredTexts.current.size
      ? visible.map((m) => (m.role === "user" && !m.steered && steeredTexts.current.has(m.content.trim()) ? { ...m, steered: true } : m))
      : visible;
    return outbox.bubbles.length ? [...tagged, ...outbox.bubbles] : tagged;
  }, [visible, outbox.bubbles]);
  const awaiting = computeThinkingChrome({
    connected,
    pendingReply,
    busy,
    generating,
    approval: !!approval,
    // Thinking must see the full transcript, not the Compact-filtered list
    messages: messages.filter(
      (m) => m.role === "user" || m.role === "assistant" || m.role === "tool" || m.role === "system",
    ),
  });

  awaitingRef.current = awaiting;

  useEffect(() => {
    if (micStatus.state === "recording" || micStatus.state === "transcribing") setVoiceHint("");
  }, [micStatus.state]);

  useEffect(() => {
    let alive = true;
    let base = "";
    // When VoiceStudio (or another plugin engine) failed and Edge spoke instead, say so for 10 minutes.
    let fallbackUntil = 0;
    let clear = 0;
    const show = () => {
      if (!alive || !base) return;
      const fallback = Date.now() < fallbackUntil;
      // The header says "Online" when voice is fine; which engines speak and listen is in Settings → Voice.
      setVoiceLabel(fallback ? "Online \u00b7 speaking with the backup voice" : "");
      window.clearTimeout(clear);
      if (fallback) clear = window.setTimeout(show, fallbackUntil - Date.now() + 50);
    };
    const load = () => {
      fetchVoiceConfig()
        .then((cfg) => {
          if (!alive) return;
          if (cfg.missing) {
            base = "";
            setVoiceLabel("Voice isn't ready. Restart the app once.");
            return;
          }
          const stt = cfg.stt?.provider || "local";
          const tts = cfg.tts?.provider || "edge";
          base = `Voice \u00b7 ${stt} / ${tts}`;
          const at = cfg.tts?.fallback?.at;
          if (at) fallbackUntil = Math.max(fallbackUntil, at * 1000 + 600_000);
          show();
        })
        .catch(() => {
          if (alive) setVoiceLabel("");
        });
    };
    const onFallback = () => {
      fallbackUntil = Date.now() + 600_000;
      show();
    };
    load();
    window.addEventListener(VOICE_EVENT, load);
    window.addEventListener(VOICE_FALLBACK_EVENT, onFallback);
    return () => {
      alive = false;
      window.clearTimeout(clear);
      window.removeEventListener(VOICE_EVENT, load);
      window.removeEventListener(VOICE_FALLBACK_EVENT, onFallback);
    };
  }, []);

  useEffect(() => {
    onThinkingChange?.(awaiting);
  }, [awaiting, onThinkingChange]);
  useEffect(() => {
    if (shouldClearPendingReply({ pendingReply, messages, generating, busy })) {
      setPendingReply(false);
    }
  }, [messages, pendingReply, generating, busy]);


  useEffect(() => {
    return () => onThinkingChange?.(false);
  }, [onThinkingChange]);


  const conversation = useRef<string | undefined>(undefined);
  const tailUid = useRef<number | undefined>(undefined);
  const headUid = useRef<number | undefined>(undefined);
  const applyTranscript = useCallback(
    (data: Transcript, after: number) => {
      setGenerating(!!data.generating);
      if (historyPrimed.current && data.sessionKey !== sessionKeyRef.current) {
        setGoal(null);
        // An answer without a session (a gateway restarting) is a blip, not a new conversation: keep what's shown.
        if (!data.sessionKey) return;
        // A real new conversation: what's on screen stays until its history arrives (the full fetch below
        // replaces it), so the chat never flashes empty.
        historyPrimed.current = false;
        setPrevious([]);
        lastIdRef.current = 0;
        noticeSince.current = 0;
        setEarlier({ more: true, loading: false, error: "" });
        earlierCursor.current = null;
        generation.current += 1;
        readingEarlier.current = false;
        stopSpeech();
        if (after) return;
      }
      if (after && data.conversationId && conversation.current && data.conversationId !== conversation.current && !data.reset) {
        // No page from a different conversation may be appended, even if row ids overlap.
        setGoal(null);
        setPrevious([]);
        reread.current = true;
        generation.current += 1;
        return;
      }
      conversation.current = data.conversationId;
      setGoal(data.sessionKey && (data.thread === thread || (data.thread === undefined && thread === "main")) ? readSessionGoal(data.goal) : null);
      if (Array.isArray(data.previous)) setPrevious(data.previous);
      else if (data.reset) setPrevious([]);
      tailUid.current = data.lastDurableId ?? data.messages?.find(m => m.id === data.lastId)?.durableId;
      if (!after || data.reset || !historyPrimed.current) {
        earlierCursor.current = data.cursor ?? null;
        headUid.current = data.cursorDurableId;
        setEarlier({ more: data.more ?? true, loading: false, error: "" });
      }
      const canPrime = !!(data.sessionKey || (data.messages || []).length);
      if (!historyPrimed.current) {
        if (after) {
          lastIdRef.current = 0;
          return;
        }
        if (!canPrime) return;
        lastIdRef.current = data.lastId || 0;
        generation.current += 1;
        setMessages(data.messages || []);
        if (typeof data.more === "boolean") setEarlier((e) => ({ ...e, more: !!data.more }));
        primeFromSnapshot(data);
        return;
      }
      if (data.reset) {
        // Hermes rewrote the conversation (Send again and Retry run its /retry, which writes every row again with new
        // ids): this page replaces what's shown. Copies of rows already here are history, never read aloud again.
        const rows = data.messages || [];
        const known = new Set(messagesRef.current.flatMap((m) => (m.uid ? [m.uid] : [])));
        const lastCopy = rows.reduce((n, m) => (m.uid && known.has(m.uid) ? Math.max(n, m.id) : n), 0);
        raiseSpeakFloor(lastCopy || rows.reduce((n, m) => Math.max(n, m.id), data.lastId || 0));
        lastIdRef.current = data.lastId || 0;
        generation.current += 1;
        readingEarlier.current = false;
        setMessages(rows);
        if (typeof data.more === "boolean") setEarlier((e) => ({ ...e, more: !!data.more }));
        return;
      }
      lastIdRef.current = data.lastId || after;
      if (!after) {
        generation.current += 1;
        readingEarlier.current = false;
        setMessages(data.messages || []);
        if (typeof data.more === "boolean") setEarlier((e) => ({ ...e, more: !!data.more }));
        if (data.sessionKey && data.sessionKey !== sessionKeyRef.current) primeFromSnapshot(data);
        return;
      }
      if (data.messages?.length) {
        if (!readingEarlier.current && messagesRef.current.length + data.messages.length > MAX_KEPT_MESSAGES) {
          // Trimming a previously complete transcript makes earlier history available again.
          earlierCursor.current = null;
          headUid.current = undefined;
          setEarlier(e => e.more ? e : { ...e, more: true });
        }
        setMessages((prev) => mergeMsgs(prev, data.messages, readingEarlier.current ? Number.POSITIVE_INFINITY : MAX_KEPT_MESSAGES));
        const replays = data.messages.filter((m) => m.replay).length;
        if (replays) {
          // Hermes compacted the chief's context and re-sent the conversation it kept. Not new: not shown or spoken.
          logSpeech({
            at: Date.now(),
            preview: "Context compaction",
            parts: 0,
            outcome: "skipped",
            reason: `${replays} earlier ${replays === 1 ? "message was" : "messages were"} re-sent after compaction; not shown or read again`,
            hidden: document.visibilityState === "hidden",
            metered: false,
          });
        }
        if (data.messages.some((m) => !m.replay && m.role === "assistant" && chatTone(m) === "reply" && (m.content || "").trim())) fx("reply");
      }
    },
    [primeFromSnapshot, raiseSpeakFloor, historyPrimed, sessionKeyRef, thread],
  );

  useEffect(() => poll(async signal => {
    const fromTop = reread.current && historyPrimed.current;
    reread.current = false;
    const after = historyPrimed.current && !fromTop ? lastIdRef.current || 0 : 0;
    // What the bridge last told us, not local guesses: a difference would return the long-poll at once.
    const state = bridgeState.current;
    const live = longpollRef.current && historyPrimed.current && !fromTop
      ? { wait: 25, gen: state.generating, approval: state.approval, clarify: state.clarify, notice: state.notice, bg: state.bg, draft: state.draft, choice: state.choice }
      : undefined;
    const started = Date.now();
    // An open long-poll is the chat connected and waiting for news, not a chat gone quiet.
    if (live) transcriptHealth.pending();
    try {
      const data = await fetchTranscript(after, signal, live, after ? noticeSince.current : 0, tailUid.current, conversation.current);
      if (signal.aborted) {
        reread.current ||= fromTop;
        return;
      }
      if (data.rebind || (historyPrimed.current && !!data.sessionKey && data.sessionKey !== sessionKeyRef.current) ||
          (after && data.conversationId && conversation.current && data.conversationId !== conversation.current && !data.reset)) {
        generation.current += 1;
        historyPrimed.current = false;
        readingEarlier.current = false;
        conversation.current = tailUid.current = headUid.current = undefined;
        lastIdRef.current = noticeSince.current = settledDraft.current = 0;
        earlierCursor.current = null;
        bridgeState.current = { generating: false, approval: "", clarify: "", notice: "" };
        stopSpeech();
        setEarlier({ more: false, loading: false, error: "" });
        setMessages([]);
        setGoal(null);
        setPrevious([]);
        setQuestion(null);
        setChoice(null);
        setActivity(null);
        setBackground([]);
        setNotices([]);
        setReplyDraft(null);
        setGenerating(false);
        setPendingReply(false);
        setModelOverride(null);
        approvalUpdate.current?.(null);
        if (data.rebind || after) return;
      }
      applyTranscript(fromTop ? { ...data, reset: true } : data, after);
      setLoadedOnce(true);
      markStart("chat");
      bridgeState.current = {
        generating: !!data.generating,
        approval: data.approval?.requestId || "",
        clarify: data.clarify?.id || "",
        notice: data.noticeHead || "",
        // Only a bridge that reports background work (or drafts) is asked to wake on it.
        ...(typeof data.backgroundSig === "string" ? { bg: data.backgroundSig } : {}),
        ...(typeof data.draftSig === "string" ? { draft: data.draftSig } : {}),
        // Only a bridge that offers choices is asked to wake on them.
        ...("choice" in data ? { choice: data.choice?.id || "" } : {}),
      };
      // The draft stays on the bridge until the turn ends; once the stored reply it became has landed here, that
      // draft is done with, even if the turn is still wrapping up.
      if (after > 0 && data.draft?.id && data.messages.some((m) => m.role === "assistant" && chatTone(m) === "reply" && (m.content || "").trim())) {
        settledDraft.current = data.draft.id;
      }
      setReplyDraft((prev) => {
        const next = data.generating && data.draft?.text && data.draft.id !== settledDraft.current ? data.draft : null;
        return prev && next && prev.id === next.id && prev.text === next.text ? prev : next;
      });
      setBackground(Array.isArray(data.background) ? data.background : []);
      if ("clarify" in data) setQuestion(data.clarify ?? null);
      if ("choice" in data) setChoice(data.choice ?? null);
      if ("modelOverride" in data) setModelOverride((was) => (was?.model === data.modelOverride?.model ? was : data.modelOverride ?? null));
      setActivity(data.activity ?? null);
      if (Array.isArray(data.notices)) {
        const fresh = data.notices;
        if (after && fresh.some((n) => n.refusal && n.at > noticeSince.current)) reread.current = true;
        setNotices((prev) => {
          const base = after ? prev : [];
          const have = new Set(base.map((n) => n.id));
          const next = [...base, ...fresh.filter((n) => !have.has(n.id))].sort((a, b) => a.at - b.at);
          noticeSince.current = next.length ? next[next.length - 1].at : noticeSince.current;
          return next.length === base.length && after ? prev : trimNotices(next, messagesRef.current);
        });
      }
      if ("approval" in data) approvalUpdate.current?.(data.approval ?? null);
      if (data.longpoll && !longpollRef.current) {
        longpollRef.current = true;
        setLongpoll(true);
      }
      // A long-poll that keeps coming straight back (a bridge that can't hold) must not spin.
      quickReturns.current = live && Date.now() - started < 300 && !data.messages.length ? quickReturns.current + 1 : 0;
      transcriptHealth.success();
      failStreak.current = 0;
    } catch (error) {
      reread.current ||= fromTop;
      if (!signal.aborted) {
        transcriptHealth.failure(error);
        setGoal(null);
        failStreak.current += 1;
      }
    }
    // After a failure, wait before the next try (1 s, 2 s, 4 s … 10 s): two tries 150 ms apart fail for the same
    // reason, and "two failures in a row" (a real error) needs them to be separate. A read from the top goes at once.
  }, () => (failStreak.current ? Math.min(1000 * 2 ** (failStreak.current - 1), 10_000) : reread.current ? 0 : longpollRef.current ? (quickReturns.current > 3 ? 2500 : 150) : awaitingRef.current ? 800 : 2500)), [applyTranscript, transcriptHealth, historyPrimed, sessionKeyRef]);

  // Load earlier: pages of older rows before the oldest one shown.
  // Where the next page starts: the bridge's cursor, so rows skipped here are never asked for again.
  const earlierCursor = useRef<number | null>(null);
  const loadEarlier = useCallback(async () => {
    const oldest = messages.reduce((n, m) => (m.id > 0 && m.id < 1e12 ? Math.min(n, m.id) : n), Number.POSITIVE_INFINITY);
    if (!Number.isFinite(oldest)) return;
    let before = Math.min(oldest, earlierCursor.current ?? oldest);
    let durable = before === earlierCursor.current && headUid.current ? headUid.current : messages.find(m => m.id === before)?.durableId;
    // Earlier pages include the conversation archived at the chief's last compaction; the thread already
    // shows its kept tail as the copies Hermes re-inserted (flagged replay), so skip their originals.
    const copies = new Set(messages.filter(m => m.replay).map(m => `${m.role}|${sameText(m.content || "")}`));
    const have = new Set(messages.map(m => m.id));
    // A reset (Send again's /retry) can land while the pages are on their way: then they're older rows of a
    // conversation no longer shown, and must not go in front of the new one.
    const asked = generation.current;
    setEarlier(e => ({ ...e, loading: true, error: "" }));
    try {
      let found: ChatMessage[] = [];
      let more = true;
      // A page can be all tool calls or copies: read on (a few pages) until something shows.
      for (let page = 0; page < 3 && more && !found.length; page++) {
        const data = durable || conversation.current ? await fetchEarlier(before, undefined, durable, conversation.current) : await fetchEarlier(before);
        if (asked !== generation.current) break;
        if (data.reset) {
          applyTranscript(data, 0);
          return;
        }
        if (data.conversationId && conversation.current && data.conversationId !== conversation.current) {
          reread.current = true;
          setEarlier(e => ({ ...e, loading: false, error: "" }));
          return;
        }
        found = data.messages.filter(m => !have.has(m.id) && !m.replay && m.id < oldest && !copies.has(`${m.role}|${sameText(m.content || "")}`));
        more = !!data.more;
        const cursor = data.cursor ?? Math.min(...data.messages.map(m => m.id));
        if (!Number.isFinite(cursor) || cursor >= before) { more = false; break; }
        before = cursor;
        durable = data.cursorDurableId ?? data.messages.find(m => m.id === cursor)?.durableId;
      }
      if (asked !== generation.current) {
        setEarlier(e => ({ ...e, loading: false }));
        return;
      }
      earlierCursor.current = before;
      headUid.current = durable;
      if (found.length) {
        readingEarlier.current = true;
        setMessages(prev => [...found.filter(m => !prev.some(p => p.id === m.id)), ...prev]);
      }
      setEarlier({ more, loading: false, error: "" });
    } catch (error) {
      setEarlier(e => ({ ...e, loading: false, error: asked === generation.current ? friendlyError(error, "Couldn't load earlier messages.") : "" }));
    }
  }, [messages, applyTranscript]);

  // Back at the newest messages: the rows Load earlier added may be trimmed again.
  const releaseEarlier = useCallback(() => {
    earlierCursor.current = null;
    headUid.current = undefined;
    readingEarlier.current = false;
  }, []);

  useEffect(() => {
    if (!pendingReply || generating || busy) return;
    const timer = window.setTimeout(() => setPendingReply(false), 21_000);
    return () => window.clearTimeout(timer);
  }, [pendingReply, generating, busy]);

  // Hermes answered the send by pausing the conversation, the turn failed (a limit, a provider down), or the model's
  // safety filter refused the message: no reply is coming, so the chat isn't "thinking" (a few seconds' slack for the
  // two clocks).
  useEffect(() => {
    if (pendingReply && notices.some((n) => (n.paused || n.turnFailure || n.refusal) && n.at >= pendingSince.current - 5)) setPendingReply(false);
  }, [notices, pendingReply]);



  function addFiles(list: FileList | null) {
    const picked = Array.from(list || []);
    if (!picked.length) return;
    setSendError("");
    // Photos are shrunk on this device first (lib/image-shrink.ts) unless Settings says full size.
    void Promise.all(picked.map(file => (fullPhotosOn() ? file : shrinkImage(file)))).then(admit);
  }

  // The box's files as last set here, ahead of the next render: two drops in a row both count against the limits.
  const pendingRef = useRef(pendingFiles);
  pendingRef.current = pendingFiles;
  function admit(incoming: File[]) {
    // Worked out first, then set: an updater runs again under React's checks, and would make its previews twice.
    const current = pendingRef.current;
    const { accepted, error } = admitFiles(current.map(item => ({ name: item.name, size: item.file.size })), incoming);
    if (error) setSendError(error);
    if (!accepted.length) return;
    const added: PendingFile[] = accepted.map((file, i) => ({
      id: `${file.name}-${file.size}-${file.lastModified}-${current.length + i}`,
      name: file.name || "file",
      mime: file.type || "application/octet-stream",
      previewUrl: URL.createObjectURL(file),
      file,
    }));
    pendingRef.current = [...current, ...added];
    setPendingFiles(list => [...list, ...added]);
  }

  function removeFile(id: string) {
    setPendingFiles(current => {
      const target = current.find(item => item.id === id);
      if (target?.previewUrl) URL.revokeObjectURL(target.previewUrl);
      return current.filter(item => item.id !== id);
    });
  }

  // Sends go one after another: a message typed while one is on its way follows it instead of colliding with
  // it (the box never locks), and each still gets its own id, so nothing is doubled.
  const inflight = useRef<Promise<void> | null>(null);
  // Files go only when given: quick replies, follow-ups, Connect cards and Today's tasks must not take the photos
  // waiting in the box with them (onSubmit passes the composer's own).
  function sendBody(body: string, files: PendingFile[] = []): Promise<void> {
    const previous = inflight.current;
    const run = (previous ? previous.catch(() => undefined) : Promise.resolve()).then(() => sendOne(body, files));
    inflight.current = run;
    void run.catch(() => undefined).finally(() => {
      if (inflight.current === run) inflight.current = null;
    });
    return run;
  }

  async function sendOne(body: string, files: PendingFile[]): Promise<void> {
    const trimmed = body.trim();
    if (!trimmed && !files.length) throw new Error("Message is empty.");
    if (isChatCommand(trimmed) && (!connected || files.length)) {
      throw new Error("Your command is still in the draft. Check the current chat and send it while connected without attachments.");
    }
    if (authFailed) throw new Error(`${assistantName()} is unavailable. Your message has been kept.`);
    // While the chief waits on its question, what you type is the answer (shown as the question and its
    // answer, not as a new message).
    const open = questionRef.current;
    if (open && connected && !files.length && trimmed) {
      busyRef.current = true;
      setBusy(true);
      setSendError("");
      try {
        await answerOpenQuestion(open.id, trimmed);
        showNotice(`Answer sent to ${assistantName()}.`);
      } finally {
        busyRef.current = false;
        setBusy(false);
      }
      return;
    }
    // A gateway command ("/new", "/approve"): Hermes answers it with a notice and never stores it as a
    // message, so it gets no bubble that would wait forever for its stored copy.
    if (connected && !files.length && isChatCommand(trimmed)) {
      busyRef.current = true;
      setBusy(true);
      setSendError("");
      try {
        const result = await sendToChief(trimmed, [], newSendId(), thread);
        if (!result.ok) throw new Error(result.error || `${assistantName()} did not accept the command.`);
        showNotice(`Sent ${trimmed.split(/\s/)[0]}.`);
        fx("send");
      } finally {
        busyRef.current = false;
        setBusy(false);
      }
      return;
    }
    if (!connected) {
      // The chief is unreachable: the message waits in the outbox and goes when it is back.
      await outbox.enqueue(newSendId(), trimmed, files.map(file => ({ name: file.name, mime: file.mime, blob: file.file })));
      releasePending(files);
      setSendError("");
      showNotice(`${assistantName()} is offline. Your message will go once they're back.`);
      fx("send");
      return;
    }
    busyRef.current = true;
    setBusy(true);
    pendingSince.current = Date.now() / 1000;
    setPendingReply(true);
    setSendError("");
    setSendNotice("");
    const localAttachments: ChatAttachment[] = files.map(file => ({
      path: file.previewUrl || file.name,
      name: file.name,
      kind: file.mime.startsWith("image/") ? "image" : file.mime.startsWith("video/") ? "video" : file.mime.startsWith("audio/") ? "audio" : "file",
      mime: file.mime,
    }));
    // Sent while the chief works: it is added to that work (steer mode), not a new turn.
    const steered = generatingRef.current && !files.length;
    if (steered) steeredTexts.current.add(trimmed);
    const optimistic: ChatMessage = {
      id: Date.now(),
      role: "user",
      content: trimmed,
      timestamp: new Date().toISOString(),
      attachments: localAttachments.filter(item => item.path || item.name),
      ...(steered ? { steered: true } : {}),
    };
    setMessages(m => [...m, optimistic]);
    // Retrying the same draft reuses its id, so a send that timed out after the chief got it is not doubled.
    const signature = JSON.stringify([trimmed, files.map(file => file.id)]);
    if (retrySend.current?.signature !== signature) retrySend.current = { signature, id: newSendId() };
    const clientId = retrySend.current.id;
    try {
      const attachments: OutboundAttachment[] = await Promise.all(files.map(async file => ({
        name: file.name,
        mime: file.mime,
        data_url: await blobToDataUrl(file.file),
      })));
      // This chat's own thread, named: a message that waited behind a slow upload goes where it was written, even if
      // another thread is open by now.
      const result = await sendToChief(trimmed, attachments, clientId, thread);
      // Accepted by the bridge but refused: not something a retry fixes.
      if (result.uncertain) throw Object.assign(new Error("Delivery is unconfirmed. Check this conversation before sending again."), { status: 422 });
      if (!result.ok) throw Object.assign(new Error(result.error || `${assistantName()} did not accept the message.`), { status: 422 });
      retrySend.current = null;
      setPendingFiles(current => current.filter(item => !files.some(file => file.id === item.id)));
      const previews = files.map(file => file.previewUrl).filter((url): url is string => !!url);
      if (previews.length) sentPreviews.current.set(optimistic.id, previews);
      // The chief has it; the bubble stays until the transcript brings the stored copy.
      setMessages(m => m.map(item => (item === optimistic ? { ...item, delivery: "sent" } : item)));
      showNotice(steered ? `Added to what ${assistantName()} is doing.` : `Sent to ${assistantName()}.`);
      fx("send");
    } catch (error) {
      setPendingReply(false);
      setMessages(m => m.filter(item => item !== optimistic));
      if (retryable(error)) {
        // The network or the gateway, not the message: queue it under the same id, so if it did reach
        // The chief before the failure the bridge drops the repeat.
        retrySend.current = null;
        const reason = friendlyError(error, `${assistantName()} is unreachable.`);
        await outbox.enqueue(clientId, trimmed, files.map(file => ({ name: file.name, mime: file.mime, blob: file.file })), { reason, timedOut: timedOut(error) });
        releasePending(files);
        showNotice(`Couldn't reach ${assistantName()}. Queued; it will retry on its own.`);
        return;
      }
      const detail = friendlyError(error, "That didn't send.");
      setSendError(`${detail} Your draft has been kept.`);
      fx("error");
      throw error;
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }

  const noticeTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(noticeTimer.current), []);
  function showNotice(text: string) {
    setSendNotice(text);
    if (noticeTimer.current) clearTimeout(noticeTimer.current);
    noticeTimer.current = setTimeout(() => setSendNotice(""), 4000);
  }

  /** Stop the chief's current turn (Hermes's /stop). The partial reply stays in the thread. */
  async function stopWork() {
    if (stopping) return;
    setStopping(true);
    try {
      const res = await stopTurn();
      if (!res.ok) throw new Error(res.error || "Couldn't stop.");
      setPendingReply(false);
      showNotice(`Stopped ${assistantName()}.`);
      fx("send");
    } catch (error) {
      setSendError(friendlyError(error, `Couldn't stop ${assistantName()}.`));
      fx("error");
    } finally {
      setStopping(false);
    }
  }

  /** "Send after": the draft waits as a chip and goes, in order, once the chief finishes. */
  function sendAfter() {
    const body = draft.get().trim();
    if (!body) return;
    if (isChatCommand(body)) {
      setSendError("Commands apply to the current chat. Check the active request and send directly.");
      return;
    }
    setAfterQueue((q) => [...q, { id: newSendId(), text: body }]);
    setText("");
    showNotice(`Will send when ${assistantName()} finishes.`);
  }

  /** Files now owned by the outbox leave the composer (their composer previews are released). */
  function releasePending(files: PendingFile[]) {
    setPendingFiles(current => current.filter(item => !files.some(file => file.id === item.id)));
    for (const file of files) if (file.previewUrl) URL.revokeObjectURL(file.previewUrl);
  }
  // Send-after chips go one at a time, each when the chief is idle again (the send itself makes it busy).
  useEffect(() => {
    if (!afterQueue.length || generating || busy || !connected || authFailed) return;
    const timer = setTimeout(() => {
      if (generatingRef.current || busyRef.current) return;
      const [next, ...rest] = afterQueue;
      if (isChatCommand(next.text)) {
        setSendError("Take the waiting command back into your draft to review before sending.");
        return;
      }
      setAfterQueue(rest);
      void sendBody(next.text, []).catch((error) => afterFailed(next, error));
    }, 600);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [afterQueue, generating, busy, connected, authFailed]);

  /** A send-after that failed: back in line when a retry can fix it, otherwise its words return to the box. */
  function afterFailed(item: AfterItem, error: unknown) {
    if (retryable(error)) {
      setAfterQueue((q) => [item, ...q]);
      return;
    }
    setText((current) => (current.trim() ? `${item.text}\n\n${current}` : item.text));
  }

  // A workflow handoff must never answer a clarification, attach a draft, change chats,
  // run a slash command or enter the offline queue. Only a positive receipt means sent.
  const sendRef = useRef<ChatSend>(sendBody);
  sendRef.current = async (body) => {
    if (!connected || authFailed || busyRef.current || inflight.current || questionRef.current || choice || approval ||
        thread !== currentChatThread() || !body.trim() || body.trimStart().startsWith("/")) {
      throw Object.assign(new Error("Check the active chat and finish any pending question before sending this request."), { unsent: true });
    }
    const result = await sendToChief(body, [], newSendId(), thread);
    if (result.uncertain || !result.ok) throw new Error(result.error || "Check this chat for a receipt before trying again.");
    setPendingReply(true);
    fx("send");
  };
  useEffect(() => {
    onSendReady?.(body => sendRef.current(body));
    return () => onSendReady?.(null);
  }, [onSendReady]);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    const body = draft.get().trim();
    if (!body && !pendingFiles.length) return;
    const files = pendingFiles;
    // The box clears at once, so the next message can be typed while this one goes. A refused send puts the
    // text back (ahead of anything typed since).
    setText("");
    try {
      await sendBody(body, files);
    } catch (error) {
      const typed = draft.get();
      setText(typed.trim() && body ? `${body}\n\n${typed}` : body || typed);
      // sendOne already said what happened when it could (with "Your draft has been kept."); keep that.
      setSendError((current) => current || friendlyError(error, "That didn't send. Your draft has been kept."));
    }
  }

  function chooseApproval(choice: ApprovalChoice) {
    if (!approval || resolvingRef.current || thread !== currentChatThread()) return;
    if (!approvalChoices(approval)[choice]) return;
    const requestId = approval.requestId;
    resolvingRef.current = true;
    setResolving(true);
    setApprovalError("");
    void resolveApproval(requestId, choice)
      .then((result) => {
        if (!result.ok || !result.resolved) throw new Error(result.error || "That approval is no longer pending. Wait for the next update.");
        if (choice === "always") fx("confirm");
        onApprovalResolved?.(requestId);
      })
      .catch((error) => {
        setApprovalError(friendlyError(error, "That didn't go through. Check whether it's still waiting before trying again."));
        fx("error");
      })
      .finally(() => {
        resolvingRef.current = false;
        setResolving(false);
      });
  }

  const chooseOffered = useCallback(async (id: string, value: string) => {
    const result = await chooseOption(id, value);
    if (!result.ok) {
      if (result.code === "gone") setChoice(null);
      throw new Error(result.error || "That didn't work.");
    }
    setChoice((c) => (c?.id === id ? null : c));
  }, []);

  const answerOpenQuestion = useCallback(async (id: string, answer: string | string[]) => {
    const result = await answerQuestion(id, answer, thread);
    if (!result.ok) {
      if (result.code === "gone") setQuestion(null);
      throw new Error(result.error || `${assistantName()} didn't get the answer.`);
    }
    setQuestion((q) => (q?.id === id ? null : q));
    fx("send");
  }, [thread]);

  const mood: ChiefMood = approval || question
    ? "approval"
    : micStatus.state === "recording"
      ? "listening"
      : paused
        ? "paused"
        : speechPhase === "playing"
          ? "speaking"
          : speechPhase === "preparing"
            ? "preparing"
            : awaiting
            ? "thinking"
            : !connected || authFailed
              ? "offline"
              : "online";
  // Background work: the chat stays usable ("online"), but the face shows the chief is busy and the header says so.
  const backgroundTasks = backgroundTaskCount(background);
  const faceMood = backgroundTasks && mood === "online" ? "thinking" : mood;
  faceBusyRef.current = faceMood === "thinking" || faceMood === "preparing" ? "thinking" : null;
  const chiefFace = chief ? <ChiefPresence chief={chief} size={36} mood={faceMood} gazeRef={ref} /> : null;
  const followups = useFollowupWatch(messages, { primed: historyPrimed.current && messages.length > 0, busy: awaiting || busy });

  const onMicStatus = (next: MicStatus) => {
    const prev = micPrev.current;
    if (prev.state !== "recording" && next.state === "recording") fx("voice", "start");
    else if (prev.state === "recording" && next.state === "transcribing") fx("voice", "stop");
    else if (next.state === "recording" && next.cancelling !== prev.cancelling) fx("voice", "cancel");
    micPrev.current = next;
    setMicStatus(next);
  };
  const onTranscript = async (spoken: string) => {
    setVoiceHint("");
    setText(spoken);
    try {
      await sendBody(spoken);
      setText("");
    } catch {
      // sendOne already said what went wrong (once); the words stay in the box to send again.
    }
  };
  const onMicStream = (stream: MediaStream | null) => {
    stopMicMeter.current?.();
    stopMicMeter.current = stream ? meterStream("mic", stream) : undefined;
  };
  const lastYou = voiceOpen ? lastText(visible, (m) => m.role === "user" && !isMachineNote(chatTone(m))) : "";
  const lastReply = voiceOpen ? lastText(visible, (m) => m.role === "assistant" && chatTone(m) === "reply") : "";

  const hasHelpers = useMemo(() => people.some((p) => !p.isChief), [people]);
  // Files can be added while the chief is offline too: they wait in the outbox with the message.
  const canAttach = !authFailed;
  const draggingFiles = (e: React.DragEvent) => Array.from(e.dataTransfer?.types || []).includes("Files");

  return (
    <div
      className="chief-chat relative flex h-full flex-col bg-pane"
      style={{ ["--chat-fs" as string]: `${fontPx}px` }}
      onDragEnter={(e) => {
        if (!draggingFiles(e)) return;
        e.preventDefault();
        dragDepth.current += 1;
        setDropping(true);
      }}
      onDragOver={(e) => {
        if (!draggingFiles(e)) return;
        e.preventDefault();
        e.dataTransfer.dropEffect = canAttach ? "copy" : "none";
      }}
      onDragLeave={(e) => {
        if (!draggingFiles(e)) return;
        dragDepth.current = Math.max(0, dragDepth.current - 1);
        if (!dragDepth.current) setDropping(false);
      }}
      onDrop={(e) => {
        if (!draggingFiles(e)) return;
        e.preventDefault();
        dragDepth.current = 0;
        setDropping(false);
        if (canAttach) addFiles(e.dataTransfer.files);
      }}
    >
      {dropping ? (
        <div className="pointer-events-none absolute inset-2 z-50 grid place-items-center rounded-card border-2 border-dashed border-accent/60 bg-canvas/80 backdrop-blur-xs">
          <p className="flex items-center gap-2 text-headline text-fg">
            <PaperclipIcon size={20} className="text-accent-text" />
            {canAttach ? `Drop files for ${assistant}` : `${assistant} can't take files right now`}
          </p>
        </div>
      ) : null}
      <ChatHeader
        chief={chief}
        mood={mood}
        status={
          question && !approval
            ? { text: "Has a question for you", tone: "text-warn", announce: `${assistant} has a question for you: ${question.question}` }
            : backgroundTasks && mood === "online"
              ? { text: `Working in the background · ${backgroundTasks} task${backgroundTasks === 1 ? "" : "s"}`, tone: "text-fg-2" }
              : null
        }
        voiceLabel={voiceLabel}
        connected={connected}
        authFailed={authFailed}
        compact={compact}
        onPauseToggle={() => toggleSpeechPause()}
        onStop={() => {
          stopSpeech();
          setSpeechFailures([]);
        }}
        onOpenStatus={onOpenStatus}
        onOpenSettings={onOpenSettings}
        switcher={threadSwitcher}
        onVoiceMode={() => setVoiceOpen(true)}
        face={chiefFace}
      />
      <ChatAurora mood={mood} color={chief ? chiefColor(chief) : undefined} />
      {goal && connected && !authFailed ? (
        <GoalStatus key={JSON.stringify([goal.title,goal.status])} goal={goal} canReply={!question && !choice && !approval && !busy && !generating} />
      ) : null}
      {reportSetup ? (
        <ReportReplySheet
          key={reportKey}
          open={!!reporting}
          reply={reporting?.reply || ""}
          previous={reporting?.previous || ""}
          email={reportSetup.email}
          versions={reportSetup.versions}
          onClose={() => setReporting(null)}
        />
      ) : null}
      <Thread
        messages={threadMessages}
        loading={!loadedOnce && connected && !authFailed}
        onCancelQueued={cancelQueued}
        onRetryQueued={outbox.retryNow}
        earlier={messages.length ? earlier : undefined}
        onLoadEarlier={loadEarlier}
        onPinned={releaseEarlier}
        chief={chief}
        awaiting={awaiting}
        waitingApproval={!!approval}
        connected={connected}
        authFailed={authFailed}
        hasHelpers={hasHelpers}
        onSuggestion={(s) => setText(s)}
        notices={notices}
        activity={activity}
        draft={replyDraft}
        question={question}
        onAnswer={answerOpenQuestion}
        choice={choice}
        onChoose={chooseOffered}
        onQuickReply={sendBody}
        onReport={reportSetup ? reportReply : undefined}
        header={previous.length ? <PreviousConversations items={previous} chief={chief} phone={!!compact} /> : null}
      />
      <form onSubmit={onSubmit} className="shrink-0">
        {backgroundTasks ? (
          <div className="px-4">
            <BackgroundWork units={background} assistant={assistant} color={chief ? chiefColor(chief) : undefined} />
          </div>
        ) : null}
        <div className="px-4 pb-2 empty:hidden">
          <FollowupCards
            items={followups}
            people={people}
            chief={chief}
            disabled={!connected || !!authFailed || busy}
            onAsk={(item) => sendBody(followupAsk(item))}
          />
        </div>
        <div className="space-y-1.5 px-4 empty:hidden">
          {sendError ? (
            <p role="alert" className="text-callout text-danger">
              {sendError}
            </p>
          ) : null}
          {sendNotice ? (
            <p role="status" className="flex items-center gap-1.5 text-caption text-fg-3">
              <CheckIcon size={13} className="text-ok" />
              {sendNotice}
            </p>
          ) : null}
          {voiceHint ? <p className="text-callout text-accent-text">{voiceHint}</p> : null}
          {micStatus.state === "transcribing" ? <p className="shimmer-text text-callout font-medium">Transcribing…</p> : null}
          {speechFailures.length ? (
            <div role="alert" className="flex flex-wrap items-center gap-x-2 text-callout text-warn">
              {speechFailures.every(item => item.held) ? (
                <span>
                  {speechFailures.length} earlier {speechFailures.length === 1 ? "reply wasn't" : "replies weren't"} read aloud.
                </span>
              ) : speechFailures.every(item => item.missed || item.held) ? (
                <span>
                  Missed {speechFailures.length} {speechFailures.length === 1 ? "reply" : "replies"} while you were away.
                </span>
              ) : (
                <span>
                  Couldn't read {speechFailures.length} {speechFailures.length === 1 ? "reply" : "replies"} aloud. {speechFailureReason(speechFailures)}
                </span>
              )}
              <button type="button" className="press min-h-11 font-medium underline" onClick={retrySpeech}>
                {speechFailures.every(item => item.missed || item.held) ? "Play" : "Try again"}
              </button>
              <button
                type="button"
                aria-label="Dismiss"
                title="Dismiss"
                className="press ml-auto grid size-11 shrink-0 place-items-center rounded-full text-fg-3 hover:bg-fill-2 hover:text-fg"
                onClick={() => setSpeechFailures([])}
              >
                <XIcon size={15} />
              </button>
            </div>
          ) : null}
        </div>
        <ApprovalSheet
          approval={approval}
          minimized={approvalMin}
          resolving={resolving}
          error={approvalError}
          onMinimize={() => setApprovalMin(true)}
          onExpand={() => setApprovalMin(false)}
          onChoose={chooseApproval}
        />
        {afterQueue.length ? (
          <ul className="flex flex-col gap-1.5 px-4 pb-2" aria-label={`Waiting to send when ${assistantName()} finishes`}>
            {afterQueue.map((item) => (
              <li key={item.id} className="flex items-center gap-2 rounded-card border border-line-2 bg-card px-3 py-2">
                <span className="shrink-0 text-caption text-fg-3">After {assistantName()} finishes:</span>
                <span className="min-w-0 flex-1 truncate text-callout text-fg">{item.text}</span>
                {generating ? (
                  <button
                    type="button"
                    className="press min-h-11 shrink-0 rounded-full px-2.5 text-caption font-medium text-fg-2 hover:text-fg"
                    onClick={() => {
                      setAfterQueue((q) => q.filter((x) => x.id !== item.id));
                      void sendBody(item.text, []).catch((error) => afterFailed(item, error));
                    }}
                  >
                    Add now
                  </button>
                ) : null}
                <button
                  type="button"
                  aria-label={`Remove: ${item.text}`}
                  className="press grid size-11 shrink-0 place-items-center rounded-full text-fg-3 hover:text-fg"
                  onClick={() => setAfterQueue((q) => q.filter((x) => x.id !== item.id))}
                >
                  <XIcon size={15} />
                </button>
              </li>
            ))}
          </ul>
        ) : null}
        {modelOverride ? (
          <div className="flex items-center gap-2 px-4 pb-1.5 text-caption text-fg-3">
            <span className="min-w-0 flex-1 truncate">
              This chat uses <span className="font-medium text-fg-2">{modelOverride.model}</span>
            </span>
            <button
              type="button"
              disabled={resettingModel}
              onClick={async () => {
                setResettingModel(true);
                try {
                  const res = await resetChatModel();
                  if (!res.ok) showNotice(res.error || "Couldn't switch back. Try again.");
                } catch (error) {
                  showNotice(friendlyError(error, "Couldn't switch back. Try again."));
                } finally {
                  setResettingModel(false);
                }
              }}
              className="press min-h-11 shrink-0 rounded-full px-2.5 font-medium text-fg-2 hover:text-fg disabled:opacity-50"
            >
              {resettingModel ? "Switching back…" : "Back to your usual model"}
            </button>
          </div>
        ) : null}
        {missingModel && connected && !authFailed ? (
          <div
            role="region"
            aria-label="Model setup"
            className="mx-3 mb-2 flex flex-wrap items-center gap-x-3 gap-y-2 rounded-card border border-line-2 bg-card px-3.5 py-2.5"
          >
            <ZapIcon size={16} className="shrink-0 text-accent-text" />
            <p className="min-w-0 flex-1 text-callout text-fg-2">
              {assistant} needs a model before it can reply.
            </p>
            <button
              type="button"
              onClick={() => (onConnectModel ? onConnectModel() : openSettings("models"))}
              className={btn("primary", "md", "shrink-0")}
            >
              Connect a model
            </button>
          </div>
        ) : null}
        <DraftComposer
          draft={draft}
          pendingFiles={pendingFiles}
          onAddFiles={addFiles}
          onRemoveFile={removeFile}
          connected={connected && !authFailed}
          offline={!connected && !authFailed}
          busy={busy}
          micStatus={micStatus}
          onMicStatus={onMicStatus}
          onTranscript={onTranscript}
          onMicError={setVoiceHint}
          onMicStream={onMicStream}
          phone={!!compact}
          working={generating && connected && !authFailed}
          answering={!!question && connected && !authFailed}
          onStop={() => void stopWork()}
          stopping={stopping}
          onSendAfter={sendAfter}
        />
      </form>
      {voiceMounted ? <VoiceMode
        open={voiceOpen}
        onClose={() => setVoiceOpen(false)}
        chief={chief}
        mood={mood}
        asking={!!question && !approval}
        micStatus={micStatus}
        connected={connected && !authFailed}
        busy={busy}
        lastYou={lastYou}
        lastReply={lastReply}
        speakOn={speakOn}
        hint={voiceHint}
        onEnableSpeech={() => prefs.setSpeak(true)}
        onPauseToggle={() => toggleSpeechPause()}
        onStop={() => {
          stopSpeech();
          setSpeechFailures([]);
        }}
        onMicStatus={onMicStatus}
        onTranscript={onTranscript}
        onMicError={setVoiceHint}
        onMicStream={onMicStream}
      /> : null}
    </div>
  );
}

/** Plain text of the newest message matching `pick`, for voice mode's captions. */
function lastText(list: ChatMessage[], pick: (m: ChatMessage) => boolean) {
  for (let i = list.length - 1; i >= 0; i--) {
    if (!pick(list[i])) continue;
    const text = (list[i].content || "")
      .replace(/MEDIA:\s*.+?(?=\s+MEDIA:|$)/gi, "")
      .replace(/```[\s\S]*?```/g, " ")
      .replace(/[*_`#>]+/g, "")
      .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
      .replace(/\s+/g, " ")
      .trim();
    if (text) return text;
  }
  return "";
}

function newSendId() {
  try {
    if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") return crypto.randomUUID();
  } catch {
    /* insecure context */
  }
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

/** An all-day session keeps growing; the oldest rows go once the chat holds this many. */
export const MAX_KEPT_MESSAGES = 600;
/** Notices go with them: at most this many are kept. */
export const MAX_KEPT_NOTICES = 200;


/**
 * New rows after the ones we have; each user row that arrived replaces one "Sending…" bubble, and takes over its
 * row (`rowKey`), so it doesn't animate in a second time. The stored text can differ from what was typed (whitespace,
 * inlined file notes, attachment-only sends), so match loosely, oldest bubble first, rather than leave a bubble stuck
 * forever. `cap`: the rows kept (no limit while the owner reads rows Load earlier added).
 */
export function mergeMsgs(prev: ChatMessage[], incoming: ChatMessage[], cap = MAX_KEPT_MESSAGES) {
  const stable = prev.filter((m) => m.id < 1e12);
  let optimistic = prev.filter((m) => m.id >= 1e12);
  const seen = new Set(stable.map((m) => m.id));
  // Compaction copies are history the thread already shows (lib/replay-guard.ts).
  const extra = dropReplays(stable, incoming).filter((m) => !seen.has(m.id));
  const arrived = extra.map((row) => {
    if (row.role !== "user" || !optimistic.length) return row;
    const body = sameText(row.content || "");
    let at = optimistic.findIndex((o) => sameText(o.content || "") === body);
    if (at < 0 && body) at = optimistic.findIndex((o) => !!sameText(o.content || "") && body.includes(sameText(o.content || "")));
    if (at < 0 && row.attachments?.length) at = optimistic.findIndex((o) => !!o.attachments?.length && !sameText(o.content || ""));
    if (at < 0) return row;
    const bubble = optimistic[at];
    optimistic = optimistic.filter((_, i) => i !== at);
    return { ...row, rowKey: bubble.rowKey ?? `m-${bubble.id}` };
  });
  const merged = arrived.length ? [...stable, ...arrived] : stable;
  const kept = merged.length > cap ? merged.slice(merged.length - cap) : merged;
  return [...kept, ...optimistic];
}

/** Notices trimmed with the messages: once the chat is full, none from before the oldest row it keeps, and never more
 * than MAX_KEPT_NOTICES. */
export function trimNotices(notices: ChatNotice[], messages: ChatMessage[]): ChatNotice[] {
  const oldest = messages.length >= MAX_KEPT_MESSAGES ? messageTimeMs(messages.find((m) => m.id > 0 && m.id < 1e12)?.timestamp) : NaN;
  const kept = Number.isFinite(oldest) ? notices.filter((n) => n.at * 1000 >= oldest) : notices;
  return kept.length > MAX_KEPT_NOTICES ? kept.slice(kept.length - MAX_KEPT_NOTICES) : kept;
}

/** The message box, subscribed to the draft (the rest of the chat isn't). */
function DraftComposer({ draft, ...rest }: Omit<ComponentProps<typeof Composer>, "text" | "onText"> & { draft: DraftStore }) {
  const text = useDraft(draft);
  return <Composer text={text} onText={draft.set} {...rest} />;
}

/** Ambient aurora behind the top of the thread (§4.4): CSS only, brighter while the chief thinks or speaks. */
function ChatAurora({ mood, color }: { mood: ChiefMood; color?: string }) {
  return (
    <div aria-hidden className="chat-aurora" data-mood={mood} style={color ? ({ ["--chief" as string]: color } as CSSProperties) : undefined}>
      <span className="au-a" />
      <span className="au-b" />
    </div>
  );
}
