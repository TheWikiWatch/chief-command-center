"""Model providers (providers.py): catalog shaping, key handling and refusals, against a fake Hermes registry."""

import contextlib
import importlib
import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "hermes/plugins/chief-dashboard-bridge"
package = types.ModuleType("test_providers_plugin")
package.__path__ = [str(PLUGIN)]
sys.modules.setdefault(package.__name__, package)
if "hermes_constants" not in sys.modules:
    constants = types.ModuleType("hermes_constants")
    constants.get_default_hermes_root = lambda: str(ROOT / "hermes/tests/.runtime/hermes")
    constants.named_profile_is_deleted = lambda _: False
    sys.modules["hermes_constants"] = constants
providers = importlib.import_module("test_providers_plugin.providers")

_MISSING = object()


def fake_module(test: unittest.TestCase, name: str, **attrs) -> types.ModuleType:
    """Put a fake Hermes module in sys.modules for one test; whatever was there comes back afterwards."""
    module = types.ModuleType(name)
    module.__dict__.update(attrs)
    old = sys.modules.get(name, _MISSING)
    sys.modules[name] = module

    def restore():
        if old is _MISSING:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = old

    test.addCleanup(restore)
    return module


KEY_REG = types.SimpleNamespace(auth_type="api_key", api_key_env_vars=("NOVA_API_KEY", "NOVA_OLD_KEY"))
OAUTH_REG = types.SimpleNamespace(auth_type="oauth_device_code", api_key_env_vars=())


class ProviderTestCase(unittest.TestCase):
    def setUp(self):
        scope = patch.object(providers, "chief_config_scope", contextlib.nullcontext)
        scope.start()
        self.addCleanup(scope.stop)
        self.env = {"NOVA_API_KEY": "synthetic-saved-value", "BLANK_API_KEY": "   "}
        self.config = {"model": {"provider": "orbit", "default": "orbit-large"}}
        self.saved: list[tuple[str, str]] = []
        self.removed: list[str] = []
        fake_module(self, "hermes_cli")
        fake_module(self, "hermes_cli.auth", PROVIDER_REGISTRY={"nova": KEY_REG, "orbit": OAUTH_REG}, has_usable_secret=lambda k: len(k) >= 8)
        fake_module(self, "hermes_cli.config", load_env=lambda: dict(self.env), load_config=lambda: self.config)
        fake_module(
            self,
            "hermes_cli.credential_lifecycle",
            save_provider_env_credential=lambda name, value: self.saved.append((name, value)),
            remove_provider_env_credential=lambda name: self.removed.append(name),
        )


class CatalogFixture(ProviderTestCase):
    def setUp(self):
        super().setUp()
        self.payload = {
            "provider": "nova",
            "model": "nova-small",
            "providers": [
                {
                    "slug": "nova",
                    "name": "Nova AI",
                    "authenticated": True,
                    "is_current": True,
                    "models": [f"nova-{i}" for i in range(300)],
                    "featured_models": [f"nova-{i}" for i in range(20)],
                },
                {"slug": "orbit", "name": "Orbit", "authenticated": False, "models": ["orbit-large"]},
                {"slug": "custom", "name": "My box", "is_user_defined": True, "authenticated": True, "models": ["local-7b"]},
                {"slug": "openrouter", "authenticated": False},
                {"slug": "moa", "name": "Mixture"},
                "not a row",
            ],
        }
        self.refresh_seen: list[bool] = []

        def build(_ctx, include_unconfigured, refresh):
            self.assertTrue(include_unconfigured)
            self.refresh_seen.append(refresh)
            return self.payload

        fake_module(self, "hermes_cli.inventory", build_model_options_payload=build, load_picker_context=lambda: {})
        providers._all_cache.clear()
        self.addCleanup(providers._all_cache.clear)
        status = patch.object(providers, "status", return_value={"ready": True, "provider": "nova", "model": "nova-small", "error": ""})
        status.start()
        self.addCleanup(status.stop)


