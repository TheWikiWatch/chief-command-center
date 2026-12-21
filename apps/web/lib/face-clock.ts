"use client";

import { useEffect, useRef } from "react";

import { inBackgroundNow, motionReducedNow, subscribeBackground } from "@/lib/motion";
import { readPointer } from "@/lib/pointer";

/**
 * One requestAnimationFrame loop for every face on screen (VISUAL-OVERHAUL §4.1).
 * Faces register an updater that writes transforms/attributes straight to the DOM,
 * so animation never causes a React render. The loop stops when nothing is visible,
 * the page is hidden, or motion is reduced. It runs at 30fps while everyone is idle, and at 60 while a face on screen
 * is busy (thinking, working, speaking) or the cursor is moving (eyes follow it): that motion is the one being watched,
 * and 30fps makes it read as jerky. Never more than about 60: a 144 Hz screen gains nothing here.
 * While the window is in the background it also stops unless a face on screen is busy, like the decorative
 * animations (lib/motion.ts): the desktop app keeps drawing a covered window, and an idle face's blink and the team's
 * slow orbit cost a frame (and a layout) 60 times a second there. It starts again when the window comes to the front.
 * Each frame runs every `measure` (layout reads) before any `update` (DOM writes), so faces
 * that need their screen position cost one layout per frame, not one per face.
 */
export type FaceUpdater = (t: number) => void;
export type FaceMeasurer = () => void;

type Entry = { update: FaceUpdater; measure?: FaceMeasurer; visible: boolean; busy?: () => boolean };

const entries = new Set<Entry>();
let raf = 0;
let origin = 0;
let last = 0;
let unwire: (() => void) | null = null;

function anyBusy() {
  for (const e of entries) if (e.visible && e.busy?.()) return true;
  return false;
}

/** The least time between two draws (ms), a little under the frame it aims for so a steady 60 Hz never skips one. */
const BUSY_MS = 12;
const IDLE_MS = 30;
const CURSOR_FRESH_S = 1;

function frameBudget() {
  const pointer = readPointer();
  return anyBusy() || (pointer && pointer.idle < CURSOR_FRESH_S) ? BUSY_MS : IDLE_MS;
}

/** The clock's current time (seconds), the same `t` the next frame gets: for drawing a pose outside the loop. */
export function clockTime(): number {
  if (typeof performance === "undefined") return 0;
  if (!origin) origin = performance.now();
  return (performance.now() - origin) / 1000;
}

function loop(now: number) {
  raf = 0;
  if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
  const bg = inBackgroundNow();
  if (bg && !anyBusy()) return;
  schedule();
  const since = now - last;
  if (since >= 0 && since < frameBudget()) return;
  last = now;
  const t = (now - origin) / 1000;
  for (const entry of entries) {
    if (!entry.visible || !entry.measure || (bg && !entry.busy?.())) continue;
    try {
      entry.measure();
    } catch {
      /* a face that fails to measure draws without its position */
    }
  }
  for (const entry of entries) {
    if (!entry.visible || (bg && !entry.busy?.())) continue;
    try {
      entry.update(t);
    } catch {
      /* a face that fails to draw should not stop the others */
    }
  }
}

function schedule() {
  if (raf || typeof window === "undefined" || typeof requestAnimationFrame !== "function") return;
  if (!entries.size || motionReducedNow()) return;
  if (![...entries].some((e) => e.visible)) return;
  if (inBackgroundNow() && !anyBusy()) return;
  raf = requestAnimationFrame(loop);
}

function wire() {
  if (unwire || typeof document === "undefined") return;
  if (!origin && typeof performance !== "undefined") origin = performance.now();
  const onVis = () => {
    if (document.visibilityState === "visible") schedule();
  };
  document.addEventListener("visibilitychange", onVis);
  // Back in front: start again (a face going busy in the background wakes it through kickFaceClock).
  const unsubBg = subscribeBackground(() => schedule());
  unwire = () => {
    document.removeEventListener("visibilitychange", onVis);
    unsubBg();
    unwire = null;
  };
}

/** Number of registered faces (tests, and the roster-churn leak check). */
export function faceCount() {
  return entries.size;
}

/** Draw every visible face once at time t (tests and reduced-motion static poses). */
export function drawFaces(t: number) {
  for (const entry of entries) entry.measure?.();
  for (const entry of entries) entry.update(t);
}

/**
 * Register a face. `update` runs every frame while `el` is on screen.
 * With reduced motion it runs once so the face shows a correct static pose.
 */
export function useFaceClock(el: React.RefObject<Element | null>, update: FaceUpdater, enabled = true, measure?: FaceMeasurer, busy?: () => boolean) {
  // The newest callbacks, read by the loop (one ref, so a re-render never re-registers the face).
  const latest = useRef({ update, measure, busy });
  latest.current = { update, measure, busy };
  const measures = !!measure;
  useEffect(() => {
    if (!enabled) return;
    wire();
    const entry: Entry = {
      update: (t) => latest.current.update(t),
      measure: measures ? () => latest.current.measure?.() : undefined,
      visible: true,
      busy: () => !!latest.current.busy?.(),
    };
    entries.add(entry);
    const node = el.current;
    let io: IntersectionObserver | undefined;
    if (node && typeof IntersectionObserver !== "undefined") {
      io = new IntersectionObserver((records) => {
        entry.visible = records.some((r) => r.isIntersecting);
        if (entry.visible) schedule();
      });
      io.observe(node);
    }
    entry.update(0);
    schedule();
    return () => {
      io?.disconnect();
      entries.delete(entry);
      if (!entries.size) {
        if (raf) {
          cancelAnimationFrame(raf);
          raf = 0;
        }
        unwire?.();
      }
    };
  }, [el, enabled, measures]);
}

/** Wake the loop after a state change (a face that was idle may need to animate again). */
export function kickFaceClock() {
  schedule();
}
