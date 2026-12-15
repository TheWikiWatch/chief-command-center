"use client";

import { friendlyError } from "@/lib/request";
import { useCallback, useEffect, useId, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

import { BotFace, faceProps } from "@/components/bot-face";
import { RolePackStarterPicker } from "@/components/fleet/fleet-side";
import { RoutinesTab } from "@/components/fleet/routines-tab";
import { CircleAlertIcon, CircleCheckIcon, PlusIcon, UsersIcon } from "@/components/icons";
import { Segmented } from "@/components/ui/controls";
import { Sheet } from "@/components/ui/sheet";
import { fleetApi, type Archive, type Worker } from "@/lib/fleet-client";
import { useAssistantName } from "@/lib/identity";
import { splitTitle } from "@/lib/names";
import { OPEN_TEAM_EVENT, type TeamTab } from "@/lib/settings-nav";
import { formatBornDate, formatProbation, formatRoleType, probationTone, type Person, type Probation } from "@/lib/types";
import { field } from "@/components/ui/field";
import { btn } from "@/components/ui/button";
import { SkeletonRows } from "@/components/ui/surface";

const TAB_KEY = "chief-team-tab";

/**
 * Fleet → Team & Routines. Team: ask the chief for a new specialist (it interviews, drafts a SOUL and waits
 * for your sign-off before minting), and the retired bots, which can be restored or removed for good.
 * Routines: every scheduled routine, for the chief and every bot.
 */
export function TeamButton({ phone }: { phone: boolean }) {
  // No tab: the sheet opens on the one used last.
  const open = () => window.dispatchEvent(new CustomEvent(OPEN_TEAM_EVENT));
  return phone ? (
    <button type="button" aria-label="Team & Routines" title="Team & Routines" onClick={open} className="press grid size-11 shrink-0 place-items-center rounded-full text-fg-2 hover:bg-fill-2 hover:text-fg">
      <UsersIcon size={19} />
    </button>
  ) : (
    <button
      type="button"
      onClick={open}
      className="press flex min-h-11 items-center gap-2 rounded-full border border-line-2 bg-pane/90 px-4 text-callout font-medium text-fg shadow-e3 backdrop-blur-sm hover:border-line-3"
    >
      <UsersIcon size={17} />
      Team &amp; Routines
    </button>
  );
}

/**
 * The sheet itself, mounted once by the shell so `openTeam()` works from anywhere (a routine card's Manage in the
 * chat, the palette), not only while the Fleet pane and its button are on screen.
 */
export function TeamSheet({ phone, people = [], onAskChief }: { phone: boolean; people?: Person[]; onAskChief: (text: string) => Promise<void> }) {
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState<TeamTab>("team");
  const [mounted, setMounted] = useState(false);
  useEffect(() => {
    setMounted(true);
    try {
      if (localStorage.getItem(TAB_KEY) === "routines") setTab("routines");
    } catch {
      /* private mode */
    }
  }, []);
  useEffect(() => {
    const onOpen = (e: Event) => {
      const next = (e as CustomEvent<{ tab?: TeamTab }>).detail?.tab;
      if (next) changeTab(next);
      setOpen(true);
    };
    window.addEventListener(OPEN_TEAM_EVENT, onOpen);
    return () => window.removeEventListener(OPEN_TEAM_EVENT, onOpen);
  }, []);
  function changeTab(next: TeamTab) {
    setTab(next);
    try {
      localStorage.setItem(TAB_KEY, next);
    } catch {
      /* private mode */
    }
  }
  return (
    <>
      {/* The sheet goes to the body so it covers the whole window, whatever layer the shell renders it in. */}
      {!mounted
        ? null
        : createPortal(
            <Sheet
              open={open}
              onClose={() => setOpen(false)}
              title="Team & Routines"
              subtitle={tab === "team" ? "Your specialists, new and retired." : "Scheduled work, run by any bot."}
              side={phone ? "bottom" : "right"}
              tall
              wide
            >
              <div className="px-4 pt-1">
                <Segmented
                  label="Team or routines"
                  value={tab}
                  options={[
                    ["team", "Team"],
                    ["routines", "Routines"],
                  ]}
                  onChange={changeTab}
                />
              </div>
              {tab === "team" ? (
                <TeamBody
                  people={people}
                  onAskChief={async (text) => {
                    await onAskChief(text);
                    setOpen(false);
                  }}
                />
              ) : (
                <RoutinesTab people={people} />
              )}
            </Sheet>,
            document.body,
          )}
    </>
  );
}

type TeamMember = {
  id: string;
  name: string;
  person?: Person;
  roleType?: string;
  roleLabel?: string;
  bornAt?: number | null;
  probation?: Probation;
};

function probationBadgeClass(tone: "ok" | "warn" | "danger" | ""): string {
  if (tone === "ok") return "inline-flex items-center rounded-full bg-ok/15 px-2 py-0.5 text-caption font-medium text-ok";
  if (tone === "warn") return "inline-flex items-center rounded-full bg-warn/15 px-2 py-0.5 text-caption font-medium text-warn";
  if (tone === "danger") return "inline-flex items-center rounded-full bg-danger/15 px-2 py-0.5 text-caption font-medium text-danger";
  return "";
}

export function TeamBody({ people = [], onAskChief }: { people?: Person[]; onAskChief: (text: string) => Promise<void> }) {
  const assistant = useAssistantName();
  const fieldId = useId();
  const [need, setNeed] = useState("");
  const [asking, setAsking] = useState(false);
  const [workers, setWorkers] = useState<Worker[] | null>(null);
  const [archives, setArchives] = useState<Archive[] | null>(null);
  const [busyId, setBusyId] = useState("");
  const [confirmRemove, setConfirmRemove] = useState("");
  const [confirmRestore, setConfirmRestore] = useState("");
  const [note, setNote] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  const load = useCallback(() => {
    fleetApi
      .roster()
      .then((r) => {
        if (r.ok) {
          setWorkers(Array.isArray(r.workers) ? r.workers : []);
          setArchives(r.archives);
        } else {
          setNote({ tone: "error", text: r.error || "Couldn't read the team." });
        }
      })
      .catch((e: unknown) => setNote({ tone: "error", text: friendlyError(e, "Couldn't read the team.") }));
  }, []);
  useEffect(load, [load]);

  const activePeople = people.filter((p) => !p.isChief);
  const workersById = new Map((workers ?? []).map((w) => [w.id, w]));
  const roster: TeamMember[] = activePeople.length
    ? activePeople.map((p) => {
        const w = workersById.get(p.id);
        return {
          id: p.id,
          name: p.name,
          person: p,
          roleType: p.roleType || w?.roleType,
          roleLabel: p.roleLabel,
          bornAt: p.bornAt,
          probation: p.probation || w?.probation,
        };
      })
    : (workers ?? []).map((w) => ({
        id: w.id,
        name: w.title || w.id,
        roleType: w.roleType,
        probation: w.probation,
      }));

  async function act(id: string, fn: () => Promise<{ ok: boolean; error?: string }>, done: string) {
    setBusyId(id);
    setNote(null);
    try {
      const res = await fn();
      setNote(res.ok ? { tone: "ok", text: done } : { tone: "error", text: res.error || "That didn't work." });
      load();
    } catch (e) {
      setNote({ tone: "error", text: friendlyError(e, "That didn't work.") });
    } finally {
      setBusyId("");
      setConfirmRemove("");
      setConfirmRestore("");
    }
  }

  async function askChief(prompt: string, clearNeed = false) {
    setAsking(true);
    setNote(null);
    try {
      await onAskChief(prompt);
      if (clearNeed) setNeed("");
    } catch (e) {
      setNote({ tone: "error", text: friendlyError(e, `Couldn't reach ${assistant}.`) });
    } finally {
      setAsking(false);
    }
  }

  return (
    <div className="space-y-6 px-4 pb-10 pt-3">
      <section className="space-y-3">
        <h3 className="flex items-center gap-2 text-body font-medium text-fg">
          <PlusIcon size={16} className="text-fg-3" />
          Propose a specialist
        </h3>
        <p className="text-callout text-fg-3">
          Pick a role pack or describe the recurring work. {assistant} will ask a few questions and show you a draft before creating the bot.
          New bots can inherit your model provider access, and can read your Second Brain (writing to it only if you tick it when you approve). Their requests may use paid credits.
        </p>
        <div className="space-y-1.5">
          <p className="text-caption font-medium text-fg-2">Start from a role pack</p>
          <RolePackStarterPicker
            disabled={asking}
            columns="responsive"
            onPick={(starter) => void askChief(starter.ask)}
          />
        </div>
        <div className="space-y-2">
          <p className="text-caption font-medium text-fg-2">Or describe the job yourself</p>
          <label htmlFor={fieldId} className="sr-only">
            What should the new specialist do?
          </label>
          <textarea
            id={fieldId}
            rows={3}
            value={need}
            onChange={(e) => setNeed(e.target.value)}
            placeholder="e.g. Keep an eye on my supplier invoices and flag anything odd"
            className={field({ extra: "w-full resize-none py-2" })}
          />
          <button
            type="button"
            disabled={!need.trim() || asking}
            onClick={() =>
              void askChief(
                `I'd like a new specialist for this. ${need.trim()}\n\nPlease use your fleet-builder skill. Interview me (role type, what it's for and not for, how we'll know its work is done, its first job), then show me the draft SOUL, provider, possible costs and its Second Brain access for approval before you mint anything.`,
                true,
              )
            }
            className={btn("primary", "md", "w-full")}
          >
            {asking ? "Sending…" : `Ask ${assistant}`}
          </button>
        </div>
      </section>

      {roster.length ? (
        <section className="space-y-2">
          <h3 className="flex items-center gap-2 text-body font-medium text-fg">
            On the team <span className="text-callout font-normal text-fg-3">{roster.length}</span>
          </h3>
          <ul aria-label="On the team" className="divide-y divide-line overflow-hidden rounded-card border border-line bg-card">
            {roster.map((member) => {
              const { name, role } = splitTitle(member.name);
              const roleType = formatRoleType(member.roleType, member.roleLabel);
              const born = formatBornDate(member.bornAt);
              const probation = formatProbation(member.probation);
              const tone = probationTone(member.probation);
              const subtitle = role && role.toLowerCase() !== roleType.toLowerCase() ? role : "";
              return (
                <li key={member.id} className="flex items-start gap-3 px-3 py-3">
                  {member.person ? <BotFace {...faceProps(member.person)} size={32} still /> : null}
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                      <p className="truncate text-body font-medium text-fg">{name || member.name}</p>
                      {roleType ? (
                        <span className="rounded-chip border border-line-2 bg-pane px-2 py-0.5 text-caption text-fg-2">
                          {roleType}
                        </span>
                      ) : null}
                      {probation ? <span className={probationBadgeClass(tone)}>{probation}</span> : null}
                    </div>
                    {subtitle ? <p className="truncate text-caption text-fg-3">{subtitle}</p> : null}
                    {born ? <p className="text-caption text-fg-3">Born {born}</p> : null}
                  </div>
                </li>
              );
            })}
          </ul>
        </section>
      ) : null}

      <section className="space-y-2">
        <h3 className="text-body font-medium text-fg">Retired</h3>
        {archives === null ? <SkeletonRows rows={2} label="Loading retired bots" /> : null}
        {archives && !archives.length ? <p className="text-callout text-fg-3">No retired bots. A retired bot is archived (its identity, memory and skills) and can be brought back.</p> : null}
        {archives?.length ? (
          <ul className="divide-y divide-line overflow-hidden rounded-card border border-line">
            {archives.map((a) => (
              <li key={a.id} className="space-y-2 px-3 py-3">
                <div className="flex items-start gap-3">
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-body text-fg">{a.title}</p>
                    <p className="text-caption text-fg-3">Retired {new Date(a.retired_at).toLocaleDateString()}</p>
                  </div>
                  <Small disabled={!!busyId} onClick={() => { setConfirmRemove(""); setConfirmRestore(a.id); }}>
                    {busyId === a.id ? "Working…" : "Restore"}
                  </Small>
                  <Small subtle disabled={!!busyId} onClick={() => { setConfirmRestore(""); setConfirmRemove(confirmRemove === a.id ? "" : a.id); }}>
                    Remove…
                  </Small>
                </div>
                {confirmRestore === a.id ? (
                  <div className="space-y-2 rounded-card border border-line px-3 py-2">
                    <p className="break-words text-callout text-fg">Restoring {a.title} can share your current credentials for {a.model?.provider || "the archived model provider"}. Requests may use paid credits.</p>
                    <div className="flex flex-wrap gap-2">
                      <Small disabled={!!busyId} onClick={() => void act(a.id, () => fleetApi.restore(a.id), `${a.title} is back on the team.`)}>Confirm restore</Small>
                      <Small subtle disabled={!!busyId} onClick={() => setConfirmRestore("")}>Cancel</Small>
                    </div>
                  </div>
                ) : null}
                {confirmRemove === a.id ? (
                  <div className="space-y-2 rounded-card border border-danger/30 bg-danger/6 px-3 py-2">
                    <p className="text-callout text-fg">Remove {a.title}&apos;s archive for good? Its identity, memory and history can&apos;t be brought back after this.</p>
                    <div className="flex gap-2">
                      <Small danger disabled={!!busyId} onClick={() => void act(a.id, () => fleetApi.removeArchive(a.id), `${a.title}'s archive was removed.`)}>
                        Remove for good
                      </Small>
                      <Small subtle onClick={() => setConfirmRemove("")}>
                        Keep it
                      </Small>
                    </div>
                  </div>
                ) : null}
              </li>
            ))}
          </ul>
        ) : null}
      </section>
      {note ? <Note tone={note.tone}>{note.text}</Note> : null}
    </div>
  );
}

function Small({ children, onClick, disabled, subtle, danger }: { children: ReactNode; onClick: () => void; disabled?: boolean; subtle?: boolean; danger?: boolean }) {
  return (
    <button type="button" disabled={disabled} onClick={onClick} className={btn(danger ? "danger" : subtle ? "secondary" : "primary", "sm", "shrink-0 [@media(hover:none)]:min-h-11")}>
      {children}
    </button>
  );
}

function Note({ tone, children }: { tone: "ok" | "error"; children: ReactNode }) {
  const Icon = tone === "ok" ? CircleCheckIcon : CircleAlertIcon;
  return (
    <p role={tone === "error" ? "alert" : "status"} className={`flex items-start gap-2 text-callout ${tone === "error" ? "text-danger" : "text-fg-2"}`}>
      <Icon className={`mt-0.5 size-4 shrink-0 ${tone === "ok" ? "text-ok" : ""}`} />
      <span>{children}</span>
    </p>
  );
}
