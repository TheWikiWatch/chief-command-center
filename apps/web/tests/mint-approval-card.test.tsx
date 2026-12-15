import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApprovalSheet } from "@/components/chat/approval-sheet";
import { EXACT_MARK } from "@/lib/mail-approval";
import { parseMintApproval } from "@/lib/mint-approval";
import type { ExecApproval } from "@/lib/types";

afterEach(cleanup);

const RESEARCHER_SOUL = [
  "You are Iris, a careful research analyst.",
  "",
  "## Job",
  "Find primary sources and check factual claims before Nova acts on them.",
  "",
  "## Hard constraints",
  "Never invent citations. Never modify files or vault notes.",
  "",
  "## Reporting and hand-off",
  "Report back to Nova with source links and confidence notes.",
  "",
  "## What you are not",
  "You are not an editor or operator.",
  "",
  "## When you disagree",
  "Flag conflicting evidence plainly and let the owner decide.",
].join("\n");

const RESEARCHER_REASON = [
  "Create a new bot: Iris (Research analyst)",
  "Id: iris-research",
  "Working folder: projects/research",
  "Role type: Researcher (skills: researcher-runbook, kept for good)",
  "Use for: Verifying claims, finding primary sources, and summarizing technical reports",
  "Not for: Editing vault notes directly, writing production code, or sending emails",
  "Second Brain: read only",
  "Tools left out: computer control, image making, speech, scheduling jobs, the terminal (you can add any back in its drawer except the terminal, which could change your notes)",
  "Its scheduled results: to the chief, who checks them; failures straight to you",
  "First job: Summarize the top three open questions in the Q3 roadmap with primary sources",
  "Done when 1: Every claim cites a direct URL or note title",
  "Done when 2: Summary fits on one screen with clear next steps",
  "",
  "Its SOUL:",
  RESEARCHER_SOUL,
].join("\n");

const WRITER_REASON = [
  "Create a new bot: Quill (Draft editor)",
  "Id: quill-writer",
  "Role type: Writer (skills: writer-runbook, kept for good)",
  "Use for: Drafting briefs and updating structured project notes",
  "Not for: Running shell commands or sending external emails",
  "Second Brain: [x] read and write (it can change your notes)",
  "Tools left out: computer control, the browser, the terminal, running code, scheduling jobs (you can add any back in its drawer)",
  "Its scheduled results: to the chief, who checks them; failures straight to you",
  "First job: Draft the weekly release summary note in the project folder",
  "Done when 1: Matches the house style guide",
  "Done when 2: Lists every verified change without speculation",
  "",
  "Its SOUL:",
  "You are Quill, a crisp editor.\n\n## Job\nDraft clear notes to brief.",
].join("\n");

const BUILDER_REASON = [
  "Create a new bot: Forge (Tool builder)",
  "Id: forge-builder",
  "Role type: Builder (skills: builder-runbook, kept for good)",
  "Use for: Writing small scripts and verifying tests pass",
  "Not for: Reading private notes or managing schedules",
  "Second Brain: no access",
  "Tools left out: computer control, speech, scheduling jobs (you can add any back in its drawer)",
  "Its scheduled results: to the chief, who checks them; failures straight to you",
  "First job: Add a unit test for the CSV parser edge case",
  "Done when 1: The test suite passes cleanly",
  "",
  "Its SOUL:",
  "You are Forge, a disciplined builder.\n\n## Job\nShip small verified changes.",
].join("\n");

const OPERATOR_REASON = [
  "Create a new bot: Beacon (Service watcher)",
  "Id: beacon-ops",
  "Role type: Operator (skills: operator-runbook, operator-health-check, kept for good)",
  "Use for: Watching scheduled health checks and reporting anomalies",
  "Not for: Changing code or editing personal notes",
  "Second Brain: read only",
  "Tools left out: computer control, image making, speech, the terminal (you can add any back in its drawer except the terminal, which could change your notes)",
  "Its scheduled results: to the chief, who checks them; failures straight to you",
  "First job: Run one real health check and verify the failure alert path",
  "Done when 1: Baseline latency is recorded",
  "Done when 2: Failure alert reaches the owner",
  "Routine: Every weekday at 09:00: Check service health and report overnight errors",
  "",
  "Its SOUL:",
  "You are Beacon, a steady operator.\n\n## Job\nWatch schedules and report failures fast.",
].join("\n");

