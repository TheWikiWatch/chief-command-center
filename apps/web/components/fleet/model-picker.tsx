"use client";

import { friendlyError } from "@/lib/request";
import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";

import { CheckIcon, ChevronDownIcon, CircleAlertIcon, CircleCheckIcon, RefreshCwIcon, SearchIcon, StarIcon, XIcon, ZapIcon } from "@/components/icons";
import { matches } from "@/lib/palette-match";
import {
  fleetApi,
  type AllModels,
  type BackupModel as BackupModelState,
  type Effort,
  type FavoriteModel,
  type HelpersModel as HelpersModelState,
  type ModelCaps,
  type ModelGroup,
  type ModelsResult,
  type NousPlan,
  type PlanUsage,
  type RateLimit,
} from "@/lib/fleet-client";
import { blocks, featuredFirst, fullest, gaugeName, isFree, isLarge, isSubscribed, limitLine, rateBasis, resetsIn, sizeWord, spentFor } from "@/lib/plan-usage";
import { whenLabel } from "@/lib/routines-client";
import { field } from "@/components/ui/field";
import { btn } from "@/components/ui/button";

/**
 * A bot's model (the chief's too): pick a connected provider, then one of its models: favourites first, Hermes's own
 * picks ("Suggested"), then everything else the provider offers (OpenRouter's whole catalog, newest first; Refresh
 * asks the provider again). Changing it pins the bot through Hermes; the provider's key goes with it. Expensive models
 * ask first, as Hermes does. Each provider says how much of its plan is left and when a rate limit lifts (Hermes's
 * usage cache and credential pool); a model that reasons gets a thinking level, kept per model in the bot's own config.
 */
type PickerProps = { profile: string; provider: string; model: string; onChanged?: () => void };
export function ModelPicker(props: PickerProps) {
  // A cost confirmation or provider grant belongs to one profile only.
  return <ProfilePicker key={props.profile} {...props} />;
}

