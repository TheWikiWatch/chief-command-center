"use client";

import { useEffect, useRef, useState } from "react";

import { Thread } from "@/components/chat/thread";
import { ChevronRightIcon, ClockIcon, SearchIcon, XIcon } from "@/components/icons";
import { field } from "@/components/ui/field";
import { Sheet } from "@/components/ui/sheet";
import { fetchPreviousConversation } from "@/lib/bridge";
import { currentChatThread } from "@/lib/chat-thread";
import { matches } from "@/lib/palette-match";
import { friendlyError } from "@/lib/request";
import type { Person, PreviousConversation, Transcript } from "@/lib/types";

function when(epoch: number) {
  return epoch
    ? new Date(epoch * 1000).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })
    : "";
}

function excerpt(item: PreviousConversation) {
  return typeof item.preview === "string" && item.preview.trim() !== item.title?.trim() ? item.preview.trim() : "";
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
  const [query, setQuery] = useState("");
  const search = useRef<HTMLInputElement | null>(null);
  const reading = useRef<AbortController | null>(null);
  useEffect(() => () => reading.current?.abort(), []);
  if (!items.length) return null;
  const term = items.length > 2 ? query.trim() : "";
  const hasPreview = items.some((item) => excerpt(item));
  const label = hasPreview ? "Search titles and previews" : "Search titles";
  const shown = term ? items.filter((item) => matches({
    label: item.title || "Previous conversation",
    group: item.continuation === true ? "continued" : "",
    keywords: excerpt(item),
  }, term)) : expanded ? items : items.slice(0, 2);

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
      {items.length > 2 ? (
        <div className="relative mt-1 mb-2">
          <SearchIcon className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-fg-3" />
          <input
            ref={search}
            value={query}
            placeholder={label}
            aria-label={label}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Escape" && query) { event.stopPropagation(); setQuery(""); }
            }}
            className={field({ extra: "min-h-11 w-full pr-11 pl-9" })}
          />
          {query ? (
            <button type="button" aria-label="Clear history search" className="press absolute top-1/2 right-0 grid size-11 -translate-y-1/2 place-items-center rounded-full text-fg-2 hover:text-fg" onClick={() => { setQuery(""); search.current?.focus(); }}>
              <XIcon size={16} />
            </button>
          ) : null}
        </div>
      ) : null}
      {term ? (
        <p role="status" className="px-1 pb-1 text-caption text-fg-2">
          {shown.length ? `${shown.length} of ${items.length} conversations` : "No match in this thread. Try a shorter search."}
        </p>
      ) : null}
      <ul className="divide-y divide-line">
        {shown.map((item) => (
          <li key={item.id}>
            <button type="button" onClick={() => void load(item)} className="press flex min-h-11 w-full items-center gap-2 rounded-ctl px-1.5 py-2 text-left hover:bg-fill-1">
              <span className="min-w-0 flex-1">
                <span className="block truncate text-callout font-medium text-fg" dir="auto">{item.title || "Previous conversation"}</span>
                {excerpt(item) ? <span className="mt-0.5 line-clamp-2 text-callout text-fg-2 [overflow-wrap:anywhere]" dir="auto">{excerpt(item)}</span> : null}
                <span className="block text-caption text-fg-3">
                  {item.continuation === true ? <span className="mr-1.5 font-medium text-accent-text">Continued ·</span> : null}
                  {when(item.ended || item.started)} · {item.messages} {item.messages === 1 ? "message" : "messages"}
                </span>
              </span>
              <ChevronRightIcon size={15} className="shrink-0 text-fg-3" />
            </button>
          </li>
        ))}
      </ul>
      {items.length > 2 && !term ? (
        <button type="button" aria-expanded={expanded} onClick={() => setExpanded((v) => !v)} className="press min-h-11 px-1.5 text-callout font-medium text-accent-text hover:text-fg">
          {expanded ? "Show fewer" : `Show all ${items.length}`}
        </button>
      ) : null}
      <Sheet open={!!open} onClose={() => { reading.current?.abort(); setOpen(null); }} title={open?.title || "Previous conversation"} subtitle={open ? `${when(open.ended || open.started)} · read only` : undefined} side={phone ? "bottom" : "right"} tall>
        <div className="flex min-h-0 flex-1 flex-col">
          {open?.continuation === true ? <p className="border-b border-line px-4 py-2 text-caption text-fg-2">Part of a longer conversation that Hermes condensed.</p> : null}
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
