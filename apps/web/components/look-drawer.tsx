"use client";

import { friendlyError } from "@/lib/request";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useId, useState, type KeyboardEvent, type ReactNode } from "react";
import { Streamdown } from "streamdown";

import { BotFace, faceProps } from "@/components/bot-face";
import { PencilIcon, ShieldAlertIcon, UserMinusIcon } from "@/components/icons";
import { AppearanceEditor } from "@/components/look/appearance-editor";
import { PetSprite } from "@/components/look/pet-sprite";
import { PersonaEditor } from "@/components/persona/persona-editor";
import { ModelPicker } from "@/components/fleet/model-picker";
import { NameEditor } from "@/components/persona/name-editor";
import { setAssistantTitle } from "@/lib/identity";
import { fleetApi } from "@/lib/fleet-client";
import { showToast } from "@/lib/toast-store";
import { ChiefPresence } from "@/components/presence";
import { Sheet } from "@/components/ui/sheet";
import { StatusPill } from "@/components/workforce-pane";
import { fetchPeek } from "@/lib/bridge";
import { EASE, SPRING } from "@/lib/motion";
import { splitTitle } from "@/lib/names";
import {
  formatBornDate,
  formatProbation,
  formatRoleType,
  hasMintDetails,
  probationTone,
  VAULT_LEVEL_DESCRIPTIONS,
  VAULT_LEVEL_LABELS,
  VAULT_LEVELS,
  type FaceLook,
  type HelperSetup,
  type Peek,
  type Person,
  type VaultLevel,
} from "@/lib/types";
import { LAYER } from "@/lib/layers";
import { btn } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/surface";

const TABS = ["Job", "Soul", "Memory", "Tools"] as const;
type Tab = (typeof TABS)[number];

/**
 * Look at one bot (VISUAL-OVERHAUL §5 #16). If the chief retires it while it is open, the drawer
 * says so and closes itself (§12).
 */
export function LookDrawer({
  person,
  onClose,
  full = false,
  retired = false,
}: {
  person: Person;
  onClose: () => void;
  full?: boolean;
  retired?: boolean;
}) {
  const [open, setOpen] = useState(true);
  useEffect(() => {
    if (!retired) return;
    const t = window.setTimeout(() => setOpen(false), 1800);
    return () => window.clearTimeout(t);
  }, [retired]);
  useEffect(() => {
    if (open) return;
    const t = window.setTimeout(onClose, 320);
    return () => window.clearTimeout(t);
  }, [open, onClose]);

  const { name, role } = splitTitle(person.name);
  // The drawer has no sheet title of its own: the bot's name heading names the dialog.
  const titleId = useId();
  return (
    <Sheet open={open} onClose={() => setOpen(false)} side={full ? "bottom" : "right"} tall={full} bare scope={full ? "viewport" : "container"} zIndex={LAYER.drawer} labelledBy={titleId}>
      <LookBody titleId={titleId} person={person} name={name || person.name} role={role || person.section} retired={retired} onClose={() => setOpen(false)} />
    </Sheet>
  );
}

