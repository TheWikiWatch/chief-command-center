import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { GET as bridgeGet } from "@/app/api/bridge/[...path]/route";
import { LookDrawer, VaultAccessControl } from "@/components/look-drawer";
import { permittedOperation } from "@/lib/proxy-policy";
import type { HelperSetup, Peek, Person, VaultLevel } from "@/lib/types";

type Handler = (body: Record<string, unknown>) => unknown;

function route(handlers: Record<string, Handler>) {
  const calls: { path: string; body: Record<string, unknown> }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://127.0.0.1:3100");
      const path = url.pathname.replace("/api/bridge/", "");
      const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : Object.fromEntries(url.searchParams);
      calls.push({ path, body });
      const handler = handlers[path];
      if (!handler) return Response.json({ ok: false, error: `no handler for ${path}` }, { status: 404 });
      return Response.json(handler(body));
    }),
  );
  return calls;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const TERMINAL_WARNING =
  "This helper can only read your Second Brain, so it can't have the terminal: a command there could change your notes.";

const BASE_MODELS = {
  ok: true,
  current: { provider: "openrouter", model: "deepseek/deepseek-chat" },
  groups: [{ provider: "openrouter", name: "OpenRouter", kind: "key", models: ["deepseek/deepseek-chat"] }],
};
const BASE_EFFORT = { ok: true, provider: "openrouter", model: "deepseek/deepseek-chat", effort: "", general: "medium", levels: ["low", "medium", "high"] };
const BASE_HELPERS = { ok: true, provider: "", model: "" };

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

const ADA = person("ada", "Ada - Researcher", { roleType: "researcher", bornAt: 1_790_000_000, probation: "passed" });
const MILO_LEGACY = person("milo", "Milo - Ops Desk");
const CHIEF = person("chief", "Nova - Chief of Staff", { isChief: true });

function makeSetup(vault: VaultLevel, extra: Partial<HelperSetup> = {}): HelperSetup {
  return {
    roleType: "researcher",
    roleLabel: "Researcher",
    bornAt: 1_790_000_000,
    probation: "passed",
    firstJob: "Find three sources",
    acceptance: ["every claim has a source"],
    vault,
    vaultAsked: "read",
    vaultConfigured: true,
    pinned: ["researcher-runbook"],
    toolsOff:
      vault === "read"
        ? [{ toolset: "terminal", label: "the terminal", off: true, locked: true, warning: TERMINAL_WARNING }]
        : [{ toolset: "terminal", label: "the terminal", off: true }],
    reportTo: "chief",
    guards: true,
    ...extra,
  };
}

function makePeek(id: string, setup: HelperSetup | null): Peek {
  return {
    ok: true,
    id,
    description: "Finds primary sources.",
    model: { provider: "openrouter", default: "deepseek/deepseek-chat" },
    job: { title: "Find three sources", status: "idle", kanbanStatus: "done" },
    flavor: {},
    setup,
  };
}