class CatalogTests(CatalogFixture):
    def test_rows_are_shaped_for_the_dashboard(self):
        result = providers.catalog()
        self.assertEqual(result["contract"], providers.CONTRACT)
        self.assertEqual((result["provider"], result["model"]), ("nova", "nova-small"))
        rows = {r["slug"]: r for r in result["providers"]}
        self.assertEqual(list(rows), ["nova", "orbit", "custom", "openrouter"], "moa and non-dict rows are left out")
        nova = rows["nova"]
        self.assertEqual((nova["kind"], nova["authType"], nova["keyEnv"]), ("key", "api_key", "NOVA_API_KEY"))
        self.assertTrue(nova["connected"] and nova["current"])
        self.assertEqual(len(nova["models"]), 200)
        self.assertEqual(len(nova["featured"]), 12)
        self.assertEqual(rows["orbit"]["kind"], "external")
        self.assertEqual(rows["orbit"]["keyEnv"], "")
        self.assertEqual(rows["custom"]["kind"], "custom")
        self.assertEqual(rows["openrouter"]["name"], "openrouter")
        self.assertEqual((rows["openrouter"]["kind"], rows["openrouter"]["keyEnv"]), ("key", "OPENROUTER_API_KEY"))

    def test_key_saved_reports_names_only_never_values(self):
        result = providers.catalog()
        rows = {r["slug"]: r for r in result["providers"]}
        self.assertTrue(rows["nova"]["keySaved"])
        self.assertFalse(rows["openrouter"]["keySaved"])
        self.assertFalse(rows["orbit"]["keySaved"])
        self.assertNotIn("synthetic-saved-value", json.dumps(result))

    def test_refresh_is_passed_through(self):
        providers.catalog(refresh=True)
        providers.catalog()
        self.assertEqual(self.refresh_seen, [True, False])

    def test_provider_models_and_unknown_slug(self):
        with patch.object(providers, "recommended_model", return_value="nova-3"):
            found = providers.provider_models("nova")
        self.assertTrue(found["ok"])
        self.assertEqual(found["recommended"], "nova-3")
        self.assertEqual(len(found["featured"]), 12)
        self.assertEqual(providers.provider_models("ghost"), {"ok": False, "error": "Unknown provider."})

    def test_one_providers_models_are_fetched_without_probing_every_provider(self):
        asked = []
        fake_module(self, "hermes_cli.models", provider_model_ids=lambda slug, force_refresh: asked.append((slug, force_refresh)) or ["nova-fresh"])
        with patch.object(providers, "recommended_model", return_value=""):
            self.assertEqual(providers.provider_models("nova")["models"], ["nova-fresh"])
            self.assertEqual(asked, [("nova", True)])
            fake_module(self, "hermes_cli.models", provider_model_ids=lambda slug, force_refresh: [])
            self.assertEqual(providers.provider_models("nova")["models"], ["nova-fresh"], "a failed refetch keeps the last good list")
            providers._all_cache.clear()
            self.assertEqual(len(providers.provider_models("nova")["models"]), 200)  # nothing fetched ever: the catalog's list
        self.assertEqual(self.refresh_seen, [False, False, False], "the catalog itself is never refreshed for one provider")

    def test_connected_models_lists_connected_providers_current_first(self):
        self.payload["providers"].append(
            {"slug": "aurora", "name": "Aurora", "auth_type": "api_key", "key_env": "AURORA_KEY", "authenticated": True, "featured_models": ["aurora-1"]}
        )
        self.payload["providers"].append({"slug": "empty", "name": "Empty", "auth_type": "api_key", "key_env": "EMPTY_KEY", "authenticated": True})
        result = providers.connected_models()
        self.assertEqual(result["current"], {"provider": "nova", "model": "nova-small"})
        self.assertEqual([g["provider"] for g in result["groups"]], ["nova", "aurora", "custom"])
        aurora = next(g for g in result["groups"] if g["provider"] == "aurora")
        self.assertEqual(aurora["models"], ["aurora-1"], "featured models stand in when no full list is known")


