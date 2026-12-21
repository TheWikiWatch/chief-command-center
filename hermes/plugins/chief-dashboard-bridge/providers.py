"""Model provider connection for onboarding and Settings: contract `chief.providers.v1`.

Every provider fact comes from Hermes itself, never from a list kept here:

- the catalog and each provider's auth type / key variable: ``hermes_cli.inventory`` (the same builder as
  Hermes's `model.options` RPC and its dashboard's /api/model/options) and ``hermes_cli.auth.PROVIDER_REGISTRY``;
- saving a key: ``hermes_cli.credential_lifecycle.save_provider_env_credential`` (writes the profile's .env
  and rotates stale copies);
- choosing the main model: the dashboard's own /api/model/set handler (model validation, the expensive-model
  guard, credential pointers);
- custom and local OpenAI-compatible endpoints: the dashboard's custom-endpoint handlers (probe /models,
  save under `providers:`, keys in .env by reference);
- the live test: ``agent.auxiliary_client.call_llm``, which speaks every provider's API style;
- what each model can do (reasoning, fast), how much of a plan is left and when a rate limit lifts: the same catalog
  payload (Hermes 0.22: ``capabilities``, ``usage`` from its usage cache, ``limit`` from the credential pool);
- reasoning effort: ``agent.reasoning_overrides`` per model (dotted names, so written as a whole mapping, through
  ``cli.save_config_value``, Hermes's one-key writer) over ``agent.reasoning_effort``, the levels from
  ``agent.reasoning_effort.route_supported_efforts``.

Everything runs in the chief profile's scope. Keys are accepted, never returned or logged. A contract test
(hermes/tests/contract) exercises these imports against each Hermes pin before it ships.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .data import chief_config_scope, chief_home
from .util import subdict, write_json_atomic

logger = logging.getLogger("chief-dashboard-bridge")

CONTRACT = "chief.providers.v1"
_SLUG = re.compile(r"^[a-z0-9][a-z0-9._:-]{0,63}$")
_ENV = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")
# Rows a person can finish connecting inside the app. OAuth and cloud-SDK providers are listed but set up
# with Hermes's own tools for now.
_KEY_AUTH = {"api_key"}


class ProvidersError(ValueError):
    pass


def _run(coro):
    """Run a dashboard coroutine from a bridge request thread (which has no event loop)."""
    return asyncio.run(coro)


# OpenRouter is Hermes's default aggregator and is not in PROVIDER_REGISTRY; Hermes's own setup flow
# (hermes_cli/model_setup_flows.py) synthesizes it with this variable.
_UNREGISTERED_KEY_ENV = {"openrouter": "OPENROUTER_API_KEY"}


def _key_env(slug: str, raw: dict[str, Any] | None = None) -> str:
    reg = _registry(slug)
    if reg is not None and getattr(reg, "auth_type", "") in _KEY_AUTH:
        env_vars = [str(v) for v in (getattr(reg, "api_key_env_vars", None) or ()) if v]
        if env_vars:
            return env_vars[0]
    if raw and str(raw.get("auth_type") or "") in _KEY_AUTH and raw.get("key_env"):
        return str(raw["key_env"])
    return _UNREGISTERED_KEY_ENV.get(slug, "")


def _saved_key_names() -> set[str]:
    """Names (never values) of the keys in the chief's own .env. Call inside chief_config_scope."""
    from hermes_cli.config import load_env

    return {name for name, value in (load_env() or {}).items() if str(value or "").strip()}


def _registry(slug: str):
    try:
        from hermes_cli.auth import PROVIDER_REGISTRY

        return PROVIDER_REGISTRY.get(slug)
    except Exception:
        return None


def _row(raw: dict[str, Any]) -> dict[str, Any]:
    slug = str(raw.get("slug") or "")
    reg = _registry(slug)
    auth_type = str(getattr(reg, "auth_type", "") or raw.get("auth_type") or "")
    key_env = _key_env(slug, raw)
    if slug == "custom" or raw.get("is_user_defined"):
        kind = "custom"
    elif key_env:
        kind = "key"
    else:
        kind = "external"  # OAuth, cloud SDK or external process: set up with Hermes's own tools
    return {
        "slug": slug,
        "name": str(raw.get("name") or slug),
        "kind": kind,
        "authType": auth_type,
        "keyEnv": key_env,
        "connected": bool(raw.get("authenticated")),
        "current": bool(raw.get("is_current")),
        "models": [str(m) for m in (raw.get("models") or [])][:200],
        "featured": [str(m) for m in (raw.get("featured_models") or [])][:12],
        "warning": str(raw.get("warning") or ""),
        "caps": _caps(raw),
        "usage": _usage(raw.get("usage")),
        "limit": _limit(raw.get("limit")),
        "plan": _plan(raw.get("plan_usage"), raw.get("usage_levels"), raw),
    }


def _caps(raw: dict[str, Any]) -> dict[str, dict[str, bool]]:
    """model -> {reasoning, fast, canDisable} for the listed models (Hermes's catalog says; reasoning defaults on)."""
    caps = subdict(raw, "capabilities")
    out: dict[str, dict[str, bool]] = {}
    for model in [str(m) for m in (raw.get("models") or [])][:200]:
        entry = subdict(caps, model)
        out[model] = {"reasoning": bool(entry.get("reasoning", True)), "fast": bool(entry.get("fast")), "canDisable": bool(entry.get("can_disable_reasoning"))}
    return out


