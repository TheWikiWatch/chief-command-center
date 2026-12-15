"use client";

import { friendlyError } from "@/lib/request";
import { useCallback, useEffect, useMemo, useState } from "react";
import { AnimatePresence } from "motion/react";
import { CircleAlertIcon, ClockIcon, SparklesIcon, UsersIcon } from "@/components/icons";
import { fetchFleetHealth, flagSubject, markFlagsSeen, refreshFleetHealth, resolveSkillKey, type Flag, type FleetHealth as Health } from "@/lib/fleet-health";
import { splitTitle } from "@/lib/names";
import { poll } from "@/lib/poll";
import { share } from "@/lib/share";
import { showToast } from "@/lib/toast-store";
import type { Person } from "@/lib/types";
import { useAssistantName } from "@/lib/identity";
import { DeskRow } from "@/components/fleet-health/desks";
import { AllClear, FlagRow, LookedAt, type FlagMove } from "@/components/fleet-health/flags";
import { NewHelpers } from "@/components/fleet-health/new-helpers";
import { RefreshButton, RuntimeCard, Section, Tile } from "@/components/fleet-health/parts";
import { EmptyState } from "@/components/ui/surface";
import { Proposals } from "@/components/fleet-health/proposals";
import { ChangeRow, Skills } from "@/components/fleet-health/skills";

/** Dismissals from before decisions were shared (2026-09-29); sent to the server once, then cleared. */
export const LEGACY_DISMISSED_KEY = "chief-fleet-dismissed";
export const SKILLS_FOLDED = 8;

