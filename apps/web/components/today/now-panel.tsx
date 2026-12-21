"use client";

import { AnimatePresence, motion } from "motion/react";
import { useState } from "react";

import { BotFace, faceProps } from "@/components/bot-face";
import { ChevronRightIcon, CircleCheckIcon, ClockIcon, MessageCircleIcon, ShieldCheckIcon, SparklesIcon, TriangleAlertIcon, WifiIcon, XIcon } from "@/components/icons";
import { SkeletonRows } from "@/components/ui/surface";
import type { HomeTarget, NeedItem, WorkItem } from "@/lib/home-now";
import { useAssistantName } from "@/lib/identity";
import { EASE } from "@/lib/motion";
import type { HomeNow } from "@/lib/use-home-now";

/* The top of Home: what needs the owner, then what is being worked on. Each row opens the thing itself. */

/** Shown before "Show all": the tasks below should stay in sight. */
const SHOWN = 4;

const TILE = { warn: "bg-warn/15 text-warn", danger: "bg-danger/15 text-danger", neutral: "bg-accent/15 text-accent-text" } as const;

function NeedIcon({ item }: { item: NeedItem }) {
  const Icon = item.key.startsWith("approval") ? ShieldCheckIcon : item.key.startsWith("question") ? MessageCircleIcon : item.tone === "danger" ? TriangleAlertIcon : SparklesIcon;
  return (
    <span className={`grid size-9 shrink-0 place-items-center rounded-ctl ${TILE[item.tone]}`}>
      <Icon size={18} />
    </span>
  );
}

function NeedRow({ item, onGo, onDismiss }: { item: NeedItem; onGo: (target: HomeTarget) => void; onDismiss: (key: string) => void }) {
  return (
    <div className="flex items-center gap-1">
      <button type="button" onClick={() => onGo(item.target)} className="press flex min-h-15 min-w-0 flex-1 items-center gap-3 rounded-ctl px-2 py-2 text-left hover:bg-fill-1">
        <NeedIcon item={item} />
        <span className="min-w-0 flex-1">
          <span className="line-clamp-2 text-callout font-medium text-fg @lg:text-body">{item.title}</span>
          <span className="block truncate text-caption text-fg-3">{item.detail}</span>
        </span>
        <span className="shrink-0 rounded-full border border-line-2 px-3 py-1 text-caption font-semibold text-fg">{item.action}</span>
      </button>
      {item.dismissible ? (
        <button type="button" onClick={() => onDismiss(item.key)} aria-label={`Dismiss: ${item.title}`} title="Dismiss" className="press grid size-9 shrink-0 place-items-center rounded-full text-fg-3 hover:bg-fill-2 hover:text-fg [@media(hover:none)]:size-11">
          <XIcon size={15} />
        </button>
      ) : null}
    </div>
  );
}

function WorkRow({ item, onGo }: { item: WorkItem; onGo: (target: HomeTarget) => void }) {
  return (
    <button type="button" onClick={() => onGo(item.target)} className="press flex min-h-13 w-full items-center gap-3 rounded-ctl px-2 py-1.5 text-left hover:bg-fill-1">
      <span className="grid size-9 shrink-0 place-items-center">{item.person ? <BotFace {...faceProps(item.person)} size={32} still /> : <ClockIcon size={18} className="text-fg-3" />}</span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-callout font-medium text-fg">{item.title}</span>
        <span className="block truncate text-caption text-fg-3">{item.detail}</span>
      </span>
      <ChevronRightIcon size={16} className="shrink-0 text-fg-4" />
    </button>
  );
}

function Section({ title, count, children }: { title: string; count: number; children: React.ReactNode }) {
  return (
    <section aria-label={title} className="min-w-0 rounded-card border border-line bg-card p-2">
      <h2 className="flex items-baseline gap-2 px-2 pb-1 pt-1.5 text-callout font-semibold text-fg-2">
        {title}
        {count ? <span className="font-mono text-code tabular text-fg-3">{count}</span> : null}
      </h2>
      {children}
    </section>
  );
}

function Rows<T extends { key: string }>({ items, row }: { items: T[]; row: (item: T) => React.ReactNode }) {
  const [all, setAll] = useState(false);
  return (
    <>
      <ul>
        <AnimatePresence initial={false}>
          {(all ? items : items.slice(0, SHOWN)).map((item) => (
            <motion.li
              key={item.key}
              className="overflow-hidden"
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: "auto", transition: { duration: 0.24, ease: EASE.enter } }}
              exit={{ opacity: 0, height: 0, transition: { duration: 0.16 } }}
            >
              {row(item)}
            </motion.li>
          ))}
        </AnimatePresence>
      </ul>
      {items.length > SHOWN ? (
        <button type="button" onClick={() => setAll((v) => !v)} aria-expanded={all} className="press min-h-9 w-full rounded-ctl text-caption font-medium text-fg-3 hover:text-fg-2">
          {all ? "Show fewer" : `Show all ${items.length}`}
        </button>
      ) : null}
    </>
  );
}

export function NowPanel({ now, onGo }: { now: HomeNow; onGo: (target: HomeTarget) => void }) {
  const assistant = useAssistantName();
  const { needs, work, status, dismiss } = now;
  if (status === "loading" && !needs.length && !work.length) return <SkeletonRows rows={1} label="Checking what needs you" className="mb-4" />;
  return (
    <div className={`mb-5 grid gap-3 ${work.length ? "@3xl:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)] @3xl:items-start" : ""}`}>
      {needs.length ? (
        <Section title="Needs you" count={needs.length}>
          <Rows items={needs} row={(item) => <NeedRow item={item} onGo={onGo} onDismiss={dismiss} />} />
        </Section>
      ) : (
        <p role="status" className="flex min-h-13 items-center gap-3 rounded-card border border-line bg-card px-4 py-2 text-callout text-fg-2">
          {status === "stale" ? <WifiIcon size={18} className="shrink-0 text-fg-3" /> : <CircleCheckIcon size={18} className="shrink-0 text-ok" />}
          {status === "stale" ? `Not connected to ${assistant} yet, so this may be out of date.` : "Nothing needs you right now."}
        </p>
      )}
      {work.length ? (
        <Section title="In progress" count={work.length}>
          <Rows items={work} row={(item) => <WorkRow item={item} onGo={onGo} />} />
        </Section>
      ) : null}
    </div>
  );
}
