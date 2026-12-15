"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { MODELS_CHANGED_EVENT } from "@/lib/app-events";
import { setup, type SetupStatus } from "@/lib/setup-client";

const LATER_KEY = "chief-onboarding-later";

/**
 * Shown when the chief has no working model yet (a fresh install). An install that already works never
 * sees it. "Set up later" hides the full-screen dialog for this browser session while keeping `missingModel`
 * true so Chat shows a calm "Connect a model" guardrail bar until a model is ready. Once the wizard is open,
 * it stays open until `finish()` or `later()` so completing Step 1 doesn't unmount Steps 2–3 mid-flow.
 */
export function useNeedsOnboarding(connected: boolean): {
  needed: boolean;
  missingModel: boolean;
  later: () => void;
  reopen: () => void;
  finish: (s: SetupStatus) => void;
} {
  const [status, setStatus] = useState<SetupStatus | null>(null);
  const [deferred, setDeferred] = useState(() => {
    try {
      return sessionStorage.getItem(LATER_KEY) === "1";
    } catch {
      return false;
    }
  });
  const deferredRef = useRef(deferred);
  const [open, setOpen] = useState(false);
  const [refreshTick, setRefreshTick] = useState(0);

  useEffect(() => {
    const onChanged = () => setRefreshTick((n) => n + 1);
    window.addEventListener(MODELS_CHANGED_EVENT, onChanged);
    return () => window.removeEventListener(MODELS_CHANGED_EVENT, onChanged);
  }, []);

  useEffect(() => {
    if (!connected) return;
    const controller = new AbortController();
    setup
      .status(controller.signal)
      .then((s) => {
        setStatus(s);
        if (!s.ready && !deferredRef.current) setOpen(true);
      })
      .catch(() => undefined); // an older bridge without /setup: never block the app on it
    return () => controller.abort();
  }, [connected, refreshTick]);

  const later = useCallback(() => {
    try {
      sessionStorage.setItem(LATER_KEY, "1");
    } catch {
      /* private mode */
    }
    deferredRef.current = true;
    setDeferred(true);
    setOpen(false);
  }, []);

  const reopen = useCallback(() => {
    try {
      sessionStorage.removeItem(LATER_KEY);
    } catch {
      /* private mode */
    }
    deferredRef.current = false;
    setDeferred(false);
    setOpen(true);
  }, []);

  const finish = useCallback((s: SetupStatus) => {
    setStatus(s);
    setOpen(false);
    if (s.ready) {
      try {
        sessionStorage.removeItem(LATER_KEY);
      } catch {
        /* private mode */
      }
      deferredRef.current = false;
      setDeferred(false);
    }
  }, []);

  const missingModel = !!status && !status.ready;
  return {
    needed: open && !deferred,
    missingModel,
    later,
    reopen,
    finish,
  };
}
