"use client";

import { AnimatePresence, motion } from "motion/react";
import { useEffect, useId, useRef, useState } from "react";

import {
  BookOpenIcon,
  BotIcon,
  ChevronDownIcon,
  ChevronRightIcon,
  ClockIcon,
  FileTextIcon,
  ListChecksIcon,
  MailIcon,
  PlugIcon,
  ShieldAlertIcon,
  SparklesIcon,
  TerminalIcon,
  WrenchIcon,
} from "@/components/icons";
import { field } from "@/components/ui/field";
import { HoldButton } from "@/components/ui/hold-button";
import { Sheet } from "@/components/ui/sheet";
import { revealCommand } from "@/lib/command-display";
import { useAssistantName } from "@/lib/identity";
import { approvalChoices, chiefAction, mailAction, type MailAction } from "@/lib/mail-approval";
import { parseMintApproval, type MintApproval, type MintVaultLevel } from "@/lib/mint-approval";
import { SPRING } from "@/lib/motion";
import type { ApprovalChoice, ExecApproval } from "@/lib/types";
import { LAYER } from "@/lib/layers";

/**
 * Approval arrives as a sheet over the thread (VISUAL-OVERHAUL §3.2, §5 #9). "Always allow" is
 * press-and-hold. Minimize keeps it one tap away as a pill above the composer.
 *
 * Nothing the bot writes may hide what runs: a mail action shows its email and then the exact call, and every command
 * is shown with hidden characters and padding made visible (lib/command-display.ts).
 */
