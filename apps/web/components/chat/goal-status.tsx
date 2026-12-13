"use client";

import { useId, useState } from "react";
import { ChevronDownIcon, CircleCheckIcon, ListChecksIcon, MessageCircleIcon, MessageSquareWarningIcon, PauseIcon } from "@/components/icons";
import { focusComposer } from "@/lib/app-events";
import type { SessionGoal } from "@/lib/types";

const statuses = {
  active: { name: "Active goal", icon: ListChecksIcon, color: "text-accent-text" },
  blocked: { name: "Goal blocked", icon: MessageSquareWarningIcon, color: "text-warn" },
  paused: { name: "Goal paused", icon: PauseIcon, color: "text-fg-2" },
  completed: { name: "Goal complete", icon: CircleCheckIcon, color: "text-ok" },
};

// An earlier bridge has no goal field. Do not infer one from chat text or reuse a previous session's goal.
export function readSessionGoal(value: unknown): SessionGoal | null {
  if (!value || typeof value !== "object") return null;
  const { status, title, reason, turns, maxTurns } = value as Partial<SessionGoal>;
  if (typeof status !== "string" || !Object.hasOwn(statuses, status) || typeof title !== "string" || !title.trim()) return null;
  return {
    status,
    title: title.trim(),
    reason: typeof reason === "string" ? reason.trim() : undefined,
    turns: typeof turns === "number" && Number.isSafeInteger(turns) && turns >= 0 ? turns : undefined,
    maxTurns: typeof maxTurns === "number" && Number.isSafeInteger(maxTurns) && maxTurns > 0 ? maxTurns : undefined,
  };
}

/** A goal is distinct from an approval or a question. Writing a reply never authorizes or resumes it. */
export function GoalStatus({ goal, canReply }: { goal: SessionGoal; canReply: boolean }) {
  const details = useId();
  const [open, setOpen] = useState(false);
  const { name, color, icon: Icon } = statuses[goal.status];
  const blocked = goal.status === "blocked";
  const count = goal.turns === undefined ? "" :
    goal.maxTurns ? goal.turns + " of " + goal.maxTurns + " turns used" : goal.turns + (goal.turns === 1 ? " turn" : " turns");
  return (
    <section className={"relative mx-3 my-1 min-w-0 shrink-0 rounded-card border " +
      (blocked ? "border-warn/35 bg-warn/6" : "border-line bg-card/75")} aria-label="Conversation goal">
      <button
        type="button"
        className="press flex min-h-11 w-full min-w-0 items-center gap-2 rounded-card px-3 py-1.5 text-left hover:bg-fill-1"
        aria-controls={details}
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <Icon size={17} className={"shrink-0 " + color} />
        <span className="min-w-0 flex-1">
          <span className={"block text-caption font-semibold " + color} role="status">{name}</span>
          {!open ? <span className="block truncate text-callout text-fg" dir="auto">{goal.title}</span> : null}
        </span>
        <ChevronDownIcon size={16} className={"shrink-0 text-fg-2 " + (open ? "rotate-180" : "")} />
      </button>
      <div id={details} hidden={!open} className="max-h-[min(26dvh,13rem)] overflow-y-auto overscroll-contain border-t border-line px-3 py-2">
        {open ? (
          <>
            <p className="text-callout whitespace-pre-wrap text-fg [overflow-wrap:anywhere]" dir="auto">{goal.title}</p>
            {goal.reason ? <p className="mt-1 text-callout whitespace-pre-wrap text-fg-2 [overflow-wrap:anywhere]" dir="auto">{goal.reason}</p> : null}
            {count ? <p className="mt-1 text-caption text-fg-2 tabular-nums">{count}</p> : null}
            {blocked && canReply ? (
              <button
                type="button"
                className="press mt-1 flex min-h-11 items-center gap-2 rounded-ctl px-2 text-callout font-medium text-accent-text hover:bg-fill-1"
                onClick={() => { setOpen(false); focusComposer(); }}
              >
                <MessageCircleIcon size={16} />
                Write a reply
              </button>
            ) : null}
          </>
        ) : null}
      </div>
    </section>
  );
}
