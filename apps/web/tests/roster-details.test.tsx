import { act, cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { TeamBody, TeamSheet } from "@/components/fleet/team-sheet";
import { BirthFacts, LookDrawer } from "@/components/look-drawer";
import { OPEN_TEAM_EVENT } from "@/lib/settings-nav";
import {
  formatBornDate,
  formatProbation,
  formatRoleType,
  hasMintDetails,
  probationTone,
  type HelperSetup,
  type Peek,
  type Person,
} from "@/lib/types";

type Handler = (body: Record<string, unknown>) => unknown;

function route(handlers: Record<string, Handler>) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://127.0.0.1:3100");
      const path = url.pathname.replace("/api/bridge/", "");
      const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : Object.fromEntries(url.searchParams);
      const handler = handlers[path];
      if (!handler) return Response.json({ ok: false, error: `no handler for ${path}` }, { status: 404 });
      return Response.json(handler(body));
    }),
  );
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
});

const person = (id: string, name: string, extra: Partial<Person> = {}): Person => ({
  id,
  name,
  title: name,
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
  ...extra,
});

const PENDING_BORN = 1_790_000_000;
const PASSED_BORN = 1_785_000_000;

const CHIEF = person("chief", "Nova - Chief of Staff", { isChief: true });
const ADA_PENDING = person("ada", "Ada - Researcher", {
  roleType: "researcher",
  bornAt: PENDING_BORN,
  probation: "pending",
});
const SAM_PASSED = person("sam", "Sam - Invoice Watcher", {
  roleType: "operator",
  bornAt: PASSED_BORN,
  probation: "passed",
});
const MILO_LEGACY = person("milo", "Milo - Ops Desk");

const BASE_MODELS = {
  ok: true,
  current: { provider: "openrouter", model: "deepseek/deepseek-chat" },
  groups: [{ provider: "openrouter", name: "OpenRouter", kind: "key", models: ["deepseek/deepseek-chat"] }],
};
const BASE_EFFORT = { ok: true, provider: "openrouter", model: "deepseek/deepseek-chat", effort: "", general: "medium", levels: ["low", "medium", "high"] };
const BASE_HELPERS = { ok: true, provider: "", model: "" };

function setupFor(overrides: Partial<HelperSetup> = {}): HelperSetup {
  return {
    roleType: "researcher",
    roleLabel: "Researcher",
    bornAt: PENDING_BORN,
    probation: "pending",
    firstJob: "Find three sources",
    acceptance: ["every claim has a source", "fits one screen"],
    vault: "read",
    pinned: ["researcher-runbook"],
    toolsOff: [],
    reportTo: "chief",
    guards: true,
    ...overrides,
  };
}

function peekFor(id: string, setup: HelperSetup | null): Peek {
  return {
    ok: true,
    id,
    description: "",
    model: { provider: "openrouter", default: "deepseek/deepseek-chat" },
    job: { title: "", status: "idle", kanbanStatus: "" },
    flavor: {},
    setup,
  };
}

describe("mint-record roster detail formatters", () => {
  it("formats known role types, valid dates and probation statuses cleanly", () => {
    expect(formatRoleType("researcher")).toBe("Researcher");
    expect(formatRoleType("operator")).toBe("Operator");
    expect(formatRoleType("reviewer", "Code reviewer")).toBe("Code reviewer");
    expect(formatRoleType("custom")).toBe("Custom");
    expect(formatBornDate(PENDING_BORN)).toBe(new Date(PENDING_BORN * 1000).toLocaleDateString());
    expect(formatProbation("pending")).toBe("First job pending");
    expect(formatProbation("passed")).toBe("Passed");
    expect(formatProbation("needs work")).toBe("Needs work");
    expect(probationTone("pending")).toBe("warn");
    expect(probationTone("passed")).toBe("ok");
    expect(probationTone("needs work")).toBe("danger");
    expect(hasMintDetails(ADA_PENDING)).toBe(true);
  });

  it("returns empty strings for absent or invalid values and never produces undefined or Invalid Date", () => {
    expect(formatRoleType(undefined)).toBe("");
    expect(formatRoleType("")).toBe("");
    expect(formatBornDate(undefined)).toBe("");
    expect(formatBornDate(null)).toBe("");
    expect(formatBornDate(0)).toBe("");
    expect(formatBornDate(-10)).toBe("");
    expect(formatBornDate(Number.NaN)).toBe("");
    expect(formatBornDate(Number.POSITIVE_INFINITY)).toBe("");
    expect(formatBornDate(1e20)).toBe("");
    expect(formatProbation(undefined)).toBe("");
    expect(formatProbation("")).toBe("");
    expect(probationTone("")).toBe("");
    expect(hasMintDetails(MILO_LEGACY)).toBe(false);
    expect(hasMintDetails({ roleType: "", bornAt: Number.NaN, probation: "" })).toBe(false);
  });
});

