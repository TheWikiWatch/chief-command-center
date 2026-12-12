"use client";

import { useEffect, useRef, useState } from "react";

import { Thread } from "@/components/chat/thread";
import { ChevronRightIcon, ClockIcon } from "@/components/icons";
import { Sheet } from "@/components/ui/sheet";
import { fetchPreviousConversation } from "@/lib/bridge";
import { currentChatThread } from "@/lib/chat-thread";
import { friendlyError } from "@/lib/request";
import type { Person, PreviousConversation, Transcript } from "@/lib/types";

function when(epoch: number) {
  return epoch
    ? new Date(epoch * 1000).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })
    : "";
}

/**
 * A thread's earlier conversations (each fresh start keeps the one before as history): listed at the top of
 * the thread, and opened read-only in a sheet.
 */
export function PreviousConversations({ items, chief, phone }: { items: PreviousConversation[]; chief: Person | undefined; phone: boolean }) {
  const [open, setOpen] = useState<PreviousConversation | null>(null);
  const [page, setPage] = useState<Transcript | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [expanded, setExpanded] = useState(false);
  const reading = useRef<AbortController | null>(null);
  useEffect(() => () => reading.current?.abort(), []);
  if (!items.length) return null;
  const shown = expanded ? items : items.slice(0, 2);

  const load = async (item: PreviousConversation, previous?: Transcript) => {
    reading.current?.abort();
    const controller = new AbortController();
    reading.current = controller;
    const thread = currentChatThread();
    const stale = () => controller.signal.aborted || thread !== currentChatThread();
    setOpen(item);
    if (!previous) setPage(null);
    setLoading(true);
    setError("");
    try {
      const before = previous?.cursor;
      const durable = previous?.cursorDurableId ?? previous?.messages.find(m => m.id === before)?.durableId;
      const data = await fetchPreviousConversation(item.id, before, durable, previous?.conversationId, controller.signal);
      if (stale()) return;
      if ((data.thread && data.thread !== thread) || (data.sessionKey && data.sessionKey !== item.id)) {
        throw new Error("The conversation changed. Open it again.");
      }
      if (!previous || data.reset) {
        setPage(data);
        return;
      }
      if (previous.conversationId && previous.conversationId !== data.conversationId) {
        throw new Error("The conversation changed. Open it again.");
      }
      // A page of filtered tool output can be empty and still have a useful next cursor.
      // In particular, never request the same page repeatedly from an older bridge.
      const known = new Set(previous.messages.map(m => m.id));
      const knownUIDs = new Set(previous.messages.flatMap(m => m.uid ? [m.uid] : []));
      const earlier = data.messages.filter(m => before && m.id < before && !known.has(m.id) &&
        !m.replay && !(m.uid && knownUIDs.has(m.uid)));
      setPage({
        ...data, messages: [...earlier, ...previous.messages],
        more: !!(data.more && data.cursor && before && data.cursor < before),
      });
    } catch (e) {
      if (!stale()) setError(friendlyError(e, "That conversation couldn't be read."));
    } finally {
      if (!stale()) setLoading(false);
    }
  };
  const more = !!page?.more && !!page.cursor && page.cursor > 0;
  const loadEarlier = () => {
    if (open && page && more && !loading) void load(open, page);
  };

  return (
    <div className="mb-4 rounded-card border border-line bg-card/60 px-3 py-2">
      <p className="flex items-center gap-1.5 px-1 pb-1 text-caption font-medium text-fg-3">
        <ClockIcon size={13} />
        Earlier in this thread
      </p>
      <ul>
        {shown.map((item) => (
          <li key={item.id}>
            <button type="button" onClick={() => void load(item)} className="press flex min-h-10 w-full items-center gap-2 rounded-ctl px-1.5 text-left hover:bg-fill-1">
              <span className="min-w-0 flex-1">
                <span className="block truncate text-callout text-fg-2">{item.title || "Previous conversation"}</span>
                <span className="block text-caption text-fg-3">
                  {when(item.ended || item.started)} · {item.messages} {item.messages === 1 ? "message" : "messages"}
                </span>
              </span>
              <ChevronRightIcon size={15} className="shrink-0 text-fg-3" />
            </button>
          </li>
        ))}
      </ul>
      {items.length > 2 ? (
        <button type="button" onClick={() => setExpanded((v) => !v)} className="press min-h-8 px-1.5 text-caption text-fg-3 hover:text-fg-2">
          {expanded ? "Show fewer" : `Show all ${items.length}`}
        </button>
      ) : null}
      <Sheet open={!!open} onClose={() => { reading.current?.abort(); setOpen(null); }} title={open?.title || "Previous conversation"} subtitle={open ? `${when(open.ended || open.started)} · read only` : undefined} side={phone ? "bottom" : "right"} tall>
        <div className="flex min-h-0 flex-1 flex-col">
          {error ? <p role="alert" className="px-4 py-3 text-callout text-danger">{error}</p> : null}
          {!page && loading ? <p className="px-4 py-3 text-callout text-fg-3">Reading…</p> : null}
          {page && page.more === undefined && page.messages.length >= 400 ? (
            <p className="px-4 py-2 text-caption text-fg-3">This bridge can show only the latest 400 messages here.</p>
          ) : null}
          {page?.messages.length ? (
            <Thread messages={page.messages} chief={chief} awaiting={false} waitingApproval={false} connected onSuggestion={() => {}}
              earlier={page.more === undefined ? undefined : { more, loading, error: "" }} onLoadEarlier={loadEarlier} />
          ) : page && more ? (
            <button type="button" disabled={loading} onClick={loadEarlier} className="press min-h-11 px-4 text-callout text-fg">
              {loading ? "Loading…" : "Load earlier"}
            </button>
          ) : page ? <p className="px-4 py-3 text-callout text-fg-3">No messages to show.</p> : null}
        </div>
      </Sheet>
    </div>
  );
}