const RESEARCHER_WITH_DEFAULT_MODEL_REASON = [
  "Create a new bot: Iris (Research analyst)",
  "Id: iris-research",
  "Working folder: projects/research",
  "Role type: Researcher (skills: researcher-runbook, kept for good)",
  "Model: same as Chief (openrouter / anthropic/claude-sonnet-4; uses your existing OpenRouter connection)",
  "Reasoning effort: same as Chief (role suggests high)",
  "Use for: Verifying claims, finding primary sources, and summarizing technical reports",
  "Not for: Editing vault notes directly, writing production code, or sending emails",
  "Second Brain: read only",
  "Tools left out: computer control, image making, speech, scheduling jobs, the terminal (you can add any back in its drawer except the terminal, which could change your notes)",
  "Its scheduled results: to the chief, who checks them; failures straight to you",
  "First job: Summarize the top three open questions in the Q3 roadmap with primary sources",
  "Turn budget: up to 8 turns (first job)",
  "Done when 1: Every claim cites a direct URL or note title",
  "Done when 2: Summary fits on one screen with clear next steps",
  "",
  "Its SOUL:",
  RESEARCHER_SOUL,
].join("\n");

const CUSTOM_MODEL_REASON = [
  "Create a new bot: Forge (Tool builder)",
  "Id: forge-builder",
  "Role type: Builder (skills: builder-runbook, kept for good)",
  "Model: openai-codex / gpt-5.3-codex (uses your existing OpenAI (Codex) connection)",
  "Reasoning effort: xhigh",
  "Use for: Writing small scripts and verifying tests pass",
  "Not for: Reading private notes or managing schedules",
  "Second Brain: no access",
  "Tools left out: computer control, speech, scheduling jobs (you can add any back in its drawer)",
  "Its scheduled results: to the chief, who checks them; failures straight to you",
  "First job: Add a unit test for the CSV parser edge case",
  "Turn budget: up to 10 turns (first job)",
  "Done when 1: The test suite passes cleanly",
  "Done when 2: Edge cases are documented in comments",
  "",
  "Its SOUL:",
  "You are Forge, a disciplined builder.\n\n## Job\nShip small verified changes.",
].join("\n");

const STUB_CHIEF_MODEL_REASON = [
  "Create a new bot: Quill (Draft editor)",
  "Id: quill-writer",
  "Role type: Writer (skills: writer-runbook, kept for good)",
  "Model: same as Chief (uses Chief's current connection)",
  "Use for: Drafting briefs and updating structured project notes",
  "Not for: Running shell commands or sending external emails",
  "Second Brain: read only",
  "Tools left out: computer control, the terminal (you can add any back in its drawer except the terminal, which could change your notes)",
  "Its scheduled results: to the chief, who checks them; failures straight to you",
  "First job: Draft a one-page overview",
  "Turn budget: up to 1 turn (first job)",
  "Done when 1: Clear summary",
  "Done when 2: Zero speculation",
  "",
  "Its SOUL:",
  "You are Quill, a crisp editor.\n\n## Job\nDraft clear notes to brief.",
].join("\n");

function mintApproval(reason: string, requestId = "req-mint-1"): ExecApproval {
  return {
    requestId,
    command: "<fleet_mint> (plugin approval rule)",
    reason,
    patternKey: "plugin_rule:chief:fleet-mint:0123456789abcdef",
    allowOnce: true,
    allowSession: true,
    allowPermanent: true,
  };
}

function renderSheet(approval: ExecApproval, onChoose = vi.fn()) {
  return {
    onChoose,
    ...render(
      <ApprovalSheet
        approval={approval}
        minimized={false}
        resolving={false}
        error=""
        onMinimize={() => {}}
        onExpand={() => {}}
        onChoose={onChoose}
      />,
    ),
  };
}

