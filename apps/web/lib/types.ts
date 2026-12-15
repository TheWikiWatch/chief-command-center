export type Ring = "idle" | "working" | "failed";

/**
 * A bot's look as chosen in the dashboard or by the chief (`ui_meta["chief"].face` in its Hermes profile, written by
 * the bridge's looks.py, which also mirrors the nearest Hermes-native face into `ui_meta["hermes-bots"]`).
 */
export type FaceLook = {
  style: "bubble" | "blob" | "shape" | "photo";
  color?: string;
  /** Bubble: the silhouette, the eyes, rosy cheeks. */
  body?: string;
  eyes?: string;
  cheeks?: boolean;
  /** Blob: Hermes's blob face (a Blobatar seed and silhouette). */
  seed?: string;
  blobKind?: string;
  /** Shape: one of the seven geometric faces. */
  shape?: string;
};

/** A companion sprite (Hermes's petdex pets): its sheet and, when Hermes says, the frame grid. */
export type PetInfo = {
  slug: string;
  name: string;
  sheetUrl: string;
  frames?: { cols?: number; rows?: number; width?: number; height?: number; loopMs?: number; steps?: number };
};

export type Person = {
  id: string;
  name: string;
  title: string;
  description: string;
  section: string;
  shape: string;
  color: string;
  imageKind: string;
  custom: boolean;
  pet?: PetInfo | null;
  avatarUrl?: string | null;
  look?: FaceLook | null;
  model: string;
  provider: string;
  flavor: string;
  isChief: boolean;
  ring: Ring;
  jobTitle: string;
  startedAt?: string | number;
  /** A helper minted with a role pack: its role type, birth (epoch seconds) and how its first job went. */
  roleType?: string;
  roleLabel?: string;
  bornAt?: number | null;
  probation?: Probation;
};

/** A new helper's first card: done and checked, sent back or stopped, or still open. */
export type Probation = "passed" | "needs work" | "pending" | "";

const ROLE_LABELS: Record<string, string> = {
  researcher: "Researcher",
  writer: "Writer",
  builder: "Builder",
  operator: "Operator",
  reviewer: "Reviewer",
};

const PROBATION_LABELS: Record<string, string> = {
  pending: "First job pending",
  passed: "Passed",
  "needs work": "Needs work",
};

/** Display label for a role-pack helper's role type; empty when absent (helpers without a mint record). */
export function formatRoleType(roleType?: string | null, roleLabel?: string | null): string {
  const label = String(roleLabel ?? "").trim();
  if (label) return label;
  const key = String(roleType ?? "").trim().toLowerCase();
  if (!key) return "";
  return ROLE_LABELS[key] ?? `${key[0].toUpperCase()}${key.slice(1)}`;
}

/** Local date for a mint record's epoch-seconds `bornAt`; empty when absent or invalid. */
export function formatBornDate(bornAt?: number | null): string {
  if (typeof bornAt !== "number" || !Number.isFinite(bornAt) || bornAt <= 0) return "";
  const date = new Date(bornAt * 1000);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleDateString();
}

/** Display label for a role-pack helper's probation status; empty when absent. */
export function formatProbation(probation?: Probation | string | null): string {
  const key = String(probation ?? "").trim().toLowerCase();
  return PROBATION_LABELS[key] ?? "";
}

/** Visual tone for a probation badge ("ok" | "warn" | "danger"), or "" when absent. */
export function probationTone(probation?: Probation | string | null): "ok" | "warn" | "danger" | "" {
  const key = String(probation ?? "").trim().toLowerCase();
  if (key === "passed") return "ok";
  if (key === "pending") return "warn";
  if (key === "needs work") return "danger";
  return "";
}

/** True when a helper carries any valid mint-record roster detail (role type, born date or probation). */
export function hasMintDetails(
  item: { roleType?: string | null; roleLabel?: string | null; bornAt?: number | null; probation?: Probation | string | null } | null | undefined,
): boolean {
  if (!item) return false;
  return Boolean(formatRoleType(item.roleType, item.roleLabel) || formatBornDate(item.bornAt) || formatProbation(item.probation));
}

/** A role-pack helper's Second Brain access level. */
export type VaultLevel = "none" | "read" | "write";

export const VAULT_LEVELS: readonly VaultLevel[] = ["none", "read", "write"] as const;

export const VAULT_LEVEL_LABELS: Record<VaultLevel, string> = {
  none: "None",
  read: "Read",
  write: "Write",
};

export const VAULT_LEVEL_DESCRIPTIONS: Record<VaultLevel, string> = {
  none: "Cannot see or change notes in your Second Brain.",
  read: "Can read notes in your Second Brain, cannot change them, and its terminal stays off.",
  write: "Can read and change notes in your Second Brain.",
};

