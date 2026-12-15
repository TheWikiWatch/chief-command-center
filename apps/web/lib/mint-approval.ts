import { revealCommand } from "@/lib/command-display";
import type { ExecApproval } from "@/lib/types";

/*
 * Structured parser for `fleet-mint` approval sheets emitted by `fleet.py` (`approval_for` + `_mint_sheet`).
 *
 * Presentation-only: never alters approval choices or permissions. Any payload that doesn't match the known
 * `_mint_sheet` structure (legacy payloads, unknown fields, refusal stubs, or non-mint approvals) returns `null`
 * so `ApprovalSheet` falls back verbatim with zero lost text.
 */

export type MintVaultLevel = "none" | "read" | "write";

export type MintVaultAccess = {
  level: MintVaultLevel;
  label: "None" | "Read only" | "Read & write";
  /** Plain-words explanation shown beside the Second Brain badge (never raw `[x]`). */
  note: string;
};

export type MintRoutine = {
  schedule: string;
  prompt: string;
  raw: string;
};

export type MintModel = {
  sameAsChief: boolean;
  provider: string;
  model: string;
  /** Plain-words provider-connection sharing note from `_mint_sheet` (never contains secrets). */
  connectionNote: string;
  raw: string;
};

export type MintReasoningEffort = {
  /** Chosen effort level (e.g. "high") or "same as Chief" when Chief's default effort is kept. */
  value: string;
  sameAsChief: boolean;
  /** Optional role-pack suggestion shown as a hint only (never silently applied). */
  suggested: string;
  raw: string;
};

export type MintTurnBudget = {
  maxTurns: number;
  label: string;
  scope: string;
};

export type MintApproval = {
  name: string;
  role: string;
  id: string;
  cwd: string;
  roleType: string;
  skills: string[];
  skillsNote: string;
  model: MintModel | null;
  effort: MintReasoningEffort | null;
  useFor: string;
  notFor: string;
  vault: MintVaultAccess;
  toolsLeftOut: string[];
  toolsNote: string;
  scheduledResults: string;
  routine: MintRoutine | null;
  firstJob: string;
  turnBudget: MintTurnBudget | null;
  checks: string[];
  soul: string;
  soulTruncated: boolean;
  hiddenCount: number;
  collapsedPadding: boolean;
};

const MINT_PATTERN = /^plugin_rule:chief:fleet-mint(?::[0-9a-f]{8,64})?$/;
const DONE_WHEN = /^Done when \d+:\s*(.*)$/;
const WRITE_VAULT = /^\[x\]\s*read and write(?:\s*\((.+)\))?$/i;
const EFFORT_LEVEL = /^(?:none|minimal|low|medium|high|xhigh|max)$/i;
const ROLE_SUGGESTS_EFFORT = /^role suggests\s+(none|minimal|low|medium|high|xhigh|max)$/i;
const TURN_BUDGET_MAIN = /^up to (\d+) turns?$/i;

/** Peels a balanced trailing `(...)` group off a line, preserving any nested parentheses inside it. */
function peelTrailingParen(raw: string): { main: string; paren: string | null } {
  const text = raw.trim();
  if (!text.endsWith(")")) return { main: text, paren: null };
  let depth = 0;
  for (let i = text.length - 1; i >= 0; i--) {
    const ch = text[i];
    if (ch === ")") depth++;
    else if (ch === "(") {
      depth--;
      if (depth === 0) {
        return {
          main: text.slice(0, i).trim(),
          paren: text.slice(i + 1, -1).trim(),
        };
      }
    }
  }
  return { main: text, paren: null };
}

function sentenceCaseNote(text: string): string {
  const clean = text.trim();
  if (!clean) return "";
  const cap = clean.charAt(0).toUpperCase() + clean.slice(1);
  return /[.!?]$/.test(cap) ? cap : `${cap}.`;
}

function parseRoleType(raw: string): { roleType: string; skills: string[]; skillsNote: string } | null {
  const { main, paren } = peelTrailingParen(raw);
  if (!main || main === "?") return null;
  if (paren === null) {
    return { roleType: main, skills: [], skillsNote: "" };
  }
  const match = /^skills:\s*(.*?)(?:,\s*(kept for good))?$/i.exec(paren);
  if (!match) return null;
  const skills = match[1]
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
  return { roleType: main, skills, skillsNote: match[2]?.trim() || "" };
}

function parseVault(raw: string): MintVaultAccess | null {
  const text = raw.trim();
  if (/^no access$/i.test(text)) {
    return { level: "none", label: "None", note: "No access to your Second Brain." };
  }
  if (/^read only$/i.test(text)) {
    return { level: "read", label: "Read only", note: "Can read your notes, not change them." };
  }
  const writeMatch = WRITE_VAULT.exec(text);
  if (writeMatch) {
    const note = sentenceCaseNote(writeMatch[1] || "it can change your notes");
    return { level: "write", label: "Read & write", note };
  }
  return null;
}