function ProfilePicker({ profile, provider, model, onChanged }: PickerProps) {
  const id = useId();
  const [options, setOptions] = useState<ModelsResult | null>(null);
  const [favorites, setFavorites] = useState<FavoriteModel[]>([]);
  const [loadError, setLoadError] = useState("");
  const [current, setCurrent] = useState({ provider, model });
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [saving, setSaving] = useState(false);
  const [note, setNote] = useState<{ tone: "ok" | "error" | "confirm" | "access"; text: string; pending?: FavoriteModel; confirmId?: string } | null>(null);
  // The provider whose models are listed (the current one until another is picked), and each provider's whole list.
  const [pick, setPick] = useState("");
  const [lists, setLists] = useState<Record<string, AllModels>>({});
  const [listing, setListing] = useState("");
  const [listError, setListError] = useState<{ provider: string; text: string } | null>(null);

  useEffect(() => setCurrent({ provider, model }), [provider, model]);
  useEffect(() => {
    fleetApi
      .models()
      .then((r) => {
        if (!r.ok) return setLoadError(r.error || "Couldn't list models.");
        setOptions(r);
        setFavorites(r.favorites || []);
      })
      .catch((e: unknown) => setLoadError(friendlyError(e, "Couldn't list models.")));
  }, []);

  async function choose(next: FavoriteModel, accepted?: "access" | "confirm", confirmId?: string) {
    if (saving) return;
    // Even before an expensive-model prompt, older bridges can copy the provider credentials.
    if (!accepted && profile !== "chief" && options?.confirmProviderGrants !== true) {
      setNote({ tone: "access", text: accessNotice(profile, next), pending: next });
      return;
    }
    setSaving(true);
    setNote(null);
    try {
      const res = await fleetApi.setModel(profile, next.provider, next.model, accepted === "confirm", confirmId);
      if (res.confirm) {
        if (profile !== "chief" && options?.confirmProviderGrants === true && !res.confirmId?.trim()) {
          throw new Error("Hermes didn’t identify this change. Select the model again.");
        }
        setNote({ tone: "confirm", text: res.confirm, pending: next, confirmId: res.confirmId });
        return;
      }
      if (!res.ok) {
        setNote({ tone: "error", text: res.error || "That model couldn't be set." });
        return;
      }
      if (("provider" in res && res.provider !== next.provider) || ("model" in res && res.model !== next.model)) {
        throw new Error("Hermes returned a different model. Reopen this profile to check what was saved.");
      }
      setCurrent(next);
      setPick(next.provider);
      setQuery("");
      setOpen(false);
      // As Hermes does on a plan with usage windows: a note, never a question.
      const plan = options?.groups.find((g) => g.provider === next.provider)?.plan;
      const large = plan && isLarge(plan, next.model) ? " A Large model uses more of your plan with each message." : "";
      setNote({ tone: "ok", text: `Saved. It answers with this model from the next message.${large}` });
      onChanged?.();
    } catch (e) {
      setNote({ tone: "error", text: friendlyError(e, "That model couldn't be set.") });
    } finally {
      setSaving(false);
    }
  }

  async function star(fav: FavoriteModel, on: boolean) {
    const before = favorites;
    setFavorites(on ? [fav, ...before.filter((f) => !same(f, fav))] : before.filter((f) => !same(f, fav)));
    try {
      const res = await fleetApi.favorite(fav.provider, fav.model, on);
      if (!res.ok) throw new Error(res.error || "Couldn't save that favourite.");
      if (res.favorites) setFavorites(res.favorites);
    } catch (e) {
      setFavorites(before);
      setNote({ tone: "error", text: friendlyError(e, "Couldn't save that favourite.") });
    }
  }

  const groups = useMemo(() => options?.groups || [], [options]);
  const group = groups.find((g) => g.provider === current.provider);
  const caps = group?.caps?.[current.model] ?? lists[current.provider]?.caps?.[current.model];
  const known = !!group?.models.includes(current.model);
  const shownProvider = groups.some((g) => g.provider === pick) ? pick : group ? group.provider : groups[0]?.provider || "";
  const shown = groups.find((g) => g.provider === shownProvider);
  const list = lists[shownProvider];

  const loadList = useCallback(async (slug: string, refresh = false) => {
    setListing(slug);
    setListError(null);
    try {
      const res = await fleetApi.allModels(slug, refresh);
      if (!res.ok) throw new Error(res.error || "Couldn't get this provider's models.");
      if (res.provider !== slug || !Array.isArray(res.models)) throw new Error("This model list doesn’t match the selected provider. Try Refresh.");
      setLists((before) => ({ ...before, [slug]: res }));
    } catch (e) {
      setListError({ provider: slug, text: friendlyError(e, "Couldn't get this provider's models.") });
    } finally {
      setListing((now) => (now === slug ? "" : now));
    }
  }, []);
  // A provider's whole list is asked for the first time it's shown (the bridge keeps it an hour).
  const showList = (slug: string) => {
    if (slug && !lists[slug] && listing !== slug) void loadList(slug);
  };

  const q = query.trim().toLowerCase();
  const nameOf = (p: string, m: string) => lists[p]?.names?.[m] || "";
  const starred = favorites
    .map((f) => ({ fav: f, group: groups.find((g) => g.provider === f.provider) }))
    .filter((x): x is { fav: FavoriteModel; group: ModelGroup } => !!x.group);
  const isStarred = (p: string, m: string) => favorites.some((f) => f.provider === p && f.model === m);
  // Hermes's picks (a plan's own picks first, as Hermes lists them), then the rest of the provider's whole list.
  const suggested = shown && !q ? featuredFirst(shown.plan, shown.models) : [];
  const rest = shown && list && !q ? list.models.filter((m) => !shown.models.includes(m)) : [];
  const capsOf = (m: string) => shown?.caps?.[m] ?? list?.caps?.[m];

  return (
    <div className="space-y-2">
      <p id={`${id}-label`} className="text-callout text-fg-2">
        Model
      </p>
      <button
        type="button"
        aria-labelledby={`${id}-label`}
        aria-expanded={open}
        aria-controls={`${id}-list`}
        disabled={!options || saving}
        onClick={() => {
          if (!open) showList(shownProvider);
          if (note?.pending) setNote(null);
          setOpen(!open);
        }}
        className={field({ extra: "press flex w-full items-center gap-2 text-left disabled:opacity-60" })}
      >
        <span className="min-w-0 flex-1 truncate">
          {current.model || "Not set"}
          <span className="text-fg-3">{group ? ` · ${group.name}` : current.provider && !known ? ` · ${current.provider}` : ""}</span>
        </span>
        {group?.plan ? <PlanChip plan={group.plan} model={current.model} quiet /> : group ? <UsageChip usage={group.usage} limit={group.limit} model={current.model} quiet /> : null}
        <ChevronDownIcon className={`size-4 shrink-0 text-fg-3 transition-transform duration-fast ${open ? "rotate-180" : ""}`} />
      </button>
      {/* On a Nous plan with usage windows: how much of each allowance is used, here as in Hermes's own pickers. */}
      {group?.plan && !open ? (
        <div className="-mx-3">
          <PlanGauges plan={group.plan} />
        </div>
      ) : null}

      {open ? (
        <fieldset disabled={saving} id={`${id}-list`} className="min-w-0 overflow-hidden rounded-card border border-line bg-card">
          <div className="flex items-center gap-2 border-b border-line p-2">
            <label htmlFor={`${id}-provider`} className="shrink-0 pl-1 text-callout text-fg-2">
              Provider
            </label>
            <select
              id={`${id}-provider`}
              value={shownProvider}
              onChange={(e) => {
                setNote(null);
                setPick(e.target.value);
                showList(e.target.value);
              }}
              className={field({ extra: "min-w-0 flex-1" })}
            >
              {groups.map((g) => (
                <option key={g.provider} value={g.provider}>
                  {g.name}
                </option>
              ))}
            </select>
            <button
              type="button"
              disabled={!shownProvider || listing === shownProvider}
              onClick={() => void loadList(shownProvider, true)}
              aria-label={`Refresh ${shown?.name || "the provider"}'s models`}
              title="Get the latest model list"
              className="press grid size-10 shrink-0 place-items-center rounded-full border border-line-2 text-fg-2 hover:text-fg disabled:opacity-60 [@media(hover:none)]:size-11"
            >
              <RefreshCwIcon className={`size-4 ${listing === shownProvider ? "animate-spin motion-reduce:animate-none" : ""}`} />
            </button>
          </div>
          <div className="relative block border-b border-line p-2">
            <SearchIcon className="pointer-events-none absolute top-1/2 left-4.5 size-4 -translate-y-1/2 text-fg-3" />
            <input
              value={query}
              onChange={(e) => { setQuery(e.target.value); setNote(null); }}
              onKeyDown={(e) => {
                if (e.key === "Escape" && query) { e.stopPropagation(); setQuery(""); setNote(null); }
              }}
              placeholder="Find a model or provider"
              aria-label="Find a model"
              className={field({ extra: "min-h-11 w-full pr-11 pl-9" })}
            />
            {query ? (
              <button type="button" aria-label="Clear model search" className="press absolute top-1/2 right-2 grid size-11 -translate-y-1/2 place-items-center rounded-full text-fg-2 hover:text-fg"
                onClick={(event) => { setQuery(""); setNote(null); event.currentTarget.parentElement?.querySelector("input")?.focus(); }}>
                <XIcon size={16} />
              </button>
            ) : null}
          </div>
          <div key={q} className="max-h-96 overflow-y-auto overscroll-contain">
            {q ? (
              <SearchMatches
                groups={groups} lists={lists} query={q} favorites={favorites} current={current}
                onPick={(next) => void choose(next)} onStar={(next, on) => void star(next, on)}
              />
            ) : starred.length ? (
              <Section title="Favourites">
                {starred.map(({ fav, group: g }) => (
                  <ModelRow
                    key={`fav:${fav.provider}:${fav.model}`}
                    model={fav.model}
                    label={nameOf(fav.provider, fav.model)}
                    providerName={g.name}
                    caps={g.caps?.[fav.model] ?? lists[fav.provider]?.caps?.[fav.model]}
                    limit={g.limit}
                    plan={g.plan}
                    selected={same(fav, current)}
                    starred
                    onPick={() => void choose(fav)}
                    onStar={(on) => void star(fav, on)}
                  />
                ))}
              </Section>
            ) : null}
            {shown && suggested.length ? (
              <Section title="Suggested" aside={shown.plan ? <PlanChip plan={shown.plan} /> : <UsageChip usage={shown.usage} limit={shown.limit} />}>
                {shown.plan && !q ? <PlanGauges plan={shown.plan} /> : null}
                {suggested.map((m) => (
                  <ModelRow
                    key={`${shownProvider}:${m}`}
                    model={m}
                    label={nameOf(shownProvider, m)}
                    caps={capsOf(m)}
                    limit={shown.limit}
                    plan={shown.plan}
                    selected={shownProvider === current.provider && m === current.model}
                    starred={isStarred(shownProvider, m)}
                    onPick={() => void choose({ provider: shownProvider, model: m })}
                    onStar={(on) => void star({ provider: shownProvider, model: m }, on)}
                  />
                ))}
              </Section>
            ) : null}
            {shown && rest.length ? (
              <Section title="All models" aside={<span className="text-caption text-fg-3 tabular-nums">{list?.models.length}</span>}>
                {rest.map((m) => (
                  <ModelRow
                    key={`${shownProvider}:all:${m}`}
                    model={m}
                    label={nameOf(shownProvider, m)}
                    caps={capsOf(m)}
                    limit={shown.limit}
                    plan={shown.plan}
                    selected={shownProvider === current.provider && m === current.model}
                    starred={isStarred(shownProvider, m)}
                    onPick={() => void choose({ provider: shownProvider, model: m })}
                    onStar={(on) => void star({ provider: shownProvider, model: m }, on)}
                  />
                ))}
              </Section>
            ) : null}
            {listing === shownProvider && !list ? <p className="px-3 py-3 text-callout text-fg-3">Getting every model {shown?.name} offers…</p> : null}
          </div>
          {listError?.provider === shownProvider ? (
            <div className="border-t border-line px-3 py-2">
              <Line tone="error">{listError.text}</Line>
            </div>
          ) : list && !q ? (
            <p className="border-t border-line px-3 py-2 text-caption text-fg-3">
              {`${list.models.length} ${list.models.length === 1 ? "model" : "models"} · updated ${ago(list.fetchedAt)}`}
              {list.hidden ? ` · ${list.hidden} more can't use tools, which ${profile === "chief" ? "your chief" : "a bot"} needs, so they aren't listed` : ""}
            </p>
          ) : null}
        </fieldset>
      ) : null}

      {loadError ? <Line tone="error">{loadError}</Line> : null}
      {options && !groups.length ? <Line tone="error">No provider is connected. Add one in Settings, then Models &amp; keys.</Line> : null}
      {(note?.tone === "confirm" || note?.tone === "access") && note.pending ? (
        <ConfirmModel key={note.tone} text={note.text} label={note.tone === "access" ? "Share and select" : profile === "chief" ? "Use it anyway" : "Confirm change"}
          onConfirm={() => void choose(note.pending!, note.tone === "access" ? "access" : "confirm", note.confirmId)}
          onCancel={() => setNote(null)} />
      ) : note ? (
        <Line tone={note.tone === "ok" ? "ok" : "error"}>{note.text}</Line>
      ) : null}

      {current.model && (caps ? caps.reasoning : true) ? <ThinkingLevel profile={profile} model={current.model} canDisable={!!caps?.canDisable} /> : null}
      {profile === "chief" && groups.length ? <BackupModel groups={groups} current={current} /> : null}
      {groups.length ? <HelpersModel profile={profile} groups={groups} bridgeConfirms={options?.confirmProviderGrants === true} /> : null}
    </div>
  );
}

