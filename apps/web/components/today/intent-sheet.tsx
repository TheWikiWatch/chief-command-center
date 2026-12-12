"use client";

import { friendlyError } from "@/lib/request";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useId, useRef, useState } from "react";
import { CircleCheckIcon } from "@/components/icons";
import { Sheet } from "@/components/ui/sheet";
import { field as fieldClass } from "@/components/ui/field";
import { SPRING } from "@/lib/motion";
import { checkedKickoff, currentCard, ops, type Intent, type LaunchTarget } from "@/lib/ops";
import { useAssistantName } from "@/lib/identity";
import { LAYER } from "@/lib/layers";
import { FOCUS_INTENTS, TASK_INTENTS } from "@/components/today-pane";

/* The sheet for one task: discuss, update, block or reschedule it with the chief. */

export function IntentSheet({
  target,
  onClose,
  onSent,
  open = true,
}: {
  target: LaunchTarget;
  onClose: () => void;
  onSent: (text: string) => Promise<void>;
  open?: boolean;
}) {
  const [busy, setBusy] = useState(false);
  // A bare sheet has no title of its own: the task's heading names the dialog.
  const titleId = useId();
  return (
    <Sheet open={open} onClose={onClose} bare scope="container" zIndex={LAYER.paneSheet} closeDisabled={busy} labelledBy={titleId}>
      <IntentBody titleId={titleId} target={target} onClose={onClose} onSent={onSent} onBusy={setBusy} />
    </Sheet>
  );
}

export function IntentBody({
  titleId,
  target,
  onClose,
  onSent,
  onBusy,
}: {
  titleId?: string;
  target: LaunchTarget;
  onClose: () => void;
  onSent: (text: string) => Promise<void>;
  onBusy: (busy: boolean) => void;
}) {
  const assistant = useAssistantName();
  const isTask = target.kind === "task";
  const intents = isTask ? TASK_INTENTS : FOCUS_INTENTS;
  const [intent, setIntent] = useState<Intent>(intents[0].id);
  const [message, setMessage] = useState("");
  const [due, setDue] = useState("");
  const [blocker, setBlocker] = useState("");
  const [prepared, setPrepared] = useState<{ key: string; text: string } | null>(null);
  const guard = useRef(false);
  const [busy, setBusyState] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const setBusy = (v: boolean) => {
    setBusyState(v);
    onBusy(v);
  };

  useEffect(() => {
    setIntent(intents[0].id);
    setMessage("");
    setDue("");
    setBlocker("");
    setErr(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [target.title, target.card?.id]);

  async function send(next: Intent) {
    if (guard.current) return;
    if (next === "task.block" && !blocker.trim()) { setErr("Add a blocker first."); return; }
    if (next === "task.reschedule" && (!/^\d{4}-\d{2}-\d{2}$/.test(due) || !Number.isFinite(Date.parse(due)) || new Date(due).toISOString().slice(0,10) !== due)) {
      setErr("Choose a valid due date."); return;
    }
    guard.current = true;
    setBusy(true);
    setErr(null);
    try {
      const key = JSON.stringify([next, target.board_name, target.board_file, target.card?.id, target.card?.raw_line, message, due, blocker]);
      if (isTask) await currentCard(target);
      const res = prepared?.key === key ? { kickoff: prepared.text } : await ops.launch({
        intent: next,
        board_name: target.board_name,
        card_id: target.card?.id ?? null,
        user_message: message,
        due: next === "task.reschedule" ? due : null,
        blocker: next === "task.block" ? blocker.trim() : null,
        mode: "chat_inject",
      });
      const kickoff = isTask && prepared?.key !== key ? await checkedKickoff(res, target, next) : res.kickoff?.trim();
      if (!kickoff) throw new Error("Launch did not return a kickoff.");
      setPrepared({ key, text: kickoff });
      await onSent(kickoff);
    } catch (e) {
      setErr(friendlyError(e, `Couldn't send to ${assistant}.`));
    } finally {
      guard.current = false;
      setBusy(false);
    }
  }

  return (
    <div className="px-4 pb-5">
      <div className="mb-4 flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <p className="mb-1 flex items-center gap-1.5 text-caption text-fg-3">
            <span className="h-1.5 w-1.5 rounded-full" style={{ background: target.color }} />
            {target.kicker}
          </p>
          <h3 id={titleId} className="text-title text-fg">
            {target.title}
          </h3>
        </div>
        <button
          type="button"
          className="press -mr-1 min-h-11 rounded-full px-3 text-callout text-fg-2 hover:bg-fill-2 hover:text-fg disabled:opacity-40"
          disabled={busy}
          onClick={onClose}
        >
          Close
        </button>
      </div>
      <div className="mb-3 flex flex-wrap gap-1.5" role="radiogroup" aria-label="Intent">
        {intents.map((row) => (
          <button
            key={row.id}
            type="button"
            role="radio"
            aria-checked={intent === row.id}
            className={`press relative min-h-11 rounded-full border px-4 text-callout font-medium transition-colors duration-fast ${
              intent === row.id ? "border-transparent text-fg" : "border-line-2 text-fg-3 hover:text-fg-2"
            }`}
            onClick={() => setIntent(row.id)}
          >
            {intent === row.id ? <motion.span layoutId="intent-pill" className="absolute inset-0 rounded-full bg-fill-3" transition={SPRING.snappy} /> : null}
            <span className="relative">{row.label}</span>
          </button>
        ))}
      </div>
      <AnimatePresence initial={false}>
        {intent === "task.reschedule" ? (
          <motion.label key="due" className="mb-3 block text-callout text-fg-2" initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: "auto" }} exit={{ opacity: 0, height: 0 }}>
            New due date
            <input
              type="date"
              value={due}
              min={new Date().toLocaleDateString("en-CA")}
              onChange={(e) => setDue(e.target.value)}
              className={fieldClass({ extra: "mt-1.5 w-full py-2" })}
            />
          </motion.label>
        ) : null}
        {intent === "task.block" ? (
          <motion.label key="blocker" className="mb-3 block text-callout text-fg-2" initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: "auto" }} exit={{ opacity: 0, height: 0 }}>
            Blocker
            <input value={blocker} onChange={(e) => setBlocker(e.target.value)} placeholder="Waiting on…" className={fieldClass({ extra: "mt-1.5 w-full py-2" })} />
          </motion.label>
        ) : null}
      </AnimatePresence>
      <label className="mb-4 block text-callout text-fg-2">
        Note for {assistant}
        <textarea rows={2} value={message} onChange={(e) => setMessage(e.target.value)} placeholder="Optional context" className={fieldClass({ extra: "mt-1.5 w-full resize-none py-2" })} />
      </label>
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          disabled={busy}
          className="press flex min-h-11 flex-1 items-center justify-center gap-2 rounded-full bg-accent-solid px-5 text-callout font-semibold text-white shadow-[0_4px_18px_rgb(var(--c-accent)/0.3)] disabled:opacity-50"
          onClick={() => void send(intent)}
        >
          {busy ? "Sending…" : `Send to ${assistant}`}
        </button>
        {isTask ? (
          <button
            type="button"
            disabled={busy}
            className="press flex min-h-11 items-center justify-center gap-2 rounded-full border border-line-2 px-5 text-callout font-medium text-fg hover:border-line-3 disabled:opacity-50"
            onClick={() => void send("task.complete")}
          >
            <CircleCheckIcon size={16} />
            Mark complete
          </button>
        ) : null}
      </div>
      {err ? (
        <p role="alert" className="mt-3 text-callout text-danger">
          {err}
        </p>
      ) : null}
    </div>
  );
}
