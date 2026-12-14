"use client";

import { MotionConfig } from "motion/react";
import { useEffect, type ReactNode } from "react";

import { useAppLook } from "@/lib/app-look";
import { fx, unlockFx } from "@/lib/fx";
import { UI_SCALE, useFxPrefs } from "@/lib/fx-prefs";
import { useDecorPaused, useReducedMotion } from "@/lib/motion";
import { useWindowControlsGap } from "@/lib/window-controls";

/** Applies the app's look and the motion, ambient and interface-size preferences to the whole document. */
export function FxRoot({ children }: { children: ReactNode }) {
  const prefs = useFxPrefs();
  // The app's look (accent, light or dark), the same on every window: kept current from the bridge.
  useAppLook();
  // The desktop app's window buttons: headers in the top-right corner keep clear of them (lib/window-controls.ts).
  useWindowControlsGap();
  const reduced = useReducedMotion();
  const decorPaused = useDecorPaused();

  useEffect(() => {
    const root = document.documentElement;
    if (prefs.motion === "system") delete root.dataset.motion;
    else root.dataset.motion = prefs.motion;
    root.dataset.ambient = prefs.ambient;
    root.style.setProperty("--ui-scale", String(UI_SCALE[prefs.uiScale]));
  }, [prefs.motion, prefs.ambient, prefs.uiScale]);

  // The decorative animations hold still while motion is reduced or the window is in the background (globals.css).
  useEffect(() => {
    const root = document.documentElement;
    if (decorPaused) root.dataset.decor = "paused";
    else delete root.dataset.decor;
    return () => {
      delete root.dataset.decor;
    };
  }, [decorPaused]);

  // Audio may only start after a gesture; taps get their (default off) tick and haptic.
  useEffect(() => {
    const onDown = (e: PointerEvent) => {
      unlockFx();
      if ((e.target as Element | null)?.closest?.("button, a[href], [role='tab'], [role='menuitem']")) fx("tap");
    };
    const onKey = () => unlockFx();
    document.addEventListener("pointerdown", onDown, { passive: true });
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, []);

  return <MotionConfig reducedMotion={reduced ? "always" : "never"}>{children}</MotionConfig>;
}
