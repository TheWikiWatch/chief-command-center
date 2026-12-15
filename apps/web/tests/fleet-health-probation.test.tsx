import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/components/bot-face", () => ({ BotFace: () => null, faceProps: () => ({}) }));

import { FleetHealth } from "@/components/fleet-health";
import { flagMessage, resolveSkillKey, type Flag, type FleetHealth as Health, type SkillSummary } from "@/lib/fleet-health";
import type { Person } from "@/lib/types";

const now = Date.now() / 1000;

function makeSkill(key: string, scope: string, skill: string, name: string): SkillSummary {
  return {
    key,
    scope,
    skill,
    name,
    files: 1,
    edits48h: 0,
    edits7d: 1,
    edits30d: 1,
    size: 2400,
    size14d: null,
    skillMdSize: 2400,
    lastAt: now - 3 * 86400,
    sources: { review: 1, outside: 0 },
    episodes: [
      {
        id: "ep1",
        start: now - 3 * 86400,
        end: now - 3 * 86400,
        edits: 1,
        firstId: 11,
        lastId: 11,
        verdict: { label: "too early", why: "judged in 11d" },
      },
    ],
    changes: [
      {
        id: 11,
        sha: "d".repeat(64),
        file: "SKILL.md",
        change: "added",
        at: now - 3 * 86400,
        source: `minted (${scope})`,
        added: 20,
        removed: 0,
        canRevert: false,
        newer: 0,
        episode: "ep1",
      },
    ],
  };
}

const emptyRuntime = {
  crashes24h: 0,
  crashes7d: 0,
  crashGroups: [],
  lastCrashAt: null,
  compactionsToday: 0,
  curator: null,
  distill: null,
  rosterReview: null,
};

const baseFresh: Health = {
  ok: true,
  generatedAt: now - 60,
  ageSeconds: 60,
  desks: [],
  skills: [],
  newHelpers: [],
  changes: [],
  changes7d: 0,
  runtime: emptyRuntime,
  proposals: [],
  flags: [],
  hiddenFlags: [],
};

const people: Person[] = [
  { id: "sage", name: "Sage - Researcher" } as Person,
  { id: "wren", name: "Wren - Editor" } as Person,
  { id: "quinn", name: "Quinn - Analyst" } as Person,
];