function LookBody({ titleId, person, name, role, retired, onClose }: { titleId: string; person: Person; name: string; role: string; retired: boolean; onClose: () => void }) {
  const [tab, setTab] = useState<Tab>("Job");
  const tabsId = useId();
  // Arrow keys move along the tabs (and Home/End to either end), as in any tab list.
  const onTabKey = (e: KeyboardEvent<HTMLButtonElement>) => {
    const at = TABS.indexOf(tab);
    const next = e.key === "ArrowRight" ? at + 1 : e.key === "ArrowLeft" ? at - 1 : e.key === "Home" ? 0 : e.key === "End" ? TABS.length - 1 : null;
    if (next === null) return;
    e.preventDefault();
    const t = TABS[(next + TABS.length) % TABS.length];
    setTab(t);
    document.getElementById(`${tabsId}-${t}`)?.focus();
  };
  const [peek, setPeek] = useState<Peek | null>(null);
  const [editing, setEditing] = useState(false);
  const [reload, setReload] = useState(0);
  // The name and role as just saved (the roster catches up on its next snapshot).
  const [shown, setShown] = useState({ name, role });
  useEffect(() => setShown({ name, role }), [name, role]);
  const [renaming, setRenaming] = useState(false);
  const [restyling, setRestyling] = useState(false);
  // The look as just saved (the roster catches up on its next snapshot); undefined until then.
  const [savedLook, setSavedLook] = useState<FaceLook | null | undefined>(undefined);
  useEffect(() => setSavedLook(undefined), [person.look]);
  const shownPerson: Person = savedLook === undefined ? person : { ...person, look: savedLook };

  useEffect(() => {
    let alive = true;
    setPeek(null);
    setTab("Job");
    fetchPeek(person.id)
      .then((data) => {
        if (alive) setPeek(data);
      })
      .catch(() => {
        if (alive) setPeek({ ok: false });
      });
    return () => {
      alive = false;
    };
  }, [person.id, reload]);

  return (
    <div className="flex h-full flex-col">
      <div className="relative flex flex-col items-center px-5 pb-4 pt-3 text-center">
        {restyling ? (
          <button
            type="button"
            onClick={() => setRestyling(false)}
            className="press absolute left-3 top-2 min-h-11 rounded-full px-3 text-callout text-fg-2 hover:bg-fill-2 hover:text-fg"
          >
            Back
          </button>
        ) : !retired ? (
          <button
            type="button"
            onClick={() => {
              if (editing) setReload((n) => n + 1);
              setEditing((v) => !v);
            }}
            className="press absolute left-3 top-2 min-h-11 rounded-full px-3 text-callout text-fg-2 hover:bg-fill-2 hover:text-fg"
          >
            {editing ? "Done" : "Edit"}
          </button>
        ) : null}
        <button type="button" onClick={onClose} className="press absolute right-3 top-2 min-h-11 rounded-full px-3 text-callout text-fg-2 hover:bg-fill-2 hover:text-fg">
          Close
        </button>
        {restyling ? (
          // The editor shows the face itself: the header shrinks to a title so the options fit, on a phone too.
          <h2 id={titleId} className="flex min-h-11 items-center text-headline text-fg">
            {shown.name}&apos;s look
          </h2>
        ) : (
          <>
            <motion.div initial={{ scale: 0.8, opacity: 0 }} animate={{ scale: 1, opacity: 1, transition: SPRING.bouncy }} className={`relative my-3 ${retired ? "opacity-50 grayscale" : ""}`}>
              {person.isChief ? <ChiefPresence chief={shownPerson} size={84} mood={person.ring === "working" ? "working" : "online"} /> : <BotFace {...faceProps(shownPerson)} size={88} />}
              {person.pet ? <PetSprite pet={person.pet} size={34} className="absolute -bottom-1 -right-9" /> : null}
            </motion.div>
            {!retired && !editing ? (
              <button
                type="button"
                onClick={() => setRestyling(true)}
                className="press -mt-1 mb-2 min-h-8 rounded-full px-3 text-caption font-medium text-fg-3 hover:bg-fill-2 hover:text-fg [@media(hover:none)]:min-h-11"
              >
                Change look
              </button>
            ) : null}
            {renaming ? (
              <NameEditor
                profile={person.isChief ? "chief" : person.id}
                name={shown.name}
                role={shown.role}
                onCancel={() => setRenaming(false)}
                onSaved={(res) => {
                  setShown({ name: res.name, role: res.role });
                  setRenaming(false);
                  if (person.isChief) setAssistantTitle(res.title);
                  showToast({
                    title: `Now called ${res.name}`,
                    body: res.soul.startsWith("kept")
                      ? "Their description of who they are starts differently, so it was left as it is."
                      : res.soul === "updated"
                        ? "Their description of who they are uses the new name too."
                        : undefined,
                    tone: "ok",
                    icon: "check",
                  });
                }}
              />
            ) : (
              <>
                <div className="group flex items-center gap-1.5">
                  <h2 id={titleId} className="text-display text-fg">
                    {shown.name}
                  </h2>
                  {!retired ? (
                    <button
                      type="button"
                      aria-label={`Rename ${shown.name}`}
                      title="Rename"
                      onClick={() => setRenaming(true)}
                      className="press grid size-9 place-items-center rounded-full text-fg-3 hover:bg-fill-2 hover:text-fg [@media(hover:none)]:size-11"
                    >
                      <PencilIcon size={16} />
                    </button>
                  ) : null}
                </div>
                {shown.role ? <p className="mt-1 text-body text-fg-3">{shown.role}</p> : null}
              </>
            )}
            <div className="mt-3">
              <StatusPill person={person} />
            </div>
          </>
        )}
        <AnimatePresence>
          {retired ? (
            <motion.p
              role="status"
              className="mt-3 flex items-center gap-2 rounded-full border border-line-2 bg-card px-3 py-1.5 text-callout text-fg-2"
              initial={{ opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0, transition: { duration: 0.24, ease: EASE.enter } }}
            >
              <UserMinusIcon size={15} />
              {name} was retired
            </motion.p>
          ) : null}
        </AnimatePresence>
      </div>

      {restyling && !editing ? (
        <div className="min-h-0 flex-1 overflow-y-auto px-5 pb-8 pt-2">
          <AppearanceEditor
            person={shownPerson}
            onDone={(look) => {
              setSavedLook(look);
              setRestyling(false);
            }}
          />
        </div>
      ) : editing ? (
        <div className="min-h-0 flex-1 overflow-y-auto px-5 pb-8 pt-2">
          <PersonaEditor profile={person.id} name={name} />
        </div>
      ) : (
      <>
      <div className="px-4">
        <div className="flex gap-1 rounded-full border border-line bg-card p-1" role="tablist" aria-label="Details">
          {TABS.map((t) => (
            <button
              key={t}
              id={`${tabsId}-${t}`}
              type="button"
              role="tab"
              aria-selected={tab === t}
              aria-controls={`${tabsId}-panel`}
              tabIndex={tab === t ? 0 : -1}
              onClick={() => setTab(t)}
              onKeyDown={onTabKey}
              className={`press relative min-h-9 flex-1 rounded-full text-callout font-medium transition-colors duration-fast focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent [@media(hover:none)]:min-h-11 ${tab === t ? "text-fg" : "text-fg-3 hover:text-fg-2"}`}
            >
              {tab === t ? <motion.span layoutId={`look-tab-${person.id}`} className="absolute inset-0 rounded-full bg-fill-3" transition={SPRING.snappy} /> : null}
              <span className="relative">{t}</span>
            </button>
          ))}
        </div>
      </div>

      <div id={`${tabsId}-panel`} role="tabpanel" aria-labelledby={`${tabsId}-${tab}`} className="min-h-0 flex-1 overflow-y-auto px-5 pb-8 pt-4">
        <AnimatePresence mode="wait" initial={false}>
          <motion.div key={tab} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0, transition: { duration: 0.2, ease: EASE.enter } }} exit={{ opacity: 0, transition: { duration: 0.1 } }}>
            {!peek ? (
              <Skeleton lines={5} label="Reading" />
            ) : (
              <DrawerBody tab={tab} person={person} peek={peek} retired={retired} onRetired={onClose} onChanged={() => setReload((n) => n + 1)} />
            )}
          </motion.div>
        </AnimatePresence>
      </div>
      </>
      )}
    </div>
  );
}