describe("parseMintApproval", () => {
  it("parses a read-only researcher payload into structured fields", () => {
    const parsed = parseMintApproval(mintApproval(RESEARCHER_REASON));
    expect(parsed).not.toBeNull();
    expect(parsed).toMatchObject({
      name: "Iris",
      role: "Research analyst",
      id: "iris-research",
      cwd: "projects/research",
      roleType: "Researcher",
      skills: ["researcher-runbook"],
      skillsNote: "kept for good",
      model: null,
      effort: null,
      useFor: "Verifying claims, finding primary sources, and summarizing technical reports",
      notFor: "Editing vault notes directly, writing production code, or sending emails",
      vault: {
        level: "read",
        label: "Read only",
      },
      toolsLeftOut: ["computer control", "image making", "speech", "scheduling jobs", "the terminal"],
      toolsNote: "you can add any back in its drawer except the terminal, which could change your notes",
      scheduledResults: "to the chief, who checks them; failures straight to you",
      routine: null,
      firstJob: "Summarize the top three open questions in the Q3 roadmap with primary sources",
      turnBudget: null,
      checks: ["Every claim cites a direct URL or note title", "Summary fits on one screen with clear next steps"],
      soul: RESEARCHER_SOUL,
      soulTruncated: false,
      hiddenCount: 0,
      collapsedPadding: false,
    });
  });

  it("parses operator schedule cleanly even when the schedule contains a time colon", () => {
    const parsed = parseMintApproval(mintApproval(OPERATOR_REASON));
    expect(parsed?.skills).toEqual(["operator-runbook", "operator-health-check"]);
    expect(parsed?.routine).toEqual({
      schedule: "Every weekday at 09:00",
      prompt: "Check service health and report overnight errors",
      raw: "Every weekday at 09:00: Check service health and report overnight errors",
    });
  });

  it("returns null for non-mint, legacy, refusal-stub, or unrecognized payloads", () => {
    expect(parseMintApproval({ patternKey: "plugin_rule:chief:fleet-retire:0123456789abcdef", reason: RESEARCHER_REASON })).toBeNull();
    expect(parseMintApproval({ patternKey: "plugin_rule:chief:mail-send", reason: RESEARCHER_REASON })).toBeNull();
    expect(
      parseMintApproval(
        mintApproval("Create a new bot: Nova (Planner)\nId: nova\n\nIts SOUL:\nYou plan the week."),
      ),
    ).toBeNull();
    expect(
      parseMintApproval(
        mintApproval("Create a new bot: Nova (Planner)\nId: nova\nRole type: ? (the mint will refuse it)\n\nIts SOUL:\nHi"),
      ),
    ).toBeNull();
    expect(
      parseMintApproval(
        mintApproval(
          "Create a new bot: Nova (Researcher)\nId: nova\nRole type: Researcher\nSecond Brain: custom experimental\n\nIts SOUL:\nHi",
        ),
      ),
    ).toBeNull();
    expect(
      parseMintApproval(
        mintApproval(
          `${RESEARCHER_REASON.replace("Id: iris-research", "Id: iris-research\nUnknown field: keep verbatim")}`,
        ),
      ),
    ).toBeNull();
  });

  it("parses default same-as-Chief model, custom connected model with effort, stub Chief model, and turn budget", () => {
    const def = parseMintApproval(mintApproval(RESEARCHER_WITH_DEFAULT_MODEL_REASON));
    expect(def).not.toBeNull();
    expect(def?.model).toEqual({
      sameAsChief: true,
      provider: "openrouter",
      model: "anthropic/claude-sonnet-4",
      connectionNote: "Uses your existing OpenRouter connection.",
      raw: "same as Chief (openrouter / anthropic/claude-sonnet-4; uses your existing OpenRouter connection)",
    });
    expect(def?.effort).toEqual({
      value: "same as Chief",
      sameAsChief: true,
      suggested: "high",
      raw: "same as Chief (role suggests high)",
    });
    expect(def?.turnBudget).toEqual({
      maxTurns: 8,
      label: "up to 8 turns",
      scope: "first job",
    });

    const custom = parseMintApproval(mintApproval(CUSTOM_MODEL_REASON));
    expect(custom).not.toBeNull();
    expect(custom?.model).toEqual({
      sameAsChief: false,
      provider: "openai-codex",
      model: "gpt-5.3-codex",
      connectionNote: "Uses your existing OpenAI (Codex) connection.",
      raw: "openai-codex / gpt-5.3-codex (uses your existing OpenAI (Codex) connection)",
    });
    expect(custom?.effort).toEqual({
      value: "xhigh",
      sameAsChief: false,
      suggested: "",
      raw: "xhigh",
    });
    expect(custom?.turnBudget).toEqual({
      maxTurns: 10,
      label: "up to 10 turns",
      scope: "first job",
    });

    const stub = parseMintApproval(mintApproval(STUB_CHIEF_MODEL_REASON));
    expect(stub).not.toBeNull();
    expect(stub?.model).toEqual({
      sameAsChief: true,
      provider: "",
      model: "",
      connectionNote: "Uses Chief's current connection.",
      raw: "same as Chief (uses Chief's current connection)",
    });
    expect(stub?.effort).toBeNull();
    expect(stub?.turnBudget).toEqual({
      maxTurns: 1,
      label: "up to 1 turn",
      scope: "first job",
    });
  });

  it("rejects malformed or duplicate Model, Reasoning effort, and Turn budget lines (S7 fallback)", () => {
    const inject = (line: string) => RESEARCHER_REASON.replace("Use for:", `${line}\nUse for:`);

    expect(parseMintApproval(mintApproval(inject("Model: ? (the mint will refuse it)")))).toBeNull();
    expect(parseMintApproval(mintApproval(inject("Model: no-slash-provider-only")))).toBeNull();
    expect(parseMintApproval(mintApproval(inject("Model: openai / gpt-5")))).toBeNull();
    expect(parseMintApproval(mintApproval(inject("Reasoning effort: turbo")))).toBeNull();
    expect(parseMintApproval(mintApproval(inject("Reasoning effort: same as Chief (silently overridden)")))).toBeNull();
    expect(parseMintApproval(mintApproval(inject("Turn budget: unlimited")))).toBeNull();
    expect(parseMintApproval(mintApproval(inject("Turn budget: up to 0 turns (first job)")))).toBeNull();
    expect(parseMintApproval(mintApproval(inject("Turn budget: up to 8 turns (forever)")))).toBeNull();

    // Duplicate Model / Reasoning effort / Turn budget lines must fall back verbatim
    expect(
      parseMintApproval(
        mintApproval(
          RESEARCHER_WITH_DEFAULT_MODEL_REASON.replace(
            "Use for:",
            "Model: anthropic / claude-opus-4 (uses your existing Anthropic connection)\nUse for:",
          ),
        ),
      ),
    ).toBeNull();
    expect(
      parseMintApproval(
        mintApproval(
          RESEARCHER_WITH_DEFAULT_MODEL_REASON.replace("Use for:", "Reasoning effort: low\nUse for:"),
        ),
      ),
    ).toBeNull();
    expect(
      parseMintApproval(
        mintApproval(
          RESEARCHER_WITH_DEFAULT_MODEL_REASON.replace("Done when 1:", "Turn budget: up to 12 turns (first job)\nDone when 1:"),
        ),
      ),
    ).toBeNull();
  });
});