function accessNotice(profile: string, { provider, model }: FavoriteModel) {
  return `Use ${model} via ${provider} for ${profile}? This can copy the provider’s API key and connection settings to this bot, even if you later decline a cost warning.`;
}

function ConfirmModel({ text, label, onConfirm, onCancel }: { text: string; label: string; onConfirm: () => void; onCancel: () => void }) {
  const panel = useRef<HTMLDivElement>(null);
  useEffect(() => {
    panel.current?.focus();
  }, [text]);
  return (
    <div ref={panel} tabIndex={-1} className="space-y-2 rounded-card border border-warn/30 bg-warn/6 px-3 py-2 [overflow-wrap:anywhere]">
      <Line tone="warn">{text}</Line>
      <div className="flex flex-wrap gap-2">
        <button type="button" onClick={onConfirm} className={btn("primary", "md")}>{label}</button>
        <button type="button" onClick={onCancel} className="press min-h-11 rounded-full border border-line-2 px-4 text-callout text-fg-2 hover:text-fg">Cancel</button>
      </div>
    </div>
  );
}

/** "today 15:00", "tomorrow 09:00", "Wed 11:59": a time inside a sentence. */
const when = (iso: string) => whenLabel(iso).replace(/^(Today|Tomorrow|Yesterday)\b/, (w) => w.toLowerCase());