class WholeListTests(CatalogFixture):
    """A provider's whole model list beside Hermes's picks (OpenRouter: its whole public catalog)."""

    def setUp(self):
        super().setUp()
        self.payload["providers"][3].update({"name": "OpenRouter", "authenticated": True, "models": ["or/pick", "or/gone"]})
        self.items = [
            {"id": "amazon/ergo-1.0", "name": "Amazon Ergo", "supported_parameters": ["tools", "reasoning"]},
            {"id": "or/no-tools", "name": "No tools", "supported_parameters": ["temperature"]},
            {"id": "or/pick", "name": "or/pick", "supported_parameters": ["tools"]},
            {"id": "or/image", "supported_parameters": ["tools"]},
            "not a model",
        ]
        self.fetches: list[str] = []
        self.relay = ""

        def fetch(url, timeout, opener):
            self.fetches.append(url)
            return None if self.items is None else (self.items, {})

        fake_module(
            self,
            "hermes_cli.models",
            _OPENROUTER_CATALOG_URL="https://openrouter.example/models",
            _fetch_live_catalog_index=fetch,
            _urlopen_model_catalog_request=object(),
            _openrouter_model_supports_tools=lambda item: "tools" in (item.get("supported_parameters") or []),
            _chat_catalog_rows=lambda models: [m for m in models if "image" not in m],
            _configured_relay_base_url=lambda slug: self.relay,
            provider_model_ids=lambda slug, force_refresh: ["relay-1"] if slug == "openrouter" else [f"{slug}-live"],
        )

    def test_openrouter_lists_its_whole_catalog_newest_first_beside_hermess_picks(self):
        result = providers.all_models("openrouter")
        self.assertTrue(result["ok"])
        self.assertEqual(result["suggested"], ["or/pick", "or/gone"])
        self.assertEqual(result["models"], ["amazon/ergo-1.0", "or/pick"], "tool users only, image makers left out, in OpenRouter's order")
        self.assertEqual(result["names"], {"amazon/ergo-1.0": "Amazon Ergo"})
        self.assertTrue(result["caps"]["amazon/ergo-1.0"]["reasoning"])
        self.assertEqual(result["hidden"], 1)
        self.assertIsInstance(result["fetchedAt"], float)
        self.assertEqual(self.fetches, ["https://openrouter.example/models"])

    def test_the_list_is_kept_an_hour_and_refresh_fetches_it_again(self):
        providers.all_models("openrouter")
        providers.all_models("openrouter")
        self.assertEqual(len(self.fetches), 1)
        self.items = self.items[:1]
        self.assertEqual(providers.all_models("openrouter", refresh=True)["models"], ["amazon/ergo-1.0"])
        self.assertEqual(len(self.fetches), 2)
        self.items = None  # unreachable: the last good list stays
        self.assertEqual(providers.all_models("openrouter", refresh=True)["models"], ["amazon/ergo-1.0"])

    def test_a_relay_lists_what_the_relay_serves(self):
        self.relay = "https://relay.example/v1"
        self.assertEqual(providers.all_models("openrouter")["models"], ["relay-1"])
        self.assertEqual(self.fetches, [])

    def test_other_providers_use_hermess_own_fetcher_and_unconnected_ones_are_refused(self):
        self.assertEqual(providers.all_models("nova")["models"], ["nova-live"])
        self.assertEqual(providers.all_models("orbit"), {"ok": False, "error": "Connect this provider first."})
        self.assertFalse(providers.all_models("../etc")["ok"])

    def test_a_model_from_the_whole_list_counts_as_offered(self):
        self.assertTrue(providers.offers("openrouter", "or/pick"))
        self.assertTrue(providers.offers("openrouter", "amazon/ergo-1.0"))
        self.assertFalse(providers.offers("openrouter", "or/no-tools"))
        self.assertFalse(providers.offers("orbit", "orbit-large"), "not connected")
        self.assertFalse(providers.offers("openrouter", ""))

    def test_a_new_key_forgets_the_kept_list(self):
        providers.all_models("nova")
        self.assertIn("nova", providers._all_cache)
        providers.save_key("nova", "synthetic-new-value-1234")
        self.assertNotIn("nova", providers._all_cache)

    def test_onboarding_lists_hermess_picks_first_then_the_rest(self):
        with patch.object(providers, "recommended_model", return_value="or/pick"):
            self.assertEqual(providers.provider_models("openrouter")["models"], ["or/pick", "amazon/ergo-1.0"])


