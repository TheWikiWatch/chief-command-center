"use client";

import { useId } from "react";
import { AnimatePresence, motion } from "motion/react";

import { BotFace, faceProps } from "@/components/bot-face";
import { SparklesIcon } from "@/components/icons";
import { activityVerb, useFleetActivity } from "@/lib/fleet-activity";
import { useAssistantName } from "@/lib/identity";
import { EASE } from "@/lib/motion";
import { splitTitle } from "@/lib/names";
import type { Person } from "@/lib/types";

/* The Fleet beside the orbit (a wide desktop pane): the crew at a glance, and what happened this session. */

export type RolePackId = "researcher" | "writer" | "builder" | "operator" | "reviewer";

export type RolePackStarter = {
  readonly id: RolePackId;
  readonly label: string;
  readonly tagline: string;
  readonly ask: string;
};

function interviewPrompt(roleType: RolePackId, roleLabel: string, focus: string): string {
  return `I'd like to bring on a ${roleLabel} specialist (role type: ${roleType}) who ${focus}. Please use your fleet-builder skill to interview me first: ask what it's for and not for, its first real job, and 2–5 completion checks, then show me the draft SOUL, provider, possible costs and its Second Brain access for approval before you mint anything.`;
}

/** The 5 real role packs from role_packs.json; picking one starts a fleet-builder interview. */
export const ROLE_PACK_STARTERS: readonly RolePackStarter[] = [
  {
    id: "researcher",
    label: "Researcher",
    tagline: "Finds and checks information, with sources",
    ask: interviewPrompt("researcher", "Researcher", "finds and checks information with sources"),
  },
  {
    id: "writer",
    label: "Writer",
    tagline: "Drafts and edits text to your brief and style",
    ask: interviewPrompt("writer", "Writer", "drafts and edits text to my brief and style"),
  },
  {
    id: "builder",
    label: "Builder",
    tagline: "Makes and tests code, media or tools",
    ask: interviewPrompt("builder", "Builder", "makes and changes code, media or tools with a check that passes"),
  },
  {
    id: "operator",
    label: "Operator",
    tagline: "Runs and watches a service or schedule",
    ask: interviewPrompt("operator", "Operator", "runs and watches a service or schedule"),
  },
  {
    id: "reviewer",
    label: "Reviewer",
    tagline: "Checks work against a checklist and flags gaps",
    ask: interviewPrompt("reviewer", "Reviewer", "checks work against a checklist and says what passes and what doesn't"),
  },
] as const;

/** Alias kept for existing callers and tests. */
export const SPECIALIST_IDEAS = ROLE_PACK_STARTERS;

/** Shared 5-pack role starter picker used by both FleetInvite and TeamSheet. */
export function RolePackStarterPicker({
  onPick,
  disabled = false,
  columns = "responsive",
}: {
  onPick: (starter: RolePackStarter) => void;
  disabled?: boolean;
  columns?: "responsive" | "single";
}) {
  const baseId = useId();
  return (
    <div
      role="group"
      aria-label="Role pack starters"
      className={columns === "responsive" ? "grid grid-cols-1 gap-2 sm:grid-cols-2" : "grid grid-cols-1 gap-2"}
    >
      {ROLE_PACK_STARTERS.map((starter, index) => {
        const descId = `${baseId}-${starter.id}`;
        const spanLast = columns === "responsive" && index === ROLE_PACK_STARTERS.length - 1;
        return (
          <button
            key={starter.id}
            type="button"
            disabled={disabled}
            aria-label={starter.label}
            aria-describedby={descId}
            className={`press flex min-h-11 w-full flex-col items-start justify-center gap-0.5 rounded-ctl border border-line-2 bg-fill-1 px-3 py-2 text-left transition-colors duration-fast hover:border-line-3 hover:bg-fill-2 disabled:cursor-not-allowed disabled:opacity-60${spanLast ? " sm:col-span-2" : ""}`}
            onClick={() => onPick(starter)}
          >
            <span className="text-callout font-medium text-fg">{starter.label}</span>
            <span id={descId} className="text-caption text-fg-3">
              {starter.tagline}
            </span>
          </button>
        );
      })}
    </div>
  );
}