const same = (a: FavoriteModel, b: FavoriteModel) => a.provider === b.provider && a.model === b.model;

/** Combine suggestions, favourites and already loaded catalogues without contacting providers as the user types.
 * A model offered through two providers is two choices with potentially different billing and limits. */
function SearchMatches({ groups, lists, query, favorites, current, onPick, onStar }: {
  groups: ModelGroup[];
  lists: Record<string, AllModels>;
  query: string;
  favorites: FavoriteModel[];
  current: FavoriteModel;
  onPick: (model: FavoriteModel) => void;
  onStar: (model: FavoriteModel, on: boolean) => void;
}) {
  const [limit, setLimit] = useState(24);
  const results = useMemo(() => groups.flatMap((group) => {
    const provider = group.provider;
    const list = lists[provider];
    const stars = new Set(favorites.filter((f) => f.provider === provider).map((f) => f.model));
    const catalog = new Set([...stars, ...group.models, ...(list?.models || [])]);
    return [...catalog].flatMap((model) => {
      const label = list?.names?.[model] || "";
      const caps = group.caps?.[model] ?? list?.caps?.[model];
      const terms = [provider, group.name, label, caps?.reasoning && "reasoning", caps?.fast && "fast"].filter(Boolean).join(" ");
      if (!matches({ label: model, group: terms }, query)) return [];
      const exact = model.toLowerCase() === query || label.toLowerCase() === query;
      const rank = exact ? 0 : stars.has(model) ? 1 : model.toLowerCase().startsWith(query) ? 2 : 3;
      return [{ group, model, label, caps, starred: stars.has(model), rank }];
    });
  }).sort((a, b) => a.rank - b.rank), [groups, lists, favorites, query]);
  const providers = new Set(results.map((row) => row.group.provider)).size;
  return (
    <>
      <div className="border-b border-line bg-fill-1 px-3 py-2">
        <p role="status" className="text-callout font-medium text-fg">
          {results.length ? `${results.length} ${results.length === 1 ? "match" : "matches"} across ${providers} ${providers === 1 ? "provider" : "providers"}` : "No match in the loaded lists"}
        </p>
        <p className="text-caption text-fg-2">Search covers suggestions, favourites and loaded lists. Select a provider above to load its full list.</p>
      </div>
      {results.slice(0, limit).map(({ group, model, label, caps, starred }) => {
        const selection = { provider: group.provider, model };
        return <ModelRow
          key={JSON.stringify([group.provider, model])}
          model={model} providerName={group.name} label={label} caps={caps} limit={group.limit} plan={group.plan}
          selected={same(selection, current)} starred={starred} searchResult
          onPick={() => onPick(selection)} onStar={(on) => onStar(selection, on)}
        />;
      })}
      {limit < results.length ? (
        <button type="button" className="press min-h-11 w-full border-t border-line px-3 text-callout font-medium text-accent-text hover:bg-fill-1" onClick={() => setLimit(limit + 24)}>
          Show more · {results.length - limit} remaining
        </button>
      ) : null}
    </>
  );
}

