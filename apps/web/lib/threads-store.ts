"use client";

import { useSyncExternalStore } from "react";

import { liveInterval, liveWakeEvery } from "@/lib/live";
import { poll } from "@/lib/poll";
import { share } from "@/lib/share";
import { threadsApi, type ChatThread } from "@/lib/threads-client";

/**
 * The chat's threads, read once for everything that shows them (the switcher, Home, the "needs you" badge), so the
 * page asks for the list once per change however many places use it.
 */
export type ThreadsState = {
  threads: ChatThread[];
  /** "loading" until the first answer; "failed" when the latest one didn't come, so nobody calls old news current. */
  status: "loading" | "ready" | "failed";
};

const EMPTY: ThreadsState = { threads: [], status: "loading" };
let state = EMPTY;
let stop: (() => void) | null = null;
const listeners = new Set<() => void>();

function set(next: ThreadsState) {
  const shared = share(state, next);
  if (shared === state) return;
  state = shared;
  for (const fn of listeners) fn();
}

export async function reloadThreads(): Promise<void> {
  try {
    const r = await threadsApi.list();
    set(r.ok ? { threads: r.threads, status: "ready" } : { ...state, status: "failed" });
  } catch {
    set({ ...state, status: "failed" }); // the next poll tries again
  }
}

function subscribe(fn: () => void) {
  listeners.add(fn);
  stop ??= poll(reloadThreads, () => liveInterval(6000, 30_000), { wake: liveWakeEvery(1000) });
  return () => {
    listeners.delete(fn);
    if (listeners.size) return;
    stop?.();
    stop = null;
    state = EMPTY;
  };
}

export const useThreads = (): ThreadsState => useSyncExternalStore(subscribe, () => state, () => EMPTY);
