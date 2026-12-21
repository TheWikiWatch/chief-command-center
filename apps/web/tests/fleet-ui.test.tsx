import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { ModelPicker } from "@/components/fleet/model-picker";
import { ModelsKeys } from "@/components/fleet/models-keys";
import { TeamBody } from "@/components/fleet/team-sheet";
import { BirthFacts, GuardsRow, LeftOutTools } from "@/components/look-drawer";
import type { HelperSetup } from "@/lib/types";
import { permittedOperation } from "@/lib/proxy-policy";

type Handler = (body: Record<string, unknown>) => unknown;

/** Routes /api/bridge/<path> to handlers; records each call. */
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

const MODELS = {
  ok: true,
  current: { provider: "openrouter", model: "deepseek/deepseek-chat" },
  groups: [
    { provider: "openrouter", name: "OpenRouter", kind: "key", models: ["deepseek/deepseek-chat", "anthropic/claude-opus"] },
    { provider: "local-model", name: "Local model", kind: "custom", models: ["tiny-local"] },
  ],
};

/** A provider's whole list, as the bridge gives it: OpenRouter has more than Hermes's picks. */
const ALL: Handler = (b) => {
  const provider = String(b.provider);
  const models = provider === "openrouter" ? ["amazon/ergo-1.0", "deepseek/deepseek-chat", "anthropic/claude-opus"] : ["tiny-local"];
  return { ok: true, provider, name: provider, suggested: [], models, names: { "amazon/ergo-1.0": "Amazon Ergo" }, caps: {}, hidden: 3, fetchedAt: Date.now() / 1000 };
};

const EFFORT = { ok: true, provider: "openrouter", model: "deepseek/deepseek-chat", effort: "", general: "medium", levels: ["none", "low", "medium", "high", "max"] };

async function openPicker() {
  const trigger = await screen.findByRole("button", { name: "Model" });
  await waitFor(() => expect(trigger).not.toBeDisabled());
  fireEvent.click(trigger);
}

it("the model picker lists a chosen provider's models and re-pins the bot", async () => {
  const changed = vi.fn();
  const calls = route({ "fleet/models": () => MODELS, "fleet/models/all": ALL, "fleet/model": () => ({ ok: true }), "fleet/effort": () => EFFORT });
  render(<ModelPicker profile="research-desk" provider="openrouter" model="deepseek/deepseek-chat" onChanged={changed} />);
  await openPicker();
  const providerSelect = screen.getByLabelText("Provider") as HTMLSelectElement;
  expect(providerSelect.value).toBe("openrouter"); // the bot's own provider first
  expect(screen.queryByRole("button", { name: /^tiny-local/ })).toBeNull(); // only that provider's models
  fireEvent.change(providerSelect, { target: { value: "local-model" } });
  const local = screen.getByRole("group", { name: "Suggested" });
  fireEvent.click(within(local).getByRole("button", { name: /^tiny-local/ }));
  expect(calls.some((c) => c.path === "fleet/model")).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Share and select" }));
  await screen.findByText("Saved. It answers with this model from the next message.");
  expect(calls.find((c) => c.path === "fleet/model")?.body).toEqual({ profile: "research-desk", provider: "local-model", model: "tiny-local", confirm: false });
  expect(changed).toHaveBeenCalled();
});

