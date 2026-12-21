import { requestJson } from "@/lib/request";
import type { HelperSetup, Probation, VaultLevel } from "@/lib/types";

/** The chief's workforce (bridge contract chief.fleet.v1): models, re-pin, retire, restore. */
/** What a model can do, from Hermes's catalog: it reasons (so it takes a thinking level), it has a fast mode, its reasoning can be switched off. */
export type ModelCaps = { reasoning: boolean; fast: boolean; canDisable: boolean };
/** How much of a provider's plan is left: its tightest window (percent left, when it resets), from Hermes's usage cache. */
export type PlanUsage = { left: number; resetsAt: string | null; window: string; accounts?: number };
/** A rate limit Hermes is waiting out: the whole account until a time, or some models. */
export type RateLimit = { scope: "account"; until: string } | { scope: "models"; models: Record<string, string> };
/** One allowance of a Nous plan with usage windows: how much is used, when it refills (epoch seconds), and whether it
 * covers every model or only Large ones (Hermes 0.22.5, `hermes_cli/model_picker_usage.py`). */
export type PlanGauge = { label: string; title: string; used: number; full: boolean; resetsAt: number | null; scope: "all" | "large" };
/** A Nous plan with usage windows: its allowances, the plan's picks, which models are Large or Free, a pause, and
 * whether credits pay once an allowance is full. */
/** `subscription` (Hermes 0.23): models a subscription the account holds pays for; they are in `free` too. */
export type NousPlan = {
  name: string; gauges: PlanGauge[]; paused: string | null; creditsPay: boolean | null;
  featured: string[]; large: string[]; free: string[]; subscription?: string[];
  /** Gateway-provided usage rates relative to the named model. Absent on earlier plans. */
  multipliers?: Record<string, number>; basis?: string; basisName?: string;
};
export type ModelGroup = {
  provider: string;
  name: string;
  kind: string;
  models: string[];
  caps?: Record<string, ModelCaps>;
  usage?: PlanUsage | null;
  limit?: RateLimit | null;
  plan?: NousPlan | null;
};
export type FavoriteModel = { provider: string; model: string };
/** Every model one connected provider offers: Hermes's own picks (`suggested`) and the provider's whole list (`models`,
 * newest first where the provider says; OpenRouter's whole catalog), display names where it gives them, and how many it
 * left out because they can't use tools. `fetchedAt` is epoch seconds. */
export type AllModels = {
  ok: boolean;
  error?: string;
  provider: string;
  name: string;
  suggested: string[];
  models: string[];
  names: Record<string, string>;
  caps: Record<string, ModelCaps>;
  hidden: number;
  fetchedAt: number | null;
};
export type ModelsResult = { ok: boolean; error?: string; current: { provider: string; model: string }; groups: ModelGroup[]; favorites?: FavoriteModel[]; confirmProviderGrants?: boolean };
/** A profile's thinking level for its current model: its own ("" = not set), the profile's general one, and the levels the route takes. */
export type Effort = { ok: boolean; error?: string; provider: string; model: string; effort: string; general: string; levels: string[] };
export type Worker = {
  id: string;
  title: string;
  description: string;
  model: { provider: string; model: string };
  cwd: string;
  working: boolean;
  roleType?: string;
  probation?: Probation;
};
export type Archive = { id: string; title: string; description: string; retired_at: string; model: { provider: string; model: string } };
export type Roster = { ok: boolean; error?: string; workers: Worker[]; archives: Archive[] };
export type FleetResult = { ok: boolean; error?: string; confirm?: string; confirmId?: string; archive?: string; title?: string };
/** The model a profile's background helpers (Hermes's delegated tasks) run on; "" for both means the profile's own. */
export type HelpersModel = { ok: boolean; error?: string; provider: string; model: string; confirm?: string; confirmId?: string };
/** The model the chief switches to when its own can't answer; "" for none. `more`: others set by hand behind it. */
export type BackupModel = { ok: boolean; error?: string; provider: string; model: string; more?: number };

const PREFIX = "/api/bridge/fleet";
const post = <T>(path: string, body: unknown, timeout = 60_000) =>
  requestJson<T>(`${PREFIX}/${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }, timeout);

export const fleetApi = {
  roster: () => requestJson<Roster>(PREFIX, { cache: "no-store" }, 20_000),
  models: (refresh = false) => requestJson<ModelsResult>(`${PREFIX}/models${refresh ? "?refresh=1" : ""}`, { cache: "no-store" }, 60_000),
  /** One provider's whole model list; `refresh` asks the provider again instead of the hour-old copy. */
  allModels: (provider: string, refresh = false) =>
    requestJson<AllModels>(`${PREFIX}/models/all?provider=${encodeURIComponent(provider)}${refresh ? "&refresh=1" : ""}`, { cache: "no-store" }, 60_000),
  setModel: (profile: string, provider: string, model: string, confirm = false, confirmId?: string) =>
    post<FleetResult>("model", { profile, provider, model, confirm, ...(confirm && confirmId ? { confirmId } : {}) }),
  effort: (profile: string) => requestJson<Effort>(`${PREFIX}/effort?profile=${encodeURIComponent(profile)}`, { cache: "no-store" }, 20_000),
  setEffort: (profile: string, effort: string) => post<Effort>("effort", { profile, effort }),
  /** The model a profile's background helpers use ("" for both: the profile's own). */
  helpers: (profile: string) => requestJson<HelpersModel>(`${PREFIX}/helpers?profile=${encodeURIComponent(profile)}`, { cache: "no-store" }, 20_000),
  setHelpers: (profile: string, provider: string, model: string, confirm = false, confirmId?: string) =>
    post<HelpersModel>("helpers", { profile, provider, model, ...(confirm ? { confirm: true, confirmId } : {}) }),
  backup: () => requestJson<BackupModel>(`${PREFIX}/backup`, { cache: "no-store" }, 20_000),
  setBackup: (provider: string, model: string) => post<BackupModel>("backup", { provider, model }),
  favorite: (provider: string, model: string, on: boolean) => post<{ ok: boolean; error?: string; favorites?: FavoriteModel[] }>("favorite", { provider, model, on }),
  retire: (profile: string) => post<FleetResult>("retire", { profile }, 120_000),
  restore: (archiveId: string) => post<FleetResult>("restore", { archive_id: archiveId }, 120_000),
  removeArchive: (archiveId: string) => post<FleetResult>("archive/remove", { archive_id: archiveId }),
  /** Add back a tool a helper's role left out (`on`), or leave it out again. Approvals don't change. */
  setTool: (profile: string, toolset: string, on: boolean) => post<{ ok: boolean; error?: string; setup?: HelperSetup | null }>("tools", { profile, toolset, on }),
  /** An existing helper opts in to the app's mail and routine guards in its own runs. */
  turnOnGuards: (profile: string) => post<{ ok: boolean; error?: string; guards?: boolean }>("guards", { profile }),
  /** Change a role-pack helper's Second Brain access; always requires explicit owner confirmation. */
  setVault: (profile: string, level: VaultLevel, ownerConfirmed: true) =>
    post<{ ok: boolean; error?: string; vault?: VaultLevel; setup?: HelperSetup | null }>("vault", {
      profile,
      level,
      owner_confirmed: ownerConfirmed,
    }),
};