function stubReport(data: Health) {
  const acks: Record<string, { action: "fine" | "asked"; at: number }> = {};
  const calls: { url: string; body?: unknown }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const body = init?.body ? JSON.parse(String(init.body)) : undefined;
      calls.push({ url: String(url), body });
      if (String(url).startsWith("/api/fleet/flag")) {
        acks[body.subject] = { action: body.action, at: Date.now() / 1000 };
        return Response.json({ ok: true });
      }
      const all = [...(data.flags || []), ...(data.hiddenFlags || [])];
      const subject = (f: Flag) => f.subject || f.id;
      return Response.json({
        ...data,
        flags: all.filter((f) => !acks[subject(f)]),
        hiddenFlags: all.filter((f) => acks[subject(f)]).map((f) => ({ ...f, ack: acks[subject(f)] })),
      });
    }),
  );
  return calls;
}

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Fleet Health fresh install and probation", () => {
  it("renders a calm fresh-install state when Desks is 0 and hides New helpers when empty", async () => {
    stubReport(baseFresh);
    render(<FleetHealth people={[]} />);
    expect(await screen.findByText("No desk activity yet")).toBeInTheDocument();
    expect(screen.getByText(/Once Nova and any helpers start finishing cards, Fleet Health tracks/)).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "New helpers" })).not.toBeInTheDocument();
    const desksSection = screen.getByRole("heading", { name: "Desks" }).closest("section")!;
    expect(desksSection.querySelector("ul")).toBeNull();
  });

  it("stays compatible with an older report lacking newHelpers", async () => {
    const legacy = { ...baseFresh };
    delete legacy.newHelpers;
    stubReport(legacy);
    render(<FleetHealth people={[]} />);
    expect(await screen.findByText("No desk activity yet")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "New helpers" })).not.toBeInTheDocument();
  });

  it("renders New helpers with probation badges, timing, rework, and role-skill statuses", async () => {
    stubReport({
      ...baseFresh,
      newHelpers: [
        {
          desk: "sage",
          name: "Sage",
          roleType: "researcher",
          bornAt: now - 16 * 86400,
          days: 16,
          probation: "pending",
          firstCard: "card-1",
          daysToFirstDone: null,
          rework: 0,
          roleSkills: [
            { skill: "brief-writer", loaded: false, pinned: true, present: true },
            { skill: "source-check", loaded: false, pinned: true, present: false },
          ],
          vault: "read",
          templateVersion: 1,
        },
        {
          desk: "wren",
          name: "Wren",
          roleType: "editor",
          bornAt: now - 10 * 86400,
          days: 10,
          probation: "passed",
          firstCard: "card-2",
          daysToFirstDone: 1.5,
          rework: 0,
          roleSkills: [{ skill: "copy-pass", loaded: true, pinned: true, present: true }],
          vault: "none",
          templateVersion: 1,
        },
        {
          desk: "quinn",
          name: "Quinn",
          roleType: "analyst",
          bornAt: now - 9 * 86400,
          days: 9,
          probation: "needs work",
          firstCard: "card-3",
          daysToFirstDone: null,
          rework: 2,
          roleSkills: [{ skill: "sheet-audit", loaded: true, pinned: true, present: true }],
          vault: "none",
          templateVersion: 1,
        },
      ],
    });
    render(<FleetHealth people={people} />);

    const heading = await screen.findByRole("heading", { name: "New helpers" });
    const section = heading.closest("section")!;
    expect(within(section).getByText("Sage")).toBeInTheDocument();
    expect(within(section).getByText("researcher")).toBeInTheDocument();
    expect(within(section).getByText("First job pending")).toBeInTheDocument();
    expect(within(section).getByText("Passed")).toBeInTheDocument();
    expect(within(section).getByText("Needs work")).toBeInTheDocument();
    expect(within(section).getByText(/first done in 1\.5d/)).toBeInTheDocument();
    expect(within(section).getByText(/2 rework/)).toBeInTheDocument();

    const sageSkills = within(section).getByRole("list", { name: "Sage role skills" });
    expect(within(sageSkills).getByText("brief-writer")).toBeInTheDocument();
    expect(within(sageSkills).getByText("· not loaded yet")).toBeInTheDocument();
    expect(within(sageSkills).getByText("source-check")).toBeInTheDocument();
    expect(within(sageSkills).getByText("· missing")).toBeInTheDocument();

    const wrenSkills = within(section).getByRole("list", { name: "Wren role skills" });
    expect(within(wrenSkills).getByText("copy-pass")).toBeInTheDocument();
    expect(within(wrenSkills).getByText("· loaded")).toBeInTheDocument();
  });

  it("shows Ask Nova with tailored prompts for helper flags and jumps to matching skills", async () => {
    const idleFlag: Flag = {
      id: "helper-idle:sage:card-1",
      subject: "helper-idle:sage",
      evidenceAt: null,
      kind: "helper",
      severity: "warn",
      desk: "sage",
      title: "Sage hasn't finished its first job in 16 days",
      detail: "A new helper should pass its first job in its first week.",
    };
    const archivedFlag: Flag = {
      id: "role-skill-archived:sage:source-check",
      subject: "role-skill-archived:sage:source-check",
      evidenceAt: null,
      kind: "helper",
      severity: "warn",
      desk: "sage",
      skill: "sage/source-check",
      title: "Sage's source-check skill is gone",
      detail: "Its role skill was pinned at birth but isn't in its skills any more.",
    };
    const unusedExactFlag: Flag = {
      id: "role-skill-unused:sage:brief-writer",
      subject: "role-skill-unused:sage:brief-writer",
      evidenceAt: null,
      kind: "helper",
      severity: "info",
      desk: "sage",
      skill: "sage/research/brief-writer",
      title: "Sage never loaded brief-writer",
      detail: "In 16 days its own role skill wasn't used once.",
    };
    const unusedLegacyBareFlag: Flag = {
      id: "role-skill-unused:wren:copy-pass",
      subject: "role-skill-unused:wren:copy-pass",
      evidenceAt: null,
      kind: "helper",
      severity: "info",
      desk: "wren",
      skill: "copy-pass",
      title: "Wren never loaded copy-pass",
      detail: "Legacy bare skill name from an older report.",
    };

    const calls = stubReport({
      ...baseFresh,
      skills: [
        makeSkill("sage/research/brief-writer", "sage", "research/brief-writer", "brief-writer"),
        makeSkill("wren/editorial/copy-pass", "wren", "editorial/copy-pass", "copy-pass"),
      ],
      flags: [idleFlag, archivedFlag, unusedExactFlag, unusedLegacyBareFlag],
    });
    const send = vi.fn(async () => undefined);
    render(<FleetHealth people={people} onSendToChief={send} />);

    // Stalled first job: Ask Nova sends tailored prompt, no Show changes button
    const idleItem = (await screen.findByText(idleFlag.title)).closest("li")!;
    expect(within(idleItem).queryByRole("button", { name: "Show changes" })).toBeNull();
    fireEvent.click(within(idleItem).getByRole("button", { name: "Ask Nova" }));
    await waitFor(() => expect(send).toHaveBeenCalledWith(flagMessage(idleFlag)));
    expect(flagMessage(idleFlag)).toContain("blocking helper sage's first job");
    expect(calls.find((c) => c.url === "/api/fleet/flag")?.body).toEqual({ subject: "helper-idle:sage", action: "asked" });

    // Missing skill not in report.skills: no dead Show changes button, still has Ask Nova
    const archivedItem = screen.getByText(archivedFlag.title).closest("li")!;
    expect(within(archivedItem).queryByRole("button", { name: "Show changes" })).toBeNull();
    expect(within(archivedItem).getByRole("button", { name: "Ask Nova" })).toBeInTheDocument();
    expect(flagMessage(archivedFlag)).toContain("removed or archived");

    // Exact key match opens the matching skill row
    const exactItem = screen.getByText(unusedExactFlag.title).closest("li")!;
    fireEvent.click(within(exactItem).getByRole("button", { name: "Show changes" }));
    expect(await screen.findByText(/1 by background review/)).toBeInTheDocument();
    expect(flagMessage(unusedExactFlag)).toContain("hasn't been loaded");

    // Legacy bare skill name still resolves to wren's skill and opens it
    const legacyItem = screen.getByText(unusedLegacyBareFlag.title).closest("li")!;
    fireEvent.click(within(legacyItem).getByRole("button", { name: "Show changes" }));
    const copyRow = document.getElementById("skill-wren-editorial-copy-pass")!;
    expect(copyRow.querySelector("button")?.getAttribute("aria-expanded")).toBe("true");
  });

  it("flagMessage handles generic helper flags and resolveSkillKey handles exact, colon, and bare forms", () => {
    const other: Flag = {
      id: "helper-custom:sage",
      kind: "helper",
      severity: "info",
      desk: "sage",
      title: "Sage needs a check",
      detail: "Something unexpected happened.",
    };
    expect(flagMessage(other)).toContain("review helper sage's setup");

    const skills: SkillSummary[] = [
      makeSkill("sage/research/brief-writer", "sage", "research/brief-writer", "brief-writer"),
      makeSkill("wren/brief-writer", "wren", "brief-writer", "brief-writer"),
      makeSkill("quinn:sheet-audit", "quinn", "sheet-audit", "sheet-audit"),
    ];
    expect(resolveSkillKey(skills, "sage/research/brief-writer", "sage")).toBe("sage/research/brief-writer");
    expect(resolveSkillKey(skills, "quinn:sheet-audit", "quinn")).toBe("quinn:sheet-audit");
    expect(resolveSkillKey(skills, "sage:brief-writer", "sage")).toBe("sage/research/brief-writer");
    expect(resolveSkillKey(skills, "brief-writer", "wren")).toBe("wren/brief-writer");
    expect(resolveSkillKey([skills[1]], "brief-writer", "sage")).toBeNull();
    expect(resolveSkillKey(skills, "sheet-audit")).toBe("quinn:sheet-audit");
    expect(resolveSkillKey(skills, "unknown-skill", "sage")).toBeNull();
  });
});