function parseToolsLeftOut(raw: string): { toolsLeftOut: string[]; toolsNote: string } {
  const { main, paren } = peelTrailingParen(raw);
  const toolsLeftOut =
    !main || main.toLowerCase() === "none"
      ? []
      : main
          .split(",")
          .map((item) => item.trim())
          .filter(Boolean);
  return { toolsLeftOut, toolsNote: paren ?? "" };
}

function parseRoutine(raw: string): MintRoutine {
  const clean = raw.trim();
  const sep = clean.indexOf(": ");
  if (sep > 0) {
    return {
      schedule: clean.slice(0, sep).trim(),
      prompt: clean.slice(sep + 2).trim(),
      raw: clean,
    };
  }
  return { schedule: "", prompt: clean, raw: clean };
}

function splitProviderModel(route: string): { provider: string; model: string } | null {
  const sep = route.indexOf(" / ");
  if (sep <= 0) return null;
  const provider = route.slice(0, sep).trim();
  const model = route.slice(sep + 3).trim();
  if (!provider || !model || provider === "?" || model === "?") return null;
  return { provider, model };
}

function parseModel(raw: string): MintModel | null {
  const clean = raw.trim();
  if (!clean) return null;
  const { main, paren } = peelTrailingParen(clean);
  if (!main || main === "?") return null;

  if (/^same as Chief$/i.test(main)) {
    if (paren === null || !paren) return null;
    const semi = paren.indexOf("; ");
    if (semi >= 0) {
      const routePart = paren.slice(0, semi).trim();
      const notePart = paren.slice(semi + 2).trim();
      if (!routePart || routePart === "?" || !notePart) return null;
      const split = splitProviderModel(routePart);
      return {
        sameAsChief: true,
        provider: split ? split.provider : "",
        model: split ? split.model : routePart,
        connectionNote: sentenceCaseNote(notePart),
        raw: clean,
      };
    }
    return {
      sameAsChief: true,
      provider: "",
      model: "",
      connectionNote: sentenceCaseNote(paren),
      raw: clean,
    };
  }

  const split = splitProviderModel(main);
  if (!split || paren === null || !paren) return null;
  return {
    sameAsChief: false,
    provider: split.provider,
    model: split.model,
    connectionNote: sentenceCaseNote(paren),
    raw: clean,
  };
}

function parseReasoningEffort(raw: string): MintReasoningEffort | null {
  const clean = raw.trim();
  if (!clean) return null;
  const { main, paren } = peelTrailingParen(clean);
  if (!main || main === "?") return null;

  if (EFFORT_LEVEL.test(main) && paren === null) {
    return {
      value: main.toLowerCase(),
      sameAsChief: false,
      suggested: "",
      raw: clean,
    };
  }

  if (/^same as Chief$/i.test(main)) {
    if (paren === null) {
      return {
        value: "same as Chief",
        sameAsChief: true,
        suggested: "",
        raw: clean,
      };
    }
    const suggested = ROLE_SUGGESTS_EFFORT.exec(paren);
    if (!suggested) return null;
    return {
      value: "same as Chief",
      sameAsChief: true,
      suggested: suggested[1].toLowerCase(),
      raw: clean,
    };
  }

  return null;
}

function parseTurnBudget(raw: string): MintTurnBudget | null {
  const clean = raw.trim();
  if (!clean) return null;
  const { main, paren } = peelTrailingParen(clean);
  const match = TURN_BUDGET_MAIN.exec(main);
  if (!match) return null;
  const maxTurns = Number(match[1]);
  if (!Number.isInteger(maxTurns) || maxTurns < 1 || maxTurns > 100) return null;
  if (paren !== null && !/^first job$/i.test(paren)) return null;
  return {
    maxTurns,
    label: main,
    scope: paren ?? "",
  };
}

function prefixValue(line: string, prefix: string): string | null {
  return line.startsWith(prefix) ? line.slice(prefix.length).trim() : null;
}

/**
 * Parses a structured `fleet-mint` approval payload into typed fields for `ApprovalSheet`.
 * Returns `null` for non-mint approvals or any payload that does not match `_mint_sheet` cleanly.
 */
