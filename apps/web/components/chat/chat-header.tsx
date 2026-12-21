"use client";

import { AnimatePresence, motion } from "motion/react";
import dynamic from "next/dynamic";
import { useEffect, useRef, useState, type ReactNode } from "react";

import { BotFace, FaceRing } from "@/components/bot-face";
import { HeaderStatus, useLinkLabel } from "@/components/connection-status";
import { DeepseekChip } from "@/components/deepseek-chip";
import { AudioLinesIcon, EllipsisIcon, PauseIcon, PlayIcon, SettingsIcon, SquareIcon, WifiIcon } from "@/components/icons";
import type { MenuEntry } from "@/components/ui/action-menu";
import { Tip } from "@/components/ui/popovers";
import { chiefColor } from "@/lib/bot-identity";
import { splitTitle } from "@/lib/names";
import { EASE } from "@/lib/motion";
import { shortcutText } from "@/lib/shortcuts";
import type { Person } from "@/lib/types";
import { useAssistantName } from "@/lib/identity";
import { useOpening } from "@/lib/opening";

// The phone header's menu (Base UI) loads with the phone header, not with the first screen.
// The header's row must end before its padding: in the desktop app that padding is where Windows draws minimize,
// maximize and close (globals.css --wco), and in a narrow chat column the row didn't fit and slid under them. So it
// folds, a step at a time, until it fits: 1 voice, status and settings (and Pause/Stop's words) go into "More", 2 the
// face goes, 3 the thread chip keeps only its arrow. It unfolds a step once the header is wider than that step needed
// (plus a margin, so it doesn't flicker at the edge).
export const MAX_FOLD = 3;
const UNFOLD_MARGIN_PX = 16;

/** How much the row overflows the header's content box, in CSS pixels (0 when it fits). */
export function rowOverflow(el: HTMLElement): number {
  const box = el.getBoundingClientRect();
  const limit = box.right - parseFloat(getComputedStyle(el).paddingRight || "0");
  let right = box.left;
  // Every element in the row, not just its parts: a group can shrink to nothing while its buttons stick out of it,
  // and a tooltip wrapper has no box of its own.
  for (const child of Array.from(el.querySelectorAll("*"))) {
    const r = child.getBoundingClientRect();
    if (r.width > 0 && r.height > 0) right = Math.max(right, r.right);
  }
  return Math.max(0, right - limit);
}

/** The fold step (0 to MAX_FOLD) that keeps the header's row inside it, measured as it or anything in it resizes. */
function useHeaderFold(ref: React.RefObject<HTMLElement | null>) {
  const [fold, setFold] = useState(0);
  const state = useRef<{ fold: number; need: number[] }>({ fold: 0, need: [] });
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return undefined;
    let frame = 0;
    const measure = () => {
      const now = state.current;
      const over = rowOverflow(el);
      if (over > 0.5 && now.fold < MAX_FOLD) {
        // The width this step needed to fit: unfold only past it.
        now.need[now.fold] = el.clientWidth + over;
        now.fold += 1;
        setFold(now.fold);
        // A step may change nothing this header shows (the phone layout already has "More"): look again once React
        // has drawn it (two frames: the first can come before the new step is on screen).
        cancelAnimationFrame(frame);
        frame = requestAnimationFrame(() => (frame = requestAnimationFrame(measure)));
      } else if (now.fold > 0 && el.clientWidth >= (now.need[now.fold - 1] || Infinity) + UNFOLD_MARGIN_PX) {
        now.fold -= 1;
        setFold(now.fold);
      }
    };
    // The header and each part of it: a part growing (a longer status, Pause and Stop appearing) can overflow it too.
    const sizes = new ResizeObserver(measure);
    const watch = () => {
      sizes.disconnect();
      sizes.observe(el);
      for (const child of Array.from(el.children)) sizes.observe(child);
    };
    const parts = new MutationObserver(watch);
    parts.observe(el, { childList: true });
    watch();
    return () => {
      cancelAnimationFrame(frame);
      parts.disconnect();
      sizes.disconnect();
    };
  }, [ref]);
  return fold;
}

const ActionMenu = dynamic(() => import("@/components/ui/action-menu").then((m) => m.ActionMenu), { ssr: false });

export type ChiefMood = "online" | "thinking" | "preparing" | "speaking" | "paused" | "listening" | "approval" | "offline";

function useSince(active: boolean) {
  const [since, setSince] = useState<number | null>(null);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) {
      setSince(null);
      return;
    }
    setSince(Date.now());
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, [active]);
  return since === null ? 0 : Math.max(0, Math.floor((now - since) / 1000));
}

