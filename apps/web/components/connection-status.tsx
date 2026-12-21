"use client";

import { AnimatePresence, motion } from "motion/react";
import { useEffect, useState, useSyncExternalStore } from "react";

import { DeepseekSchedule } from "@/components/deepseek-chip";
import { SettingsIcon } from "@/components/icons";
import { ResourceStatus } from "@/components/resource-status";
import { Tip } from "@/components/ui/popovers";
import { Sheet } from "@/components/ui/sheet";
import { fetchHealth, type HermesCompat } from "@/lib/bridge";
import { summarizeHealth, useHealthEntries } from "@/lib/health-store";
import { rateLink, useLinkQuality } from "@/lib/link-quality";
import { START_PARTS, startSeconds, useStartTiming, type StartPart } from "@/lib/startup-timing";
import { SPRING } from "@/lib/motion";
import { shortcutText } from "@/lib/shortcuts";
import { useSpeechLog, type SpeechLogEntry } from "@/lib/speech-log";
import { useAssistantName } from "@/lib/identity";
import { useOpening } from "@/lib/opening";

export type LinkState = { connected: boolean; authFailed?: boolean };

/** Whether the browser says this device has no network at all (then the PC isn't the problem). */
function useOffline() {
  return useSyncExternalStore(
    (changed) => {
      window.addEventListener("online", changed);
      window.addEventListener("offline", changed);
      return () => {
        window.removeEventListener("online", changed);
        window.removeEventListener("offline", changed);
      };
    },
    () => navigator.onLine === false,
    () => false,
  );
}

function useNow(stepMs = 1000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), stepMs);
    return () => window.clearInterval(t);
  }, [stepMs]);
  return now;
}

const STARTED = typeof window === "undefined" ? 0 : Date.now();

/** What the connection dot says: its state, the words for it (empty when healthy) and their color. */
export function useLinkLabel({ connected, authFailed }: LinkState) {
  const entries = useHealthEntries();
  const now = useNow();
  const opening = useOpening() && !connected;
  const verdict = summarizeHealth(entries, now, STARTED);
  const state = authFailed ? "auth" : !connected ? "down" : verdict.state;
  const label =
    state === "auth"
      ? "Can't sign in"
      : state === "down"
        ? opening
          ? "Starting…"
          : "Reconnecting…"
        : state === "degraded" && verdict.worst
          ? `${verdict.worst.label} ${verdict.worst.error && (verdict.worst.failures ?? 2) >= 2 ? "not loading" : `${Math.floor(verdict.ageMs / 1000)}s behind`}`
          : "";
  const text = state === "degraded" ? "text-warn" : opening ? "text-fg-2" : "text-danger";
  return { state, label, text };
}

/**
 * Header status: one honest dot. Degraded states say what is wrong in words, never color alone.
 * `quiet` leaves the words to the header's own status line (the phone's chat header has no room).
 */
export function ConnectionDot({ connected, authFailed, onOpen, quiet = false }: LinkState & { onOpen?: () => void; quiet?: boolean }) {
  const { state, label, text } = useLinkLabel({ connected, authFailed });
  const opening = useOpening();
  const color = state === "ok" ? "bg-ok" : state === "degraded" || (state === "down" && opening) ? "bg-warn" : "bg-danger";
  return (
    <Tip label={label ? `${label} · show status` : "Connection status"}>
      <button
        type="button"
        onClick={onOpen}
        className="press flex h-11 min-w-11 shrink items-center justify-center gap-2 rounded-full px-2"
        aria-label={label ? `Connection: ${label}. Show status` : "Connection healthy. Show status"}
      >
        <span className="relative flex h-2.5 w-2.5 shrink-0">
          {state !== "ok" ? <span className={`absolute inset-0 animate-ping rounded-full opacity-60 motion-reduce:animate-none ${color}`} /> : null}
          <span className={`relative h-2.5 w-2.5 rounded-full ${color} ${state === "ok" ? "shadow-[0_0_8px_rgb(var(--c-ok)/0.6)]" : ""}`} />
        </span>
        <AnimatePresence initial={false}>
          {label && !quiet ? (
            <motion.span
              key={label}
              className={`min-w-0 truncate text-caption font-medium ${text}`}
              initial={{ opacity: 0, x: -4 }}
              animate={{ opacity: 1, x: 0, transition: SPRING.snappy }}
              exit={{ opacity: 0, transition: { duration: 0.12 } }}
            >
              {label}
            </motion.span>
          ) : null}
        </AnimatePresence>
      </button>
    </Tip>
  );
}

