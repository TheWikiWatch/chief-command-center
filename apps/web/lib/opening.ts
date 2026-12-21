"use client";

import { useSyncExternalStore } from "react";

/** The desktop app's window is open and Chief hasn't answered it yet (apps/desktop/src/boot.ts openEarly): not
 * connected, but not an outage either. The shell sets it; whatever words the connection reads it. */
let opening = false;
const readers = new Set<() => void>();

export function setOpening(next: boolean) {
  if (next === opening) return;
  opening = next;
  readers.forEach((read) => read());
}

export function useOpening(): boolean {
  return useSyncExternalStore(
    (changed) => {
      readers.add(changed);
      return () => readers.delete(changed);
    },
    () => opening,
    () => false,
  );
}