it("searches across loaded providers and binds bot consent to one exact choice", async () => {
  const models = {
    ...MODELS, confirmProviderGrants: true, favorites: [{ provider: "local-model", model: "tiny-local" }],
    groups: [{ ...MODELS.groups[0], models: [...MODELS.groups[0].models, "tiny-local"] }, MODELS.groups[1]],
  };
  const calls = route({
    "fleet/models": () => models, "fleet/models/all": ALL, "fleet/effort": () => EFFORT,
    "fleet/model": (b) => b.confirmId === "second" ? { ok: true, model: b.model, provider: b.provider }
      : b.confirmId === "first" ? { ok: false, confirm: "The endpoint changed. Share the new one?", confirmId: "second" }
      : { ok: false, confirm: "Share this provider with Sam?", confirmId: "first" },
  });
  render(<ModelPicker profile="research-desk" provider="openrouter" model="deepseek/deepseek-chat" />);
  await openPicker();
  const field = screen.getByLabelText("Find a model");
  fireEvent.change(field, { target: { value: "tiny" } });
  expect(screen.getByText("2 matches across 2 providers")).toBeInTheDocument();
  expect(screen.getAllByRole("button", { name: /^tiny-local/ })).toHaveLength(2);
  fireEvent.change(field, { target: { value: "tiny Local model" } });
  expect(screen.getByText("1 match across 1 provider")).toBeInTheDocument();
  expect(calls.filter((c) => c.path === "fleet/models/all").map((c) => c.body.provider)).toEqual(["openrouter"]);
  fireEvent.click(screen.getByRole("button", { name: /^tiny-local Local model/ }));
  await screen.findByText("Share this provider with Sam?");
  fireEvent.click(screen.getByRole("button", { name: "Confirm change" }));
  await screen.findByText("The endpoint changed. Share the new one?");
  expect(screen.queryByText(/^Saved\./)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Confirm change" }));
  await screen.findByText(/^Saved\./);
  const choice = { profile: "research-desk", provider: "local-model", model: "tiny-local" };
  expect(calls.filter((c) => c.path === "fleet/model").map((c) => c.body)).toEqual([
    { ...choice, confirm: false }, { ...choice, confirm: true, confirmId: "first" }, { ...choice, confirm: true, confirmId: "second" },
  ]);
});

it("keeps helper model grants separate and hands back the bridge’s confirmation ID only after consent", async () => {
  const calls = route({
    "fleet/models": () => ({ ...MODELS, confirmProviderGrants: true }), "fleet/effort": () => EFFORT,
    "fleet/helpers": (b) => b.provider === undefined ? { ok: true, provider: "", model: "" }
      : b.confirm ? { ok: true, provider: b.provider, model: b.model }
      : { ok: false, confirm: "Share with Sam’s helpers?", confirmId: "helper" },
  });
  render(<ModelPicker profile="research-desk" provider="openrouter" model="deepseek/deepseek-chat" />);
  const select = await screen.findByLabelText("Helpers use");
  fireEvent.change(select, { target: { value: "local-model\u0000tiny-local" } });
  await screen.findByText("Share with Sam’s helpers?");
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(select).toHaveValue("");
  fireEvent.change(select, { target: { value: "local-model\u0000tiny-local" } });
  fireEvent.click(await screen.findByRole("button", { name: "Confirm helper change" }));
  await waitFor(() => expect(select).toHaveValue("local-model\u0000tiny-local"));
  expect(calls.filter((c) => c.body.confirm)).toEqual([{ path: "fleet/helpers", body: {
    profile: "research-desk", provider: "local-model", model: "tiny-local", confirm: true, confirmId: "helper",
  } }]);
});

it("keeps .54 provider access opt-in and clears it when the search or profile changes", async () => {
  const calls = route({ "fleet/models": () => MODELS, "fleet/models/all": ALL, "fleet/effort": () => EFFORT });
  const view = render(<ModelPicker profile="research-desk" provider="openrouter" model="deepseek/deepseek-chat" />);
  await openPicker();
  const field = screen.getByLabelText("Find a model");
  fireEvent.change(field, { target: { value: "tiny" } });
  fireEvent.click(screen.getByRole("button", { name: /^tiny-local/ }));
  expect(screen.getByText(/copy the provider’s API key/)).toBeInTheDocument();
  fireEvent.keyDown(field, { key: "Escape" });
  expect(screen.queryByRole("button", { name: "Share and select" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /^anthropic/ }));
  view.rerender(<ModelPicker profile="another" provider="openrouter" model="deepseek/deepseek-chat" />);
  await openPicker();
  expect(screen.queryByRole("button", { name: "Share and select" })).toBeNull();
  expect(calls.filter((c) => c.path === "fleet/model")).toHaveLength(0);
});

it("shows per-model plan rates, subscription billing and on-demand credits without calling every exhausted model blocked", async () => {
  const plan = {
    name: "Example", paused: null, creditsPay: true, featured: [], large: [], free: ["tiny-free"], subscription: ["tiny-sub"],
    multipliers: { "tiny-paid": 0.4 }, basisName: "Baseline", gauges: [{ label: "week", title: "", used: 100, full: true, scope: "all" }],
  };
  const models = { ...MODELS, groups: [{ ...MODELS.groups[0], plan, models: ["tiny-free", "tiny-paid", "tiny-sub"] }] };
  route({ "fleet/models": () => models, "fleet/models/all": ALL, "fleet/effort": () => EFFORT });
  render(<ModelPicker profile="chief" provider="openrouter" model="tiny-paid" />);
  await openPicker();
  fireEvent.change(screen.getByLabelText("Find a model"), { target: { value: "tiny" } });
  expect(screen.getByRole("button", { name: /^tiny-paid/ })).toHaveTextContent("0.4×");
  expect(screen.getByRole("button", { name: /^tiny-paid/ })).toHaveTextContent("Uses credits · 1× = Baseline price");
  expect(screen.getByRole("button", { name: /^tiny-sub/ })).toHaveTextContent("Subscription");
  expect(screen.getByRole("button", { name: /^tiny-free/ })).toHaveTextContent("Free");
  expect(screen.queryByText(/stopped until/)).toBeNull();
});

it("a provider's whole list comes after Hermes's picks, finds models by name and refreshes", async () => {
  const calls = route({ "fleet/models": () => MODELS, "fleet/models/all": ALL, "fleet/model": () => ({ ok: true }), "fleet/effort": () => EFFORT });
  render(<ModelPicker profile="chief" provider="openrouter" model="deepseek/deepseek-chat" />);
  await openPicker();
  const all = await screen.findByRole("group", { name: "All models" });
  // Hermes's picks aren't listed twice.
  expect(within(all).getAllByRole("button", { name: /^(amazon|deepseek|anthropic)\// }).map((b) => b.textContent)).toEqual(["amazon/ergo-1.0Amazon Ergo"]);
  expect(screen.getByText(/3 models · updated just now · 3 more can't use tools/)).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Find a model"), { target: { value: "ergo" } });
  expect(screen.queryByRole("group", { name: "Suggested" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Refresh OpenRouter's models" }));
  await waitFor(() => expect(calls.filter((c) => c.path === "fleet/models/all").map((c) => c.body)).toEqual([{ provider: "openrouter" }, { provider: "openrouter", refresh: "1" }]));
  fireEvent.click(await screen.findByRole("button", { name: /^amazon\/ergo-1\.0/ }));
  await screen.findByText("Saved. It answers with this model from the next message.");
  expect(calls.find((c) => c.path === "fleet/model")?.body).toEqual({ profile: "chief", provider: "openrouter", model: "amazon/ergo-1.0", confirm: false });
});

it("an expensive model asks first and only pins on 'Use it anyway'", async () => {
  const calls = route({
    "fleet/models": () => MODELS,
    "fleet/models/all": ALL,
    "fleet/model": (b) => (b.confirm ? { ok: true } : { ok: false, confirm: "This model costs about $75 per million output tokens." }),
    "fleet/effort": () => EFFORT,
  });
  render(<ModelPicker profile="chief" provider="openrouter" model="deepseek/deepseek-chat" />);
  await openPicker();
  fireEvent.click(screen.getByRole("button", { name: /^anthropic\/claude-opus/ }));
  await screen.findByText(/costs about \$75/);
  fireEvent.click(screen.getByRole("button", { name: "Use it anyway" }));
  await screen.findByText("Saved. It answers with this model from the next message.");
  expect(calls.filter((c) => c.path === "fleet/model").map((c) => c.body.confirm)).toEqual([false, true]);
});

it("favourites come first, plans say what's left, and a thinking model gets a level", async () => {
  const models = {
    ...MODELS,
    groups: [
      {
        ...MODELS.groups[0],
        caps: { "deepseek/deepseek-chat": { reasoning: true, fast: false, canDisable: false }, "anthropic/claude-opus": { reasoning: true, fast: true, canDisable: true } },
        usage: { left: 8, resetsAt: null, window: "week" },
      },
      { ...MODELS.groups[1], limit: { scope: "account", until: "2099-01-01T15:00:00Z" } },
    ],
    favorites: [{ provider: "openrouter", model: "anthropic/claude-opus" }],
  };
  const calls = route({
    "fleet/models": () => models,
    "fleet/models/all": ALL,
    "fleet/effort": () => EFFORT,
    "fleet/favorite": (b) => ({ ok: true, favorites: b.on ? [{ provider: b.provider, model: b.model }] : [] }),
  });
  render(<ModelPicker profile="chief" provider="openrouter" model="deepseek/deepseek-chat" />);
  await openPicker();
  expect(screen.getAllByText("8% left")[0]).toBeInTheDocument(); // under 10%: shown on the trigger too
  const favs = screen.getByRole("group", { name: "Favourites" });
  expect(within(favs).getByRole("button", { name: /^anthropic\/claude-opus/ })).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Provider"), { target: { value: "local-model" } });
  expect(within(screen.getByRole("group", { name: "Suggested" })).getByText(/rate limited until/)).toBeInTheDocument();
  fireEvent.click(within(favs).getByRole("button", { name: "Unstar anthropic/claude-opus" }));
  await waitFor(() => expect(calls.find((c) => c.path === "fleet/favorite")?.body).toEqual({ provider: "openrouter", model: "anthropic/claude-opus", on: false }));
  await waitFor(() => expect(screen.queryByRole("group", { name: "Favourites" })).toBeNull());

  const thinking = await screen.findByLabelText("Thinking");
  expect(within(thinking).getByRole("option", { name: "Default (Medium, the bot's general level)" })).toBeInTheDocument();
  expect(within(thinking).queryByRole("option", { name: "Off" })).toBeNull(); // this model can't switch reasoning off
  route({ "fleet/models": () => models, "fleet/effort": (b) => ({ ...EFFORT, effort: String(b.effort ?? "") }) });
  fireEvent.change(thinking, { target: { value: "high" } });
  await waitFor(() => expect((screen.getByLabelText("Thinking") as HTMLSelectElement).value).toBe("high"));
});

it("helpers use the bot's own model until another is picked", async () => {
  let helpers = { ok: true, provider: "", model: "" };
  const calls = route({
    "fleet/models": () => MODELS,
    "fleet/effort": () => EFFORT,
    "fleet/helpers": (b) => (b.provider !== undefined ? (helpers = { ok: true, provider: String(b.provider), model: String(b.model) }) : helpers),
  });
  render(<ModelPicker profile="research-desk" provider="openrouter" model="deepseek/deepseek-chat" />);
  const select = (await screen.findByLabelText("Helpers use")) as HTMLSelectElement;
  expect(select.value).toBe("");
  expect(within(select).getByRole("option", { name: "The same model" })).toBeInTheDocument();
  fireEvent.change(select, { target: { value: "local-model\u0000tiny-local" } });
  expect(calls.some((c) => c.path === "fleet/helpers" && c.body.provider !== undefined)).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Share with helpers" }));
  await waitFor(() =>
    expect(calls.find((c) => c.path === "fleet/helpers" && c.body.provider !== undefined)?.body).toEqual({ profile: "research-desk", provider: "local-model", model: "tiny-local" }),
  );
  await waitFor(() => expect((screen.getByLabelText("Helpers use") as HTMLSelectElement).value).toBe("local-model\u0000tiny-local"));
});

it("a Nous plan shows its allowances, the plan's picks first, Free and Large, and what a full one stops", async () => {
  const now = Date.now() / 1000;
  const models = {
    ok: true,
    current: { provider: "nous", model: "hermes-large" },
    groups: [
      {
        provider: "nous",
        name: "Nous Portal",
        kind: "external",
        models: ["hermes-large", "hermes-free", "hermes-small"],
        plan: {
          name: "Plus",
          gauges: [
            { label: "day", title: "", used: 40, full: false, resetsAt: now + 3 * 3600, scope: "all" },
            { label: "week", title: "", used: 100, full: true, resetsAt: now + 21 * 3600, scope: "all" },
          ],
          paused: null,
          creditsPay: false,
          featured: ["hermes-small"],
          large: ["hermes-large"],
          free: ["hermes-free"],
        },
      },
    ],
  };
  route({ "fleet/models": () => models, "fleet/models/all": ALL, "fleet/effort": () => ({ ...EFFORT, provider: "nous", model: "hermes-large" }) });
  render(<ModelPicker profile="chief" provider="nous" model="hermes-large" />);
  // Closed: the allowances, and the current (Large) model is stopped.
  expect(await screen.findByRole("meter", { name: "This week: 100% used" })).toBeInTheDocument();
  expect(screen.getByRole("meter", { name: "Today: 40% used" })).toBeInTheDocument();
  expect(screen.getByText(/^limit reached · resets in 21h$/)).toBeInTheDocument();
  expect(screen.getByText("Weekly limit reached · resets in 21h · only Free models until then")).toBeInTheDocument();
  await openPicker();
  const group = screen.getByRole("group", { name: "Suggested" });
  const rows = within(group).getAllByRole("button", { name: /^hermes-/ });
  expect(rows.map((r) => r.textContent?.split(/(?=Free|Large)/)[0].replace(/stopped.*/, "").trim())).toEqual(["hermes-small", "hermes-large", "hermes-free"]);
  expect(within(rows[1]).getByText("Large")).toBeInTheDocument();
  expect(within(rows[1]).getByText(/stopped until the limit resets/)).toBeInTheDocument();
  expect(within(rows[2]).getByText("Free")).toBeInTheDocument();
  expect(within(rows[2]).queryByText(/stopped/)).toBeNull(); // a full allowance never stops a Free model
});

it("Team: retired bots restore, and removing for good needs a second confirmation", async () => {
  let archives = [{ id: "research-desk-20260930", title: "Sam - Researcher", description: "", retired_at: "2026-09-30T12:00:00Z", model: { provider: "", model: "" } }];
  const calls = route({
    fleet: () => ({ ok: true, workers: [], archives }),
    "fleet/restore": () => {
      archives = [];
      return { ok: true };
    },
    "fleet/archive/remove": () => ({ ok: true }),
  });
  render(<TeamBody onAskChief={vi.fn(async () => undefined)} />);
  await screen.findByText("Sam - Researcher");
  fireEvent.click(screen.getByRole("button", { name: "Remove…" }));
  expect(screen.getByText(/can't be brought back/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Keep it" }));
  expect(calls.some((c) => c.path === "fleet/archive/remove")).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Restore" }));
  expect(screen.getByText(/share your current credentials/)).toBeInTheDocument();
  expect(calls.some((c) => c.path === "fleet/restore")).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(calls.some((c) => c.path === "fleet/restore")).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Restore" }));
  fireEvent.click(screen.getByRole("button", { name: "Confirm restore" }));
  await screen.findByText("Sam - Researcher is back on the team.");
  expect(calls.find((c) => c.path === "fleet/restore")?.body).toEqual({ archive_id: "research-desk-20260930" });
  await screen.findByText(/No retired bots/);
});

it("Team: proposing a specialist asks the chief to interview and wait for sign-off", async () => {
  route({ fleet: () => ({ ok: true, workers: [], archives: [] }) });
  const ask = vi.fn(async (_text: string) => undefined);
  render(<TeamBody onAskChief={ask} />);
  fireEvent.change(screen.getByLabelText("What should the new specialist do?"), { target: { value: "watch supplier invoices" } });
  fireEvent.click(screen.getByRole("button", { name: "Ask Nova" }));
  await waitFor(() => expect(ask).toHaveBeenCalledTimes(1));
  const text = ask.mock.calls[0][0];
  expect(text).toContain("watch supplier invoices");
  expect(text).toContain("fleet-builder");
  expect(text).toContain("possible costs and its Second Brain access");
  expect(text).toContain("how we'll know its work is done");
  expect(text).toMatch(/before you mint/);
});

const PROVIDERS = {
  ok: true,
  provider: "openrouter",
  model: "deepseek/deepseek-chat",
  status: { ready: true, provider: "openrouter", model: "deepseek/deepseek-chat", error: "" },
  providers: [
    { slug: "openrouter", name: "OpenRouter", kind: "key", authType: "api_key", keyEnv: "OPENROUTER_API_KEY", connected: true, current: true, models: ["a"], featured: [], warning: "", keySaved: true },
    { slug: "deepseek", name: "DeepSeek", kind: "key", authType: "api_key", keyEnv: "DEEPSEEK_API_KEY", connected: true, current: false, models: ["b", "c"], featured: [], warning: "", keySaved: true },
    { slug: "copilot", name: "GitHub Copilot", kind: "key", authType: "api_key", keyEnv: "COPILOT_GITHUB_TOKEN", connected: true, current: false, models: ["d"], featured: [], warning: "", keySaved: false },
    { slug: "gemini", name: "Gemini", kind: "key", authType: "api_key", keyEnv: "GEMINI_API_KEY", connected: false, current: false, models: [], featured: [], warning: "" },
  ],
};

it("Models & keys: lists connected providers, protects the chief's, removes another after confirming", async () => {
  const calls = route({ "setup/providers": () => PROVIDERS, "setup/key/remove": () => ({ ok: true }) });
  render(<ModelsKeys />);
  await screen.findByText("DeepSeek");
  expect(screen.queryByText("Gemini")).toBeNull();
  expect(screen.getByText("In use by Nova")).toBeInTheDocument();
  // A sign-in found elsewhere on the PC is shown but can't be removed here.
  expect(screen.getByText(/Signed in on this PC/)).toBeInTheDocument();
  // Only the saved key that the chief isn't using offers removal.
  const remove = screen.getAllByRole("button", { name: "Remove…" });
  expect(remove).toHaveLength(1);
  fireEvent.click(remove[0]);
  fireEvent.click(screen.getByRole("button", { name: "Remove key" }));
  await screen.findByText("DeepSeek's key was removed.");
  expect(calls.find((c) => c.path === "setup/key/remove")?.body).toEqual({ provider: "deepseek" });
});

it("Models & keys: adding a key doesn't switch the chief's model", async () => {
  const calls = route({
    "setup/providers": () => PROVIDERS,
    "setup/key": () => ({ ok: true }),
    "setup/models": () => ({ ok: true, provider: "gemini", models: ["gemini-pro"], featured: [], recommended: "gemini-pro", connected: true }),
  });
  render(<ModelsKeys />);
  fireEvent.click(await screen.findByRole("button", { name: "Add or replace a key" }));
  fireEvent.click(await screen.findByRole("button", { name: /Gemini/ }));
  const field = await screen.findByPlaceholderText("Paste your key");
  fireEvent.change(field, { target: { value: "synthetic-test-value" } });
  fireEvent.submit(field.closest("form")!);
  await screen.findByText("Gemini is connected");
  expect(calls.some((c) => c.path === "setup/model" || c.path === "setup/test")).toBe(false);
});

it("the proxy forwards the fleet and key-removal routes, and nothing else under fleet", () => {
  expect(permittedOperation("bridge", "GET", ["fleet"])).toBe(true);
  expect(permittedOperation("bridge", "GET", ["fleet", "models"])).toBe(true);
  for (const p of [["fleet", "model"], ["fleet", "retire"], ["fleet", "restore"], ["fleet", "archive", "remove"], ["setup", "key", "remove"]]) expect(permittedOperation("bridge", "POST", p)).toBe(true);
  expect(permittedOperation("bridge", "GET", ["fleet", "retire"])).toBe(false);
  expect(permittedOperation("bridge", "POST", ["fleet", "mint"])).toBe(false);
  expect(permittedOperation("bridge", "POST", ["fleet", "delete"])).toBe(false);
});

const SETUP: HelperSetup = {
  roleType: "researcher",
  roleLabel: "Researcher",
  bornAt: 1_790_000_000,
  probation: "pending",
  firstJob: "Find three sources",
  acceptance: ["every claim has a source", "fits one screen"],
  vault: "read",
  pinned: ["researcher-runbook"],
  toolsOff: [
    { toolset: "computer_use", label: "computer control", off: true },
    { toolset: "tts", label: "speech", off: false },
  ],
  reportTo: "chief",
  guards: true,
};

it("a role-pack helper's drawer shows its birth and adds a left-out tool back", async () => {
  render(<BirthFacts setup={SETUP} />);
  expect(screen.getByText("Researcher")).toBeTruthy();
  expect(screen.getByText(new Date(SETUP.bornAt! * 1000).toLocaleDateString())).toBeTruthy();
  expect(screen.getByText("First job pending")).toBeTruthy();
  expect(screen.getByText("Find three sources")).toBeTruthy();
  expect(screen.getByText("Read only")).toBeTruthy();
  expect(screen.getByText("To the chief; failures to you")).toBeTruthy();
  expect(screen.getByText("every claim has a source")).toBeTruthy();
  cleanup();
  const changed = vi.fn();
  const calls = route({ "fleet/tools": () => ({ ok: true, setup: SETUP }) });
  render(<LeftOutTools profile="ada" setup={SETUP} onChanged={changed} />);
  fireEvent.click(screen.getByRole("button", { name: "Add back" }));
  await waitFor(() => expect(changed).toHaveBeenCalled());
  expect(calls.find((c) => c.path === "fleet/tools")?.body).toEqual({ profile: "ada", toolset: "computer_use", on: true });
  fireEvent.click(screen.getByRole("button", { name: "Leave out" }));
  await waitFor(() => expect(calls.filter((c) => c.path === "fleet/tools")).toHaveLength(2));
  expect(calls.filter((c) => c.path === "fleet/tools")[1].body).toEqual({ profile: "ada", toolset: "tts", on: false });
  expect(permittedOperation("bridge", "POST", ["fleet", "tools"])).toBe(true);
  expect(permittedOperation("bridge", "POST", ["fleet", "guards"])).toBe(true);
  expect(permittedOperation("bridge", "POST", ["fleet", "vault"])).toBe(true);
  expect(permittedOperation("bridge", "GET", ["fleet", "vault"])).toBe(false);
});

it("a read-only helper's terminal stays out, and the drawer says why", () => {
  const warning = "This helper can only read your Second Brain, so it can't have the terminal: a command there could change your notes.";
  const setup: HelperSetup = {
    ...SETUP,
    toolsOff: [...SETUP.toolsOff, { toolset: "terminal", label: "the terminal", off: true, warning, locked: true }],
  };
  render(<LeftOutTools profile="ada" setup={setup} onChanged={vi.fn()} />);
  expect(screen.getAllByText(warning)).toHaveLength(1);
  expect(screen.getAllByRole("button", { name: "Add back" })).toHaveLength(1);
  cleanup();
  // Added back before 0.1.60: it can still be left out again.
  const addedBack: HelperSetup = { ...SETUP, toolsOff: [{ toolset: "terminal", label: "the terminal", off: false, warning, locked: true }] };
  render(<LeftOutTools profile="ada" setup={addedBack} onChanged={vi.fn()} />);
  expect(screen.getAllByRole("button", { name: "Leave out" })).toHaveLength(1);
});

it("an existing helper's guards are the owner's choice", async () => {
  const changed = vi.fn();
  const calls = route({ "fleet/guards": () => ({ ok: true, guards: true }) });
  render(<GuardsRow profile="ada" onChanged={changed} />);
  fireEvent.click(screen.getByRole("button", { name: "Turn on the app's guards" }));
  await waitFor(() => expect(changed).toHaveBeenCalled());
  expect(calls.find((c) => c.path === "fleet/guards")?.body).toEqual({ profile: "ada" });
});

it("the chief's backup model can be picked, never the usual one, and a helper bot has none to pick", async () => {
  let backup = { ok: true, provider: "", model: "", more: 0 };
  const calls = route({
    "fleet/models": () => MODELS,
    "fleet/helpers": () => ({ ok: true, provider: "", model: "" }),
    "fleet/backup": (b) => (b.provider !== undefined ? (backup = { ok: true, provider: String(b.provider), model: String(b.model), more: 0 }) : backup),
  });
  const view = render(<ModelPicker profile="chief" provider="openrouter" model="deepseek/deepseek-chat" />);
  const select = (await screen.findByLabelText(/If it isn.t available, use/)) as HTMLSelectElement;
  expect(select.value).toBe("");
  expect([...select.options].map((o) => o.text)).toEqual(["Nothing: tell me instead", "anthropic/claude-opus", "tiny-local"]);
  // Another model from the same provider is allowed, and says what it can't do.
  fireEvent.change(select, { target: { value: "openrouter\u0000anthropic/claude-opus" } });
  expect(await screen.findByText(/Also from OpenRouter/)).toBeInTheDocument();
  fireEvent.change(select, { target: { value: "local-model\u0000tiny-local" } });
  expect(await screen.findByText(/It takes over for that reply/)).toBeInTheDocument();
  expect(calls.filter((c) => c.path === "fleet/backup" && c.body.provider !== undefined).at(-1)?.body).toEqual({ provider: "local-model", model: "tiny-local" });
  view.unmount();
  render(<ModelPicker profile="research-desk" provider="openrouter" model="deepseek/deepseek-chat" />);
  await screen.findByLabelText("Helpers use");
  expect(screen.queryByLabelText(/If it isn.t available, use/)).toBeNull();
});