/** "just now", "12 min ago", "3 h ago": how old a provider's model list is (epoch seconds). */
function ago(at: number | null): string {
  if (!at) return "just now";
  const minutes = Math.floor((Date.now() / 1000 - at) / 60);
  if (minutes < 1) return "just now";
  return minutes < 60 ? `${minutes} min ago` : `${Math.floor(minutes / 60)} h ago`;
}

function Section({ title, aside, children }: { title: string; aside?: React.ReactNode; children: React.ReactNode }) {
  return (
    <div role="group" aria-label={title} className="border-b border-line last:border-b-0">
      <div className="sticky top-0 z-[1] flex items-center gap-2 bg-card px-3 pt-2.5 pb-1">
        <p className="min-w-0 flex-1 truncate text-caption font-medium text-fg-3">{title}</p>
        {aside}
      </div>
      {children}
    </div>
  );
}

function ModelRow({
  model,
  label,
  providerName,
  caps,
  limit,
  plan,
  selected,
  starred,
  onPick,
  onStar,
  searchResult = false,
}: {
  model: string;
  /** The provider's own name for it ("Amazon Ergo"), when it gives one. */
  label?: string;
  providerName?: string;
  caps?: ModelCaps;
  limit?: RateLimit | null;
  plan?: NousPlan | null;
  selected: boolean;
  starred: boolean;
  onPick: () => void;
  onStar: (on: boolean) => void;
  searchResult?: boolean;
}) {
  // An account-wide limit is said once, on the provider's heading.
  const limited = limit?.scope === "models" ? limit.models[model] : searchResult && limit?.scope === "account" ? limit.until : "";
  // On a plan with usage windows: "Free" or "Large", and dimmed while a full allowance stops it (the line above says why).
  const size = plan ? sizeWord(plan, model) : "";
  const billed = plan && isSubscribed(plan, model) ? "Subscription" :
    plan?.creditsPay && spentFor(plan, model) ? "Uses credits" : "";
  const basis = searchResult && size.endsWith("×") && plan ? rateBasis(plan) : "";
  const stopped = !!plan && blocks(plan, model);
  const spent = stopped && plan ? spentFor(plan, model) : null;
  return (
    <div className={`flex items-center gap-1 pr-1.5 ${stopped ? "opacity-60" : ""}`}>
      <button type="button" onClick={onPick} aria-current={selected ? "true" : undefined} className="press flex min-h-11 min-w-0 flex-1 items-center gap-2 py-1.5 pl-3 text-left hover:bg-fill-1">
        <span className="min-w-0 flex-1">
          <span className={`block ${searchResult ? "[overflow-wrap:anywhere]" : "truncate"} text-callout ${selected ? "font-medium text-fg" : "text-fg-2"}`}>{model}</span>
          {label || providerName || limited || spent || billed || basis ? (
            <span className={searchResult ? "block text-caption text-fg-2 [overflow-wrap:anywhere]" : "block truncate text-caption text-fg-3"}>
              {[providerName, label, billed, basis, limited ? `rate limited until ${when(limited)}` : "", spent ? `stopped until the limit resets${spent.resetsAt ? ` (${resetsIn(spent.resetsAt)})` : ""}` : ""]
                .filter(Boolean)
                .join(" · ")}
            </span>
          ) : null}
        </span>
        {size ? <span className="shrink-0 rounded-chip bg-fill-2 px-1.5 py-px text-micro text-fg-3">{size}</span> : null}
        {caps?.fast ? (
          <span title="Has a fast mode" className="shrink-0 text-fg-3">
            <ZapIcon className="size-3.5" />
            <span className="sr-only">fast mode</span>
          </span>
        ) : null}
        {caps?.reasoning ? <span className="shrink-0 rounded-chip bg-fill-2 px-1.5 py-px text-micro text-fg-3">thinks</span> : null}
        {selected ? <CheckIcon className="size-4 shrink-0 text-ok" strokeWidth={2.5} /> : null}
      </button>
      <button
        type="button"
        aria-pressed={starred}
        aria-label={`${starred ? "Unstar" : "Star"} ${model}${searchResult ? " on " + providerName : ""}`}
        title={starred ? "Remove from favourites" : "Add to favourites"}
        onClick={() => onStar(!starred)}
        className={`press grid size-9 shrink-0 place-items-center rounded-full hover:bg-fill-2 ${starred ? "text-warn" : "text-fg-3 hover:text-fg-2"}`}
      >
        <StarIcon className={`size-4 ${starred ? "fill-current" : ""}`} />
      </button>
    </div>
  );
}

