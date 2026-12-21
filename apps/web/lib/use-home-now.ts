"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import { inProgress, needsYou, readDismissed, writeDismissed, type NeedItem, type WorkItem } from "@/lib/home-now";
import { useAssistantName } from "@/lib/identity";
import { poll } from "@/lib/poll";
import { routinesApi, type TeamRoutine } from "@/lib/routines-client";
import { share } from "@/lib/share";
import { useThreads } from "@/lib/threads-store";
import type { ExecApproval, Person } from "@/lib/types";

/** Routines change a few times a day; one that is running is watched more closely, so its end shows soon. */
const ROUTINES_MS = 120_000;
const RUNNING_MS = 20_000;

export type HomeNow = {
  needs: NeedItem[];
  work: WorkItem[];
  /** "stale": the chief isn't answering, so an empty list means "unknown", never "all clear". */
  status: "loading" | "ready" | "stale";
  dismiss: (key: string) => void;
};

/** What Home opens with, and the count its tab shows (lib/home-now.ts has the rules). */
export function useHomeNow({ people, approval, current, connected, fleetFlags }: { people: Person[]; approval: ExecApproval | null; current: string; connected: boolean; fleetFlags: number }): HomeNow {
  const assistant = useAssistantName();
  const { threads, status: threadsStatus } = useThreads();
  const [routines, setRoutines] = useState<TeamRoutine[]>([]);
  const [dismissed, setDismissed] = useState(readDismissed);
  const running = routines.some((r) => r.running);

  useEffect(
    () =>
      poll(async (signal) => {
        const res = await routinesApi.list();
        if (!signal.aborted && res.ok) setRoutines((prev) => share(prev, res.routines));
      }, running ? RUNNING_MS : ROUTINES_MS),
    [running],
  );

  const dismiss = useCallback((key: string) => {
    setDismissed((prev) => {
      const next = [...prev.filter((k) => k !== key), key];
      writeDismissed(next);
      return next;
    });
  }, []);

  const needs = useMemo(
    () => needsYou({ assistant, threads, current, approval, people, routines, fleetFlags }).filter((n) => !n.dismissible || !dismissed.includes(n.key)),
    [assistant, threads, current, approval, people, routines, fleetFlags, dismissed],
  );
  const work = useMemo(() => inProgress({ assistant, threads, people, routines }), [assistant, threads, people, routines]);
  const status = !connected || threadsStatus === "failed" ? "stale" : threadsStatus === "loading" ? "loading" : "ready";
  return { needs, work, status, dismiss };
}