describe("LookDrawer Second Brain access control", () => {
  it("raises None -> Read -> Write only after explicit confirmation, refreshes peek/tools, and Cancel makes zero calls", async () => {
    let currentVault: VaultLevel = "none";
    const calls = route({
      "profile/ada": () => makePeek("ada", makeSetup(currentVault)),
      "fleet/models": () => BASE_MODELS,
      "fleet/effort": () => BASE_EFFORT,
      "fleet/helpers": () => BASE_HELPERS,
      "fleet/vault": (body) => {
        currentVault = body.level as VaultLevel;
        return { ok: true, vault: currentVault, setup: makeSetup(currentVault) };
      },
    });

    render(<LookDrawer person={ADA} onClose={vi.fn()} />);
    const group = await screen.findByRole("radiogroup", { name: "Second Brain access" });
    expect(within(group).getByRole("radio", { name: "None" }).getAttribute("aria-checked")).toBe("true");

    // Selecting Read opens confirmation, makes zero API calls
    fireEvent.click(within(group).getByRole("radio", { name: "Read" }));
    const confirmBox = screen.getByRole("region", { name: "Confirm Second Brain access change" });
    expect(within(confirmBox).getByText("Can read notes in your Second Brain, cannot change them, and its terminal stays off.")).toBeInTheDocument();
    expect(calls.filter((c) => c.path === "fleet/vault")).toHaveLength(0);

    // Cancel closes confirmation and makes zero API calls
    fireEvent.click(within(confirmBox).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("region", { name: "Confirm Second Brain access change" })).toBeNull();
    expect(calls.filter((c) => c.path === "fleet/vault")).toHaveLength(0);

    // Selecting Read and clicking Confirm sends owner_confirmed: true and refreshes peek
    fireEvent.click(within(group).getByRole("radio", { name: "Read" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(calls.filter((c) => c.path === "fleet/vault")).toHaveLength(1));
    expect(calls.find((c) => c.path === "fleet/vault")?.body).toEqual({
      profile: "ada",
      level: "read",
      owner_confirmed: true,
    });

    // Badge refreshes to Read only and Tools tab reflects locked terminal
    const updatedGroup = await screen.findByRole("radiogroup", { name: "Second Brain access" });
    await waitFor(() => expect(within(updatedGroup).getByRole("radio", { name: "Read" }).getAttribute("aria-checked")).toBe("true"));
    fireEvent.click(screen.getByRole("tab", { name: "Tools" }));
    expect(await screen.findByText(TERMINAL_WARNING)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add back" })).toBeNull();

    // Raise Read -> Write
    fireEvent.click(screen.getByRole("tab", { name: "Job" }));
    const group2 = await screen.findByRole("radiogroup", { name: "Second Brain access" });
    fireEvent.click(within(group2).getByRole("radio", { name: "Write" }));
    const writeConfirm = screen.getByRole("region", { name: "Confirm Second Brain access change" });
    expect(within(writeConfirm).getByText("Can read and change notes in your Second Brain.")).toBeInTheDocument();
    expect(within(writeConfirm).getByText(/terminal stays off unless you add it back/i)).toBeInTheDocument();
    expect(calls.filter((c) => c.path === "fleet/vault")).toHaveLength(1);

    fireEvent.click(within(writeConfirm).getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(calls.filter((c) => c.path === "fleet/vault")).toHaveLength(2));
    expect(calls.filter((c) => c.path === "fleet/vault")[1].body).toEqual({
      profile: "ada",
      level: "write",
      owner_confirmed: true,
    });

    // Tools tab now allows adding terminal back
    await waitFor(() =>
      expect(within(screen.getByRole("radiogroup", { name: "Second Brain access" })).getByRole("radio", { name: "Write" }).getAttribute("aria-checked")).toBe("true"),
    );
    fireEvent.click(screen.getByRole("tab", { name: "Tools" }));
    expect(await screen.findByRole("button", { name: "Add back" })).toBeInTheDocument();
  });

  it("lowers Write -> Read -> None only after confirmation with plain capability text", async () => {
    let currentVault: VaultLevel = "write";
    const calls = route({
      "profile/ada": () => makePeek("ada", makeSetup(currentVault)),
      "fleet/models": () => BASE_MODELS,
      "fleet/effort": () => BASE_EFFORT,
      "fleet/helpers": () => BASE_HELPERS,
      "fleet/vault": (body) => {
        currentVault = body.level as VaultLevel;
        return { ok: true, vault: currentVault, setup: makeSetup(currentVault) };
      },
    });

    render(<LookDrawer person={ADA} onClose={vi.fn()} />);
    const group = await screen.findByRole("radiogroup", { name: "Second Brain access" });
    expect(within(group).getByRole("radio", { name: "Write" }).getAttribute("aria-checked")).toBe("true");

    // Lower Write -> Read
    fireEvent.click(within(group).getByRole("radio", { name: "Read" }));
    const readBox = screen.getByRole("region", { name: "Confirm Second Brain access change" });
    expect(within(readBox).getByText("Can read notes in your Second Brain, cannot change them, and its terminal stays off.")).toBeInTheDocument();
    expect(calls.filter((c) => c.path === "fleet/vault")).toHaveLength(0);
    fireEvent.click(within(readBox).getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(calls.filter((c) => c.path === "fleet/vault")).toHaveLength(1));
    expect(calls.find((c) => c.path === "fleet/vault")?.body).toEqual({
      profile: "ada",
      level: "read",
      owner_confirmed: true,
    });

    // Lower Read -> None
    const groupAfterRead = await screen.findByRole("radiogroup", { name: "Second Brain access" });
    await waitFor(() => expect(within(groupAfterRead).getByRole("radio", { name: "Read" }).getAttribute("aria-checked")).toBe("true"));
    fireEvent.click(within(groupAfterRead).getByRole("radio", { name: "None" }));
    const noneBox = screen.getByRole("region", { name: "Confirm Second Brain access change" });
    expect(within(noneBox).getByText("Cannot see or change notes in your Second Brain.")).toBeInTheDocument();
    fireEvent.click(within(noneBox).getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(calls.filter((c) => c.path === "fleet/vault")).toHaveLength(2));
    expect(calls.filter((c) => c.path === "fleet/vault")[1].body).toEqual({
      profile: "ada",
      level: "none",
      owner_confirmed: true,
    });
  });

  it("disables Read and Write with a plain note when Second Brain is not set up yet", async () => {
    const calls = route({ "fleet/vault": () => ({ ok: true }) });
    render(<VaultAccessControl profile="ada" helperName="Ada" setup={makeSetup("none", { vaultConfigured: false })} onChanged={vi.fn()} />);

    const group = screen.getByRole("radiogroup", { name: "Second Brain access" });
    const noneBtn = within(group).getByRole("radio", { name: "None" }) as HTMLButtonElement;
    const readBtn = within(group).getByRole("radio", { name: "Read" }) as HTMLButtonElement;
    const writeBtn = within(group).getByRole("radio", { name: "Write" }) as HTMLButtonElement;

    expect(noneBtn.disabled).toBe(false);
    expect(readBtn.disabled).toBe(true);
    expect(writeBtn.disabled).toBe(true);
    expect(screen.getByText(/Set up your Second Brain first/i)).toBeInTheDocument();
    fireEvent.click(readBtn);
    fireEvent.click(writeBtn);
    expect(screen.queryByRole("region", { name: "Confirm Second Brain access change" })).toBeNull();
    expect(calls).toHaveLength(0);
  });

  it("keeps older helpers without a mint record (and Chief / retired helpers) cleanly without the vault control", async () => {
    route({
      "profile/milo": () => makePeek("milo", null),
      "profile/chief": () => makePeek("chief", makeSetup("write")),
      "profile/ada": () => makePeek("ada", makeSetup("read")),
      "fleet/models": () => BASE_MODELS,
      "fleet/effort": () => BASE_EFFORT,
      "fleet/helpers": () => BASE_HELPERS,
    });

    // Legacy helper (no mint record)
    render(<LookDrawer person={MILO_LEGACY} onClose={vi.fn()} />);
    await screen.findByText("Current or last job");
    expect(screen.queryByRole("radiogroup", { name: "Second Brain access" })).toBeNull();
    cleanup();

    // Chief never gets the helper vault control
    render(<LookDrawer person={CHIEF} onClose={vi.fn()} />);
    await screen.findByText("Current or last job");
    expect(screen.queryByRole("radiogroup", { name: "Second Brain access" })).toBeNull();
    cleanup();

    // Retired helper never gets the change control
    render(<LookDrawer person={ADA} retired onClose={vi.fn()} />);
    await screen.findByText("Read only");
    expect(screen.queryByRole("radiogroup", { name: "Second Brain access" })).toBeNull();
  });

  it("shows a plain alert on error and keeps the confirmation panel open", async () => {
    route({
      "fleet/vault": () => ({ ok: false, error: "Changing a helper's Second Brain access requires the owner's confirmation." }),
    });
    const onChanged = vi.fn();
    render(<VaultAccessControl profile="ada" helperName="Ada" setup={makeSetup("none")} onChanged={onChanged} />);

    fireEvent.click(screen.getByRole("radio", { name: "Read" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/owner's confirmation/i);
    expect(onChanged).not.toHaveBeenCalled();
    expect(screen.getByRole("region", { name: "Confirm Second Brain access change" })).toBeInTheDocument();
  });
});

describe("bridge proxy allowlist and profile setup sanitization", () => {
  it("allows POST /fleet/vault and rejects GET /fleet/vault", () => {
    expect(permittedOperation("bridge", "POST", ["fleet", "vault"])).toBe(true);
    expect(permittedOperation("bridge", "GET", ["fleet", "vault"])).toBe(false);
  });

  it("forwards sanitized HelperSetup on GET /profile/:id while stripping unknown fields", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        Response.json({
          ok: true,
          id: "ada",
          soul: "Researcher",
          model: { provider: "openrouter", default: "deepseek/deepseek-chat", api_key: "private-value" },
          setup: {
            roleType: "researcher",
            roleLabel: "Researcher",
            bornAt: 1_790_000_000,
            probation: "passed",
            firstJob: "Find three sources",
            acceptance: ["every claim has a source"],
            vault: "read",
            vaultAsked: "read",
            vaultConfigured: true,
            pinned: ["researcher-runbook"],
            toolsOff: [{ toolset: "terminal", label: "the terminal", off: true, locked: true, warning: TERMINAL_WARNING, secret: "private-value" }],
            reportTo: "chief",
            guards: true,
            api_key: "private-value",
          },
        }),
      ),
    );
    const res = await bridgeGet(new NextRequest("http://127.0.0.1:3000/api/bridge/profile/ada"), {
      params: Promise.resolve({ path: ["profile", "ada"] }),
    });
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(JSON.stringify(body)).not.toContain("private-value");
    expect(body.setup).toEqual({
      roleType: "researcher",
      roleLabel: "Researcher",
      bornAt: 1_790_000_000,
      probation: "passed",
      firstJob: "Find three sources",
      acceptance: ["every claim has a source"],
      vault: "read",
      vaultAsked: "read",
      vaultConfigured: true,
      pinned: ["researcher-runbook"],
      toolsOff: [{ toolset: "terminal", label: "the terminal", off: true, locked: true, warning: TERMINAL_WARNING }],
      reportTo: "chief",
      guards: true,
    });
  });
});