/** Chat header (VISUAL-OVERHAUL §5 #3): presence, name, live state line, speech controls, status and settings. */
export function ChatHeader({
  chief,
  mood,
  voiceLabel,
  connected,
  authFailed,
  compact,
  onPauseToggle,
  onStop,
  onOpenStatus,
  onOpenSettings,
  onVoiceMode,
  face,
  status,
  switcher,
}: {
  chief: Person | undefined;
  mood: ChiefMood;
  voiceLabel: string;
  connected: boolean;
  authFailed?: boolean;
  compact?: boolean;
  onPauseToggle: () => void;
  onStop: () => void;
  onOpenStatus?: () => void;
  onOpenSettings?: () => void;
  /** Opens full-screen voice mode (hidden while the chief is speaking, where Pause and Stop take the room). */
  onVoiceMode?: () => void;
  /** The chief's presence renders here when provided (Phase 3); falls back to the plain face. */
  face?: ReactNode;
  /** A status line that wins over the mood's own (e.g. "Has a question for you"); `announce` is what screen readers
   * hear instead (the question itself). */
  status?: { text: string; tone: string; announce?: string } | null;
  /** The thread switcher, between the name and the header's buttons. */
  switcher?: ReactNode;
}) {
  const thinkingFor = useSince(mood === "thinking");
  const headerRef = useRef<HTMLElement>(null);
  const fold = useHeaderFold(headerRef);
  const tight = fold > 0;
  const fallbackName = useAssistantName();
  const name = splitTitle(chief?.name).name || fallbackName;
  const speakingish = mood === "speaking" || mood === "paused";
  // On the phone the connection dot stays small; what it would say shows on the status line instead.
  const link = useLinkLabel({ connected, authFailed });
  const opening = useOpening();
  const linkLine = compact && link.label && (mood === "online" || mood === "offline") ? { text: link.label, tone: link.text } : null;
  // The phone's status line leads with a small presence dot, the colour of the connection dot elsewhere.
  const presence =
    compact && !status && (mood === "online" || mood === "offline")
      ? mood === "online" && link.state === "ok"
        ? "bg-ok shadow-[0_0_6px_rgb(var(--c-ok)/0.55)]"
        : link.state === "degraded" || opening
          ? "bg-warn"
          : "bg-danger"
      : "";

  const line: { text: string; tone: string; timer?: string } = status ?? linkLine ??
    (mood === "approval"
      ? { text: "Needs your approval", tone: "text-warn" }
      : mood === "listening"
        ? { text: "Listening…", tone: "text-accent-text" }
        : mood === "paused"
          ? { text: "Paused", tone: "text-fg-2" }
          : mood === "preparing"
            ? { text: "Getting voice…", tone: "shimmer-text" }
          : mood === "speaking"
            ? { text: "Speaking…", tone: "text-accent-text" }
            : mood === "thinking"
              ? { text: "Thinking…", tone: "text-fg-2", timer: thinkingFor >= 5 ? `${Math.floor(thinkingFor / 60)}:${String(thinkingFor % 60).padStart(2, "0")}` : "" }
              : mood === "offline"
                ? { text: opening ? "Starting…" : "Offline", tone: "text-fg-3" }
                : { text: voiceLabel || "Online", tone: "text-fg-3" });

  return (
    <header ref={headerRef} data-fold={fold} className="chat-header app-drag titlebar-clear relative z-20 flex items-center gap-2 border-b border-line px-3 py-2">
      <div className="chat-header-face shrink-0 pl-2 pr-1">
        {face ??
          (chief ? (
            <div className={mood === "thinking" || speakingish ? "await-pulse" : undefined}>
              <FaceRing ring={mood === "thinking" || speakingish ? "working" : chief.ring} color={chiefColor(chief)}>
                <BotFace
                  name={chief.name}
                  profileId={chief.id}
                  shape={chief.shape}
                  color={chief.color}
                  avatarUrl={chief.avatarUrl}
                  ring={mood === "thinking" || speakingish ? "working" : chief.ring}
                  size={38}
                />
              </FaceRing>
            </div>
          ) : null)}
      </div>
      <div className="@container/name min-w-13 flex-1 sm:basis-auto">
        {/* The row clips rather than spill: the peak chip shrinks to "2×" in a narrow header (deepseek-chip.tsx). */}
        <div className="-my-0.5 flex min-w-0 items-center gap-2 overflow-hidden py-0.5">
          <h1 className="min-w-11 truncate text-headline text-fg">{name}</h1>
          {/* DeepSeek's peak/off-peak pricing only matters when the chief runs on DeepSeek. */}
          {chief?.provider === "deepseek" ? <DeepseekChip /> : null}
        </div>
        {/* Screen readers hear the line from one region that stays put: each animated line below is a new element,
            and a live region that appears with its text is not announced. A new question is said in full. */}
        <p role="status" className="sr-only">
          {status?.announce ?? line.text}
        </p>
        <AnimatePresence mode="wait" initial={false}>
          <motion.p
            key={line.text.replace(/\d/g, "")}
            className={`flex items-center gap-1.5 truncate text-caption ${line.tone}`}
            initial={{ opacity: 0, y: 4 }}
            animate={{ opacity: 1, y: 0, transition: { duration: 0.18, ease: EASE.enter } }}
            exit={{ opacity: 0, y: -4, transition: { duration: 0.1 } }}
            aria-hidden="true"
          >
            {mood === "speaking" ? <SpeakingBars /> : null}
            {presence ? <span aria-hidden className={`h-2 w-2 shrink-0 rounded-full ${presence}`} /> : null}
            <span className="truncate">{line.text}</span>
            {line.timer ? (
              <span aria-hidden className="shrink-0 tabular-nums">
                {line.timer}
              </span>
            ) : null}
          </motion.p>
        </AnimatePresence>
      </div>
      {switcher ? <div className="chat-header-switcher flex min-w-19 shrink items-center">{switcher}</div> : null}
      <AnimatePresence initial={false}>
        {speakingish || mood === "preparing" ? (
          <motion.div
            key="speech"
            className="flex shrink-0 items-center gap-1"
            initial={{ opacity: 0, scale: 0.9 }}
            animate={{ opacity: 1, scale: 1 }}
            exit={{ opacity: 0, scale: 0.9, transition: { duration: 0.12 } }}
          >
            {mood !== "preparing" ? (
            <button
              type="button"
              className="speak-pause-btn press flex h-10 min-w-10 items-center justify-center gap-1.5 rounded-full border border-line-2 bg-fill-1 px-2.5 text-callout text-fg-2 hover:text-fg"
              aria-label={mood === "paused" ? "Resume speaking" : "Pause speaking"}
              aria-pressed={mood === "paused"}
              onClick={onPauseToggle}
            >
              {mood === "paused" ? <PlayIcon size={15} /> : <PauseIcon size={15} />}
              {compact || tight ? null : <span>{mood === "paused" ? "Resume" : "Pause"}</span>}
            </button>
            ) : null}
            <button
              type="button"
              className="speak-stop-btn press flex h-10 min-w-10 items-center justify-center gap-1.5 rounded-full border px-2.5 text-callout"
              aria-label="Stop speaking"
              onClick={onStop}
            >
              <SquareIcon size={13} />
              {compact || tight ? null : <span>Stop</span>}
            </button>
          </motion.div>
        ) : null}
      </AnimatePresence>
      {compact || tight ? (
        // The phone (or a narrow chat column): presence, name, state and one overflow.
        <ActionMenu
          trigger={
            <button type="button" aria-label="More" className="press grid size-11 shrink-0 place-items-center rounded-full text-fg-2 hover:bg-fill-2 hover:text-fg">
              <EllipsisIcon size={20} />
            </button>
          }
          items={
            [
              onVoiceMode && !speakingish ? { id: "voice", label: "Voice mode", icon: <AudioLinesIcon size={17} />, onSelect: onVoiceMode } : null,
              onOpenStatus ? { id: "status", label: "Connection status", icon: <WifiIcon size={17} />, onSelect: onOpenStatus } : null,
              onOpenSettings ? { id: "settings", label: "Settings", icon: <SettingsIcon size={17} />, onSelect: onOpenSettings } : null,
            ].filter(Boolean) as MenuEntry[]
          }
        />
      ) : (
        <>
          {onVoiceMode && !speakingish ? (
            <Tip label="Voice mode" shortcut={shortcutText("voice")}>
              <button
                type="button"
                aria-label="Voice mode"
                className="press grid size-10 shrink-0 place-items-center rounded-full text-fg-2 hover:bg-fill-2 hover:text-fg"
                onClick={onVoiceMode}
              >
                <AudioLinesIcon size={19} />
              </button>
            </Tip>
          ) : null}
          {/* Full screen isn't a header button: F11, Settings → This app and the command palette have it, and the
              header must leave room for the window's own buttons in the desktop app. */}
          <HeaderStatus connected={connected} authFailed={authFailed} onOpenStatus={onOpenStatus} onOpenSettings={onOpenSettings} />
        </>
      )}
    </header>
  );
}

function SpeakingBars() {
  return (
    <span className="flex h-3 items-end gap-[2px]" aria-hidden="true">
      {[0, 1, 2, 3].map((i) => (
        <span key={i} className="speak-bar w-[2px] rounded-full bg-current" style={{ animationDelay: `${i * 0.12}s` }} />
      ))}
    </span>
  );
}
