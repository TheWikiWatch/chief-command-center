import { readFileSync } from "node:fs";
import path from "node:path";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { FleetInvite, ROLE_PACK_STARTERS, SPECIALIST_IDEAS } from "@/components/fleet/fleet-side";
import { TeamBody, TeamSheet } from "@/components/fleet/team-sheet";
import { OPEN_TEAM_EVENT } from "@/lib/settings-nav";
import type { Person } from "@/lib/types";

const EXPECTED_IDS = ["researcher", "writer", "builder", "operator", "reviewer"] as const;

function stubFleetFetch() {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = new URL(String(input), "http://127.0.0.1:3100");
      if (url.pathname.endsWith("/fleet")) {
        return Response.json({ ok: true, workers: [], archives: [] });
      }
      return Response.json({ ok: false, error: "not found" }, { status: 404 });
    }),
  );
}

function assertInterviewPrompt(prompt: string, id: string, label: string) {
  expect(prompt).toContain(label);
  expect(prompt).toContain(`role type: ${id}`);
  expect(prompt).toContain("fleet-builder");
  expect(prompt).toMatch(/what it's for and not for/i);
  expect(prompt).toMatch(/first real job/i);
  expect(prompt).toMatch(/2[–-]5 completion checks/i);
  expect(prompt).toMatch(/approval before you mint/i);
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
});

describe("role-pack starter catalog", () => {
  it("matches the exact 5 real role packs from role_packs.json and removes planner", () => {
    const rolePacksPath = path.resolve(__dirname, "../../../hermes/plugins/chief-dashboard-bridge/role_packs.json");
    const rolePacks = JSON.parse(readFileSync(rolePacksPath, "utf8")) as {
      roles: Record<string, { label: string; summary: string }>;
    };
    const realIds = Object.keys(rolePacks.roles);

    expect(ROLE_PACK_STARTERS.map((s) => s.id)).toEqual([...EXPECTED_IDS]);
    expect(ROLE_PACK_STARTERS.map((s) => s.id)).toEqual(realIds);
    expect(SPECIALIST_IDEAS).toBe(ROLE_PACK_STARTERS);

    for (const starter of ROLE_PACK_STARTERS) {
      expect(starter.label).toBe(rolePacks.roles[starter.id].label);
      expect(starter.tagline.trim().length).toBeGreaterThan(10);
      assertInterviewPrompt(starter.ask, starter.id, starter.label);
    }

    const joined = ROLE_PACK_STARTERS.map((s) => `${s.id} ${s.label} ${s.tagline} ${s.ask}`).join("\n");
    expect(joined).not.toMatch(/planner/i);
  });
});

describe("FleetInvite role-pack starters", () => {
  it("renders all 5 real role packs with accessible min-h-11 buttons and never shows A planner", () => {
    const onAsk = vi.fn();
    render(<FleetInvite onAsk={onAsk} />);

    const group = screen.getByRole("group", { name: "Role pack starters" });
    const buttons = within(group).getAllByRole("button");
    expect(buttons).toHaveLength(5);
    expect(screen.queryByText(/planner/i)).toBeNull();

    for (const starter of ROLE_PACK_STARTERS) {
      const btn = within(group).getByRole("button", { name: starter.label });
      expect(btn).toHaveClass("min-h-11");
      expect(btn).toHaveAccessibleDescription(starter.tagline);
      expect(within(btn).getByText(starter.tagline)).toBeInTheDocument();
    }
  });

  it("passes an interview-framing prompt naming the chosen role type to onAsk for every role pack", () => {
    const onAsk = vi.fn();
    render(<FleetInvite onAsk={onAsk} floating />);

    const group = screen.getByRole("group", { name: "Role pack starters" });
    expect(group).toHaveClass("sm:grid-cols-2");

    for (const starter of ROLE_PACK_STARTERS) {
      fireEvent.click(within(group).getByRole("button", { name: starter.label }));
    }

    expect(onAsk).toHaveBeenCalledTimes(5);
    ROLE_PACK_STARTERS.forEach((starter, index) => {
      const prompt = onAsk.mock.calls[index][0] as string;
      expect(prompt).toBe(starter.ask);
      assertInterviewPrompt(prompt, starter.id, starter.label);
    });
  });
});