class PickerFactsTests(CatalogTests):
    """What Hermes 0.22's catalog adds for a picker: capabilities, plan usage and rate limits."""

    def test_capabilities_usage_and_limits_reach_the_picker(self):
        nova = self.payload["providers"][0]
        nova["models"] = ["nova-think", "nova-quick"]
        nova["capabilities"] = {
            "nova-think": {"reasoning": True, "fast": False, "can_disable_reasoning": True},
            "nova-quick": {"reasoning": False, "fast": True},
        }
        nova["usage"] = {
            "windows": [
                {"label": "5h", "used_percent": 40.0, "resets_at": "2026-10-18T15:00:00+00:00"},
                {"label": "week", "used_percent": 83.4, "resets_at": "2026-10-20T00:00:00+00:00"},
            ]
        }
        nova["limit"] = {"scope": "models", "models": {"nova-think": "2026-10-18T16:00:00+00:00"}}
        group = providers.connected_models()["groups"][0]
        self.assertEqual(group["caps"]["nova-think"], {"reasoning": True, "fast": False, "canDisable": True})
        self.assertEqual(group["caps"]["nova-quick"], {"reasoning": False, "fast": True, "canDisable": False})
        self.assertEqual(group["usage"], {"left": 17, "resetsAt": "2026-10-20T00:00:00+00:00", "window": "week"})  # the tightest window
        self.assertEqual(group["limit"], {"scope": "models", "models": {"nova-think": "2026-10-18T16:00:00+00:00"}})

    def test_a_usage_window_plan_reaches_the_picker_with_its_gauges(self):
        # Hermes 0.22.5's Nous row: `plan_usage` and `usage_levels`; no `usage` once a window is full, no `limit`.
        nova = self.payload["providers"][0]
        nova["models"] = ["nova-large", "nova-small", "nova-free"]
        nova["plan_usage"] = {
            "kind": "usage_window",
            "plan": "Plus",
            "gauges": [
                {"label": "day", "left_fraction": 0.6, "style": "green", "resets_at_ms": 1_793_200_000_000, "scope": "all", "title": "Today"},
                {"label": "week", "left_fraction": 0.0, "style": "red", "resets_at_ms": 1_793_500_000_000, "scope": "all", "title": "This week"},
                {"label": "top_tier", "left_fraction": "x", "scope": "top_tier"},  # unreadable: skipped
                {"label": "month", "left_fraction": 0.05, "resets_at_ms": None, "scope": "top_tier", "title": "Large models"},
            ],
            "top_tier_model_ids": ["nova-large"],
            "subscription_model_ids": ["nova-sub"],
            "featured_model_ids": ["nova-small"],
            "paused_reason": None,
            "credits_pay": False,
        }
        nova["usage_levels"] = {"nova-large": "top_tier", "nova-small": "medium", "nova-free": "free", "nova-sub": "free"}
        group = providers.connected_models()["groups"][0]
        self.assertEqual(
            group["plan"],
            {
                "name": "Plus",
                "gauges": [
                    {"label": "day", "title": "Today", "used": 40, "full": False, "resetsAt": 1_793_200_000.0, "scope": "all"},
                    {"label": "week", "title": "This week", "used": 100, "full": True, "resetsAt": 1_793_500_000.0, "scope": "all"},
                    {"label": "month", "title": "Large models", "used": 95, "full": False, "resetsAt": None, "scope": "large"},
                ],
                "paused": None,
                "creditsPay": False,
                "featured": ["nova-small"],
                "large": ["nova-large"],
                "free": ["nova-free", "nova-sub"],
                "subscription": ["nova-sub"],
            },
        )
        self.assertIsNone(providers._plan({"kind": "credits"}, {}), "only window plans get gauges")
        self.assertIsNone(providers._plan(None, None))

    def test_window_v1_distinguishes_subscription_free_and_metered_models(self):
        row = self.payload["providers"][0]
        row.update(
            models=["nova-free", "nova-sub", "nova-paid"],
            usage_free_models=["nova-free"],
            usage_multipliers={"nova-free": 2, "nova-paid": 0.4, "bad": True, "nan": float("nan"), "invalid": 9999999},
            usage_basis="nova-base",
            usage_basis_name="Base model",
            plan_usage={"kind": "usage_window", "gauges": [{"label": "week", "left_fraction": 0}], "subscription_model_ids": ["nova-sub"]},
        )
        for overage in (True, False, None):
            row["plan_usage"]["credits_pay"] = overage
            plan = providers.connected_models()["groups"][0]["plan"]
            self.assertTrue(plan["gauges"][0]["full"])
            self.assertIs(plan["creditsPay"], overage)
            self.assertEqual(plan["free"], ["nova-free", "nova-sub"])
            self.assertEqual(plan["subscription"], ["nova-sub"])
            self.assertEqual(plan["multipliers"], {"nova-paid": 0.4})
            self.assertEqual((plan["basis"], plan["basisName"]), ("nova-base", "Base model"))

    def test_several_accounts_show_the_one_with_most_left_and_all_limited_says_so(self):
        accounts = [
            {"id": "a", "windows": [{"used_percent": 95.0, "resets_at": "2026-10-18T15:00:00+00:00"}], "state": "ready"},
            {"id": "b", "windows": [{"used_percent": 20.0, "resets_at": "2026-10-18T18:00:00+00:00"}], "state": "ready"},
        ]
        self.assertEqual(providers._usage({"accounts": accounts}), {"left": 80, "resetsAt": "2026-10-18T18:00:00+00:00", "window": "", "accounts": 2})
        limited = [{"id": "a", "windows": [], "state": "limited", "resets_at": "2026-10-18T19:00:00+00:00"}]
        self.assertEqual(providers._usage({"accounts": limited}), {"left": 0, "resetsAt": "2026-10-18T19:00:00+00:00", "window": "", "accounts": 1})
        self.assertIsNone(providers._usage({"accounts": [{"id": "a", "state": "unknown"}]}))
        self.assertEqual(
            providers._limit({"scope": "account", "resets_at": "2026-10-18T16:00:00+00:00"}), {"scope": "account", "until": "2026-10-18T16:00:00+00:00"}
        )


class FavoriteTests(unittest.TestCase):
    def setUp(self):
        import tempfile

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = patch.object(providers, "chief_home", lambda: Path(tmp.name))
        home.start()
        self.addCleanup(home.stop)

    def test_star_and_unstar_newest_first(self):
        self.assertEqual(providers.favorites(), [])
        providers.set_favorite("nova", "nova-think", True)
        providers.set_favorite("orbit", "orbit-large", True)
        providers.set_favorite("nova", "nova-think", True)  # starring again moves it to the top, once
        self.assertEqual(providers.favorites(), [{"provider": "nova", "model": "nova-think"}, {"provider": "orbit", "model": "orbit-large"}])
        providers.set_favorite("orbit", "orbit-large", False)
        self.assertEqual(providers.favorites(), [{"provider": "nova", "model": "nova-think"}])
        self.assertFalse(providers.set_favorite("../x", "m", True)["ok"])