/**
 * A Nous plan with usage windows, in one chip: "Plan paused", a full allowance that stops this model, or how much of
 * the fullest allowance is used. Quiet: only when it matters (80% used or more, or a model it stops).
 */
export function PlanChip({ plan, model, quiet }: { plan: NousPlan; model?: string; quiet?: boolean }) {
  const warn = "shrink-0 rounded-chip bg-warn/15 px-1.5 py-px text-micro text-warn";
  if (plan.paused) return <span className={warn}>plan paused</span>;
  if (model && isFree(plan, model)) return null;
  const spent = model ? spentFor(plan, model) : null;
  if (spent && plan.creditsPay) return <span className={warn}>uses credits</span>;
  if (spent && model && blocks(plan, model)) {
    return <span className={warn}>limit reached{spent.resetsAt ? ` · resets ${resetsIn(spent.resetsAt)}` : ""}</span>;
  }
  const g = fullest(plan);
  if (!g || (quiet && g.used < 80)) return null;
  return <span className={`shrink-0 rounded-chip px-1.5 py-px text-micro ${g.used >= 90 ? "bg-warn/15 text-warn" : "bg-fill-2 text-fg-3"}`}>{`${gaugeName(g)} ${g.used}% used`}</span>;
}

/** Every allowance of a Nous plan as a bar (used, like the Portal's "N% used"), what a full one means, and a pause. */
export function PlanGauges({ plan }: { plan: NousPlan }) {
  const line = limitLine(plan);
  const basis = rateBasis(plan);
  return (
    <div className="space-y-1.5 px-3 pt-1 pb-2">
      {plan.gauges.map((g) => (
        <div key={`${g.label}:${g.scope}`} className="flex items-center gap-2 text-caption">
          <span className="w-24 shrink-0 truncate text-fg-3">{gaugeName(g)}</span>
          <span
            className="h-1.5 min-w-0 flex-1 overflow-hidden rounded-full bg-fill-2"
            role="meter"
            aria-label={`${gaugeName(g)}: ${g.used}% used`}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={g.used}
          >
            <span className={`block h-full rounded-full ${g.full ? "bg-danger" : g.used >= 80 ? "bg-warn" : "bg-accent"}`} style={{ width: `${Math.max(2, g.used)}%` }} />
          </span>
          <span className={`w-24 shrink-0 text-right tabular-nums ${g.full ? "text-danger" : "text-fg-3"}`}>
            {g.used}%{g.resetsAt ? ` · ${resetsIn(g.resetsAt)}` : ""}
          </span>
        </div>
      ))}
      {plan.paused ? <p className="text-caption text-warn">Plan paused: {plan.paused}</p> : null}
      {line ? <p className="text-caption text-warn">{line}</p> : null}
      {basis ? <p className="text-caption text-fg-2 [overflow-wrap:anywhere]">{basis}</p> : null}
    </div>
  );
}

