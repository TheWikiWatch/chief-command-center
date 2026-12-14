"use client";

import { useSyncExternalStore } from "react";

import { useFxPrefs } from "@/lib/fx-prefs";

/** Motion tokens (VISUAL-OVERHAUL §3.1). CSS mirrors these as --dur-* and --ease-*. */
export const DUR = { press: 0.08, fast: 0.14, base: 0.22, medium: 0.32, sheet: 0.48 } as const;

export const EASE = {
  enter: [0.22, 1, 0.36, 1],
  exit: [0.3, 0, 0.8, 0.15],
  move: [0.65, 0, 0.35, 1],
  sheet: [0.32, 0.72, 0, 1],
} as const satisfies Record<string, [number, number, number, number]>;

export const SPRING = {
  snappy: { type: "spring", duration: 0.3, bounce: 0.15 },
  bouncy: { type: "spring", duration: 0.45, bounce: 0.3 },
  gentle: { type: "spring", duration: 0.6, bounce: 0 },
} as const;

const QUERY = "(prefers-reduced-motion: reduce)";

function subscribeOs(onChange: () => void) {
  if (typeof window.matchMedia !== "function") return () => undefined;
  const mq = window.matchMedia(QUERY);
  mq.addEventListener("change", onChange);
  return () => mq.removeEventListener("change", onChange);
}

function osReduced() {
  try {
    return typeof window.matchMedia === "function" && window.matchMedia(QUERY).matches;
  } catch {
    return false;
  }
}

/** True when motion should be reduced: the in-app setting wins, otherwise the OS setting. */
export function useReducedMotion(): boolean {
  const prefs = useFxPrefs();
  const os = useSyncExternalStore(subscribeOs, osReduced, () => false);
  if (prefs.motion === "full") return false;
  if (prefs.motion === "reduced") return true;
  return os;
}

// The window is in the background (another window has focus, or the page is hidden): what the document says when
// checked or when the first listener comes, then blur, focus and visibilitychange events. A window that opened behind
// another one (the updater starts the app from a background process, and Windows keeps it from taking focus) never
// sees a blur, so the start counts too.
let blurred = false;
const blurListeners = new Set<() => void>();

function computeBackground(): boolean {
  if (typeof document === "undefined") return false;
  if (document.visibilityState === "hidden") return true;
  return typeof document.hasFocus === "function" && !document.hasFocus();
}

function subscribeBlur(onChange: () => void) {
  if (!blurListeners.size && typeof window !== "undefined") {
    blurred = computeBackground();
    window.addEventListener("blur", onBlur);
    window.addEventListener("focus", onFocus);
    if (typeof document !== "undefined") document.addEventListener("visibilitychange", onVisibility);
  }
  blurListeners.add(onChange);
  return () => {
    blurListeners.delete(onChange);
    if (!blurListeners.size && typeof window !== "undefined") {
      window.removeEventListener("blur", onBlur);
      window.removeEventListener("focus", onFocus);
      if (typeof document !== "undefined") document.removeEventListener("visibilitychange", onVisibility);
    }
  };
}

function setBlurred(value: boolean) {
  if (blurred === value) return;
  blurred = value;
  for (const fn of blurListeners) fn();
}
const onBlur = () => setBlurred(true);
const onFocus = () => setBlurred(typeof document !== "undefined" && document.visibilityState === "hidden");
const onVisibility = () => {
  if (typeof document === "undefined") return;
  setBlurred(document.visibilityState === "hidden" ? true : typeof document.hasFocus === "function" && !document.hasFocus());
};

/** Non-hook: the window is in the background (or the page is hidden). */
export function inBackgroundNow(): boolean {
  return blurListeners.size ? blurred : computeBackground();
}

/** Calls `onChange` whenever the window goes to the background or comes back to the front; returns the unsubscribe. */
export const subscribeBackground = subscribeBlur;

/**
 * True while the decorative animations (the chat aurora, the starfield, the shimmer) should hold still: motion is
 * reduced, or the window is in the background. Chief keeps drawing while its window is covered (the desktop app turns
 * Chromium's occlusion parking off), so this keeps that cheap; functional motion (faces, progress) is unaffected.
 */
export function useDecorPaused(): boolean {
  const reduced = useReducedMotion();
  const background = useSyncExternalStore(subscribeBlur, inBackgroundNow, () => false);
  return reduced || background;
}

/** Non-hook check for animation loops that run outside React. */
export function motionReducedNow(): boolean {
  if (typeof document === "undefined") return false;
  const pref = document.documentElement.dataset.motion;
  if (pref === "full") return false;
  if (pref === "reduced") return true;
  return osReduced();
}