class EffortTests(ProviderTestCase):
    def setUp(self):
        super().setUp()
        self.raw = {
            "model": {"provider": "nova", "default": "nova.think-2"},
            "agent": {"reasoning_effort": "medium", "reasoning_overrides": {"other.model": "low"}},
        }
        self.config = self.raw
        self.written: list[dict] = []
        self.save_ok = True
        fake_module(
            self,
            "hermes_cli.config",
            load_config=lambda: json.loads(json.dumps(self.raw)),
            read_user_config_raw=lambda path: json.loads(json.dumps(self.raw)),
            get_config_path=lambda: Path("config.yaml"),
        )
        fake_module(self, "cli", save_config_value=self.save)
        fake_module(self, "agent")
        fake_module(
            self,
            "agent.reasoning_effort",
            route_supported_efforts=lambda provider, model: ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"),
        )
        forget = patch.object(providers, "_scope", lambda home: contextlib.nullcontext())
        forget.start()
        self.addCleanup(forget.stop)

    def save(self, key, value):
        # Hermes's one-key writer: the rest of the file is left as it is.
        self.written.append({key: json.loads(json.dumps(value))})
        section, _, name = key.partition(".")
        if name:
            self.raw.setdefault(section, {})[name] = value
        else:
            self.raw[section] = value
        return self.save_ok

    def test_reads_the_models_own_level_over_the_profiles(self):
        now = providers.effort()
        self.assertEqual((now["model"], now["effort"], now["general"]), ("nova.think-2", "", "medium"))
        self.assertNotIn("ultra", now["levels"])  # Hermes's internal step isn't offered

    def test_set_and_clear_for_a_dotted_model_name_keeps_the_rest(self):
        after = providers.set_effort("high")
        self.assertEqual(after["effort"], "high")
        # The whole mapping under one key: a dotted key path would split the model's name.
        self.assertEqual(self.written[-1], {"agent.reasoning_overrides": {"other.model": "low", "nova.think-2": "high"}})
        self.assertEqual(self.raw["agent"]["reasoning_effort"], "medium")
        providers.set_effort("")
        self.assertEqual(self.written[-1], {"agent.reasoning_overrides": {"other.model": "low"}})
        self.assertFalse(providers.set_effort("loud")["ok"])

    def test_a_level_hermes_couldnt_save_is_reported(self):
        self.save_ok = False
        self.assertEqual(providers.set_effort("high"), {"ok": False, "error": "Couldn't save the thinking level. Try again."})

    def test_yaml_false_reads_as_off(self):
        self.raw["agent"]["reasoning_overrides"]["nova.think-2"] = False
        self.assertEqual(providers.effort()["effort"], "none")

    def test_the_backup_model_takes_first_place_and_leaves_hand_set_ones_behind_it(self):
        self.assertEqual(providers.backup(), {"ok": True, "provider": "", "model": "", "more": 0})
        self.assertEqual(providers.set_backup("orbit", "orbit-1")["model"], "orbit-1")
        self.assertEqual(self.written, [{"fallback_providers": [{"provider": "orbit", "model": "orbit-1"}]}])
        self.raw["fallback_providers"] = [{"provider": "orbit", "model": "orbit-1"}, {"provider": "local", "model": "tiny", "base_url": "http://127.0.0.1:1"}]
        self.raw["fallback_model"] = {"provider": "nova", "model": "nova-small"}
        self.assertEqual(providers.backup()["more"], 2)
        self.written.clear()
        providers.set_backup("nova", "nova-small")
        self.assertEqual(
            self.written,
            [
                {"fallback_providers": [{"provider": "nova", "model": "nova-small"}, {"provider": "local", "model": "tiny", "base_url": "http://127.0.0.1:1"}]},
                {"fallback_model": None},  # folded in, so it can't come back on its own
            ],
        )
        self.written.clear()
        self.assertEqual(providers.set_backup("", "")["model"], "")
        self.assertEqual(self.written[0], {"fallback_providers": []})
        for slug, model in (("orbit", ""), ("", "orbit-1"), ("../x", "m")):
            with self.subTest(slug=slug, model=model):
                self.assertFalse(providers.set_backup(slug, model)["ok"])
        self.save_ok = False
        self.assertEqual(providers.set_backup("orbit", "orbit-1"), {"ok": False, "error": "Couldn't save the backup model. Try again."})

    def test_a_model_cannot_back_itself_up(self):
        main = self.raw["model"]
        self.assertFalse(providers.set_backup(main["provider"], main["default"])["ok"])
        self.assertEqual(self.written, [])

    def test_helpers_use_the_profiles_model_until_pinned_and_can_go_back(self):
        self.raw["delegation"] = {"max_iterations": 250}
        self.assertEqual(providers.helpers(), {"ok": True, "provider": "", "model": ""})
        self.assertEqual(providers.set_helpers("orbit", "orbit.mini-1"), {"ok": True, "provider": "orbit", "model": "orbit.mini-1"})
        self.assertEqual(self.written, [{"delegation": {"max_iterations": 250, "provider": "orbit", "model": "orbit.mini-1"}}])
        self.assertEqual(providers.set_helpers("", ""), {"ok": True, "provider": "", "model": ""})
        for slug, model in (("orbit", ""), ("", "orbit-1"), ("../x", "m")):
            with self.subTest(slug=slug, model=model):
                self.assertFalse(providers.set_helpers(slug, model)["ok"])
        self.save_ok = False
        self.assertEqual(providers.set_helpers("orbit", "orbit-1"), {"ok": False, "error": "Couldn't save the helpers' model. Try again."})