export function ApprovalSheet({
  approval,
  minimized,
  resolving,
  error,
  onMinimize,
  onExpand,
  onChoose,
}: {
  approval: ExecApproval | null | undefined;
  minimized: boolean;
  resolving: boolean;
  error: string;
  onMinimize: () => void;
  onExpand: () => void;
  /** `reason` goes with a "deny" when the owner wrote one: the chief is told why, so it can try another way. */
  onChoose: (choice: ApprovalChoice, reason?: string) => void;
}) {
  const assistant = useAssistantName();
  // A mail action (mail_guard.py) shows who it goes to and what it says, not a command line.
  const mail = approval ? mailAction(approval) : null;
  // A fleet or routine change the bridge asks about (fleet.py, routines.py): its own description, not a command.
  const action = approval && !mail ? chiefAction(approval) : null;
  // A structured `fleet-mint` sheet from `_mint_sheet`: scannable summary + collapsible verbatim SOUL, fallback to plain text.
  const mint = approval && !mail && action ? parseMintApproval(approval) : null;
  // "Always allow" is offered only where it means something bounded (never for a mail call the guard couldn't read,
  // nor for a fleet or routine request, whose rule covers only that one request).
  const { once, session, always, deny } = approval ? approvalChoices(approval) : {};
  return (
    <>
      <Sheet
        open={!!approval && !minimized}
        onClose={onMinimize}
        closeLabel="Minimize"
        scope="container"
        zIndex={LAYER.paneSheet}
        title={!once ? "Review request" : mail ? mail.title : action ? action.title : "Command approval required"}
        subtitle={!once ? (deny ? "Denial only" : "Waiting for request ID") : mail ? `${assistant} wants to ${mail.what.charAt(0).toLowerCase()}${mail.what.slice(1)}` : action ? `${assistant} asks before it does this` : `${assistant} wants to run this on your PC`}
        className="approval-glow"
      >
        {approval ? (
          <div className="space-y-4 px-4 pb-5">
            {mail ? <MailPreview mail={mail} /> : null}
            {action ? (
              mint ? (
                <MintApprovalCard key={approval.requestId} mint={mint} />
              ) : (
                <div className="rounded-card border border-warn/25 bg-canvas">
                  <p className="max-h-64 overflow-auto px-3 py-2.5 text-callout whitespace-pre-wrap text-fg">{revealCommand(action.text).text}</p>
                  {action.writesNotes ? (
                    <p className="flex items-start gap-2 border-t border-warn/25 px-3 py-2.5 text-callout text-warn">
                      <ShieldAlertIcon size={16} className="mt-0.5 shrink-0" />
                      <span>This bot can change notes in your Second Brain. Approve only if that is its job.</span>
                    </p>
                  ) : null}
                </div>
              )
            ) : mail && !mail.exact ? null : (
              <ExactCommand label={mail ? "Exact call" : "Command"} command={mail ? mail.exact : approval.command || "Pending command"} />
            )}
            {approval.reason && !mail && !action ? (
              <p className="flex items-start gap-2 text-callout text-warn">
                <ShieldAlertIcon size={16} className="mt-0.5 shrink-0" />
                <span>{approval.reason}</span>
              </p>
            ) : null}
            {error ? (
              <p role="alert" className="text-callout text-danger">
                {error}
              </p>
            ) : null}
            {!once ? (
              <p role="status" className="rounded-ctl border border-warn/25 bg-warn/6 px-3 py-2 text-callout text-fg">
                {deny ? "This request can only be denied. Ask for a new request if you want to proceed." : "This request is missing its ID. Wait for an updated request."}
              </p>
            ) : null}
            <div className={once ? "grid grid-cols-2 gap-2" : "grid gap-2"}>
              {once ? <button type="button" className="approve-once press" disabled={resolving} onClick={() => onChoose("once")}>
                Allow once
              </button> : null}
              {session ? (
                <button type="button" className="approve-session press" disabled={resolving} onClick={() => onChoose("session")}>
                  Allow for now
                </button>
              ) : null}
              {always ? (
                // One per request: a confirmation asked for one approval must never carry over to the next.
                <HoldButton
                  key={approval.requestId}
                  className="approve-always"
                  armedClassName="approve-always-armed"
                  disabled={resolving}
                  ariaLabel="Always allow (press and hold)"
                  holdingLabel="Keep holding…"
                  confirmLabel="Yes, always allow"
                  onConfirm={() => onChoose("always")}
                >
                  Always allow
                </HoldButton>
              ) : null}
              <button type="button" className="approve-deny press" disabled={resolving || !deny} onClick={() => onChoose("deny")}>
                Deny
              </button>
            </div>
            {deny ? <DenyReason key={`why-${approval.requestId}`} assistant={assistant} disabled={resolving} onDeny={(why) => onChoose("deny", why)} /> : null}
            {always ? (
              <p className="text-caption text-fg-3">
                {mail ? `Press and hold “Always allow” to let your bots ${mail.always} from now on.` : "Press and hold “Always allow” to trust this command pattern from now on."}
              </p>
            ) : mail && once && mail.always === null ? (
              <p className="text-caption text-fg-3">This couldn’t be read exactly, so it can only be allowed once. Check the exact call above.</p>
            ) : null}
          </div>
        ) : null}
      </Sheet>
      <AnimatePresence>
        {approval && minimized ? (
          <motion.button
            key="approval-mini"
            type="button"
            onClick={onExpand}
            className="press mx-3 mb-2 flex min-h-11 items-center gap-2 rounded-full border border-warn/40 bg-warn/10 px-4 text-callout font-medium text-warn"
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0, transition: SPRING.bouncy }}
            exit={{ opacity: 0, y: 8, transition: { duration: 0.14 } }}
          >
            <span className="relative flex h-2.5 w-2.5">
              <span className="absolute inset-0 animate-ping rounded-full bg-warn opacity-70 motion-reduce:animate-none" />
              <span className="relative h-2.5 w-2.5 rounded-full bg-warn" />
            </span>
            Approval needed · Review
          </motion.button>
        ) : null}
      </AnimatePresence>
    </>
  );
}