/** What a role-pack helper got at birth (bridge `role_packs.setup_view`), for its drawer. */
export type HelperSetup = {
  roleType: string;
  roleLabel: string;
  bornAt: number | null;
  probation: Probation;
  firstJob: string;
  acceptance: string[];
  vault: VaultLevel;
  /** The level asked for at birth (used when the Second Brain wasn't configured yet). */
  vaultAsked?: VaultLevel;
  /** Whether Chief has an existing Second Brain folder configured right now. */
  vaultConfigured?: boolean;
  pinned: string[];
  /** The toolsets its role left out; `off` is whether it is still left out (the owner can add each back). `warning`:
   * what adding it back allows (the terminal for a helper with read-only Second Brain access). */
  toolsOff: { toolset: string; label: string; off: boolean; warning?: string; locked?: boolean }[];
  reportTo: string;
  /** The app's mail and routine guards run in its own processes. */
  guards: boolean;
};

export type Bind = {
  sessionKey: string;
  kind: string;
  bound: boolean;
  userId?: string;
};

export type ApprovalChoice = "once" | "session" | "always" | "deny";

export type ExecApproval = {
  allowOnce?: boolean;
  requestId: string;
  command: string;
  reason: string;
  patternKey?: string;
  allowPermanent: boolean;
  allowSession: boolean;
};

export type Snapshot = {
  ok: boolean;
  gateway: boolean;
  bind: Bind;
  roster: Person[];
  sections: string[];
  workers: unknown[];
  approval?: ExecApproval | null;
  generating?: boolean;
};

export type ChatAttachment = {
  path: string;
  name: string;
  kind: "image" | "video" | "audio" | "file" | string;
  mime: string;
};

export type ChatMessage = {
  durableId?: number;
  id: number;
  role: string;
  content: string;
  timestamp?: string;
  tools?: string[];
  attachments?: ChatAttachment[];
  /** Bridge: a copy Hermes re-inserted at a context compaction (history, never a new reply). */
  replay?: boolean;
  /** Bridge: Hermes's id for the message itself (0.22.5), the same on every copy a rewrite or compaction writes. */
  uid?: string;
  /** Client-only: a local bubble the bridge accepted ("sent", waiting for its stored copy), or one
   * waiting in the outbox for the chief to be reachable ("queued", lib/outbox.ts). */
  delivery?: "sent" | "queued";
  /** Client-only: the outbox id of a queued bubble. */
  queueId?: string;
  /** Client-only: why a queued bubble hasn't gone yet (the last network error). */
  queueNote?: string;
  /** Client-only: its upload timed out twice, so it waits for the owner's Retry or Cancel. */
  queueHeld?: boolean;
  /** Client-only: files in a queued bubble that have no preview to show. */
  queueFiles?: string[];
  /** Client-only: the thread row it is shown in when that isn't `m-<id>`: a bubble's (optimistic or queued), carried
   * onto its stored copy, so the row isn't mounted again and doesn't animate in a second time. */
  rowKey?: string;
  /** Sent while the chief was working, so it was added to that work (steer), not a new turn: set on the bubble
   * as it's sent, and by the bridge on its stored copy. */
  steered?: boolean;
  /** Bridge: questions the chief asked with Hermes's `clarify` tool, and the owner's answers. */
  asked?: AskedQuestion[];
  /** Bridge: a bot asking for a connection (Connect cards, connections.py). */
  connect?: ConnectRequest[];
  /** Client-only: a gateway notice or scheduled-job message shown in the thread (not a transcript row). */
  notice?: ChatNotice;
  /** Bridge: Hermes's closing line for a failed turn ("Your request was not processed…"), shown as a quiet marker. */
  failedTurn?: boolean;
  /** Bridge: why that turn ended unanswered (Hermes 0.22.5): a stop or restart cut it off (it never runs again),
   * or it didn't finish and some of its steps may already have run. */
  failedReason?: "restart" | "partial";
  /** Bridge: the owner's message the model's safety filter refused (Hermes 0.23), with Hermes's notice. It stays in the
   * chat, greyed; it is out of the conversation, never answered, so no reply is waited for. */
  refused?: { notice: string };
};

export type ConnectRequest = { service: string; label: string; why: string };

export type AskedQuestion = { question: string; choices: string[]; answer: string | string[]; unanswered?: boolean };

/** The chief's open question: the turn waits until the owner answers (a choice, several, or their own words). */
export type PendingQuestion = { id: string; question: string; choices: string[]; multi: boolean };

/** A choice Hermes offers as buttons (a plan limit's model switch, its /model and /reasoning pickers). */
export type PendingChoice = { id: string; title: string; choices: { value: string; label: string; current: boolean }[]; at: number };