class GrantTests(ProviderTestCase):
    """A bot gets one of the chief's providers: its key, and a custom endpoint's definition, under its exact name."""

    SLUG = "local-127.0.0.1:8283"

    def setUp(self):
        super().setUp()
        import tempfile

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.bot = Path(tmp.name)
        endpoint = {"base_url": "http://127.0.0.1:8283/v1", "key_env": "LOCAL_ENDPOINT_KEY"}
        self.raw = {
            Path("chief") / "config.yaml": {"providers": {self.SLUG: endpoint}},
            self.bot / "config.yaml": {"providers": {"other.box": {"base_url": "http://192.0.2.1/v1"}}, "model": {"provider": "nova"}},
        }
        self.env = {"LOCAL_ENDPOINT_KEY": "synthetic-endpoint-key"}
        self.saved_config: list[tuple] = []
        self.env_saved: list[tuple] = []
        self.save_ok = True
        fake_module(self, "hermes_constants", get_hermes_home=lambda: Path("chief"))
        fake_module(
            self,
            "hermes_cli.config",
            load_env=lambda: dict(self.env),
            read_user_config_raw=lambda path: json.loads(json.dumps(self.raw.get(Path(path), {}))),
            save_env_value=lambda name, value: self.env_saved.append((name, value)),
        )
        fake_module(self, "cli", save_config_value=lambda key, value: self.saved_config.append((key, value)) or self.save_ok)
        scope = patch.object(providers, "_scope", lambda home: contextlib.nullcontext())
        scope.start()
        self.addCleanup(scope.stop)

    def test_a_dotted_endpoint_name_is_one_key_and_the_bots_own_endpoints_stay(self):
        result = providers.grant_provider(self.SLUG, self.bot)
        self.assertEqual(result, {"ok": True, "provider": self.SLUG, "keys": 1})
        self.assertEqual(len(self.saved_config), 1)
        key, value = self.saved_config[0]
        self.assertEqual(key, "providers")  # never "providers.local-127.0.0.1:8283", which nests at every dot
        self.assertEqual(set(value), {"other.box", self.SLUG})
        self.assertEqual(value[self.SLUG]["base_url"], "http://127.0.0.1:8283/v1")
        self.assertEqual(self.env_saved, [("LOCAL_ENDPOINT_KEY", "synthetic-endpoint-key")])

    def test_a_config_hermes_couldnt_save_is_an_error_not_ok(self):
        self.save_ok = False
        with self.assertRaisesRegex(providers.ProvidersError, "Couldn't save"):
            providers.grant_provider(self.SLUG, self.bot)
        self.assertEqual(self.env_saved, [])

    def test_changed_grant_is_rejected_before_any_write(self):
        changed, revision = providers.provider_change(self.SLUG, self.bot)
        self.assertTrue(changed)
        self.raw[Path("chief") / "config.yaml"]["providers"][self.SLUG]["base_url"] = "http://127.0.0.1:8081"
        with self.assertRaisesRegex(providers.ProvidersError, "changed"):
            providers.grant_provider(self.SLUG, self.bot, revision=revision)
        self.assertFalse(self.saved_config or self.env_saved)

    def test_failed_selection_or_partial_key_write_restores_only_the_granted_fields(self):
        initial = {"OLD_KEY": "existing", "UNRELATED": "keep"}
        state = {"old.box": {"label": "keep"}, self.SLUG: {"label": "previous"}}
        before = dict(state)
        env = dict(initial)
        self.raw[self.bot / "config.yaml"]["providers"] = state

        def save_cfg(key, value):
            state.clear()
            state.update(value)
            return True

        def save_key(key, value):
            env[key] = value
            if key == "BROKEN_KEY":
                raise OSError("write failed after replacement")

        def refused():
            state["unrelated"] = {"label": "added concurrently"}
            return {"ok": False, "error": "model refused"}

        cfg = sys.modules["hermes_cli.config"]
        keys = {"OLD_KEY": "replacement", "NEW_KEY": "new"}
        with (
            patch.object(providers, "_provider_material", return_value=({"label": "custom"}, keys)),
            patch.object(cfg, "load_env", side_effect=lambda: dict(env)),
            patch.object(cfg, "save_env_value", side_effect=save_key),
            patch.object(cfg, "remove_env_value", side_effect=lambda k: env.pop(k, None), create=True),
            patch.object(sys.modules["cli"], "save_config_value", side_effect=save_cfg),
        ):
            revision = providers.provider_change(self.SLUG, self.bot)[1]
            self.assertFalse(providers.grant_provider(self.SLUG, self.bot, revision=revision, assign=refused)["ok"])
            self.assertEqual(env, initial)
            self.assertEqual(state, {**before, "unrelated": {"label": "added concurrently"}})
            keys["BROKEN_KEY"] = "new"
            with self.assertRaises(OSError):
                providers.grant_provider(self.SLUG, self.bot, assign=refused)
            self.assertEqual(env, initial)
            self.assertEqual(state[self.SLUG], before[self.SLUG])