/** "17% left · resets today 15:00" (amber under 10%), or "Rate limited until …". Quiet: only when it matters (under 20%, or limited). */
export function UsageChip({ usage, limit, model, quiet }: { usage?: PlanUsage | null; limit?: RateLimit | null; model?: string; quiet?: boolean }) {
  const until = limit?.scope === "account" ? limit.until : limit?.scope === "models" && model ? limit.models[model] : "";
  if (until) return <span className="shrink-0 rounded-chip bg-warn/15 px-1.5 py-px text-micro text-warn">rate limited until {when(until)}</span>;
  if (!usage || (quiet && usage.left >= 20)) return null;
  const low = usage.left < 10;
  const resets = usage.resetsAt ? ` · resets ${when(usage.resetsAt)}` : "";
  return (
    <span title={usage.window ? `The ${usage.window} window` : undefined} className={`shrink-0 rounded-chip px-1.5 py-px text-micro ${low ? "bg-warn/15 text-warn" : "bg-fill-2 text-fg-3"}`}>
      {usage.left}% left{resets}
    </span>
  );
}

const LEVEL_NAME: Record<string, string> = { none: "Off", minimal: "Minimal", low: "Low", medium: "Medium", high: "High", xhigh: "Extra high", max: "Max" };

/** How hard the current model thinks, kept for that model in the bot's config (Hermes reads it on every turn). */
function ThinkingLevel({ profile, model, canDisable }: { profile: string; model: string; canDisable: boolean }) {
  const id = useId();
  const [state, setState] = useState<Effort | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  const load = useCallback(() => {
    fleetApi
      .effort(profile)
      .then((r) => (r.ok ? setState(r) : setError(r.error || "")))
      .catch(() => undefined);
  }, [profile]);
  useEffect(load, [load, model]);

  if (!state || state.model !== model) return null;
  const levels = state.levels.filter((l) => l !== "none" || canDisable);
  const fallback = state.general ? `${LEVEL_NAME[state.general] || state.general}, the bot's general level` : "the provider's default";

  async function save(next: string) {
    setSaving(true);
    setError("");
    try {
      const res = await fleetApi.setEffort(profile, next);
      if (!res.ok) throw new Error(res.error || "That didn't save.");
      setState(res);
    } catch (e) {
      setError(friendlyError(e, "That didn't save."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-1 pt-1">
      <label htmlFor={id} className="block text-callout text-fg-2">
        Thinking
      </label>
      <select id={id} value={state.effort} disabled={saving} onChange={(e) => void save(e.target.value)} className={field({ extra: "w-full disabled:opacity-60" })}>
        <option value="">Default ({fallback})</option>
        {levels.map((l) => (
          <option key={l} value={l}>
            {LEVEL_NAME[l] || l}
          </option>
        ))}
      </select>
      <p className="text-caption text-fg-3">More thinking answers hard questions better, more slowly and at a higher cost. Kept for {model}.</p>
      {error ? <Line tone="error">{error}</Line> : null}
    </div>
  );
}

/** Every offered model, by provider, for a select. `without` leaves one out (a model can't back itself up). */
function ModelOptions({ groups, without }: { groups: ModelGroup[]; without?: FavoriteModel }) {
  return groups.map((g) => (
    <optgroup key={g.provider} label={g.name}>
      {g.models
        .filter((m) => !(without && g.provider === without.provider && m === without.model))
        .map((m) => (
          <option key={m} value={`${g.provider}\u0000${m}`}>
            {m}
          </option>
        ))}
    </optgroup>
  ));
}

/** Who answers when the chief's own model can't: a limit reached, a provider down, a key that ran out (Hermes's
 * `fallback_providers`). Off until the owner picks one, since it sends the conversation to that provider. */
function BackupModel({ groups, current }: { groups: ModelGroup[]; current: FavoriteModel }) {
  const id = useId();
  const [state, setState] = useState<BackupModelState | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let live = true;
    fleetApi
      .backup()
      .then((r) => live && r.ok && setState(r))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, []);

  if (!state) return null;
  const value = state.model ? `${state.provider}\u0000${state.model}` : "";
  const listed = groups.some((g) => g.provider === state.provider && g.models.includes(state.model)) && !same(state, current);
  const provider = groups.find((g) => g.provider === state.provider);

  async function save(next: string) {
    const [slug = "", model = ""] = next ? next.split("\u0000") : [];
    setSaving(true);
    setError("");
    try {
      const res = await fleetApi.setBackup(slug, model);
      if (!res.ok) throw new Error(res.error || "That didn't save.");
      setState(res);
    } catch (e) {
      setError(friendlyError(e, "That didn't save."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-1 pt-1">
      <label htmlFor={id} className="block text-callout text-fg-2">
        If it isn&rsquo;t available, use
      </label>
      <select id={id} value={value} disabled={saving} onChange={(e) => void save(e.target.value)} className={field({ extra: "w-full disabled:opacity-60" })}>
        <option value="">Nothing: tell me instead</option>
        {value && !listed ? <option value={value}>{state.model}{same(state, current) ? " (the usual model)" : " (no longer offered)"}</option> : null}
        <ModelOptions groups={groups} without={current} />
      </select>
      <p className="text-caption text-fg-3">
        {!value
          ? "For when a limit is reached or a provider is down. One from a different provider helps most."
          : same(state, current) || state.provider === current.provider
            ? `Also from ${provider?.name || state.provider}, so it won't help when that provider is down. A different provider would.`
            : "It takes over for that reply and the chat says so. Your messages go to its provider then."}
        {state.more ? ` ${state.more} more set by hand ${state.more === 1 ? "comes" : "come"} after it.` : ""}
      </p>
      {error ? <Line tone="error">{error}</Line> : null}
    </div>
  );
}

/**
 * The model the bot's background helpers run on (the tasks it hands off: Hermes's `delegation.provider` and
 * `delegation.model`). By default they use the bot's own model; a cheaper or faster one keeps big jobs affordable.
 */
function HelpersModel({ profile, groups, bridgeConfirms }: { profile: string; groups: ModelGroup[]; bridgeConfirms: boolean }) {
  const [pending, setPending] = useState<{ value: string; text: string; confirm: boolean; confirmId?: string } | null>(null);
  const id = useId();
  const [state, setState] = useState<HelpersModelState | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let live = true;
    fleetApi
      .helpers(profile)
      .then((r) => live && (r.ok ? setState(r) : setError(r.error || "")))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [profile]);

  if (!state) return null;
  const value = state.model ? `${state.provider}\u0000${state.model}` : "";
  // A pin to a model that's no longer offered stays listed, so the select says what it is.
  const offered = groups.some((g) => g.provider === state.provider && g.models.includes(state.model));

  async function save(next: string, confirm = false, confirmId?: string) {
    const [provider = "", model = ""] = next ? next.split("\u0000") : [];
    setPending(null);
    setSaving(true);
    setError("");
    try {
      const res = await fleetApi.setHelpers(profile, provider, model, confirm, confirmId);
      if (res.confirm) {
        if (profile !== "chief" && bridgeConfirms && !res.confirmId?.trim()) {
          throw new Error("Hermes didn’t identify this change. Select the helper model again.");
        }
        setPending({ value: next, text: res.confirm, confirm: true, confirmId: res.confirmId });
        return;
      }
      if (!res.ok) throw new Error(res.error || "That didn't save.");
      if (res.provider !== provider || res.model !== model) throw new Error("Reopen this profile to check which model its helpers use.");
      setState(res);
    } catch (e) {
      setError(friendlyError(e, "That didn't save."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-1 pt-1">
      <label htmlFor={id} className="block text-callout text-fg-2">
        Helpers use
      </label>
      <select id={id} value={pending?.value ?? value} disabled={saving} onChange={(e) => {
        const next = e.target.value;
        setError("");
        if (next === value) setPending(null);
        else if (next && profile !== "chief" && !bridgeConfirms) {
          const [provider, model] = next.split("\u0000");
          setPending({ value: next, text: accessNotice(profile, { provider, model }), confirm: false });
        }
        else void save(next);
      }} className={field({ extra: "w-full disabled:opacity-60" })}>
        <option value="">The same model</option>
        {value && !offered ? <option value={value}>{state.model} (no longer offered)</option> : null}
        <ModelOptions groups={groups} />
      </select>
      <p className="text-caption text-fg-3">For the tasks it hands off to helpers. A faster or cheaper model keeps big jobs quick and affordable.</p>
      {pending ? (
        <ConfirmModel label={pending.confirm ? "Confirm helper change" : "Share with helpers"} text={pending.text}
          onConfirm={() => void save(pending.value, pending.confirm, pending.confirmId)} onCancel={() => setPending(null)} />
      ) : null}
      {error ? <Line tone="error">{error}</Line> : null}
    </div>
  );
}

function Line({ tone, children }: { tone: "ok" | "error" | "warn"; children: React.ReactNode }) {
  const Icon = tone === "ok" ? CircleCheckIcon : CircleAlertIcon;
  return (
    <p role={tone === "error" ? "alert" : "status"} className={`flex items-start gap-2 text-callout ${tone === "error" ? "text-danger" : "text-fg-2"}`}>
      <Icon className={`mt-0.5 size-4 shrink-0 ${tone === "ok" ? "text-ok" : tone === "warn" ? "text-warn" : ""}`} />
      <span>{children}</span>
    </p>
  );
}
