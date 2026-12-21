"use client";

import { motion } from "motion/react";
import { createContext, useContext, useLayoutEffect, useRef, useSyncExternalStore, type KeyboardEvent, type ReactNode } from "react";
import { BookOpenIcon, HouseIcon, OrbitIcon, SearchIcon, SettingsIcon, HashIcon } from "@/components/icons";

export const RailContext = createContext(false);
const query = "(min-width: 1090px) and (min-height: 530px)";
function watchRail(callback: () => void) {
  const media = window.matchMedia(query);
  media.addEventListener("change", callback);
  return () => media.removeEventListener("change", callback);
}
export const useRail = () => useSyncExternalStore(watchRail, () => window.matchMedia(query).matches, () => false);
const icons = { fleet: OrbitIcon, today: HouseIcon, vault: BookOpenIcon };
/** How many things need the owner, for Home's tab. */
export const NeedsYouContext = createContext(0);

import { SPRING } from "@/lib/motion";

export type Surface = "fleet" | "today" | "vault";
export const SurfaceFocusContext = createContext<((target: Surface) => boolean) | null>(null);

const SURFACES: { id: Surface; label: string }[] = [
  { id: "today", label: "Home" },
  { id: "fleet", label: "Fleet" },
  { id: "vault", label: "Vault" },
];

export function WorkspaceRail({ surface, onChange, search, settings, shortcuts }: {
  surface: Surface; onChange: (surface: Surface) => void; search: () => void; settings: () => void; shortcuts: () => void;
}) {
  return <nav className="workspace-rail" aria-label="Workspace">
    <div className="app-drag workspace-mark">
      <svg viewBox="0 0 40 40" fill="none" width="36" height="36" aria-hidden="true">
        <path d="M31 10a15 15 0 1 0 0 20" stroke="currentColor" strokeWidth="4" strokeLinecap="round"/>
        <circle cx="20" cy="20" r="6" fill="currentColor"/><circle cx="34" cy="20" r="2.5" fill="currentColor"/>
      </svg>
      Chief
    </div>
    <SurfaceTabs rail surface={surface} onChange={onChange} />
    <button type="button" className="press" onClick={search} title="Search and commands (Ctrl K)"><SearchIcon />Search</button>
    <div className="flex-1" />
    <button type="button" className="press" onClick={shortcuts}><HashIcon />Shortcuts</button>
    <button type="button" className="press" aria-label="Workspace settings" onClick={settings}><SettingsIcon />Settings</button>
  </nav>;
}

export const surfaceTabId = (id: Surface) => `surface-tab-${id}`;
export const surfacePanelId = (id: Surface) => `surface-panel-${id}`;

/**
 * Desktop left-pane switch: a segmented control with a sliding pill, as real tabs. Only the chosen tab is in the
 * Tab order; Left/Right (and Home/End) move between them, and each tab names the panel it shows.
 */
export function SurfaceTabs({
  surface,
  onChange,
  trailing,
  rail = false,
}: {
  surface: Surface;
  onChange: (next: Surface) => void;
  trailing?: ReactNode;
  rail?: boolean;
}) {
  const hasRail = useContext(RailContext);
  const consumeTabFocus = useContext(SurfaceFocusContext);
  const needs = useContext(NeedsYouContext);
  const selected = useRef<HTMLButtonElement>(null);
  useLayoutEffect(() => {
    if (!selected.current || !consumeTabFocus?.(surface)) return;
    // Never take focus back from a dialog or chat opened while this header loaded.
    if (document.activeElement === document.body) selected.current.focus({ preventScroll: true });
  }, [consumeTabFocus, surface, hasRail, rail]);
  if (hasRail && !rail) return (
    <div className="workspace-heading flex w-full min-w-0 items-center gap-2">
      <h1 className="font-semibold text-fg">{SURFACES.find(s => s.id === surface)?.label}</h1>
      {trailing}
    </div>
  );
  const keys = (e: KeyboardEvent<HTMLButtonElement>) => {
    const at = SURFACES.findIndex((s) => s.id === surface);
    let next = -1;
    if (e.key === "ArrowRight" || e.key === "ArrowDown") next = (at + 1) % SURFACES.length;
    else if (e.key === "ArrowLeft" || e.key === "ArrowUp") next = (at - 1 + SURFACES.length) % SURFACES.length;
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = SURFACES.length - 1;
    if (next < 0) return;
    e.preventDefault();
    onChange(SURFACES[next].id);
    e.currentTarget.closest('[role="tablist"]')?.querySelectorAll<HTMLElement>('[role="tab"]')[next]?.focus();
  };
  return (
    <div className="flex w-full items-center gap-3">
      <div className="glass flex gap-0.5 rounded-full p-1" role="tablist" aria-orientation={rail ? "vertical" : "horizontal"} aria-label="Left surface">
        {SURFACES.map(({ id, label }) => {
          const on = surface === id;
          const Icon = icons[id];
          return (
            <button
              key={id}
              ref={on ? selected : undefined}
              id={surfaceTabId(id)}
              type="button"
              role="tab"
              aria-selected={on}
              aria-controls={surfacePanelId(id)}
              tabIndex={on ? 0 : -1}
              onKeyDown={keys}
              className={`press relative min-h-9 rounded-full px-4 text-callout font-medium transition-colors duration-fast ${
                on ? "text-fg" : "text-fg-3 hover:text-fg-2"
              }`}
              onClick={() => onChange(id)}
            >
              {on ? <motion.span layoutId="surface-pill" className="absolute inset-0 rounded-full bg-fill-3" transition={SPRING.snappy} /> : null}
              {rail ? <Icon size={21} className="relative" /> : null}
              <span className="relative">{label}</span>
              {id === "today" && needs ? (
                <span className={`grid h-4.5 min-w-4.5 place-items-center rounded-full bg-warn px-1 text-micro font-semibold tabular text-canvas ${rail ? "absolute right-2.5 top-1.5" : "relative ml-1.5 inline-grid"}`}>
                  <span aria-hidden>{needs > 9 ? "9+" : needs}</span>
                  <span className="sr-only">{needs} {needs === 1 ? "needs" : "need"} you</span>
                </span>
              ) : null}
            </button>
          );
        })}
      </div>
      {trailing}
    </div>
  );
}