class KeyTests(ProviderTestCase):
    def test_save_key_refuses_bad_input_before_touching_hermes(self):
        long_key = "k" * 4097
        cases = [
            ("../nova", "abc12345", "Unknown provider."),
            ("", "abc12345", "Unknown provider."),
            ("orbit", "abc12345", "This provider isn't set up with a key."),
            ("ghost", "abc12345", "This provider isn't set up with a key."),
            ("nova", "", "That doesn't look like an API key."),
            ("nova", "two words", "That doesn't look like an API key."),
            ("nova", long_key, "That doesn't look like an API key."),
        ]
        for slug, key, error in cases:
            with self.subTest(slug=slug, key=key[:12]):
                self.assertEqual(providers.save_key(slug, key), {"ok": False, "error": error})
        self.assertEqual(self.saved, [])

    def test_save_key_writes_the_first_variable_and_never_echoes_the_key(self):
        result = providers.save_key("  Nova ", "  synthetic-key-123  ")
        self.assertEqual(result, {"ok": True, "provider": "nova"})
        self.assertEqual(self.saved, [("NOVA_API_KEY", "synthetic-key-123")])

    def test_unregistered_openrouter_uses_its_known_variable(self):
        self.assertTrue(providers.save_key("openrouter", "synthetic-key-123")["ok"])
        self.assertEqual(self.saved, [("OPENROUTER_API_KEY", "synthetic-key-123")])

    def test_remove_key_refuses_the_chiefs_own_provider(self):
        self.config = {"model": {"provider": "Nova", "default": "nova-small"}}
        result = providers.remove_key("nova")
        self.assertEqual(result["code"], "in_use")
        self.assertEqual(self.removed, [])

    def test_remove_key_refuses_a_key_the_app_did_not_store(self):
        self.env = {}
        result = providers.remove_key("nova")
        self.assertEqual(result["code"], "not_saved")
        self.assertEqual(self.removed, [])

    def test_remove_key_forgets_a_stored_key(self):
        self.assertEqual(providers.remove_key("nova"), {"ok": True, "provider": "nova"})
        self.assertEqual(self.removed, ["NOVA_API_KEY"])

    def test_remove_key_refuses_providers_without_a_key(self):
        for slug in ("orbit", "../x", ""):
            with self.subTest(slug=slug):
                self.assertFalse(providers.remove_key(slug)["ok"])
        self.assertEqual(self.removed, [])

    def test_key_env_falls_back_to_the_rows_own_variable(self):
        self.assertEqual(providers._key_env("zephyr", {"auth_type": "api_key", "key_env": "ZEPHYR_KEY"}), "ZEPHYR_KEY")
        self.assertEqual(providers._key_env("zephyr", {"auth_type": "oauth", "key_env": "ZEPHYR_KEY"}), "")
        self.assertEqual(providers._key_env("orbit"), "")


class StatusTests(ProviderTestCase):
    def runtime(self, **resolved):
        fake_module(self, "hermes_cli.runtime_provider", resolve_runtime_provider=lambda requested, target_model: resolved)

    def test_no_model_chosen(self):
        self.config = {}
        self.assertEqual(providers.status()["error"], "No model is chosen yet.")
        self.config = {"model": "not a mapping"}
        self.assertFalse(providers.status()["ready"])

    def test_a_usable_key_is_ready(self):
        self.runtime(api_key="synthetic-long-key")
        self.assertEqual(providers.status(), {"ready": True, "provider": "orbit", "model": "orbit-large", "error": ""})

    def test_a_short_key_is_not_usable(self):
        self.runtime(api_key="short")
        result = providers.status()
        self.assertFalse(result["ready"])
        self.assertEqual(result["error"], "No usable credentials for orbit.")

    def test_keyless_runtimes_are_ready(self):
        for resolved in ({"api_key": lambda: "token"}, {"api_key": "no-key-required"}, {"api_key": "aws-sdk"}, {"api_key": "", "command": "orbit-cli"}):
            with self.subTest(resolved=sorted(resolved)):
                self.runtime(**resolved)
                self.assertTrue(providers.status()["ready"])

    def test_a_local_endpoint_needs_no_key(self):
        self.runtime(api_key="", base_url="http://127.0.0.1:11434/v1")
        fake_module(self, "agent")
        fake_module(self, "agent.model_metadata", is_local_endpoint=lambda url: "127.0.0.1" in url)
        self.assertTrue(providers.status()["ready"])

    def test_a_failing_resolver_hides_secrets_in_its_error(self):
        def boom(requested, target_model):
            raise RuntimeError("bad credentials sk-abcdefghijklmnopqrstuv\nsecond line")

        fake_module(self, "hermes_cli.runtime_provider", resolve_runtime_provider=boom)
        result = providers.status()
        self.assertFalse(result["ready"])
        self.assertEqual(result["error"], "bad credentials [hidden]")