/** A Fleet with fewer than two specialists: an invitation to bring one on. */
export function FleetInvite({ onAsk, floating = false }: { onAsk: (text: string) => void; floating?: boolean }) {
  const assistant = useAssistantName();
  return (
    <motion.div
      className={floating ? "w-[min(34rem,calc(100%-2rem))] rounded-sheet border border-line-2 bg-raised/95 p-4 shadow-e3" : "rounded-card border border-line bg-card p-4"}
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0, transition: { delay: 0.5, duration: 0.36, ease: EASE.enter } }}
    >
      <p className="flex items-center gap-2 text-headline text-fg">
        <SparklesIcon size={17} className="text-accent-text" />
        Ask {assistant} to bring on a specialist
      </p>
      <p className="mt-1 text-callout text-fg-3">
        A specialist takes one kind of work off your plate. Pick a role pack and {assistant} will interview you first.
      </p>
      <div className="mt-3">
        <RolePackStarterPicker onPick={(starter) => onAsk(starter.ask)} columns={floating ? "responsive" : "single"} />
      </div>
    </motion.div>
  );
}

function clock(at: number) {
  return new Date(at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

export function FleetSide({ chief, specialists, onOpen }: { chief: Person | undefined; specialists: Person[]; onOpen: (p: Person) => void }) {
  const assistant = useAssistantName();
  const activity = useFleetActivity();
  const crew = [...specialists].sort((a, b) => Number(b.ring === "working") - Number(a.ring === "working") || a.name.localeCompare(b.name));
  const byId = new Map([...(chief ? [chief] : []), ...specialists].map((p) => [p.id, p]));

  return (
    <aside aria-label="Crew and activity" className="flex h-full w-80 shrink-0 flex-col border-l border-line bg-pane">
      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-3 pb-6 pt-16">
        <h2 className="mb-1 flex items-baseline gap-2 px-2 text-headline text-fg">
          Crew <span className="font-mono text-code tabular text-fg-3">{specialists.length}</span>
        </h2>
        {crew.length === 0 ? <p className="px-2 py-2 text-callout text-fg-3">No specialists yet.</p> : null}
        <ul className="mb-6" aria-label="Crew">
          {crew.map((person) => {
            const { name, role } = splitTitle(person.name);
            const status = person.ring === "working" ? person.jobTitle || "Working" : person.ring === "failed" ? "Blocked" : role || "Ready";
            return (
              <li key={person.id}>
                <button type="button" onClick={() => onOpen(person)} className="press flex min-h-12 w-full items-center gap-2.5 rounded-ctl px-2 text-left hover:bg-fill-1">
                  <BotFace {...faceProps(person)} size={30} still />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-callout font-medium text-fg">{name || person.name}</span>
                    <span className={`block truncate text-caption ${person.ring === "working" ? "text-accent-text" : person.ring === "failed" ? "text-danger" : "text-fg-3"}`}>{status}</span>
                  </span>
                  {person.ring === "working" ? <span className="size-1.5 shrink-0 animate-pulse rounded-full bg-accent" aria-hidden /> : null}
                </button>
              </li>
            );
          })}
        </ul>

        <h2 className="mb-1 px-2 text-headline text-fg">Activity</h2>
        {activity.length === 0 ? (
          <p className="px-2 py-2 text-callout text-fg-3">Nothing yet this session. When {assistant} hands out work, it shows here.</p>
        ) : (
          <ol className="relative ml-[1.15rem] border-l border-line pl-4" aria-label="Activity">
            <AnimatePresence initial={false}>
              {activity.map((item) => {
                const person = byId.get(item.personId);
                return (
                  <motion.li
                    key={item.key}
                    className="relative py-2"
                    initial={{ opacity: 0, x: 8 }}
                    animate={{ opacity: 1, x: 0, transition: { duration: 0.24, ease: EASE.enter } }}
                  >
                    <span
                      aria-hidden
                      className={`absolute -left-[1.3rem] top-3.5 size-2 rounded-full ring-4 ring-(--color-pane) ${item.kind === "dispatched" ? "bg-accent" : item.kind === "finished" ? "bg-ok" : item.kind === "retired" ? "bg-fg-3" : "bg-fg-2"}`}
                    />
                    <p className="text-callout text-fg-2">
                      {person ? (
                        <button type="button" className="press font-medium text-fg hover:underline" onClick={() => onOpen(person)}>
                          {item.who}
                        </button>
                      ) : (
                        <span className="font-medium text-fg">{item.who}</span>
                      )}{" "}
                      {activityVerb(item.kind, assistant)}
                    </p>
                    {item.detail ? <p className="truncate text-caption text-fg-3">{item.detail}</p> : null}
                    <p className="font-mono text-micro tabular text-fg-3">{clock(item.at)}</p>
                  </motion.li>
                );
              })}
            </AnimatePresence>
          </ol>
        )}
      </div>
    </aside>
  );
}