export function StatusSheet({ open, onClose, connected, authFailed, phone, deepseek = false }: LinkState & { open: boolean; onClose: () => void; phone: boolean; deepseek?: boolean }) {
  const entries = useHealthEntries();
  const assistant = useAssistantName();
  const offline = useOffline();
  return (
    <Sheet open={open} onClose={onClose} title="Status" subtitle="What this window can reach right now" side={phone ? "bottom" : "right"}>
      <div className="space-y-5 px-4 pb-6">
        <section className="rounded-card border border-line bg-card p-4">
          <div className="flex items-center gap-3">
            <span className={`h-2.5 w-2.5 rounded-full ${authFailed ? "bg-danger" : connected ? "bg-ok" : "bg-danger"}`} />
            <div className="min-w-0 flex-1">
              <p className="text-body font-medium text-fg">{assistant} on the PC</p>
              <p className="text-callout text-fg-3">
                {authFailed
                  ? `This window can't sign in to ${assistant}. Restarting the app on the PC usually fixes it.`
                  : connected
                    ? "Connected and answering."
                    : offline
                      ? "This device is offline. It reconnects when the network is back."
                      : `${assistant} isn't answering. This reconnects on its own once it's back.`}
              </p>
            </div>
          </div>
          <LinkLine />
          <StartLine />
        </section>
        <section>
          <h3 className="mb-2 px-1 text-callout font-medium text-fg-2">Live data</h3>
          <ul className="divide-y divide-line overflow-hidden rounded-card border border-line bg-card">
            {entries.length === 0 ? <li className="px-4 py-3 text-callout text-fg-3">Waiting for the first update…</li> : null}
            {entries.map((entry) => (
              <li key={entry.label} className="px-4 py-3 text-callout">
                <ResourceStatus
                  label={entry.label}
                  health={{ updatedAt: entry.updatedAt, error: entry.error, pendingSince: entry.pendingSince, failures: entry.failures }}
                  staleAfter={entry.staleAfter}
                />
                {entry.error ? <p className="mt-0.5 truncate text-caption text-fg-3">{entry.error}</p> : null}
              </li>
            ))}
          </ul>
        </section>
        <HermesFeatures open={open} />
        <VoiceLog />
        {deepseek ? (
        <section>
          <h3 className="mb-2 px-1 text-callout font-medium text-fg-2">DeepSeek pricing</h3>
          <div className="rounded-card border border-line bg-card px-4 py-3">
            <DeepseekSchedule />
          </div>
        </section>
        ) : null}
      </div>
    </Sheet>
  );
}

/** "Opened in 3.1 s: app 1.2 s · team 1.6 s · chat 3.1 s": this start, part by part (lib/startup-timing.ts). */
function StartLine() {
  const { marks } = useStartTiming();
  const done = START_PARTS.filter((p) => marks[p] !== undefined);
  if (!marks.app) return null;
  const total = Math.max(...done.map((p) => marks[p] ?? 0));
  const name: Record<StartPart, string> = { app: "app", team: "team", chat: "chat", today: "tasks" };
  return (
    <p className="mt-1.5 text-callout">
      <span className="text-fg-2">This start: </span>
      <span className={`font-mono tabular-nums ${total > 8000 ? "text-warn" : "text-fg-2"}`}>{startSeconds(total)}</span>
      <span className="text-caption text-fg-3"> ({done.map((p) => `${name[p]} ${startSeconds(marks[p] ?? 0)}`).join(" · ")})</span>
    </p>
  );
}

/**
 * "Link to the PC: 850 ms, slow": the round trip of the app's own health checks. On a phone that is the Tailscale
 * path, so a slow (relayed) link shows here as the cause, rather than as the chief misbehaving.
 */
