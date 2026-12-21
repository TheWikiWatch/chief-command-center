import { splitTitle } from "@/lib/names";
import { lastResult, routineLabel, whenLabel, type TeamRoutine } from "@/lib/routines-client";
import type { ChatThread } from "@/lib/threads-client";
import type { ExecApproval, Person } from "@/lib/types";

/*
 * What Home opens with: "Needs you" (approvals and questions first, then what stopped) and "In progress". Pure, so the
 * order and the wording are tested without a page (tests/home-now.test.tsx).
 */

export type HomeTarget =
  | { kind: "thread"; thread: string; approval?: boolean }
  | { kind: "person"; id: string }
  | { kind: "routines" }
  | { kind: "health" };

export type NeedItem = {
  /** Stable while it is the same event, so a dismissed failure stays dismissed and a new one shows. */
  key: string;
  tone: "warn" | "danger" | "neutral";
  title: string;
  detail: string;
  action: string;
  target: HomeTarget;
  /** Things that stopped can be put away; an approval or a question waits for its answer. */
  dismissible: boolean;
};

export type WorkItem = { key: string; title: string; detail: string; person?: Person; target: HomeTarget };

type Sources = {
  assistant: string;
  threads: ChatThread[];
  /** The open thread and its approval: known a moment before the thread list says so. */
  current: string;
  approval: ExecApproval | null;
  people: Person[];
  routines: TeamRoutine[];
  fleetFlags: number;
};

const oneLine = (text: string) => text.replace(/\s+/g, " ").trim();
const firstName = (p: Person) => splitTitle(p.name).name || p.name;

export function needsYou({ assistant, threads, current, approval, people, routines, fleetFlags }: Sources): NeedItem[] {
  const open = threads.filter((t) => !t.archived);
  const titled = (id: string) => open.find((t) => t.id === id)?.title || (id === "main" ? "Main chat" : "Chat");
  const items: NeedItem[] = [];

  const asking = new Set(open.filter((t) => t.approval).map((t) => t.id));
  if (approval) asking.add(current);
  for (const id of asking) {
    const known = id === current ? approval : null;
    items.push({
      key: `approval:${id}:${known?.requestId || ""}`,
      tone: "warn",
      title: `${assistant} needs your approval`,
      detail: oneLine(known?.reason || known?.command || titled(id)),
      action: "Review",
      target: { kind: "thread", thread: id, approval: true },
      dismissible: false,
    });
  }
  for (const t of open) {
    if (!t.question || asking.has(t.id)) continue;
    items.push({ key: `question:${t.id}`, tone: "warn", title: `${assistant} asked you a question`, detail: t.title || "Chat", action: "Answer", target: { kind: "thread", thread: t.id }, dismissible: false });
  }
  for (const p of people) {
    if (p.isChief || p.ring !== "failed") continue;
    items.push({ key: `blocked:${p.id}:${p.jobTitle}`, tone: "danger", title: `${firstName(p)} is blocked`, detail: p.jobTitle || "Its last job stopped", action: "Open", target: { kind: "person", id: p.id }, dismissible: true });
  }
  for (const r of routines) {
    const last = r.enabled && !r.running ? lastResult(r) : null;
    if (!last?.bad) continue;
    items.push({
      key: `routine:${r.id}:${r.lastRun}`,
      tone: "danger",
      title: `${routineLabel(r).name} didn't finish`,
      detail: [last.text, whenLabel(r.lastRun)].filter(Boolean).join(" · "),
      action: "Open",
      target: { kind: "routines" },
      dismissible: true,
    });
  }
  if (fleetFlags > 0) {
    items.push({
      key: `health:${fleetFlags}`,
      tone: "neutral",
      title: `${fleetFlags} ${fleetFlags === 1 ? "suggestion" : "suggestions"} in Fleet Health`,
      detail: "Ways your helpers could work better",
      action: "Look",
      target: { kind: "health" },
      dismissible: true,
    });
  }
  return items;
}

export function inProgress({ assistant, threads, people, routines }: Pick<Sources, "assistant" | "threads" | "people" | "routines">): WorkItem[] {
  const chief = people.find((p) => p.isChief);
  return [
    ...threads
      .filter((t) => t.working && !t.archived && !t.approval && !t.question)
      .map((t) => ({ key: `thread:${t.id}`, title: assistant, detail: t.title || "Chat", person: chief, target: { kind: "thread", thread: t.id } as HomeTarget })),
    ...people
      .filter((p) => !p.isChief && p.ring === "working")
      .map((p) => ({ key: `bot:${p.id}`, title: firstName(p), detail: p.jobTitle || "Working", person: p, target: { kind: "person", id: p.id } as HomeTarget })),
    ...routines
      .filter((r) => r.running)
      .map((r) => ({ key: `routine:${r.id}`, title: routineLabel(r).name, detail: `Routine · ${r.bot}`, person: people.find((p) => p.id === r.profile), target: { kind: "routines" } as HomeTarget })),
  ];
}

/** Failures the owner has put away on this device. Kept short: only what is still failing matters. */
const DISMISSED_KEY = "chief-home-dismissed";

export function readDismissed(): string[] {
  try {
    const raw = JSON.parse(localStorage.getItem(DISMISSED_KEY) || "[]");
    return Array.isArray(raw) ? raw.filter((k): k is string => typeof k === "string") : [];
  } catch {
    return [];
  }
}

export function writeDismissed(keys: string[]) {
  try {
    localStorage.setItem(DISMISSED_KEY, JSON.stringify(keys.slice(-50)));
  } catch {
    // a private window: it shows again after a reload
  }
}