describe("TeamSheet and TeamBody role-pack starters", () => {
  it("renders all 5 role packs in TeamBody, omits A planner, and sends the interview prompt on click", async () => {
    stubFleetFetch();
    const ask = vi.fn(async (_text: string) => undefined);
    render(<TeamBody people={[]} onAskChief={ask} />);

    const group = screen.getByRole("group", { name: "Role pack starters" });
    expect(within(group).getAllByRole("button")).toHaveLength(5);
    expect(screen.queryByText(/planner/i)).toBeNull();

    for (const starter of ROLE_PACK_STARTERS) {
      const btn = within(group).getByRole("button", { name: starter.label });
      expect(btn).toHaveClass("min-h-11");
      expect(btn).toHaveAccessibleDescription(starter.tagline);
      fireEvent.click(btn);
      await waitFor(() => expect(ask).toHaveBeenCalledWith(starter.ask));
      assertInterviewPrompt(starter.ask, starter.id, starter.label);
    }

    expect(ask).toHaveBeenCalledTimes(5);
  });

  it("renders all 5 role packs in TeamSheet when opened and passes the clicked starter to chat", async () => {
    stubFleetFetch();
    const ask = vi.fn(async (_text: string) => undefined);
    render(<TeamSheet phone={false} people={[]} onAskChief={ask} />);

    act(() => {
      window.dispatchEvent(new CustomEvent(OPEN_TEAM_EVENT, { detail: { tab: "team" } }));
    });

    const group = await screen.findByRole("group", { name: "Role pack starters" });
    expect(within(group).getAllByRole("button")).toHaveLength(5);
    expect(screen.queryByText(/planner/i)).toBeNull();

    fireEvent.click(within(group).getByRole("button", { name: "Operator" }));
    await waitFor(() => expect(ask).toHaveBeenCalledTimes(1));
    assertInterviewPrompt(ask.mock.calls[0][0], "operator", "Operator");
  });

  it("surfaces an error alert if clicking a role pack starter fails to reach chief", async () => {
    stubFleetFetch();
    const ask = vi.fn(async () => {
      throw new Error("bridge offline");
    });
    render(<TeamBody people={[]} onAskChief={ask} />);

    const group = screen.getByRole("group", { name: "Role pack starters" });
    fireEvent.click(within(group).getByRole("button", { name: "Reviewer" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/couldn't reach nova/i);
  });

  it("keeps the existing specialists list with role type, born date and probation intact", () => {
    stubFleetFetch();
    const bornAt = 1_790_000_000;
    const ada: Person = {
      id: "ada",
      name: "Ada - Researcher",
      title: "Ada - Researcher",
      description: "",
      section: "Team",
      shape: "circle",
      color: "#4f7cff",
      imageKind: "",
      custom: false,
      model: "deepseek/deepseek-chat",
      provider: "openrouter",
      flavor: "",
      isChief: false,
      ring: "idle",
      jobTitle: "",
      roleType: "researcher",
      bornAt,
      probation: "pending",
    };

    render(<TeamBody people={[ada]} onAskChief={vi.fn(async () => undefined)} />);

    expect(screen.getByRole("group", { name: "Role pack starters" })).toBeInTheDocument();
    const list = screen.getByRole("list", { name: "On the team" });
    expect(within(list).getByText("Ada")).toBeInTheDocument();
    expect(within(list).getByText("Researcher")).toBeInTheDocument();
    expect(within(list).getByText(`Born ${new Date(bornAt * 1000).toLocaleDateString()}`)).toBeInTheDocument();
    expect(within(list).getByText("First job pending")).toBeInTheDocument();
  });
});