describe("team sheet roster details", () => {
  it("shows role type, born date and probation for role-pack helpers and omits them cleanly for older helpers", async () => {
    route({ fleet: () => ({ ok: true, workers: [], archives: [] }) });
    render(<TeamBody people={[CHIEF, ADA_PENDING, SAM_PASSED, MILO_LEGACY]} onAskChief={vi.fn(async () => undefined)} />);

    const list = screen.getByRole("list", { name: "On the team" });
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(3); // Chief is excluded from specialists list.

    // Role-pack helper with probation pending
    const adaRow = items[0];
    expect(within(adaRow).getByText("Ada")).toBeInTheDocument();
    expect(within(adaRow).getByText("Researcher")).toBeInTheDocument();
    expect(within(adaRow).getByText(`Born ${new Date(PENDING_BORN * 1000).toLocaleDateString()}`)).toBeInTheDocument();
    expect(within(adaRow).getByText("First job pending")).toBeInTheDocument();

    // Role-pack helper with probation passed (and distinct subtitle)
    const samRow = items[1];
    expect(within(samRow).getByText("Sam")).toBeInTheDocument();
    expect(within(samRow).getByText("Invoice Watcher")).toBeInTheDocument();
    expect(within(samRow).getByText("Operator")).toBeInTheDocument();
    expect(within(samRow).getByText(`Born ${new Date(PASSED_BORN * 1000).toLocaleDateString()}`)).toBeInTheDocument();
    expect(within(samRow).getByText("Passed")).toBeInTheDocument();

    // Older helper without a mint record: no role badge, no Born date, no probation, no broken labels
    const miloRow = items[2];
    expect(within(miloRow).getByText("Milo")).toBeInTheDocument();
    expect(within(miloRow).getByText("Ops Desk")).toBeInTheDocument();
    expect(miloRow.textContent).not.toMatch(/Born|First job pending|Passed|Needs work|undefined|Invalid Date|—/);
  });

  it("passes people through TeamSheet when opened", async () => {
    route({ fleet: () => ({ ok: true, workers: [], archives: [] }) });
    render(<TeamSheet phone={false} people={[CHIEF, ADA_PENDING, SAM_PASSED, MILO_LEGACY]} onAskChief={vi.fn(async () => undefined)} />);
    act(() => {
      window.dispatchEvent(new CustomEvent(OPEN_TEAM_EVENT, { detail: { tab: "team" } }));
    });
    const list = await screen.findByRole("list", { name: "On the team" });
    expect(within(list).getByText("First job pending")).toBeInTheDocument();
    expect(within(list).getByText("Passed")).toBeInTheDocument();
    expect(within(list).getByText("Milo")).toBeInTheDocument();
  });
});