function DrawerBody({
  tab,
  person,
  peek,
  retired,
  onRetired,
  onChanged,
}: {
  tab: Tab;
  person: Person;
  peek: Peek;
  retired: boolean;
  onRetired: () => void;
  onChanged: () => void;
}) {
  if (!peek.ok) return <p className="text-body text-fg-3">Couldn't read this bot's details.</p>;
  if (tab === "Job") {
    const job = peek.job;
    const rows: [string, string][] = [
      ["Status", person.ring === "working" ? "Working" : person.ring === "failed" ? "Blocked" : "Idle"],
      ["Current or last job", job?.title || person.jobTitle || "None"],
      ["Kanban", job?.kanbanStatus || "—"],
      ["Flavor", peek.flavor?.flavor || person.flavor || "—"],
    ];
    return (
      <div className="space-y-4">
        {retired ? null : (
          <ModelPicker
            profile={person.isChief ? "chief" : person.id}
            provider={peek.model?.provider || ""}
            model={peek.model?.default || ""}
            onChanged={onChanged}
          />
        )}
        <dl className="divide-y divide-line overflow-hidden rounded-card border border-line bg-card">
          {rows.map(([k, v]) => (
            <div key={k} className="flex gap-3 px-4 py-3">
              <dt className="w-32 shrink-0 text-callout text-fg-3">{k}</dt>
              <dd className="min-w-0 flex-1 wrap-break-word text-callout text-fg">{v}</dd>
            </div>
          ))}
        </dl>
        {peek.description ? <p className="whitespace-pre-wrap text-body text-fg-2">{peek.description}</p> : null}
        {peek.setup ? (
          <BirthFacts
            setup={peek.setup}
            profile={!person.isChief && !retired ? person.id : undefined}
            helperName={splitTitle(person.name).name || person.name}
            onChanged={!person.isChief && !retired ? onChanged : undefined}
          />
        ) : hasMintDetails(person) ? (
          <MintSummary person={person} />
        ) : null}
        {!person.isChief && !retired ? <RetireRow person={person} onRetired={onRetired} /> : null}
      </div>
    );
  }
  if (tab === "Soul") {
    return peek.soul ? <Streamdown className="chat-md text-body">{peek.soul}</Streamdown> : <p className="text-body text-fg-3">No SOUL.md yet.</p>;
  }
  if (tab === "Memory") {
    return (
      <div className="space-y-6">
        <section>
          <h3 className="mb-2 font-mono text-code text-fg-3">MEMORY.md</h3>
          {peek.memory ? <Streamdown className="chat-md text-body">{peek.memory}</Streamdown> : <p className="text-body text-fg-3">Empty.</p>}
        </section>
        {peek.userMemory ? (
          <section>
            <h3 className="mb-2 font-mono text-code text-fg-3">USER.md</h3>
            <Streamdown className="chat-md text-body">{peek.userMemory}</Streamdown>
          </section>
        ) : null}
      </div>
    );
  }
  return (
    <div className="space-y-5">
      <Chips title="Toolsets" items={peek.toolsets || []} />
      <Chips title="Skills" items={peek.skills || []} />
      {peek.setup && !retired ? <LeftOutTools profile={person.id} setup={peek.setup} onChanged={onChanged} /> : null}
      {!person.isChief && !retired && !peek.setup?.guards ? <GuardsRow profile={person.id} onChanged={onChanged} /> : null}
    </div>
  );
}