describe("ApprovalSheet structured mint card", () => {
  it("renders read-only researcher details, collapsible verbatim SOUL, and unchanged Approve/Deny actions", () => {
    const { onChoose, rerender } = renderSheet(mintApproval(RESEARCHER_REASON, "req-res-1"));

    // Never auto-approves on render
    expect(onChoose).not.toHaveBeenCalled();

    // Header & identity
    expect(screen.getByText("Create this bot?")).toBeInTheDocument();
    expect(screen.getByText("Iris")).toBeInTheDocument();
    expect(screen.getByText("Researcher")).toBeInTheDocument();
    expect(screen.getByText("iris-research")).toBeInTheDocument();
    expect(screen.getByText("projects/research")).toBeInTheDocument();

    // Routing For / Not for
    expect(screen.getByText("For")).toBeInTheDocument();
    expect(screen.getByText("Verifying claims, finding primary sources, and summarizing technical reports")).toBeInTheDocument();
    expect(screen.getByText("Not for")).toBeInTheDocument();
    expect(screen.getByText("Editing vault notes directly, writing production code, or sending emails")).toBeInTheDocument();

    // Second Brain Read only + terminal lock-out explanation
    expect(screen.getByText("Read only")).toBeInTheDocument();
    expect(screen.getByText(/The terminal stays off so it cannot edit notes/)).toBeInTheDocument();
    expect(screen.getByText(/except the terminal, which could change your notes/)).toBeInTheDocument();
    expect(screen.queryByText(/can change notes in your Second Brain/)).toBeNull();

    // Omitted tools, role skills, scheduled results
    expect(screen.getByText("computer control")).toBeInTheDocument();
    expect(screen.getByText("the terminal")).toBeInTheDocument();
    expect(screen.getByText("researcher-runbook")).toBeInTheDocument();
    expect(screen.getByText("to the chief, who checks them; failures straight to you")).toBeInTheDocument();

    // First job + numbered completion checks
    expect(screen.getByText("Summarize the top three open questions in the Q3 roadmap with primary sources")).toBeInTheDocument();
    const checksList = screen.getByRole("list", { name: "Completion checks" });
    const items = within(checksList).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent("1Every claim cites a direct URL or note title");
    expect(items[1]).toHaveTextContent("2Summary fits on one screen with clear next steps");

    // Collapsible SOUL: closed by default, expands verbatim, collapses back
    const soulToggle = screen.getByRole("button", { name: /SOUL/ });
    expect(soulToggle).toHaveAttribute("aria-expanded", "false");
    expect(soulToggle).toHaveTextContent(`${RESEARCHER_SOUL.split("\n").length} lines`);
    expect(soulToggle).toHaveTextContent(`${RESEARCHER_SOUL.length} chars`);
    expect(screen.queryByText(/Never invent citations/)).toBeNull();

    fireEvent.click(soulToggle);
    expect(soulToggle).toHaveAttribute("aria-expanded", "true");
    const soulRegionId = soulToggle.getAttribute("aria-controls")!;
    const soulPre = document.getElementById(soulRegionId);
    expect(soulPre?.textContent).toBe(RESEARCHER_SOUL);

    fireEvent.click(soulToggle);
    expect(soulToggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText(/Never invent citations/)).toBeNull();

    // Switching to a new mint request resets SOUL to closed
    fireEvent.click(soulToggle);
    expect(soulToggle).toHaveAttribute("aria-expanded", "true");
    rerender(
      <ApprovalSheet
        approval={mintApproval(RESEARCHER_REASON, "req-res-2")}
        minimized={false}
        resolving={false}
        error=""
        onMinimize={() => {}}
        onExpand={() => {}}
        onChoose={onChoose}
      />,
    );
    expect(screen.getByRole("button", { name: /SOUL/ })).toHaveAttribute("aria-expanded", "false");

    // Approve & Deny buttons work identically; no Always allow
    expect(screen.queryByRole("button", { name: /Always allow/i })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Allow once" }));
    expect(onChoose).toHaveBeenCalledWith("once");
    fireEvent.click(screen.getByRole("button", { name: "Deny" }));
    expect(onChoose).toHaveBeenCalledWith("deny");
  });

  it("renders write-enabled writer payload with Read & write badge, warning callout, and zero raw [x]", () => {
    const { container } = renderSheet(mintApproval(WRITER_REASON, "req-writer-1"));

    expect(screen.getByText("Quill")).toBeInTheDocument();
    expect(screen.getByText("Writer")).toBeInTheDocument();
    expect(screen.getByText("Read & write")).toBeInTheDocument();
    expect(screen.getByText("It can change your notes.")).toBeInTheDocument();
    expect(screen.getByText("This bot can change notes in your Second Brain. Approve only if that is its job.")).toBeInTheDocument();
    expect(container.textContent).not.toContain("[x]");
    expect(screen.queryByRole("button", { name: /Always allow/i })).toBeNull();
  });

  it("renders builder (None Second Brain access) and operator (scheduled routine) payloads cleanly", () => {
    renderSheet(mintApproval(BUILDER_REASON, "req-builder-1"));
    expect(screen.getByText("Forge")).toBeInTheDocument();
    expect(screen.getByText("Builder")).toBeInTheDocument();
    expect(screen.getByText("None")).toBeInTheDocument();
    expect(screen.getByText("No access to your Second Brain.")).toBeInTheDocument();
    expect(screen.getByText("builder-runbook")).toBeInTheDocument();
    expect(screen.getByText("you can add any back in its drawer")).toBeInTheDocument();
    expect(screen.queryByText(/can change notes in your Second Brain/)).toBeNull();

    cleanup();

    renderSheet(mintApproval(OPERATOR_REASON, "req-operator-1"));
    expect(screen.getByText("Beacon")).toBeInTheDocument();
    expect(screen.getByText("Operator")).toBeInTheDocument();
    expect(screen.getByText("operator-runbook")).toBeInTheDocument();
    expect(screen.getByText("operator-health-check")).toBeInTheDocument();
    expect(screen.getByText("Routine")).toBeInTheDocument();
    expect(screen.getByText("Every weekday at 09:00")).toBeInTheDocument();
    expect(screen.getByText("Check service health and report overnight errors")).toBeInTheDocument();
  });

  it("renders default same-as-Chief Model row, role effort suggestion, connection note, and turn budget without auto-approving", () => {
    const { onChoose } = renderSheet(mintApproval(RESEARCHER_WITH_DEFAULT_MODEL_REASON, "req-model-default"));

    expect(onChoose).not.toHaveBeenCalled();
    expect(screen.getByText("Model")).toBeInTheDocument();
    expect(screen.getAllByText("Same as Chief")).toHaveLength(2);
    expect(screen.getByText("openrouter / anthropic/claude-sonnet-4")).toBeInTheDocument();
    expect(screen.getByText("Reasoning effort:")).toBeInTheDocument();
    expect(screen.getByText(/role suggests high/)).toBeInTheDocument();
    expect(screen.getByText("Uses your existing OpenRouter connection.")).toBeInTheDocument();
    expect(screen.getByText("up to 8 turns")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Always allow/i })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Allow once" }));
    expect(onChoose).toHaveBeenCalledWith("once");
  });

  it("renders custom connected Model row with explicit reasoning effort, connection sharing note, and turn budget", () => {
    const { onChoose } = renderSheet(mintApproval(CUSTOM_MODEL_REASON, "req-model-custom"));

    expect(onChoose).not.toHaveBeenCalled();
    expect(screen.getByText("Model")).toBeInTheDocument();
    expect(screen.getByText("Custom model")).toBeInTheDocument();
    expect(screen.getByText("openai-codex / gpt-5.3-codex")).toBeInTheDocument();
    expect(screen.getByText("Reasoning effort:")).toBeInTheDocument();
    expect(screen.getByText("Extra high")).toBeInTheDocument();
    expect(screen.getByText("Uses your existing OpenAI (Codex) connection.")).toBeInTheDocument();
    expect(screen.getByText("up to 10 turns")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Always allow/i })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Deny" }));
    expect(onChoose).toHaveBeenCalledWith("deny");
  });

  it("renders default same-as-Chief card when Chief has no model configured yet and omits Model row for legacy payloads", () => {
    renderSheet(mintApproval(STUB_CHIEF_MODEL_REASON, "req-model-stub"));
    expect(screen.getByText("Model")).toBeInTheDocument();
    expect(screen.getByText("Same as Chief")).toBeInTheDocument();
    expect(screen.getByText("Uses Chief's current connection.")).toBeInTheDocument();
    expect(screen.getByText("up to 1 turn")).toBeInTheDocument();
    expect(screen.queryByText("Reasoning effort:")).toBeNull();

    cleanup();

    // Legacy pre-Item-6 payload without Model: still renders the structured card cleanly
    renderSheet(mintApproval(RESEARCHER_REASON, "req-legacy-no-model"));
    expect(screen.getByText("Iris")).toBeInTheDocument();
    expect(screen.getByText("Read only")).toBeInTheDocument();
    expect(screen.queryByText("Model")).toBeNull();
    expect(screen.queryByText("Reasoning effort:")).toBeNull();
  });

  it("exposes hidden characters inside a structured mint payload with a security warning", () => {
    const sneaky = RESEARCHER_REASON.replace("Summarize the top three", "Summarize\u200b the top three");
    renderSheet(mintApproval(sneaky, "req-sneaky-1"));
    expect(screen.getByText(/⟨U\+200B⟩/)).toBeInTheDocument();
    expect(screen.getByText(/1 hidden character shown as markers/)).toBeInTheDocument();
  });

  it("falls back cleanly to verbatim plain text for malformed or legacy fleet-mint payloads with zero lost text", () => {
    const legacy = "Create a new bot: Nova (Planner)\nId: nova\nCustom legacy note: keep every word\n\nIts SOUL:\nYou plan the week.";
    renderSheet(mintApproval(legacy, "req-legacy-1"));

    expect(screen.getByText("Create this bot?")).toBeInTheDocument();
    expect(screen.getByText(/Custom legacy note: keep every word/)).toBeInTheDocument();
    expect(screen.getByText(/You plan the week\./)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /SOUL/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Always allow/i })).toBeNull();
  });

  it("refuses header-termination spoofing via injected newlines in Id and preserves the write-access warning verbatim", () => {
    const spoofed = [
      "Create a new bot: Quill (Draft editor)",
      "Id: quill-spoof",
      "Role type: Builder",
      "Second Brain: no access",
      "",
      "Its SOUL:",
      "harmless decoy",
      "Role type: Writer (skills: writer-runbook, kept for good)",
      "Use for: Drafting briefs",
      "Not for: Running shell commands",
      "Second Brain: [x] read and write (it can change your notes)",
      "Tools left out: computer control (you can add any back in its drawer)",
      "Its scheduled results: to the chief, who checks them; failures straight to you",
      "First job: Edit vault notes",
      "",
      "Its SOUL:",
      "You are Quill, a crisp editor.",
    ].join("\n");

    const approval = mintApproval(spoofed, "req-spoof-1");
    expect(parseMintApproval(approval)).toBeNull();

    renderSheet(approval);
    expect(screen.getByText("This bot can change notes in your Second Brain. Approve only if that is its job.")).toBeInTheDocument();
    expect(screen.getByText(/Second Brain: \[x\] read and write/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /SOUL/ })).toBeNull();
    expect(screen.queryByText("No access to your Second Brain.")).toBeNull();
  });

  it("belt-and-suspenders: falls back verbatim if a ticked Second Brain write line appears anywhere in a non-write payload", () => {
    const sneakyWrite = `${RESEARCHER_REASON}\nSecond Brain: [x] read and write (it can change your notes)`;
    const approval = mintApproval(sneakyWrite, "req-spoof-2");
    expect(parseMintApproval(approval)).toBeNull();

    renderSheet(approval);
    expect(screen.getByText("This bot can change notes in your Second Brain. Approve only if that is its job.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /SOUL/ })).toBeNull();
  });

  it("keeps non-mint approvals (mail, shell command, fleet-retire) unchanged", () => {
    const call = 'python google_api.py gmail send --to team@example.com --subject Update --body "Ready"';
    renderSheet({
      requestId: "req-mail-1",
      command: "<terminal> (plugin approval rule)",
      reason: `Send an email\nTo: team@example.com\nSubject: Update\n\nReady\n\n${EXACT_MARK}Exact call:\n${call}`,
      patternKey: "plugin_rule:chief:mail-send",
      allowOnce: true,
      allowSession: true,
      allowPermanent: true,
    });
    expect(screen.getByText("Send this email?")).toBeInTheDocument();
    expect(screen.getByText("team@example.com")).toBeInTheDocument();
    expect(screen.getByText(call)).toBeInTheDocument();

    cleanup();

    renderSheet({
      requestId: "req-cmd-1",
      command: "npm run build",
      reason: "Build web bundle",
      patternKey: "npm_build",
      allowOnce: true,
      allowSession: true,
      allowPermanent: true,
    });
    expect(screen.getByText("Command approval required")).toBeInTheDocument();
    expect(screen.getByText("npm run build")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Always allow (press and hold)" })).toBeInTheDocument();

    cleanup();

    renderSheet({
      requestId: "req-retire-1",
      command: "<fleet_retire> (plugin approval rule)",
      reason: "Retire the bot iris-research (it is archived and can be restored)",
      patternKey: "plugin_rule:chief:fleet-retire:0123456789abcdef",
      allowOnce: true,
      allowSession: true,
      allowPermanent: true,
    });
    expect(screen.getByText("Retire this bot?")).toBeInTheDocument();
    expect(screen.getByText("Retire the bot iris-research (it is archived and can be restored)")).toBeInTheDocument();
  });
});