describe("helper drawer roster details", () => {
  it("shows role type, born date and 'First job pending' for a role-pack helper on probation", async () => {
    const setup = setupFor({ probation: "pending" });
    route({
      "profile/ada": () => peekFor("ada", setup),
      "fleet/models": () => BASE_MODELS,
      "fleet/effort": () => BASE_EFFORT,
      "fleet/helpers": () => BASE_HELPERS,
    });
    render(<LookDrawer person={ADA_PENDING} onClose={vi.fn()} />);

    const section = await screen.findByRole("region", { name: "Role pack" });
    expect(within(section).getByText("Role type")).toBeInTheDocument();
    expect(within(section).getByText("Researcher")).toBeInTheDocument();
    expect(within(section).getByText("Born")).toBeInTheDocument();
    expect(within(section).getByText(new Date(PENDING_BORN * 1000).toLocaleDateString())).toBeInTheDocument();
    expect(within(section).getByText("Probation")).toBeInTheDocument();
    expect(within(section).getByText("First job pending")).toBeInTheDocument();
    expect(within(section).getByText("Find three sources")).toBeInTheDocument();
  });

  it("shows role type, born date and 'Passed' for a role-pack helper that passed probation", async () => {
    const setup = setupFor({
      roleType: "operator",
      roleLabel: "Operator",
      bornAt: PASSED_BORN,
      probation: "passed",
      firstJob: "Check daily invoices",
    });
    route({
      "profile/sam": () => peekFor("sam", setup),
      "fleet/models": () => BASE_MODELS,
      "fleet/effort": () => BASE_EFFORT,
      "fleet/helpers": () => BASE_HELPERS,
    });
    render(<LookDrawer person={SAM_PASSED} onClose={vi.fn()} />);

    const section = await screen.findByRole("region", { name: "Role pack" });
    expect(within(section).getByText("Operator")).toBeInTheDocument();
    expect(within(section).getByText(new Date(PASSED_BORN * 1000).toLocaleDateString())).toBeInTheDocument();
    expect(within(section).getByText("Probation")).toBeInTheDocument();
    expect(within(section).getByText("Passed")).toBeInTheDocument();
    expect(within(section).getByText("Check daily invoices")).toBeInTheDocument();
  });

  it("cleanly omits role type, born date and probation for an older helper with no mint record", async () => {
    route({
      "profile/milo": () => peekFor("milo", null),
      "fleet/models": () => BASE_MODELS,
      "fleet/effort": () => BASE_EFFORT,
      "fleet/helpers": () => BASE_HELPERS,
    });
    render(<LookDrawer person={MILO_LEGACY} onClose={vi.fn()} />);

    // Wait for peek to resolve and Job tab body to render.
    await screen.findByText("Current or last job");
    expect(screen.queryByRole("region", { name: "Role pack" })).toBeNull();
    expect(screen.queryByText("Role type")).toBeNull();
    expect(screen.queryByText("Born")).toBeNull();
    expect(screen.queryByText("Probation")).toBeNull();
    expect(screen.queryByText("First job pending")).toBeNull();
    expect(screen.queryByText("Passed")).toBeNull();
    expect(document.body.textContent).not.toMatch(/undefined|Invalid Date/);
  });

  it("falls back to person mint metadata if peek omits setup, and omits invalid birth dates", async () => {
    route({
      "profile/ada": () => peekFor("ada", null),
      "fleet/models": () => BASE_MODELS,
      "fleet/effort": () => BASE_EFFORT,
      "fleet/helpers": () => BASE_HELPERS,
    });
    render(<LookDrawer person={ADA_PENDING} onClose={vi.fn()} />);
    const section = await screen.findByRole("region", { name: "Role pack" });
    expect(within(section).getByText("Researcher")).toBeInTheDocument();
    expect(within(section).getByText(new Date(PENDING_BORN * 1000).toLocaleDateString())).toBeInTheDocument();
    expect(within(section).getByText("First job pending")).toBeInTheDocument();

    cleanup();
    render(<BirthFacts setup={setupFor({ bornAt: null, probation: "", firstJob: "" })} />);
    expect(screen.queryByText("Born")).toBeNull();
    expect(screen.queryByText("Probation")).toBeNull();
    expect(screen.queryByText("First job")).toBeNull();
    expect(document.body.textContent).not.toMatch(/undefined|Invalid Date/);
  });
});