export function parseMintApproval(approval: Pick<ExecApproval, "patternKey" | "reason">): MintApproval | null {
  if (!MINT_PATTERN.test(approval.patternKey || "")) return null;
  const raw = (approval.reason || "").replace(/\r\n/g, "\n").trim();
  if (!raw) return null;

  const revealed = revealCommand(raw);
  const lines = revealed.text.split("\n");
  const head = prefixValue(lines[0] || "", "Create a new bot:");
  if (head === null) return null;

  const { main: name, paren: roleParen } = peelTrailingParen(head);
  if (!name) return null;

  let id = "";
  let cwd = "";
  let roleType = "";
  let skills: string[] = [];
  let skillsNote = "";
  let model: MintModel | null = null;
  let effort: MintReasoningEffort | null = null;
  let useFor = "";
  let notFor = "";
  let vault: MintVaultAccess | null = null;
  let toolsLeftOut: string[] = [];
  let toolsNote = "";
  let scheduledResults = "";
  let routine: MintRoutine | null = null;
  let firstJob = "";
  let turnBudget: MintTurnBudget | null = null;
  const checks: string[] = [];
  let soul = "";

  const seen = new Set<string>();
  const claim = (key: string): boolean => {
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  };

  let i = 1;
  for (; i < lines.length; i++) {
    const line = lines[i];
    if (line === "") {
      if (lines[i + 1] === "Its SOUL:") {
        const soulLines = lines.slice(i + 2);
        // S7: reject duplicate "Its SOUL:" markers so an injected newline in `Id:` / `Working folder:`
        // can never terminate the header early and bury the real `_mint_sheet` inside the collapsed SOUL.
        if (soulLines.some((s) => s.trim() === "Its SOUL:")) return null;
        soul = soulLines.join("\n");
        i = lines.length;
        break;
      }
      return null;
    }
    if (line === "Its SOUL:") {
      const soulLines = lines.slice(i + 1);
      if (soulLines.some((s) => s.trim() === "Its SOUL:")) return null;
      soul = soulLines.join("\n");
      i = lines.length;
      break;
    }

    let val: string | null;
    if ((val = prefixValue(line, "Id:")) !== null) {
      if (!claim("id")) return null;
      id = val;
    } else if ((val = prefixValue(line, "Working folder:")) !== null) {
      if (!claim("cwd")) return null;
      cwd = val;
    } else if ((val = prefixValue(line, "Role type:")) !== null) {
      if (!claim("roleType")) return null;
      const parsedRole = parseRoleType(val);
      if (!parsedRole) return null;
      roleType = parsedRole.roleType;
      skills = parsedRole.skills;
      skillsNote = parsedRole.skillsNote;
    } else if ((val = prefixValue(line, "Model:")) !== null) {
      if (!claim("model")) return null;
      model = parseModel(val);
      if (!model) return null;
    } else if ((val = prefixValue(line, "Reasoning effort:")) !== null) {
      if (!claim("effort")) return null;
      effort = parseReasoningEffort(val);
      if (!effort) return null;
    } else if ((val = prefixValue(line, "Use for:")) !== null) {
      if (!claim("useFor")) return null;
      useFor = val;
    } else if ((val = prefixValue(line, "Not for:")) !== null) {
      if (!claim("notFor")) return null;
      notFor = val;
    } else if ((val = prefixValue(line, "Second Brain:")) !== null) {
      if (!claim("vault")) return null;
      vault = parseVault(val);
      if (!vault) return null;
    } else if ((val = prefixValue(line, "Tools left out:")) !== null) {
      if (!claim("tools")) return null;
      const parsedTools = parseToolsLeftOut(val);
      toolsLeftOut = parsedTools.toolsLeftOut;
      toolsNote = parsedTools.toolsNote;
    } else if ((val = prefixValue(line, "Its scheduled results:")) !== null) {
      if (!claim("scheduledResults")) return null;
      scheduledResults = val;
    } else if ((val = prefixValue(line, "First job:")) !== null) {
      if (!claim("firstJob")) return null;
      firstJob = val;
    } else if ((val = prefixValue(line, "Turn budget:")) !== null) {
      if (!claim("turnBudget")) return null;
      turnBudget = parseTurnBudget(val);
      if (!turnBudget) return null;
    } else if ((val = prefixValue(line, "Routine:")) !== null) {
      if (!claim("routine")) return null;
      routine = parseRoutine(val);
    } else {
      const doneMatch = DONE_WHEN.exec(line);
      if (doneMatch) {
        const check = doneMatch[1].trim();
        if (check) checks.push(check);
      } else {
        // Any unrecognized line triggers a verbatim fallback so nothing is ever hidden or lost.
        return null;
      }
    }
  }

  // Require at least Role type and Second Brain so legacy minimal fleet-mint payloads fall back verbatim.
  if (!roleType || !vault) return null;

  // Belt-and-suspenders (S7): if the payload anywhere contains the bridge's ticked write-access line,
  // never render a non-write structured card (fall back verbatim so `action.writesNotes` always warns).
  if (/^Second Brain:\s*\[x\]\s*read and write/im.test(revealed.text) && vault.level !== "write") {
    return null;
  }

  const finalVault: MintVaultAccess =
    vault.level === "read" && /\bterminal\b/i.test(toolsNote)
      ? {
          ...vault,
          note: "Can read your notes, not change them. The terminal stays off so it cannot edit notes.",
        }
      : vault;

  return {
    name,
    role: roleParen ?? "",
    id,
    cwd,
    roleType,
    skills,
    skillsNote,
    model,
    effort,
    useFor,
    notFor,
    vault: finalVault,
    toolsLeftOut,
    toolsNote,
    scheduledResults,
    routine,
    firstJob,
    turnBudget,
    checks,
    soul,
    soulTruncated: soul.endsWith("…"),
    hiddenCount: revealed.hidden,
    collapsedPadding: revealed.collapsed,
  };
}