def _tightest(windows: Any) -> dict[str, Any] | None:
    best: tuple[float, dict] | None = None
    for w in windows or []:
        if not isinstance(w, dict):
            continue
        try:
            used = float(w.get("used_percent"))  # type: ignore[arg-type]  # None raises, and is skipped
        except (TypeError, ValueError):
            continue
        if best is None or used > best[0]:
            best = (used, w)
    if best is None:
        return None
    used, w = best
    return {"left": max(0, min(100, round(100 - used))), "resetsAt": str(w.get("resets_at") or "") or None, "window": str(w.get("label") or "")}


def _usage(raw: Any) -> dict[str, Any] | None:
    """A plan in one line: how much of its tightest window is left and when that resets (Hermes's usage cache; None
    when it can't say). With several accounts, the one with the most left, since Hermes moves on to it."""
    if not isinstance(raw, dict):
        return None
    if raw.get("windows"):
        return _tightest(raw["windows"])
    accounts = [a for a in raw.get("accounts") or [] if isinstance(a, dict)]
    shown = [t for t in (_tightest(a.get("windows")) for a in accounts) if t]
    if shown:
        return {**max(shown, key=lambda t: t["left"]), "accounts": len(accounts)}
    if accounts and all(a.get("state") == "limited" for a in accounts):
        resets = sorted(str(a.get("resets_at")) for a in accounts if a.get("resets_at"))
        return {"left": 0, "resetsAt": resets[0] if resets else None, "window": "", "accounts": len(accounts)}
    return None