function ago(seconds: number) {
  if (seconds < 90) return "just now";
  if (seconds < 3600) return `${Math.round(seconds / 60)}m ago`;
  if (seconds < 86400 * 2) return `${Math.round(seconds / 3600)}h ago`;
  return `${Math.round(seconds / 86400)}d ago`;
}
export const agoAt = (epochSeconds: number | null | undefined) => (epochSeconds ? ago(Date.now() / 1000 - epochSeconds) : "never");
export const agoIso = (iso: string | null | undefined) => (iso ? agoAt(Date.parse(iso) / 1000) : "never");
export const day = (epochSeconds: number) => new Date(epochSeconds * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" });

/**
 * Fleet Health (an optional connector): what needs the owner's eyes (flags), desk
 * scorecards, the skills the fleet rewrote grouped with before/after verdicts per episode, runtime
 * health, and the weekly distill's proposals. Reads the learning ledger's report; Revert and Refresh
 * run the ledger; Approve sends the proposal to the chief and records the decision for every device.
 */
export function FleetHealth({
  people,
  phone = false,
  onSendToChief,
}: {
  people: Person[];
  phone?: boolean;
  onSendToChief?: (text: string) => Promise<void>;
}) {
  const assistant = useAssistantName();
  const [data, setData] = useState<Health | null>(null);
  const [error, setError] = useState("");
  const [tick, setTick] = useState(0);
  const [refreshing, setRefreshing] = useState(false);
  const [openSkill, setOpenSkill] = useState<string | null>(null);
  // Flags the owner just marked or brought back, until the next report (which the server already corrected).
  const [moved, setMoved] = useState<Record<string, FlagMove>>({});
  const reload = useCallback(() => setTick((n) => n + 1), []);
  const onMoved = useCallback(
    (f: Flag, move: FlagMove) => {
      setMoved((m) => ({ ...m, [flagSubject(f)]: move }));
      reload();
    },
    [reload],
  );

  useEffect(
    () =>
      poll(async (signal) => {
        try {
          const next = await fetchFleetHealth(signal);
          if (signal.aborted) return;
          setData((prev) => share(prev, next));
          setMoved({});
          setError("");
        } catch (e) {
          if (!signal.aborted) setError(friendlyError(e, "Fleet Health can't be read right now."));
        }
      }, 60_000),
    [tick],
  );

  // Looking at Health clears the badge for the flags on screen.
  const flagIds = (data?.flags || []).map((f) => f.id).join("|");
  useEffect(() => {
    if (flagIds) markFlagsSeen(flagIds.split("|"));
  }, [flagIds]);

  const refresh = useCallback(async () => {
    setRefreshing(true);
    try {
      const res = await refreshFleetHealth();
      if (!res.ok) throw new Error(res.error || "Refresh failed");
      setTick((n) => n + 1);
    } catch (e) {
      showToast({ title: "Couldn't refresh", body: friendlyError(e, "Try again in a minute."), tone: "warn", icon: "alert" });
    } finally {
      setRefreshing(false);
    }
  }, []);

  const byId = useMemo(() => new Map(people.map((p) => [p.id, p])), [people]);

  if (!data) {
    return (
      <div className="px-4 py-6">
        {error ? (
          <EmptyState icon={<CircleAlertIcon size={22} />} title="Fleet health isn't available" actions={<RefreshButton busy={refreshing} onClick={refresh} label="Run the ledger now" />} className="max-w-none rounded-card border border-dashed border-line-2 py-6">{error}</EmptyState>
        ) : (
          <div className="space-y-3" role="status" aria-label="Loading fleet health">
            <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
              {[0, 1, 2, 3].map((i) => (
                <div key={i} className="h-[74px] rounded-card bg-fill-1" />
              ))}
            </div>
            {[0, 1, 2, 3, 4].map((i) => (
              <div key={i} className="h-14 rounded-card bg-fill-1" style={{ opacity: 1 - i * 0.15 }} />
            ))}
          </div>
        )}
      </div>
    );
  }

  const active = data.desks.filter((d) => d.cards30 > 0 || d.last7.done + d.last7.crashed + d.last7.gaveUp > 0 || d.blocked > 0);
  const idle = data.desks.filter((d) => !active.includes(d));
  const done7 = data.desks.reduce((n, d) => n + d.last7.done, 0);
  const all = [...(data.flags || []), ...(data.hiddenFlags || [])];
  const hidden = (f: Flag) => (moved[flagSubject(f)] ? moved[flagSubject(f)] === "hide" : !!f.ack);
  const flags = all.filter((f) => !hidden(f));
  const lookedAt = all.filter(hidden);
  const skills = data.skills;

  function showSkill(key: string) {
    const resolved = resolveSkillKey(skills, key) || key;
    setOpenSkill(resolved);
    window.requestAnimationFrame(() => document.getElementById(skillAnchor(resolved))?.scrollIntoView({ behavior: "smooth", block: "start" }));
  }

  return (
    <div className={`mx-auto max-w-3xl px-4 pb-10 ${phone ? "pt-3" : "pt-2"}`}>
      <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
        <Tile label="Cards done · 7d" value={done7} />
        <Tile label="Crashes · 24h" value={data.runtime.crashes24h} tone={data.runtime.crashes24h ? "danger" : undefined} note={`${data.runtime.crashes7d} in 7 days`} />
        <Tile label="Compactions today" value={data.runtime.compactionsToday} note={`${assistant}'s context`} />
        <Tile label="Skill changes · 7d" value={data.changes7d} note="made by the fleet" />
      </div>

      <div className="mt-3 flex items-center gap-2 text-caption text-fg-3">
        <ClockIcon size={13} />
        <span className={data.ageSeconds > 3 * 3600 ? "text-warn" : undefined}>Updated {ago(data.ageSeconds)}</span>
        <span className="ml-auto">
          <RefreshButton busy={refreshing} onClick={refresh} label="Refresh" small />
        </span>
      </div>

      {flags.length || lookedAt.length ? (
        <Section title="Needs a look" count={flags.length || undefined} hint={flags.length ? "Nothing changes until you act" : undefined}>
          {flags.length ? (
            <ul className="space-y-2">
              <AnimatePresence initial={false}>
                {flags.map((f) => (
                  <FlagRow key={f.id} flag={f} skills={skills} onShowSkill={showSkill} onSendToChief={onSendToChief} onMoved={onMoved} />
                ))}
              </AnimatePresence>
            </ul>
          ) : (
            <AllClear />
          )}
          <LookedAt flags={lookedAt} onMoved={onMoved} />
        </Section>
      ) : null}

      <NewHelpers helpers={data.newHelpers} byId={byId} />

      <Section title="Desks" count={active.length} hint={active.length ? "Last 7 days · cards done per week" : undefined}>
        {active.length ? (
          <ul className="overflow-hidden rounded-card border border-line bg-card">
            {active.map((d) => (
              <DeskRow key={d.desk} card={d} person={byId.get(d.desk)} />
            ))}
          </ul>
        ) : (
          <EmptyState
            icon={<UsersIcon size={20} />}
            title={idle.length ? "No active desks in 30 days" : "No desk activity yet"}
            className="max-w-none rounded-card border border-dashed border-line-2 py-6"
          >
            {idle.length
              ? "Scorecards appear here once a desk finishes or picks up a card."
              : `Once ${assistant} and any helpers start finishing cards, Fleet Health tracks completed work, memory usage, skill edits, and new-helper probation here.`}
          </EmptyState>
        )}
        {idle.length ? (
          <p className="mt-2 px-1 text-caption text-fg-3">
            No work in 30 days: {idle.map((d) => displayDesk(d.desk, byId.get(d.desk))).join(", ")}
          </p>
        ) : null}
      </Section>

      {skills ? (
        <Skills skills={skills} open={openSkill} onOpen={setOpenSkill} onReverted={reload} />
      ) : (
        <Section title="Learning" count={data.changes.length} hint="Skills the fleet changed">
          {data.changes.length ? (
            <ul className="space-y-2">
              {data.changes.map((c) => (
                <ChangeRow key={c.id} change={c} title={c.skill?.split("/").pop() || c.file} onReverted={reload} />
              ))}
            </ul>
          ) : (
            <EmptyState icon={<SparklesIcon size={20} />} title="No skill changes recorded yet" className="max-w-none rounded-card border border-dashed border-line-2 py-6">{`Changes appear here as background review and ${assistant} edit skills.`}</EmptyState>
          )}
        </Section>
      )}

      <Section title="Runtime" hint="Crashes of Hermes and the app, from the Windows event log">
        <RuntimeCard health={data} />
      </Section>

      <Section title="Proposals" count={data.proposals.filter((p) => !p.status || p.status === "open").length} hint="Weekly review">
        <p className="mb-2 text-callout text-fg-2">Approval asks {assistant} to apply the reviewed change. A later edit alone does not prove it helped.</p>
        {data.review?.source === "unavailable" ? <p role="alert" className="mb-3 text-warn">The current queue could not be verified. Decisions are paused.</p> : null}
        {data.review && data.review.unmatchedApproved + data.review.unmatchedDismissed > 0 ? <p className="mb-3 text-caption text-fg-2">Outside this queue · {data.review.unmatchedApproved} approved · {data.review.unmatchedDismissed} dismissed</p> : null}
        <Proposals items={data.proposals} onSendToChief={onSendToChief} onDecided={reload} />
      </Section>
    </div>
  );
}

export function displayDesk(desk: string, person?: Person) {
  return person ? splitTitle(person.name).name || person.name : desk;
}

export const skillAnchor = (key: string) => `skill-${key.replace(/[^\w-]/g, "-")}`;

export const SEVERITY: Record<string, string> = {
  danger: "border-danger/40 bg-danger/6",
  warn: "border-warn/30 bg-warn/5",
  info: "border-line bg-card",
};
export const SEVERITY_DOT: Record<string, string> = { danger: "bg-danger", warn: "bg-warn", info: "bg-fg-3" };

export const VERDICT: Record<string, string> = {
  helped: "bg-ok/15 text-ok",
  worse: "bg-danger/15 text-danger",
  "no clear change": "bg-fill-2 text-fg-2",
  confounded: "bg-warn/15 text-warn",
};

export const STATUS: Record<string, { label: string; tone: string }> = {
  applied: { label: "Unverified edit", tone: "bg-fill-2 text-fg-2" },
  conflict: { label: "Check revision", tone: "bg-warn/15 text-warn" },
  "edit observed": { label: "Edit observed", tone: "bg-fill-2 text-fg-2" },
  // Keys are the ledger's status strings; {name} is the chief's display name.
  "waiting on the chief": { label: "Waiting on {name}", tone: "bg-warn/15 text-warn" },
  "sent to the chief": { label: "Sent to {name}", tone: "bg-fill-2 text-fg-2" },
  dismissed: { label: "Dismissed", tone: "border border-line-2 text-fg-3" },
};