/** A message the gateway sent that isn't a reply: a scheduled job's result or a notice. */
export type ChatNotice = {
  id: string;
  at: number;
  text: string;
  source: "scheduled" | "notice";
  /** A scheduled job's answer, unwrapped by the bridge: which routine it came from (and whose it is). */
  routine?: { name: string; jobId: string; profile?: string; bot?: string };
  /** A scheduled job that failed, in the app's words: the error, how many runs in a row, and Hermes's full text. */
  failure?: { error: string; streak: number; detail: string };
  /** A chat turn that failed after Hermes's retries: a usage or rate limit (with when it lifts, epoch seconds, when
   * the provider said) or a provider that was down. Hermes's full text is `detail`. */
  turnFailure?: { code: "limit" | "down"; resetsAt: number | null; detail: string };
  /** Hermes paused this conversation (0.22.5): a reply a crash or forced stop cut off (`lostTurn`: Continue drops it
   * and the saved message runs), or a saved message it couldn't send (only starting fresh helps). */
  paused?: { lostTurn: boolean };
  /** Files it carried (an image a routine made, or one handed over after a reply's text). */
  attachments?: ChatAttachment[];
  /** Hermes's answer when the model's safety filter refused the owner's message (0.23): that message is marked
   * `refused` in the transcript, which the chat reads again from the top to show it. */
  refusal?: boolean;
  /** Client-only: the same notice repeated this many times in a row (restarts), and when the last one came. */
  repeat?: number;
  until?: number;
};

/** What the running turn is doing: since when (epoch seconds), how many steps, and the current one. */
export type TurnActivity = { since: number; steps: number; label: string };

/** The chief's reply so far, while the turn runs: Hermes's draft id, the text, and when the frame came (epoch seconds). */
export type ReplyDraft = { id: number; text: string; at: number };

/** Work the chief handed to helpers that is still running after its turn ended (Hermes's background delegations). */
/** One delegated task. With `id`, it's a live helper: its log can be read, and it can be sent a note (`steer`) or stopped. */
export type BackgroundTask = { goal: string; step: string; id?: string; startedAt?: number | null; toolCount?: number; steer?: boolean };
export type BackgroundUnit = { id: string; status: "running" | "stalling" | "finalizing" | string; since: number; tasks: BackgroundTask[] };

/** The bridge only returns a goal when the current conversation owns it. */
export type SessionGoal = {
  status: "active" | "blocked" | "paused" | "completed";
  title: string;
  reason?: string;
  turns?: number;
  maxTurns?: number;
};

/** Earlier conversations in this thread. Newer bridges may include an existing preview and mark compaction. */
export type PreviousConversation = {
  id: string; title: string; started: number; ended: number; messages: number;
  preview?: string;
  continuation?: boolean;
};

export type Transcript = {
  rebind?: boolean;
  conversationId?: string;
  lastDurableId?: number;
  cursorDurableId?: number;
  sessionKey: string;
  messages: ChatMessage[];
  lastId: number;
  bind?: Bind;
  generating?: boolean;
  /** The pending approval, when the bridge sends it with the transcript (phase 4 bridges). */
  approval?: ExecApproval | null;
  /** The chief's open question, its current step, and notices since `nsince` (newer bridges). */
  clarify?: PendingQuestion | null;
  /** A choice Hermes offers as buttons in this chat (Hermes 0.22.5 bridges). */
  choice?: PendingChoice | null;
  activity?: TurnActivity | null;
  /** The reply as it's being written (Hermes's draft frames), and its signature for the long-poll (newer bridges). */
  draft?: ReplyDraft | null;
  draftSig?: string;
  /** Background tasks still running for this conversation, and their signature for the long-poll (newer bridges). */
  background?: BackgroundUnit[];
  backgroundSig?: string;
  notices?: ChatNotice[];
  noticeHead?: string;
  /** The thread's earlier conversations (first load only). */
  previous?: PreviousConversation[];
  goal?: SessionGoal | null;
  thread?: string;
  /** The bridge can hold `?wait=` requests until something changes. */
  longpoll?: boolean;
  /** Load earlier (`?before=`, and the first load): older rows are left. `cursor`: the next `before` to ask for. */
  more?: boolean;
  cursor?: number;
  /** Hermes rewrote the conversation since the caller's `after` (Send again and Retry run its /retry, which writes every
   * row again with new ids; /undo takes rows back): this is the latest page, to show instead of what's there. */
  reset?: boolean;
  /** The model this chat is switched to (a one-tap limit switch or /model, Hermes 0.23), off the one Settings → Models
   * chose; null when it uses that one. */
  modelOverride?: { model: string; provider: string } | null;
};

export type Peek = {
  ok: boolean;
  id?: string;
  soul?: string;
  memory?: string;
  userMemory?: string;
  toolsets?: string[];
  skills?: string[];
  model?: { default?: string; provider?: string };
  description?: string;
  job?: { title?: string; status?: string; kanbanStatus?: string };
  flavor?: { flavor?: string; pin?: string; status_note?: string };
  setup?: HelperSetup | null;
};