function LinkLine() {
  const { ms } = useLinkQuality();
  const local = typeof window !== "undefined" && /^(localhost|127\.0\.0\.1|\[::1\])$/.test(window.location.hostname);
  if (ms === null) return null;
  const rating = rateLink(ms);
  const tone = rating === "fast" ? "text-ok" : rating === "ok" ? "text-fg-2" : "text-warn";
  const word = rating === "fast" ? "fast" : rating === "ok" ? "fine" : "slow";
  return (
    <div className="mt-3 border-t border-line pt-3">
      <p className="text-callout">
        <span className="text-fg-2">{local ? "Link (on this PC)" : "Link to the PC"}: </span>
        <span className={`font-mono tabular-nums ${tone}`}>{ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`}</span>
        <span className={tone}>, {word}</span>
      </p>
      {rating === "slow" && !local ? (
        <p className="mt-0.5 text-caption text-fg-3">
          Every tap waits this long. Usually Tailscale is relaying instead of connecting directly: in the Tailscale app, tap the PC and check for &quot;Relay&quot;.
        </p>
      ) : null}
    </div>
  );
}

/** Hermes features the bridge can't reach in this Hermes (an upstream change): said plainly, never silently off. */
export function hermesSummary(compat: HermesCompat | undefined): { tone: "ok" | "warn" | "muted"; text: string } {
  if (!compat || compat.pending) return { tone: "muted", text: "Checking the parts of Hermes the app uses…" };
  const off = Object.entries(compat.features || {}).filter(([, ok]) => !ok).map(([name]) => name);
  if (!off.length) return { tone: "ok", text: `Everything the app uses is there (${Object.keys(compat.features || {}).length} features).` };
  return { tone: "warn", text: `Not working with this Hermes: ${off.join(", ")}. An app update fixes this; Settings → About → Create diagnostics has the details.` };
}

function HermesFeatures({ open }: { open: boolean }) {
  const [compat, setCompat] = useState<HermesCompat | undefined>(undefined);
  const [failed, setFailed] = useState(false);
  // Read each time the sheet opens, so it never shows an answer from before a restart.
  useEffect(() => {
    if (!open) return;
    const ac = new AbortController();
    fetchHealth(ac.signal)
      .then((h) => {
        setCompat(h.hermes);
        setFailed(false);
      })
      .catch(() => !ac.signal.aborted && setFailed(true));
    return () => ac.abort();
  }, [open]);
  const summary = failed && !compat ? { tone: "muted" as const, text: "Couldn't check right now. It's read again the next time this opens." } : hermesSummary(compat);
  return (
    <section>
      <h3 className="mb-2 px-1 text-callout font-medium text-fg-2">Hermes</h3>
      <p className={`rounded-card border border-line bg-card px-4 py-3 text-callout ${summary.tone === "ok" ? "text-fg-2" : summary.tone === "warn" ? "text-warn" : "text-fg-3"}`}>{summary.text}</p>
    </section>
  );
}

const OUTCOME: Record<SpeechLogEntry["outcome"], { label: string; tone: string }> = {
  played: { label: "Played", tone: "text-ok" },
  failed: { label: "Failed", tone: "text-danger" },
  stalled: { label: "Stalled", tone: "text-danger" },
  missed: { label: "Missed", tone: "text-warn" },
  cancelled: { label: "Stopped", tone: "text-fg-3" },
  skipped: { label: "Not replayed", tone: "text-fg-3" },
};

const seconds = (ms: number) => `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)}s`;

/** The last speech attempts: if a reply is ever silent again, this says why (PLAN-2026-09-23 §1). */
function VoiceLog() {
  const log = useSpeechLog();
  return (
    <section>
      <h3 className="mb-2 px-1 text-callout font-medium text-fg-2">Voice</h3>
      <ul className="divide-y divide-line overflow-hidden rounded-card border border-line bg-card">
        {log.length === 0 ? <li className="px-4 py-3 text-callout text-fg-3">No replies spoken on this device yet.</li> : null}
        {log.slice(0, 8).map((entry) => {
          const o = OUTCOME[entry.outcome];
          const detail = entry.outcome === "skipped" ? entry.reason || "" : [
            entry.firstSoundMs !== undefined ? `sound after ${seconds(entry.firstSoundMs)}` : "no sound",
            entry.parts > 1 ? `${entry.parts} parts` : "",
            entry.hidden ? "app hidden" : "",
            entry.reason && entry.outcome !== "played" ? entry.reason : "",
          ]
            .filter(Boolean)
            .join(" · ");
          return (
            <li key={`${entry.at}-${entry.preview}`} className="flex items-baseline gap-3 px-4 py-2.5">
              <span className="tabular w-19 shrink-0 whitespace-nowrap font-mono text-caption text-fg-3">
                {new Date(entry.at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}
              </span>
              <div className="min-w-0 flex-1">
                <p className="truncate text-callout text-fg-2">{entry.preview || "Reply"}</p>
                <p className="line-clamp-2 text-caption text-fg-3">{detail}</p>
              </div>
              <span className={`shrink-0 text-caption font-medium ${o.tone}`}>{o.label}</span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** Dot + gear, used in every surface header. */
export function HeaderStatus({
  connected,
  authFailed,
  onOpenStatus,
  onOpenSettings,
  quiet,
}: LinkState & { onOpenStatus?: () => void; onOpenSettings?: () => void; quiet?: boolean }) {
  return (
    // The status label gives way (truncates) before a page title does: at phone width a long label ("Approvals
    // error", "Reconnecting…") used to push over the title.
    <div className="flex min-w-0 shrink items-center">
      <ConnectionDot connected={connected} authFailed={authFailed} onOpen={onOpenStatus} quiet={quiet} />
      {onOpenSettings ? (
        <Tip label="Settings" shortcut={shortcutText("settings")}>
          <button
            type="button"
            onClick={onOpenSettings}
            aria-label="Settings"
            className="press flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-fg-2 hover:bg-fill-2 hover:text-fg"
          >
            <SettingsIcon size={20} />
          </button>
        </Tip>
      ) : null}
    </div>
  );
}