/** A quiet way to deny with a word on why ("use the other folder"), one step away from the plain Deny. */
function DenyReason({ assistant, disabled, onDeny }: { assistant: string; disabled: boolean; onDeny: (reason: string) => void }) {
  const [open, setOpen] = useState(false);
  const [why, setWhy] = useState("");
  const said = why.trim();
  // The button that opened it is gone: the keyboard goes to the box it opened.
  const box = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (open) box.current?.focus();
  }, [open]);
  if (!open) {
    return (
      <button type="button" className="press -my-1 min-h-11 text-callout text-fg-2 underline underline-offset-2 hover:text-fg" disabled={disabled} onClick={() => setOpen(true)}>
        Deny and say why
      </button>
    );
  }
  return (
    // Not a form: the sheet sits inside the chat's own, and Enter here would send the draft in the message box too.
    <div className="flex items-center gap-2">
      <input
        ref={box}
        value={why}
        maxLength={280}
        onChange={(e) => setWhy(e.target.value)}
        onKeyDown={(e) => {
          if (e.key !== "Enter" || e.nativeEvent.isComposing) return;
          e.preventDefault();
          if (said && !disabled) onDeny(said);
        }}
        aria-label={`Why not? ${assistant} will read this`}
        placeholder="What to do instead"
        className={field({ extra: "min-h-11 min-w-0 flex-1" })}
      />
      <button type="button" className="approve-deny press shrink-0" disabled={disabled || !said} onClick={() => onDeny(said)}>
        Deny and send
      </button>
    </div>
  );
}

/** What will run, exactly: hidden characters shown as markers, padding collapsed, and a note when either was found. */
function ExactCommand({ label, command }: { label: string; command: string }) {
  const shown = revealCommand(command);
  return (
    <div className="rounded-card border border-warn/25 bg-canvas">
      <div className="flex items-center gap-2 border-b border-line px-3 py-2 text-caption text-fg-3">
        <TerminalIcon size={14} />
        <span className="min-w-0 flex-1">{label}</span>
        {command.length > 400 ? <span className="shrink-0 font-mono text-micro">{command.length} characters · scroll</span> : null}
      </div>
      <pre className="max-h-48 overflow-auto whitespace-pre-wrap break-all px-3 py-2.5 font-mono text-code text-fg">{shown.text}</pre>
      {shown.hidden || shown.collapsed ? (
        <p className="flex items-start gap-2 border-t border-line px-3 py-2 text-caption text-warn">
          <ShieldAlertIcon size={14} className="mt-0.5 shrink-0" />
          {shown.hidden ? `${shown.hidden} hidden character${shown.hidden === 1 ? "" : "s"} shown as markers. ` : ""}
          {shown.collapsed ? "Long runs of blank space were shortened. " : ""}
          Check it carefully.
        </p>
      ) : null}
    </div>
  );
}

/** The email (or invitation, or share) as the owner would read it: who, what, and the start of the message. */
function MailPreview({ mail }: { mail: MailAction }) {
  return (
    <div className="rounded-card border border-warn/25 bg-canvas">
      <div className="flex items-center gap-2 border-b border-line px-3 py-2 text-caption text-fg-3">
        <MailIcon size={14} />
        {mail.what}
      </div>
      {mail.fields.length ? (
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 px-3 py-2.5 text-callout">
          {mail.fields.map((f) => (
            <div key={f.key} className="contents">
              <dt className="text-fg-3">{f.key}</dt>
              <dd className="min-w-0 break-words text-fg">{f.value}</dd>
            </div>
          ))}
        </dl>
      ) : null}
      {mail.body ? <p className="max-h-40 overflow-auto border-t border-line px-3 py-2.5 text-callout whitespace-pre-wrap text-fg-2">{mail.body}</p> : null}
    </div>
  );
}

const VAULT_BADGE: Record<MintVaultLevel, string> = {
  none: "border-line-2 bg-fill-2 text-fg-2",
  read: "border-ok/30 bg-ok/10 text-ok",
  write: "border-warn/35 bg-warn/15 text-warn",
};