class ChooseModelTests(ProviderTestCase):
    def setUp(self):
        super().setUp()
        self.answer: dict = {"ok": True}
        self.bodies: list = []

        class Assignment:
            def __init__(self, **kwargs):
                self.__dict__.update(kwargs)

        async def assign(body):
            self.bodies.append(body)
            return self.answer

        fake_module(self, "hermes_cli.web_models", ModelAssignment=Assignment)
        fake_module(self, "hermes_cli.web_routers")
        fake_module(self, "hermes_cli.web_routers.models", set_model_assignment=assign)
        status = patch.object(providers, "status", return_value={"ready": True})
        status.start()
        self.addCleanup(status.stop)

    def test_refuses_missing_or_oversized_choices(self):
        for slug, model in (("", "m"), ("nova", ""), ("nova", "m" * 201), ("bad slug", "m")):
            with self.subTest(slug=slug, model=model[:10]):
                self.assertEqual(providers.choose_model(slug, model), {"ok": False, "error": "Choose a provider and a model."})
        self.assertEqual(self.bodies, [])

    def test_a_good_choice_goes_through_hermes_main_scope(self):
        result = providers.choose_model("nova", "nova-small")
        self.assertEqual(result, {"ok": True, "provider": "nova", "model": "nova-small", "status": {"ready": True}})
        body = self.bodies[0]
        self.assertEqual((body.scope, body.provider, body.model, body.confirm_expensive_model), ("main", "nova", "nova-small", False))

    def test_the_expensive_model_guard_asks_first(self):
        self.answer = {"confirm_required": True, "confirm_message": "Nova Max costs a lot. Continue?"}
        self.assertEqual(providers.choose_model("nova", "nova-max"), {"ok": False, "confirm": "Nova Max costs a lot. Continue?"})
        self.answer = {"confirm_required": True}
        self.assertIn("expensive", providers.choose_model("nova", "nova-max")["confirm"])

    def test_hermes_refusal_is_reported(self):
        self.answer = {"ok": False, "detail": "Unknown model."}
        self.assertEqual(providers.choose_model("nova", "nova-ghost"), {"ok": False, "error": "Unknown model."})

    def test_another_profile_gets_no_chief_status(self):
        with patch.object(providers, "_scope", return_value=contextlib.nullcontext()) as scope:
            result = providers.choose_model("nova", "nova-small", home=Path("worker-home"))
        scope.assert_called_once_with(Path("worker-home"))
        self.assertNotIn("status", result)


class EndpointAndErrorTests(ProviderTestCase):
    def test_check_endpoint_needs_an_http_address(self):
        for url in ("", "localhost:11434", "ftp://box/v1", "http:// spaced"):
            with self.subTest(url=url):
                result = providers.check_endpoint(url)
                self.assertFalse(result["ok"] or result["reachable"])

    def test_save_endpoint_needs_both_parts(self):
        self.assertFalse(providers.save_endpoint("Box", "http://127.0.0.1:1234/v1", "")["ok"])
        self.assertFalse(providers.save_endpoint("Box", "", "local-7b")["ok"])

    def test_test_message_needs_a_model(self):
        with patch.object(providers, "status", return_value={"ready": False, "provider": "", "model": ""}):
            self.assertEqual(providers.test_message(), {"ok": False, "error": "Choose a model first."})

    def test_failures_are_explained_in_plain_words(self):
        def error(name, **attrs):
            return type(name, (Exception,), attrs)("synthetic")

        cases = [
            (error("APIStatusError", status_code=401), "rejected"),
            (error("PermissionDeniedError"), "rejected"),
            (error("NotFoundError"), "model"),
            (error("APIStatusError", status_code=429), "rate"),
            (error("ReadTimeout"), "timeout"),
            (error("APIConnectionError"), "unreachable"),
            (error("AuthError", code="missing_api_key"), "missing"),
            (error("Weird"), "other"),
        ]
        for exc, code in cases:
            with self.subTest(code=code):
                self.assertEqual(providers._explain(exc)["code"], code)

    def test_plain_errors_hide_keys_and_stay_short(self):
        self.assertEqual(providers._plain(RuntimeError("token_abcdefghijklmnop rejected")), "[hidden] rejected")
        self.assertEqual(len(providers._plain(RuntimeError("x" * 1000))), 240)
        self.assertEqual(providers._plain(RuntimeError("")), "RuntimeError")

    def test_reply_text_from_a_choice_or_a_plain_value(self):
        reply = types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(content=" ready \n"))])
        self.assertEqual(providers._reply_text(reply), "ready")
        self.assertEqual(providers._reply_text("  plain  "), "plain")
        self.assertEqual(providers._reply_text(None), "")


if __name__ == "__main__":
    unittest.main()