def _plan(raw: Any, levels: Any, row: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """A Nous plan with usage windows (Hermes 0.22.5), as its own pickers draw it (`hermes_cli/model_picker_usage.py`):
    each allowance (`day`, `week`, `month`, `top_tier` or the server's own) with how much is used, when it refills
    (epoch seconds) and which models it covers (`all`, or `large` ones); the plan's picks; which models are Large and
    which are Free (a full allowance never stops a Free one); whether it's paused; whether credits pay once one is
    full. A full window is said here, since Hermes leaves `usage` and `limit` off this row. None for other accounts."""
    if not isinstance(raw, dict) or raw.get("kind") != "usage_window":
        return None
    gauges = []
    for g in (raw.get("gauges") or [])[:8]:
        if not isinstance(g, dict):
            continue
        try:
            left = max(0.0, min(1.0, float(g.get("left_fraction"))))  # type: ignore[arg-type]  # None raises, and is skipped
        except (TypeError, ValueError):
            continue
        resets = g.get("resets_at_ms")
        gauges.append(
            {
                "label": str(g.get("label") or ""),
                "title": str(g.get("title") or ""),
                "used": round((1.0 - left) * 100),
                "full": left <= 0.0,
                "resetsAt": resets / 1000 if isinstance(resets, (int, float)) and not isinstance(resets, bool) and resets > 0 else None,
                "scope": "large" if g.get("scope") == "top_tier" else "all",
            }
        )
    levels = levels if isinstance(levels, dict) else {}
    credits = raw.get("credits_pay")
    row = row or {}
    # 1.x sends explicit exemptions and gateway-computed multipliers instead of levels.
    # A subscription is exempt from this meter, but is not advertised as free.
    free = row.get("usage_free_models")
    if not isinstance(free, list):
        free = [m for m, level in levels.items() if level == "free"]
    subscription = [m for m in (raw.get("subscription_model_ids") or []) if isinstance(m, str) and m][:200]
    exempt = list(dict.fromkeys(m for m in [*free, *subscription] if isinstance(m, str) and m))
    meters = {
        m: value
        for m, value in subdict(row, "usage_multipliers").items()
        if isinstance(m, str) and m and m not in exempt and type(value) in (int, float) and 0 < value <= 100_000
    }
    rates: dict[str, Any] = {}
    if meters:
        rates["multipliers"] = dict(list(meters.items())[:200])
        for key, source in (("basis", "usage_basis"), ("basisName", "usage_basis_name")):
            label = row.get(source)
            if isinstance(label, str) and label.strip():
                rates[key] = label.strip()[:160]
    return {
        "name": str(raw.get("plan") or ""),
        "gauges": gauges,
        "paused": str(raw.get("paused_reason") or "") or None,
        "creditsPay": credits if isinstance(credits, bool) else None,
        "featured": [str(m) for m in (raw.get("featured_model_ids") or [])][:20],
        "large": [str(m) for m in (raw.get("top_tier_model_ids") or [])][:200],
        "free": exempt[:200],
        "subscription": subscription,
        **rates,
    }


def _limit(raw: Any) -> dict[str, Any] | None:
    """A rate limit Hermes's credential pool is sitting out: the whole account until a time, or some models."""
    if not isinstance(raw, dict):
        return None
    if raw.get("scope") == "account" and raw.get("resets_at"):
        return {"scope": "account", "until": str(raw["resets_at"])}
    models = raw.get("models") if isinstance(raw.get("models"), dict) else {}
    if raw.get("scope") == "models" and models:
        return {"scope": "models", "models": {str(m): str(t) for m, t in list(models.items())[:200]}}
    return None


def catalog(refresh: bool = False) -> dict[str, Any]:
    """Every provider Hermes knows, the current main model, and whether the chief can answer."""
    with chief_config_scope():
        from hermes_cli.inventory import build_model_options_payload, load_picker_context

        payload = build_model_options_payload(load_picker_context(), include_unconfigured=True, refresh=bool(refresh))
        saved = _saved_key_names()
    rows = [_row(r) for r in payload.get("providers") or [] if isinstance(r, dict) and r.get("slug") not in ("moa",)]
    for row in rows:
        # Connected with a key the app stored (removable here), or through a sign-in Hermes found on this PC.
        row["keySaved"] = bool(row["keyEnv"]) and row["keyEnv"] in saved
    return {
        "ok": True,
        "contract": CONTRACT,
        "provider": str(payload.get("provider") or ""),
        "model": str(payload.get("model") or ""),
        "providers": rows,
        "status": status(),
    }


def status() -> dict[str, Any]:
    """Can the chief's configured main model be served? Same resolver as a new session."""
    with chief_config_scope():
        try:
            from hermes_cli.config import load_config

            cfg = load_config() or {}
            model_cfg = subdict(cfg, "model")
            provider = str(model_cfg.get("provider") or "").strip()
            model = str(model_cfg.get("default") or model_cfg.get("model") or "").strip()
            if not provider or not model:
                return {"ready": False, "provider": provider, "model": model, "error": "No model is chosen yet."}
            from hermes_cli.auth import has_usable_secret
            from hermes_cli.runtime_provider import resolve_runtime_provider

            runtime = resolve_runtime_provider(requested=provider, target_model=model)
            api_key = runtime.get("api_key")
            key_text = "" if callable(api_key) else str(api_key or "").strip()
            usable = (
                callable(api_key)
                or key_text in {"aws-sdk", "no-key-required"}
                or has_usable_secret(key_text)
                or bool(runtime.get("command"))
                or _is_local(str(runtime.get("base_url") or ""))
            )
            if not usable:
                return {"ready": False, "provider": provider, "model": model, "error": f"No usable credentials for {provider}."}
            return {"ready": True, "provider": provider, "model": model, "error": ""}
        except Exception as exc:
            logger.info("provider status: %s", type(exc).__name__)
            return {"ready": False, "provider": "", "model": "", "error": _plain(exc)}


def _is_local(url: str) -> bool:
    try:
        from agent.model_metadata import is_local_endpoint

        return bool(url) and bool(is_local_endpoint(url))
    except Exception:
        return False


def save_key(slug: str, key: str) -> dict[str, Any]:
    """Store an API key for a key-based provider (profile .env). Never echoes the key."""
    slug = (slug or "").strip().lower()
    key = (key or "").strip()
    if not _SLUG.match(slug):
        return {"ok": False, "error": "Unknown provider."}
    env_var = _key_env(slug)
    if not env_var or not _ENV.match(env_var):
        return {"ok": False, "error": "This provider isn't set up with a key."}
    if not key or len(key) > 4096 or any(c.isspace() for c in key):
        return {"ok": False, "error": "That doesn't look like an API key."}
    with chief_config_scope():
        from hermes_cli.credential_lifecycle import save_provider_env_credential

        save_provider_env_credential(env_var, key)
    _forget_listing(slug)
    return {"ok": True, "provider": slug}


def recommended_model(slug: str) -> str:
    with chief_config_scope():
        try:
            from hermes_cli.web_routers.models import get_recommended_default_model

            return str((get_recommended_default_model(provider=slug) or {}).get("model") or "")
        except Exception:
            return ""


def _fresh_models(slug: str, refresh: bool = True) -> list[str]:
    """This provider's own model list (Hermes's per-provider fetcher, which keeps its own hour-long cache unless
    `refresh`); [] when it has none to offer."""
    try:
        with chief_config_scope():
            from hermes_cli.models import provider_model_ids

            return [str(m) for m in (provider_model_ids(slug, force_refresh=bool(refresh)) or [])][:_ALL_MAX]
    except Exception as exc:
        logger.info("provider models: %s", type(exc).__name__)
        return []


def provider_models(slug: str) -> dict[str, Any]:
    """Models a connected provider offers (its whole list fetched fresh, Hermes's own picks first), with Hermes's
    recommended default. Only this provider is asked: a refreshed catalog would probe every provider to answer for one."""
    for row in catalog()["providers"]:
        if row["slug"] == slug:
            listing = _listing(slug, refresh=True)
            full = listing["models"] if listing else []
            listed = set(full)
            models = [m for m in row["models"] if m in listed] + [m for m in full if m not in row["models"]] if full else row["models"]
            return {
                "ok": True,
                "provider": slug,
                "models": models,
                "featured": row["featured"],
                "recommended": recommended_model(slug),
                "connected": row["connected"],
            }
    return {"ok": False, "error": "Unknown provider."}


# ----------------------------------------------------------------------------- every model of one provider


# Hermes's picker lists a hand-picked few of an aggregator's models (OpenRouter: about 30 of 400+), so a model released
# since never shows. The provider view lists the provider's whole catalog, newest first, beside those picks.
_ALL_MAX = 1000
_ALL_TTL = 3600.0
_all_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_all_lock = threading.Lock()


def _openrouter_listing(timeout: float = 20.0) -> dict[str, Any] | bool | None:
    """OpenRouter's whole public catalog (no key is sent), in its own order (newest first), read the way Hermes reads
    it for its short list: only models that can call tools, since Chief needs them and one that can't fails at its
    first tool call; image-making models left out. None when it can't be read; False when the chief reaches
    OpenRouter through a relay (then the relay's own list, from Hermes's fetcher, is the truth)."""
    with chief_config_scope():
        from hermes_cli.models import (
            _OPENROUTER_CATALOG_URL,
            _chat_catalog_rows,
            _configured_relay_base_url,
            _fetch_live_catalog_index,
            _openrouter_model_supports_tools,
            _urlopen_model_catalog_request,
        )

        if _configured_relay_base_url("openrouter"):
            return False
        live = _fetch_live_catalog_index(_OPENROUTER_CATALOG_URL, timeout, _urlopen_model_catalog_request)
        if live is None:
            return None
        items = live[0]
        models: list[str] = []
        names: dict[str, str] = {}
        caps: dict[str, dict[str, bool]] = {}
        hidden = 0
        for item in items:
            mid = str(item.get("id") or "").strip() if isinstance(item, dict) else ""
            if not mid or len(mid) > 200 or mid in caps:
                continue
            if not _openrouter_model_supports_tools(item):
                hidden += 1
                continue
            raw_params = item.get("supported_parameters")
            params = [str(p) for p in raw_params] if isinstance(raw_params, list) else []
            models.append(mid)
            name = str(item.get("name") or "").strip()
            if name and name != mid:
                names[mid] = name[:120]
            caps[mid] = {"reasoning": "reasoning" in params or "include_reasoning" in params, "fast": False, "canDisable": False}
        models = [str(m) for m in _chat_catalog_rows(models)]
    if not models:
        return None
    return {"models": models[:_ALL_MAX], "names": names, "caps": caps, "hidden": hidden}


def _listing(slug: str, refresh: bool = False) -> dict[str, Any] | None:
    """One provider's whole model list ({models, names, caps, hidden, fetchedAt}), kept an hour; `refresh` fetches it
    again. A failed fetch keeps the last good list."""
    now = time.monotonic()
    with _all_lock:
        hit = _all_cache.get(slug)
    if hit and not refresh and now - hit[0] < _ALL_TTL:
        return hit[1]
    listing: dict[str, Any] | None = None
    if slug == "openrouter":
        read: dict[str, Any] | bool | None = None
        try:
            read = _openrouter_listing()
        except Exception as exc:
            logger.info("openrouter listing: %s", type(exc).__name__)
        if read is None and hit:
            return hit[1]  # unreachable: the last whole list beats Hermes's short one
        listing = read if isinstance(read, dict) else None
    if listing is None:
        fresh = _fresh_models(slug, refresh)
        listing = {"models": fresh, "names": {}, "caps": {}, "hidden": 0} if fresh else None
    if listing is None:
        return hit[1] if hit else None
    listing["fetchedAt"] = time.time()
    with _all_lock:
        _all_cache[slug] = (now, listing)
    return listing


def _forget_listing(slug: str) -> None:
    with _all_lock:
        _all_cache.pop(slug, None)


def all_models(slug: str, refresh: bool = False) -> dict[str, Any]:
    """Every model one connected provider offers, for the picker's provider view: Hermes's own picks (`suggested`,
    with what each can do and the plan details) and the provider's whole list (`models`, newest first where the
    provider says), with display names where it gives them and how many it left out for not using tools."""
    slug = (slug or "").strip()
    group = next((g for g in connected_models()["groups"] if g["provider"] == slug), None) if _SLUG.match(slug.lower()) else None
    if group is None:
        return {"ok": False, "error": "Connect this provider first."}
    listing = _listing(slug, refresh=refresh) or {}
    models = listing.get("models") or group["models"]
    shown = set(models) | set(group["models"])
    caps = {m: c for m, c in (listing.get("caps") or {}).items() if m in shown}
    caps.update(group.get("caps") or {})  # Hermes's own word on a model beats what the listing says
    return {
        "ok": True,
        "contract": CONTRACT,
        "provider": slug,
        "name": group["name"],
        "suggested": group["models"],
        "models": models,
        "names": {m: n for m, n in (listing.get("names") or {}).items() if m in shown},
        "caps": caps,
        "hidden": int(listing.get("hidden") or 0),
        "fetchedAt": listing.get("fetchedAt"),
    }


def offers(slug: str, model: str) -> bool:
    """Whether a connected provider offers this model: in Hermes's picks, or in the provider's whole list."""
    group = next((g for g in connected_models()["groups"] if g["provider"] == slug), None)
    if group is None or not model:
        return False
    if model in group["models"]:
        return True
    listing = _listing(slug)
    return bool(listing) and model in listing["models"]


def _scope(home: Path | None):
    """Hermes code as if HERMES_HOME were `home` (a worker profile), or the chief's profile."""
    if home is None:
        return chief_config_scope()
    from .persona import profile_scope

    return profile_scope(home)


def choose_model(slug: str, model: str, *, confirm_expensive: bool = False, home: Path | None = None) -> dict[str, Any]:
    """Make provider/model a profile's main model (the chief's unless `home` names another), through Hermes's
    own model assignment, so its expensive-model guard applies."""
    slug, model = (slug or "").strip(), (model or "").strip()
    if not _SLUG.match(slug.lower()) or not model or len(model) > 200:
        return {"ok": False, "error": "Choose a provider and a model."}
    with _scope(home):
        from hermes_cli.web_models import ModelAssignment
        from hermes_cli.web_routers.models import set_model_assignment

        body = ModelAssignment(scope="main", provider=slug, model=model, confirm_expensive_model=confirm_expensive)
        try:
            result = _run(set_model_assignment(body))
        except Exception as exc:
            return {"ok": False, "error": _plain(exc)}
    if isinstance(result, dict) and result.get("confirm_required"):
        return {"ok": False, "confirm": str(result.get("confirm_message") or "This model is expensive. Use it anyway?")}
    if isinstance(result, dict) and result.get("ok") is False:
        return {"ok": False, "error": str(result.get("error") or result.get("detail") or "Hermes did not accept that model.")}
    return {"ok": True, "provider": slug, "model": model, **({"status": status()} if home is None else {})}


def remove_key(slug: str) -> dict[str, Any]:
    """Forget a provider's API key (Hermes's credential lifecycle also drops its pooled copies)."""
    slug = (slug or "").strip().lower()
    env_var = _key_env(slug) if _SLUG.match(slug) else ""
    if not env_var or not _ENV.match(env_var):
        return {"ok": False, "error": "This provider isn't set up with a key."}
    with chief_config_scope():
        from hermes_cli.config import load_config

        model_cfg = (load_config() or {}).get("model")
        current = str(model_cfg.get("provider") or "").strip().lower() if isinstance(model_cfg, dict) else ""
        if current == slug:
            return {"ok": False, "code": "in_use", "error": "Your chief is using this provider. Switch the chief to another model first."}
        if env_var not in _saved_key_names():
            return {"ok": False, "code": "not_saved", "error": "This app didn't store that sign-in, so it can't remove it. It comes from elsewhere on this PC."}
        from hermes_cli.credential_lifecycle import remove_provider_env_credential

        remove_provider_env_credential(env_var)
    _forget_listing(slug)
    return {"ok": True, "provider": slug}


def connected_models(refresh: bool = False) -> dict[str, Any]:
    """Every model the owner can pick right now: the models of each connected provider (the chief's keys and
    endpoints), current choice first. What a bot's model dropdown lists."""
    data = catalog(refresh=refresh)
    groups = []
    for row in data["providers"]:
        if not row["connected"] or row["kind"] == "external" and not row["models"]:
            continue
        models = row["models"] or row["featured"]
        if not models:
            continue
        groups.append(
            {
                "provider": row["slug"],
                "name": row["name"],
                "kind": row["kind"],
                "models": models,
                "caps": {m: c for m, c in row["caps"].items() if m in models},
                "usage": row["usage"],
                "limit": row["limit"],
                "plan": row["plan"],
            }
        )
    groups.sort(key=lambda g: (g["provider"] != data["provider"], g["name"].lower()))
    return {
        "ok": True,
        "contract": CONTRACT,
        "current": {"provider": data["provider"], "model": data["model"]},
        "groups": groups,
        "favorites": favorites(),
    }


# ----------------------------------------------------------------------------- favourites


_FAVORITES_FILE = "chief_model_favorites.json"
_FAVORITES_MAX = 40
_favorites_lock = threading.Lock()


def favorites() -> list[dict[str, str]]:
    """The owner's starred models ({provider, model}), for every bot's picker. Hermes keeps its own only in its
    desktop app's browser storage, so the bridge keeps these in the chief's profile."""
    try:
        doc = json.loads((chief_home() / _FAVORITES_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for item in doc.get("favorites") or [] if isinstance(doc, dict) else []:
        if isinstance(item, dict) and _SLUG.match(str(item.get("provider") or "").lower()) and 0 < len(str(item.get("model") or "")) <= 200:
            out.append({"provider": str(item["provider"]), "model": str(item["model"])})
    return out[:_FAVORITES_MAX]


def set_favorite(provider: str, model: str, on: bool) -> dict[str, Any]:
    provider, model = (provider or "").strip(), (model or "").strip()
    if not _SLUG.match(provider.lower()) or not model or len(model) > 200:
        return {"ok": False, "error": "Choose a provider and a model."}
    with _favorites_lock:
        current = [f for f in favorites() if (f["provider"], f["model"]) != (provider, model)]
        if on:
            if len(current) >= _FAVORITES_MAX:
                return {"ok": False, "error": f"Up to {_FAVORITES_MAX} favourites. Unstar one first."}
            current.insert(0, {"provider": provider, "model": model})
        write_json_atomic(chief_home() / _FAVORITES_FILE, {"favorites": current})
    return {"ok": True, "favorites": current}


# ----------------------------------------------------------------------------- reasoning effort


# Hermes's ladder without its internal "ultra" step (a Codex harness mode, sent as max elsewhere).
EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")


def _effort_text(value: Any) -> str:
    if value is False:
        return "none"
    text = str(value or "").strip().lower()
    return "none" if text in ("false", "disabled", "off") else text


def provider_label(slug: str) -> str:
    """Friendly display name for a connected provider slug (never secrets); falls back to the slug."""
    slug = (slug or "").strip()
    if not slug:
        return ""
    lower = slug.lower()
    try:
        for group in connected_models().get("groups") or []:
            gp = str(group.get("provider") or "")
            if gp == slug or gp.lower() == lower:
                name = str(group.get("name") or "").strip()
                if name:
                    return name
    except Exception:
        pass
    return slug


def supported_efforts(slug: str, model: str) -> list[str]:
    """Reasoning effort levels accepted for `(slug, model)` on the chief's route."""
    fallback: list[str] = list(EFFORTS)
    with chief_config_scope():
        try:
            from agent.reasoning_effort import route_supported_efforts

            levels: list[str] = [str(lvl) for lvl in route_supported_efforts(slug, model) if lvl in EFFORTS]
        except Exception:
            levels = list(fallback)
    return levels or fallback


def effort(home: Path | None = None) -> dict[str, Any]:
    """How hard a profile's current model thinks: its own setting (per model), else the profile's, else the
    provider's default; and the levels its route takes."""
    with _scope(home):
        from hermes_cli.config import load_config

        cfg = load_config() or {}
        model_cfg = subdict(cfg, "model")
        provider = str(model_cfg.get("provider") or "").strip()
        model = str(model_cfg.get("default") or model_cfg.get("model") or "").strip()
        agent = subdict(cfg, "agent")
        overrides = subdict(agent, "reasoning_overrides")
        try:
            from agent.reasoning_effort import route_supported_efforts

            levels = [lvl for lvl in route_supported_efforts(provider, model) if lvl in EFFORTS]
        except Exception:
            levels = list(EFFORTS)
    own = _effort_text(overrides.get(model)) if model in overrides else ""
    general = _effort_text(agent.get("reasoning_effort"))
    return {
        "ok": True,
        "provider": provider,
        "model": model,
        "effort": own if own in EFFORTS else "",
        "general": general if general in EFFORTS else "",
        "levels": levels or list(EFFORTS),
    }


def set_effort(value: str, home: Path | None = None) -> dict[str, Any]:
    """Set (or with "" clear) the effort for the profile's current model. Hermes reads it on every turn."""
    value = (value or "").strip().lower()
    current = effort(home)
    model = current["model"]
    if not model:
        return {"ok": False, "error": "Choose a model first."}
    if value and value not in current["levels"]:
        return {"ok": False, "error": "That model doesn't take that level."}
    with _scope(home):
        from cli import save_config_value
        from hermes_cli.config import get_config_path, read_user_config_raw

        path = get_config_path()
        agent = subdict(read_user_config_raw(path) or {}, "agent")
        overrides = dict(subdict(agent, "reasoning_overrides"))
        if value:
            overrides[model] = value
        else:
            overrides.pop(model, None)
        # Model names have dots, which a dotted key path would split: the whole mapping goes under one key, through
        # Hermes's one-key writer (a whole-file rewrite would undo a setting Hermes saved meanwhile).
        if not save_config_value("agent.reasoning_overrides", overrides):
            return {"ok": False, "error": "Couldn't save the thinking level. Try again."}
    from .data import forget_yaml

    forget_yaml(path)
    return effort(home)


def helpers(home: Path | None = None) -> dict[str, Any]:
    """The model a profile's background helpers use (Hermes's `delegation.provider` / `delegation.model`), or ""
    for both when they use the profile's own model (Hermes's default)."""
    with _scope(home):
        from hermes_cli.config import load_config

        delegation = subdict(load_config() or {}, "delegation")
    return {"ok": True, "provider": str(delegation.get("provider") or "").strip(), "model": str(delegation.get("model") or "").strip()}


def set_helpers(slug: str, model: str, home: Path | None = None) -> dict[str, Any]:
    """Pin a profile's helpers to provider/model, or with both "" let them use the profile's own model again. Hermes
    reads it whenever a helper starts (tools/delegate_tool_config.py), as its own Settings writes it."""
    slug, model = (slug or "").strip(), (model or "").strip()
    if bool(slug) != bool(model) or (slug and not _SLUG.match(slug.lower())) or len(model) > 200:
        return {"ok": False, "error": "Choose a provider and a model."}
    with _scope(home):
        from cli import save_config_value
        from hermes_cli.config import get_config_path, read_user_config_raw

        path = get_config_path()
        # One native write: a failed second field must never mix a new provider
        # with the old model. Keep explicit delegation limits and permissions.
        previous = subdict(read_user_config_raw(path) or {}, "delegation")
        if not save_config_value("delegation", {**previous, "provider": slug, "model": model}):
            return {"ok": False, "error": "Couldn't save the helpers' model. Try again."}
    from .data import forget_yaml

    forget_yaml(path)
    return helpers(home)


def _backup_chain(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """The profile's usable fallbacks, in Hermes's order: `fallback_providers`, then the older `fallback_model`."""
    out = []
    for key in ("fallback_providers", "fallback_model"):
        raw = cfg.get(key)
        for item in raw if isinstance(raw, list) else [raw]:
            if isinstance(item, dict) and str(item.get("provider") or "").strip() and str(item.get("model") or "").strip():
                out.append(item)
    return out


def backup() -> dict[str, Any]:
    """The model the chief switches to for a reply its own model can't give (a limit, an outage, an expired key):
    Hermes's first fallback. `more` counts any others set by hand, which stay behind it."""
    with chief_config_scope():
        from hermes_cli.config import load_config

        chain = _backup_chain(load_config() or {})
    first = chain[0] if chain else {}
    return {
        "ok": True,
        "provider": str(first.get("provider") or "").strip(),
        "model": str(first.get("model") or "").strip(),
        "more": max(0, len(chain) - 1),
    }


def set_backup(slug: str, model: str) -> dict[str, Any]:
    """Choose the chief's backup model, or with both "" have none. Hermes reads it on the next message."""
    slug, model = (slug or "").strip(), (model or "").strip()
    if bool(slug) != bool(model) or (slug and not _SLUG.match(slug.lower())) or len(model) > 200:
        return {"ok": False, "error": "Choose a provider and a model."}
    with chief_config_scope():
        from cli import save_config_value
        from hermes_cli.config import get_config_path, read_user_config_raw

        path = get_config_path()
        raw = read_user_config_raw(path) or {}
        main = subdict(raw, "model")
        if slug and (slug, model) == (str(main.get("provider") or "").strip(), str(main.get("default") or main.get("model") or "").strip()):
            return {"ok": False, "error": "That's already the usual model. Choose a different one as the backup."}
        # The new choice takes the first place. Others set by hand keep theirs, except the same model twice.
        rest = [e for e in _backup_chain(raw)[1:] if (e.get("provider"), e.get("model")) != (slug, model)] if slug else []
        saved = save_config_value("fallback_providers", [{"provider": slug, "model": model}, *rest] if slug else [])
        # The older key is read after this one: folded in above, or a backup just removed would come back from it.
        if saved and raw.get("fallback_model"):
            saved = save_config_value("fallback_model", None)
        if not saved:
            return {"ok": False, "error": "Couldn't save the backup model. Try again."}
    from .data import forget_yaml

    forget_yaml(path)
    return backup()


def _provider_material(slug: str) -> tuple[dict | None, dict[str, str]]:
    """Private, one-provider snapshot. Never include the result in a response or log."""
    from hermes_cli.config import load_env, read_user_config_raw

    with chief_config_scope():
        from hermes_constants import get_hermes_home

        chief_env = load_env()
        raw_cfg = read_user_config_raw(get_hermes_home() / "config.yaml") or {}
    custom = (raw_cfg.get("providers") or {}).get(slug) if isinstance(raw_cfg.get("providers"), dict) else None
    env_names = [n for n in {_key_env(slug), str((custom or {}).get("key_env") or "")} if n and _ENV.match(n)]
    if custom is not None and not env_names:
        try:
            from hermes_cli.config import custom_endpoint_key_env

            name = custom_endpoint_key_env(slug)
            if name in chief_env:
                env_names.append(name)
        except Exception:
            pass
    return (custom if isinstance(custom, dict) else None), {name: chief_env[name] for name in env_names if chief_env.get(name)}


def _grant_revision(slug: str, home: Path, custom: dict | None, keys: dict[str, str]) -> tuple[bool, str]:
    """Inside the recipient's scope. Bind consent to both the source and any existing values it would replace."""
    from hermes_cli.config import load_env, read_user_config_raw

    current = subdict(read_user_config_raw(home / "config.yaml") or {}, "providers").get(slug) if custom is not None else None
    env = load_env() if keys else {}
    existing = {name: env.get(name) for name in keys}
    state = [str(home.resolve()), home.stat().st_ino, slug, custom, current, keys, existing]
    return (custom != current or keys != existing), hashlib.sha256(json.dumps(state, sort_keys=True, default=str).encode()).hexdigest()


def provider_change(slug: str, home: Path) -> tuple[bool, str]:
    """Does the model require granting or replacing a credential or endpoint? Read-only."""
    if not _SLUG.fullmatch(slug.lower()):
        raise ProvidersError("Unknown provider.")
    custom, keys = _provider_material(slug)
    with _scope(home):
        return _grant_revision(slug, home, custom, keys)


def model_warning(slug: str, model: str) -> str:
    """Run Hermes's own preflight before a provider grant, without assigning the model."""
    from hermes_cli.model_selection_guards import combined_selection_warning

    with chief_config_scope():
        warning = combined_selection_warning(model, provider=slug, base_url="")
    return str(warning.message) if warning is not None else ""


_grant_lock = threading.RLock()


def _restore_grant(home: Path, slug: str, custom: dict | None, previous: dict, keys: dict[str, str], prior_env: dict) -> None:
    """Compensate failed writes in the recipient's scope. Never restore over a different concurrent value."""
    from cli import save_config_value
    from hermes_cli.config import load_env, read_user_config_raw, save_env_value

    conflict = False
    for name, value in keys.items():
        try:
            current = load_env().get(name)
            if current == prior_env.get(name):
                continue
            if current != value:
                conflict = True
                continue
            if name in prior_env:
                save_env_value(name, prior_env[name])
            else:
                from hermes_cli.config import remove_env_value

                remove_env_value(name)
            if load_env().get(name) != prior_env.get(name):
                conflict = True
        except Exception:
            conflict = True
    if custom is not None:
        try:
            latest = subdict(read_user_config_raw(home / "config.yaml") or {}, "providers")
            if latest.get(slug) != previous.get(slug):
                if latest.get(slug) != custom:
                    conflict = True
                else:
                    restored = {k: v for k, v in latest.items() if k != slug}
                    if slug in previous:
                        restored[slug] = previous[slug]
                    if not save_config_value("providers", restored):
                        conflict = True
                    if subdict(read_user_config_raw(home / "config.yaml") or {}, "providers").get(slug) != previous.get(slug):
                        conflict = True
        except Exception:
            conflict = True
    if conflict:
        raise ProvidersError("Provider access could not be fully restored. Review this bot's provider settings before retrying.")


def grant_provider(slug: str, home: Path, *, revision: str = "", assign: Callable[[], dict[str, Any]] | None = None) -> dict[str, Any]:
    """Copy only this provider's keys and endpoint. Model changes supply the exact reviewed revision."""
    slug = (slug or "").strip()
    if not _SLUG.fullmatch(slug.lower()):
        return {"ok": False, "error": "Unknown provider."}
    from cli import save_config_value
    from hermes_cli.config import load_env, read_user_config_raw, save_env_value

    with _grant_lock:
        custom, keys = _provider_material(slug)
        with _scope(home):
            if revision and _grant_revision(slug, home, custom, keys)[1] != revision:
                raise ProvidersError("Provider access changed. Select the model again.")
            mine = subdict(read_user_config_raw(home / "config.yaml") or {}, "providers") if custom is not None else {}
            prior_env = {k: v for k, v in load_env().items() if k in keys} if keys else {}
            complete = False
            try:
                if custom is not None and not save_config_value("providers", {**mine, slug: custom}):
                    raise ProvidersError("Couldn't save the bot's settings. Try again.")
                for name, value in keys.items():
                    save_env_value(name, value)
                if assign is None:
                    complete = True
                    return {"ok": True, "provider": slug, "keys": len(keys)}
                if _grant_revision(slug, home, custom, keys)[0]:
                    raise ProvidersError("Could not verify provider access. Select the model again.")
                result = assign()
                complete = result.get("ok") is True
                return {**result, "keys_granted": len(keys)} if complete else result
            finally:
                if not complete:
                    _restore_grant(home, slug, custom, mine, keys, prior_env)


def check_endpoint(base_url: str, api_key: str = "") -> dict[str, Any]:
    """Probe an OpenAI-compatible endpoint (root or /v1) and list its models. The key is optional."""
    base_url = (base_url or "").strip()
    if not re.match(r"^https?://[^\s/]+", base_url):
        return {"ok": False, "reachable": False, "error": "Enter the endpoint's address, for example http://127.0.0.1:11434/v1"}
    with chief_config_scope():
        from hermes_cli.web_models import CustomEndpointUpdate
        from hermes_cli.web_routers.config_env import validate_custom_endpoint

        body = CustomEndpointUpdate(name="probe", base_url=base_url, model="", api_key=(api_key or "").strip() or None)
        try:
            result = _run(validate_custom_endpoint(body))
        except Exception as exc:
            return {"ok": False, "reachable": False, "error": _plain(exc)}
    return {
        "ok": bool(result.get("ok")),
        "reachable": bool(result.get("reachable")),
        "error": str(result.get("message") or ""),
        "models": [str(m) for m in (result.get("models") or [])][:200],
        "baseUrl": str(result.get("resolved_base_url") or base_url),
    }


def save_endpoint(name: str, base_url: str, model: str, api_key: str = "", make_default: bool = True) -> dict[str, Any]:
    """Save a custom endpoint (key, if any, kept in .env by reference) and, unless `make_default` is false (the
    Models & keys manager), make it the chief's main model."""
    name = (name or "").strip() or "Local model"
    base_url, model = (base_url or "").strip(), (model or "").strip()
    if not base_url or not model:
        return {"ok": False, "error": "An endpoint and a model are both needed."}
    with chief_config_scope():
        from hermes_cli.web_models import CustomEndpointUpdate
        from hermes_cli.web_routers.config_env import upsert_custom_endpoint

        body = CustomEndpointUpdate(name=name[:60], base_url=base_url, model=model, api_key=(api_key or "").strip() or None, make_default=bool(make_default))
        try:
            result = upsert_custom_endpoint(body)
        except Exception as exc:
            return {"ok": False, "error": _plain(exc)}
    return {"ok": True, "provider": str(result.get("id") or ""), "model": model, "status": status()}


def test_message(timeout: float = 45.0) -> dict[str, Any]:
    """Ask the main model for one tiny reply. Proves the key, the endpoint and the model together."""
    current = status()
    if not current.get("provider") or not current.get("model"):
        return {"ok": False, "error": "Choose a model first."}
    with chief_config_scope():
        try:
            from agent.auxiliary_client import call_llm

            reply = call_llm(
                provider=current["provider"],
                model=current["model"],
                messages=[{"role": "user", "content": "Reply with the single word: ready"}],
                max_tokens=16,
                timeout=timeout,
            )
        except Exception as exc:
            return {"ok": False, **_explain(exc)}
    text = _reply_text(reply)
    return {"ok": True, "reply": text[:120], "provider": current["provider"], "model": current["model"]}


def _reply_text(reply: Any) -> str:
    try:
        choice = reply.choices[0]
        return str(getattr(choice.message, "content", "") or "").strip()
    except Exception:
        return str(reply or "").strip()


def _explain(exc: Exception) -> dict[str, str]:
    """A person-sized reason for a failed test, never the key or a stack trace."""
    status_code = getattr(exc, "status_code", None) or getattr(getattr(exc, "response", None), "status_code", None)
    name = type(exc).__name__
    if status_code in (401, 403) or "Authentication" in name or "PermissionDenied" in name:
        return {"code": "rejected", "error": "The provider rejected the key."}
    if status_code == 404 or "NotFound" in name:
        return {"code": "model", "error": "The provider doesn't offer that model. Pick another one."}
    if status_code == 429 or "RateLimit" in name:
        return {"code": "rate", "error": "The key works but the provider is rate-limiting it right now. Try again in a minute."}
    if "Timeout" in name:
        return {"code": "timeout", "error": "The provider didn't answer in time."}
    if "Connection" in name or "ConnectError" in name:
        return {"code": "unreachable", "error": "Couldn't reach the provider. Check the internet connection or the endpoint address."}
    # Hermes 0.23 explains a key that isn't set with a terminal command (hermes_cli/runtime_provider_missing_key.py).
    if getattr(exc, "code", "") == "missing_api_key":
        return {"code": "missing", "error": "No key is saved for this provider yet. Add it here, then test again."}
    return {"code": "other", "error": _plain(exc)}


def _plain(exc: Exception) -> str:
    text = str(getattr(exc, "detail", "") or exc or type(exc).__name__)
    text = re.sub(r"(sk|key|token)[-_A-Za-z0-9]{12,}", "[hidden]", text)
    return text.splitlines()[0][:240] if text else type(exc).__name__