const VAULT: Record<string, string> = { none: "No access", read: "Read only", write: "Read and write" };

function probationPillClass(tone: "ok" | "warn" | "danger" | ""): string {
  if (tone === "ok") return "inline-flex items-center rounded-full bg-ok/15 px-2 py-0.5 text-caption font-medium text-ok";
  if (tone === "warn") return "inline-flex items-center rounded-full bg-warn/15 px-2 py-0.5 text-caption font-medium text-warn";
  if (tone === "danger") return "inline-flex items-center rounded-full bg-danger/15 px-2 py-0.5 text-caption font-medium text-danger";
  return "";
}

/** A role-pack helper's birth: its role, born date, probation (first job) and what it got. */
export function BirthFacts({
  setup,
  profile,
  helperName,
  onChanged,
}: {
  setup: HelperSetup;
  profile?: string;
  helperName?: string;
  onChanged?: () => void;
}) {
  const roleType = formatRoleType(setup.roleType, setup.roleLabel);
  const born = formatBornDate(setup.bornAt);
  const probation = formatProbation(setup.probation);
  const tone = probationTone(setup.probation);
  const firstJob = String(setup.firstJob || "").trim();
  const rows: [string, ReactNode][] = [
    ...(roleType ? [["Role type", roleType] as [string, ReactNode]] : []),
    ...(born ? [["Born", born] as [string, ReactNode]] : []),
    ...(probation ? [["Probation", <span key="probation" className={probationPillClass(tone)}>{probation}</span>] as [string, ReactNode]] : []),
    ...(firstJob ? [["First job", firstJob] as [string, ReactNode]] : []),
    ["Second Brain", VAULT[setup.vault] ?? "—"],
    ["Routine results", setup.reportTo === "chief" ? "To the chief; failures to you" : "To you"],
    ["Kept skills", setup.pinned.join(", ") || "—"],
  ];
  return (
    <section aria-label="Role pack" className="space-y-3">
      <dl className="divide-y divide-line overflow-hidden rounded-card border border-line bg-card">
        {rows.map(([k, v]) => (
          <div key={k} className="flex gap-3 px-4 py-3">
            <dt className="w-32 shrink-0 text-callout text-fg-3">{k}</dt>
            <dd className="min-w-0 flex-1 wrap-break-word text-callout text-fg">{v}</dd>
          </div>
        ))}
      </dl>
      {profile && onChanged ? <VaultAccessControl profile={profile} helperName={helperName} setup={setup} onChanged={onChanged} /> : null}
      {setup.acceptance.length ? (
        <ul className="list-disc space-y-1 pl-5 text-callout text-fg-2">
          {setup.acceptance.map((check) => (
            <li key={check}>{check}</li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}

/** Owner-confirmed Second Brain access control (None / Read / Write) for a role-pack helper. */
export function VaultAccessControl({
  profile,
  helperName,
  setup,
  onChanged,
}: {
  profile: string;
  helperName?: string;
  setup: HelperSetup;
  onChanged: () => void;
}) {
  const [draft, setDraft] = useState<{ profile: string; from: VaultLevel; to: VaultLevel } | null>(null);
  const [busy, setBusy] = useState(false);
  const [errState, setErrState] = useState<{ profile: string; from: VaultLevel; text: string } | null>(null);
  const current = setup.vault;
  const vaultConfigured = setup.vaultConfigured !== false;
  const pending = draft && draft.profile === profile && draft.from === current && draft.to !== current ? draft.to : null;
  const error = errState && errState.profile === profile && errState.from === current ? errState.text : "";
  const selected = pending ?? current;
  const who = helperName ? `${helperName}'s` : "this helper's";

  const selectLevel = (next: VaultLevel) => {
    if (busy) return;
    if (!vaultConfigured && next !== "none") return;
    setErrState(null);
    setDraft(next === current ? null : { profile, from: current, to: next });
  };

  const onRadioKey = (e: KeyboardEvent<HTMLButtonElement>) => {
    const enabled = VAULT_LEVELS.filter((lvl) => vaultConfigured || lvl === "none");
    if (enabled.length <= 1) return;
    const at = enabled.indexOf(selected);
    let next = -1;
    if (e.key === "ArrowRight" || e.key === "ArrowDown") next = (at + 1) % enabled.length;
    else if (e.key === "ArrowLeft" || e.key === "ArrowUp") next = (at - 1 + enabled.length) % enabled.length;
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = enabled.length - 1;
    if (next < 0) return;
    e.preventDefault();
    const target = enabled[next];
    selectLevel(target);
    const radios = e.currentTarget.closest('[role="radiogroup"]')?.querySelectorAll<HTMLElement>('[role="radio"]:not([disabled])');
    radios?.[next]?.focus();
  };

  const terminalStaysOff = pending === "write" && setup.toolsOff.some((t) => t.toolset === "terminal" && t.off);

  return (
    <div className="space-y-2.5 rounded-card border border-line bg-card px-4 py-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="text-callout font-medium text-fg">Second Brain access</p>
        <p className="text-caption text-fg-3">{VAULT[current] ?? "No access"}</p>
      </div>
      <div role="radiogroup" aria-label="Second Brain access" className="flex gap-1 rounded-full bg-well p-1">
        {VAULT_LEVELS.map((level) => {
          const active = selected === level;
          const disabled = busy || (!vaultConfigured && level !== "none");
          return (
            <button
              key={level}
              type="button"
              role="radio"
              aria-checked={active}
              tabIndex={active ? 0 : -1}
              disabled={disabled}
              onKeyDown={onRadioKey}
              onClick={() => selectLevel(level)}
              className={`press min-h-11 flex-1 rounded-full px-3 text-callout font-medium transition-colors duration-fast disabled:cursor-not-allowed disabled:opacity-50 ${
                active ? "bg-raised text-fg shadow-[var(--elev-1),inset_0_0_0_1px_var(--line-2)]" : "text-fg-3 hover:text-fg-2"
              }`}
            >
              {VAULT_LEVEL_LABELS[level]}
            </button>
          );
        })}
      </div>
      {!vaultConfigured ? (
        <p className="text-caption text-fg-3">Set up your Second Brain first before giving this helper Read or Write access.</p>
      ) : current === "none" && (setup.vaultAsked === "read" || setup.vaultAsked === "write") && !pending ? (
        <p className="text-caption text-fg-3">
          Asked for {VAULT_LEVEL_LABELS[setup.vaultAsked]} when created; stays at None until you confirm.
        </p>
      ) : null}
      {pending && pending !== current ? (
        <div role="region" aria-label="Confirm Second Brain access change" className="space-y-2.5 rounded-card border border-line-2 bg-canvas px-3.5 py-3">
          <p className="text-callout font-medium text-fg">
            Change {who} Second Brain access from {VAULT_LEVEL_LABELS[current]} to {VAULT_LEVEL_LABELS[pending]}?
          </p>
          <p className="text-callout text-fg-2">{VAULT_LEVEL_DESCRIPTIONS[pending]}</p>
          {terminalStaysOff ? (
            <p className="text-caption text-fg-3">Its terminal stays off unless you add it back under Tools.</p>
          ) : null}
          {error ? (
            <p role="alert" className="text-callout text-danger">
              {error}
            </p>
          ) : null}
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={busy}
              className={btn("primary", "md")}
              onClick={async () => {
                setBusy(true);
                setErrState(null);
                try {
                  const res = await fleetApi.setVault(profile, pending, true);
                  if (!res.ok) throw new Error(res.error || "Couldn't change Second Brain access.");
                  setDraft(null);
                  showToast({
                    title: "Second Brain access updated",
                    body: `${helperName || "Helper"}: ${VAULT_LEVEL_LABELS[pending]}`,
                    tone: "ok",
                    icon: "check",
                  });
                  onChanged();
                } catch (e) {
                  setErrState({ profile, from: current, text: friendlyError(e, "Couldn't change Second Brain access.") });
                } finally {
                  setBusy(false);
                }
              }}
            >
              {busy ? "Saving…" : "Confirm"}
            </button>
            <button
              type="button"
              disabled={busy}
              className={btn("secondary", "md")}
              onClick={() => {
                setDraft(null);
                setErrState(null);
              }}
            >
              Cancel
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}

/** Fallback when a helper carries mint-record roster metadata without a full setup payload. */
function MintSummary({ person }: { person: Person }) {
  const roleType = formatRoleType(person.roleType, person.roleLabel);
  const born = formatBornDate(person.bornAt);
  const probation = formatProbation(person.probation);
  const tone = probationTone(person.probation);
  const rows: [string, ReactNode][] = [
    ...(roleType ? [["Role type", roleType] as [string, ReactNode]] : []),
    ...(born ? [["Born", born] as [string, ReactNode]] : []),
    ...(probation ? [["Probation", <span key="probation" className={probationPillClass(tone)}>{probation}</span>] as [string, ReactNode]] : []),
  ];
  if (!rows.length) return null;
  return (
    <section aria-label="Role pack" className="space-y-2">
      <dl className="divide-y divide-line overflow-hidden rounded-card border border-line bg-card">
        {rows.map(([k, v]) => (
          <div key={k} className="flex gap-3 px-4 py-3">
            <dt className="w-32 shrink-0 text-callout text-fg-3">{k}</dt>
            <dd className="min-w-0 flex-1 wrap-break-word text-callout text-fg">{v}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

/** The tools a helper's role left out; the owner adds any back (or leaves it out again). Approvals don't change. */
export function LeftOutTools({ profile, setup, onChanged }: { profile: string; setup: HelperSetup; onChanged: () => void }) {
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  if (!setup.toolsOff.length) return null;
  return (
    <section>
      <h3 className="mb-2 text-callout font-medium text-fg-2">Left out for its role</h3>
      <ul className="space-y-1.5">
        {setup.toolsOff.map((t) => (
          <li key={t.toolset} className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-line bg-card px-3 py-2">
            <span className="text-callout text-fg">
              {t.label} <span className="text-fg-3">{t.off ? "· left out" : "· added back"}</span>
            </span>
            {t.locked && t.off ? null : (
              <button
                type="button"
                disabled={busy !== ""}
                className={btn("secondary", "sm")}
                onClick={async () => {
                  setBusy(t.toolset);
                  setError("");
                  try {
                    const res = await fleetApi.setTool(profile, t.toolset, t.off);
                    if (!res.ok) throw new Error(res.error || "Couldn't change it.");
                    onChanged();
                  } catch (e) {
                    setError(friendlyError(e, "Couldn't change it."));
                  } finally {
                    setBusy("");
                  }
                }}
              >
                {busy === t.toolset ? "Saving…" : t.off ? "Add back" : "Leave out"}
              </button>
            )}
            {t.warning ? (
              <p className="flex w-full items-start gap-2 text-callout text-warn">
                <ShieldAlertIcon size={16} className="mt-0.5 shrink-0" />
                <span>{t.warning}</span>
              </p>
            ) : null}
          </li>
        ))}
      </ul>
      {error ? (
        <p role="alert" className="mt-2 text-callout text-danger">
          {error}
        </p>
      ) : null}
    </section>
  );
}

/** A helper made before role packs: the owner can turn on the app's mail and routine guards in its own runs. */
export function GuardsRow({ profile, onChanged }: { profile: string; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <section className="space-y-2 rounded-card border border-line-2 bg-card px-3 py-3">
      <p className="text-callout text-fg">
        Ask before it sends mail or schedules a job that leaves the app, like the chief does. A job of its own that sends mail will then wait for you.
      </p>
      {error ? (
        <p role="alert" className="text-callout text-danger">
          {error}
        </p>
      ) : null}
      <button
        type="button"
        disabled={busy}
        className={btn("secondary", "md")}
        onClick={async () => {
          setBusy(true);
          setError("");
          try {
            const res = await fleetApi.turnOnGuards(profile);
            if (!res.ok) throw new Error(res.error || "Couldn't turn them on.");
            onChanged();
          } catch (e) {
            setError(friendlyError(e, "Couldn't turn them on."));
          } finally {
            setBusy(false);
          }
        }}
      >
        {busy ? "Turning on…" : "Turn on the app's guards"}
      </button>
    </section>
  );
}

/** Retire (unmint): archived, removed from the team, restorable from Fleet → Team. Always confirmed first. */
function RetireRow({ person, onRetired }: { person: Person; onRetired: () => void }) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const { name } = splitTitle(person.name);
  const who = name || person.name;
  if (!asking) {
    return (
      <button type="button" onClick={() => setAsking(true)} className={btn("secondary", "md")}>
        Retire {who}…
      </button>
    );
  }
  return (
    <div className="space-y-2 rounded-card border border-line-2 bg-card px-3 py-3">
      <p className="text-callout text-fg">
        Retire {who}? Their identity, memory and skills are kept in an archive and they leave the team. You can bring them back any time from Team &amp; Routines.
      </p>
      {person.ring === "working" ? <p className="text-callout text-warn">{who} is working on a task right now. Retire them once it&apos;s done.</p> : null}
      {error ? (
        <p role="alert" className="text-callout text-danger">
          {error}
        </p>
      ) : null}
      <div className="flex gap-2">
        <button
          type="button"
          disabled={busy || person.ring === "working"}
          onClick={async () => {
            setBusy(true);
            setError("");
            try {
              const res = await fleetApi.retire(person.id);
              if (!res.ok) throw new Error(res.error || "Couldn't retire.");
              showToast({ title: `${who} was retired`, body: "Bring them back from Team & Routines.", tone: "ok", icon: "user-minus" });
              onRetired();
            } catch (e) {
              setError(friendlyError(e, "Couldn't retire."));
            } finally {
              setBusy(false);
            }
          }}
          className={btn("danger", "md")}
        >
          {busy ? "Retiring…" : `Retire ${who}`}
        </button>
        <button type="button" disabled={busy} onClick={() => setAsking(false)} className={btn("secondary", "md")}>
          Keep {who}
        </button>
      </div>
    </div>
  );
}

function Chips({ title, items }: { title: string; items: string[] }) {
  return (
    <section>
      <h3 className="mb-2 text-callout font-medium text-fg-2">
        {title} <span className="text-fg-3">{items.length}</span>
      </h3>
      {items.length ? (
        <div className="flex flex-wrap gap-1.5">
          {items.map((item, i) => (
            <motion.span
              key={item}
              className="rounded-chip border border-line-2 bg-card px-2 py-1 font-mono text-code text-fg-2"
              initial={{ opacity: 0, y: 4 }}
              animate={{ opacity: 1, y: 0, transition: { delay: Math.min(i, 12) * 0.02, duration: 0.2 } }}
            >
              {item}
            </motion.span>
          ))}
        </div>
      ) : (
        <p className="text-callout text-fg-3">—</p>
      )}
    </section>
  );
}