const EFFORT_LABEL: Record<string, string> = {
  none: "Off",
  minimal: "Minimal",
  low: "Low",
  medium: "Medium",
  high: "High",
  xhigh: "Extra high",
  max: "Max",
};

/**
 * Structured `fleet-mint` preview: surfaces role, routing, Second Brain access, model & connection sharing,
 * omitted tools, role skills, schedule/results, and first job checks at a glance, while keeping the full
 * verbatim SOUL behind a disclosure.
 */
function MintApprovalCard({ mint }: { mint: MintApproval }) {
  const [soulOpen, setSoulOpen] = useState(false);
  const soulId = useId();
  const soulLines = mint.soul ? mint.soul.split("\n").length : 0;
  const hasSummaryRows = mint.toolsLeftOut.length > 0 || !!mint.toolsNote || mint.skills.length > 0 || !!mint.scheduledResults || !!mint.routine;

  return (
    <div className="divide-y divide-line overflow-hidden rounded-card border border-warn/25 bg-canvas">
      {/* Header: bot identity, role type badge, profile id & optional working folder */}
      <div className="px-3.5 py-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2">
            <BotIcon size={15} className="shrink-0 text-fg-3" />
            <span className="truncate text-body font-semibold text-fg">{mint.name}</span>
            {mint.role ? <span className="truncate text-callout text-fg-2">· {mint.role}</span> : null}
          </div>
          <span className="inline-flex shrink-0 items-center rounded-full border border-line-2 bg-fill-2 px-2.5 py-0.5 text-caption font-medium text-fg">
            {mint.roleType}
          </span>
        </div>
        {mint.id || mint.cwd ? (
          <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-caption text-fg-3">
            {mint.id ? (
              <span>
                Id: <span className="font-mono text-fg-2">{mint.id}</span>
              </span>
            ) : null}
            {mint.cwd ? (
              <span className="min-w-0 break-all">
                Working folder: <span className="font-mono text-fg-2">{mint.cwd}</span>
              </span>
            ) : null}
          </div>
        ) : null}
      </div>

      {/* Routing: For / Not for */}
      {mint.useFor || mint.notFor ? (
        <dl className="space-y-2 px-3.5 py-3 text-callout">
          {mint.useFor ? (
            <div className="flex gap-3">
              <dt className="w-16 shrink-0 font-medium text-fg-3">For</dt>
              <dd className="min-w-0 flex-1 break-words text-fg">{mint.useFor}</dd>
            </div>
          ) : null}
          {mint.notFor ? (
            <div className="flex gap-3">
              <dt className="w-16 shrink-0 font-medium text-fg-3">Not for</dt>
              <dd className="min-w-0 flex-1 break-words text-fg-2">{mint.notFor}</dd>
            </div>
          ) : null}
        </dl>
      ) : null}

      {/* Second Brain access */}
      <div className="px-3.5 py-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="flex items-center gap-1.5 text-callout font-medium text-fg-2">
            <BookOpenIcon size={14} className="shrink-0 text-fg-3" />
            Second Brain
          </span>
          <span className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-caption font-medium ${VAULT_BADGE[mint.vault.level]}`}>
            {mint.vault.label}
          </span>
        </div>
        <p className={`mt-1.5 text-caption ${mint.vault.level === "write" ? "text-warn" : "text-fg-2"}`}>{mint.vault.note}</p>
      </div>

      {/* Model, reasoning effort & provider-connection sharing (never shows keys/secrets) */}
      {mint.model || mint.effort ? (
        <div className="px-3.5 py-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="flex items-center gap-1.5 text-callout font-medium text-fg-2">
              <SparklesIcon size={14} className="shrink-0 text-fg-3" />
              Model
            </span>
            {mint.model ? (
              <span
                className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-caption font-medium ${
                  mint.model.sameAsChief ? "border-line-2 bg-fill-2 text-fg-2" : "border-line-2 bg-fill-2 text-fg"
                }`}
              >
                {mint.model.sameAsChief ? "Same as Chief" : "Custom model"}
              </span>
            ) : null}
          </div>
          {mint.model && (mint.model.provider || mint.model.model) ? (
            <p className="mt-1.5 break-all font-mono text-caption text-fg">
              {mint.model.provider && mint.model.model ? `${mint.model.provider} / ${mint.model.model}` : mint.model.model || mint.model.provider}
            </p>
          ) : null}
          {mint.effort ? (
            <div className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-caption text-fg-2">
              <span className="text-fg-3">Reasoning effort:</span>
              {mint.effort.sameAsChief ? (
                <span>
                  Same as Chief
                  {mint.effort.suggested ? (
                    <span className="text-fg-3"> · role suggests {(EFFORT_LABEL[mint.effort.suggested] || mint.effort.suggested).toLowerCase()}</span>
                  ) : null}
                </span>
              ) : (
                <span className="rounded-chip border border-line bg-card px-2 py-0.5 font-medium text-fg">
                  {EFFORT_LABEL[mint.effort.value] || mint.effort.value}
                </span>
              )}
            </div>
          ) : null}
          {mint.model?.connectionNote ? (
            <p className="mt-1.5 flex items-start gap-1.5 text-caption text-fg-3">
              <PlugIcon size={13} className="mt-0.5 shrink-0" />
              <span>{mint.model.connectionNote}</span>
            </p>
          ) : null}
        </div>
      ) : null}

      {/* Compact summary rows: tools left out, role skills, scheduled results, routine */}
      {hasSummaryRows ? (
        <dl className="divide-y divide-line text-callout">
          {mint.toolsLeftOut.length > 0 || mint.toolsNote ? (
            <div className="px-3.5 py-2.5">
              <dt className="flex items-center gap-1.5 text-caption font-medium text-fg-3">
                <WrenchIcon size={13} className="shrink-0" />
                Tools left out
              </dt>
              <dd className="mt-1.5 space-y-1.5">
                {mint.toolsLeftOut.length > 0 ? (
                  <div className="flex flex-wrap gap-1.5">
                    {mint.toolsLeftOut.map((tool) => (
                      <span key={tool} className="rounded-chip border border-line bg-card px-2 py-0.5 text-caption text-fg-2">
                        {tool}
                      </span>
                    ))}
                  </div>
                ) : (
                  <span className="text-caption text-fg-2">None</span>
                )}
                {mint.toolsNote ? <p className="text-caption text-fg-3">{mint.toolsNote}</p> : null}
              </dd>
            </div>
          ) : null}

          {mint.skills.length > 0 ? (
            <div className="px-3.5 py-2.5">
              <dt className="text-caption font-medium text-fg-3">Role skills</dt>
              <dd className="mt-1.5 flex flex-wrap items-center gap-1.5">
                {mint.skills.map((skill) => (
                  <span key={skill} className="rounded-chip border border-line bg-card px-2 py-0.5 font-mono text-caption text-fg">
                    {skill}
                  </span>
                ))}
                {mint.skillsNote ? <span className="text-caption text-fg-3">· {mint.skillsNote}</span> : null}
              </dd>
            </div>
          ) : null}

          {mint.scheduledResults ? (
            <div className="px-3.5 py-2.5">
              <dt className="text-caption font-medium text-fg-3">Scheduled results</dt>
              <dd className="mt-1 text-caption text-fg-2">{mint.scheduledResults}</dd>
            </div>
          ) : null}

          {mint.routine ? (
            <div className="px-3.5 py-2.5">
              <dt className="flex items-center gap-1.5 text-caption font-medium text-fg-3">
                <ClockIcon size={13} className="shrink-0" />
                Routine
              </dt>
              <dd className="mt-1 space-y-0.5">
                {mint.routine.schedule ? <p className="font-mono text-caption text-fg">{mint.routine.schedule}</p> : null}
                <p className="text-caption text-fg-2">{mint.routine.prompt}</p>
              </dd>
            </div>
          ) : null}
        </dl>
      ) : null}

      {/* First job card with optional turn budget and numbered completion checks */}
      {mint.firstJob || mint.checks.length > 0 || mint.turnBudget ? (
        <div className="bg-card/60 px-3.5 py-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 text-caption font-medium text-fg-3">
              <ListChecksIcon size={14} className="shrink-0" />
              <span>First job</span>
            </div>
            {mint.turnBudget ? (
              <span className="rounded-chip border border-line bg-card px-2 py-0.5 text-caption text-fg-2">
                {mint.turnBudget.label}
              </span>
            ) : null}
          </div>
          {mint.firstJob ? <p className="mt-1 text-callout text-fg">{mint.firstJob}</p> : null}
          {mint.checks.length > 0 ? (
            <ol aria-label="Completion checks" className="mt-2.5 space-y-1.5">
              {mint.checks.map((check, idx) => (
                <li key={`${idx}-${check}`} className="flex items-start gap-2 text-caption text-fg-2">
                  <span className="mt-0.5 grid size-4 shrink-0 place-items-center rounded-full bg-fill-2 font-mono text-micro text-fg-3">
                    {idx + 1}
                  </span>
                  <span className="min-w-0 flex-1 break-words">{check}</span>
                </li>
              ))}
            </ol>
          ) : null}
        </div>
      ) : null}

      {/* Collapsible verbatim SOUL (closed by default) */}
      {mint.soul ? (
        <div>
          <button
            type="button"
            aria-expanded={soulOpen}
            aria-controls={soulId}
            onClick={() => setSoulOpen((open) => !open)}
            className="press flex min-h-11 w-full items-center gap-2 px-3.5 py-2.5 text-left text-callout text-fg hover:bg-fill-1"
          >
            <FileTextIcon size={14} className="shrink-0 text-fg-3" />
            <span className="min-w-0 flex-1 font-medium">SOUL</span>
            <span className="shrink-0 text-caption text-fg-3">
              {soulLines} {soulLines === 1 ? "line" : "lines"} · {mint.soul.length} chars{mint.soulTruncated ? " · truncated" : ""}
            </span>
            {soulOpen ? (
              <ChevronDownIcon size={15} className="shrink-0 text-fg-3" />
            ) : (
              <ChevronRightIcon size={15} className="shrink-0 text-fg-3" />
            )}
          </button>
          {soulOpen ? (
            <pre
              id={soulId}
              className="max-h-64 overflow-auto border-t border-line bg-pane px-3.5 py-3 font-mono text-code whitespace-pre-wrap break-words text-fg-2"
            >
              {mint.soul}
            </pre>
          ) : null}
        </div>
      ) : null}

      {/* Hidden-character / padding security warning if anything suspicious was detected */}
      {mint.hiddenCount || mint.collapsedPadding ? (
        <p className="flex items-start gap-2 bg-warn/10 px-3.5 py-2.5 text-caption text-warn">
          <ShieldAlertIcon size={14} className="mt-0.5 shrink-0" />
          <span>
            {mint.hiddenCount ? `${mint.hiddenCount} hidden character${mint.hiddenCount === 1 ? "" : "s"} shown as markers. ` : ""}
            {mint.collapsedPadding ? "Long runs of blank space were shortened. " : ""}
            Check it carefully.
          </span>
        </p>
      ) : null}

      {/* Explicit warning when the owner would grant Second Brain write access */}
      {mint.vault.level === "write" ? (
        <p className="flex items-start gap-2 border-t border-warn/25 bg-warn/10 px-3.5 py-2.5 text-callout text-warn">
          <ShieldAlertIcon size={16} className="mt-0.5 shrink-0" />
          <span>This bot can change notes in your Second Brain. Approve only if that is its job.</span>
        </p>
      ) : null}
    </div>
  );
}
